"""Kvelyra AI agent panel

Layout reference:

* transcript is a *centered column* (~740px wide) on a near-black canvas,
* user messages are **right-aligned rounded bubbles** (#2C2C2E, 2xl radius),
* assistant messages are plain text on the canvas with **muted step chips**
  above them (``> Ran commands``, ``Read images``) instead of a loud header,
* the composer is a **floating rounded box** (#2C2C2E, ~1.6xl radius) pinned to
  the bottom, with the placeholder as the main affordance and a compact toolbar
  row (``+`` / context / send) inside it,
* chrome is quiet: 13-14px text.

The panel keeps the same public API used by ``ModernMainWindow`` and the tests
(``send_message``, ``send_with_context``, ``apply_last_code``,
``copy_last_answer``, ``stop_request``, ``clear_conversation``, ``refresh_status``).
"""
from __future__ import annotations
from ui.designer import designer_form

import html
import json
import re
import threading
import time
from pathlib import Path
from typing import List, Optional

from PyQt6 import QtCore, QtGui, QtWidgets
from widgets.AgentMark import AgentMark

from core.logging_config import get_logger
from design.icons import IconLabel, codicon_icon, line_icon
from services.ai_token_meter import TokenMeter, breakdown, estimate_draft
from services.ai_commands import COMMANDS, parse_input
from services.ai_providers import PROVIDERS, get_provider
from services.ai_service import AIMessage, AIService, AIError, extract_code_blocks
from services.mcp_client import MCPClient, MCPServerConfig, parse_servers, run_tool

logger = get_logger("ai_agent")
_detached_workers = set()


def _detach_worker(worker):
    """Let a cancelling network request finish without keeping its UI alive."""
    try:
        worker.stop()
    except RuntimeError:
        return
    for signal in (worker.chunk, worker.reasoning, worker.tokens_changed, worker.request_started, worker.task_changed,
                   worker.temp_files_removed, worker.tool_started, worker.tool_finished,
                   worker.finished_ok, worker.failed, worker.finished):
        try:
            signal.disconnect()
        except (TypeError, RuntimeError):
            pass
    worker.setParent(None)
    _detached_workers.add(worker)
    worker.finished.connect(worker.deleteLater)
    worker.destroyed.connect(lambda: _detached_workers.discard(worker))
    if worker.isFinished():
        worker.deleteLater()

SCOPE_LABELS = {
    "none": "без контекста",
    "file": "текущий файл",
    "open_files": "открытые файлы",
    "project": "проект",
}
SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
    "dist", "build", "target", ".idea", ".mypy_cache", ".pytest_cache",
}

# Canvas / surface colours of the reference UI.
CANVAS = "#151517"
SIDEBAR = "#1B1B1C"
SURFACE = "#2C2C2E"
SURFACE_HOVER = "#343436"
TEXT = "#E7E7E7"
TEXT_MUTED = "#8C8C8E"
TEXT_DIM = "#6E6E70"
BUBBLE_TEXT = "#EDEDED"

QUICK_ACTIONS = (
    ("Объяснить", "Объясни, что делает этот код"),
    ("Найти ошибки", "Найди возможные ошибки"),
    ("Отрефакторить", "Отрефактори код"),
    ("Тесты", "Сгенерируй модульные тесты для этого кода."),
    ("Документация", "Добавь docstring'и и комментарии к публичным функциям и классам."),
    ("Ревью", "Сделай короткое code review: сильные стороны и что улучшить."),
)


class _ModelsWorker(QtCore.QThread):
    """Fetches the provider's model list without blocking the UI thread."""

    loaded = QtCore.pyqtSignal(list)
    failed = QtCore.pyqtSignal(str)

    def __init__(self, service: AIService, parent=None):
        super().__init__(parent)
        self.service = service

    def run(self):
        try:
            self.loaded.emit(list(self.service.list_models()))
        except Exception as exc:  # noqa: BLE001 - surfacing to the UI is enough
            self.failed.emit(str(exc))


class _RequestStopped(Exception):
    """Raised inside the streaming callback to abort a request immediately."""


def _dispatch_tool(local_tools, mcp_clients, name: str, args) -> str:
    """Route one tool call to the local project tools or to an MCP server."""
    if local_tools is not None:
        from services.ide_mcp import IDEMCP
        return IDEMCP(local_tools).call(name, args)
    if mcp_clients:
        try:
            return run_tool(mcp_clients, name, args)
        except Exception as exc:
            return f"Ошибка MCP-инструмента: {exc}"
    return f"Инструмент {name} недоступен."


class AIWorker(QtCore.QThread):
    """Runs one chat request off the UI thread and streams chunks."""

    chunk = QtCore.pyqtSignal(str)
    reasoning = QtCore.pyqtSignal(int)
    request_started = QtCore.pyqtSignal()
    tokens_changed = QtCore.pyqtSignal(object)
    task_changed = QtCore.pyqtSignal(object)
    tool_started = QtCore.pyqtSignal(str, object)
    tool_finished = QtCore.pyqtSignal(object)
    finished_ok = QtCore.pyqtSignal(str)
    failed = QtCore.pyqtSignal(str)
    temp_files_removed = QtCore.pyqtSignal(list)

    def __init__(self, service: AIService, prompt: str,
                 history: Optional[List[AIMessage]] = None,
                 context: Optional[str] = None, parent=None,
                 tools: Optional[List[dict]] = None,
                 tool_runner=None, on_tool=None,
                 mcp_servers: Optional[List[MCPServerConfig]] = None,
                 mcp_clients: Optional[dict] = None,
                 local_tools=None, mcp_enabled: bool = False):
        super().__init__(parent)
        self.service = service
        self.prompt = prompt
        self.history = history or []
        self.context = context
        self.attachment_paths = ()
        self.tools = tools or []
        self.tool_runner = tool_runner
        self.on_tool = on_tool
        self._stop = False
        # MCP: connecting spawns processes, so it happens here — never on the UI
        # thread. ``mcp_clients`` lets a previous request's servers be reused.
        self.mcp_servers = mcp_servers or []
        self.mcp_clients: dict = dict(mcp_clients or {})
        self.mcp_enabled = bool(mcp_enabled)
        self.mcp_errors: List[str] = []
        self.mcp_refreshed = False
        # File / terminal / application tools confined to the open project.
        self.local_tools = local_tools
        # True when the provider stopped because the output budget ran out.
        self.truncated = False
        # Token accounting reported by the provider, when available.
        self.usage: dict = {}
        self.meter = TokenMeter(self.tokens_changed.emit)
        self.stop_reason = ""
        self.tool_runs: list = []
        self.agent_run = None

    def stop(self):
        self._stop = True

    def _keep_partial_usage(self):
        # Interrupted streams may still have billed earlier tool or delegate calls.
        from services.agent_harness import AgentUsage
        measured = AgentUsage(dict(self.usage))
        measured.add(getattr(self.service, "last_usage", {}))
        self.usage = measured.as_dict()

    def _enforce_teaching(self, answer: str, usage) -> str:
        """Keep a teaching-mode answer from handing over the solution.

        The prompt asks the model to hold back, but models slip. One corrective
        retry is attempted; if the retry also dumps code, the block is removed
        and a guiding question is appended instead.
        """
        from services.ai_service import (
            TEACHING_RETRY_NUDGE, enforce_teaching_rules, has_forbidden_solution)

        if not has_forbidden_solution(answer):
            return answer
        try:
            history = list(self.history) + [
                AIMessage("user", self.prompt),
                AIMessage("assistant", answer),
            ]
            retry = self.service.converse(
                TEACHING_RETRY_NUDGE, history, self.context,
                **({"token_meter": self.meter} if isinstance(self.service, AIService) else {}),
                **({"attachment_paths": self.attachment_paths} if self.attachment_paths else {}),
            )
            usage.add(getattr(self.service, "last_usage", {}))
        except Exception:  # noqa: BLE001 - fall back to filtering the first answer
            retry = ""
        if retry and not has_forbidden_solution(retry):
            return retry
        return enforce_teaching_rules(retry or answer, self.service)

    def _connect_mcp(self) -> List[dict]:
        self.mcp_refreshed = True
        tools: List[dict] = []
        from services.builtin_mcp import attach_builtin, project_roots
        from services.mcp_client import MCPError

        configs = [config for config in self.mcp_servers if config.enabled]
        configured = {config.name for config in configs}
        for name, client in tuple(self.mcp_clients.items()):
            if name not in configured and not getattr(client, "builtin", False):
                self.mcp_clients.pop(name).close()
        roots = project_roots(getattr(self.local_tools, "root", None))

        def connect(config):
            client = self.mcp_clients.get(config.name)
            try:
                if client is not None:
                    if (not getattr(client, "builtin", False) and client.config == config
                            and client.matches_workspace(roots)):
                        try:
                            client.refresh_tools()
                            return client, ""
                        except MCPError:
                            pass
                    client.close()
                if self._stop:
                    return None, ""
                client = MCPClient(config, timeout=15, roots=roots)
                client.connect()
                return client, ""
            except Exception as exc:
                if client is not None:
                    client.close()
                return None, f"{config.label}: {exc}"

        # Only connections run concurrently. Keep schema order deterministic
        # for the prompt cache, and leave actual tool calls in model order.
        if len(configs) > 1 and any(c.name not in self.mcp_clients for c in configs):
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(4, len(configs)), thread_name_prefix="mcp-connect") as pool:
                results = list(pool.map(connect, configs))
        else:
            results = [connect(config) for config in configs]
        for config, (client, error) in zip(configs, results):
            if client is None:
                self.mcp_clients.pop(config.name, None)
                if error:
                    self.mcp_errors.append(error)
                continue
            self.mcp_clients[config.name] = client
            tools.extend(tool.as_openai_tool() for tool in client.tools)
        if self.mcp_enabled:
            try:
                tools.extend(attach_builtin(self.mcp_clients, getattr(self.local_tools, "root", None)))
            except Exception as exc:  # noqa: BLE001
                self.mcp_errors.append(f"встроенные MCP: {exc}")
        return tools

    def run(self):
        try:
            # Coalesce small token deltas before crossing threads. Never stream a
            # teaching-mode draft before the teaching rules have been applied.
            pending = []
            last_flush = 0.0
            last_thought = 0.0
            thought_chars = 0
            teaching = self.service.is_teaching

            def flush():
                nonlocal last_flush
                if pending and not self._stop:
                    self.chunk.emit("".join(pending))
                    pending.clear()
                    last_flush = time.monotonic()

            def emit(piece: str):
                if self._stop:
                    raise _RequestStopped()
                self.meter.text(piece)
                if piece and not teaching:
                    pending.append(piece)
                    if time.monotonic() - last_flush >= .05:
                        flush()

            def emit_reasoning(piece: str):
                nonlocal last_thought, thought_chars
                if self._stop:
                    raise _RequestStopped()
                self.meter.text(piece, thinking=True)
                thought_chars += len(piece or "")
                now = time.monotonic()
                if now - last_thought >= .35:
                    self.reasoning.emit(thought_chars)
                    last_thought = now

            def on_request():
                nonlocal last_flush
                pending.clear()
                last_flush = 0.0
                self.request_started.emit()

            tools = list(self.tools)
            restricted = self.local_tools is not None and self.local_tools.access_mode != "full"
            if restricted:
                tools = []
            tool_runner = self.tool_runner
            mcp_tools: List[dict] = []
            if not restricted and self.mcp_enabled:
                mcp_tools = self._connect_mcp()

            local_names = set()
            if self.local_tools is not None:
                try:
                    local_defs = self.local_tools.definitions()
                except Exception:
                    local_defs = []
                tools = tools + local_defs
                local_names = {item["function"]["name"] for item in local_defs}
            tools = tools + mcp_tools

            from services.agent_delegation import DELEGATE_TOOL, delegate
            from services.mcp_client import prompt_tools, resource_tools, run_prompt_tool, run_resource_tool

            mcp_active = not restricted and self.mcp_enabled
            active_clients = self.mcp_clients if mcp_active else {}
            resource_defs = resource_tools(self.mcp_clients) if mcp_active else []
            prompt_defs = prompt_tools(self.mcp_clients) if mcp_active else []
            resource_names = {item["function"]["name"] for item in resource_defs}
            prompt_names = {item["function"]["name"] for item in prompt_defs}
            tools.extend(resource_defs)
            tools.extend(prompt_defs)
            can_delegate = bool(getattr(self.local_tools, "root", None)) and (
                self.local_tools.access_mode != "write_only" and "read_file" in local_names)
            if can_delegate:
                tools.append(DELEGATE_TOOL)
            remaining_delegations = 3
            from services.agent_harness import AgentUsage
            usage = AgentUsage()
            fallback = tool_runner

            def delegated_usage(value):
                usage.add(value)
                self.usage = usage.as_dict()
                self.meter.delegated(value)

            def route(name, args):
                nonlocal remaining_delegations
                if self._stop:
                    return "Ошибка: запрос остановлен."
                try:
                    if name == "delegate_task" and can_delegate:
                        if remaining_delegations <= 0:
                            return "Ошибка: лимит подзадач на запрос исчерпан."
                        remaining_delegations -= 1
                        return delegate(self.service, self.local_tools, local_defs, args or {},
                                        lambda: self._stop, on_usage=delegated_usage, read_only=True)
                    if name in prompt_names:
                        return run_prompt_tool(self.mcp_clients, name, args or {})
                    if name in resource_names:
                        return run_resource_tool(self.mcp_clients, name, args or {})
                    if not restricted and name not in local_names and fallback is not None and not active_clients:
                        return fallback(name, args)
                    return _dispatch_tool(self.local_tools if name in local_names else None,
                                          active_clients, name, args)
                except Exception as exc:
                    return f"Ошибка: {exc}"

            if restricted or local_names or active_clients or can_delegate:
                tool_runner = route

            def on_tool_started(name, args):
                nonlocal last_flush
                flush()
                last_flush = 0.0
                self.tool_started.emit(name, args)
                if self.on_tool:
                    self.on_tool(name, args)

            def on_tool_end(run):
                if self.agent_run:
                    self.task_changed.emit(self.agent_run.snapshot())
                self.tool_finished.emit(run)

            context = self.context
            project_context = getattr(self, "project_context", None)
            # The compact project map is the introductory context for every request.
            if project_context is not None and not self._stop:
                from services.ai_context import render_project_context
                root, mentions = project_context
                rendered = render_project_context(Path(root), mentions,
                                                  should_stop=lambda: self._stop)
                context = "\n\n".join(part for part in (context, rendered) if part)
            answer = self.service.converse(
                self.prompt, self.history, context,
                tools=tools or None,
                tool_runner=tool_runner,
                on_text=emit,
                on_tool=on_tool_started,
                on_tool_end=on_tool_end,
                on_reasoning=emit_reasoning,
                should_stop=lambda: self._stop,
                **({"on_request": on_request, "token_meter": self.meter} if isinstance(self.service, AIService) else {}),
                **({"agent_run": self.agent_run} if self.agent_run else {}),
                **({"read_version": self.local_tools.read_version}
                   if isinstance(self.service, AIService) and self.local_tools is not None else {}),
                **({"attachment_paths": self.attachment_paths} if self.attachment_paths else {}),
            )
            flush()
            usage.add(getattr(self.service, "last_usage", {}))
            if teaching and not self._stop:
                answer = self._enforce_teaching(answer, usage)
            self.truncated = bool(getattr(self.service, "truncated", False))
            self.usage = usage.as_dict()
            self.stop_reason = str(getattr(self.service, "last_stop_reason", "") or "")
            self.tool_runs = list(getattr(self.service, "last_tool_runs", []) or [])
            self.finished_ok.emit("" if self._stop else answer)
        except _RequestStopped:
            self._keep_partial_usage()
            self.finished_ok.emit("")
        except AIError as exc:
            self._keep_partial_usage()
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001 - never crash the UI thread
            logger.exception("AI request failed")
            self.failed.emit(f"Ошибка ИИ-запроса: {exc}")
        finally:
            close = getattr(self.local_tools, "close", None)
            if close:
                close()
            removed = list(getattr(self.local_tools, "removed_temp_files", None) or [])
            if removed:
                self.temp_files_removed.emit(removed)


@designer_form
class _QuickAIResult(QtWidgets.QDialog):
    """Show an independent, single-agent request outside the team chat."""

    answered = QtCore.pyqtSignal(str)

    def __init__(self, parent):
        super().__init__(parent)
        from widgets.ChatMessage import AssistantMessage

        self.setWindowTitle("Быстрое действие ИИ")
        self.worker = None
        layout = QtWidgets.QVBoxLayout(self)
        self.status = QtWidgets.QLabel(self)
        self.status.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.scroll = QtWidgets.QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.answer = AssistantMessage()
        self.scroll.setWidget(self.answer)
        layout.addWidget(self.scroll, 1)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        self.copy = buttons.addButton("Копировать ответ", QtWidgets.QDialogButtonBox.ButtonRole.ActionRole)
        self.stop = buttons.addButton("Остановить", QtWidgets.QDialogButtonBox.ButtonRole.ActionRole)
        self.copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(self.answer.text()))
        self.stop.clicked.connect(self.cancel)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(680, 520)

    def start(self, service, prompt, context):
        if self.worker is not None:
            self._present()
            return False
        problem = service.configuration_problem()
        if problem:
            self.show_problem(problem)
            return False
        self.answer.set_markdown("")
        self.copy.setEnabled(False)
        self.status.setText("Ожидаем ответ модели…")
        self.stop.setEnabled(True)
        self._present()
        self.worker = AIWorker(service, prompt, context=context, parent=self)
        self.worker.finished_ok.connect(self._show_answer)
        self.worker.failed.connect(self._show_failure)
        self.worker.finished.connect(self._finished)
        self.worker.start()
        return True

    def _present(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def show_problem(self, message):
        if self.worker is None:
            self.answer.set_markdown("")
            self.copy.setEnabled(False)
            self.stop.setEnabled(False)
            self.status.setText(message)
        self._present()

    def _show_answer(self, answer):
        if self.worker is None or self.sender() is not self.worker:
            return
        self.status.setText("" if answer else "Модель вернула пустой ответ.")
        self.answer.set_markdown(answer)
        self.copy.setEnabled(bool(answer))
        if answer:
            self.answered.emit(answer)

    def _show_failure(self, message):
        if self.worker is not None and self.sender() is self.worker:
            self.status.setText(message)

    def _finished(self):
        if self.worker is None or self.sender() is not self.worker:
            return
        self.worker.deleteLater()
        self.worker = None
        self.stop.setEnabled(False)

    def cancel(self):
        if self.worker is not None:
            worker, self.worker = self.worker, None
            _detach_worker(worker)
            self.status.setText("Запрос остановлен.")
            self.stop.setEnabled(False)

    def done(self, result):
        self.cancel()
        super().done(result)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.answer.set_width(self.scroll.viewport().width() - 18)


class _WidgetDocumentInterface(QtCore.QObject):
    """QTextObjectInterface that renders a QWidget inside a QTextDocument."""

    def __init__(self, widget: QtWidgets.QWidget):
        super().__init__()
        self.widget = widget

    def intrinsicSize(self, doc, pos_in_document, fmt):
        """Report the widget's size; the bubble stretches to the text width."""
        try:
            width = max(180, int(doc.textWidth()) - 24)
            bubble = self.widget
            if hasattr(bubble, "set_available_width"):
                bubble.set_available_width(width)
            bubble.setFixedWidth(width)
            # Apply the constraint and let the layout do its own measuring —
            # heightForWidth() before a layout pass returns 0 for rich text.
            if bubble.layout() is not None:
                bubble.layout().activate()
            height = max(28, bubble.sizeHint().height())
            bubble.setMinimumHeight(height)
            bubble.setMaximumHeight(height)
            bubble.resize(width, height)
            return QtCore.QSizeF(float(width), float(height))
        except RuntimeError:
            return QtCore.QSizeF(120.0, 30.0)

    def drawObject(self, painter, rect, doc, pos_in_document, fmt):
        try:
            if not self.widget.isVisible():
                self.widget.show()
            if self.widget.width() != int(rect.width()):
                self.widget.resize(int(rect.width()), int(rect.height()))
            painter.save()
            # Painter is already translated to the object origin: draw at (0,0).
            self.widget.render(painter, QtCore.QPoint(0, 0))
            painter.restore()
        except RuntimeError:
            pass


@designer_form
class _CompletionPopup(QtWidgets.QListWidget):
    """Inline popup for ``/`` commands and ``@`` file mentions."""

    accepted = QtCore.pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("aiCompletion")
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.hide()
        self.itemClicked.connect(lambda _item: self.accepted.emit())

    def show_items(self, items, anchor: QtCore.QPoint):
        self.clear()
        for label, kind, detail in items:
            icon = {"dir": "📁", "file": "📄", "cmd": "›"}.get(kind, "•")
            item = QtWidgets.QListWidgetItem(f"{icon}  {label}")
            item.setToolTip(detail or label)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, label)
            self.addItem(item)
        rows = max(1, min(len(items), 8))
        row_h = max(20, self.fontMetrics().height() + 8)
        parent = self.parentWidget()
        max_h = parent.height() if parent else 320
        height = min(rows * row_h + 6, max(120, int(max_h * 0.45)))
        width = min(max(220, parent.width() - 20 if parent else 260), 420)
        self.setGeometry(max(0, min(anchor.x(), (parent.width() if parent else width) - width)),
                         max(0, anchor.y() - height), width, height)
        self.setCurrentRow(0)
        self.show()
        self.raise_()

    def current_label(self) -> str:
        item = self.currentItem()
        return str(item.data(QtCore.Qt.ItemDataRole.UserRole)) if item is not None else ""

    def move_selection(self, delta: int):
        row = self.currentRow()
        self.setCurrentRow(max(0, min(self.count() - 1, row + delta)))

    def hide_popup(self):
        self.hide()

    def keyPressEvent(self, event):
        if event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter, QtCore.Qt.Key.Key_Tab):
            self.accepted.emit()
            return
        if event.key() == QtCore.Qt.Key.Key_Escape:
            self.hide_popup()
            return
        super().keyPressEvent(event)


@designer_form
class _TranscriptView(QtWidgets.QTextBrowser, QtGui.QTextObjectInterface):
    """Read-only transcript that can host real widgets (chat bubbles).

    PyQt6 only dispatches ``intrinsicSize``/``drawObject`` when the handler
    object also inherits ``QTextObjectInterface``, so the view implements both
    the widget and the document-object interface.
    """

    USER_OBJECT_TYPE = int(QtGui.QTextFormat.ObjectTypes.UserObject) + 10
    # Custom QTextFormat property carrying the widget itself.
    WIDGET_PROPERTY = int(QtGui.QTextFormat.Property.UserProperty) + 1
    # Inline object height, stored on the format (also a user property).
    HEIGHT_PROPERTY = int(QtGui.QTextFormat.Property.UserProperty) + 2
    WIDTH_PROPERTY = int(QtGui.QTextFormat.Property.UserProperty) + 3

    def __init__(self, parent=None):
        super().__init__(parent)
        # Ctrl+C should copy selected text from the chat transcript without
        # triggering the workbench's global copy action.
        self.setShortcutEnabled(QtGui.QKeySequence.StandardKey.Copy, True)
        self._interfaces = {}
        try:
            self.document().documentLayout().registerHandler(self.USER_OBJECT_TYPE, self)
        except Exception:
            logger.exception("Не удалось зарегистрировать обработчик объектов в чате")

    def register_widget(self, widget: QtWidgets.QWidget):
        widget.setParent(self)
        widget.hide()
        self._interfaces[id(widget)] = _WidgetDocumentInterface(widget)

    def _widget_from(self, fmt):
        widget = fmt.property(self.WIDGET_PROPERTY)
        return widget if isinstance(widget, QtWidgets.QWidget) else None

    def intrinsicSize(self, doc, posInDocument, fmt):
        widget = self._widget_from(fmt)
        if widget is None:
            return QtCore.QSizeF(1, 1)
        interface = self._interfaces.get(id(widget)) or _WidgetDocumentInterface(widget)
        self._interfaces[id(widget)] = interface
        return interface.intrinsicSize(doc, posInDocument, fmt)

    def drawObject(self, painter, rect, doc, posInDocument, fmt):
        widget = self._widget_from(fmt)
        if widget is None:
            return
        interface = self._interfaces.get(id(widget)) or _WidgetDocumentInterface(widget)
        self._interfaces[id(widget)] = interface
        interface.drawObject(painter, rect, doc, posInDocument, fmt)

@designer_form
class _ComposerInput(QtWidgets.QPlainTextEdit):
    """Auto-growing multi-line input (Enter sends, Shift+Enter inserts a line)."""

    submitted = QtCore.pyqtSignal()
    files_dropped = QtCore.pyqtSignal(object)

    def dragEnterEvent(self, event):
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.setDropAction(QtCore.Qt.DropAction.CopyAction)
            event.accept()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.setDropAction(QtCore.Qt.DropAction.CopyAction)
            event.accept()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            event.setDropAction(QtCore.Qt.DropAction.CopyAction)
            event.accept()
            self.files_dropped.emit(paths)
        else:
            super().dropEvent(event)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("aiInput")
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setPlaceholderText("Сообщение")
        self.setTabChangesFocus(True)
        self.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        # About 30% shorter than the previous 56–210 field, still one line tall.
        self._min_height = 39
        self._max_height = 147
        self.setFixedHeight(self._min_height)
        self.textChanged.connect(self._autosize)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width() and hasattr(self, "_max_height"):
            self._autosize()

    def _autosize(self):
        block = self.document().begin()
        doc_height = 2 * self.document().documentMargin()
        while block.isValid() and doc_height < self._max_height:
            doc_height += max(1, block.layout().lineCount()) * self.fontMetrics().lineSpacing()
            block = block.next()
        margins = self.contentsMargins()
        wanted = int(doc_height) + margins.top() + margins.bottom() + 6
        wanted = max(self._min_height, min(self._max_height, wanted))
        if wanted != self.height():
            self.setFixedHeight(wanted)
            # Keep the composer anchored to the bottom while it grows.
            self.updateGeometry()

    def keyPressEvent(self, event):
        if event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
            if event.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
                return
            if event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier:
                super().keyPressEvent(event)
                return
            self.submitted.emit()
            return
        super().keyPressEvent(event)


@designer_form
class _RoundActionButton(QtWidgets.QAbstractButton):
    """Circular action button painted by hand (send / stop).

    QSS ``border-radius`` on a QToolButton did not round the background here,
    so the send button looked like a blue square. Painting the circle directly
    is deterministic on Windows.
    """

    def __init__(self, icon_name: str, tooltip: str = "", diameter: int = 30,
                 accent: bool = True, parent=None):
        super().__init__(parent)
        self._icon_name = icon_name
        self._accent = accent
        self.setFixedSize(diameter, diameter)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        rect = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        from design.colors import workbench_accent
        palette = self.palette()
        if not self.isEnabled():
            background = palette.text().color()
            background.setAlpha(22)
            text_color = palette.text().color()
            text_color.setAlpha(130)
        else:
            background = QtGui.QColor(workbench_accent() if self._accent else "#D66759")
            if self.underMouse():
                background = background.lighter(112)
            text_color = QtGui.QColor("#201B18" if background.lightness() > 145 else "#FFFFFF")
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(background)
        painter.drawEllipse(rect)
        icon_rect = QtCore.QRect(0, 0, 16, 16)
        icon_rect.moveCenter(self.rect().center())
        line_icon(self._icon_name, text_color).paint(painter, icon_rect)

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)


@designer_form
class _ContextChip(QtWidgets.QToolButton):
    """Small pill in the composer toolbar (file / selection / problems)."""

    def __init__(self, text: str, tip: str, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setToolTip(tip)
        self.setCheckable(True)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setObjectName("aiChip")
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)


@designer_form
class AIAgentPanel(QtWidgets.QWidget):
    """Chat panel for the Kvelyra AI agent (DeepSeek Harness style)."""

    # Emitted (tool name, short arguments) whenever the model calls an MCP tool.
    _tool_called = QtCore.pyqtSignal(str, str)
    _approval_requested = QtCore.pyqtSignal(object, object, object, object, object)
    _ui_tool_requested = QtCore.pyqtSignal(object, object, object, object)
    # Emitted after the project session index (list of chats) changed.
    sessions_changed = QtCore.pyqtSignal()

    def __init__(self, main_window=None, parent=None):
        super().__init__(parent or main_window)
        self.main_window = main_window
        self.setObjectName("aiAgentPanel")
        self._history: List[AIMessage] = []
        self._worker: Optional[AIWorker] = None
        self._quick_result = None
        self._models_worker: Optional[_ModelsWorker] = None
        self._current_answer: List[str] = []
        self._stream_open = False
        self._preview_text = ""
        self._preview_timer = QtCore.QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(60)
        self._preview_timer.timeout.connect(self._paint_preview)
        self._progress = None
        self._round = 0
        self._request_time = None
        # Queued prompts, connected MCP clients and added bubbles.
        self._queue: list = []
        self._mcp_clients: dict = {}
        self._attachments = []
        self._bubbles: list = []
        self._last_request = None
        self._history_before_request = 0
        self._reasoning_chars = 0
        self._session_root = None
        self._run_record = None
        self._task_card = None
        self._save_run_timer = QtCore.QTimer(self)
        self._save_run_timer.setSingleShot(True)
        self._save_run_timer.setInterval(1200)
        self._save_run_timer.timeout.connect(self.save_chat_session)
        self._active_session_id = None
        self._session_records: List[dict] = []
        self._loaded_session_preferences = False
        self._session_stats: Optional[dict] = None
        self._live_stats = None
        self._draft_tokens = 0
        self._draft_timer = QtCore.QTimer(self)
        self._draft_timer.setSingleShot(True)
        self._draft_timer.setInterval(180)
        self._draft_timer.timeout.connect(self._count_draft)
        self._activity_label: Optional[QtWidgets.QLabel] = None
        self._tool_called.connect(self._on_tool_called)
        self._approval_requested.connect(self._on_approval_requested)
        self._ui_tool_requested.connect(self._on_ui_tool_requested)
        self._build()
        self._planner_timer = QtCore.QTimer(self)
        self._planner_timer.timeout.connect(self._wake_planner)
        self._planner_timer.start(15000)

    def _on_tool_called(self, name: str, arguments: str):
        """MCP tool trace — one transient line while the request runs."""
        self._show_activity(f"{name}", "›")

    def _on_request_started(self):
        self._round += 1
        if self._run_record:
            self._run_record.rounds += 1
        self._discard_preview()
        if self._round == 1:
            service = getattr(self._worker, "service", None)
            if isinstance(service, AIService) and service.provider.llama is not None:
                from services.llama_runtime import runtime
                if not runtime.running(service.provider.llama):
                    self._show_activity("Загружаю модель в память · llama.cpp")
                    return
        self._show_activity("Жду ответ модели" if self._round == 1 else "Обрабатываю результаты")

    def _progress_row(self):
        if self._progress is None:
            from widgets.AgentProgress import AgentProgress
            self._progress = AgentProgress()
            self._add_message_widget(self._progress)
        return self._progress

    def _on_tool_started(self, name: str, args) -> None:
        # Public text before a tool call describes the current step. Keep it
        # separate from both hidden reasoning and the eventual final answer.
        if self._preview_text.strip():
            row = self._progress_row()
            row.note = self._preview_text
            row.refresh()
        self._discard_preview()
        self._show_activity(self._tool_line(name, args), "›")

    @staticmethod
    def _tool_line(name: str, args) -> str:
        """``read_file · lib/parser.py`` — the target, never the whole JSON."""
        if name == "lookup_tools":
            query = str(args.get("query") or "").strip()[:64] if isinstance(args, dict) else ""
            return "Ищу инструменты" + (f" · {query}" if query else "")
        if "__" in name:
            server, tool = name.split("__", 1)
            return f"MCP · {server} · {tool}"
        if name == "update_plan":
            return "Обновляет план задачи"
        if name == "compact_context":
            return "Сохраняет решения и сжимает контекст"
        if name == "delegate_task" and isinstance(args, dict):
            from services.agent_delegation import ROLES

            label = ROLES.get(str(args.get("role")), ("Подзадача", ()))[0]
            task = " ".join(str(args.get("task") or "").split())[:70]
            return f"Субагент: {label}" + (f" · {task}" if task else "")
        target = ""
        if isinstance(args, dict):
            for key in ("command", "cmd", "path", "file", "query", "pattern", "program",
                        "args", "packages", "session_id"):
                value = args.get(key)
                if value:
                    target = str(value)
                    break
        target = " ".join(target.split())
        if len(target) > 72:
            target = target[:71] + "…"
        return f"{name} · {target}" if target else str(name)

    def _on_tool_finished(self, run) -> None:
        if run.repeated:
            self._show_activity("Использую уже полученный результат")
            return
        self._progress_row().report(run)
        self._show_activity("Обрабатываю результаты")

    @staticmethod
    def _short_json(value) -> str:
        try:
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError):
            text = str(value)
        text = text or ""
        if text == "{}":
            return ""
        return text[:300] + ("…" if len(text) > 300 else "")

    # UI construction
    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())

        # Transcript: a scroll area whose content is a centered column.
        self.transcript = QtWidgets.QScrollArea()
        self.transcript.setObjectName("aiTranscript")
        self.transcript.setWidgetResizable(True)
        self.transcript.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.transcript.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        # Messages are real widgets in a vertical layout (Telegram style).
        # A QTextDocument cannot measure rich-text bubbles reliably, and plain
        # labels scroll natively inside a scroll area, so no document layout is
        # involved in positioning messages.
        self.chat = QtWidgets.QWidget()
        self.chat.setObjectName("aiChatColumn")
        self.chat.setMaximumWidth(800)
        self.messages = QtWidgets.QVBoxLayout(self.chat)
        self.messages.setContentsMargins(14, 16, 14, 16)
        self.messages.setSpacing(6)
        self.messages.addStretch(1)

        column_host = QtWidgets.QWidget()
        column_host.setObjectName("aiColumnHost")
        host_layout = QtWidgets.QHBoxLayout(column_host)
        host_layout.setContentsMargins(0, 0, 0, 0)
        host_layout.setSpacing(0)
        host_layout.addStretch()
        host_layout.addWidget(self.chat, 100)
        host_layout.addStretch()
        self.transcript.setWidget(column_host)
        root.addWidget(self.transcript, 1)

        # The transcript opens on the last message: the pin stays active until
        # the user scrolls up by hand, so the *first* render (session restore,
        # startup) does not stay at the top of a long conversation.
        self._pin_transcript_end = True
        self._pinning_transcript = False
        self.transcript.verticalScrollBar().valueChanged.connect(self._on_transcript_scrolled)

        # No quick-action button grid: the secondary actions live in the
        # right-click menu (see _show_context_menu) to keep the panel quiet.
        root.addWidget(self._build_composer())

        self._append_welcome()
        self._welcome_visible = True
        self.refresh_status()
        try:
            self._refresh_menus()
        except Exception:
            logger.exception("Не удалось построить меню модели/контекста")
        # A saved "project" scope with no project open would silently fall back
        # to the editor folder; normalise it at construction time.
        try:
            self.sync_scope_with_project()
        except Exception:
            logger.exception("Не удалось согласовать контекст с проектом")

    # Context menu (right click)
    def _build_context_menu(self) -> QtWidgets.QMenu:
        """Actions that used to be buttons, now on right click."""
        menu = QtWidgets.QMenu(self)
        menu.setObjectName("aiContextMenu")
        menu.setMinimumWidth(300)

        quick = menu.addMenu("Быстрые действия")
        quick.setObjectName("aiContextMenu")
        for label, prompt in QUICK_ACTIONS:
            action = quick.addAction(label)
            action.setToolTip(prompt)
            action.triggered.connect(lambda _=False, p=prompt: self.send_with_context(p))

        menu.addSeparator()
        act_stop = menu.addAction("Остановить ответ")
        act_stop.setEnabled(self._worker is not None or self._team_is_busy())
        act_stop.triggered.connect(self.stop_request)

        status = menu.addAction("Ход задачи")
        status.setEnabled(self._run_record is not None)
        status.triggered.connect(self.show_run_status)
        resume = menu.addAction("Продолжить задачу")
        resume.setEnabled(bool(self._run_record and self._run_record.resumable and not self._worker))
        resume.triggered.connect(self.resume_task)

        act_retry = menu.addAction("Повторить запрос")
        act_retry.setEnabled(getattr(self, "_last_request", None) is not None
                             and self._worker is None)
        act_retry.triggered.connect(self.regenerate_last)

        act_copy = menu.addAction("Скопировать последний ответ")
        act_copy.setEnabled(bool("".join(self._current_answer)))
        act_copy.triggered.connect(self.copy_last_answer)

        act_apply = menu.addAction("Применить код из ответа")
        act_apply.setEnabled(bool(extract_code_blocks("".join(self._current_answer))))
        act_apply.triggered.connect(self.apply_last_code)

        act_export = menu.addAction("Экспортировать диалог…")
        act_export.setEnabled(bool(self.transcript_text().strip()))
        act_export.triggered.connect(self.export_conversation)

        act_mcp = menu.addAction("Инструменты MCP…")
        act_mcp.triggered.connect(self._show_mcp)

        sessions = menu.addMenu("Сессии проекта")
        sessions.setObjectName("aiContextMenu")
        create_session = sessions.addAction("＋  Новый диалог")
        create_session.triggered.connect(self.clear_conversation)
        sessions.addSeparator()
        for item in self._read_session_index():
            session_id = str(item.get("id") or "")
            action = sessions.addAction(str(item.get("title") or "Новый диалог")[:48])
            action.setCheckable(True)
            action.setChecked(session_id == getattr(self, "_active_session_id", None))
            action.setToolTip(str(item.get("updated_at") or ""))
            action.triggered.connect(
                lambda _=False, sid=session_id: self.switch_chat_session(sid))
        sessions.setEnabled(self._session_path() is not None)

        if self.main_window is not None:
            menu.addSeparator()
            journals = menu.addAction("Журналы команды…")
            journals.triggered.connect(lambda: self._show_team_archive("show_journals"))
            snapshots = menu.addAction("Снимки команды…")
            snapshots.triggered.connect(lambda: self._show_team_archive("show_snapshots"))
            available = self._project_root() is not None
            journals.setEnabled(available)
            snapshots.setEnabled(available)

        team = self._agent_team_tab()
        edits = list(getattr(team, "_edits", []) or []) if team is not None else []
        changes = menu.addAction(f"Изменения ({len(edits)})…" if edits else "Изменения…")
        changes.setEnabled(bool(edits) and getattr(team, "_applying", None) is None)
        if team is not None:
            changes.triggered.connect(team._show_changes)

        if self.pending_count():
            if self._worker is None:
                menu.addAction("Продолжить очередь").triggered.connect(self._drain_queue)
            act_clear_queue = menu.addAction(f"Очистить очередь ({self.pending_count()})")
            act_clear_queue.triggered.connect(self.clear_queue)

        menu.addSeparator()
        ctx = menu.addMenu("Контекст запроса")
        ctx.setObjectName("aiContextMenu")
        for box, label, tip in (
            (self.include_file, "Текущий файл", "Прикреплять содержимое файла"),
            (self.include_selection, "Выделение / строка", "Прикреплять выделенный фрагмент"),
            (self.include_problems, "Проблемы проекта", "Прикреплять список проблем"),
        ):
            action = ctx.addAction(label)
            action.setCheckable(True)
            action.setChecked(box.isChecked())
            action.setToolTip(tip)
            action.toggled.connect(box.setChecked)

        menu.addSeparator()
        act_clear = menu.addAction("Новый диалог")
        act_clear.triggered.connect(self.clear_conversation)
        act_settings = menu.addAction("Настройки ИИ-агента…")
        act_settings.triggered.connect(self._open_settings)
        return menu

    def _agent_team_tab(self):
        """The workspace that owns this chat, when the agent tab is open."""
        parent = self.parent()
        while parent is not None:
            if type(parent).__name__ == "AgentTeamTab":
                return parent
            parent = parent.parent()
        window = self.main_window
        find = getattr(window, "_find_special_tab", None)
        if not callable(find):
            return None
        found = find("agentTeam")
        if not found:
            return None
        group, index = found
        widget = group.widget(index)
        if type(widget).__name__ != "AgentTeamTab":
            return None
        return widget

    def _show_team_archive(self, action_name: str):
        window = self.main_window
        find = getattr(window, "_find_special_tab", None)
        if not callable(find):
            return
        self._open_agent_team(background=True)
        existing = find("agentTeam")
        if existing is None:
            self._append_notice("Вкладка команды недоступна.", "warn")
            return
        group, index = existing
        getattr(group.widget(index), action_name)()

    def _show_sessions_menu(self):
        menu = QtWidgets.QMenu(self)
        for item in self._read_session_index():
            key = str(item.get("id") or "")
            action = menu.addAction(str(item.get("title") or "Новый диалог")[:48])
            action.triggered.connect(lambda checked=False, k=key: self.switch_chat_session(k))
        if menu.isEmpty():
            menu.addAction("Нет сохранённых диалогов").setEnabled(False)
        menu.exec(QtGui.QCursor.pos())
        menu.deleteLater()

    def _show_context_menu(self, global_pos: QtCore.QPoint):
        menu = self._build_context_menu()
        menu.exec(global_pos)
        menu.deleteLater()

    def contextMenuEvent(self, event):
        self._show_context_menu(event.globalPos())
        event.accept()

    def _build_header(self) -> QtWidgets.QWidget:
        header = QtWidgets.QFrame()
        header.setObjectName("aiHeader")
        try:
            from app.ui_scale import scale_px
            header.setFixedHeight(scale_px(48))
        except Exception:  # noqa: BLE001 - headless/tests
            header.setFixedHeight(48)
        layout = QtWidgets.QHBoxLayout(header)
        layout.setContentsMargins(12, 0, 8, 0)
        layout.setSpacing(6)

        layout.addWidget(AgentMark(small=True))
        title = QtWidgets.QLabel("Агент")
        title.setObjectName("aiHeaderTitle")
        self.header_title = title
        layout.addWidget(title)

        # Quiet marker shown only while the Socratic mode is active.
        self.mode_badge = QtWidgets.QLabel("наставник")
        self.mode_badge.setObjectName("aiModeBadge")
        self.mode_badge.setToolTip("Агент ведёт вопросами и не выдаёт готовое решение")
        self.mode_badge.hide()
        layout.addWidget(self.mode_badge)
        layout.addStretch(1)

        self.status_dot = IconLabel(14)
        self.status_dot.setObjectName("aiStatusDot")
        layout.addWidget(self.status_dot)

        # A single "more" button opens the same right-click menu, so the panel
        # keeps only one visible control besides the composer.
        self.more_btn = self._icon_button("more", "Действия ИИ-агента")
        self.more_btn.clicked.connect(
            lambda: self._show_context_menu(self.more_btn.mapToGlobal(QtCore.QPoint(0, self.more_btn.height())))
        )
        if hasattr(self.main_window, "workspace_path"):
            from widgets.FocusWorkbench import tool
            self.new_chat_button = tool(header, "add", "Новый диалог", self.clear_conversation)
            layout.addWidget(self.new_chat_button)
            history = tool(header, "history", "История диалогов", self._show_sessions_menu)
            self.history_button = history
            layout.addWidget(history)
        layout.addWidget(self.more_btn)
        if hasattr(self.main_window, "workspace_path"):
            layout.addWidget(tool(header, "close", "Закрыть агента", lambda: self.main_window.focus_deck.dismiss()))

        # Kept for API compatibility with callers that hide the settings entry.
        self.settings_btn = self.more_btn
        self.clear_btn = self.more_btn
        return header

    def _icon_button(self, icon_name, tip):
        button = QtWidgets.QToolButton()
        button.setObjectName("aiIconButton")
        button.setIcon(codicon_icon(icon_name, 16, "#A0A0A2"))
        button.setIconSize(QtCore.QSize(16, 16))
        button.setFixedSize(24, 24)
        button.setToolTip(tip)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        button.setAutoRaise(True)
        button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        return button

    def _picker(self, name, icon, title):
        button = QtWidgets.QToolButton(self.composer)
        button.setObjectName(name)
        button.setProperty("picker", True)
        button.setIcon(line_icon(icon))
        button.setIconSize(QtCore.QSize(15, 15))
        button.setAccessibleName(title)
        button.setToolTip(title)
        button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        menu = QtWidgets.QMenu(button)
        menu.setObjectName("agentPickerMenu")
        menu.setTitle(title)
        menu.setToolTipsVisible(True)
        button.setMenu(menu)
        return button, menu

    def _build_composer(self) -> QtWidgets.QWidget:
        """One prompt with per-message controls and a separate permissions row."""
        from services.agent_tools import ACCESS_MODES

        wrapper = QtWidgets.QWidget()
        wrapper.setObjectName("aiComposerWrap")
        outer_layout = QtWidgets.QVBoxLayout(wrapper)
        outer_layout.setContentsMargins(12, 6, 12, 10)
        outer_layout.setSpacing(4)

        card_row = QtWidgets.QWidget()
        card_row.setObjectName("aiComposerRow")
        wrap_layout = QtWidgets.QHBoxLayout(card_row)
        wrap_layout.setContentsMargins(0, 0, 0, 0)
        wrap_layout.setSpacing(0)
        wrap_layout.addStretch(1)

        self.composer = QtWidgets.QFrame()
        self.composer.setObjectName("aiComposer")
        self.composer.setMaximumWidth(772)
        box = QtWidgets.QVBoxLayout(self.composer)
        box.setContentsMargins(9, 9, 9, 6)
        box.setSpacing(4)

        self.input = _ComposerInput(self.composer)
        self.input.setObjectName("aiComposerInput")
        self.input.setPlaceholderText("Спросить агента…")
        self.input.setAccessibleName("Запрос агенту")
        self.input.setToolTip("Enter — отправить · Shift+Enter — новая строка")
        self.input.submitted.connect(self.send_message)
        self.input.files_dropped.connect(self._attach_files)
        self.input.textChanged.connect(self._on_composer_text_changed)
        self.input.installEventFilter(self)
        self.input.customContextMenuRequested.connect(
            lambda pos: self._show_context_menu(self.input.mapToGlobal(pos))
        )
        self.attachment_layout = QtWidgets.QVBoxLayout()
        self.attachment_layout.setSpacing(2)
        box.addLayout(self.attachment_layout)
        entry = QtWidgets.QHBoxLayout()
        entry.setSpacing(4)
        prompt = QtWidgets.QLabel("›")
        prompt.setObjectName("agentPromptMarker")
        prompt.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        prompt.setFixedHeight(28)
        entry.addWidget(prompt, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        entry.addWidget(self.input, 1)
        box.addLayout(entry)
        # Inline completion for "/" commands and "@" mentions.
        self.completion = _CompletionPopup(self)
        self.completion.accepted.connect(self._accept_completion)

        attach = QtWidgets.QToolButton(self.composer)
        attach.setObjectName("aiAttachButton")
        attach.setIcon(line_icon("paperclip"))
        attach.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        attach.setAccessibleName("Прикрепить файлы")
        attach.setToolTip("Прикрепить фото или документ")
        attach.clicked.connect(self._choose_attachments)
        entry.addWidget(attach, 0, QtCore.Qt.AlignmentFlag.AlignTop)

        # Context flags stay available to the code, but no longer occupy the
        # composer: they are toggled from the right-click menu.
        self.include_file = _ContextChip("Файл", "Прикрепить содержимое текущего файла")
        self.include_selection = _ContextChip("Выделение", "Прикрепить выделенный фрагмент")
        self.include_problems = _ContextChip("Проблемы", "Прикрепить список проблем проекта")
        for chip in (self.include_file, self.include_selection, self.include_problems):
            chip.hide()

        self.stop_btn = _RoundActionButton("stop", "Остановить ответ (Esc)", 30, accent=False)
        self.stop_btn.setToolTip("Остановить ответ (Esc)")
        self.stop_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.stop_btn.setVisible(False)
        self.stop_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.stop_btn.clicked.connect(self.stop_request)
        entry.addWidget(self.stop_btn, 0, QtCore.Qt.AlignmentFlag.AlignTop)

        self.send_btn = _RoundActionButton("send", "Отправить (Enter)", 30, accent=True)
        self.send_btn.setToolTip("Отправить (Enter)")
        self.send_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.send_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.send_btn.clicked.connect(self.send_message)
        entry.addWidget(self.send_btn, 0, QtCore.Qt.AlignmentFlag.AlignTop)

        divider = QtWidgets.QFrame()
        divider.setObjectName("agentPromptRule")
        divider.setFixedHeight(1)
        box.addWidget(divider)
        self.model_btn, self._model_menu = self._picker("aiModelButton", "model", "Модель")
        self.mode_btn, self._mode_menu = self._picker("aiModeButton", "code", "Режим работы")
        self.reasoning_btn, self._reasoning_menu = self._picker(
            "aiReasoningButton", "reasoning", "Уровень размышлений")
        toolbar = QtWidgets.QHBoxLayout()
        toolbar.setSpacing(2)
        toolbar.addWidget(self.model_btn)
        toolbar.addStretch(1)
        toolbar.addWidget(self.mode_btn)
        toolbar.addWidget(self.reasoning_btn)
        box.addLayout(toolbar)

        self.scope_btn, self._scope_menu = self._picker("aiScopeButton", "context", "Контекст запроса")
        self.access_button, menu = self._picker("aiAccessMode", "private", "Разрешения агента")
        group = QtGui.QActionGroup(menu)
        group.setExclusive(True)
        self._access_actions = {}
        for key, label in ACCESS_MODES.items():
            action = menu.addAction(label)
            action.setCheckable(True)
            group.addAction(action)
            action.triggered.connect(lambda checked=False, mode=key: self._change_access_mode(mode))
            self._access_actions[key] = action
        menu.aboutToShow.connect(self._sync_access_button)
        self._sync_access_button()
        options = QtWidgets.QHBoxLayout()
        options.setSpacing(2)
        options.addWidget(self.access_button)
        options.addStretch(1)
        options.addWidget(self.scope_btn)
        box.addLayout(options)
        self.composer.installEventFilter(self)

        self.status_label = QtWidgets.QLabel("")
        self.status_label.setObjectName("aiStatusLine")
        self.status_label.setWordWrap(True)
        self.status_label.setVisible(False)
        outer_layout.addWidget(card_row)
        outer_layout.addWidget(self.status_label)

        # Queued-message hint (only visible while a queue exists).
        self.queue_chip = QtWidgets.QPushButton("")
        self.queue_chip.clicked.connect(lambda: self._drain_queue() if self._worker is None else None)
        self.queue_chip.setObjectName("aiQueueChip")
        self.queue_chip.setVisible(False)
        outer_layout.addWidget(self.queue_chip)

        wrap_layout.addWidget(self.composer, 100)
        wrap_layout.addStretch(1)

        self.stats_label = QtWidgets.QLabel("")
        self.stats_label.setObjectName("aiStatsLine")
        self.stats_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignHCenter)
        self.stats_label.setAccessibleName("Расход токенов")
        self.stats_label.setWordWrap(False)
        self.stats_label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self.stats_label.setVisible(False)
        outer_layout.addWidget(self.stats_label)
        return wrapper

    # Status / configuration
    def _wake_planner(self):
        from widgets.AgentPlanner import AgentPlanner
        from services.team_cache import TeamCache
        import time

        window = self.main_window
        find = getattr(window, "_find_special_tab", None)
        if not callable(find) or self._worker or find("agentTeam") or not window.extension_enabled("ai"):
            return
        project = self._project_root()
        directory = AgentPlanner.cache_dir()
        if not project or not (directory / "team.sqlite3").is_file():
            return
        cache = getattr(self, "_scheduled_cache", None)
        if cache is None:
            self._scheduled_cache = cache = TeamCache(directory)
        for job in cache.jobs(project):
            if job["state"] == "queued" and job["due"] <= time.time() and (
                not job["required_file"] or (Path(project) / job["required_file"]).is_file()
            ):
                self._open_agent_team(background=True)
                return

    def _open_agent_team(self, *, background=False):
        from widgets.AgentTeamTab import AgentTeamTab

        window = self.main_window
        if window is None:
            return
        editor = self._editor_for_chat()
        if getattr(editor, "file_path", None) or getattr(editor, "current_file_path", None):
            self._workspace_source_editor = editor
        if hasattr(window, "focus_deck"):
            window.focus_deck.open_agent(background)
            if not background:
                QtCore.QTimer.singleShot(0, self.refresh_status)
            return
        existing = window._find_special_tab("agentTeam")
        if existing is not None:
            group, index = existing
        else:
            group = window.active_tab_widget
            tab = AgentTeamTab(self, group)
            index = group.addTab(tab, "ИИ-агент")
        if background:
            return
        window._set_active_group(group)
        group.setCurrentIndex(index)
        group.widget(index).idea.setFocus()
        QtCore.QTimer.singleShot(0, self.refresh_status)

    def _record_team_message(self, role, text):
        self._clear_welcome()
        self._history.append(AIMessage(role, text))
        if role == "user":
            self._append_user(text)
        else:
            self._current_answer[:] = [text]
            self._append_assistant(text, mark_thinking=False)
        self.save_chat_session()

    def _stop_agent_team(self):
        window = self.window()
        find_tab = getattr(window, "_find_special_tab", None)
        existing = find_tab("agentTeam") if find_tab is not None else None
        if existing is not None:
            group, index = existing
            group.widget(index).stop()

    def _service(self) -> AIService:
        from utils.settings_manager import get_settings_manager
        settings = get_settings_manager().get_all_settings()
        profile = self._active_profile()
        if profile is not None:
            from services.ai_connections import profile_connection
            settings.update(profile_connection(settings, profile))
            profile_prompt = str(profile.get("system_prompt") or "").strip()
            base_prompt = str(settings.get("ai_system_prompt") or "").strip()
            if profile_prompt:
                settings["ai_system_prompt"] = "\n\n".join(
                    part for part in (base_prompt, profile_prompt) if part)
        from services.ai_connections import service_config
        return AIService(config=service_config(settings))

    def _active_profile(self):
        from utils.settings_manager import get_settings_manager
        settings = get_settings_manager().get_all_settings()
        profile_id = str(settings.get("ai_active_profile") or "")
        profiles = settings.get("ai_profiles") or []
        return next((item for item in profiles if isinstance(item, dict)
                     and str(item.get("id") or "") == profile_id), None)

    # MCP
    def _mcp_enabled(self) -> bool:
        from utils.settings_manager import get_settings_manager
        try:
            return bool(get_settings_manager().get_setting("ai_mcp_enabled", True))
        except Exception:
            return True

    def _mcp_server_configs(self) -> List[MCPServerConfig]:
        """Configured MCP servers (parsing only — cheap, safe on the UI thread)."""
        from utils.settings_manager import get_settings_manager
        sm = get_settings_manager()
        if not sm.get_setting("ai_mcp_enabled", True):
            return []
        try:
            servers = parse_servers(sm.get_setting("ai_mcp_servers", ""))
        except Exception as exc:  # noqa: BLE001
            logger.warning("MCP config: %s", exc)
            self._append_step(f"Конфигурация MCP некорректна: {exc}", "!")
            return []
        return [s for s in servers if s.enabled]

    def _project_root(self) -> Optional[str]:
        """Root of the open project, or None when nothing is open."""
        window = self.window()
        project = getattr(window, "current_project", None)
        root = getattr(project, "root_path", None) if project else None
        if root and Path(str(root)).is_dir():
            return str(Path(str(root)))
        return None

    def _access_mode(self):
        from services.agent_tools import normalize_access_mode
        from utils.settings_manager import get_settings_manager
        return normalize_access_mode(get_settings_manager().get_setting("ai_access_mode", "full"))

    def _sync_access_button(self):
        from services.agent_tools import ACCESS_MODES, ACCESS_SHORT
        mode = self._access_mode()
        label = {"full": "Полный доступ", "read_only": "Только чтение"}.get(mode, ACCESS_SHORT[mode])
        self._set_button_label(self.access_button, label)
        self._fit_composer_buttons()
        self.access_button.setToolTip("Разрешения агента: " + ACCESS_MODES[mode] +
                                      ". Изменения применяются со следующего запроса.")
        for key, action in self._access_actions.items():
            action.setChecked(key == mode)

    def _change_access_mode(self, mode):
        from utils.settings_manager import get_settings_manager
        sm = get_settings_manager()
        sm.settings["ai_access_mode"] = mode
        sm.save_settings()
        self._sync_access_button()

    def _build_local_tools(self, should_stop=None, *, full_access=False, background=False):
        """Project tools (files, terminal, apps) for the agent."""
        from services.agent_tools import LocalToolbox
        from utils.settings_manager import get_settings_manager
        sm = get_settings_manager()
        toolbox = LocalToolbox(
            self._project_root(),
            confirm=self._request_tool_approval,
            allow_write=full_access or bool(sm.get_setting("ai_allow_file_edits", True)),
            allow_commands=full_access or bool(sm.get_setting("ai_allow_commands", True)),
            access_mode="full" if full_access else self._access_mode(),
            ui_action=lambda kind, payload: self._request_ui_tool(
                kind, {**payload, **({"_background": True} if (full_access or background) and kind.startswith("browser_") else {})},
                should_stop),
            should_stop=should_stop,
            clean_temp_files=bool(sm.get_setting("ai_cleanup_temp_files", True)),
        )
        toolbox.background = full_access or background
        return toolbox

    def _request_ui_tool(self, kind: str, payload: dict, should_stop=None) -> str:
        """Run editor and tab operations on Qt's UI thread."""
        import threading
        event = threading.Event()
        result = {"value": "", "error": ""}
        try:
            self._ui_tool_requested.emit(kind, payload, event, result)
        except RuntimeError:
            raise RuntimeError("Окно редактора уже закрыто.") from None
        from time import monotonic

        deadline = monotonic() + 180
        while not event.wait(0.15):
            if should_stop and should_stop():
                result["cancelled"] = True
                raise RuntimeError("Запрос остановлен.")
            if monotonic() >= deadline:
                result["cancelled"] = True
                raise RuntimeError("Редактор не ответил на запрос агента вовремя.")
        if result.get("error"):
            raise RuntimeError(result["error"])
        value = result.get("value")
        if kind in {"read_buffer", "buffer_revision"} and isinstance(value, dict):
            return value
        return str(value or "Готово.")

    @staticmethod
    def _editor_page(document, first, count, column, characters):
        block = document.findBlockByNumber(first - 1)
        if not block.isValid() or column >= block.length():
            return {"page": "", "more": False}
        start = block.position() + column
        if "\udc00" <= document.characterAt(start) <= "\udfff":
            return {"page": "", "more": False}
        following = document.findBlockByNumber(first - 1 + count) if count else None
        end = document.characterCount() - 1
        if following is not None and following.isValid():
            end = following.position()
        end = min(end, start + characters)
        if "\udc00" <= document.characterAt(end) <= "\udfff":
            end -= 1
        cursor = QtGui.QTextCursor(block)
        cursor.setPosition(start)
        cursor.setPosition(end, QtGui.QTextCursor.MoveMode.KeepAnchor)
        return {"page": cursor.selectedText().replace("\u2029", "\n"),
                "more": cursor.position() < document.characterCount() - 1}

    @staticmethod
    def _editor_context(editor, characters=12_000):
        text_editor = getattr(editor, "editor", None)
        if text_editor is not None and hasattr(text_editor, "document"):
            page = AIAgentPanel._editor_page(text_editor.document(), 1, 0, 0, characters)
            return page["page"] + ("\n… [Остальные строки доступны через read_file.]"
                                   if page["more"] else "")
        return str(editor.get_code() or "")[:characters] if hasattr(editor, "get_code") else None

    @staticmethod
    def _selection_context(cursor):
        if not cursor.hasSelection():
            return None
        start = cursor.selectionStart()
        end = min(cursor.selectionEnd(), start + 12_000)
        if "\udc00" <= cursor.document().characterAt(end) <= "\udfff":
            end -= 1
        preview = QtGui.QTextCursor(cursor)
        preview.setPosition(start)
        preview.setPosition(end, QtGui.QTextCursor.MoveMode.KeepAnchor)
        text = preview.selectedText().replace("\u2029", "\n")
        if end < cursor.selectionEnd():
            text += "\n… [Выделение сокращено.]"
        return text

    def _on_ui_tool_requested(self, kind, payload, event, result):
        """Open project files or apply an exact edit on the UI thread."""
        def same_path(left, right):
            import os
            try:
                return os.path.normcase(os.path.abspath(str(left))) == \
                    os.path.normcase(os.path.abspath(str(right)))
            except (OSError, TypeError, ValueError):
                return str(left) == str(right)

        pending = False

        def complete(value=None, *, error=""):
            try:
                if error:
                    result["error"] = error
                else:
                    result["value"] = json.dumps(value, ensure_ascii=False, default=str)
            finally:
                event.set()

        try:
            if result.get("cancelled"):
                return
            window = self.main_window
            if window is None:
                raise RuntimeError("Окно редактора недоступно.")
            if kind.startswith("browser_") and payload.pop("_background", False):
                from app.agent_workbench import background_browser_window
                window = background_browser_window(window)
            path = str((payload or {}).get("path") or "")
            if kind == "workspace_state":
                from dataclasses import asdict
                explorer = getattr(window, "file_explorer", None)
                explorer_state = {}
                if explorer is not None:
                    model = explorer.model
                    explorer_state["root"] = model.filePath(explorer.rootIndex())
                    explorer_state["selected"] = [
                        model.filePath(index) for index in explorer.selectedIndexes()
                        if index.column() == 0
                    ]
                browsers = []
                for group in window.editor_groups():
                    for index in range(group.count()):
                        widget = group.widget(index)
                        if widget.property("pyscribeSpecial") == "browser":
                            for tab_index in range(widget.tabs.count()):
                                tab = widget.tabs.tabData(tab_index)
                                view = getattr(tab, "view", None)
                                browsers.append({
                                    "tab": tab_index + 1,
                                    "title": widget.tabs.tabText(tab_index),
                                    "url": view.url().toString(QtCore.QUrl.UrlFormattingOption.RemoveUserInfo) if view else "",
                                    "active": tab_index == widget.tabs.currentIndex(),
                                    "loading": view.page().isLoading() if view else False,
                                })
                panel = getattr(window, "intelligence_panel", None)
                analysis = getattr(panel, "analysis", None)
                analysis_state = {"available": analysis is not None}
                if analysis is not None:
                    analysis_state["issues"] = [asdict(issue) for issue in analysis.issues[:10]]
                    analysis_state["files_count"] = len(analysis.files)
                    analysis_state["issues_count"] = len(analysis.issues)
                active_group = getattr(window, "active_tab_widget", None)
                active_tab = active_group.currentWidget() if active_group is not None else None
                tab_title = active_group.tabText(active_group.currentIndex()) \
                    if active_group is not None and active_group.currentIndex() >= 0 else ""
                result["value"] = json.dumps({
                    "project_root": self._project_root(),
                    "explorer": explorer_state, "browser_tabs": browsers,
                    "analysis": analysis_state,
                    "workbench": {
                        "sidebar_visible": bool(getattr(window, "sidebar_visible", False)),
                        "terminal_visible": bool(getattr(window, "terminal_visible", False)),
                        "active_panel": getattr(getattr(window, "activity_bar", None),
                                                "active_sidebar_key", None),
                        "active_tab": tab_title,
                        "active_file": str(getattr(active_tab, "file_path", "") or ""),
                    },
                }, ensure_ascii=False, default=str)
            elif kind == "browser_navigate":
                result["value"] = self._navigate_browser(window, payload.get("url"))
            elif kind == "analysis_refresh":
                panel = getattr(window, "intelligence_panel", None)
                engine = getattr(panel, "engine", None)
                if engine is None or not window.extension_enabled("intelligence"):
                    raise RuntimeError("Анализатор проекта недоступен.")
                if window._analysis_disabled(engine):
                    raise RuntimeError("Анализаторы отключены в настройках проекта.")
                panel.refresh()
                result["value"] = "Обновление анализа запущено."
            elif kind == "reload_scenario":
                panel = getattr(window, "scenario_panel", None)
                if panel is not None:
                    panel.reload_from_disk()
                    if hasattr(panel, "_notify_scenario_changed"):
                        panel._notify_scenario_changed()
                result["value"] = "Сценарий обновлён."
            elif kind == "editor_state":
                tabs = []
                for group in window.editor_groups():
                    for index in range(group.count()):
                        candidate = group.widget(index)
                        tabs.append(str(getattr(candidate, "file_path", "") or ""))
                active = AIAgentPanel._editor_for_chat(self)
                text_editor = getattr(active, "editor", None)
                state = {"open_files": tabs, "active_file": str(getattr(active, "file_path", "") or "")}
                if text_editor is not None:
                    cursor = text_editor.textCursor()
                    state.update(line=cursor.blockNumber() + 1,
                                 column=cursor.positionInBlock() + 1,
                                 selection=cursor.selectedText().replace("\u2029", "\n"))
                result["value"] = json.dumps(state, ensure_ascii=False)
            elif kind == "editor_cursor":
                active = AIAgentPanel._editor_for_chat(self)
                text_editor = getattr(active, "editor", None)
                if text_editor is None:
                    raise RuntimeError("Активная вкладка не является редактором.")
                block = text_editor.document().findBlockByNumber(int(payload["line"]) - 1)
                if not block.isValid():
                    raise RuntimeError("Строка вне документа.")
                cursor = QtGui.QTextCursor(block)
                cursor.setPosition(block.position() + min(int(payload["column"]) - 1, len(block.text())))
                text_editor.setTextCursor(cursor)
                text_editor.ensureCursorVisible()
                result["value"] = f"Курсор установлен в строку {cursor.blockNumber() + 1}, столбец {cursor.positionInBlock() + 1}."
            elif kind in {"read_buffer", "buffer_revision"}:
                editor = None
                for group in window.editor_groups():
                    for index in range(group.count()):
                        candidate = group.widget(index)
                        if same_path(getattr(candidate, "file_path", ""), path) and hasattr(candidate, "get_code"):
                            editor = candidate
                            break
                    if editor is not None:
                        break
                if editor is None:
                    result["value"] = "__NO_OPEN_EDITOR_BUFFER__"
                elif kind == "buffer_revision":
                    document = editor.editor.document()
                    result["value"] = {"document": id(document), "revision": document.revision()}
                elif "first" in payload and hasattr(editor, "editor"):
                    result["value"] = self._editor_page(
                        editor.editor.document(), payload["first"], payload["count"],
                        payload["column"], payload["characters"],
                    )
                else:
                    result["value"] = editor.get_code()
            elif kind == "replace_buffer":
                editor = None
                for group in window.editor_groups():
                    for index in range(group.count()):
                        candidate = group.widget(index)
                        if same_path(getattr(candidate, "file_path", ""), path) and hasattr(candidate, "get_code"):
                            editor = candidate
                            break
                    if editor is not None:
                        break
                if editor is None:
                    raise RuntimeError("Открытая вкладка редактора не найдена.")
                if editor.get_code() != payload.get("expected"):
                    raise RuntimeError("Содержимое вкладки изменилось. Перечитай файл.")
                updated = str(payload.get("content") or "")
                text_editor = getattr(editor, "editor", None)
                if text_editor is not None:
                    cursor = text_editor.textCursor()
                    cursor.beginEditBlock()
                    cursor.select(QtGui.QTextCursor.SelectionType.Document)
                    cursor.insertText(updated)
                    cursor.endEditBlock()
                    text_editor.setTextCursor(cursor)
                else:
                    editor.set_code(updated)
                result["value"] = f"Открытая вкладка {Path(path).name} обновлена; файл отмечен как изменённый."
            elif kind == "capture_screen":
                import base64
                screen = QtGui.QGuiApplication.primaryScreen()
                if screen is None:
                    raise RuntimeError("Экран недоступен.")
                pixmap = screen.grabWindow(0)
                if pixmap.isNull():
                    raise RuntimeError("Не удалось сделать снимок экрана.")
                buffer = QtCore.QBuffer()
                buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
                if not pixmap.save(buffer, "PNG"):
                    raise RuntimeError("Не удалось сохранить снимок экрана.")
                result["value"] = json.dumps({"__image__": base64.b64encode(bytes(buffer.data())).decode("ascii"),
                                               "media_type": "image/png"})
            elif kind == "open_file":
                editor = window.file_manager.open_text_editor(path, activate=False)
                if editor is None or not same_path(getattr(editor, "file_path", ""), path):
                    raise RuntimeError("Файл не открылся как редактируемая вкладка.")
                result["value"] = f"Открыт в редакторе: {Path(path).name}"
            elif kind == "edit_file":
                requested_root = payload.get("_project_root")
                if requested_root is not None and not same_path(requested_root, self._project_root() or ""):
                    raise RuntimeError("Активный проект сменился. Правка отменена.")
                # If the file is open, update its unsaved editor buffer so the
                # visible tab never goes stale behind a disk write.
                editor = None
                for group in window.editor_groups():
                    for index in range(group.count()):
                        candidate = group.widget(index)
                        if same_path(getattr(candidate, "file_path", ""), path) and hasattr(candidate, "get_code"):
                            editor = candidate
                            break
                    if editor is not None:
                        break
                if editor is None:
                    window.file_manager.open_text_editor(path)
                    editor = window.get_current_editor()
                if editor is None or not hasattr(editor, "get_code"):
                    raise RuntimeError("Файл нельзя редактировать как текстовый документ.")
                current = editor.get_code()
                expected = str(payload.get("expected") or "")
                old_text = str(payload.get("old_text") or "")
                if current != expected:
                    raise RuntimeError("Содержимое вкладки изменилось после чтения. Перечитай файл.")
                if current.count(old_text) != 1:
                    raise RuntimeError("Фрагмент больше не уникален. Перечитай файл.")
                replacement = str(payload.get("new_text") or "")
                text_editor = getattr(editor, "editor", None)
                if text_editor is not None:
                    if text_editor.toPlainText() != current:
                        raise RuntimeError("Содержимое редактора изменилось. Перечитай файл.")
                    start = current.index(old_text)
                    # Qt cursor offsets count UTF-16 code units.
                    first = len(current[:start].encode("utf-16-le")) // 2
                    last = first + len(old_text.encode("utf-16-le")) // 2
                    cursor = QtGui.QTextCursor(text_editor.document())
                    cursor.setPosition(first)
                    cursor.setPosition(last, QtGui.QTextCursor.MoveMode.KeepAnchor)
                    cursor.beginEditBlock()
                    cursor.insertText(replacement)
                    cursor.endEditBlock()
                else:
                    editor.set_code(current.replace(old_text, replacement, 1))
                if hasattr(window, "save_current_session"):
                    window.save_current_session()
                result["value"] = f"Правка применена во вкладке {Path(path).name}; файл отмечен как изменённый."
            else:
                from app.agent_workbench import PENDING, run_workbench

                value = run_workbench(window, kind, payload, complete)
                pending = value is PENDING
                if not pending:
                    result["value"] = json.dumps(value, ensure_ascii=False, default=str)
        except Exception as exc:  # noqa: BLE001 - returned as a tool result
            result["error"] = str(exc)
        finally:
            if not pending:
                event.set()

    def _request_tool_approval(self, kind: str, title: str, details: str) -> bool:
        """Ask the user to allow a mutating tool call (called from the worker)."""
        import threading
        event = threading.Event()
        result = {"ok": False}
        try:
            self._approval_requested.emit(kind, title, details, event, result)
        except RuntimeError:
            return False
        event.wait(180)
        return bool(result.get("ok"))

    def _on_approval_requested(self, kind, title, details, event, result):
        """Show the confirmation dialog on the UI thread."""
        try:
            box = QtWidgets.QMessageBox(self.window())
            box.setIcon(QtWidgets.QMessageBox.Icon.Question)
            box.setWindowTitle("Подтверждение действия агента")
            box.setText(str(title))
            box.setInformativeText(str(details)[:1500])
            if len(str(details)) > 1500:
                box.setDetailedText(str(details))
            box.setStandardButtons(QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No)
            box.setDefaultButton(QtWidgets.QMessageBox.StandardButton.No)
            box.button(QtWidgets.QMessageBox.StandardButton.Yes).setText("Разрешить")
            box.button(QtWidgets.QMessageBox.StandardButton.No).setText("Отклонить")
            result["ok"] = box.exec() == QtWidgets.QMessageBox.StandardButton.Yes
        finally:
            event.set()

    def _collect_tools(self) -> List[dict]:
        """Tools of already-connected MCP servers (no blocking I/O).

        Connection happens inside AIWorker: spawning a server and waiting for
        its handshake on the UI thread froze the window for up to 25 s.
        """
        clients = getattr(self, "_mcp_clients", {}) or {}
        tools = []
        for client in clients.values():
            tools.extend(tool.as_openai_tool() for tool in client.tools)
        return tools

    def _refresh_mode_menu(self, current: str = None):
        """Rebuild the solve/teach picker and keep the button label in sync."""
        from services.ai_service import (
            TEACHING_MODE_HINTS, TEACHING_MODE_LABELS,
            TEACH_STRICTNESS_HINTS, TEACH_STRICTNESS_LABELS)

        service = self._service()
        current = current or service.mode
        self._mode_menu.clear()
        self._mode_actions = {}
        for key in ("solve", "teach"):
            action = self._mode_menu.addAction(TEACHING_MODE_LABELS[key])
            action.setCheckable(True)
            action.setChecked(key == current)
            action.setToolTip(TEACHING_MODE_HINTS[key])
            action.setData(key)
            action.triggered.connect(lambda _=False, k=key: self.set_mode(k))
            self._mode_actions[key] = action

        # Strictness applies only to the tutor; keep it visible but disabled
        # in solve mode so its purpose is discoverable.
        self._mode_menu.addSeparator()
        strictness_menu = self._mode_menu.addMenu("Строгость наставника")
        strictness_menu.setObjectName("aiContextMenu")
        strictness_menu.setEnabled(current == "teach")
        level = service.teach_strictness
        self._strictness_actions = {}
        for key in ("soft", "normal", "strict"):
            action = strictness_menu.addAction(TEACH_STRICTNESS_LABELS[key])
            action.setCheckable(True)
            action.setChecked(key == level)
            action.setToolTip(TEACH_STRICTNESS_HINTS[key])
            action.setData(key)
            action.triggered.connect(
                lambda _=False, k=key: self.set_strictness(k))
            self._strictness_actions[key] = action
        self.mode_btn.setToolTip(TEACHING_MODE_HINTS.get(current, ""))
        self._set_button_label(self.mode_btn, TEACHING_MODE_LABELS.get(current, current))
        self._fit_composer_buttons()
        # A quiet marker in the panel header while the tutor mode is on.
        badge = getattr(self, "mode_badge", None)
        if badge is not None:
            badge.setVisible(current == "teach")
            if current == "teach":
                short = {"soft": "мягкий", "normal": "обычный",
                         "strict": "строгий"}.get(level, level)
                badge.setText(f"наставник · {short}")
                badge.setToolTip(
                    f"Наставник, строгость «{TEACH_STRICTNESS_LABELS.get(level)}»: "
                    f"{TEACH_STRICTNESS_HINTS.get(level, '')}")

    def _set_button_label(self, button, text: str):
        """Remember the full label so it can be elided when space is short."""
        button._full_label = text
        button.setText(text)

    def _fit_composer_buttons(self):
        """Prioritize meaningful labels and keep the three selectors reachable."""
        if not hasattr(self, "access_button"):
            return
        from app.ui_scale import scale_px
        margins = self.composer.layout().contentsMargins()
        width = self.composer.width() - margins.left() - margins.right() - 6
        if not self.composer.isVisible():
            width = self.width() - 54
        style = QtCore.Qt.ToolButtonStyle
        small = width < scale_px(240)
        tiny = width < scale_px(180)

        def fit(button, limit, *, icons=True, icon_only=False, short=None):
            label = getattr(button, "_full_label", button.text())
            size = scale_px(15)
            button.setIconSize(QtCore.QSize(size, size))
            button.setToolButtonStyle(style.ToolButtonIconOnly if icon_only else
                                      style.ToolButtonTextBesideIcon if icons else style.ToolButtonTextOnly)
            padding = scale_px(23) + (size + 5 if icons else 0)
            budget = max(0, limit - padding)
            if short:
                label = short
            if not icon_only:
                label = button.fontMetrics().elidedText(label, QtCore.Qt.TextElideMode.ElideMiddle, budget)
            button.setText(label)
            button.setMaximumWidth(max(1, limit))
            return min(limit, button.sizeHint().width())

        icons = width >= scale_px(365)
        mode = fit(self.mode_btn, min(width // 3, scale_px(128)), icons=icons, icon_only=small)
        effort = fit(self.reasoning_btn, min(width // 3, scale_px(122)), icons=icons, icon_only=small)
        fit(self.model_btn, width - mode - effort, icons=icons, short="ИИ" if tiny else None)
        fit(self.access_button, width // 2, icons=not small, icon_only=tiny)
        fit(self.scope_btn, width // 2, icons=not small, short="Конт." if tiny else None)

    def set_mode(self, mode: str) -> bool:
        """Switch the agent between "solve" and "teach" and persist it."""
        from services.ai_service import TEACHING_MODE_LABELS
        mode = str(mode or "").strip().lower()
        if mode not in TEACHING_MODE_LABELS:
            self._append_notice(
                "Неизвестный режим. Доступно: /mode solve или /mode teach.", "warn")
            return False
        from utils.settings_manager import get_settings_manager
        sm = get_settings_manager()
        sm.settings["ai_mode"] = mode
        sm.save_settings()
        self._refresh_mode_menu(mode)
        self._append_step(f"Режим: {TEACHING_MODE_LABELS[mode]}", "◆")
        return True

    def set_strictness(self, level: str) -> bool:
        """Set how much code the tutor may show: soft | normal | strict."""
        from services.ai_service import (
            TEACH_STRICTNESS_HINTS, TEACH_STRICTNESS_LABELS)
        level = str(level or "").strip().lower()
        if level not in TEACH_STRICTNESS_LABELS:
            self._append_notice(
                "Неизвестная строгость. Доступно: /strictness soft|normal|strict.",
                "warn")
            return False
        from utils.settings_manager import get_settings_manager
        sm = get_settings_manager()
        sm.settings["ai_teach_strictness"] = level
        sm.save_settings()
        self._refresh_mode_menu()
        self._append_step(
            f"Строгость наставника: {TEACH_STRICTNESS_LABELS[level]} "
            f"({TEACH_STRICTNESS_HINTS[level]})", "◆")
        return True

    # Reasoning depth (auto / none / low / medium / high / max)
    def _reasoning_effort(self) -> str:
        from services.ai_service import REASONING_EFFORTS
        from utils.settings_manager import get_settings_manager
        value = str(get_settings_manager().get_setting("ai_reasoning_effort", "auto") or "auto")
        value = value.strip().lower()
        return value if value in REASONING_EFFORTS else "auto"

    def _refresh_reasoning_menu(self):
        from services.ai_service import (REASONING_EFFORTS, REASONING_HINTS,
                                         REASONING_LABELS)
        button = getattr(self, "reasoning_btn", None)
        if button is None:
            return
        current = self._reasoning_effort()
        self._reasoning_menu.clear()
        self._reasoning_actions = {}
        for key in REASONING_EFFORTS:
            action = self._reasoning_menu.addAction(REASONING_LABELS[key])
            action.setCheckable(True)
            action.setChecked(key == current)
            action.setToolTip(REASONING_HINTS[key])
            action.setData(key)
            action.triggered.connect(
                lambda _=False, k=key: self._set_reasoning_effort(k))
            self._reasoning_actions[key] = action
        self._refresh_reasoning_label()
        button.setToolTip("Уровень размышлений: " + REASONING_LABELS[current]
                          + " — " + REASONING_HINTS[current])

    def _refresh_reasoning_label(self) -> None:
        from services.ai_service import REASONING_LABELS
        level = self._reasoning_effort()
        label = "Выкл." if level == "none" else REASONING_LABELS.get(level, level)
        self._set_button_label(self.reasoning_btn, label)
        self._fit_composer_buttons()

    def _set_reasoning_effort(self, level: str) -> bool:
        from services.ai_service import (REASONING_EFFORTS, REASONING_HINTS,
                                         REASONING_LABELS)
        level = str(level or "").strip().lower()
        aliases = {"off": "none", "disabled": "none", "default": "auto",
                   "minimal": "low"}
        level = aliases.get(level, level)
        if level not in REASONING_EFFORTS:
            self._append_notice(
                "Неизвестный уровень размышлений. Доступно: "
                "/reasoning auto|none|low|medium|high|max", "warn")
            return False
        from utils.settings_manager import get_settings_manager
        sm = get_settings_manager()
        sm.settings["ai_reasoning_effort"] = level
        sm.save_settings()
        self._refresh_reasoning_menu()
        self._append_step(
            f"Размышления: {REASONING_LABELS[level]} — {REASONING_HINTS[level]}", "◆")
        return True

    def _refresh_menus(self):
        """Rebuild the model and context pickers from current settings.

        The context list is a *radio* group: exactly one scope can be active,
        never two at once. Providers whose API has no key are not offered.
        """
        service = self._service()
        self._load_provider_keys()
        self._sync_access_button()
        current_scope = self._scope()

        # Context scope — exclusive selection.
        self._scope_menu.clear()
        self._scope_group = QtGui.QActionGroup(self)
        self._scope_group.setExclusive(True)
        for key, label in SCOPE_LABELS.items():
            action = self._scope_menu.addAction(label)
            action.setCheckable(True)
            action.setActionGroup(self._scope_group)
            action.setChecked(key == current_scope)
            action.setData(key)
            action.triggered.connect(lambda _=False, k=key: self._set_scope(k))
        self._scope_menu.addSeparator()
        for box, label in (
            (self.include_file, "Прикреплять активный файл"),
            (self.include_selection, "Прикреплять выделение / строку"),
            (self.include_problems, "Прикреплять проблемы проекта"),
        ):
            action = self._scope_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(box.isChecked())
            action.toggled.connect(box.setChecked)
        self._scope_actions = {a.data(): a for a in self._scope_menu.actions()}
        self._set_button_label(self.scope_btn,
                               SCOPE_LABELS.get(current_scope, current_scope))
        self.scope_btn.setToolTip("Контекст запроса: " + SCOPE_LABELS.get(current_scope, ""))

        self._refresh_mode_menu(service.mode)
        self._refresh_reasoning_menu()

        # Profiles created by the user come first, then every provider that
        # already has a key — grouped by model family so a large aggregator
        # catalogue stays navigable.
        self._model_menu.clear()
        from utils.settings_manager import get_settings_manager
        stored_profiles = get_settings_manager().get_setting("ai_profiles", [])
        profiles = [item for item in stored_profiles if isinstance(item, dict) and item.get("id")] \
            if isinstance(stored_profiles, list) else []
        active_profile = str((service.config or {}).get("ai_active_profile") or "")
        profile_group = QtGui.QActionGroup(self._model_menu)
        profile_group.setExclusive(True)
        if profiles:
            main = self._model_menu.addAction("Основное подключение")
            main.setCheckable(True)
            main.setChecked(not active_profile)
            profile_group.addAction(main)
            main.triggered.connect(lambda: self._set_profile(""))
        for profile in profiles:
            profile_id = str(profile["id"])
            action = self._model_menu.addAction(str(profile.get("name") or profile.get("model") or "Профиль"))
            action.setCheckable(True)
            profile_group.addAction(action)
            action.setChecked(profile_id == active_profile)
            action.setToolTip(str(profile.get("model") or ""))
            action.triggered.connect(lambda _=False, key=profile_id: self._set_profile(key))
        offered = self._add_provider_menus(service)
        if offered:
            self._model_menu.addSeparator()
        elif not profiles and not service.provider.local:
            # Nothing selectable: explain why instead of an empty menu.
            has_key = bool(getattr(self, "_provider_keys", {}).get(
                service.provider.credential_key))
            if has_key:
                warn = self._model_menu.addAction(
                    "Список моделей пуст — выберите модель в настройках")
            else:
                warn = self._model_menu.addAction(
                    "Нет API-ключа для " + service.provider.label)
            warn.setEnabled(False)
            self._model_menu.addSeparator()
        self._model_menu.addAction("Провайдеры и ключи…", self._open_connections)
        self._model_menu.addAction("Добавить профиль…", self._add_profile)
        self.refresh_model_label()

    def _add_provider_menus(self, service) -> int:
        """Offer the models of every provider that already has a key.

        Providers are folded by ``credential_key``: the four Tokenator routes
        share one key and one catalogue, so they get a single submenu and a
        "Подключение" switch (protocol/route) instead of four identical lists.
        Returns how many provider submenus were added.
        """
        offered = 0
        from services.ai_providers import family_of
        groups: List[tuple] = []
        for spec in self._connections.available():
            if not spec.models:
                continue
            for entry in groups:
                if entry[0] == spec.credential_key:
                    entry[1].append(spec)
                    break
            else:
                groups.append((spec.credential_key, [spec]))
        active_provider = service.provider_key
        active_model = service.model
        for _credential, specs in groups:
            if not any(self._provider_ready(spec) for spec in specs):
                continue
            primary = next((spec for spec in specs if spec.key == active_provider),
                           specs[0])
            if primary.llama is not None:
                action = self._model_menu.addAction(f"{primary.label} · офлайн")
                action.setCheckable(True)
                action.setChecked(primary.key == active_provider)
                action.setToolTip(str(primary.llama.get("file") or ""))
                action.triggered.connect(lambda _=False, k=primary.key, m=primary.default_model:
                                         self._switch_provider_model(k, m))
                offered += 1
                continue
            title = specs[0].label.split(" · ")[0]
            submenu = self._model_menu.addMenu(f"{title} · {len(primary.models)}")
            submenu.setToolTipsVisible(True)
            offered += 1
            group = primary.credential_key
            extras = self._connections.extra.get(group, [])
            if extras:
                current = self._connections.name(group)
                key_menu = submenu.addMenu(f"Ключ · {current}")
                key_group = QtGui.QActionGroup(key_menu)
                for name in (current, *(item["name"] for item in extras)):
                    action = key_menu.addAction(name.replace("&", "&&"))
                    action.setCheckable(True)
                    action.setChecked(name == current)
                    key_group.addAction(action)
                    action.triggered.connect(
                        lambda _=False, k=primary.key, n=name: self._switch_account(k, n))
                submenu.addSeparator()
            if len(specs) > 1:
                connection = submenu.addMenu("Подключение")
                connection.setToolTipsVisible(True)
                connection_group = QtGui.QActionGroup(connection)
                active_route = any(s.key == active_provider for s in specs)
                for spec in specs:
                    route = spec.label.split(" · ", 1)[-1]
                    action = connection.addAction(route)
                    action.setCheckable(True)
                    action.setChecked(spec.key == active_provider)
                    action.setToolTip(spec.base_url)
                    connection_group.addAction(action)
                    model_id = active_model if active_route else self._connections.model(spec)
                    action.triggered.connect(
                        lambda _=False, k=spec.key, m=model_id: self._switch_provider_model(k, m))
                submenu.addSeparator()
            families: List[tuple] = []
            for model in primary.models:
                family = family_of(model.id)
                bucket = next((item[1] for item in families if item[0] == family), None)
                if bucket is None:
                    bucket = []
                    families.append((family, bucket))
                bucket.append(model)
            for family, items in families:
                branch = submenu.addMenu(f"{family} · {len(items)}") \
                    if len(families) > 1 else submenu
                branch.setToolTipsVisible(True)
                model_group = QtGui.QActionGroup(branch)
                for model in items:
                    label = model.label + (" · бесплатно" if model.free else "")
                    action = branch.addAction(label)
                    action.setCheckable(True)
                    action.setChecked(primary.key == active_provider
                                       and model.id.casefold() == active_model.casefold())
                    tip = f"`{model.id}`" + (f" — {model.note}" if model.note else "")
                    if model.version:
                        tip += f" ({model.version})"
                    action.setToolTip(tip)
                    model_group.addAction(action)
                    action.triggered.connect(
                        lambda _=False, k=primary.key, m=model.id:
                        self._switch_provider_model(k, m))
        return offered

    def _open_connections(self):
        from utils.settings_manager import get_settings_manager
        from widgets.ProviderManager import edit_connections
        if edit_connections(self, get_settings_manager()):
            QtCore.QTimer.singleShot(0, self._refresh_menus)
            self.refresh_status()
            self._append_step("Подключения обновлены")

    def _load_provider_keys(self):
        from services.ai_connections import Connections
        from utils.settings_manager import get_settings_manager
        self._connections = Connections(get_settings_manager().get_all_settings())
        self._provider_keys = self._connections.keys

    def _switch_account(self, provider_key, name):
        from services.ai_connections import Connections
        from utils.settings_manager import get_settings_manager
        sm = get_settings_manager()
        draft = Connections(sm.settings)
        spec = draft.find(provider_key)
        if not spec:
            return
        group = spec.credential_key
        if name != draft.name(group):
            index = next((i for i, item in enumerate(draft.extra.get(group, []))
                          if item["name"] == name), None)
            if index is None:
                return
            draft.use_key(group, index)
        draft.active = spec
        old = sm.settings.copy()
        sm.settings.update(draft.values(), ai_active_profile="")
        if sm.save_settings():
            self._append_step(f"{spec.label} · ключ «{name}»")
        else:
            sm.settings = old
            self._append_notice(sm.storage_error or "Не удалось переключить ключ.", "warn")
        QtCore.QTimer.singleShot(0, self._refresh_menus)
        self.refresh_status()

    def _switch_provider_model(self, provider_key: str, model_id: str):
        from services.ai_connections import select_provider
        from utils.settings_manager import get_settings_manager
        sm = get_settings_manager()
        if not select_provider(sm.settings, provider_key, model_id):
            self._append_notice("Подключение удалено. Выберите другого провайдера.", "warn")
            return
        spec = get_provider(provider_key)
        sm.save_settings()
        # The click comes from this very menu: rebuilding it inside the action
        # handler would delete the QAction that is still emitting.
        QtCore.QTimer.singleShot(0, self._refresh_menus)
        self.refresh_status()
        self._append_step(f"{spec.label} · {model_id}")

    def _provider_ready(self, spec) -> bool:
        """A provider appears in the picker only when its API is usable."""
        if spec.local:
            return True          # local servers need no key
        key = getattr(self, "_provider_keys", {}).get(spec.credential_key, "")
        return bool(key)

    def refresh_model_label(self):
        service = self._service()
        profile = self._active_profile()
        model = service.model or "модель не выбрана"
        label = str(profile.get("name") or model) if profile else model
        self._set_button_label(self.model_btn, label)
        self.model_btn.setToolTip(
            f"{profile.get('name')} · {service.provider.label} · {service.model}"
            if profile else f"{service.provider.label} · {service.model}")
        self._fit_composer_buttons()

    def refresh_status(self):
        service = self._service()
        problem = service.configuration_problem()
        if problem:
            self.status_dot.setVisible(True)
            self.status_dot.setIcon(line_icon("warning", "#E2B86B"))
            self.status_dot.setToolTip(problem)
            self.status_label.setText(problem.splitlines()[0].split(" Ключ ")[0])
            self.status_label.setToolTip(problem)
            self.status_label.setVisible(True)
            self.send_btn.setEnabled(False)
            self.send_btn.setToolTip(problem)
        else:
            self.status_dot.setVisible(False)
            self.status_label.setVisible(False)
            self.status_label.setText("")
            self.send_btn.setEnabled(self._worker is None)
            self.send_btn.setToolTip(f"Отправить ({service.model})")

    def _open_settings(self):
        if self.main_window is not None and hasattr(self.main_window, "action_open_settings"):
            self.main_window.action_open_settings()
            settings = getattr(self.main_window, "_settings_tab", None)
            if settings is not None:
                settings.open_ai_page()
                return settings

    def _add_profile(self):
        settings = self._open_settings()
        if settings is not None:
            QtCore.QTimer.singleShot(0, settings.add_profile_button.click)

    # Transcript rendering
    def _at_bottom(self) -> bool:
        bar = self.transcript.verticalScrollBar()
        return bar.value() >= bar.maximum() - 60

    def _scroll_to_bottom(self, force: bool = False):
        bar = self.transcript.verticalScrollBar()
        if force or self._at_bottom():
            bar.setValue(bar.maximum())

    # -- keep the transcript pinned to the last message ------------------
    def _on_transcript_scrolled(self, value: int) -> None:
        """A manual scroll upwards disables the startup pin."""
        if getattr(self, "_pinning_transcript", False):
            return
        previous = getattr(self, "_transcript_last_value", None)
        self._transcript_last_value = value
        # Growing content only ever pushes the bar down, so an upward move is
        # the user reading the history: never drag them back to the end.
        if previous is not None and value < previous - 2:
            self._pin_transcript_end = False

    def _pin_transcript_to_end(self) -> None:
        """Jump to the last message once the layout has settled."""
        if not getattr(self, "_pin_transcript_end", False):
            return
        try:
            bar = self.transcript.verticalScrollBar()
            self._pinning_transcript = True
            bar.setValue(bar.maximum())
            self._transcript_last_value = bar.value()
        except RuntimeError:
            pass
        finally:
            self._pinning_transcript = False

    def _schedule_pin_transcript_end(self, delays=(0, 50, 200, 500)) -> None:
        """Enable the pin and re-apply it after the delayed layout passes."""
        self._pin_transcript_end = True
        for delay in delays:
            QtCore.QTimer.singleShot(delay, self._pin_transcript_to_end)

    def _add_message_widget(self, widget: QtWidgets.QWidget, stretch: int = 0):
        """Append a widget above the trailing stretch of the messages layout."""
        position = getattr(self, "_history_insert_index", None)
        if position is None:
            position = self.messages.count() - 1
        else:
            self._history_insert_index += 1
        self.messages.insertWidget(position, widget, stretch)

    def _append_html(self, html_text: str, force_scroll: bool = True):
        """Append a small rich-text line (step chips, notices)."""
        label = QtWidgets.QLabel(html_text)
        label.setObjectName("agentTrace")
        label.setTextFormat(QtCore.Qt.TextFormat.RichText)
        label.setWordWrap(True)
        label.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
        label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self._add_message_widget(label)
        if force_scroll:
            QtCore.QTimer.singleShot(0, self._scroll_to_latest)

    def _clear_welcome(self):
        """Drop the greeting as soon as a conversation starts."""
        if not getattr(self, "_welcome_visible", False):
            return
        self._welcome_visible = False
        widget = getattr(self, "_welcome_widget", None)
        self._welcome_widget = None
        if widget is not None:
            try:
                self.messages.removeWidget(widget)
                widget.setParent(None)
                widget.deleteLater()
            except RuntimeError:
                pass

    def _append_welcome(self):
        welcome = QtWidgets.QWidget()
        welcome.setObjectName("agentWelcomePage")
        layout = QtWidgets.QVBoxLayout(welcome)
        layout.setContentsMargins(4, 12, 4, 12)
        layout.setSpacing(12)
        layout.addStretch()
        center = QtCore.Qt.AlignmentFlag.AlignHCenter
        layout.addWidget(AgentMark(), 0, center)
        title = QtWidgets.QLabel("Над чем поработаем?")
        title.setObjectName("agentWelcomeTitle")
        title.setAlignment(center)
        title.setWordWrap(True)
        layout.addWidget(title)
        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch()
        for prefix, caption in (("/", "команды"), ("@", "файлы")):
            button = QtWidgets.QPushButton(f"{prefix}  {caption.capitalize()}")
            button.setObjectName("agentWelcomeAction")
            button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _, key=prefix: self._welcome_completion(key))
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        layout.addStretch()
        welcome.setAccessibleDescription("/ — команды · @ — файлы")
        self._welcome_widget = welcome
        self._welcome_visible = True
        self._add_message_widget(welcome, stretch=10)

    def _welcome_completion(self, prefix):
        self.input.setFocus()
        cursor = self.input.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        draft = self.input.toPlainText()
        cursor.insertText((" " if draft and not draft[-1].isspace() else "") + prefix)
        self.input.setTextCursor(cursor)

    def _insert_bubble(self, bubble, first_margin: int = 0):
        """Append a chat bubble widget to the message list, animated in."""
        follow = self._pin_transcript_end or self._at_bottom()
        self._add_message_widget(bubble)
        self._bubbles = getattr(self, "_bubbles", [])
        self._bubbles.append(bubble)
        if not getattr(self, "_restoring_history", False):
            self._relayout_transcript()
            self._animate_message_in(bubble)
        # A new message may only drag the view down when the user is already at
        # the end (or the transcript is still being pinned from a restore).
        if follow and not getattr(self, "_restoring_history", False):
            QtCore.QTimer.singleShot(0, self._scroll_to_latest)
        return bubble

    def _render_recent_history(self):
        """Create widgets for four recent prompts; retain all messages for the model."""
        self._clear_transcript_widgets()
        self._rendered_history_start = len(self._history)
        self._load_older_history()
        if self._history:
            self._last_author = self._history[-1].role
            self._schedule_pin_transcript_end()

    def _load_older_history(self):
        end = getattr(self, "_rendered_history_start", len(self._history))
        if end <= 0:
            return
        start = end
        prompts = 0
        while start > 0:
            start -= 1
            if self._history[start].role == "user":
                prompts += 1
                if prompts == 4:
                    break
        old_bar = getattr(self, "_older_history_button", None)
        if old_bar is not None:
            self.messages.removeWidget(old_bar)
            old_bar.deleteLater()
            self._older_history_button = None
        self._history_insert_index = 0
        self._restoring_history = True
        previous_author = self._last_author
        self._last_author = None
        try:
            for message in self._history[start:end]:
                if message.role == "user":
                    self._append_user(message.content)
                elif message.role == "assistant":
                    self._append_assistant(message.content, mark_thinking=False)
        finally:
            self._last_author = previous_author if end < len(self._history) else self._last_author
            self._history_insert_index = None
            self._restoring_history = False
        self._rendered_history_start = start
        if start:
            button = QtWidgets.QPushButton(f"Показать предыдущие запросы ({sum(m.role == 'user' for m in self._history[:start])})")
            button.setObjectName("aiLoadHistory")
            button.clicked.connect(self._load_older_history)
            self.messages.insertWidget(0, button)
            self._older_history_button = button
        self._relayout_transcript()

    @staticmethod
    def _animate_message_in(bubble_):
        """Fade + slide a new message into place (respects reduced motion)."""
        try:
            from widgets.animations import fade_in, DURATION
            fade_in(bubble_, duration=DURATION["fast"])
        except Exception:
            pass

    def showEvent(self, event):
        """Fade the transcript in the first time the agent view is opened."""
        super().showEvent(event)
        if getattr(self, "_shown_once", False):
            # Layout changed while the panel was hidden: keep the last message
            # in view unless the user scrolled away on purpose.
            if getattr(self, "_pin_transcript_end", False):
                self._schedule_pin_transcript_end()
            return
        self._shown_once = True
        try:
            from widgets.animations import fade_in, DURATION
            fade_in(self.transcript, duration=DURATION["normal"])
        except Exception:
            pass
        # First paint: the scroll area gets its real viewport only now, so the
        # restored conversation has to be pushed to the end once more.
        self._schedule_pin_transcript_end()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout_transcript()
        self._fit_composer_buttons()
        self._update_stats_line()
        title = getattr(self, "header_title", None)
        if title is not None:
            title.setText("ИИ" if self.width() < 250 else "Агент")
        if hasattr(self, "new_chat_button"):
            from app.ui_scale import scale_px
            for button in (self.new_chat_button, self.history_button):
                button.setVisible(self.width() >= scale_px(340))

    def _relayout_transcript(self):
        timer = getattr(self, "_transcript_layout_timer", None)
        if timer is None:
            timer = self._transcript_layout_timer = QtCore.QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(16)
            timer.timeout.connect(self._apply_transcript_layout)
        if not timer.isActive():
            timer.start()

    def _apply_transcript_layout(self):
        """Re-measure every bubble after a width change or a text update."""
        margins = self.messages.contentsMargins()
        width = max(160, min(self.transcript.viewport().width(), self.chat.maximumWidth())
                    - margins.left() - margins.right())
        for bubble in getattr(self, "_bubbles", []) or []:
            try:
                if bubble.isVisible() or bubble.parent() is not None:
                    bubble.apply_width(width)
            except RuntimeError:
                continue
        if self._pin_transcript_end or self._at_bottom():
            QtCore.QTimer.singleShot(0, self._scroll_to_latest)

    def _remove_widget(self, widget):
        """Detach and destroy a message widget."""
        try:
            self.messages.removeWidget(widget)
        except (RuntimeError, TypeError):
            pass
        bubbles = getattr(self, "_bubbles", None)
        if bubbles is not None and widget in bubbles:
            bubbles.remove(widget)
        try:
            widget.setParent(None)
            widget.deleteLater()
        except RuntimeError:
            pass

    def transcript_text(self) -> str:
        """Plain text of every message (used by tests and by "copy answer")."""
        chunks = []
        for index in range(self.messages.count()):
            item = self.messages.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is None:
                continue
            if isinstance(widget, _UserBubble):
                chunks.append(widget.label.text())
            elif widget is getattr(self, "_welcome_widget", None):
                chunks.append(widget.accessibleDescription())
            elif isinstance(widget, QtWidgets.QLabel):
                raw = widget.text()
                if widget.textFormat() == QtCore.Qt.TextFormat.RichText:
                    # Step chips carry inline styling; export/copy must not see
                    # raw <div style=...> markup.
                    document = QtGui.QTextDocument()
                    document.setHtml(raw)
                    chunks.append(document.toPlainText())
                else:
                    chunks.append(raw)
        return "\n".join(chunks)

    def _append_user(self, text: str) -> "_UserBubble":
        """Show the prompt in the same reading column as the agent response."""
        grouped = getattr(self, "_last_author", None) == "user"
        self._last_author = "user"
        self._clear_welcome()
        bubble = _UserBubble(text, side="out", grouped=grouped)
        return self._insert_bubble(bubble, 0 if grouped else 6)

    def _scroll_to_latest(self):
        try:
            bar = self.transcript.verticalScrollBar()
            bar.setValue(bar.maximum())
        except RuntimeError:
            pass

    def _append_step(self, text: str, icon: str = ">"):
        """Keep tool output below the prompt, with a quiet success marker."""
        from widgets.ChatMessage import _text_accent
        dark = self.palette().window().color().lightness() < 128
        color = ("#A5C990" if dark else "#386635") if icon == "✓" else _text_accent()
        marker = "└" if icon == ">" else html.escape(icon)
        self._append_html(
            f'<span style="color:{color};">{marker}</span>&nbsp;&nbsp;{html.escape(text)}'
        )

    # -- transient activity line (tool trace, removed when the answer lands) --
    def _show_activity(self, text: str, icon: str = "›"):
        """Show that a request is still running, in one mutable chat line.

        The line is a live status, not history: it appears as soon as the
        request starts, is replaced as tools change, and is removed in
        ``_on_finished``/``_on_failed``. A spinning mark keeps moving so the
        row reads as work in progress rather than a finished note.
        """
        self._activity_text = text
        label = getattr(self, "_activity_label", None)
        if label is None:
            label = QtWidgets.QLabel("")
            label.setObjectName("aiActivityLine")
            label.setTextFormat(QtCore.Qt.TextFormat.RichText)
            label.setWordWrap(True)
            label.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
            label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            self._add_message_widget(label)
            self._activity_label = label
        self._anchor_activity(label)
        self._paint_activity()
        timer = getattr(self, "_activity_timer", None)
        if timer is None:
            timer = QtCore.QTimer(self)
            timer.setInterval(360)
            timer.timeout.connect(self._advance_activity)
            self._activity_timer = timer
        if not timer.isActive():
            self._activity_phase = 0
            timer.start()
        self._scroll_to_bottom()

    def _anchor_activity(self, label: QtWidgets.QWidget) -> None:
        """Keep the live line directly under the request that is running."""
        layout = self.messages
        current = layout.indexOf(label)
        slot = self._activity_slot()
        if current == slot:
            return
        layout.removeWidget(label)
        layout.insertWidget(self._activity_slot(), label)

    def _activity_slot(self) -> int:
        """Index just after the latest user request, or at the end of the chat."""
        layout = self.messages
        slot = max(0, layout.count() - 1)
        for index in range(layout.count()):
            item = layout.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is not None and getattr(widget, "_side", None) == "out":
                slot = index + 1
        return slot

    def _advance_activity(self):
        if getattr(self, "_activity_label", None) is None:
            timer = getattr(self, "_activity_timer", None)
            if timer is not None:
                timer.stop()
            return
        self._activity_phase = (getattr(self, "_activity_phase", 0) + 1) % 4
        self._paint_activity()

    def _paint_activity(self):
        label = getattr(self, "_activity_label", None)
        if label is None:
            return
        from widgets.ChatMessage import _text_accent
        frames = ("◐", "◓", "◑", "◒")
        icon = frames[getattr(self, "_activity_phase", 0) % 4]
        text = getattr(self, "_activity_text", "Запрос выполняется")
        if self._request_time is not None:
            elapsed = int(time.monotonic() - self._request_time)
            if self._round > 1:
                text += f"  ·  шаг {self._round}"
            if elapsed >= 2:
                text += f"  ·  {elapsed // 60}:{elapsed % 60:02d}"
        label.setText(
            f'<span style="color:{_text_accent()};">{icon}</span>&nbsp;&nbsp;'
            f'{html.escape(text)}')

    def _clear_activity(self):
        """Remove the live status line and fold the summary into a single row."""
        self._request_time = None
        self._round = 0
        self._preview_timer.stop()
        self._preview_text = ""
        self._reasoning_chars = 0
        if self._progress is not None:
            if self._progress.steps:
                self._progress.refresh(finished=True)
            else:
                self._remove_widget(self._progress)
            self._progress = None
        timer = getattr(self, "_activity_timer", None)
        if timer is not None:
            timer.stop()
        label = getattr(self, "_activity_label", None)
        self._activity_label = None
        self._activity_text = ""
        if label is None:
            return
        try:
            self.messages.removeWidget(label)
            label.setParent(None)
            label.deleteLater()
        except RuntimeError:
            pass

    def _append_assistant(self, text: str, mark_thinking: bool = True,
                          streaming: bool = False) -> "_UserBubble":
        """Render an answer in the transcript with selectable Markdown and code.

        When ``mark_thinking`` is set the bubble is registered as the live
        "thinking" message so it can be removed the moment the answer arrives.
        """
        grouped = getattr(self, "_last_author", None) == "assistant"
        self._last_author = "assistant"
        from widgets.ChatMessage import AssistantMessage
        body = AssistantMessage(text)
        bubble = _UserBubble(text, side="in", grouped=grouped, body_widget=body)
        bubble.copy_requested.connect(self._copy_bubble_text)
        self._insert_bubble(bubble, 0 if grouped else 6)
        # Subtle entrance: fade the assistant response in without affecting layout.
        try:
            effect = QtWidgets.QGraphicsOpacityEffect(bubble)
            bubble.setGraphicsEffect(effect)
            effect.setOpacity(0.0)
            animation = QtCore.QPropertyAnimation(effect, b"opacity", bubble)
            from widgets.animations import motion_duration
            animation.setDuration(motion_duration(220))
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
            bubble._entrance_animation = animation
            if getattr(self, "_restoring_history", False):
                effect.setOpacity(1.0)
            else:
                animation.start()
        except Exception:
            logger.debug("Не удалось анимировать появление ответа", exc_info=True)
        if mark_thinking:
            if getattr(self, "_thinking_bubbles", None) is None:
                self._thinking_bubbles = []
            self._thinking_bubbles.append(bubble)
        return bubble

    def _assistant_html(self, text: str, streaming: bool = False) -> str:
        """Bubble body: the answer markdown, sized for the chat font."""
        body = _markdown_to_html(text)
        if streaming:
            body += (f'<div style="color:{TEXT_DIM}; font-size:11px; margin-top:4px;">'
                     'печатает…</div>')
        return f'<div style="color:{TEXT};">{body}</div>'

    def _copy_bubble_text(self, bubble=None):
        """Copy one assistant answer to the clipboard."""
        text = getattr(bubble, "_text", "") or ""
        if not text.strip():
            return
        try:
            QtWidgets.QApplication.clipboard().setText(text)
            self._append_step("Скопировано в буфер обмена", "⧉")
        except Exception:
            logger.exception("Не удалось скопировать ответ")

    def _drop_thinking(self):
        """Remove the transient plain-text preview."""
        bubbles = getattr(self, "_thinking_bubbles", None) or []
        if not bubbles:
            return
        self._thinking_bubbles = []
        for bubble in bubbles:
            self._remove_widget(bubble)
        self._thinking_bubble = None

    def _append_notice(self, text: str, kind: str = "info"):
        notice = html.escape(text)
        if kind == "warn":
            color = "#E2B86B" if self.palette().window().color().lightness() < 128 else "#895420"
            notice = f'<span style="color:{color};">{notice}</span>'
        self._append_html(notice)

    def clear_conversation(self):
        """Start a new chat while keeping earlier project conversations."""
        self._clear_attachments()
        self.save_chat_session()
        self.stop_request()
        # A worker that was running for the old dialog must not deliver its
        # answer (or auto-send the old queue) into the fresh conversation.
        self._discard_worker()
        self._reset_run()
        self._queue = []
        self._last_request = None
        self._history_before_request = 0
        self._reasoning_chars = 0
        self._render_queue_chip()
        self._history.clear()
        self._restore_composer_after_request()
        import uuid
        self._active_session_id = uuid.uuid4().hex
        now = self._now_iso()
        self._session_records.append({
            "id": self._active_session_id, "title": "Новый диалог",
            "created_at": now, "updated_at": now, "messages": [],
            "preferences": self._session_preferences(),
        })
        self._current_answer.clear()
        self._stream_open = False
        self._thinking_bubbles = []
        self._thinking_bubble = None
        self._bubbles = []
        self._welcome_visible = False
        self._welcome_widget = None
        self._last_author = None
        self._entries_cache = None
        self._reset_session_stats()
        self._clear_activity()
        # Drop every message widget, leaving the trailing stretch in place.
        while self.messages.count() > 1:
            item = self.messages.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._append_welcome()
        self.save_chat_session()

    # Chat transcripts live in the program folder (config/ai_chats), one file
    # per project. A missing project still has a local scratch transcript.
    def _session_path(self) -> Optional[Path]:
        window = self.main_window
        project = getattr(window, "current_project", None) if window else None
        root = getattr(project, "root_path", None) if project else None
        try:
            from core.ai_store import chat_file
            return chat_file(str(root) if root else None)
        except OSError:
            return None

    @staticmethod
    def _now_iso() -> str:
        import datetime
        return datetime.datetime.now().isoformat(timespec="seconds")

    def _session_preferences(self) -> dict:
        service = self._service()
        from utils.settings_manager import get_settings_manager
        active_profile = str(get_settings_manager().get_setting("ai_active_profile", "") or "")
        return {"provider": service.provider.key, "model": service.model,
                "profile": active_profile,
                "mode": service.mode, "context": self._scope(),
                "include_file": self.include_file.isChecked(),
                "include_selection": self.include_selection.isChecked(),
                "include_problems": self.include_problems.isChecked()}

    def _read_session_index(self) -> List[dict]:
        path = self._session_path()
        if path is None or not path.is_file():
            return list(getattr(self, "_session_records", []) or [])
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return list(getattr(self, "_session_records", []) or [])
        sessions = payload.get("sessions") if isinstance(payload, dict) else None
        return [item for item in sessions if isinstance(item, dict)] if isinstance(sessions, list) else []

    @staticmethod
    def _write_session(path, payload):
        target = QtCore.QSaveFile(str(path))
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if not target.open(QtCore.QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(target.errorString())
        if target.write(data) != len(data) or not target.commit():
            raise OSError(target.errorString())

    def save_chat_session(self) -> None:
        """Persist the active conversation and the project session index."""
        path = getattr(self._worker, "session_path", None) or self._session_path()
        if path is None:
            return
        try:
            import uuid
            if not self._active_session_id:
                self._active_session_id = uuid.uuid4().hex
            records = list(getattr(self, "_session_records", []) or self._read_session_index())
            active = next((item for item in records
                           if item.get("id") == self._active_session_id), None)
            if active is None:
                now = self._now_iso()
                active = {"id": self._active_session_id, "title": "Новый диалог",
                          "created_at": now, "updated_at": now, "messages": []}
                records.append(active)
            active["messages"] = [message.as_dict() for message in self._history]
            active["updated_at"] = self._now_iso()
            active["preferences"] = self._session_preferences()
            active["token_stats"] = self._session_stats
            if self._run_record is not None:
                from dataclasses import asdict
                active["agent_run"] = asdict(self._run_record)
            else:
                active.pop("agent_run", None)
            first_user = next((message.content.strip().splitlines()[0]
                               for message in self._history if message.role == "user"
                               and message.content.strip()), None)
            if not first_user and self._run_record and self._run_record.goal.strip():
                first_user = self._run_record.goal.strip().splitlines()[0]
            if first_user and active.get("title") in (None, "", "Новый диалог"):
                active["title"] = first_user[:56] + ("…" if len(first_user) > 56 else "")
            # Keep the most recent 30 sessions, with the active one never lost.
            records.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
            self._session_records = records[:30]
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"version": 2, "active_session_id": self._active_session_id,
                       "sessions": self._session_records}
            self._write_session(path, payload)
            self.sessions_changed.emit()
        except OSError:
            logger.debug("Не удалось сохранить сессию чата", exc_info=True)

    def load_chat_session(self) -> int:
        """Restore the active chat, migrating the former single-chat format."""
        self._reset_run()
        # A project without a saved chat must never inherit the previous
        # project's in-memory transcript or session picker entries.
        self._session_records = []
        self._active_session_id = None
        self._loaded_session_preferences = False
        self._history = []
        self._clear_transcript_widgets()
        self._append_welcome()
        self._reset_session_stats()
        path = self._session_path()
        if path is None or not path.is_file():
            return 0
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        if not isinstance(payload, dict):
            return 0
        sessions = payload.get("sessions")
        if isinstance(sessions, list):
            self._session_records = [item for item in sessions if isinstance(item, dict)]
        else:
            # Version 1 stored one transcript directly under "messages".
            messages = payload.get("messages")
            self._session_records = []
            if isinstance(messages, list):
                import uuid
                migrated_id = uuid.uuid4().hex
                self._session_records.append({"id": migrated_id, "title": "Импортированный диалог",
                                              "created_at": payload.get("saved_at") or self._now_iso(),
                                              "updated_at": payload.get("saved_at") or self._now_iso(),
                                              "messages": messages})
                payload = {"active_session_id": migrated_id}
        active_id = payload.get("active_session_id")
        active = next((item for item in self._session_records if item.get("id") == active_id), None)
        if active is None and self._session_records:
            active = max(self._session_records, key=lambda item: str(item.get("updated_at") or ""))
        if active is None:
            return 0
        self._active_session_id = str(active.get("id") or "") or None
        preferences = active.get("preferences") or {}
        if preferences:
            self._apply_session_preferences(preferences)
            self._loaded_session_preferences = True
        self._restore_session_stats(active.get("token_stats"))
        messages = active.get("messages") or []
        restored = [AIMessage(str(item.get("role") or "user"), str(item.get("content") or ""))
                    for item in messages if isinstance(item, dict)
                    and str(item.get("content") or "").strip()]
        self._history = restored
        if restored:
            self._render_recent_history()
        self._restore_run(active)
        self._refresh_menus()
        self._schedule_pin_transcript_end()
        return len(restored)

    def _clear_transcript_widgets(self):
        self._task_card = None
        self._older_history_button = None
        self._rendered_history_start = 0
        self._clear_activity()
        self._bubbles = []
        self._thinking_bubbles = []
        self._thinking_bubble = None
        self._last_author = None
        self._welcome_visible = False
        self._welcome_widget = None
        while self.messages.count() > 1:
            item = self.messages.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def switch_chat_session(self, session_id: str) -> bool:
        if session_id == self._active_session_id:
            return True
        self.save_chat_session()
        target = next((item for item in self._read_session_index()
                       if str(item.get("id")) == str(session_id)), None)
        if target is None:
            return False
        self._clear_attachments()
        self.stop_request()
        self._discard_worker()
        self._reset_run()
        self._restore_composer_after_request()
        self._queue = []
        self._render_queue_chip()
        self._active_session_id = str(session_id)
        self._history = [AIMessage(str(item.get("role") or "user"),
                                   str(item.get("content") or ""))
                         for item in target.get("messages", [])
                         if isinstance(item, dict) and item.get("content")]
        if self._history:
            self._render_recent_history()
        else:
            self._clear_transcript_widgets()
            self._append_welcome()
        preferences = target.get("preferences") or {}
        self._apply_session_preferences(preferences)
        self._refresh_menus()
        self._restore_session_stats(target.get("token_stats"))
        self._restore_run(target)
        self.save_chat_session()
        return True

    def _apply_session_preferences(self, preferences: dict) -> None:
        from utils.settings_manager import get_settings_manager
        sm = get_settings_manager()
        if preferences.get("context") in SCOPE_LABELS:
            sm.settings["ai_context_scope"] = preferences["context"]
        if preferences.get("mode") in ("solve", "teach"):
            sm.settings["ai_mode"] = preferences["mode"]
        profiles = sm.get_setting("ai_profiles", [])
        profile_id = str(preferences.get("profile") or "")
        profile_exists = isinstance(profiles, list) and any(
            isinstance(item, dict) and str(item.get("id") or "") == profile_id
            for item in profiles)
        sm.settings["ai_active_profile"] = profile_id if profile_exists else ""
        if not profile_exists:
            from services.ai_connections import select_provider
            provider = preferences.get("provider") or sm.settings.get("ai_provider", "deepseek")
            if not select_provider(sm.settings, provider, preferences.get("model")):
                self._append_notice("Провайдер этого чата удалён. Сохранено текущее подключение.", "warn")
        self.include_file.setChecked(bool(preferences.get("include_file", False)))
        self.include_selection.setChecked(bool(preferences.get("include_selection", False)))
        self.include_problems.setChecked(bool(preferences.get("include_problems", False)))
        sm.save_settings()

    def _forget_chat_session(self) -> None:
        path = self._session_path()
        try:
            if path is not None and path.is_file():
                path.unlink()
        except OSError:
            pass

    def delete_chat_session(self, session_id: str) -> bool:
        """Remove one saved chat of this project (never the active one)."""
        path = self._session_path()
        session_id = str(session_id or "")
        if path is None or not session_id or session_id == str(self._active_session_id or ""):
            return False
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        sessions = payload.get("sessions") if isinstance(payload, dict) else None
        if not isinstance(sessions, list):
            return False
        kept = [item for item in sessions
                if isinstance(item, dict) and str(item.get("id") or "") != session_id]
        if len(kept) == len(sessions):
            return False
        payload["sessions"] = kept
        try:
            self._write_session(path, payload)
        except OSError:
            return False
        self._session_records = kept
        self.sessions_changed.emit()
        return True

    def _discard_worker(self):
        """Detach the current worker so its signals no longer reach this panel."""
        self._clear_activity()
        self._save_run_timer.stop()
        if self._worker and self._run_record and self._run_record.phase == "running":
            self._run_record.phase = "stopped"
            self.save_chat_session()
        worker = self._worker
        self._worker = None
        self._live_stats = None
        self._update_stats_line()
        if worker is not None:
            _detach_worker(worker)

    def shutdown(self):
        self._close_quick_result()
        self._planner_timer.stop()
        self._stop_agent_team()
        """Stop the worker and terminate every MCP server this panel started."""
        self.stop_request()
        self._discard_worker()
        models_worker = self._models_worker
        self._models_worker = None
        if models_worker is not None:
            try:
                models_worker.wait(2000)
            except RuntimeError:
                pass
        for client in list(getattr(self, "_mcp_clients", {}).values()):
            try:
                client.close()
            except Exception:
                pass
        self._mcp_clients = {}

    def closeEvent(self, event):
        """Never leave child MCP processes or a live request behind."""
        self.shutdown()
        super().closeEvent(event)

    # Context gathering
    def _collect_context(self, exclude_file: bool = False) -> str:
        window = self.main_window
        if window is None:
            return ""
        editor = window.get_current_editor() if hasattr(window, "get_current_editor") else None
        file_path = getattr(editor, "file_path", None) if editor else None
        language = getattr(editor, "language", "") if editor else ""
        code = None
        selection = None
        if editor is not None:
            text_editor = getattr(editor, "editor", None)
            if self.include_selection.isChecked() and text_editor is not None:
                cursor = text_editor.textCursor()
                selection = self._selection_context(cursor)
            if self.include_file.isChecked() and not exclude_file:
                code = self._editor_context(editor)
            if not selection and self.include_selection.isChecked() and text_editor is not None:
                block = text_editor.textCursor().block()
                preview = self._editor_page(text_editor.document(), block.blockNumber() + 1, 1, 0, 12_000)
                selection = preview["page"].rstrip("\n") or None
        problems = None
        if self.include_problems.isChecked():
            try:
                console = getattr(window, "console_widget", None)
                lst = getattr(console, "problems_list", None) if console else None
                if lst is not None:
                    problems = [lst.item(i).text() for i in range(min(lst.count(), 40))]
            except Exception:
                problems = None
        return AIService.build_context_block(
            file_path=str(file_path) if file_path else None,
            code=code,
            language=language,
            selection=selection,
            problems=problems,
        )

    def _editor_for_chat(self):
        window = self.main_window
        if window is None:
            return None
        editor = window.get_current_editor() if hasattr(window, "get_current_editor") else None
        group = getattr(window, "active_tab_widget", None)
        current = group.currentWidget() if hasattr(group, "currentWidget") else None
        if getattr(current, "file_path", None) or getattr(current, "current_file_path", None):
            return current
        if not getattr(editor, "file_path", None):
            previous = getattr(self, "_workspace_source_editor", None)
            find = getattr(window, "find_tab_for_widget", None)
            if previous is not None and callable(find) and find(previous)[0] is not None:
                editor = previous
        return editor

    def _collect_file_context(self, characters=12_000) -> str:
        """Context for the ``file`` scope: the editor contents (+ selection)."""
        window = self.main_window
        editor = self._editor_for_chat()
        if editor is None:
            return ""
        file_path = getattr(editor, "file_path", None)
        language = getattr(editor, "language", "")
        code = self._editor_context(editor, characters)
        selection = None
        text_editor = getattr(editor, "editor", None)
        if self.include_selection.isChecked() and text_editor is not None:
            cursor = text_editor.textCursor()
            selection = self._selection_context(cursor)
        problems = None
        try:
            console = getattr(window, "console_widget", None)
            lst = getattr(console, "problems_list", None) if console else None
            if self.include_problems.isChecked() and lst is not None:
                problems = [lst.item(i).text() for i in range(min(lst.count(), 40))]
        except Exception:
            problems = None
        return AIService.build_context_block(
            file_path=str(file_path) if file_path else None,
            code=code,
            language=language,
            selection=selection,
            problems=problems,
        )

    def _team_file_context(self):
        if self._scope() != "file":
            return {}
        from services.workbench_documents import DOCUMENT_SUFFIXES

        editor = self._editor_for_chat()
        path = getattr(editor, "file_path", None) or getattr(editor, "current_file_path", None)
        if path and Path(path).suffix.lower() in DOCUMENT_SUFFIXES:
            return {"context_document": str(path)}
        context = self._collect_file_context(4000)
        return {"initial_context": context} if context else {}

    def _context_summary(self) -> str:
        parts = []
        if self.include_file.isChecked():
            parts.append("файл")
        if self.include_selection.isChecked():
            parts.append("выделение")
        if self.include_problems.isChecked():
            parts.append("проблемы")
        return ", ".join(parts) if parts else "без контекста"

    # Sending
    def _quick_result_dialog(self):
        if self._quick_result is None:
            parent = self.main_window if isinstance(self.main_window, QtWidgets.QWidget) else self
            self._quick_result = _QuickAIResult(parent)
            self._quick_result.answered.connect(self._remember_quick_answer)
        return self._quick_result

    def _remember_quick_answer(self, answer):
        self._current_answer[:] = [answer]

    def _close_quick_result(self):
        if self._quick_result is not None:
            self._quick_result.close()

    def send_quick_action(self, prompt: str, *, context=""):
        """Run a focused request with no chat history, delegation or tool catalogue."""
        result = self._quick_result_dialog()
        if self._access_mode() == "write_only":
            result.show_problem("Включите чтение в разрешениях агента для быстрых действий.")
            return False
        return result.start(self._service(), prompt, context)

    def send_with_context(self, prompt: str, *, editor=None):
        if self._access_mode() == "write_only":
            return self.send_quick_action(prompt)
        if not callable(getattr(editor, "get_code", None)):
            editor = self._editor_for_chat()
        get_code = getattr(editor, "get_code", None)
        if not callable(get_code):
            self._quick_result_dialog().show_problem("Откройте исходный файл в редакторе.")
            return False
        text_editor = getattr(editor, "editor", None)
        cursor = text_editor.textCursor() if text_editor is not None else None
        selection = self._selection_context(cursor) if cursor is not None else None
        file_path = getattr(editor, "file_path", None)
        context = AIService.build_context_block(
            file_path=str(file_path) if file_path else None,
            language=getattr(editor, "language", ""),
            selection=selection,
            code=None if selection else self._editor_context(editor),
        )
        return self.send_quick_action(prompt, context=context)

    # Commands, mentions and scoped context
    def _scope(self) -> str:
        from utils.settings_manager import get_settings_manager
        value = str(get_settings_manager().get_setting("ai_context_scope", "none") or "none")
        return value if value in ("project", "file", "open_files", "none") else "none"

    def _set_scope(self, scope: str):
        if scope not in SCOPE_LABELS:
            return
        from utils.settings_manager import get_settings_manager
        sm = get_settings_manager()
        sm.settings["ai_context_scope"] = scope
        sm.save_settings()
        # Keep the radio menu in sync with the chosen scope.
        actions = getattr(self, "_scope_actions", {}) or {}
        for key, action in actions.items():
            action.setChecked(key == scope)
        self._set_button_label(self.scope_btn, SCOPE_LABELS[scope])
        self.scope_btn.setToolTip("Контекст запроса: " + SCOPE_LABELS[scope])
        self._fit_composer_buttons()
        self._append_step(f"Контекст: {SCOPE_LABELS[scope]}")

    def sync_scope_with_project(self):
        """Pick a sensible context when the workspace changes.

        * opening a project selects ``project`` (unless the user deliberately
          picked a different scope for this project before);
        * closing the project falls back to ``none``;
        * an explicit file/open-files choice is never overwritten.

        The previous version forced ``project``/``none`` on every call, which
        silently reverted the "текущий файл" option back to a project scope.
        """
        window = self.main_window
        project = getattr(window, "current_project", None) if window else None
        root = getattr(project, "root_path", None) if project else None
        current = self._scope()
        # The "@" completion list belongs to the previous workspace otherwise.
        self._entries_cache = None
        job = getattr(self, "_entries_job", None)
        if job is not None:
            job[1].set()
            self._entries_job = None
        # Restore the saved conversation once per project.
        if root and str(root) != getattr(self, "_session_root", None):
            self._close_quick_result()
            if self._worker is not None:
                self.stop_request()
                self._discard_worker()
                self._restore_composer_after_request()
                self._queue = []
                self._render_queue_chip()
            for client in list(getattr(self, "_mcp_clients", {}).values()):
                try:
                    client.close()
                except Exception:
                    pass
            self._mcp_clients = {}
            self._session_root = str(root)
            self.load_chat_session()
            if self._loaded_session_preferences:
                self._refresh_menus()
                return
        elif not root:
            self._session_root = None
        if root:
            # A project is open: keep an explicit file choice, otherwise use
            # the project-wide context.
            if current in ("file", "open_files"):
                self._refresh_menus()
                return
            wanted = "project"
        else:
            # Nothing to attach project-wide; keep "file" (it still resolves to
            # the open editor) and only drop a project scope.
            wanted = "none" if current == "project" else current
        if current == wanted:
            self._refresh_menus()
            return
        from utils.settings_manager import get_settings_manager
        sm = get_settings_manager()
        sm.settings["ai_context_scope"] = wanted
        sm.save_settings()
        self._refresh_menus()

    def close_project_context(self):
        self._close_quick_result()
        self._clear_attachments()
        self._stop_agent_team()
        self._discard_worker()
        self._reset_run()
        self._restore_composer_after_request()
        self._queue.clear()
        self._render_queue_chip()
        self._history.clear()
        self._reset_session_stats()
        self._clear_transcript_widgets()
        self._active_session_id = None
        self._session_records = []
        for client in self._mcp_clients.values():
            try:
                client.close()
            except Exception:
                logger.debug("Ошибка закрытия MCP-клиента", exc_info=True)
        self._mcp_clients.clear()
        self.sync_scope_with_project()
        self._append_welcome()

    def _collect_project_context(self, mentions=None) -> str:
        """Attach @-mentioned files, or a compact map for on-demand reads.

        File contents come from the stat-cache in ``services.ai_context``: an
        unchanged file is sent from memory, so repeated requests and repeated
        @-mentions do not re-read the disk.
        """
        window = self.main_window
        if window is None:
            return ""
        root = None
        try:
            project = getattr(window, "current_project", None)
            root = Path(getattr(project, "root_path", "")) if project else None
        except Exception:
            root = None
        if root is None or not root.is_dir():
            editor = window.get_current_editor() if hasattr(window, "get_current_editor") else None
            file_path = getattr(editor, "file_path", None) if editor else None
            if file_path:
                root = Path(str(file_path)).parent
        if root is None or not root.is_dir():
            return ""
        if getattr(self, "_defer_project_context", False):
            self._pending_project_context = (str(root), list(mentions or []))
            return ""
        from services.ai_context import render_project_context
        return render_project_context(root, mentions)

    def _choose_attachments(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, "Прикрепить файлы", "",
            "Фото и документы (*.jpg *.jpeg *.png *.webp *.gif *.pdf *.tif *.tiff *.xps *.epub *.md *.markdown *.doc *.docx *.odt *.rtf *.xls *.xlsx *.ods *.ppt *.pptx *.odp);;Все файлы (*)",
        )
        self._attach_files(paths)

    def _attach_files(self, paths):
        if not paths:
            return
        if self._access_mode() == "write_only":
            self._append_notice("Вложения доступны в режиме с разрешённым чтением.", "warn")
            return
        for filename in paths:
            try:
                path = Path(filename).resolve()
                if not path.is_file():
                    raise ValueError("выберите обычный файл")
            except (OSError, RuntimeError, ValueError) as exc:
                self._append_notice(f"{Path(filename).name}: {exc}", "warn")
                continue
            if path not in self._attachments:
                if len(self._attachments) == 8:
                    self._append_notice("Можно прикрепить до восьми файлов.", "warn")
                    break
                self._attachments.append(path)
        self._render_attachments()

    def _render_attachments(self):
        while self.attachment_layout.count():
            self.attachment_layout.takeAt(0).widget().deleteLater()
        for path in self._attachments:
            button = QtWidgets.QPushButton(f"{path.name}  ×", self.composer)
            button.setToolTip(f"Удалить вложение\n{path}")
            button.clicked.connect(lambda _, selected=path: self._remove_attachment(selected))
            self.attachment_layout.addWidget(button)

    def _remove_attachment(self, path):
        self._attachments.remove(path)
        self._render_attachments()

    def _clear_attachments(self):
        self._attachments.clear()
        self._render_attachments()

    def _set_agent_busy(self, busy: bool) -> None:
        handler = getattr(self.main_window, "set_agent_busy", None)
        if callable(handler):
            handler(busy)

    def _navigate_browser(self, window, url_text: str) -> str:
        """Open an http(s) address in the Windows default browser."""
        del window
        from services.system_browser import open_default_browser

        url = QtCore.QUrl.fromUserInput(str(url_text or ""))
        if url.scheme() not in ("http", "https") or not url.host() or url.userInfo():
            raise RuntimeError("Укажи адрес http:// или https://.")
        open_default_browser(url.toString(QtCore.QUrl.UrlFormattingOption.RemovePassword))
        import os
        if os.name == "nt":
            return "Адрес открыт в браузере Windows по умолчанию."
        return "Адрес открыт в браузере по умолчанию."

    def focus_input(self):
        """Поставить курсор в поле запроса агента."""
        self.input.setFocus()
        cursor = self.input.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        self.input.setTextCursor(cursor)

    def send_message(self):
        raw = self.input.toPlainText().strip()
        attachments = tuple(getattr(self, "_attachments", ()))
        if not raw and not attachments:
            return
        if (raw.casefold().rstrip(".!…") in {"продолжай", "продолжи"}
                and self._worker is None and self._run_record and self._run_record.resumable):
            self.resume_task()
            if self._worker:
                self.input.clear()
            return
        parsed = parse_input(raw)
        if parsed.is_command and self._run_command(parsed):
            self.input.clear()
            return
        options = {}
        label = ""
        if attachments:
            if self._access_mode() == "write_only":
                self._append_notice("Удалите вложения или включите чтение в разрешениях агента.", "warn")
                return
            options["attachment_paths"] = attachments
            label = "\n\nВложения: " + ", ".join(path.name for path in attachments)
            raw = (raw or "Ознакомься с вложениями и кратко опиши их содержимое.") + label
        find = getattr(self.main_window, "_find_special_tab", None)
        host = find("agentTeam") if callable(find) else None
        if host is not None:
            group, index = host
            team = group.widget(index)
            # An already open team tab keeps its queue. New chats stay single-model.
            if self._worker is not None:
                self._append_notice("Дождитесь завершения текущего ответа.", "warn")
            elif team.busy:
                if team.enqueue(raw, **options):
                    self.input.clear()
                    if attachments:
                        self._clear_attachments()
            elif team.submit(raw, **options):
                self.input.clear()
                if attachments:
                    self._clear_attachments()
            return
        mentions = parsed.mentions
        text = parsed.text + label if parsed.text else raw
        self._clear_welcome()
        self._pending_project_context = None
        self._defer_project_context = True
        try:
            context = self._context_for(mentions)
        finally:
            self._defer_project_context = False
        if self._pending_project_context is not None:
            context = (context, self._pending_project_context)
        if self._send(text, context, mentions=mentions, **options) is not False:
            self.input.clear()
            if attachments:
                self._clear_attachments()

    def _context_for(self, mentions=None) -> str:
        if self._access_mode() == "write_only":
            return ""
        scope = self._scope()
        if mentions:
            base = self._collect_project_context(mentions)
            if self._scope() == "file":
                base = (base + "\n\n" + self._collect_file_context()).strip()
                return base
            extras = self._collect_context(exclude_file=(self._scope() == "file"))
            return (base + "\n\n" + extras).strip() if extras else base
        if scope == "project":
            base = self._collect_project_context(None)
        elif scope == "open_files":
            base = self._collect_open_files_context()
        elif scope == "file":
            return self._collect_file_context()
        else:
            base = ""
        extras = self._collect_context(exclude_file=(scope == "file"))
        return (base + "\n\n" + extras).strip() if extras else base

    def _collect_open_files_context(self) -> str:
        """Attach current editor buffers, including unsaved changes."""
        window = self.main_window
        if window is None or not hasattr(window, "editor_groups"):
            return ""
        parts = []
        seen = set()
        for group in window.editor_groups():
            for index in range(group.count()):
                editor = group.widget(index)
                path = getattr(editor, "file_path", None)
                if not path or not hasattr(editor, "get_code"):
                    continue
                try:
                    identity = str(Path(path).resolve())
                except OSError:
                    identity = str(path)
                if identity in seen:
                    continue
                seen.add(identity)
                text = self._editor_context(editor, 3500)
                parts.append(f"Открытый файл {path}:\n```\n{text}\n```")
                if len(parts) >= 12:
                    parts.append("… (показаны первые 12 текстовых файлов)")
                    break
            if len(parts) >= 12:
                break
        return ("<open_files>\n" + "\n\n".join(parts) + "\n</open_files>") if parts else ""

    def _run_command(self, parsed) -> bool:
        """Execute a slash command; returns True when it was handled."""
        command = parsed.command
        arg = parsed.command_arg
        service = self._service()
        if command.name == "help":
            lines = "\n".join(f"**{c.usage}** — {c.description}" for c in COMMANDS)
            self._append_assistant("Команды чата:\n\n" + lines +
                                   "\n\n`@путь/к/файлу` — прикрепить файл проекта.",
                                   mark_thinking=False)
            return True
        if command.name == "clear":
            self.clear_conversation()
            return True
        if command.name == "status":
            self.show_run_status()
            return True
        if command.name == "resume":
            self.resume_task()
            return True
        if command.name == "stop":
            self.stop_request()
            return True
        if command.name == "model":
            if arg:
                self._set_model(arg)
            else:
                self._append_step(f"Модель: {service.model} · {service.provider.label}")
            return True
        if command.name == "provider":
            if arg:
                self._set_provider(arg)
            else:
                self._append_step(f"Провайдер: {service.provider.label}")
            return True
        if command.name == "models":
            self._show_models(service)
            return True
        if command.name == "free":
            self._show_free_models()
            return True
        if command.name == "context":
            if arg in SCOPE_LABELS:
                self._set_scope(arg)
            else:
                self._append_step(f"Контекст: {SCOPE_LABELS.get(self._scope())} "
                                  "· /context project|open_files|file|none")
            return True
        if command.name == "mode":
            from services.ai_service import TEACHING_MODE_LABELS
            if arg in TEACHING_MODE_LABELS:
                self.set_mode(arg)
            else:
                self._append_step(
                    f"Режим: {TEACHING_MODE_LABELS.get(service.mode, service.mode)} "
                    "· /mode solve|teach")
            return True
        if command.name == "strictness":
            from services.ai_service import TEACH_STRICTNESS_LABELS
            if arg in TEACH_STRICTNESS_LABELS:
                self.set_strictness(arg)
            else:
                self._append_step(
                    "Строгость наставника: "
                    f"{TEACH_STRICTNESS_LABELS.get(service.teach_strictness)} "
                    "· /strictness soft|normal|strict")
            return True
        if command.name == "reasoning":
            from services.ai_service import REASONING_HINTS, REASONING_LABELS
            if arg:
                self._set_reasoning_effort(arg)
            else:
                current = self._reasoning_effort()
                self._append_step(
                    f"Размышления: {REASONING_LABELS[current]} — {REASONING_HINTS[current]} "
                    "· /reasoning auto|none|low|medium|high")
            return True
        if command.name == "mcp":
            self._show_mcp()
            return True
        prompts = {
            "explain": "Объясни этот код шаг за шагом.",
            "tests": "Сгенерируй модульные тесты (pytest) для этого кода.",
            "fix": "Найди ошибки в этом коде и покажи исправленный вариант.",
            "review": "Сделай короткое code review: сильные и слабые места.",
        }
        if command.name in prompts:
            self.send_with_context(prompts[command.name])
            return True
        return False

    def _show_models(self, service):
        """Ask the provider for its model list in the background.

        This used to be a blocking HTTP GET on the UI thread (timeout up to
        180 s), which froze the whole window while it waited.
        """
        if getattr(self, "_models_worker", None) is not None:
            self._append_step("Список моделей уже загружается…")
            return
        provider_label = service.provider.label
        self._append_step(f"Запрашиваю модели {provider_label}…")

        worker = _ModelsWorker(service, self)

        def _loaded(ids):
            self._append_step(f"Модели {provider_label}: {len(ids)}")
            self._append_assistant(
                "\n".join(f"- `{m}`" for m in ids[:60]) or "Список пуст.",
                mark_thinking=False)

        def _failed(message):
            self._append_notice(f"Список моделей недоступен: {message}", "warn")

        def _done():
            self._models_worker = None

        worker.loaded.connect(_loaded)
        worker.failed.connect(_failed)
        worker.finished.connect(_done)
        self._models_worker = worker
        worker.start()

    def _show_free_models(self):
        from services.ai_providers import models_for
        lines = []
        seen = set()
        for spec in PROVIDERS.values():
            free = [m for m in models_for(spec.key)
                    if m.free and m.id.casefold() not in seen]
            if not free:
                continue
            seen.update(m.id.casefold() for m in free)
            key_line = f" — ключ: {spec.key_url}" if spec.key_url else ""
            lines.append(f"**{spec.label}**{key_line}")
            lines.extend(f"- `{m.id}` — {m.label}" for m in free)
        self._append_assistant("Бесплатные варианты:\n\n" + "\n".join(lines) +
                               "\n\nСменить: `/provider openrouter` и `/model <id>`.",
                               mark_thinking=False)

    def _show_mcp(self):
        from services.ide_mcp import IDEMCP

        servers = getattr(self, "_mcp_clients", {})
        menu = QtWidgets.QMenu(self)
        menu.setObjectName("aiContextMenu")
        menu.setToolTipsVisible(True)
        built_in = IDEMCP(self._build_local_tools()).list_tools()
        ide = menu.addMenu(f"Kvelyra · {len(built_in)}")
        ide.setToolTipsVisible(True)
        for tool in built_in:
            row = ide.addAction(tool["name"])
            row.setToolTip(tool["description"])
            row.setEnabled(False)
        for config in self._mcp_server_configs():
            client = servers.get(config.name)
            if client is None:
                row = menu.addAction(f"{config.label} · ожидает подключения")
                row.setEnabled(False)
                continue
            entries = menu.addMenu(f"{config.label} · {len(client.tools)}")
            for tool in client.tools:
                row = entries.addAction(tool.name)
                row.setToolTip(tool.description)
                row.setEnabled(False)
            if "resources" in getattr(client, "capabilities", {}):
                entries.addAction("Ресурсы MCP").setEnabled(False)
            if entries.isEmpty():
                entries.addAction("Нет инструментов").setEnabled(False)
        mode = self._access_mode()
        if mode != "full":
            menu.addSeparator()
            menu.addAction("Внешние MCP-серверы доступны в режиме «Полный»").setEnabled(False)
        if self.main_window is not None:
            menu.addSeparator()
            menu.addAction("Настройки…", self.main_window.action_open_settings)
        anchor = self.more_btn
        menu.exec(anchor.mapToGlobal(QtCore.QPoint(0, anchor.height())))
        menu.deleteLater()

    def _set_model(self, model: str):
        from utils.settings_manager import get_settings_manager
        sm = get_settings_manager()
        sm.settings["ai_model"] = model.strip()
        sm.settings["ai_active_profile"] = ""
        sm.save_settings()
        self.refresh_model_label()
        self._append_step(f"Модель: {model.strip()}")

    def _set_provider(self, key: str):
        key = key.strip().lower()
        self._load_provider_keys()
        spec = self._connections.find(key)
        if not spec:
            spec = next((s for s in self._connections.available() if s.label.casefold() == key.casefold()), None)
        if not spec:
            self._append_notice(f"Неизвестный провайдер «{key}». Откройте «Провайдеры и ключи».", "warn")
            return
        self._switch_provider_model(spec.key, self._connections.model(spec))

    def _set_profile(self, profile_id: str):
        from utils.settings_manager import get_settings_manager
        sm = get_settings_manager()
        profiles = sm.get_setting("ai_profiles", [])
        profile = next((item for item in profiles if isinstance(item, dict)
                        and str(item.get("id") or "") == str(profile_id)), None) \
            if isinstance(profiles, list) else None
        if not profile_id:
            sm.settings["ai_active_profile"] = ""
        elif profile is None:
            self._append_notice("Профиль не найден. Проверьте настройки ИИ-агента.", "warn")
            sm.settings["ai_active_profile"] = ""
        else:
            sm.settings["ai_active_profile"] = str(profile_id)
        sm.save_settings()
        # Rebuild the picker outside this QAction's own signal emission.
        QtCore.QTimer.singleShot(0, self._refresh_menus)
        self.refresh_status()
        if profile is not None:
            self._append_step(f"Профиль: {profile.get('name') or profile_id}")

    def _send(self, prompt: str, context: str, mentions=None, *, attachment_paths=(),
              on_worker_created=None, resume=None):
        # A message typed while the model is still answering is queued instead
        # of being rejected; it is sent automatically when the current answer
        # finishes (see _drain_queue).
        if self._worker is not None:
            self._enqueue(prompt, context, mentions, attachment_paths=attachment_paths)
            return
        service = self._service()
        problem = service.configuration_problem()
        if problem:
            self._append_notice("⚠ " + problem, "warn")
            self.refresh_status()
            return False
        if attachment_paths and self._access_mode() == "write_only":
            self._append_notice("Вложения доступны в режиме с разрешённым чтением.", "warn")
            return False
        self._clear_welcome()
        self._save_run_timer.stop()
        self._drop_task_card()
        self._run_record = None
        self._append_user("Продолжить · " + prompt if resume else prompt)
        self._clear_activity()
        self._request_time = time.monotonic()
        self._prior_seconds = resume.seconds if resume else 0
        self._show_activity("Запрос выполняется")
        self._current_answer.clear()
        self._stream_open = False
        self._set_stop_available(True)
        self.status_label.setVisible(False)

        access_mode = self._access_mode()
        project_context = None
        if isinstance(context, tuple):
            context, project_context = context
        if access_mode == "write_only":
            context = ""
            project_context = None
        worker = AIWorker(service, prompt, [] if access_mode == "write_only" else list(self._history), context, self,
                          mcp_servers=self._mcp_server_configs(),
                          mcp_clients=getattr(self, "_mcp_clients", {}),
                          local_tools=None, mcp_enabled=self._mcp_enabled())
        worker.project_context = project_context
        worker.attachment_paths = attachment_paths
        worker.local_tools = self._build_local_tools(should_stop=lambda: worker._stop)
        worker.session_path = self._session_path()
        if isinstance(service, AIService) and not service.is_teaching and not service.is_cursor and access_mode != "write_only":
            from services.agent_run import AgentRun
            worker.agent_run = AgentRun(prompt, self._project_root(), previous=resume,
                                        attachments=bool(attachment_paths))
            self._task_changed(worker.agent_run.snapshot())

        # Disconnect alone cannot revoke signals already queued by another
        # thread when the user switches chats or projects.
        def bind(signal, callback):
            def deliver(*args):
                if self._worker is worker:
                    callback(*args)
            signal.connect(deliver)

        bind(worker.request_started, self._on_request_started)
        bind(worker.tokens_changed, self._preview_tokens)
        bind(worker.chunk, self._on_chunk)
        bind(worker.reasoning, self._on_reasoning)
        bind(worker.tool_started, self._on_tool_started)
        bind(worker.task_changed, self._task_changed)
        bind(worker.tool_finished, self._on_tool_finished)
        bind(worker.finished_ok, lambda answer: self._on_finished(prompt, answer))
        bind(worker.failed, self._on_failed)
        bind(worker.temp_files_removed, self._on_temp_files_removed)
        bind(worker.finished, self._cleanup_worker)
        saved_context = (context, project_context) if project_context is not None else context
        self._last_request = (prompt, saved_context, mentions, attachment_paths)
        self._history_before_request = len(self._history)
        self._worker = worker
        estimate = estimate_draft(prompt)
        if estimate:
            self._preview_tokens(dict(input=estimate, output=0, total=estimate, estimated=True))
        if on_worker_created is not None:
            on_worker_created(worker)
        self._set_agent_busy(True)
        worker.start()

    # Message queue
    def _enqueue(self, prompt: str, context: str, mentions=None, *, attachment_paths=()):
        if getattr(self, "_queue", None) is None:
            self._queue = []
        self._queue.append((prompt, context, mentions, attachment_paths))
        self._render_queue_chip()

    def clear_queue(self) -> int:
        """Drop every queued message. Returns how many were discarded."""
        count = len(getattr(self, "_queue", []) or [])
        self._queue = []
        self._render_queue_chip()
        if count:
            self._append_notice(f"Очередь очищена ({count}).")
        return count

    def _render_queue_chip(self):
        """Small hint above the composer showing how many messages wait."""
        count = len(getattr(self, "_queue", []) or [])
        chip = getattr(self, "queue_chip", None)
        if chip is None:
            return
        try:
            from widgets.animations import fade_in, fade_out, DURATION
            duration = DURATION["fast"]
        except Exception:
            fade_in = fade_out = None
            duration = 120
        if count:
            paused = self._worker is None and self._run_record and self._run_record.resumable
            chip.setText(f"Продолжить очередь · {count}" if paused else f"В очереди сообщений: {count}")
            chip.setEnabled(self._worker is None)
            chip.setCursor(QtCore.Qt.CursorShape.PointingHandCursor if paused else QtCore.Qt.CursorShape.ArrowCursor)
            if chip.isHidden():
                chip.show()
                if fade_in is not None:
                    try:
                        fade_in(chip, duration=duration)
                        return
                    except Exception:
                        pass
            return
        if fade_out is not None:
            try:
                fade_out(chip, duration=duration)
            except Exception:
                chip.setVisible(False)
        else:
            chip.setVisible(False)
        # Safety net: never leave a stale "N in queue" chip on screen.
        def _force_hide():
            try:
                if not self.pending_count():
                    chip.setVisible(False)
            except RuntimeError:
                # The panel (and the chip) may be gone by then.
                pass

        QtCore.QTimer.singleShot(duration + 60, _force_hide)

    def _drain_queue(self):
        """Send the next queued message once the current answer is done."""
        queue = getattr(self, "_queue", None) or []
        if not queue:
            self._render_queue_chip()
            return
        item = queue.pop(0)
        prompt, context, mentions, paths = item[:4]
        self._render_queue_chip()
        options = {"attachment_paths": paths} if paths else {}
        chat = self._active_session_id
        def send_next():
            if chat == self._active_session_id:
                self._send(prompt, context, mentions, **options)
        QtCore.QTimer.singleShot(0, send_next)

    def pending_count(self) -> int:
        return len(getattr(self, "_queue", []) or [])

    def _on_chunk(self, piece: str):
        """Batch only visible text. Render Markdown once when the answer is complete."""
        if not piece:
            return
        self._preview_text = (self._preview_text + piece)[-6000:]
        if not self._stream_open:
            self._stream_open = True
            self._show_activity("Пишу ответ")
            bubble = _UserBubble(self._thinking_placeholder(), side="in")
            bubble.setObjectName("aiThinkingBubble")
            self._thinking_bubbles = [bubble]
            self._thinking_bubble = bubble
            self._insert_bubble(bubble)
        if not self._preview_timer.isActive():
            self._preview_timer.start()

    def _paint_preview(self):
        bubble = getattr(self, "_thinking_bubble", None)
        if not self._stream_open or bubble is None:
            return
        follow = self._at_bottom()
        bubble._text = self._preview_text
        bubble.label.setText(self._preview_text)
        self._relayout_transcript()
        if follow:
            QtCore.QTimer.singleShot(0, self._scroll_to_latest)

    def _discard_preview(self):
        self._preview_timer.stop()
        self._stream_open = False
        self._preview_text = ""
        self._drop_thinking()

    def _thinking_placeholder(self) -> str:
        """Live status line shown while the model works."""
        text = "Думает…"
        reasoning = getattr(self, "_reasoning_chars", 0)
        if reasoning and self._show_reasoning():
            # Approximate word count keeps the line short but shows progress.
            text += f"  ·  размышлений: ≈{max(1, reasoning // 5)} слов"
        return text

    @staticmethod
    def _show_reasoning() -> bool:
        try:
            from utils.settings_manager import get_settings_manager
            return bool(get_settings_manager().get_setting("ai_show_reasoning", True))
        except Exception:
            return True

    def _on_reasoning(self, chars: int):
        self._reasoning_chars = chars
        if not self._stream_open:
            self._activity_text = self._thinking_placeholder()

    def _on_finished(self, prompt: str, answer: str):
        self._stream_open = False
        reason = getattr(self._worker, "stop_reason", "")
        if not answer or getattr(self._worker, "_stop", False):
            phase = "stopped" if getattr(self._worker, "_stop", False) else "incomplete"
        elif reason in ("stalled", "incomplete", "stopped"):
            phase = reason
        elif reason == "empty" or getattr(self._worker, "truncated", False):
            phase = "incomplete"
        else:
            phase = "completed"
        record = self._finish_run(phase)
        self._current_answer[:] = [answer] if answer else []
        self._answer_truncated = bool(getattr(self._worker, "truncated", False))
        usage = dict(getattr(self._worker, "usage", {}) or {})
        # Keep the servers this request connected so the next one reuses them.
        clients = dict(getattr(self._worker, "mcp_clients", {}) or {})
        if clients or getattr(self._worker, "mcp_refreshed", False):
            self._mcp_clients = clients
        for error in list(getattr(self._worker, "mcp_errors", []) or []):
            self._append_notice(f"MCP недоступен — {error}", "warn")
        self._clear_activity()
        self._drop_thinking()
        self._reasoning_chars = 0
        self._finish_tokens(usage, bool(answer))
        detail = getattr(getattr(self._worker, "service", None), "last_stop_detail", "")
        if answer:
            if detail and not record and detail not in answer:
                self._append_notice(detail, "warn")
            self._append_assistant(answer, mark_thinking=False)
            if getattr(self, "_answer_truncated", False):
                # The provider hit its own output ceiling even after automatic
                # continuations; there is no local token limit to raise any more.
                self._append_notice(
                    "⚠ Провайдер оборвал ответ на своём лимите вывода. "
                    "Напишите «продолжи» или смените модель на более мощную.", "warn")
            self._history.append(AIMessage("user", prompt))
            self._history.append(AIMessage("assistant", answer))
        elif not record:
            self._append_notice("Запрос остановлен.")
        if record and record.resumable:
            record.reason = detail
            self._show_task_card()
        if answer or usage or record:
            self.save_chat_session()
        self._last_author = "assistant"
        QtCore.QTimer.singleShot(0, self._scroll_to_latest)
        self.refresh_status()

    def _preview_tokens(self, values):
        # Provisional figures never enter the saved chat or the billing total.
        self._live_stats = values
        self._update_stats_line()

    def _finish_tokens(self, usage, answered):
        meter = getattr(self._worker, "meter", None)
        preview = meter.snapshot() if meter is not None else self._live_stats
        self._live_stats = None
        if usage or answered:
            self._record_session_stats(usage or {}, preview)
        else:
            self._update_stats_line()

    def _record_session_stats(self, usage: dict, preview=None) -> None:
        last = breakdown(usage)
        if preview:
            for key in ("calls", "elapsed_ms", "generation_ms"):
                last[key] = preview.get(key)
            if last["total"] is None and preview.get("total"):
                last["estimate"] = preview["total"]
                last["estimated_output"] = preview.get("output")
                last["estimated_input"] = preview.get("input")
        if self._session_stats is None:
            self._session_stats = {"total": 0, "measured": 0, "unreported": 0}
        stats = self._session_stats
        stats["last"] = last
        if last["total"] is None:
            stats["unreported"] += 1
        else:
            stats["total"] += last["total"]
            stats["measured"] += 1
        self._update_stats_line()

    def _update_stats_line(self) -> None:
        label = getattr(self, "stats_label", None)
        if label is None:
            return
        stats, live = self._session_stats, self._live_stats
        if not stats and not live and not self._draft_tokens:
            label.hide()
            label.clear()
            label.setToolTip("")
            return

        from widgets.TokenStats import token_lines
        options, detail = token_lines(stats, live, self._draft_tokens)
        width = label.width() - 12 if label.isVisible() else max(280, self.width() - 40)
        metrics = label.fontMetrics()
        line = next((s for s in options if metrics.horizontalAdvance(s) <= width), options[-1])
        if label.text() != line:
            label.setText(line)
        if label.toolTip() != detail:
            old_tip = label.toolTip()
            label.setToolTip(detail)
            if (label.underMouse() and QtWidgets.QToolTip.isVisible()
                    and QtWidgets.QToolTip.text() == old_tip):
                QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), detail, label)
        label.show()

    def _restore_session_stats(self, value) -> None:
        self._live_stats = None
        self._session_stats = None
        if isinstance(value, dict) and isinstance(value.get("last"), dict):
            counts = {key: value.get(key) for key in ("total", "measured", "unreported")}
            fields = ("total", "input", "output", "cached", "uncached", "reasoning", "calls",
                      "elapsed_ms", "generation_ms", "estimate", "estimated_input", "estimated_output")
            last = {key: value["last"].get(key) for key in fields}
            if (all(type(n) is int and n >= 0 for n in counts.values())
                    and all(n is None or type(n) is int and n >= 0 for n in last.values())):
                self._session_stats = {**counts, "last": last}
        self._update_stats_line()

    def _reset_session_stats(self) -> None:
        self._restore_session_stats(None)

    def _drop_task_card(self):
        if self._task_card is not None:
            self._remove_widget(self._task_card)
            self._task_card = None

    def _task_changed(self, record):
        self._run_record = record
        # Coalesce a burst of tool calls into one atomic session write.
        if not self._save_run_timer.isActive():
            self._save_run_timer.start()

    def _show_task_card(self, *, expanded=False):
        from widgets.AgentProgress import TaskCard
        self._drop_task_card()
        self._clear_welcome()
        self._task_card = TaskCard(self._run_record, expanded=expanded)
        self._task_card.resume_requested.connect(self.resume_task)
        self._add_message_widget(self._task_card)
        QtCore.QTimer.singleShot(0, self._scroll_to_latest)

    def show_run_status(self):
        if self._run_record is None:
            self._append_notice("В этом диалоге ещё нет отчёта о задаче.")
            return
        if self._request_time is not None:
            self._run_record.seconds = self._prior_seconds + int(time.monotonic() - self._request_time)
        self._show_task_card(expanded=True)

    def _restore_run(self, session):
        from services.agent_run import RunRecord
        self._run_record = RunRecord.restore(session.get("agent_run"))
        if self._run_record and self._run_record.resumable:
            self._show_task_card()

    def _reset_run(self):
        self._save_run_timer.stop()
        self._drop_task_card()
        self._run_record = None
        self._last_request = None
        self._history_before_request = 0
        self._current_answer.clear()

    def _finish_run(self, phase):
        self._save_run_timer.stop()
        run = getattr(self._worker, "agent_run", None)
        if run is not None:
            self._run_record = run.snapshot(phase)
            self._drop_task_card()
        return self._run_record

    def resume_task(self):
        record = self._run_record
        if self._worker is not None or self._team_is_busy():
            self._append_notice("Дождитесь завершения текущей задачи.")
            return
        if not record or not record.resumable:
            self._append_notice("В этом диалоге нет прерванной задачи.")
            return
        if self._access_mode() == "write_only":
            self._append_notice("Для продолжения нужен режим с доступом к чтению.", "warn")
            return
        paths = tuple(self._attachments)
        if record.attachments and not paths:
            self._append_notice("Вновь приложите файлы исходной задачи и нажмите «Продолжить».")
            return
        # Context, access rights and tool availability are recomputed. Neither
        # attachment paths nor active shell session IDs survive a checkpoint.
        context = record.brief()
        root = self._project_root()
        if root and self._scope() == "project":
            context = (context, (root, []))
        if self._send(record.goal, context, attachment_paths=paths, resume=record) is not False and paths:
            self._clear_attachments()

    def regenerate_last(self) -> bool:
        """Re-send the most recent user message, replacing its answer."""
        request = getattr(self, "_last_request", None)
        if request is None or self._worker is not None:
            return False
        prompt, context, mentions, paths = request
        # Truncate back to the point the request started from. Blindly popping
        # the last two entries would delete an earlier successful turn when the
        # previous attempt failed or was stopped before touching the history.
        keep = getattr(self, "_history_before_request", None)
        if isinstance(keep, int) and 0 <= keep <= len(self._history):
            del self._history[keep:]
        options = {"attachment_paths": paths} if paths else {}
        self._send(prompt, context, mentions, **options)
        return True

    def _replace_stream_with_markdown(self, answer: str):
        """Kept for compatibility: drop the placeholder and render the answer."""
        self._drop_thinking()
        self._append_assistant(answer, mark_thinking=False)

    def _on_failed(self, message: str):
        self._stream_open = False
        self._clear_activity()
        self._drop_thinking()
        self._append_notice("⚠ " + message, "warn")
        usage = getattr(self._worker, "usage", None) or getattr(
            getattr(self._worker, "service", None), "last_usage", {})
        self._finish_tokens(usage, False)
        record = self._finish_run("failed")
        if record:
            self._show_task_card()
        if usage or record:
            self.save_chat_session()

    def _on_temp_files_removed(self, removed):
        """Report temporary files the agent created and the toolbox deleted."""
        names = [str(name) for name in (removed or []) if str(name).strip()]
        if not names:
            return
        listed = ", ".join(sorted(names)[:8])
        if len(names) > 8:
            listed += f" и ещё {len(names) - 8}"
        self._append_notice(f"🧹 Удалены временные файлы агента: {listed}")

    def _cleanup_worker(self):
        worker = self._worker
        if worker is not None:
            # A request can fail after connecting MCP servers but before it
            # returns a final answer. Keep those clients reachable for cleanup
            # and reuse on the next turn instead of orphaning their processes.
            clients = dict(getattr(worker, "mcp_clients", {}) or {})
            if getattr(worker, "mcp_refreshed", False):
                self._mcp_clients = clients
            elif clients:
                self._mcp_clients.update(clients)
            worker.deleteLater()
        self._worker = None
        self._restore_composer_after_request()
        # An explicit stop or failed run must not launch another edit immediately.
        if self._run_record and self._run_record.resumable:
            self._render_queue_chip()
        else:
            self._drain_queue()
        self._set_agent_busy(self._worker is not None)

    def _set_stop_available(self, running: bool) -> None:
        """Swap the send button for Stop while a request is still running."""
        self.stop_btn.setVisible(bool(running))
        self.send_btn.setVisible(not running)
        self.send_btn.setEnabled(not running)

    def _team_is_busy(self) -> bool:
        team = self._agent_team_tab()
        return team is not None and bool(getattr(team, "busy", False))

    def _restore_composer_after_request(self):
        """Return the composer to its idle controls after a request ends."""
        self._set_stop_available(False)
        self.refresh_status()

    def stop_request(self):
        if self._worker is not None:
            self._worker.stop()
        team = self._agent_team_tab()
        if team is None:
            return
        cancel = getattr(team, "_cancel", None)
        applying = getattr(team, "_applying", None)
        if (cancel is not None and not cancel.is_set()) or applying is not None:
            team.stop()

    def keyPressEvent(self, event):
        # Esc stops a streaming answer, like the reference chat UIs.
        if event.key() == QtCore.Qt.Key.Key_Escape and (
                self._worker is not None or self._team_is_busy()):
            self.stop_request()
            event.accept()
            return
        super().keyPressEvent(event)

    # Inline completion for "/" commands and "@" mentions
    def _project_entries(self):
        """Refresh @-completion in the background and discard stale scans."""
        from threading import Event

        window = self.main_window
        project = getattr(window, "current_project", None)
        root = str(project.root_path) if getattr(project, "root_path", None) else None
        if not root:
            editor = window.get_current_editor() if window else None
            path = getattr(editor, "file_path", None)
            root = str(Path(path).parent) if path else None
        if not root:
            return ()
        cache = getattr(self, "_entries_cache", None)
        if cache is not None and cache[0] == root:
            return cache[1]
        job = getattr(self, "_entries_job", None)
        if job is not None:
            if job[0] == root:
                return ()
            job[1].set()

        cancelled = Event()
        self._entries_job = (root, cancelled)
        directory = Path(root)

        def scan():
            from core.ignore_rules import walk_files

            files = walk_files(directory, max_files=1200, max_entries=20_000,
                               max_bytes=4 * 1024 * 1024, cancelled=cancelled.is_set).files
            return [(path.relative_to(directory).as_posix(), "file") for path in files]

        def ready(entries):
            if getattr(self, "_entries_job", None) == (root, cancelled):
                self._entries_job = None
                self._entries_cache = (root, entries)
                self._update_completion()

        from services.background import run_async
        run_async(scan, on_done=ready, on_error=lambda _: ready(()))
        return ()

    def _current_token(self) -> Optional[str]:
        text = self.input.toPlainText()
        match = re.search(r"(?:^|\s)([/@][^\s]*)$", text)
        return match.group(1) if match else None

    def _update_completion(self):
        token = self._current_token()
        if not token or len(token) > 60:
            self.completion.hide_popup()
            return
        items = []
        if token.startswith("/"):
            needle = token[1:].lower()
            for command in COMMANDS:
                if not needle or command.name.startswith(needle):
                    items.append(("/" + command.name, "cmd", command.description))
        else:
            from services.ai_commands import mention_candidates
            for rel, kind in mention_candidates(self._project_entries(), token[1:], limit=10):
                items.append(("@" + rel, kind, rel))
        if not items:
            self.completion.hide_popup()
            return
        anchor = self.input.mapTo(self, QtCore.QPoint(8, self.input.y() + self.input.height()))
        self._completion_items = items
        self.completion.show_items(items, QtCore.QPoint(8, max(0, anchor.y())))

    def _accept_completion(self):
        items = getattr(self, "_completion_items", [])
        if not items:
            return
        choice = self.completion.current_label()
        if not choice:
            return
        text = self.input.toPlainText()
        token = self._current_token() or ""
        start = len(text) - len(token)
        new_text = text[:start] + choice + " "
        self.input.setPlainText(new_text)
        cursor = self.input.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        self.input.setTextCursor(cursor)
        self.completion.hide_popup()

    def _completion_navigate(self, delta: int) -> bool:
        if not self.completion.isVisible():
            return False
        self.completion.move_selection(delta)
        return True

    def _on_composer_text_changed(self):
        self._update_completion()
        if not self._draft_timer.isActive():
            self._draft_timer.start()

    def _count_draft(self):
        size = estimate_draft(self.input.toPlainText())
        if self._draft_tokens != size:
            self._draft_tokens = size
            if not self._live_stats:
                self._update_stats_line()

    def eventFilter(self, watched, event):
        """Intercept Up/Down/Tab/Enter while the completion popup is open."""
        if watched is getattr(self, "composer", None) and event.type() == QtCore.QEvent.Type.Resize:
            self._fit_composer_buttons()
        if watched is getattr(self, "input", None) and event.type() in (
                QtCore.QEvent.Type.FocusIn, QtCore.QEvent.Type.FocusOut):
            self.composer.setProperty("inputFocused", event.type() == QtCore.QEvent.Type.FocusIn)
            style = self.composer.style()
            style.unpolish(self.composer)
            style.polish(self.composer)
            self.composer.update()
        if watched is self.input and event.type() == QtCore.QEvent.Type.KeyPress:
            if self.completion.isVisible():
                if event.key() in (QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Down):
                    self.completion.move_selection(-1 if event.key() == QtCore.Qt.Key.Key_Up else 1)
                    return True
                if event.key() == QtCore.Qt.Key.Key_Tab:
                    self._accept_completion()
                    return True
                if event.key() == QtCore.Qt.Key.Key_Escape:
                    self.completion.hide_popup()
                    return True
                if event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
                    self._accept_completion()
                    return True
            elif event.key() == QtCore.Qt.Key.Key_Tab:
                if self._current_token():
                    self._update_completion()
                    return True
        return super().eventFilter(watched, event)

    # Actions on the answer
    def apply_last_code(self) -> bool:
        """Append the first code block of the last answer into the editor."""
        answer = "".join(self._current_answer)
        if not answer:
            return False
        blocks = extract_code_blocks(answer)
        if not blocks:
            return False
        window = self.main_window
        editor = window.get_current_editor() if window and hasattr(window, "get_current_editor") else None
        if editor is None or not hasattr(editor, "editor"):
            return False
        code = blocks[0].rstrip("\n")
        text_editor = editor.editor
        cursor = text_editor.textCursor()
        text_editor.setFocus()
        cursor.beginEditBlock()
        try:
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.StartOfBlock)
            prefix = "\n\n" if text_editor.toPlainText().strip() else ""
            cursor.insertText(prefix + code + "\n")
            start = cursor.position() - len(code) - 1
            cursor.setPosition(max(0, start))
            cursor.setPosition(max(0, start) + len(code), QtGui.QTextCursor.MoveMode.KeepAnchor)
        finally:
            cursor.endEditBlock()
        text_editor.setTextCursor(cursor)
        self._append_step("Код вставлен в редактор", "✓")
        return True

    def copy_last_answer(self) -> bool:
        answer = "".join(self._current_answer)
        if not answer:
            return False
        QtWidgets.QApplication.clipboard().setText(answer)
        self._append_step("Ответ скопирован", "✓")
        return True

    def conversation_markdown(self) -> str:
        """The whole dialog as Markdown, for export."""
        lines = ["# Диалог с ИИ-агентом Kvelyra", ""]
        model = self._service().model
        lines.append(f"Модель: `{model}`")
        lines.append(f"Контекст: {SCOPE_LABELS.get(self._scope(), self._scope())}")
        lines.append("")
        for message in self._history:
            who = "Вы" if message.role == "user" else "ИИ-агент"
            lines.append(f"## {who}")
            lines.append("")
            lines.append(message.content.strip())
            lines.append("")
        return "\n".join(lines).strip() + "\n"

    def export_conversation(self) -> bool:
        """Save the dialog to a Markdown file chosen by the user."""
        if not self._history:
            self._append_notice("Пока нечего экспортировать — задайте вопрос.", "warn")
            return False
        suggested = str(Path.home() / "Desktop" / "ai-dialog.md")
        path, _filter = QtWidgets.QFileDialog.getSaveFileName(
            self, "Экспорт диалога", suggested, "Markdown (*.md);;Текст (*.txt)")
        if not path:
            return False
        try:
            Path(path).write_text(self.conversation_markdown(), encoding="utf-8")
        except OSError as exc:
            self._append_notice(f"⚠ Не удалось сохранить файл: {exc}", "warn")
            return False
        self._append_step(f"Диалог сохранён: {Path(path).name}", "✓")
        return True


# Markdown helpers
def _stream_format() -> QtGui.QTextCharFormat:
    fmt = QtGui.QTextCharFormat()
    fmt.setForeground(QtGui.QColor(TEXT))
    return fmt


@designer_form
class _BubbleFrame(QtWidgets.QFrame):
    """Container for one chat message.

    Assistant answers sit directly on the background. User messages have a
    separate surface. Styling lives in ``theme.qss``.
    """

    def __init__(self, side: str, grouped: bool, parent=None):
        super().__init__(parent)
        self._side = side
        self._grouped = grouped
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName(
            "aiUserBubblePill" if side == "out" else "aiAssistantBubbleBody")


@designer_form
class _UserBubble(QtWidgets.QWidget):
    """A full-width prompt or a Markdown answer with a stable hover action row."""

    copy_requested = QtCore.pyqtSignal(object)

    def __init__(self, text: str, parent=None, side: str = "out", grouped: bool = False,
                 body_html: Optional[str] = None, body_widget=None):
        super().__init__(parent)
        self._text = text
        self._side = side
        self._grouped = grouped
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("aiUserBubble" if side == "out" else "aiAssistantBubble")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        # The widget must stay at its content height; without a fixed policy the
        # row stretch makes each bubble fill the viewport and look airy.
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)

        outer = QtWidgets.QHBoxLayout(self)
        self._top = 8 if side == "out" else (0 if grouped else 6)
        self._bottom = 8 if side == "out" else 0
        inset = 9 if side == "out" else 0
        outer.setContentsMargins(inset, self._top, inset, self._bottom)
        outer.setSpacing(0)
        if side == "out":
            marker = QtWidgets.QLabel("›")
            marker.setObjectName("agentPromptMarker")
        else:
            marker = AgentMark(small=True)
        marker.setFixedWidth(20)
        outer.addWidget(marker, 0, QtCore.Qt.AlignmentFlag.AlignTop)

        self.pill = _BubbleFrame(side, grouped, self)
        self.pill.setSizePolicy(QtWidgets.QSizePolicy.Policy.Maximum,
                                QtWidgets.QSizePolicy.Policy.Minimum)
        pill_layout = QtWidgets.QVBoxLayout(self.pill)
        pill_layout.setContentsMargins(5, 1, 3, 1)
        pill_layout.setSpacing(0)

        if body_widget is not None:
            # Compound body: prose with rounded inline-code chips plus code
            # snippets rendered by the editor core (see widgets/ChatMessage.py).
            self.label = body_widget
        elif side == "out":
            from widgets.ChatMessage import InlineCodeText
            self.label = InlineCodeText(self.pill)
            self.label.set_prompt(text)
        elif body_html is not None:
            # A QLabel with rich text grows and wraps correctly on its own;
            # QTextBrowser (a scroll area) collapses inside a tight layout, so it
            # must not be used for bubble bodies.
            self.label = QtWidgets.QLabel(self.pill)
            self.label.setObjectName("aiAssistantBubbleText")
            self.label.setTextFormat(QtCore.Qt.TextFormat.RichText)
            self.label.setWordWrap(True)
            self.label.setTextInteractionFlags(
                QtCore.Qt.TextInteractionFlag.TextSelectableByMouse | QtCore.Qt.TextInteractionFlag.LinksAccessibleByMouse)
            self.label.setOpenExternalLinks(True)
            self.label.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
            self.label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred,
                                     QtWidgets.QSizePolicy.Policy.Minimum)
            self.label.setText(body_html)
        else:
            self.label = QtWidgets.QLabel(text, self.pill)
            self.label.setObjectName("aiUserBubbleText" if side == "out" else "aiAssistantBubbleText")
            self.label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            self.label.setWordWrap(True)
            self.label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            self.label.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
            self.label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred,
                                     QtWidgets.QSizePolicy.Policy.Minimum)
        pill_layout.addWidget(self.label)

        # Push the content to the top and keep the pill height content-driven.
        pill_layout.addStretch(1)

        # Hover action for assistant messages (copy).
        self.actions = None
        if side == "in":
            self.actions = QtWidgets.QWidget(self.pill)
            self.actions.setObjectName("aiMessageActions")
            row = QtWidgets.QHBoxLayout(self.actions)
            row.setContentsMargins(0, 4, 0, 0)
            row.setSpacing(4)
            self.copy_btn = QtWidgets.QToolButton(self.actions)
            self.copy_btn.setObjectName("aiMessageAction")
            self.copy_btn.setText("Копировать ответ")
            self.copy_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            self.copy_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            self.copy_btn.clicked.connect(lambda: self.copy_requested.emit(self))
            row.addWidget(self.copy_btn)
            row.addStretch(1)
            # The action row is always part of the layout and keeps a constant
            # height: hovering only toggles the buttons themselves. Showing the
            # buttons therefore never changes the bubble geometry, so the whole
            # transcript (and the scroll position) no longer jumps.
            self.actions.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred,
                                       QtWidgets.QSizePolicy.Policy.Fixed)
            self.actions.setFixedHeight(self._actions_height())
            self.set_actions_visible(False)
            pill_layout.addWidget(self.actions)

        outer.addWidget(self.pill, 1)

    # -- hover actions -------------------------------------------------
    def _actions_height(self) -> int:
        """Constant height reserved for the hover action row."""
        height = 0
        for button in (getattr(self, "copy_btn", None),):
            if button is not None:
                height = max(height, button.sizeHint().height())
        if not height:
            height = max(18, self.fontMetrics().height())
        return height + 4  # + top margin of the button row

    def set_actions_visible(self, visible: bool) -> None:
        """Show/hide only the buttons — the reserved row keeps its height."""
        for button in (getattr(self, "copy_btn", None),):
            if button is not None:
                button.setVisible(bool(visible))

    def enterEvent(self, event):
        if self.actions is not None and self._text:
            self.set_actions_visible(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self.actions is not None:
            self.set_actions_visible(False)
        super().leaveEvent(event)

    @property
    def side(self) -> str:
        return self._side

    def set_available_width(self, width: int):
        """Cap the bubble width so it reads as a chat bubble, not a column."""
        cap = 560 if self._side == "in" else 420
        self.label.setMaximumWidth(min(max(120, width - 60), cap))

    def apply_width(self, width: int):
        """Constrain the bubble to ``width`` and re-measure it."""
        body = getattr(self, "label", None)
        layout_key = (width, body.font().key(), body.text() if isinstance(body, QtWidgets.QLabel) else id(body))
        if getattr(self, "_width_layout_key", None) == layout_key:
            return
        self._width_layout_key = layout_key
        outer = self.layout().contentsMargins()
        width = max(100, width - 20 - outer.left() - outer.right())
        if isinstance(body, QtWidgets.QWidget) and hasattr(body, "set_width"):
            margins = self.pill.layout().contentsMargins()
            body.set_width(width - margins.left() - margins.right())
            self.pill.setMaximumWidth(width)
            self.updateGeometry()
            return
        margins = self.pill.layout().contentsMargins()
        self.label.setMaximumWidth(max(80, width - margins.left() - margins.right()))
        self.pill.setMaximumWidth(width)
        self.pill.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Minimum)
        self.updateGeometry()

    def adjustSize(self):
        body = getattr(self, "label", None)
        if isinstance(body, QtWidgets.QWidget) and hasattr(body, "set_width"):
            body.set_width(max(220, self.width() - 34))
            super().adjustSize()
            return
        if self._side == "in":
            self.label.setMaximumWidth(1200)
        else:
            self.label.setMaximumWidth(460)
        super().adjustSize()


def _markdown_to_html(text: str) -> str:
    """Render the markdown an assistant actually emits into safe rich text.

    Covers paragraphs, headings, ordered/unordered lists, tables, quotes,
    horizontal rules, links and fenced code blocks. Every code block gets a
    small header with its language so answers read like documentation instead
    of one undifferentiated wall of text.
    """
    lines = str(text).splitlines()
    blocks: List[str] = []
    paragraph: List[str] = []
    code_lines: List[str] = []
    code_lang = ""
    in_code = False

    def _inline(value: str) -> str:
        safe = html.escape(value)
        safe = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", safe)
        safe = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", safe)
        safe = re.sub(r"`([^`]+)`",
                      f'<span style="background:{SURFACE}; color:{TEXT}; '
                      'border-radius:4px; padding:1px 4px;">\\1</span>', safe)
        safe = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)",
                      r'<a href="\2" style="color:#6FA8DC; text-decoration:none;">\1</a>',
                      safe)
        return safe

    def _flush_paragraph():
        if not paragraph:
            return
        joined = "<br>".join(paragraph)
        blocks.append(f'<div style="margin:0 0 10px 0;">{joined}</div>')
        paragraph.clear()

    def _flush_code():
        if not code_lines:
            return
        body = html.escape("\n".join(code_lines)).rstrip("\n")
        header = ""
        if code_lang:
            header = (
                f'<div style="background:{SURFACE}; color:{TEXT_MUTED}; '
                f'font-size:11px; padding:4px 10px; border-bottom:1px solid #262628;">'
                f'{html.escape(code_lang)}</div>')
        blocks.append(
            f'<div style="margin:10px 0;">'
            f'<div style="background:{SURFACE}; border:1px solid #262628; '
            f'border-radius:8px; overflow:hidden;">{header}'
            f'<pre style="background:{SURFACE}; border:none; padding:10px 12px; '
            f'margin:0; color:{TEXT}; font-family:\'Cascadia Mono\',Consolas,monospace; '
            f'font-size:12px; line-height:1.5; white-space:pre-wrap;">{body}</pre>'
            f'</div></div>')
        code_lines.clear()

    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if stripped.startswith("```"):
            if in_code:
                _flush_code()
                in_code = False
                code_lang = ""
            else:
                _flush_paragraph()
                in_code = True
                code_lang = stripped[3:].strip() or ""
            index += 1
            continue
        if in_code:
            code_lines.append(line)
            index += 1
            continue

        # Table: a header row followed by a |---|---| separator.
        if (stripped.startswith("|") and index + 1 < len(lines)
                and re.match(r"^\s*\|?[\s:|-]+\|?\s*$", lines[index + 1])
                and "-" in lines[index + 1]):
            _flush_paragraph()
            header_cells = [c.strip() for c in stripped.strip("|").split("|")]
            index += 2
            rows = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                rows.append([c.strip() for c in lines[index].strip().strip("|").split("|")])
                index += 1
            head_html = "".join(
                f'<th style="text-align:left; padding:5px 10px; color:{TEXT_MUTED}; '
                f'font-weight:600; border-bottom:1px solid #2B2B2D;">{_inline(c)}</th>'
                for c in header_cells)
            body_html = ""
            for cells in rows:
                padded = (cells + [""] * len(header_cells))[:len(header_cells)]
                body_html += "<tr>" + "".join(
                    f'<td style="padding:5px 10px; border-bottom:1px solid #232325;">{_inline(c)}</td>'
                    for c in padded) + "</tr>"
            blocks.append(
                f'<table cellspacing="0" cellpadding="0" width="100%" '
                f'style="margin:10px 0; border-collapse:collapse; font-size:12.5px;">'
                f'<tr>{head_html}</tr>{body_html}</table>')
            continue

        if not stripped:
            _flush_paragraph()
            index += 1
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            _flush_paragraph()
            level = len(heading.group(1))
            size = {1: 17, 2: 15.5, 3: 14, 4: 13.5}.get(level, 13)
            top = 16 if level <= 2 else 12
            blocks.append(
                f'<div style="margin:{top}px 0 6px 0; font-size:{size}px; '
                f'font-weight:600; color:{TEXT};">{_inline(heading.group(2))}</div>')
            index += 1
            continue

        if re.match(r"^\s*([-*+])\s+", line):
            _flush_paragraph()
            items = []
            while index < len(lines) and re.match(r"^\s*([-*+])\s+", lines[index]):
                content = re.sub(r"^\s*[-*+]\s+", "", lines[index])
                items.append(
                    f'<div style="margin:2px 0 2px 2px;">'
                    f'<span style="color:{TEXT_MUTED};">•</span>&nbsp;&nbsp;{_inline(content)}</div>')
                index += 1
            blocks.append(f'<div style="margin:0 0 10px 0;">{"".join(items)}</div>')
            continue

        ordered = re.match(r"^\s*(\d+)[.)]\s+", line)
        if ordered:
            _flush_paragraph()
            items = []
            counter = int(ordered.group(1))
            while index < len(lines):
                match = re.match(r"^\s*(\d+)[.)]\s+", lines[index])
                if not match:
                    break
                content = re.sub(r"^\s*\d+[.)]\s+", "", lines[index])
                items.append(
                    f'<div style="margin:2px 0 2px 2px;">'
                    f'<span style="color:{TEXT_MUTED};">{counter}.</span>&nbsp;&nbsp;'
                    f'{_inline(content)}</div>')
                counter += 1
                index += 1
            blocks.append(f'<div style="margin:0 0 10px 0;">{"".join(items)}</div>')
            continue

        if stripped.startswith(">"):
            _flush_paragraph()
            quote = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote.append(_inline(lines[index].strip().lstrip(">").strip()))
                index += 1
            # QLabel rich text ignores `border-left`, so the accent bar is a
            # one-pixel table cell with a background colour.
            blocks.append(
                f'<table cellspacing="0" cellpadding="0" style="margin:8px 0;"><tr>'
                f'<td width="3" bgcolor="#3F3F42"></td>'
                f'<td style="padding:4px 10px; color:{TEXT_MUTED};">'
                f'{"<br>".join(quote)}</td></tr></table>')
            continue

        if re.match(r"^\s*(---+|\*\*\*+)\s*$", line):
            _flush_paragraph()
            blocks.append('<div style="margin:12px 0; border-top:1px solid #2B2B2D;"></div>')
            index += 1
            continue

        paragraph.append(_inline(stripped))
        index += 1

    _flush_paragraph()
    if in_code:
        _flush_code()
    return "".join(blocks)
