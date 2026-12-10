"""Scenario sidebar: a formatted project script bound to code, tasks, GitHub and the agent."""
from __future__ import annotations
from ui.designer import designer_form

import time
from pathlib import Path

from PyQt6 import QtCore, QtGui, QtWidgets

from core.project_tasks import TaskAnchor, TaskStore
from core.scenario import (
    active_scenario,
    create_scenario,
    github_file_url,
    github_issue_url,
    git_origin,
    link_label,
    list_scenarios,
    load_scenario,
    markdown_to_html,
    parse_code_target,
    save_scenario,
    scenario_path,
    scenario_title_from_text,
    set_active_scenario,
)

_DEMI = int(QtGui.QFont.Weight.DemiBold)
_QUOTE = QtGui.QTextFormat.Property.BlockQuoteLevel


def document_to_markdown(document: QtGui.QTextDocument) -> str:
    """Serialize the scenario editor back to Markdown."""
    blocks: list[str] = []
    block = document.begin()
    while block.isValid():
        text = _block_markdown(block).strip()
        if text:
            level = block.blockFormat().headingLevel()
            quoted = bool(block.blockFormat().intProperty(_QUOTE))
            if level:
                text = text.replace("**", "")
            if level == 1:
                text = f"# {text}"
            elif level >= 2:
                text = f"{'#' * min(level, 6)} {text}"
            elif quoted:
                text = "> " + text.replace("\n", "\n> ")
            blocks.append(text)
        block = block.next()
    return "\n\n".join(blocks).strip()


def _block_markdown(block: QtGui.QTextBlock) -> str:
    pieces: list[str] = []
    groups: list[tuple[tuple, str]] = []
    iterator = block.begin()
    while not iterator.atEnd():
        fragment = iterator.fragment()
        iterator += 1
        if not fragment.isValid():
            continue
        text = fragment.text().replace("\u2029", "").replace("\ufffc", "")
        if not text:
            continue
        fmt = fragment.charFormat()
        href = fmt.anchorHref() or ""
        key = (href, int(fmt.fontWeight()) >= _DEMI, bool(fmt.fontItalic()), text.strip() == link_label(href) if href else False)
        if groups and groups[-1][0] == key:
            groups[-1] = (key, groups[-1][1] + text)
        else:
            groups.append((key, text))
    for (href, bold, italic, chip), text in groups:
        if chip:
            while pieces and not pieces[-1].strip():
                pieces.pop()
            continue
        if not text.strip():
            pieces.append(text)
            continue
        body = text
        if href:
            body = f"[{text}]({href})"
        if bold:
            body = f"**{body}**"
        if italic:
            body = f"*{body}*"
        pieces.append(body)
    return "".join(pieces)


@designer_form
class _FormatPopup(QtWidgets.QFrame):
    """Floating actions for the current selection."""

    def __init__(self, panel: "ScenarioPanel"):
        super().__init__(panel, QtCore.Qt.WindowType.Popup | QtCore.Qt.WindowType.FramelessWindowHint)
        self.panel = panel
        self.setObjectName("scenarioPopup")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)
        self.bold_button = self._button("Жирный", panel.apply_bold)
        self.italic_button = self._button("Курсив", panel.apply_italic)
        self.line_button = self._button("К строке", panel.bind_selection_to_editor)
        self.line_button.setObjectName("scenarioPopupLine")
        for button in (self.bold_button, self.italic_button, self.line_button):
            layout.addWidget(button)
        self.setStyleSheet("""
            QFrame#scenarioPopup {
                background: #252526;
                border: 1px solid #3C3C3C;
                border-radius: 6px;
            }
            QPushButton {
                background: transparent;
                color: #E8E8E8;
                border: none;
                border-radius: 4px;
                text-align: left;
                padding: 6px 14px;
                font-size: 13px;
            }
            QPushButton:hover { background: #2A2D2E; }
            QPushButton#scenarioPopupLine {
                background: #264F78;
                color: #FFFFFF;
            }
            QPushButton#scenarioPopupLine:disabled {
                background: transparent;
                color: #6A6A6A;
            }
        """)

    def _button(self, text: str, slot) -> QtWidgets.QPushButton:
        button = QtWidgets.QPushButton(text, self)
        button.clicked.connect(slot)
        button.clicked.connect(self.hide)
        return button


@designer_form
class ScenarioEditor(QtWidgets.QTextEdit):
    """Rich-text page. Quote blocks draw the blue bar from the prototype."""

    link_activated = QtCore.pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("scenarioEditor")
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setAcceptRichText(True)
        self.setUndoRedoEnabled(True)
        self.document().setDocumentMargin(18)
        self.setStyleSheet(
            "QTextEdit#scenarioEditor { background: #181818; color: #D4D4D4; "
            "font-family: 'Segoe UI'; font-size: 14px; }"
        )
        self._press_pos = QtCore.QPoint()

    def mousePressEvent(self, event):
        self._press_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if (event.position().toPoint() - self._press_pos).manhattanLength() > 4:
            return
        if self.textCursor().hasSelection():
            return
        href = self.cursorForPosition(event.position().toPoint()).charFormat().anchorHref()
        if href:
            self.link_activated.emit(href)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QtGui.QPainter(self.viewport())
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QColor("#5EA6FF"))
        scroll = self.verticalScrollBar().value()
        block = self.document().begin()
        while block.isValid():
            if block.blockFormat().intProperty(_QUOTE):
                rect = self.document().documentLayout().blockBoundingRect(block)
                top = int(rect.top()) - scroll
                painter.drawRoundedRect(6, top + 3, 2, max(8, int(rect.height()) - 6), 1, 1)
            block = block.next()
        painter.end()


@designer_form
class ScenarioPanel(QtWidgets.QWidget):
    scenario_changed = QtCore.pyqtSignal()

    def __init__(self, main_window=None, parent=None):
        super().__init__(parent)
        self.main_window = main_window
        self.root: Path | None = None
        self._current_id = ""
        self._loading = False
        self._saving = False
        self._ignore_watch_until = 0.0
        self._save_timer = QtCore.QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self._save)
        self._watcher = QtCore.QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._on_disk_changed)
        self._watcher.directoryChanged.connect(self._on_disk_changed)
        self._build()

    def _build(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 10)
        layout.setSpacing(8)

        self.title = QtWidgets.QLabel("Сценарий")
        self.title.setObjectName("scenarioTitle")
        layout.addWidget(self.title)

        picker_row = QtWidgets.QHBoxLayout()
        picker_row.setSpacing(4)
        self.picker = QtWidgets.QComboBox(self)
        self.picker.setObjectName("scenarioPicker")
        self.picker.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed
        )
        self.picker.currentIndexChanged.connect(self._on_pick)
        picker_row.addWidget(self.picker, 1)
        self.add_button = QtWidgets.QToolButton(self)
        self.add_button.setText("+")
        self.add_button.setToolTip("Новый сценарий")
        self.add_button.setObjectName("scenarioTool")
        self.add_button.setFixedSize(28, 28)
        self.add_button.clicked.connect(self._create_scenario)
        picker_row.addWidget(self.add_button)
        layout.addLayout(picker_row)

        self.path_label = QtWidgets.QLabel(".kvelyra/scenarios")
        self.path_label.setObjectName("scenarioPath")
        layout.addWidget(self.path_label)

        tools = QtWidgets.QHBoxLayout()
        tools.setSpacing(4)
        self.bold_button = self._tool("B", "Жирный", self.apply_bold, bold=True)
        self.italic_button = self._tool("I", "Курсив", self.apply_italic, italic=True)
        self.heading_button = self._tool("H", "Подзаголовок", self.apply_heading)
        self.quote_button = self._tool("”", "Цитата", self.apply_quote)
        for button in (self.bold_button, self.italic_button, self.heading_button, self.quote_button):
            tools.addWidget(button)
        tools.addStretch(1)
        layout.addLayout(tools)

        self.editor = ScenarioEditor(self)
        self.editor.setPlaceholderText(
            "Напишите, как устроена программа. Выделите фразу и привяжите её к строке кода."
        )
        self.editor.textChanged.connect(self._on_text_changed)
        self.editor.selectionChanged.connect(self._on_selection)
        self.editor.link_activated.connect(self.open_target)
        layout.addWidget(self.editor, 1)

        self.popup = _FormatPopup(self)
        self.popup.hide()
        self._apply_chrome()

    def _tool(self, text, tip, slot, *, bold=False, italic=False):
        button = QtWidgets.QToolButton(self)
        button.setText(text)
        button.setToolTip(tip)
        button.setObjectName("scenarioTool")
        button.clicked.connect(slot)
        font = button.font()
        font.setBold(bold)
        font.setItalic(italic)
        font.setPointSize(12)
        button.setFont(font)
        button.setFixedSize(32, 28)
        return button

    def _apply_chrome(self):
        self.setStyleSheet("""
            QLabel#scenarioTitle { color: #FFFFFF; font-size: 16px; font-weight: 600; background: transparent; }
            QLabel#scenarioPath { color: #8A8A8A; font-size: 12px; background: transparent; }
            QToolButton#scenarioTool {
                background: transparent; color: #D4D4D4; border: none; border-radius: 4px;
            }
            QToolButton#scenarioTool:hover { background: #2A2D2E; }
            QComboBox#scenarioPicker {
                background: #1E1E1E; color: #D4D4D4; border: 1px solid #2A2D2E;
                border-radius: 4px; padding: 4px 8px; font-size: 13px;
            }
            QComboBox#scenarioPicker QAbstractItemView {
                background: #252526; color: #D4D4D4; selection-background-color: #264F78;
            }
        """)

    def _notify_scenario_changed(self):
        self.scenario_changed.emit()

    def set_project(self, project_root):
        self.root = Path(project_root).resolve() if project_root else None
        self._current_id = ""
        self.reload_from_disk()
        self._rewatch()

    def reload_from_disk(self):
        self._fill_picker()
        if self.root is None:
            self._current_id = ""
            self._show_markdown("")
            return
        chosen = active_scenario(self.root)
        if chosen and chosen != self._current_id:
            self._current_id = chosen
        text = load_scenario(self.root, self._current_id) if self._current_id else ""
        self._show_markdown(text)
        self._show_path()

    def _fill_picker(self):
        entries = list_scenarios(self.root) if self.root else []
        chosen = active_scenario(self.root) if self.root and entries else ""
        if not self._current_id:
            self._current_id = chosen
        self.picker.blockSignals(True)
        self.picker.clear()
        index = 0
        for row, entry in enumerate(entries):
            self.picker.addItem(entry.title, entry.id)
            if entry.id == self._current_id:
                index = row
        if entries:
            self.picker.setCurrentIndex(index)
            self._current_id = str(self.picker.currentData() or "")
        self.picker.blockSignals(False)

    def _show_path(self):
        if self.root is None or not self._current_id:
            self.path_label.setText(".kvelyra/scenarios")
            return
        self.path_label.setText(".kvelyra/scenarios/" + scenario_path(self.root, self._current_id).name)

    def _on_pick(self, index: int):
        if self._loading or self.root is None or index < 0:
            return
        ident = str(self.picker.itemData(index) or "")
        if not ident or ident == self._current_id:
            return
        self._flush()
        set_active_scenario(self.root, ident)
        self._current_id = ident
        self._show_markdown(load_scenario(self.root, ident))
        self._show_path()
        self._rewatch()
        self._notify_scenario_changed()

    def _create_scenario(self):
        if self.root is None:
            self._status("Откройте проект, чтобы добавить сценарий.")
            return
        title, accepted = QtWidgets.QInputDialog.getText(
            self, "Новый сценарий", "Название"
        )
        if not accepted or not title.strip():
            return
        self._flush()
        entry = create_scenario(self.root, title.strip())
        self._current_id = entry.id
        self._fill_picker()
        self._show_markdown(load_scenario(self.root, entry.id))
        self._show_path()
        self._rewatch()
        self._notify_scenario_changed()

    def _flush(self):
        self._save_timer.stop()
        self._save()

    def focus_phrase(self, title: str):
        if not title:
            return
        found = self.editor.document().find(title)
        if found.isNull():
            return
        self.editor.setTextCursor(found)
        self.editor.ensureCursorVisible()

    def _show_markdown(self, text: str):
        self._loading = True
        self._save_timer.stop()
        html = markdown_to_html(text)
        stylesheet = (
            "h1 { color: #FFFFFF; font-size: 22px; font-weight: 700; }"
            "h2, h3 { color: #5EA6FF; font-size: 15px; font-weight: 600; }"
            "a { color: #5EA6FF; text-decoration: none; }"
            "blockquote { color: #9A9A9A; }"
        )
        self.editor.document().setDefaultStyleSheet(stylesheet)
        self.editor.setHtml(html or "")
        self._mark_quotes()
        self._loading = False

    def _mark_quotes(self):
        cursor = QtGui.QTextCursor(self.editor.document())
        block = self.editor.document().begin()
        while block.isValid():
            fmt = block.blockFormat()
            if fmt.intProperty(_QUOTE):
                fmt.setLeftMargin(16)
                cursor.setPosition(block.position())
                cursor.setBlockFormat(fmt)
            block = block.next()
        self.editor.viewport().update()

    def _on_text_changed(self):
        if self._loading or self.root is None:
            return
        self._save_timer.start()

    def _on_selection(self):
        cursor = self.editor.textCursor()
        if self._loading or not cursor.hasSelection():
            self.popup.hide()
            return
        rel, line = self._editor_location()
        self.popup.line_button.setEnabled(bool(rel and line))
        self.popup.line_button.setText(f"К строке {line}" if line else "К строке")
        probe = QtGui.QTextCursor(cursor)
        probe.setPosition(cursor.selectionStart())
        rect = self.editor.cursorRect(probe)
        point = self.editor.viewport().mapToGlobal(QtCore.QPoint(rect.left(), rect.top()))
        self.popup.adjustSize()
        self.popup.move(point.x(), max(0, point.y() - self.popup.height() - 8))
        self.popup.show()

    def _save(self):
        if self.root is None or self._loading or not self._current_id:
            return
        self._saving = True
        try:
            text = document_to_markdown(self.editor.document())
            save_scenario(self.root, text, self._current_id)
            title = scenario_title_from_text(text)
            index = self.picker.findData(self._current_id)
            if index >= 0 and self.picker.itemText(index) != title:
                self.picker.setItemText(index, title)
            self._show_path()
        finally:
            self._saving = False
            self._ignore_watch_until = time.monotonic() + 0.5
            self._rewatch()
            self._notify_scenario_changed()

    def _rewatch(self):
        watched = list(self._watcher.files()) + list(self._watcher.directories())
        if watched:
            self._watcher.removePaths(watched)
        if self.root is None:
            return
        folder = scenario_path(self.root, self._current_id or "scenario").parent
        if folder.is_dir():
            self._watcher.addPath(str(folder))
        if self._current_id:
            path = scenario_path(self.root, self._current_id)
            if path.is_file():
                self._watcher.addPath(str(path))

    def _on_disk_changed(self, _path: str):
        if self._saving or self._loading or self.root is None or time.monotonic() < self._ignore_watch_until:
            self._rewatch()
            return
        chosen = active_scenario(self.root)
        if chosen and chosen != self._current_id:
            self._current_id = chosen
            self.reload_from_disk()
        elif self._current_id:
            self._show_markdown(load_scenario(self.root, self._current_id))
            self._fill_picker()
        self._rewatch()
        self._notify_scenario_changed()

    def apply_bold(self):
        self._toggle_char(bold=True)

    def apply_italic(self):
        self._toggle_char(italic=True)

    def _toggle_char(self, *, bold=False, italic=False):
        cursor = self.editor.textCursor()
        if not cursor.hasSelection():
            cursor.select(QtGui.QTextCursor.SelectionType.WordUnderCursor)
        fmt = QtGui.QTextCharFormat()
        current = cursor.charFormat()
        if bold:
            weight = QtGui.QFont.Weight.Normal if current.fontWeight() >= _DEMI else QtGui.QFont.Weight.DemiBold
            fmt.setFontWeight(weight)
        if italic:
            fmt.setFontItalic(not current.fontItalic())
        cursor.mergeCharFormat(fmt)
        self.editor.setTextCursor(cursor)

    def apply_heading(self):
        cursor = self.editor.textCursor()
        fmt = cursor.blockFormat()
        level = 0 if fmt.headingLevel() == 2 else 2
        fmt.setHeadingLevel(level)
        cursor.setBlockFormat(fmt)
        char = QtGui.QTextCharFormat()
        if level:
            char.setForeground(QtGui.QColor("#5EA6FF"))
            char.setFontWeight(QtGui.QFont.Weight.DemiBold)
        else:
            char.setForeground(QtGui.QColor("#D4D4D4"))
            char.setFontWeight(QtGui.QFont.Weight.Normal)
        cursor.select(QtGui.QTextCursor.SelectionType.BlockUnderCursor)
        cursor.mergeCharFormat(char)
        self.editor.setTextCursor(cursor)

    def apply_quote(self):
        cursor = self.editor.textCursor()
        fmt = cursor.blockFormat()
        level = 0 if fmt.intProperty(_QUOTE) else 1
        fmt.setProperty(_QUOTE, level)
        fmt.setLeftMargin(16 if level else 0)
        cursor.setBlockFormat(fmt)
        if level:
            char = QtGui.QTextCharFormat()
            char.setFontItalic(True)
            char.setForeground(QtGui.QColor("#9A9A9A"))
            cursor.select(QtGui.QTextCursor.SelectionType.BlockUnderCursor)
            cursor.mergeCharFormat(char)
        self.editor.viewport().update()

    def bind_selection_to_editor(self):
        rel, line = self._editor_location()
        if not rel or not line:
            self._status("Откройте файл проекта и поставьте курсор на нужную строку.")
            return
        cursor = self.editor.textCursor()
        if not cursor.hasSelection():
            return
        href = f"{rel}#L{line}"
        fmt = QtGui.QTextCharFormat()
        fmt.setAnchor(True)
        fmt.setAnchorHref(href)
        fmt.setForeground(QtGui.QColor("#FFFFFF"))
        fmt.setBackground(QtGui.QColor("#264F78"))
        fmt.setFontWeight(QtGui.QFont.Weight.DemiBold)
        cursor.mergeCharFormat(fmt)
        end = cursor.selectionEnd()
        after = QtGui.QTextCursor(self.editor.document())
        after.setPosition(end)
        after.movePosition(QtGui.QTextCursor.MoveOperation.NextCharacter, QtGui.QTextCursor.MoveMode.KeepAnchor, 48)
        label = link_label(href)
        if label not in after.selectedText():
            after = QtGui.QTextCursor(self.editor.document())
            after.setPosition(end)
            chip = QtGui.QTextCharFormat()
            chip.setAnchor(True)
            chip.setAnchorHref(href)
            chip.setForeground(QtGui.QColor("#5EA6FF"))
            after.insertText(" " + label, chip)
        self.editor.setTextCursor(cursor)

    def open_target(self, href: str):
        if href.startswith(("http://", "https://")):
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(href))
            return
        rel, line = parse_code_target(href)
        if not rel or self.root is None or self.main_window is None:
            return
        path = str((self.root / rel).resolve())
        opener = getattr(self.main_window, "open_analysis_location", None)
        if callable(opener):
            opener(path, line or 1)

    def bind_task(self):
        if self.root is None:
            self._status("Откройте проект, чтобы записать задачу.")
            return
        title, details, href = self._phrase()
        if not title:
            self._status("Выделите фразу сценария или поставьте курсор на абзац.")
            return
        rel, line = parse_code_target(href)
        anchor = TaskAnchor.for_code(rel, line) if rel else TaskAnchor()
        store = self._task_store()
        existing = next(
            (task for task in store.tasks if task.source == "scenario" and task.title == title),
            None,
        )
        if existing is not None:
            store.update(
                existing.id, details=details, file=rel, line=line or 0, anchor=anchor,
            )
        else:
            store.add(
                title, details=details, file=rel, line=line or 0,
                source="scenario", anchor=anchor if rel else None,
            )
        panel = getattr(self.main_window, "todo_panel", None)
        if panel is not None and hasattr(panel, "refresh_tasks"):
            panel.task_store.tasks = store.tasks
            panel._render_tasks()
        self._status(f"Задача «{title}» записана из сценария.")

    def open_github(self):
        if self.root is None:
            self._status("Откройте проект.")
            return
        title, details, href = self._phrase()
        if href.startswith(("http://", "https://")) and "github.com" in href:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(href))
            return
        remote, branch = self._github_remote()
        rel, line = parse_code_target(href)
        if remote and rel:
            url = github_file_url(remote, branch, rel, line)
        elif remote:
            url = github_issue_url(remote, title or "Сценарий", details or title)
        else:
            url = ""
        if not url:
            self._status("У проекта нет GitHub remote. Откройте панель Git.")
            bar = getattr(self.main_window, "activity_bar", None)
            if bar is not None:
                bar.set_activity("git")
            return
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))
        self._status("Фраза сценария открыта на GitHub.")

    def ask_agent(self):
        window = self.main_window
        panel = getattr(window, "ai_panel", None) if window is not None else None
        if panel is None or not getattr(window, "extension_enabled", lambda _key: True)("ai"):
            self._status("ИИ-агент выключен.")
            return
        title, details, href = self._phrase()
        if not details and not title:
            self._status("Поставьте курсор на абзац сценария.")
            return
        rel, line = parse_code_target(href)
        if rel and self.root is not None:
            self.open_target(href)
        where = f"{rel}:{line}" if rel else "без привязки к строке"
        prompt = (
            "Это фрагмент сценария проекта. Сверь его с кодом и поправь сценарий "
            "в .kvelyra/scenario.md или код, если они разошлись.\n\n"
            f"{details or title}\n\nМесто: {where}."
        )
        editor = window.get_current_editor() if hasattr(window, "get_current_editor") else None
        panel.send_with_context(prompt, editor=editor)

    def _phrase(self) -> tuple[str, str, str]:
        cursor = self.editor.textCursor()
        selected = cursor.selectedText().replace("\u2029", " ").strip()
        block_text = cursor.block().text().strip()
        href = cursor.charFormat().anchorHref() or ""
        if not href:
            iterator = cursor.block().begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                iterator += 1
                if fragment.isValid() and fragment.charFormat().anchorHref():
                    href = fragment.charFormat().anchorHref()
                    if not selected:
                        selected = fragment.text().strip()
                    break
        title = selected or block_text
        label = link_label(href) if href else ""
        if label and title == label:
            title = block_text.replace(label, "").strip(" :") or title
        return title[:180], block_text, href

    def _editor_location(self) -> tuple[str, int]:
        window = self.main_window
        editor = window.get_current_editor() if window is not None and hasattr(window, "get_current_editor") else None
        path = getattr(editor, "file_path", None)
        inner = getattr(editor, "editor", None)
        if not path or inner is None or self.root is None:
            return "", 0
        try:
            rel = Path(path).resolve().relative_to(self.root).as_posix()
        except ValueError:
            return "", 0
        if rel.startswith(".kvelyra/"):
            return "", 0
        line = inner.textCursor().blockNumber() + 1
        return rel, line

    def _github_remote(self) -> tuple[str, str]:
        panel = getattr(self.main_window, "git_panel", None)
        repo = getattr(panel, "github_repo", None) if panel is not None else None
        branch = getattr(panel, "current_branch", "") if panel is not None else ""
        if repo:
            return f"https://github.com/{repo[0]}/{repo[1]}.git", branch or "main"
        if self.root is None:
            return "", ""
        return git_origin(self.root)

    def _task_store(self) -> TaskStore:
        panel = getattr(self.main_window, "todo_panel", None)
        store = getattr(panel, "task_store", None) if panel is not None else None
        if store is not None:
            if getattr(store, "path", None) is None and self.root is not None:
                store.set_root(str(self.root))
            return store
        store = TaskStore(str(self.root) if self.root else None)
        store.load()
        return store

    def _status(self, text: str):
        bar = getattr(self.main_window, "status_bar", None)
        if bar is not None:
            bar.showMessage(text)
