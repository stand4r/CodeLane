"""Compact development dashboard shown when a project is open."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from PyQt6 import QtCore, QtGui, QtWidgets

from core.project_tasks import Task, TaskAnchor, TaskStore
from core.run_profiles import RunProfileError, load_profiles
from core.subprocess_utils import run_hidden
from widgets.TodoPanel import CheckCircleButton


class CenterTaskRow(QtWidgets.QFrame):
    """Compact task row for the project center «Текущая работа» card."""

    status_changed = QtCore.pyqtSignal(str, bool)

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

        title = QtWidgets.QLabel(task.title)
        title.setObjectName("centerTaskTitle")
        title.setProperty("done", "true" if task.is_done else "false")
        title.setWordWrap(True)
        font = title.font()
        font.setPointSize(10)
        if task.is_done:
            font.setStrikeOut(True)
        elif task.status == "doing":
            font.setWeight(QtGui.QFont.Weight.DemiBold)
        title.setFont(font)
        layout.addWidget(title, 1, QtCore.Qt.AlignmentFlag.AlignVCenter)

        anchor_mark = QtWidgets.QLabel(task.anchor.mark if task.has_anchor else "")
        anchor_mark.setObjectName("taskAnchorMark")
        anchor_mark.setVisible(False)
        layout.addWidget(anchor_mark)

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


def _plural_changed_files(count: int) -> str:
    n = abs(int(count))
    if n % 100 in (11, 12, 13, 14):
        return "изменённых файлов"
    if n % 10 == 1:
        return "изменённый файл"
    if n % 10 in (2, 3, 4):
        return "изменённых файла"
    return "изменённых файлов"


class CenterGitChangeRow(QtWidgets.QFrame):
    """One line from ``git status --porcelain`` in the repository card."""

    def __init__(self, porcelain_line: str, parent=None):
        super().__init__(parent)
        self.setObjectName("centerGitChangeRow")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        path = _git_path_from_porcelain(porcelain_line)
        badge_text, badge_name = _git_status_badge(porcelain_line[:2])

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(8, 5, 8, 5)
        layout.setSpacing(8)

        badge = QtWidgets.QLabel(badge_text)
        badge.setObjectName(badge_name)
        layout.addWidget(badge, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

        name = QtWidgets.QLabel(Path(path).name or path)
        name.setObjectName("centerGitFileName")
        name.setToolTip(path)
        name.setWordWrap(False)
        layout.addWidget(name, 1, QtCore.Qt.AlignmentFlag.AlignVCenter)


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
        self.on_git = None
        self.on_ai = None
        self.on_quick_open = None
        self.on_terminal = None
        self.on_analyzers = None
        self.on_run_settings = None
        self.analysis_snapshot = None
        self._build_ui()

    def _build_ui(self):
        self.setObjectName("projectCenter")
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QtWidgets.QScrollArea()
        scroll.setObjectName("projectCenterScroll")
        scroll.viewport().setObjectName("projectCenterViewport")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QtWidgets.QWidget()
        body.setObjectName("projectCenter")
        scroll.setWidget(body)
        page = QtWidgets.QVBoxLayout(body)
        page.setContentsMargins(20, 18, 20, 20)
        page.setSpacing(10)

        header = QtWidgets.QHBoxLayout()
        header.setSpacing(12)
        self.title = self._label("Центр проекта", "centerTitle")
        header.addWidget(self.title)
        self.path_label = self._label("", "centerMuted")
        self.path_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        header.addWidget(self.path_label, 1)
        refresh = QtWidgets.QPushButton("Обновить")
        refresh.clicked.connect(self.refresh)
        header.addWidget(refresh)
        page.addLayout(header)

        summary_card, summary = self._card()
        metrics_primary = QtWidgets.QHBoxLayout()
        metrics_primary.setSpacing(12)
        self.summary_tasks = self._metric(metrics_primary, "ЗАДАЧИ")
        self.summary_git = self._metric(metrics_primary, "GIT")
        self.summary_changes = self._metric(metrics_primary, "ИЗМЕНЕНИЯ")
        summary.addLayout(metrics_primary)

        metrics_analysis = QtWidgets.QHBoxLayout()
        metrics_analysis.setSpacing(12)
        self.summary_files = self._metric(metrics_analysis, "ФАЙЛОВ")
        self.summary_lines = self._metric(metrics_analysis, "СТРОК КОДА")
        self.summary_functions = self._metric(metrics_analysis, "ФУНКЦИЙ")
        self.summary_classes = self._metric(metrics_analysis, "КЛАССОВ")
        for value in (
            self.summary_files,
            self.summary_lines,
            self.summary_functions,
            self.summary_classes,
        ):
            value.setToolTip("Данные анализатора проекта")
        analysis_hint = self._label("Анализ проекта", "centerMuted")
        analysis_hint.setToolTip("Файлы исходников, объём и структура по результатам анализатора")
        summary.addWidget(analysis_hint)
        summary.addLayout(metrics_analysis)
        page.addWidget(summary_card)

        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.card_grid = grid

        task_card, task_layout = self._card("Текущая работа")
        self.task_list = QtWidgets.QVBoxLayout()
        self.task_list.setSpacing(6)
        task_layout.addLayout(self.task_list)
        task_row = QtWidgets.QHBoxLayout()
        self.quick_task = QtWidgets.QLineEdit()
        self.quick_task.setPlaceholderText("Добавить задачу — Enter")
        self.quick_task.returnPressed.connect(self._add_task)
        task_row.addWidget(self.quick_task, 1)
        self.tasks_button = QtWidgets.QPushButton("Все задачи")
        self.tasks_button.clicked.connect(lambda: self._invoke(self.on_tasks))
        task_row.addWidget(self.tasks_button)
        task_layout.addLayout(task_row)
        grid.addWidget(task_card, 0, 0)

        git_card, git_layout = self._card("Репозиторий")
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
        run_layout.addLayout(run_row)
        grid.addWidget(run_card, 1, 0)

        tools_card, tools_layout = self._card("Инструменты разработки")
        tools_row = QtWidgets.QHBoxLayout()
        quick_open = QtWidgets.QPushButton("Найти файл")
        quick_open.clicked.connect(lambda: self._invoke(self.on_quick_open))
        tools_row.addWidget(quick_open)
        analyzers = QtWidgets.QPushButton("Анализаторы")
        analyzers.clicked.connect(lambda: self._invoke(self.on_analyzers))
        tools_row.addWidget(analyzers)
        tools_layout.addLayout(tools_row)
        tools_row = QtWidgets.QHBoxLayout()
        terminal = QtWidgets.QPushButton("Терминал")
        terminal.clicked.connect(lambda: self._invoke(self.on_terminal))
        tools_row.addWidget(terminal)
        tasks = QtWidgets.QPushButton("Задачи")
        tasks.clicked.connect(lambda: self._invoke(self.on_tasks))
        tools_row.addWidget(tasks)
        tools_layout.addLayout(tools_row)
        self.ai_button = QtWidgets.QPushButton("ИИ-агент")
        self.ai_button.clicked.connect(lambda: self._invoke(self.on_ai))
        tools_layout.addWidget(self.ai_button)
        self.ai_button.setVisible(False)
        grid.addWidget(tools_card, 1, 1)
        page.addLayout(grid)
        page.addStretch()

    @staticmethod
    def _label(text, name):
        label = QtWidgets.QLabel(text)
        label.setObjectName(name)
        return label

    def _card(self, title=None):
        card = QtWidgets.QFrame()
        card.setObjectName("centerCard")
        layout = QtWidgets.QVBoxLayout(card)
        layout.setContentsMargins(13, 11, 13, 12)
        layout.setSpacing(8)
        if title:
            layout.addWidget(self._label(title, "cardTitle"))
        return card, layout

    def _metric(self, row, title):
        column = QtWidgets.QVBoxLayout()
        column.setSpacing(2)
        column.addWidget(self._label(title, "summaryLabel"))
        value = self._label("—", "summaryValue")
        value.setWordWrap(True)
        column.addWidget(value)
        row.addLayout(column, 1)
        return value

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

    def showEvent(self, event):
        super().showEvent(event)
        if self.root and time.monotonic() - self._last_refresh > 1:
            QtCore.QTimer.singleShot(0, self.refresh)

    def set_project(self, root, name=None, ai_enabled=False, launch_command=""):
        self.root = Path(root).resolve() if root else None
        self.title.setText(name or (self.root.name if self.root else "Центр проекта"))
        self.path_label.setText(str(self.root) if self.root else "Проект не открыт")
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
        summary = _format_task_summary(len(todo_tasks), len(doing_tasks), done_count)
        self.summary_tasks.setText(summary)
        self.summary_tasks.setToolTip(
            f"К выполнению: {len(todo_tasks)}, в работе: {len(doing_tasks)}, "
            f"завершено: {done_count}"
        )
        self._refresh_analysis_summary()
        self._clear(self.task_list)

        def _add_task_row(task: Task):
            row = CenterTaskRow(task, self)
            row.status_changed.connect(self._set_task_done)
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
        if snapshot and snapshot.get("pending"):
            for label in placeholders:
                label.setText("…")
            return
        if not snapshot:
            for label in placeholders:
                label.setText("—")
            return
        self.summary_files.setText(str(snapshot.get("files", "—")))
        self.summary_lines.setText(str(snapshot.get("lines", "—")))
        self.summary_functions.setText(str(snapshot.get("functions", "—")))
        self.summary_classes.setText(str(snapshot.get("classes", "—")))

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
                    self.git_changes.addWidget(CenterGitChangeRow(line, self))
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
