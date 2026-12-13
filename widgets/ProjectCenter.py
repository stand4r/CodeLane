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
from design.icons import line_icon


@designer_form
class _ClickableLabel(QtWidgets.QLabel):
    clicked = QtCore.pyqtSignal()

    def __init__(self, text: str, object_name: str, parent=None):
        super().__init__(text, parent)
        self.setObjectName(object_name)
        self._hot = False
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
        title.setProperty("done", "true" if task.is_done else "false")
        font = title.font()
        font.setPointSize(10)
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

        badge = QtWidgets.QLabel(badge_text)
        badge.setObjectName(badge_name)
        layout.addWidget(badge, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

        name = QtWidgets.QLabel(Path(self._rel_path).name or self._rel_path)
        name.setObjectName("centerGitFileName")
        name.setWordWrap(False)
        name.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        layout.addWidget(name, 1, QtCore.Qt.AlignmentFlag.AlignVCenter)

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
        self._task_summary_full = ""
        self._task_summary_compact = ""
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
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QtWidgets.QScrollArea()
        scroll.setObjectName("projectCenterScroll")
        scroll.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        scroll.viewport().setObjectName("projectCenterViewport")
        scroll.viewport().setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QtWidgets.QWidget()
        body.setObjectName("projectCenterBody")
        body.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        scroll.setWidget(body)
        page = QtWidgets.QVBoxLayout(body)
        page.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetMinAndMaxSize)
        page.setContentsMargins(22, 20, 22, 22)
        page.setSpacing(12)

        header = QtWidgets.QHBoxLayout()
        header.setSpacing(10)
        self.title = self._label("Центр проекта", "centerTitle")
        self.title.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.title.setMinimumWidth(90)
        self.title.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Preferred)
        header.addWidget(self.title)
        self.path_label = self._label("", "centerMuted")
        self.path_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.path_label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred
        )
        self.path_label.setMinimumWidth(48)
        header.addWidget(self.path_label, 1)
        self.analysis_button = QtWidgets.QPushButton("Анализ проекта")
        self.analysis_button.setIcon(line_icon("sliders"))
        self.analysis_button.clicked.connect(lambda: self._invoke(self.on_show_analysis))
        header.addWidget(self.analysis_button)
        refresh = QtWidgets.QPushButton("Обновить")
        refresh.setObjectName("centerRefreshButton")
        refresh.setIcon(line_icon("refresh"))
        refresh.clicked.connect(self.refresh)
        header.addWidget(refresh, 0, QtCore.Qt.AlignmentFlag.AlignRight)
        page.addLayout(header)

        summary_card, summary = self._card()
        metrics_primary = QtWidgets.QGridLayout()
        metrics_primary.setHorizontalSpacing(16)
        metrics_primary.setVerticalSpacing(0)
        metrics_primary.setColumnStretch(0, 1)
        metrics_primary.setColumnStretch(1, 1)
        metrics_primary.setColumnStretch(2, 1)
        self.summary_tasks = self._metric_grid(metrics_primary, 0, 0, "ЗАДАЧИ")
        self.summary_git = self._metric_grid(metrics_primary, 0, 1, "ВЕТКА GIT")
        self.summary_changes = self._metric_grid(metrics_primary, 0, 2, "ИЗМЕНЕНИЯ")
        summary.addLayout(metrics_primary)

        self.analysis_section = QtWidgets.QWidget()
        self.analysis_section.setObjectName("centerMetricCell")
        analysis_layout = QtWidgets.QVBoxLayout(self.analysis_section)
        analysis_layout.setContentsMargins(0, 0, 0, 0)
        analysis_layout.setSpacing(8)
        divider = QtWidgets.QFrame()
        divider.setObjectName("centerSummaryDivider")
        divider.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        divider.setFixedHeight(1)
        analysis_layout.addWidget(divider)

        metrics_analysis = QtWidgets.QGridLayout()
        metrics_analysis.setHorizontalSpacing(16)
        metrics_analysis.setVerticalSpacing(10)
        self.analysis_grid = metrics_analysis
        self.summary_files = self._metric_grid(metrics_analysis, 0, 0, "ФАЙЛОВ")
        self.summary_lines = self._metric_grid(metrics_analysis, 0, 1, "СТРОК КОДА")
        self.summary_functions = self._metric_grid(metrics_analysis, 1, 0, "ФУНКЦИЙ")
        self.summary_classes = self._metric_grid(metrics_analysis, 1, 1, "КЛАССОВ")
        self.analysis_cells = [metrics_analysis.itemAt(i).layout() for i in range(4)]
        for value in (
            self.summary_files,
            self.summary_lines,
            self.summary_functions,
            self.summary_classes,
        ):
            value.setToolTip("Данные анализатора проекта · нажмите, чтобы открыть анализ")
            value.setObjectName("centerAnalysisValue")
            value.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            value.mouseReleaseEvent = self._analysis_metric_click(value.mouseReleaseEvent)
        analysis_layout.addLayout(metrics_analysis)
        summary.addWidget(self.analysis_section)
        self.analysis_section.hide()
        page.addWidget(summary_card)

        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.card_grid = grid

        task_card, task_layout = self._card("Текущая работа")
        self._card_task = task_card
        self.task_list = QtWidgets.QVBoxLayout()
        self.task_list.setSpacing(6)
        task_layout.addLayout(self.task_list)
        task_row = QtWidgets.QHBoxLayout()
        self.quick_task = QtWidgets.QLineEdit()
        self.quick_task.setPlaceholderText("Новая задача…")
        add = self.quick_task.addAction(line_icon("add"), QtWidgets.QLineEdit.ActionPosition.LeadingPosition)
        add.setToolTip("Добавить задачу (Enter)")
        add.triggered.connect(self._add_task)
        self.quick_task.returnPressed.connect(self._add_task)
        task_layout.addStretch()
        task_layout.addWidget(self.quick_task)
        self.tasks_button = QtWidgets.QPushButton("Все задачи")
        self.tasks_button.clicked.connect(lambda: self._invoke(self.on_tasks))
        task_row.addWidget(self.tasks_button)
        self.scenario_button = QtWidgets.QPushButton("Сценарий")
        self.scenario_button.clicked.connect(lambda: self._invoke(self.on_scenario))
        task_row.addWidget(self.scenario_button)
        task_row.addStretch()
        task_layout.addLayout(task_row)
        grid.addWidget(task_card, 0, 0)

        git_card, git_layout = self._card("Репозиторий")
        self._card_git = git_card
        self.git_state = self._label("", "centerValue")
        self.git_state.setWordWrap(True)
        git_layout.addWidget(self.git_state)
        self.git_changes = QtWidgets.QVBoxLayout()
        self.git_changes.setSpacing(6)
        git_layout.addLayout(self.git_changes)
        git_layout.addStretch()
        self.git_button = QtWidgets.QPushButton("Открыть Git")
        self.git_button.clicked.connect(lambda: self._invoke(self.on_git))
        git_layout.addWidget(self.git_button, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        grid.addWidget(git_card, 0, 1)

        run_card, run_layout = self._card("Запуск проекта")
        self._card_run = run_card
        self.run_profile_pill = QtWidgets.QFrame()
        self.run_profile_pill.setObjectName("centerRunProfilePill")
        self.run_profile_pill.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        pill_layout = QtWidgets.QHBoxLayout(self.run_profile_pill)
        pill_layout.setContentsMargins(10, 8, 10, 8)
        pill_layout.setSpacing(10)
        self.run_badge = QtWidgets.QLabel("F5")
        self.run_badge.setObjectName("centerRunBadge")
        pill_layout.addWidget(self.run_badge, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        run_text = QtWidgets.QVBoxLayout()
        run_text.setSpacing(2)
        self.run_profile_name = self._label("—", "centerRunProfileName")
        self.run_command_label = self._label("", "centerRunCommand")
        self.run_command_label.setWordWrap(True)
        self.run_command_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        run_text.addWidget(self.run_profile_name)
        run_text.addWidget(self.run_command_label)
        pill_layout.addLayout(run_text, 1)
        run_layout.addWidget(self.run_profile_pill)
        self.run_empty_hint = self._label("", "centerMuted")
        self.run_empty_hint.setWordWrap(True)
        run_layout.addWidget(self.run_empty_hint)
        run_row = QtWidgets.QHBoxLayout()
        run_row.setSpacing(8)
        run_button = QtWidgets.QPushButton("Запустить")
        run_button.setObjectName("primaryCenterButton")
        run_button.clicked.connect(lambda: self._invoke(self.on_run))
        run_row.addWidget(run_button)
        run_settings = QtWidgets.QPushButton("Настроить")
        run_settings.setObjectName("centerRunSecondaryButton")
        run_settings.setToolTip("Открыть редактор профилей run.json")
        run_settings.clicked.connect(lambda: self._invoke(self.on_run_settings))
        run_row.addWidget(run_settings)
        run_row.addStretch()
        run_layout.addStretch()
        run_layout.addLayout(run_row)
        grid.addWidget(run_card, 1, 0)

        tools_card, tools_layout = self._card("Инструменты разработки")
        self._card_tools = tools_card
        tools_row = QtWidgets.QHBoxLayout()
        quick_open = QtWidgets.QPushButton("Найти файл")
        quick_open.setIcon(line_icon("search"))
        quick_open.clicked.connect(lambda: self._invoke(self.on_quick_open))
        tools_row.addWidget(quick_open)
        analyzers = QtWidgets.QPushButton("Анализаторы")
        analyzers.setIcon(line_icon("sliders"))
        analyzers.clicked.connect(lambda: self._invoke(self.on_analyzers))
        tools_row.addWidget(analyzers)
        tools_layout.addLayout(tools_row)
        tools_row = QtWidgets.QHBoxLayout()
        terminal = QtWidgets.QPushButton("Терминал")
        terminal.setIcon(line_icon("terminal"))
        terminal.clicked.connect(lambda: self._invoke(self.on_terminal))
        tools_row.addWidget(terminal)
        tasks = QtWidgets.QPushButton("Задачи")
        tasks.setIcon(line_icon("checklist"))
        tasks.clicked.connect(lambda: self._invoke(self.on_tasks))
        tools_row.addWidget(tasks)
        tools_layout.addLayout(tools_row)
        self.ai_button = QtWidgets.QPushButton("ИИ-агент")
        self.ai_button.setObjectName("centerAiButton")
        self.ai_button.setIcon(line_icon("spark"))
        self.ai_button.clicked.connect(lambda: self._invoke(self.on_ai))
        self.ai_button.setVisible(False)
        tools_layout.addWidget(self.ai_button)
        grid.addWidget(tools_card, 1, 1)
        page.addLayout(grid)
        page.addStretch()
        self._relayout_cards(self.width() < 900)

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

    def _card(self, title=None):
        card = QtWidgets.QFrame()
        card.setObjectName("centerCard")
        layout = QtWidgets.QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(10)
        layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop)
        if title:
            layout.addWidget(self._label(title, "cardTitle"))
        return card, layout

    def _metric_grid(self, grid: QtWidgets.QGridLayout, row: int, col: int, title: str):
        column = QtWidgets.QVBoxLayout()
        column.setSpacing(2)
        column.setContentsMargins(0, 0, 0, 0)
        label = self._label(title, "summaryLabel")
        column.addWidget(label)
        value = self._label("—", "summaryValue")
        value.setWordWrap(False)
        value.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        value.setMinimumHeight(20)
        column.addWidget(value)
        grid.addLayout(column, row, col)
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

    def _elided_text(self, label: QtWidgets.QLabel, text: str):
        metrics = QtGui.QFontMetrics(label.font())
        width = max(label.width(), 120)
        label.setText(metrics.elidedText(text, QtCore.Qt.TextElideMode.ElideRight, width))

    def _update_project_title(self):
        if hasattr(self, "_project_name"):
            self.title.setToolTip(self._project_name)
            self.title.setText(self.title.fontMetrics().elidedText(
                self._project_name, QtCore.Qt.TextElideMode.ElideRight, max(100, self.width() // 2)
            ))

    def _apply_task_summary_label(self):
        if not self._task_summary_full:
            return
        text = self._task_summary_compact if self.width() < 980 else self._task_summary_full
        self._elided_text(self.summary_tasks, text)

    def resizeEvent(self, event: QtGui.QResizeEvent):
        super().resizeEvent(event)
        self._update_project_title()
        if self._path_full:
            self._elided_text(self.path_label, self._path_full)
        self._apply_task_summary_label()
        self._relayout_cards(self.width() < 900)

    @staticmethod
    def _invoke(callback):
        if callable(callback):
            callback()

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
        self._update_project_title()
        self._path_full = str(self.root) if self.root else "Проект не открыт"
        self._elided_text(self.path_label, self._path_full)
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
        self._task_summary_full = full_summary
        self._task_summary_compact = compact
        self._apply_task_summary_label()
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
                self.task_list.addWidget(self._label("В работе", "centerTaskSection"))
                for task in doing_tasks:
                    _add_task_row(task)
            if todo_tasks:
                if doing_tasks:
                    self.task_list.addWidget(self._label("К выполнению", "centerTaskSection"))
                for task in todo_tasks[:5]:
                    _add_task_row(task)
            if done_recent:
                self.task_list.addWidget(self._label("Выполнено", "centerTaskSection"))
                for task in done_recent:
                    _add_task_row(task)
        self._relayout_cards(self.width() < 900)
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
            self.run_empty_hint.setText("")
        else:
            self.run_empty_hint.setText(
                "Профиль F5 не настроен. Нажмите «Настроить», чтобы задать команду в run.json."
            )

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
            self.summary_git.setText("Нет репозитория")
            self.summary_changes.setText("—")
            self.git_state.setText("Git-репозиторий не найден")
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
            self.git_state.setText(f"Ветка: {branch_name} · незакоммиченных файлов: {changed}")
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
            self.git_state.setText(f"Ветка: {branch_name}\nСтатус недоступен")
            self._clear(self.git_changes)
        return True