"""Project agent workspace and live progress."""
from ui.designer import exec_designer, designer_form

from functools import partial
import json
import re
from threading import Event, Lock
from uuid import uuid4

from PyQt6 import QtCore, QtWidgets

from services.ai_budget import clip_utf8, input_tokens, total_tokens
from services.agent_team import run_team
from services.background import run_async
from widgets.AgentPlanner import AgentPlanner
from widgets.ChatSessionsWidget import ChatSessionsWidget

REASONING_BREAK = re.compile(r"(?<=[.!?。！？])\s+|[\r\n]+")
TOOL_PROGRESS = {
    "read_file": "Читаю файл",
    "read_document": "Читаю документ",
    "search_in_project": "Ищу по проекту",
    "list_directory": "Смотрю содержимое папки",
    "edit_file": "Вношу правку",
    "write_file": "Записываю файл",
    "run_project_tests": "Запускаю тесты",
    "pytest": "Запускаю pytest",
    "python": "Запускаю Python",
    "pip": "Работаю с pip",
    "git": "Выполняю git",
    "run_terminal_command": "Выполняю команду",
    "terminal_execute": "Запускаю команду в терминале",
}


@designer_form
class _ProgressLine(QtWidgets.QLabel):
    def __init__(self):
        super().__init__()
        self._line = ""
        self._elide = QtCore.Qt.TextElideMode.ElideRight
        self.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setWordWrap(False)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)

    def set_progress(self, text, *, latest=False):
        self._line = " ".join(text.split())
        self._elide = (QtCore.Qt.TextElideMode.ElideLeft if latest else QtCore.Qt.TextElideMode.ElideRight)
        self.setAccessibleDescription(self._line)
        self._refresh()

    def _refresh(self):
        visible = self.fontMetrics().elidedText(self._line, self._elide, self.contentsRect().width())
        if visible != self.text():
            self.setText(visible)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh()


@designer_form
class AgentTeamTab(QtWidgets.QWidget):
    agent_updated = QtCore.pyqtSignal(int, str, str, str)
    report_updated = QtCore.pyqtSignal(int, str)
    action_logged = QtCore.pyqtSignal(int, str)
    reasoning_received = QtCore.pyqtSignal(object)
    usage_received = QtCore.pyqtSignal(object)
    relationship_updated = QtCore.pyqtSignal(int, int, object)

    def __init__(self, agent_panel, parent=None):
        super().__init__(parent)
        self.setObjectName("agentWorkspace")
        # Paint the themed canvas behind the layout margins up to the tab edge.
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("pyscribeSpecial", "agentTeam")
        self._agent_panel = agent_panel
        self._cancel = None
        self._goal = ""
        self._root = None
        self._question = ""
        self._roles = {}
        self._statuses = {}
        self._logs = {}
        self._journal_lines = []
        self._journal_view = None
        self._reasoning_buffer = ""
        self._reasoning_agent = None
        self._live_tokens = 0
        self._edits = []
        self._applying = None
        self._pending = []
        self._last_result = ""

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(agent_panel)
        agent_panel.show()
        self.idea = agent_panel.input
        self.idea.setPlaceholderText("Задача для агента")

        # The progress used to live in a column beside the chat. The widgets
        # stay so journals, queued tasks and proposed edits keep working, but
        # the column itself is gone: the live line is drawn inside the chat
        # and the edits open from the agent's "…" menu.
        self.journal_button = QtWidgets.QPushButton("Журнал", self)
        self.journal_button.setObjectName("agentJournalButton")
        self.journal_button.setEnabled(False)
        self.journal_button.clicked.connect(self._show_current_journal)
        self.journal_button.hide()
        self.stop_button = QtWidgets.QPushButton("Стоп", self)
        self.stop_button.setObjectName("agentStopButton")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop)
        self.stop_button.hide()
        self.activity = _ProgressLine()
        self.activity.setParent(self)
        self.activity.setObjectName("agentWorkspaceActivity")
        self.activity.set_progress("Готов к задаче")
        self.activity.hide()
        self._reasoning_timer = QtCore.QTimer(self)
        self._reasoning_timer.setSingleShot(True)
        self._reasoning_timer.setInterval(80)
        self._reasoning_timer.timeout.connect(self._refresh_reasoning)
        self.pending_list = QtWidgets.QListWidget(self)
        self.pending_list.setObjectName("agentTaskQueue")
        self.pending_list.setToolTip("Двойной клик удаляет задачу из очереди")
        self.pending_list.itemDoubleClicked.connect(self._remove_pending)
        self.pending_list.hide()
        self.stats = QtWidgets.QLabel(self)
        self.stats.setObjectName("agentWorkspaceStats")
        self.stats.setWordWrap(True)
        self.stats.hide()
        self.changes_button = QtWidgets.QPushButton(self)
        self.changes_button.setObjectName("agentChangesButton")
        self.changes_button.clicked.connect(self._show_changes)
        self.changes_button.hide()
        if hasattr(agent_panel, "composer") and hasattr(agent_panel, "transcript"):
            self.review = QtWidgets.QFrame(agent_panel)
            self.review.setObjectName("agentReview")
            box = QtWidgets.QVBoxLayout(self.review)
            box.setContentsMargins(14, 6, 14, 6)
            self.review_patch = QtWidgets.QPlainTextEdit()
            self.review_patch.setReadOnly(True)
            self.review_patch.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
            self.review_patch.setFixedHeight(98)
            box.addWidget(self.review_patch)
            box.addWidget(self.changes_button)
            agent_panel.layout().insertWidget(agent_panel.layout().indexOf(agent_panel.transcript) + 1, self.review)
            self.review.hide()
        self.applied_button = QtWidgets.QPushButton(self)
        self.applied_button.setObjectName("agentChangesButton")
        self.applied_button.clicked.connect(self.show_snapshots)
        self.applied_button.hide()
        self.planner = AgentPlanner(self)
        self.planner.hide()
        self.chats = ChatSessionsWidget(agent_panel, self)
        self.chats.hide()
        self.agent_updated.connect(self._update_agent, QtCore.Qt.ConnectionType.QueuedConnection)
        self.report_updated.connect(self._update_report, QtCore.Qt.ConnectionType.QueuedConnection)
        self.action_logged.connect(self._log, QtCore.Qt.ConnectionType.QueuedConnection)
        self.reasoning_received.connect(self._receive_reasoning, QtCore.Qt.ConnectionType.QueuedConnection)
        self.usage_received.connect(self._update_live_usage, QtCore.Qt.ConnectionType.QueuedConnection)
        self.relationship_updated.connect(self._relationship, QtCore.Qt.ConnectionType.QueuedConnection)

    @QtCore.pyqtSlot(int, int, object)
    def _relationship(self, number, parent, dependencies):
        self._log(number, f"Родитель: {parent}. Зависимости: {dependencies}")

    @property
    def busy(self):
        return self._cancel is not None or self._applying is not None

    @QtCore.pyqtSlot(int, str, str, str)
    def _update_agent(self, number, role, goal, status):
        if number == 0 and role == "Руководитель":
            role = "ИИ-агент"
        self._roles[number] = role
        if self._statuses.get(number) == status:
            return
        self._statuses[number] = status
        self._log(number, f"{role} · {status}\n{goal}")
        if number == 0 and self._cancel is not None and not self._cancel.is_set():
            phase = {"Запуск": "Запускаю задачу…", "Координирует": "Готовлю запрос…"}
            self._set_phase(phase.get(status, status))

    def _set_phase(self, text):
        self._reasoning_timer.stop()
        self._reasoning_buffer = ""
        self._reasoning_agent = None
        self.activity.set_progress(text)
        self._show_progress_in_chat(text)

    def _show_progress_in_chat(self, text):
        """Put the live work line into the transcript instead of a side column."""
        panel = self._agent_panel
        show = getattr(panel, "_show_activity", None)
        clear = getattr(panel, "_clear_activity", None)
        if text in ("Готов к задаче", "Задача завершена", "Остановлено"):
            if callable(clear):
                clear()
            return
        if callable(show):
            show(text)

    def enqueue(self, text, *, attachment_paths=()):
        root = self._agent_panel._project_root()
        if root != self._root or not root:
            self._agent_panel._append_notice("Проект сменился. Дождитесь завершения текущего запуска.", "warn")
            return False
        options = {"attachment_paths": attachment_paths} if attachment_paths else {}
        file_context = getattr(self._agent_panel, "_team_file_context", None)
        if not attachment_paths and callable(file_context):
            options["file_context"] = file_context()
        self._pending.append((root, text, options))
        item = QtWidgets.QListWidgetItem(text.splitlines()[0])
        item.setToolTip(text)
        self.pending_list.addItem(item)
        return True

    def _remove_pending(self, item):
        index = self.pending_list.row(item)
        self._pending.pop(index)
        self.pending_list.takeItem(index)

    def _next_pending(self):
        if self.busy or self._question or self._edits or not self._pending:
            return
        root, text, options = self._pending[0]
        if self._agent_panel._project_root() != root:
            self._pending.clear()
            self.pending_list.clear()
            self.pending_list.hide()
            return
        if self.submit(text, **options):
            self._pending.pop(0)
            self.pending_list.takeItem(0)

    @QtCore.pyqtSlot(int, str)
    def _update_report(self, number, text):
        self._log(number, text)

    @QtCore.pyqtSlot(int, str)
    def _log(self, number, text):
        excerpt = clip_utf8(str(text), 8000)
        if excerpt != text:
            excerpt += "\n… [Запись журнала сокращена.]"
        entry = QtCore.QTime.currentTime().toString("HH:mm:ss") + "  " + excerpt
        self._logs.setdefault(number, []).append(entry)
        self._journal_lines.append(entry)
        self.journal_button.setEnabled(True)
        if self._journal_view is not None:
            try:
                self._journal_view.append_entry(entry)
            except RuntimeError:
                self._journal_view = None

        name, _, arguments = excerpt.partition("\n")
        label = TOOL_PROGRESS.get(name)
        if label and self._cancel is not None and not self._cancel.is_set():
            try:
                args = json.loads(arguments)
            except ValueError:
                args = {}
            target = ""
            if isinstance(args, dict):
                target = args.get("path") or args.get("query") or args.get("target") or ""
            self._set_phase(f"{label} · {clip_utf8(str(target), 240)}" if target else label)

    @QtCore.pyqtSlot(object)
    def _receive_reasoning(self, flush):
        flush()

    def _append_reasoning(self, number, piece):
        if self._cancel is None or self._cancel.is_set() or not piece:
            return
        if number != self._reasoning_agent:
            self._reasoning_buffer = ""
            self._reasoning_agent = number
        self._reasoning_buffer = (self._reasoning_buffer + piece)[-1200:]
        if not self._reasoning_timer.isActive():
            self._reasoning_timer.start()

    def _refresh_reasoning(self):
        if self._cancel is None or self._cancel.is_set():
            return
        parts = [part.strip() for part in REASONING_BREAK.split(self._reasoning_buffer) if part.strip()]
        if parts:
            current = parts[-1]
            if len(parts) > 1 and len(current) < 12 and current[-1] not in ".!?。！？":
                current = parts[-2]
            self.activity.set_progress(current, latest=True)
            self._show_progress_in_chat(current)

    @QtCore.pyqtSlot(object)
    def _update_live_usage(self, usage):
        if self._cancel is None or not isinstance(usage, dict):
            return
        self._live_tokens += int(total_tokens(usage) or 0)
        self.stats.setText(f"Токены: {self._live_tokens:,}".replace(",", " "))

    def _show_current_journal(self):
        from PyQt6 import sip

        window = self._agent_panel.main_window
        view = self._journal_view
        if view is not None and not sip.isdeleted(view):
            group, index = window.find_tab_for_widget(view)
            if group is not None:
                window._set_active_group(group)
                group.setCurrentIndex(index)
                return
        self._journal_view = self._journal_tab("ИИ-агент", "\n\n".join(self._journal_lines))

    def _journal_tab(self, title, text, run=None):
        from widgets.AgentJournalWidget import AgentJournalWidget

        window = self._agent_panel.main_window
        view = AgentJournalWidget(title, text, edits=self._journal_edits(run))
        if run:
            view.undoEditRequested.connect(partial(self._undo_journal_edit, view, run))
            view.rollbackRunRequested.connect(partial(self._rollback_journal_run, view, run))
        group = window.active_tab_widget
        group.setCurrentIndex(group.addTab(view, "Журнал · " + title))
        return view
 
    def _journal_edits(self, run):
        """Snapshots of the run, shown as undoable edits in the journal."""
        project = self._agent_panel._project_root()
        cache = getattr(self.planner, "cache", None)
        if not project or cache is None or not run:
            return []
        try:
            rows = cache.snapshots(project)
        except (OSError, ValueError):
            return []
        edits = []
        for row in rows:
            if row["run"] != run or row["state"] == "restored":
                continue
            added = removed = 0
            try:
                entry, _state = cache.contents(project, row["id"])
                diff = entry.diff()
            except (OSError, ValueError):
                diff = "Содержимое снимка недоступно."
            for line in diff.splitlines():
                if line.startswith("+++") or line.startswith("---"):
                    continue
                if line.startswith("+"):
                    added += 1
                elif line.startswith("-"):
                    removed += 1
            edits.append({"id": row["id"], "path": row["path"], "diff": diff,
                          "state": row["state"], "added": added, "removed": removed})
        return edits

    def _undo_journal_edit(self, view, run, snapshot_id):
        """Restore one snapshot from the journal, keeping later edits intact."""
        project = self._agent_panel._project_root()
        if not project or self.busy:
            return
        cancel = Event()
        toolbox = self._agent_panel._build_local_tools(cancel.is_set, full_access=True)
        self._applying = cancel

        def finish(message):
            from PyQt6 import sip

            self._applying = None
            if not cancel.is_set():
                self._agent_panel._append_notice(message)
            try:
                if sip.isdeleted(view):
                    return
                view.set_edits(self._journal_edits(run))
            except RuntimeError:
                pass

        work = partial(self.planner.cache.restore, project, int(snapshot_id), toolbox)
        run_async(work, on_done=finish, on_error=finish)

    def _rollback_journal_run(self, view, run):
        """Roll back every snapshot of the run shown in the journal."""
        project = self._agent_panel._project_root()
        if not project or self.busy:
            return
        answer = QtWidgets.QMessageBox.question(
            view, "Откат сессии",
            "Вернуть все файлы этой сессии к состоянию до запуска агента?")
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        cancel = Event()
        toolbox = self._agent_panel._build_local_tools(cancel.is_set, full_access=True)
        self._applying = cancel

        def finish(message):
            from PyQt6 import sip

            self._applying = None
            if not cancel.is_set():
                self._agent_panel._append_notice(message)
            try:
                if sip.isdeleted(view):
                    return
                view.set_edits(self._journal_edits(run))
            except RuntimeError:
                pass

        work = partial(self.planner.cache.restore_run, project, run, toolbox)
        run_async(work, on_done=finish, on_error=finish)

    def _archive(self):
        if self._logs and self._root:
            self.planner.cache.archive(self._root, self._run_id, [
                (n, self._roles.get(n, "ИИ-агент"), "\n\n".join(entries))
                for n, entries in self._logs.items()])

    def show_journals(self):
        project = self._agent_panel._project_root()
        rows = self.planner.cache.journals(project)
        if not rows:
            self._agent_panel._append_notice("Сохранённых журналов пока нет.")
            return
        labels = [f"{QtCore.QDateTime.fromSecsSinceEpoch(int(r['created'])).toString('dd.MM HH:mm:ss')}   "
                  f"{r['title']} · {r['run'][:6]}" for r in rows]
        choice, ok = QtWidgets.QInputDialog.getItem(self, "Журналы", "Агент", labels, 0, False)
        if ok:
            row = rows[labels.index(choice)]
            self._journal_tab(row["title"], self.planner.cache.journal(project, row["run"], row["agent"]),
                              run=row["run"])

    def submit_scheduled(self, text):
        """Run a deferred task through the ordinary chat worker."""
        panel = self._agent_panel
        if self.busy or getattr(panel, "_worker", None) is not None:
            return False

        def finish(success):
            from PyQt6 import sip

            if isinstance(self, QtCore.QObject) and sip.isdeleted(self):
                return
            if self.planner.active is None:
                return
            self.planner.finished(success)
            self._set_phase("Задача завершена" if success else "Отложенная задача приостановлена")

        def attach(worker):
            worker.finished_ok.connect(
                lambda answer: finish(bool(answer) and not getattr(worker, "truncated", False)))
            worker.failed.connect(lambda _error: finish(False))
            worker.finished.connect(lambda: finish(False))

        self._set_phase("Отложенная задача запускается")
        started = panel._send(text, panel._context_for(), on_worker_created=attach)
        if started is False or getattr(panel, "_worker", None) is None:
            self._set_phase("Отложенная задача приостановлена")
            return False
        if self.planner.active is not None:
            self._set_phase("Отложенная задача выполняется")
        return True

    def submit(self, text, *, scheduled_role=None, attachment_paths=(), file_context=None):
        if self.busy:
            return False
        if not text:
            return
        access_mode = getattr(self._agent_panel, "_access_mode", lambda: "full")()
        if attachment_paths and access_mode == "write_only":
            self._agent_panel._append_notice("Включите чтение для отправки вложений из очереди.", "warn")
            return False
        root = self._agent_panel._project_root()
        if not root:
            self._agent_panel._append_notice("Сначала откройте проект.", "warn")
            return False
        if root != self._root:
            self._question = ""
            self._last_result = ""
        service = self._agent_panel._service()
        problem = service.configuration_problem()
        if problem:
            self._agent_panel._append_notice(problem, "warn")
            return False
        cancel = Event()
        toolbox = self._agent_panel._build_local_tools(cancel.is_set, background=True)
        if "read_file" not in {tool["function"]["name"] for tool in toolbox.definitions()}:
            self._agent_panel._append_notice("Включите чтение файлов проекта в разрешениях агента.", "warn")
            return False
        self._root = root
        self._run_id = uuid4().hex
        toolbox.team_cache = self.planner.cache
        toolbox.team_run_id = self._run_id
        self._goal = (self._goal + "\n\nУточнение: " + self._question + "\nОтвет: " + text
                      if self._question else text)
        self._question = ""
        self._cancel = cancel
        self.stop_button.setEnabled(True)
        self.stats.clear()
        self._live_tokens = 0
        self.applied_button.hide()
        self._set_edits([])
        self._roles.clear()
        self._statuses.clear()
        self._logs.clear()
        self._journal_lines.clear()
        self._journal_view = None
        self._agent_panel._record_team_message("user", text)
        self._update_agent(0, "ИИ-агент", self._goal, "Запуск")
        options = {"attachment_paths": attachment_paths} if attachment_paths else {}
        collect_file_context = getattr(self._agent_panel, "_team_file_context", None)
        if file_context is None and callable(collect_file_context):
            file_context = collect_file_context()
        options.update(file_context or {})
        from services.ai_service import AIService
        if isinstance(service, AIService):
            service.config["ai_team_strategy"] = "single"  # three-stage team is paused
        if self._last_result:
            options["previous_result"] = self._last_result
        server_configs = getattr(self._agent_panel, "_mcp_server_configs", None)
        mcp_enabled = getattr(self._agent_panel, "_mcp_enabled", None)
        if access_mode == "full" and callable(mcp_enabled) and mcp_enabled():
            options["include_builtin"] = True
            configs = server_configs() if callable(server_configs) else []
            if configs:
                options["mcp_servers"] = configs
        preview_lock = Lock()
        previews = {}

        def show_phase(number, role, goal, status):
            with preview_lock:
                previews.pop(number, None)
            self.agent_updated.emit(number, role, goal, status)

        def show_reasoning(number, piece):
            with preview_lock:
                batch = previews.get(number)
                if batch is not None:
                    batch[0] = (batch[0] + piece[-1200:])[-1200:]
                    return
                batch = previews[number] = [piece[-1200:]]

            def flush():
                with preview_lock:
                    if previews.get(number) is batch:
                        del previews[number]
                if self._cancel is cancel:
                    self._append_reasoning(number, batch[0])

            self.reasoning_received.emit(flush)

        show_reasoning_enabled = getattr(self._agent_panel, "_show_reasoning", lambda: True)()
        show_stop = getattr(self._agent_panel, "_set_stop_available", None)
        if callable(show_stop):
            show_stop(True)
        run_async(partial(run_team, service, toolbox, self._goal, show_phase, cancel.is_set,
                          report=self.report_updated.emit, trace=self.action_logged.emit,
                          reasoning=show_reasoning if show_reasoning_enabled else None,
                          usage_progress=self.usage_received.emit,
                          scheduled_role=scheduled_role, relationship=self.relationship_updated.emit, **options),
                  on_done=self._finish, on_error=self._finish)
        return True

    def stop(self):
        self._pending.clear()
        self.pending_list.clear()
        self.pending_list.hide()
        worker = getattr(self._agent_panel, "_worker", None)
        if self.planner.active and worker is not None:
            worker.stop()
        self.planner.finished(False)
        if self._cancel is not None:
            self._cancel.set()
            self.stop_button.setEnabled(False)
            self._set_phase("Останавливаю задачу…")
            self._log(0, "Остановка запрошена пользователем.")
            self._archive()
        if self._applying is not None:
            self._applying.set()

    def _set_edits(self, edits):
        self._edits = edits
        self.changes_button.setText(f"Изменения · {len(edits)}")
        if hasattr(self, "review"):
            from widgets.FocusWorkbench import highlight_patch
            self.review.setVisible(bool(edits))
            self.changes_button.setVisible(bool(edits))
            if edits:
                self.changes_button.setText(f"Просмотреть правки · {len(edits)}")
                edit = edits[0]
                lines = edit.diff()[:16384].splitlines()
                changes = [line for line in lines if line.startswith(("+", "-"))
                           and not line.startswith(("+++ ", "--- "))]
                self.review_patch.setPlainText("\n".join([str(edit.path), *changes[:4]]))
                highlight_patch(self.review_patch)
            else:
                self.review_patch.clear()

    def show_snapshots(self):
        project = self._agent_panel._project_root()
        if not project or self.busy:
            return
        rows = self.planner.cache.snapshots(project)
        if not rows:
            self._agent_panel._append_notice("За последние 14 дней снимков правок нет.")
            return
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle("Снимки правок · 14 дней")
        dialog.resize(760, 540)
        layout = QtWidgets.QVBoxLayout(dialog)
        files = QtWidgets.QListWidget()
        layout.addWidget(files)
        for row in rows:
            date = QtCore.QDateTime.fromSecsSinceEpoch(int(row["created"])).toString("dd.MM HH:mm")
            suffix = {"restored": " · восстановлено", "pending": " · применение не подтверждено"}
            files.addItem(f"{date}   {row['path']}" + suffix.get(row["state"], ""))
        versions = QtWidgets.QTabWidget()
        original = QtWidgets.QPlainTextEdit()
        diff = QtWidgets.QPlainTextEdit()
        for view, title in ((diff, "Изменения"), (original, "До правки")):
            view.setReadOnly(True)
            versions.addTab(view, title)
        layout.addWidget(versions, 2)
        restore = QtWidgets.QPushButton("Откатить выбранный файл")
        all_files = QtWidgets.QPushButton("Откатить изменения запуска")
        actions = QtWidgets.QHBoxLayout()
        actions.addWidget(restore)
        actions.addWidget(all_files)
        layout.addLayout(actions)
        def preview(index):
            try:
                entry, state = self.planner.cache.contents(project, rows[index]["id"])
                original.setPlainText(entry.before)
                diff.setPlainText(entry.diff())
                restore.setEnabled(state != "restored")
                all_files.setEnabled(bool(rows[index]["run"]) and any(
                    row["run"] == rows[index]["run"] and row["state"] != "restored" for row in rows))
            except ValueError as exc:
                original.clear()
                diff.setPlainText(str(exc))
                restore.setEnabled(False)
                all_files.setEnabled(False)
        files.currentRowChanged.connect(preview)
        files.setCurrentRow(0)
        restore.clicked.connect(dialog.accept)
        all_files.clicked.connect(lambda: dialog.done(2))
        accepted = exec_designer(dialog, 'widgets/AgentTeamTab/AgentTeamTab/show_snapshots.ui')
        dialog.deleteLater()
        if not accepted or self.busy or project != self._agent_panel._project_root():
            return
        row = rows[files.currentRow()]
        cancel = Event()
        toolbox = self._agent_panel._build_local_tools(cancel.is_set, full_access=True)
        self._applying = cancel
        def finish(message):
            self._applying = None
            if not cancel.is_set():
                self._agent_panel._append_notice(message)
        work = (partial(self.planner.cache.restore_run, project, row["run"], toolbox) if accepted == 2 else
                partial(self.planner.cache.restore, project, row["id"], toolbox))
        run_async(work,
                  on_done=finish, on_error=finish)

    def _show_changes(self):
        if not self._edits or self._applying is not None:
            return
        if self._root != self._agent_panel._project_root():
            self._set_edits([])
            return
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle("Предложенные правки")
        dialog.resize(800, 510)
        layout = QtWidgets.QVBoxLayout(dialog)
        files = QtWidgets.QComboBox()
        edits = list(self._edits)
        for edit in edits:
            files.addItem(edit.path)
        layout.addWidget(files)
        diff = QtWidgets.QPlainTextEdit()
        diff.setReadOnly(True)
        diff.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(diff, 1)
        def preview(index):
            from widgets.FocusWorkbench import highlight_patch
            diff.setPlainText(edits[index].diff())
            highlight_patch(diff)

        files.currentIndexChanged.connect(preview)
        preview(0)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        apply = buttons.addButton("Применить к файлу", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        discard = buttons.addButton("Отклонить правку", QtWidgets.QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(dialog.reject)
        apply.clicked.connect(dialog.accept)
        discard.clicked.connect(lambda: dialog.done(2))
        layout.addWidget(buttons)
        decision = exec_designer(dialog, 'widgets/AgentTeamTab/AgentTeamTab/_show_changes.ui')
        if decision == 2:
            edit = edits[files.currentIndex()]
            self._log(0, f"Пользователь отклонил правку: {edit.path}")
            self._archive()
            self._set_edits([pending for pending in self._edits if pending is not edit])
            dialog.deleteLater()
            QtCore.QTimer.singleShot(0, self._next_pending)
            return
        if decision != QtWidgets.QDialog.DialogCode.Accepted:
            dialog.deleteLater()
            return
        edit = edits[files.currentIndex()]
        dialog.deleteLater()
        if self._root != self._agent_panel._project_root():
            self._set_edits([])
            return
        cancel = Event()
        toolbox = self._agent_panel._build_local_tools(cancel.is_set, full_access=True)
        self._applying = cancel
        self.changes_button.setEnabled(False)

        def finish(message, success):
            self._applying = None
            self.changes_button.setEnabled(True)
            if cancel.is_set():
                return
            if success:
                for number in (0, *edit.agents):
                    self._log(number, "Применено в редакторе:\n" + edit.diff())
                self._archive()
                self._set_edits([pending for pending in self._edits if pending is not edit])
                QtCore.QTimer.singleShot(0, self._next_pending)
            self._agent_panel._append_notice(message, "info" if success else "warn")

        run_async(partial(self.planner.cache.apply, self._root, edit, toolbox, self._run_id),
                  on_done=partial(finish, success=True), on_error=partial(finish, success=False))

    def _record_usage(self, usage) -> bool:
        """Push the run's token usage into the chat dialog counter.

        The team tab keeps its own label (self.stats) for the current run, while
        the chat panel owns the per-dialog counter that save_chat_session
        persists. Keys (prompt_tokens/input_tokens/total_tokens) are interpreted
        only by AIAgentPanel._record_session_stats, so no logic is duplicated
        here. Empty usage is skipped to avoid a bogus "unreported" entry.
        """
        if not usage:
            return False
        record = getattr(self._agent_panel, "_record_session_stats", None)
        if not callable(record):
            return False
        record(usage)
        return True

    def _persist_chat_session(self) -> None:
        save = getattr(self._agent_panel, "save_chat_session", None)
        if callable(save):
            save()

    def _finish(self, result):
        cancelled = self._cancel.is_set() if self._cancel is not None else False
        self._cancel = None
        self.stop_button.setEnabled(False)
        hide_stop = getattr(self._agent_panel, "_set_stop_available", None)
        if callable(hide_stop):
            hide_stop(False)
        # Account for the run's tokens before the assistant message is stored:
        # _record_team_message saves the chat session together with the counter.
        usage = {} if isinstance(result, str) else dict(getattr(result, "usage", None) or {})
        usage_recorded = self._record_usage(usage)
        if cancelled or isinstance(result, str) or not result.question:
            self.planner.finished(not cancelled and not isinstance(result, str) and not result.failed_agents
                                  and result.complete)
        if cancelled:
            self._set_phase("Остановлено")
            self._archive()
            self._agent_panel._record_team_message(
                "assistant", "Запрос остановлен до завершения. Выполненные шаги сохранены в журнале; "
                "правка ещё не подтверждена.")
            self._last_result = self._goal + "\nЗапрос остановлен до завершения."
            return
        if isinstance(result, str):
            if 0 in self._roles:
                self._update_agent(0, self._roles[0], self._goal, "Ошибка")
                self._update_report(0, result)
                self._archive()
            self._agent_panel._append_notice(result, "warn")
            self._set_phase("Ошибка · очередь ожидает решения")
            if usage_recorded:
                self._persist_chat_session()
            return
        self._question = result.question
        self._set_edits(result.edits)
        self.applied_button.setText(f"Применено файлов · {len(result.changed_files)}")
        self.applied_button.setToolTip("\n".join(result.changed_files))
        self.applied_button.hide()
        answer = result.question or result.answer
        self._log(0, answer)
        for edit in result.edits:
            self._log(0, "Кандидат:\n" + edit.diff())
        self._archive()
        if result.failed_agents:
            answer += f"\n\nЗаданий завершилось с ошибкой: {result.failed_agents}."
        self._agent_panel._record_team_message("assistant", answer)
        self._last_result = self._goal + "\n" + answer
        self._set_phase("Нужен ваш ответ" if result.question else
                        "Есть незавершённая работа" if not result.complete else
                        "Изменения готовы к просмотру" if result.edits else "Задача завершена")
        if result.question:
            self.idea.setFocus()
        usage = result.usage
        total = total_tokens(usage)
        incoming = input_tokens(usage)
        outgoing = usage.get("completion_tokens", usage.get("output_tokens"))
        if incoming is not None:
            parts = [f"Вход {incoming:,}"]
            if "cache_read_input_tokens" in usage:
                cached = usage["cache_read_input_tokens"]
                parts.append(f"из кэша {cached:,}" + (f" ({cached / incoming:.1%})" if incoming else ""))
            if outgoing is not None:
                parts.append(f"выход {outgoing:,}")
            self.stats.setText(" · ".join(parts).replace(",", " "))
        else:
            self.stats.setText(f"Токены: {total}" if total is not None else "Расход токенов недоступен")
        if result.complete and not result.failed_agents:
            QtCore.QTimer.singleShot(0, self._next_pending)
