"""Live process tree for project launches and the local system."""
import os
import time

import psutil
from PyQt6 import QtCore, QtWidgets, sip

from design.icons import line_icon, set_line_icon
from services.background import run_async
from ui.designer import designer_form
from widgets.FocusWorkbench import tool


def collect_snapshot(roots, previous, expanded=frozenset()):
    """Collect counters off the GUI thread. Read thread times only on demand."""
    if roots is None:
        processes = psutil.process_iter()
    else:
        found = {}
        for pid in roots:
            if pid in found:
                continue
            try:
                root = found[pid] = psutil.Process(pid)
                found.update((child.pid, child) for child in root.children(recursive=True))
            except (psutil.Error, OSError):
                continue
        processes = found.values()

    cores = psutil.cpu_count() or 1
    rows, samples = [], {}

    def usage(key, seconds):
        now = time.monotonic()
        samples[key] = (now, seconds)
        before = previous.get(key)
        if before is None or now <= before[0] or seconds < before[1]:
            return None
        return min(100.0, (seconds - before[1]) / (now - before[0]) * 100 / cores)

    for process in processes:
        if process.pid == 0:  # Idle time is not CPU load.
            continue
        try:
            with process.oneshot():
                key = (process.pid, process.create_time())
                cpu = process.cpu_times()
                row = dict(key=key, pid=process.pid, parent=process.ppid(), name=process.name(),
                           memory=process.memory_info().rss, count=process.num_threads(),
                           cpu=usage(key, cpu.user + cpu.system), threads=None)
                try:
                    row["status"] = process.status()
                except psutil.AccessDenied:
                    row["status"] = "—"
        except (psutil.Error, OSError):
            continue
        if key in expanded:
            try:
                row["threads"] = [
                    (t.id, usage((*key, t.id), t.user_time + t.system_time))
                    for t in process.threads()]
            except (psutil.Error, OSError):
                row["threads"] = []
        rows.append(row)
    return rows, samples


class _Item(QtWidgets.QTreeWidgetItem):
    def __init__(self, key):
        super().__init__()
        self.key = key
        self.thread_owner = None
        self.setData(0, QtCore.Qt.ItemDataRole.UserRole, key)
        for column in (1, 2, 3, 4):
            self.setTextAlignment(column, QtCore.Qt.AlignmentFlag.AlignRight |
                                  QtCore.Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other):
        column = self.treeWidget().sortColumn()
        return self.values[column] < other.values[column]

    def update_values(self, name, pid=0, cpu=None, memory=0, count=0, status=""):
        self.values = (name.casefold(), pid, -1 if cpu is None else cpu, memory, count, status)
        texts = (name, str(pid or ""), ("—" if cpu is None else f"{cpu:.1f}%") if pid else "",
                 f"{memory / 1048576:.1f} МБ" if memory else "", str(count or ""), status)
        for column, value in enumerate(texts):
            if self.text(column) != value:
                self.setText(column, value)


@designer_form
class ProjectTaskManager(QtWidgets.QWidget):
    def __init__(self, terminal, parent=None):
        super().__init__(parent)
        self.setObjectName("projectTaskManager")
        self.terminal = terminal
        self.worker = self.session = None
        self.previous = {}
        self._items = {}
        self._pending = False
        self._filter_expanded = set()
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)
        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(8)
        self.scope = QtWidgets.QComboBox()
        self.scope.setObjectName("taskManagerScope")
        self.scope.addItems(["Все процессы", "Проект и Kvelyra"])
        self.scope.setCurrentIndex(1)
        bar.addWidget(self.scope)
        self.search = QtWidgets.QLineEdit()
        self.search.setObjectName("taskManagerFilter")
        self.search.setPlaceholderText("Имя или PID")
        self.search.addAction(line_icon("search"), QtWidgets.QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(260)
        self.search.textChanged.connect(self._filter)
        bar.addWidget(self.search, 1)
        self.summary = QtWidgets.QLabel()
        self.summary.setObjectName("taskManagerSummary")
        self.summary.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        self.summary.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        bar.addWidget(self.summary, 2)
        self.pause = tool(self, "pause", "Приостановить обновление", self._toggle_pause)
        self.pause.setCheckable(True)
        bar.addWidget(self.pause)
        bar.addWidget(tool(self, "reload", "Обновить", self.refresh))
        layout.addLayout(bar)

        self.tree = QtWidgets.QTreeWidget()
        self.tree.setObjectName("taskManagerTree")
        self.tree.setHeaderLabels(["Процесс / поток", "PID / TID", "CPU", "RAM", "Потоки", "Состояние"])
        header = self.tree.header()
        header.setObjectName("taskManagerHeader")
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setMinimumSectionSize(64)
        unit = self.fontMetrics().horizontalAdvance("0")
        for col, width in enumerate((12, 10, 15, 11, 16), 1):
            self.tree.setColumnWidth(col, max(8, unit) * width)
            if col < 5:
                self.tree.headerItem().setTextAlignment(col, QtCore.Qt.AlignmentFlag.AlignRight |
                                                         QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(16)
        self.tree.setSortingEnabled(True)
        self.tree.sortItems(0, QtCore.Qt.SortOrder.AscendingOrder)
        self.tree.setToolTip("CPU — доля общей мощности компьютера. RAM — рабочая память процесса. "
                             "Действия с процессом доступны по правой кнопке мыши.")
        layout.addWidget(self.tree, 1)
        self.tree.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._process_menu)
        self.tree.itemExpanded.connect(self._expanded)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self._tick)
        self.scope.currentIndexChanged.connect(self.refresh)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Keep the process name, PID, CPU and memory usable in narrow splits.
        width = event.size().width()
        unit = max(8, self.fontMetrics().horizontalAdvance("0"))
        self.tree.setColumnHidden(5, width < 87 * unit)
        self.tree.setColumnHidden(4, width < 71 * unit)

    def _tick(self):
        if self.worker is None:
            self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        if not self.pause.isChecked():
            self.timer.start()
            self.refresh()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def _toggle_pause(self, paused):
        set_line_icon(self.pause, "play" if paused else "pause")
        label = "Возобновить обновление" if paused else "Приостановить обновление"
        self.pause.setToolTip(label)
        self.pause.setAccessibleName(label)
        if paused:
            self.timer.stop()
            self._pending = False
        else:
            self.timer.start()
            self.refresh()

    def _expanded(self, item):
        if item.thread_owner and self.tree.updatesEnabled():
            self.refresh()

    def _roots(self):
        if self.scope.currentIndex() == 0:
            return None
        roots = [os.getpid()]
        for tab in self.terminal.tabs.values():
            for process in (getattr(tab, "process", None), getattr(tab, "_run_process", None)):
                if process is not None and not sip.isdeleted(process) and process.processId():
                    roots.append(int(process.processId()))
        return roots

    def refresh(self):
        if not self.isVisible():
            return
        session = (self.terminal._session_key, self.scope.currentIndex())
        if session != self.session:
            self.session = session
            self.previous = {}
            self._items.clear()
            self._filter_expanded.clear()
            self.tree.clear()
            self.summary.setText("Сбор данных…")
        if self.worker is not None:
            self._pending = True
            return
        roots, previous = self._roots(), self.previous
        expanded = {item.thread_owner for item in self._items.values()
                    if item.thread_owner and item.isExpanded() and not item.isHidden()
                    and (item.parent() is None or item.parent().isExpanded())}
        self.worker = run_async(
            lambda: collect_snapshot(roots, previous, expanded),
            on_done=lambda result: self._snapshot_ready(session, result),
            on_error=lambda message: self._snapshot_ready(session, None, message))

    def _snapshot_ready(self, session, result, error=""):
        if sip.isdeleted(self):
            return
        self.worker = None
        pending, self._pending = self._pending, False
        if not self.isVisible():
            return
        if session != (self.terminal._session_key, self.scope.currentIndex()):
            self.refresh()
            return
        if result is None:
            self.summary.setText("Не удалось обновить процессы")
            self.summary.setToolTip(error)
        else:
            self.accept_snapshot(result)
        if pending:
            self.refresh()

    def _put(self, key, parent, *values):
        item = self._items.get(key)
        new = item is None
        if new:
            item = self._items[key] = _Item(key)
        item.update_values(*values)
        if new or item.parent() is not parent:
            if not new:
                self._detach(item)
            (parent or self.tree.invisibleRootItem()).addChild(item)
        return item

    def _detach(self, item):
        parent = item.parent() or self.tree.invisibleRootItem()
        parent.takeChild(parent.indexOfChild(item))

    def accept_snapshot(self, result):
        rows, self.previous = result
        by_pid = {row["pid"]: row for row in rows}
        parents = {r["parent"] for r in rows if r["parent"] in by_pid
                   and by_pid[r["parent"]]["key"][1] <= r["key"][1]}
        live = set()
        states = {"running": "Активен", "sleeping": "Ожидание", "stopped": "Остановлен",
                  "idle": "Простой", "zombie": "Завершён", "disk-sleep": "Ввод-вывод"}

        def insert(row):
            key = row["key"]
            if key in live:
                return self._items.get(key)
            live.add(key)
            parent = by_pid.get(row["parent"])
            owner = insert(parent) if parent and parent["key"][1] <= key[1] else None
            existing = self._items.get(key)
            was_leaf = existing is None or existing.thread_owner is not None
            item = self._put(key, owner, row["name"], row["pid"], row["cpu"], row["memory"],
                             row["count"], states.get(row["status"], row["status"]))
            # Leaves open directly into threads. For parents, keep those separate
            # so project subprocesses remain visible without enumerating threads.
            group = item
            if row["pid"] in parents:
                item.thread_owner = None
                if was_leaf and self.scope.currentIndex() == 1:
                    item.setExpanded(True)
                group_key = (*key, "threads")
                live.add(group_key)
                group = self._put(group_key, item, f"Потоки · {row['count']}")
            group.thread_owner = key
            group.setChildIndicatorPolicy(QtWidgets.QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            if group.isExpanded() and item.isExpanded() and row["threads"] is not None:
                if not row["threads"]:
                    unavailable = (*key, "unavailable")
                    live.add(unavailable)
                    self._put(unavailable, group, "Потоки недоступны")
                for tid, cpu in row["threads"]:
                    thread_key = (*key, tid)
                    live.add(thread_key)
                    self._put(thread_key, group, f"Поток {tid}", tid, cpu)
            return item

        self.tree.setUpdatesEnabled(False)
        try:
            for row in rows:
                insert(row)
            # Keep obsolete parents alive until all their children are detached.
            removed = [self._items.pop(key) for key in self._items.keys() - live]
            for item in removed:
                self._filter_expanded.discard(item.key)
                self._detach(item)
            if self.search.text():
                self._filter()
        finally:
            self.tree.setUpdatesEnabled(True)
        cpu = [r["cpu"] for r in rows if r["cpu"] is not None]
        load = f"{sum(cpu):.1f}%" if cpu else "—"
        memory = sum(r["memory"] for r in rows) / 1048576
        self.summary.setText(f"Процессы  {len(rows)}    ·    CPU  {load}    ·    RAM  {memory:.1f} МБ")
        self.summary.setToolTip(f"{self.summary.text()}\nВсего потоков — {sum(r['count'] for r in rows)}. "
                                "Показатели по всем процессам выбранной области.")

    def _filter(self):
        query = self.search.text().strip().casefold()
        matches, parents = set(), set()
        if query:
            for key, item in self._items.items():
                if len(key) != 2 or (query not in item.values[0] and query not in str(key[0])):
                    continue
                matches.add(key)
                owner = item.parent()
                while owner is not None:
                    parents.add(owner.key)
                    owner = owner.parent()
        for key, item in self._items.items():
            if len(key) != 2:
                continue
            item.setHidden(bool(query) and key not in matches and key not in parents)
            if key in parents and not item.isExpanded():
                self._filter_expanded.add(key)
                item.setExpanded(True)
            elif key not in parents and key in self._filter_expanded:
                item.setExpanded(False)
                self._filter_expanded.remove(key)

    def _process_menu(self, point):
        item = self.tree.itemAt(point)
        if item is None:
            return
        key = item.key
        if len(key) != 2 or key[0] == os.getpid():
            return
        name = item.text(0)
        menu = QtWidgets.QMenu(self)
        actions = {"Завершить": "terminate", "Завершить принудительно": "kill",
                   "Приостановить": "suspend", "Возобновить": "resume"}
        for label, action in actions.items():
            entry = menu.addAction(label)
            entry.setData(action)
        selected = menu.exec(self.tree.viewport().mapToGlobal(point))
        menu.deleteLater()
        if selected is None:
            return
        action = selected.data()
        if action not in actions.values():
            return
        if action in ("terminate", "kill"):
            answer = QtWidgets.QMessageBox.question(
                self, "Диспетчер задач", f"{selected.text()} процесс {name} (PID {key[0]})?",
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.No)
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                return
        from core.system_monitor import MonitorError, control_process
        try:
            control_process(key[0], key[1], action)
        except MonitorError as exc:
            QtWidgets.QMessageBox.warning(self, "Диспетчер задач", str(exc))
        self.refresh()
