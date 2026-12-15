"""Compact development dashboard shown when a project is open."""

from __future__ import annotations
from ui.designer import designer_form

import subprocess
import time
from pathlib import Path

from PyQt6 import QtCore, QtGui, QtWidgets

from core.project_tasks import Task, TaskAnchor, TaskStore
from core.run_profiles import RunProfileError, load_profiles
from core.subprocess_utils import run_hidden
from widgets.TodoPanel import CheckCircleButton
from design.icons import IconLabel, line_icon, git_icon
from design.brand_mark import KvelyraMark
from design.file_icons import file_icon
from widgets.StartPage import FittedLabel, StartBanner, scale_px, start_page


@designer_form
class _ClickableLabel(QtWidgets.QLabel):
    clicked = QtCore.pyqtSignal()

    def __init__(self, text: str, object_name: str, parent=None):
        super().__init__(text, parent)
        self.setObjectName(object_name)
        self._hot = False
        self.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.setWordWrap(True)

    def set_hot(self, hot: bool):
        self._hot = bool(hot)
        cursor = (
            QtCore.Qt.CursorShape.PointingHandCursor
            if self._hot
            else QtCore.Qt.CursorShape.ArrowCursor
        )
        self.setCursor(cursor)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent):
        if self._hot and event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


@designer_form
class CenterTaskRow(QtWidgets.QFrame):
    """Compact task row for the project center «Текущая работа» card."""

    status_changed = QtCore.pyqtSignal(str, bool)
    open_requested = QtCore.pyqtSignal(object)

    def __init__(self, task: Task, parent=None):
        super().__init__(parent)
        self.task = task
        self.setObjectName("centerTaskRow")
        self.setProperty("done", "true" if task.is_done else "false")
        in_progress = task.status == "doing" and not task.is_done
        self.setProperty("doing", "true" if in_progress else "false")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(8)

        self.check_circle = CheckCircleButton(checked=task.is_done, parent=self)
        self.check_circle.setFixedSize(24, 24)
        self.check_circle.setToolTip(
            "Вернуть в активные" if task.is_done else "Отметить выполненной"
        )
        self.check_circle.clicked.connect(self._on_check)
        layout.addWidget(self.check_circle, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

        title = _ClickableLabel(task.title, "centerTaskTitle", self)
        title.setMinimumWidth(0)
        title.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        title.setProperty("done", "true" if task.is_done else "false")
        font = title.font()
        if task.is_done:
            font.setStrikeOut(True)
        elif task.status == "doing":
            font.setWeight(QtGui.QFont.Weight.DemiBold)
        title.setFont(font)
        if task.has_anchor and not task.is_done:
            title.set_hot(True)
            title.setProperty("link", "true")
            title.setToolTip("Открыть привязку задачи")
            title.clicked.connect(lambda: self.open_requested.emit(self.task.anchor))
        layout.addWidget(title, 1, QtCore.Qt.AlignmentFlag.AlignVCenter)

        if task.has_anchor and not task.is_done:
            mark = QtWidgets.QLabel(task.anchor.label)
            mark.setObjectName("centerTaskAnchorMark")
            mark.setToolTip(task.anchor.describe)
            layout.addWidget(mark, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

        if task.status == "doing" and not task.is_done:
            badge = QtWidgets.QLabel("В работе")
            badge.setObjectName("centerTaskBadgeDoing")
            layout.addWidget(badge, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

    def _on_check(self):
        done = self.check_circle.isChecked()
        if done == self.task.is_done:
            return
        self.status_changed.emit(self.task.id, done)


def _git_path_from_porcelain(line: str) -> str:
    path = line[3:].strip() if len(line) > 3 else line.strip()
    if " -> " in path:
        path = path.split(" -> ", 1)[1].strip()
    return path


def _git_status_badge(xy: str) -> tuple[str, str]:
    code = (xy or "").ljust(2)
    if code == "??":
        return "Новый", "centerGitBadgeNew"
    if "D" in code:
        return "Удалён", "centerGitBadgeDeleted"
    if "A" in code or "?" in code[1]:
        return "Добавл.", "centerGitBadgeAdded"
    if "M" in code or "U" in code or "R" in code:
        return "Изменён", "centerGitBadgeModified"
    short = code.strip() or "?"
    return short, "centerGitBadgeModified"


def _format_task_summary(todo_count: int, doing_count: int, done_count: int) -> str:
    parts: list[str] = []
    if todo_count:
        parts.append(f"{todo_count} к выполнению")
    if doing_count:
        parts.append(f"{doing_count} в работе")
    if done_count or not parts:
        parts.append(f"{done_count} завершено")
    return " · ".join(parts)


def _format_task_summary_compact(todo_count: int, doing_count: int, done_count: int) -> str:
    return f"Открыто: {todo_count + doing_count}" if todo_count or doing_count else f"Завершено: {done_count}"


def _format_count(value) -> str:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return str(value)
    if number >= 10000:
        scaled = number / 1000
        text = f"{scaled:.1f}".rstrip("0").rstrip(".")
        return f"{text}k"
    return str(number)


def _plural_changed_files(count: int) -> str:
    n = abs(int(count))
    if n % 100 in (11, 12, 13, 14):
        return "изменённых файлов"
    if n % 10 == 1:
        return "изменённый файл"
    if n % 10 in (2, 3, 4):
        return "изменённых файла"
    return "изменённых файлов"


@designer_form
class CenterGitChangeRow(QtWidgets.QFrame):
    """One line from ``git status --porcelain`` in the repository card."""

    file_open_requested = QtCore.pyqtSignal(str)

    def __init__(self, porcelain_line: str, parent=None):
        super().__init__(parent)
        self.setObjectName("centerGitChangeRow")
        self.setProperty("hover", "false")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self._rel_path = _git_path_from_porcelain(porcelain_line)
        badge_text, badge_name = _git_status_badge(porcelain_line[:2])
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"Открыть {self._rel_path}")

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(8, 5, 8, 5)
        layout.setSpacing(8)

        layout.addWidget(IconLabel(scale_px(16), file_icon(self._rel_path)))
        name = FittedLabel("centerGitFileName", Path(self._rel_path).name or self._rel_path, middle=True)
        name.setToolTip(self._rel_path)
        layout.addWidget(name, 1)
        badge = QtWidgets.QLabel(badge_text)
        badge.setObjectName(badge_name)
        layout.addWidget(badge)

    def enterEvent(self, event: QtCore.QEvent):
        self.setProperty("hover", "true")
        self.style().unpolish(self)
        self.style().polish(self)
        super().enterEvent(event)

    def leaveEvent(self, event: QtCore.QEvent):
        self.setProperty("hover", "false")
        self.style().unpolish(self)
        self.style().polish(self)
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent):
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self._rel_path:
            self.file_open_requested.emit(self._rel_path)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _RunButton(QtWidgets.QPushButton):
    def event(self, event):
        result = super().event(event)
        if event.type() in (QtCore.QEvent.Type.Show, QtCore.QEvent.Type.PaletteChange):
            self.setIcon(line_icon("play", self.palette().buttonText().color().name()))
        return result


@designer_form
class ProjectCenter(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty("pyscribeSpecial", "projectCenter")
        self.root: Path | None = None
        self._legacy_launch_command = ""
        self._last_refresh = 0.0
        self.on_run = None
        self.on_tasks = None
        self.on_tasks_refresh = None
        self.on_scenario = None
        self.on_git = None
        self.on_ai = None
        self.on_quick_open = None
        self.on_terminal = None
        self.on_analyzers = None
        self.on_run_settings = None
        self.on_open_relative = None
        self.on_open_task = None
        self.on_show_analysis = None
        self.analysis_snapshot = None
        self._path_full = ""
        self._stacked_cards = None
        self._tall_tasks = False
        self._card_task: QtWidgets.QFrame | None = None
        self._card_git: QtWidgets.QFrame | None = None
        self._card_run: QtWidgets.QFrame | None = None
        self._card_tools: QtWidgets.QFrame | None = None
        self._build_ui()

    def _build_ui(self):
        self.setObjectName("projectCenter")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        page = start_page(self, 970)
        self.banner = StartBanner()
        hero = QtWidgets.QHBoxLayout(self.banner)
        hero.setContentsMargins(0, 0, 0, 0)
        hero.setSpacing(0)
        intro = QtWidgets.QVBoxLayout()
        intro.setSpacing(0)
        intro.addStretch()
        brand = QtWidgets.QHBoxLayout()
        brand.setSpacing(scale_px(9))
        brand.addWidget(KvelyraMark(height=scale_px(22)))
        brand.addWidget(self._label("ЦЕНТР ПРОЕКТА", "centerOverline"))
        brand.addStretch()
        intro.addLayout(brand)
        intro.addSpacing(scale_px(8))
        self.title = FittedLabel("centerTitle", "Центр проекта")
        self._apply_title_font()
        intro.addWidget(self.title)
        intro.addSpacing(scale_px(5))
        self.path_label = FittedLabel("centerPath", middle=True)
        self.path_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        intro.addWidget(self.path_label)
        intro.addSpacing(scale_px(23))
        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(scale_px(10))
        self.run_button = self._button("Запустить   F5", "play", "on_run", "primaryCenterButton")
        self.run_button.setToolTip("Запустить проект (F5)")
        actions.addWidget(self.run_button)
        self.open_button = self._button("Найти файл", "search", "on_quick_open", "centerOpen")
        self.open_button.setToolTip("Найти файл (Ctrl+P)")
        actions.addWidget(self.open_button)
        actions.addStretch()
        intro.addLayout(actions)
        intro.addStretch()
        hero.addLayout(intro, 52)
        hero.addStretch(48)
        page.addWidget(self.banner)

        self.card_grid = QtWidgets.QGridLayout()
        self.card_grid.setHorizontalSpacing(scale_px(44))
        self.card_grid.setVerticalSpacing(scale_px(24))
        self.card_grid.setColumnStretch(0, 1)
        self.card_grid.setColumnStretch(1, 1)
        page.addLayout(self.card_grid)

        self._card_task, task_layout, heading = self._section("Задачи", "nav-todo")
        self.summary_tasks = FittedLabel("centerMuted")
        self.summary_tasks.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        heading.addWidget(self.summary_tasks, 1)
        self.tasks_button = self._button("", "chevron-right", "on_tasks", "centerIcon", "Все задачи")
        heading.addWidget(self.tasks_button)
        self.task_list = QtWidgets.QVBoxLayout()
        self.task_list.setSpacing(scale_px(2))
        task_layout.addLayout(self.task_list)
        self.quick_task = QtWidgets.QLineEdit()
        self.quick_task.setPlaceholderText("Новая задача…")
        self.quick_task.setAccessibleName("Новая задача")
        add = self.quick_task.addAction(line_icon("add"), QtWidgets.QLineEdit.ActionPosition.LeadingPosition)
        add.setToolTip("Добавить задачу (Enter)")
        add.triggered.connect(self._add_task)
        self.quick_task.returnPressed.connect(self._add_task)
        task_layout.addWidget(self.quick_task)
        task_layout.addStretch()

        self._card_git, git_layout, heading = self._section("Изменения", "git")
        self.summary_changes = self._label("—", "centerCount")
        heading.addWidget(self.summary_changes)
        self.summary_git = FittedLabel("centerBranch", middle=True)
        self.summary_git.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        heading.addWidget(self.summary_git, 1)
        self.git_button = self._button("", "chevron-right", "on_git", "centerIcon", "Открыть Git")
        heading.addWidget(self.git_button)
        self.git_state = self._label("", "centerMuted")
        self.git_state.setWordWrap(True)
        git_layout.addWidget(self.git_state)
        self.git_changes = QtWidgets.QVBoxLayout()
        self.git_changes.setSpacing(scale_px(2))
        git_layout.addLayout(self.git_changes)
        git_layout.addStretch()

        self._card_run, run_layout, heading = self._section("Профиль запуска", "code")
        heading.addStretch()
        heading.addWidget(self._button("", "sliders", "on_run_settings", "centerIcon", "Настроить запуск"))
        self.run_profile_pill = QtWidgets.QFrame()
        self.run_profile_pill.setObjectName("centerRunProfilePill")
        pill = QtWidgets.QVBoxLayout(self.run_profile_pill)
        pill.setContentsMargins(scale_px(12), scale_px(9), scale_px(12), scale_px(9))
        pill.setSpacing(scale_px(5))
        self.run_profile_name = FittedLabel("centerRunProfileName")
        self.run_command_label = FittedLabel("centerRunCommand", middle=True)
        self.run_command_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        pill.addWidget(self.run_profile_name)
        pill.addWidget(self.run_command_label)
        run_layout.addWidget(self.run_profile_pill)
        self.run_empty_hint = self._button("Настроить запуск", "add", "on_run_settings", "centerEmptyAction")
        run_layout.addWidget(self.run_empty_hint)
        run_layout.addStretch()

        self._card_tools, tools_layout, heading = self._section("Инструменты", "extensions")
        heading.addStretch()
        tools = QtWidgets.QGridLayout()
        tools.setSpacing(scale_px(6))
        tools.setColumnStretch(0, 1)
        tools.setColumnStretch(1, 1)
        tools.addWidget(self._button("Терминал", "terminal", "on_terminal"), 0, 0)
        self.scenario_button = self._button("Сценарии", "nav-scenario", "on_scenario")
        tools.addWidget(self.scenario_button, 0, 1)
        tools.addWidget(self._button("Анализаторы", "nav-intelligence", "on_analyzers"), 1, 0)
        self.ai_button = self._button("ИИ-агент", "spark", "on_ai")
        self.ai_button.hide()
        tools.addWidget(self.ai_button, 1, 1)
        tools_layout.addLayout(tools)
        tools_layout.addStretch()

        self.footer = QtWidgets.QFrame()
        self.footer.setObjectName("centerFooter")
        self.footer_row = QtWidgets.QBoxLayout(QtWidgets.QBoxLayout.Direction.LeftToRight, self.footer)
        self.footer_row.setContentsMargins(0, scale_px(13), 0, 0)
        self.footer_row.setSpacing(scale_px(18))
        self.analysis_section = QtWidgets.QWidget()
        self.analysis_section.setObjectName("centerMetricCell")
        self.analysis_grid = QtWidgets.QGridLayout(self.analysis_section)
        self.analysis_grid.setContentsMargins(0, 0, 0, 0)
        self.analysis_grid.setHorizontalSpacing(scale_px(14))
        self.analysis_grid.setVerticalSpacing(scale_px(8))
        self.summary_files = self._metric_grid(0, "Файлы")
        self.summary_lines = self._metric_grid(1, "Строки кода")
        self.summary_functions = self._metric_grid(2, "Функции")
        self.summary_classes = self._metric_grid(3, "Классы")
        self.analysis_cells = [self.analysis_grid.itemAt(i).layout() for i in range(4)]
        self.footer_row.addWidget(self.analysis_section, 1)
        self.analysis_section.hide()
        links = QtWidgets.QHBoxLayout()
        links.setSpacing(scale_px(6))
        self.analysis_button = self._button("Анализ проекта", "outline", "on_show_analysis", "centerLink")
        links.addWidget(self.analysis_button)
        links.addStretch()
        links.addWidget(self._button("", "reload", "refresh", "centerIcon", "Обновить"))
        self.footer_row.addLayout(links)
        page.addWidget(self.footer)
        self._relayout_cards(self.width() < scale_px(900))

    def _button(self, text, icon, slot, name="centerAction", tip=""):
        button = _RunButton(text) if name == "primaryCenterButton" else QtWidgets.QPushButton(text)
        button.setObjectName(name)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        button.setAccessibleName(tip or text)
        if tip:
            button.setToolTip(tip)
        button.setIcon(line_icon(icon))
        button.setIconSize(QtCore.QSize(scale_px(16), scale_px(16)))
        button.clicked.connect(lambda: self._invoke(getattr(self, slot)))
        return button

    def _section(self, title, icon):
        panel = QtWidgets.QFrame()
        panel.setObjectName("centerCard")
        layout = QtWidgets.QVBoxLayout(panel)
        layout.setContentsMargins(0, scale_px(13), 0, 0)
        layout.setSpacing(scale_px(10))
        heading = QtWidgets.QHBoxLayout()
        heading.setSpacing(scale_px(9))
        symbol = git_icon("branch") if icon == "git" else line_icon(icon)
        heading.addWidget(IconLabel(scale_px(18), symbol))
        heading.addWidget(self._label(title, "cardTitle"))
        layout.addLayout(heading)
        return panel, layout, heading

    def _analysis_metric_click(self, fallback):
        def handler(event: QtGui.QMouseEvent):
            if event.button() == QtCore.Qt.MouseButton.LeftButton:
                self._invoke(self.on_show_analysis)
                event.accept()
                return
            fallback(event)

        return handler

    @staticmethod
    def _label(text, name):
        label = QtWidgets.QLabel(text)
        label.setObjectName(name)
        return label

    def _metric_grid(self, index, title):
        column = QtWidgets.QVBoxLayout()
        column.setSpacing(scale_px(2))
        label = self._label(title, "summaryLabel")
        value = self._label("—", "centerAnalysisValue")
        value.setToolTip("Открыть анализ проекта")
        value.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        value.mouseReleaseEvent = self._analysis_metric_click(value.mouseReleaseEvent)
        column.addWidget(label)
        column.addWidget(value)
        self.analysis_grid.addLayout(column, 0, index)
        return value

    def _relayout_cards(self, stacked: bool):
        cards = (self._card_task, self._card_git, self._card_run, self._card_tools)
        if not all(cards):
            return
        tall_tasks = not stacked and self.task_list.count() >= 5
        if stacked == self._stacked_cards and tall_tasks == self._tall_tasks and all(
            self.card_grid.indexOf(card) >= 0 for card in cards
        ):
            return
        self.footer_row.setDirection(QtWidgets.QBoxLayout.Direction.TopToBottom if stacked
                                     else QtWidgets.QBoxLayout.Direction.LeftToRight)
        columns = 2 if stacked else 4
        for i, cell in enumerate(self.analysis_cells):
            self.analysis_grid.removeItem(cell)
            self.analysis_grid.addLayout(cell, i // columns, i % columns)
            self.analysis_grid.setColumnStretch(i, int(i < columns))
        for card in cards:
            index = self.card_grid.indexOf(card)
            if index >= 0:
                self.card_grid.removeWidget(card)
        if stacked:
            self.card_grid.addWidget(self._card_task, 0, 0, 1, 2)
            self.card_grid.addWidget(self._card_git, 1, 0, 1, 2)
            self.card_grid.addWidget(self._card_run, 2, 0, 1, 2)
            self.card_grid.addWidget(self._card_tools, 3, 0, 1, 2)
        elif tall_tasks:
            self.card_grid.addWidget(self._card_task, 0, 0, 3, 1)
            self.card_grid.addWidget(self._card_git, 0, 1)
            self.card_grid.addWidget(self._card_run, 1, 1)
            self.card_grid.addWidget(self._card_tools, 2, 1)
        else:
            self.card_grid.addWidget(self._card_task, 0, 0)
            self.card_grid.addWidget(self._card_git, 0, 1)
            self.card_grid.addWidget(self._card_run, 1, 0)
            self.card_grid.addWidget(self._card_tools, 1, 1)
        self._stacked_cards = stacked
        self._tall_tasks = tall_tasks

    def resizeEvent(self, event: QtGui.QResizeEvent):
        super().resizeEvent(event)
        self.on_ui_scale_changed()

    def on_ui_scale_changed(self, scale=None):
        compact = self.width() < scale_px(560)
        self.banner.setMinimumHeight(scale_px(192 if compact else 234))
        if self.title.property("compact") != compact:
            self.title.setProperty("compact", compact)
            self.title.style().unpolish(self.title)
            self.title.style().polish(self.title)
            self._apply_title_font()
        self.open_button.setText("" if compact else "Найти файл")
        self.run_button.setText("Запустить" if compact else "Запустить   F5")
        self._relayout_cards(self.width() < scale_px(900))

    @staticmethod
    def _invoke(callback):
        if callable(callback):
            callback()

    def _apply_title_font(self):
        """Give the project title its display face without a QSS font-family rule.

        The stylesheet only carries the size; the family is chosen here so the
        interface font stays under application control.
        """
        from app.styling import is_font_available

        family = next((name for name in ("Georgia", "Cambria") if is_font_available(name)), "")
        font = self.title.font()
        if family:
            font.setFamily(family)
        font.setPixelSize(scale_px(32 if self.title.property("compact") else 44))
        font.setWeight(QtGui.QFont.Weight.Normal)
        self.title.setFont(font)

    @staticmethod
    def _clear(layout):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()

    def _invoke_open(self, rel_path: str, line: int = 1):
        opener = self.on_open_relative
        if callable(opener):
            opener(rel_path, line)

    def _open_task_anchor(self, anchor: TaskAnchor):
        opener = self.on_open_task
        if callable(opener):
            opener(anchor)

    def showEvent(self, event):
        super().showEvent(event)
        if self.root and time.monotonic() - self._last_refresh > 1:
            QtCore.QTimer.singleShot(0, self.refresh)

    def set_project(self, root, name=None, ai_enabled=False, launch_command=""):
        self.root = Path(root).resolve() if root else None
        self._project_name = name or (self.root.name if self.root else "Центр проекта")
        self.title.setText(self._project_name)
        self._path_full = str(self.root) if self.root else "Проект не открыт"
        self.path_label.setText(self._path_full)
        self.path_label.setToolTip(self._path_full)
        self.ai_button.setVisible(bool(ai_enabled))
        self._legacy_launch_command = (launch_command or "").strip()
        self.refresh()

    def _add_task(self):
        title = self.quick_task.text().strip()
        if not title or not self.root:
            return
        store = TaskStore(str(self.root))
        anchor: TaskAnchor | None = None
        host = self.parent()
        if host is not None and hasattr(host, "capture_task_anchor"):
            anchor = host.capture_task_anchor()
        store.add(title, anchor=anchor)
        if store.error:
            self.quick_task.setToolTip(store.error)
            return
        self.quick_task.clear()
        self.refresh()
        self._invoke(self.on_tasks_refresh)

    def _set_task_done(self, task_id: str, done: bool):
        if not self.root:
            return
        store = TaskStore(str(self.root))
        store.set_status(task_id, "done" if done else "todo")
        if not store.error:
            self.refresh()
            self._invoke(self.on_tasks_refresh)

    def refresh(self):
        if not self.root:
            return
        store = TaskStore(str(self.root))
        doing_tasks = sorted((t for t in store.tasks if t.status == "doing"), key=lambda t: t.sort_key)
        todo_tasks = sorted((t for t in store.tasks if t.status == "todo"), key=lambda t: t.sort_key)
        done_recent = sorted(
            (task for task in store.tasks if task.status == "done"),
            key=lambda t: t.updated,
            reverse=True,
        )[:3]
        done_count = sum(1 for task in store.tasks if task.status == "done")
        full_summary = _format_task_summary(len(todo_tasks), len(doing_tasks), done_count)
        compact = _format_task_summary_compact(len(todo_tasks), len(doing_tasks), done_count)
        self.summary_tasks.setText(compact if store.tasks else "")
        self.summary_tasks.setToolTip(
            f"{full_summary}\n"
            f"К выполнению: {len(todo_tasks)}, в работе: {len(doing_tasks)}, "
            f"завершено: {done_count}"
        )
        self._refresh_analysis_summary()
        self._clear(self.task_list)

        def _add_task_row(task: Task):
            row = CenterTaskRow(task, self)
            row.status_changed.connect(self._set_task_done)
            row.open_requested.connect(self._open_task_anchor)
            self.task_list.addWidget(row)

        has_open = bool(doing_tasks or todo_tasks)
        if store.error and not has_open and not done_recent:
            self.task_list.addWidget(self._label(store.error, "centerMuted"))
        elif not has_open and not done_recent:
            self.task_list.addWidget(self._label("Добавьте ближайшую задачу.", "centerMuted"))
        else:
            if doing_tasks:
                for task in doing_tasks:
                    _add_task_row(task)
            if todo_tasks:
                for task in todo_tasks[:5]:
                    _add_task_row(task)
            if done_recent:
                self.task_list.addWidget(self._label("Выполнено", "centerTaskSection"))
                for task in done_recent:
                    _add_task_row(task)
        self._relayout_cards(self.width() < scale_px(900))
        self._refresh_git()
        self._refresh_run_card()
        self._last_refresh = time.monotonic()

    def _refresh_run_card(self):
        profile_name = ""
        command = ""
        if self.root:
            try:
                bundle = load_profiles(self.root)
                profile = bundle.active()
                if profile is not None:
                    profile_name = profile.name
                    command = profile.command.strip()
                    if not command and profile.debug_command.strip():
                        command = profile.debug_command.strip()
                    if profile.args:
                        command = f"{command} {' '.join(profile.args)}".strip()
            except RunProfileError:
                profile_name = ""
                command = ""
        if not command and self._legacy_launch_command:
            profile_name = profile_name or "Команда проекта"
            command = self._legacy_launch_command
        configured = bool(command)
        self.run_profile_pill.setVisible(configured)
        self.run_empty_hint.setVisible(not configured)
        if configured:
            self.run_profile_name.setText(profile_name or "Профиль запуска")
            self.run_command_label.setText(command)
            self.run_profile_name.setToolTip(profile_name or "")
            self.run_command_label.setToolTip(command)

    def _refresh_analysis_summary(self):
        placeholders = (
            self.summary_files,
            self.summary_lines,
            self.summary_functions,
            self.summary_classes,
        )
        snapshot = self.analysis_snapshot() if callable(self.analysis_snapshot) else None
        self.analysis_section.setVisible(bool(snapshot))
        if snapshot and snapshot.get("pending"):
            for label in placeholders:
                label.setText("…")
            return
        if not snapshot:
            for label in placeholders:
                label.setText("—")
            return
        files = _format_count(snapshot.get("files", "—"))
        lines = _format_count(snapshot.get("lines", "—"))
        functions = _format_count(snapshot.get("functions", "—"))
        classes = _format_count(snapshot.get("classes", "—"))
        self.summary_files.setText(files)
        self.summary_lines.setText(lines)
        self.summary_functions.setText(functions)
        self.summary_classes.setText(classes)
        self.summary_lines.setToolTip(str(snapshot.get("lines", "")))
        self.summary_files.setToolTip("Нажмите, чтобы открыть анализ проекта")

    def _git(self, *args):
        try:
            return run_hidden(["git", "-C", str(self.root), *args],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            return None

    def _refresh_git(self):
        probe = self._git("rev-parse", "--show-toplevel")
        if not probe or probe.returncode != 0:
            self.summary_git.setText("")
            self.summary_changes.setText("—")
            self.git_state.setText("В проекте пока нет репозитория Git.")
            self.git_state.show()
            self._clear(self.git_changes)
            return False
        branch = self._git("branch", "--show-current")
        status = self._git("status", "--porcelain")
        branch_name = (branch.stdout.strip() if branch and branch.returncode == 0 else "") or "без ветки"
        if status and status.returncode == 0:
            lines = [line for line in status.stdout.splitlines() if line.strip()]
            changed = len(lines)
            self.summary_git.setText(branch_name)
            self.summary_changes.setText(str(changed))
            self.git_state.hide()
            self._clear(self.git_changes)
            if not changed:
                self.git_changes.addWidget(self._label("Рабочая копия чистая.", "centerMuted"))
            else:
                for line in lines[:3]:
                    row = CenterGitChangeRow(line, self)
                    row.file_open_requested.connect(self._invoke_open)
                    self.git_changes.addWidget(row)
                rest = changed - 3
                if rest > 0:
                    more = self._label(
                        f"Ещё {rest} {_plural_changed_files(rest)}",
                        "centerGitMore",
                    )
                    self.git_changes.addWidget(more)
        else:
            self.summary_git.setText(branch_name)
            self.summary_changes.setText("—")
            self.git_state.setText("Статус недоступен")
            self.git_state.show()
            self._clear(self.git_changes)
        return True