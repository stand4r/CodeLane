"""Compact development dashboard shown when a project is open."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from PyQt6 import QtCore, QtWidgets

from core.project_tasks import TaskStore
from core.subprocess_utils import run_hidden


class ProjectCenter(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty("pyscribeSpecial", "projectCenter")
        self.root: Path | None = None
        self._last_refresh = 0.0
        self.on_run = None
        self.on_tasks = None
        self.on_tasks_refresh = None
        self.on_git = None
        self.on_ai = None
        self.on_quick_open = None
        self.on_terminal = None
        self.on_explorer = None
        self.on_problems = None
        self.on_run_settings = None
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

        summary_card, summary = self._card("Краткая сводка")
        metrics = QtWidgets.QHBoxLayout()
        metrics.setSpacing(12)
        self.summary_tasks = self._metric(metrics, "ЗАДАЧИ")
        self.summary_git = self._metric(metrics, "GIT")
        self.summary_changes = self._metric(metrics, "ИЗМЕНЕНИЯ")
        self.summary_next = self._metric(metrics, "СЛЕДУЮЩИЙ ШАГ")
        summary.addLayout(metrics)
        page.addWidget(summary_card)

        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.card_grid = grid

        task_card, task_layout = self._card("Текущая работа")
        self.task_list = QtWidgets.QVBoxLayout()
        self.task_list.setSpacing(5)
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
        self.git_changes.setSpacing(4)
        git_layout.addLayout(self.git_changes)
        git_layout.addStretch()
        self.git_button = QtWidgets.QPushButton("Открыть Git")
        self.git_button.clicked.connect(lambda: self._invoke(self.on_git))
        git_layout.addWidget(self.git_button, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        grid.addWidget(git_card, 0, 1)

        run_card, run_layout = self._card("Запуск проекта")
        self.launch_hint = self._label("", "centerMuted")
        self.launch_hint.setWordWrap(True)
        run_layout.addWidget(self.launch_hint)
        run_layout.addStretch()
        run_row = QtWidgets.QHBoxLayout()
        run_button = QtWidgets.QPushButton("Запустить")
        run_button.setObjectName("primaryCenterButton")
        run_button.clicked.connect(lambda: self._invoke(self.on_run))
        run_row.addWidget(run_button)
        run_settings = QtWidgets.QPushButton("Настроить запуск")
        run_settings.clicked.connect(lambda: self._invoke(self.on_run_settings))
        run_row.addWidget(run_settings)
        run_layout.addLayout(run_row)
        grid.addWidget(run_card, 1, 0)

        tools_card, tools_layout = self._card("Инструменты разработки")
        tools_row = QtWidgets.QHBoxLayout()
        quick_open = QtWidgets.QPushButton("Найти файл")
        quick_open.clicked.connect(lambda: self._invoke(self.on_quick_open))
        tools_row.addWidget(quick_open)
        explorer = QtWidgets.QPushButton("Проводник")
        explorer.clicked.connect(lambda: self._invoke(self.on_explorer))
        tools_row.addWidget(explorer)
        tools_layout.addLayout(tools_row)
        tools_row = QtWidgets.QHBoxLayout()
        terminal = QtWidgets.QPushButton("Терминал")
        terminal.clicked.connect(lambda: self._invoke(self.on_terminal))
        tools_row.addWidget(terminal)
        problems = QtWidgets.QPushButton("Проблемы")
        problems.clicked.connect(lambda: self._invoke(self.on_problems))
        tools_row.addWidget(problems)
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

    def _card(self, title):
        card = QtWidgets.QFrame()
        card.setObjectName("centerCard")
        layout = QtWidgets.QVBoxLayout(card)
        layout.setContentsMargins(13, 11, 13, 12)
        layout.setSpacing(8)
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
        self.launch_hint.setText(f"Команда: {launch_command}" if launch_command else "Команда запуска не настроена")
        self.refresh()

    def _add_task(self):
        title = self.quick_task.text().strip()
        if not title or not self.root:
            return
        store = TaskStore(str(self.root))
        store.add(title)
        if store.error:
            self.quick_task.setToolTip(store.error)
            return
        self.quick_task.clear()
        self.refresh()
        self._invoke(self.on_tasks_refresh)

    def _complete_task(self, task_id):
        if not self.root:
            return
        store = TaskStore(str(self.root))
        store.set_status(task_id, "done")
        if not store.error:
            self.refresh()
            self._invoke(self.on_tasks_refresh)

    def refresh(self):
        if not self.root:
            return
        store = TaskStore(str(self.root))
        active = [task for task in store.tasks if task.status != "done"]
        doing = [task for task in active if task.status == "doing"]
        self.summary_tasks.setText(f"{len(doing)} в работе · {len(active)} осталось")
        self.summary_next.setText(active[0].title if active else "Нет открытых задач")
        self._clear(self.task_list)
        for task in active[:4]:
            checkbox = QtWidgets.QCheckBox(task.title)
            checkbox.setToolTip("Отметить задачу выполненной")
            checkbox.toggled.connect(lambda checked, task_id=task.id: self._complete_task(task_id) if checked else None)
            self.task_list.addWidget(checkbox)
        if not active:
            self.task_list.addWidget(self._label(store.error or "Добавьте ближайшую задачу.", "centerMuted"))
        self._refresh_git()
        self._last_refresh = time.monotonic()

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
            changed = len(status.stdout.splitlines())
            self.summary_git.setText(branch_name)
            self.summary_changes.setText(str(changed))
            self.git_state.setText(f"Ветка: {branch_name} · незакоммиченных файлов: {changed}")
            self._clear(self.git_changes)
            for line in status.stdout.splitlines()[:3]:
                label = self._label(f"{line[:2].strip() or '?'}  {line[3:]}", "centerMuted")
                label.setWordWrap(True)
                self.git_changes.addWidget(label)
            if not changed:
                self.git_changes.addWidget(self._label("Рабочая копия чистая.", "centerMuted"))
        else:
            self.summary_git.setText(branch_name)
            self.summary_changes.setText("—")
            self.git_state.setText(f"Ветка: {branch_name}\nСтатус недоступен")
            self._clear(self.git_changes)
        return True
