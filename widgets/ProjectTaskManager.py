"""Process and thread usage for launches belonging to the active project."""
from ui.designer import designer_form
import os
import time

import psutil
from PyQt6 import QtCore, QtWidgets

from services.background import run_async


def collect_snapshot(roots, previous):
    """Sample CPU/RAM per process and thread (runs on a Python worker thread)."""
    now = time.monotonic()
    rows, samples, processes = [], {}, {}
    for pid in (roots if roots is not None else psutil.pids()):
        try:
            root = psutil.Process(pid)
            processes[pid] = root
            if roots is not None:
                for child in root.children(recursive=True):
                    processes[child.pid] = child
        except (psutil.Error, OSError):
            continue
    cores = psutil.cpu_count() or 1

    def usage(key, seconds):
        samples[key] = (now, seconds)
        before = previous.get(key)
        if before is None or now <= before[0]:
            return None
        return max(0.0, (seconds - before[1]) / (now - before[0]) * 100 / cores)

    for pid, process in processes.items():
        try:
            with process.oneshot():
                born = process.create_time()
                key = (pid, born)
                cpu = process.cpu_times()
                row = dict(key=key, pid=pid, parent=process.ppid(), name=process.name(),
                           status=process.status(), memory=process.memory_info().rss,
                           cpu=usage(key, cpu.user + cpu.system), threads=[])
            for thread in process.threads():
                row["threads"].append((thread.id, usage(
                    (pid, born, thread.id), thread.user_time + thread.system_time)))
            rows.append(row)
        except (psutil.Error, OSError):
            continue
    return rows, samples


@designer_form
class ProjectTaskManager(QtWidgets.QWidget):
    def __init__(self, terminal, parent=None):
        super().__init__(parent)
        self.setObjectName("projectTaskManager")
        self.terminal = terminal
        self.worker = None
        self.previous = {}
        self.session = None
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(6)
        self.summary = QtWidgets.QLabel()
        self.summary.setObjectName("taskManagerSummary")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.scope = QtWidgets.QComboBox()
        self.scope.addItems(["Все процессы системы", "Kvelyra и процессы проекта"])
        self.scope.currentIndexChanged.connect(self.refresh)
        layout.addWidget(self.scope)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setObjectName("taskManagerTree")
        header = self.tree.header()
        if header is not None:
            header.setObjectName("taskManagerHeader")
        self.tree.setHeaderLabels(["Процесс / поток", "PID / TID", "CPU", "RAM", "Потоки", "Состояние"])
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(16)
        self.tree.setColumnWidth(0, 270)
        self.tree.setToolTip("CPU — доля общей мощности компьютера. RAM — рабочая память процесса. "
                             "Потоки используют общую память процесса.")
        layout.addWidget(self.tree)
        self.tree.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._process_menu)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self.refresh)

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()
        self.refresh()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def refresh(self):
        session = self.terminal._session_key
        if session != self.session:
            self.session = session
            self.previous = {}
            self.tree.clear()
        if self.worker is not None:
            return
        roots = None
        if self.scope.currentIndex() == 1:
            roots = [os.getpid()]
            for tab in self.terminal.tabs.values():
                for process in (tab.process, getattr(tab, "_run_process", None)):
                    if process is not None and process.state() != QtCore.QProcess.ProcessState.NotRunning:
                        pid = int(process.processId())
                        if pid:
                            roots.append(pid)
        self.summary.setText("Все процессы системы" if roots is None else "Kvelyra и процессы проекта")
        # The snapshot is sampled on the shared Python pool, never on a Qt thread.
        previous = self.previous
        self.worker = run_async(
            lambda: collect_snapshot(roots, previous),
            parent=None,
            on_done=lambda result, sess=session, scope=self.scope.currentIndex():
                self._snapshot_ready(result, sess, scope),
            on_error=lambda _message: self.query_finished())

    def _snapshot_ready(self, result, session, scope):
        self.query_finished()
        if session != self.terminal._session_key or scope != self.scope.currentIndex():
            self.refresh()
            return
        self.accept_snapshot(result)

    def query_finished(self):
        self.worker = None

    @staticmethod
    def cpu_text(value):
        return "…" if value is None else f"{value:.1f}%"

    def accept_snapshot(self, result):
        rows, self.previous = result
        expanded = set()
        selected = self.tree.currentItem()
        selected_key = selected.data(0, QtCore.Qt.ItemDataRole.UserRole) if selected else None
        iterator = QtWidgets.QTreeWidgetItemIterator(self.tree)
        while iterator.value():
            item = iterator.value()
            if item.isExpanded():
                expanded.add(item.data(0, QtCore.Qt.ItemDataRole.UserRole))
            iterator += 1
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        items = {}
        for row in rows:
            item = QtWidgets.QTreeWidgetItem([
                row["name"], str(row["pid"]), self.cpu_text(row["cpu"]),
                f'{row["memory"] / 1048576:.1f} МБ', str(len(row["threads"])), row["status"]])
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, row["key"])
            items[row["pid"]] = item
        for row in rows:
            item = items[row["pid"]]
            parent = items.get(row["parent"])
            if parent is not None and parent is not item:
                parent.addChild(item)
            else:
                self.tree.addTopLevelItem(item)
            for tid, cpu in row["threads"]:
                thread = QtWidgets.QTreeWidgetItem(
                    [f"Поток {tid}", str(tid), self.cpu_text(cpu), "Общая", "", ""])
                key = (*row["key"], tid)
                thread.setData(0, QtCore.Qt.ItemDataRole.UserRole, key)
                item.addChild(thread)
                if key == selected_key:
                    self.tree.setCurrentItem(thread)
            item.setExpanded(row["key"] in expanded)
            if row["key"] == selected_key:
                self.tree.setCurrentItem(item)
        self.tree.setUpdatesEnabled(True)
        memory = sum(row["memory"] for row in rows) / 1048576
        self.summary.setText(f"{len(rows)} процессов · {sum(len(r['threads']) for r in rows)} потоков · "
                             f"RAM {memory:.1f} МБ" + (f" · {self.session}" if self.session else ""))

    def _process_menu(self, point):
        item = self.tree.itemAt(point)
        if item is None:
            return
        key = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if not isinstance(key, tuple) or len(key) != 2 or key[0] == os.getpid():
            return
        menu = QtWidgets.QMenu(self)
        actions = {"Завершить": "terminate", "Завершить принудительно": "kill",
                   "Приостановить": "suspend", "Возобновить": "resume"}
        for label, action in actions.items():
            entry = menu.addAction(label)
            entry.setData(action)
        selected = menu.exec(self.tree.viewport().mapToGlobal(point))
        if selected is None:
            return
        action = selected.data()
        if action not in actions.values():
            return
        from core.system_monitor import MonitorError, control_process
        try:
            control_process(key[0], key[1], action)
        except MonitorError as exc:
            QtWidgets.QMessageBox.warning(self, "Диспетчер задач", str(exc))
        self.refresh()
