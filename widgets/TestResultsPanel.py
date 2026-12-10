"""Run pytest in the project's interpreter and display machine-readable results."""
from ui.designer import designer_form

import json
import time
from pathlib import Path

from PyQt6 import QtCore, QtWidgets

from core.project_state import project_state_file
from widgets.LoadingSpinner import MiniSpinner



_PYTEST_DRIVER = """
import json
import sys
import pytest

class Reports:
    def write(self, report, collection=False):
        if collection and not report.failed:
            return
        if not collection and report.when != "call" and report.passed:
            return
        location = getattr(report, "location", None)
        crash = getattr(report.longrepr, "reprcrash", None)
        path = crash.path if crash else (location[0] if location else report.nodeid.split("::", 1)[0])
        line = crash.lineno if crash else ((location[1] or 0) + 1 if location else 1)
        result = {
            "id": report.nodeid,
            "outcome": report.outcome,
            "path": str(path),
            "line": line,
            "detail": report.longreprtext if not report.passed else "",
            "collection": collection,
        }
        with open(sys.argv[1], "a", encoding="utf-8") as stream:
            stream.write(json.dumps(result) + "\\n")

    def pytest_runtest_logreport(self, report):
        self.write(report)

    def pytest_collectreport(self, report):
        self.write(report, collection=True)

raise SystemExit(pytest.main(["-q", *sys.argv[2:]], plugins=[Reports()]))
"""


def normalize_nodeids(value) -> list:
    """Привести аргумент запуска к списку уникальных node id, сохранив порядок."""
    if not value:
        return []
    if isinstance(value, str):
        candidates = [value]
    else:
        candidates = [str(item) for item in value]
    ordered = []
    for item in candidates:
        nodeid = item.strip()
        if nodeid and nodeid not in ordered:
            ordered.append(nodeid)
    return ordered


@designer_form
class TestResultsPanel(QtWidgets.QWidget):
    run_finished = QtCore.pyqtSignal(int)

    def __init__(self, root, executable, navigate, parent=None):
        super().__init__(parent)
        self.setProperty("pyscribeSpecial", "testResults")
        self.root = Path(root).resolve()
        self.executable = executable
        self.navigate = navigate
        self.current_file = None
        self._report = None
        self._cancelled = False
        self._startup_retries = 0
        self.exit_code = None
        self.nodeid = None
        self.nodeids = []
        self.results = []
        self.last_run_path = project_state_file(self.root, "last_test_run.json")
        self.last_run = self._load_last_run()
        layout = QtWidgets.QVBoxLayout(self)
        toolbar = QtWidgets.QHBoxLayout()
        layout.addLayout(toolbar)
        self.run_button = QtWidgets.QPushButton("Запустить все", self)
        self.run_file_button = QtWidgets.QPushButton("Текущий файл", self)
        self.rerun_button = QtWidgets.QPushButton("Повторить выбранный", self)
        self.rerun_failed_button = QtWidgets.QPushButton("Только упавшие", self)
        self.rerun_failed_button.setToolTip(
            "Перезапустить только тесты, которые упали в последнем прогоне"
        )
        self.open_button = QtWidgets.QPushButton("Открыть строку", self)
        self.stop_button = QtWidgets.QPushButton("Остановить", self)
        self.failures_only = QtWidgets.QCheckBox("Только ошибки", self)
        self.status = QtWidgets.QLabel(self)
        self._run_spinner = MiniSpinner(self)
        self._run_spinner.hide()
        self._spinner_delay = QtCore.QTimer(self)
        self._spinner_delay.setSingleShot(True)
        self._spinner_delay.timeout.connect(self._run_spinner.start)
        for widget in (self.run_button, self.run_file_button, self.rerun_button,
                       self.rerun_failed_button, self.open_button, self.stop_button,
                       self.failures_only, self._run_spinner, self.status):
            toolbar.addWidget(widget)
        toolbar.addStretch()
        self.tree = QtWidgets.QTreeWidget(self)
        self.tree.setHeaderLabels(["Тест", "Результат"])
        self.tree.setRootIsDecorated(False)
        self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.tree, 2)
        self.output = QtWidgets.QPlainTextEdit(self)
        self.output.setReadOnly(True)
        self.output.setMaximumBlockCount(2000)
        layout.addWidget(self.output, 1)
        self.process = QtCore.QProcess(self)
        self.process.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)
        self.run_button.clicked.connect(lambda: self.start())
        self.run_file_button.clicked.connect(self._run_file)
        self.rerun_button.clicked.connect(self._rerun)
        self.rerun_failed_button.clicked.connect(self.rerun_failed)
        self.open_button.clicked.connect(self._open)
        self.stop_button.clicked.connect(self.shutdown)
        self.tree.itemSelectionChanged.connect(self._update_actions)
        self.tree.itemDoubleClicked.connect(self._open)
        self.failures_only.toggled.connect(self._filter)
        if self.last_run.get("failed"):
            self.status.setText(
                f"Прошлый прогон: упавших тестов {len(self.last_run['failed'])} — "
                "кнопка «Только упавшие»"
            )
        self._update_actions()

    def start(self, nodeid=None):
        """Запустить тесты: без аргумента — все, иначе один или несколько node id."""
        if self._report is not None:
            return
        folder = QtCore.QTemporaryDir()
        if not folder.isValid():
            self.status.setText("Не удалось создать отчёт тестов.")
            return
        self._report = folder
        self._cancelled = False
        self._startup_retries = 0
        self.exit_code = None
        self.nodeids = normalize_nodeids(nodeid)
        self.nodeid = self.nodeids[0] if len(self.nodeids) == 1 else None
        self.results = []
        self.tree.clear()
        self.output.clear()
        self.status.setText("Выполняется pytest…")
        self._run_spinner.stop()
        self._spinner_delay.start(150)
        self.process.setWorkingDirectory(str(self.root))
        env = QtCore.QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        self.process.setProcessEnvironment(env)
        self._launch()
        self._update_actions()

    def _launch(self):
        args = ["-c", _PYTEST_DRIVER, self._report.filePath("results.jsonl")]
        if self.nodeids:
            args.extend(["--", *self.nodeids])
        self.process.start(self.executable, args)

    def _run_file(self):
        path = self.current_file() if callable(self.current_file) else self.current_file
        if not path:
            self.status.setText("Откройте файл с тестами.")
            return
        candidate = Path(path).resolve()
        if not candidate.is_relative_to(self.root) or not candidate.is_file():
            self.status.setText("Файл тестов должен находиться в проекте.")
            return
        self.start(str(candidate.relative_to(self.root)))

    def _read_output(self):
        data = bytes(self.process.readAllStandardOutput())
        if data:
            self.output.appendPlainText(data[-200_000:].decode("utf-8", errors="replace").rstrip())

    def _finished(self, code, _exit_status=None):
        if self._report is None:
            return
        self._read_output()
        report = Path(self._report.filePath("results.jsonl"))
        rows = {}
        if report.is_file():
            with report.open(encoding="utf-8") as stream:
                for line in stream:
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    existing = rows.get(row["id"])
                    if existing is None or row["outcome"] == "failed":
                        rows[row["id"]] = row
        if (not self._cancelled and not rows and not self.output.toPlainText().strip()
                and code & 0xFFFFFFFF == 0xC0000005 and self._startup_retries < 2):
            self._startup_retries += 1
            self.status.setText("Python завершился при запуске; повторяю запуск тестов…")
            self._launch()
            return
        self._report = None
        self._spinner_delay.stop()
        self._run_spinner.stop()
        self.exit_code = code
        self.results = sorted(rows.values(), key=lambda row: row["outcome"] != "failed")
        self._populate()
        failed = sum(row["outcome"] == "failed" for row in self.results)
        status = "Остановлено" if self._cancelled else "Тесты не найдены" if code == 5 else (
            f"Тестов: {len(self.results)} · ошибок: {failed} · код: {code}"
        )
        if not self._cancelled and self.results:
            self._save_last_run(code)
        self.status.setText(status)
        self._filter()
        self._update_actions()
        self.run_finished.emit(code)

    def _populate(self):
        """Показать строки результатов в дереве (порядок задаёт self.results)."""
        self.tree.clear()
        labels = {"passed": "Пройден", "failed": "Ошибка", "skipped": "Пропущен"}
        for row in self.results:
            item = QtWidgets.QTreeWidgetItem([row["id"], labels[row["outcome"]]])
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, row)
            item.setToolTip(0, row["detail"])
            self.tree.addTopLevelItem(item)

    def _process_error(self, error):
        if error == QtCore.QProcess.ProcessError.FailedToStart:
            self.output.appendPlainText(self.process.errorString())
            self._finished(-1)

    def _filter(self):
        for index, row in enumerate(self.results):
            item = self.tree.topLevelItem(index)
            hidden = self.failures_only.isChecked() and row["outcome"] != "failed"
            if hidden and item is self.tree.currentItem():
                self.tree.setCurrentItem(None)
            item.setHidden(hidden)
        self._update_actions()

    def _selected(self):
        item = self.tree.currentItem()
        return item.data(0, QtCore.Qt.ItemDataRole.UserRole) if item else None

    def failed_nodeids(self):
        """Node id упавших тестов последнего прогона (без ошибок сборки файлов)."""
        if not self.results:
            return list(self.last_run.get("failed", []))
        ids = []
        for row in self.results:
            if row["outcome"] != "failed" or row.get("collection"):
                continue
            if row["id"] not in ids:
                ids.append(row["id"])
        return ids

    def _load_last_run(self):
        """Прочитать сохранённый результат предыдущей сессии, если он есть."""
        try:
            data = json.loads(self.last_run_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        failed = data.get("failed")
        if not isinstance(failed, list) or not all(isinstance(item, str) for item in failed):
            failed = []
        return {"failed": normalize_nodeids(failed),
                "exit_code": data.get("exit_code"),
                "updated": data.get("updated")}

    def _save_last_run(self, code):
        """Сохранить список упавших тестов, чтобы его можно было перезапустить позже."""
        payload = {"failed": self.failed_nodeids(), "exit_code": code,
                   "updated": time.time()}
        try:
            self.last_run_path.parent.mkdir(parents=True, exist_ok=True)
            self.last_run_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            return
        self.last_run = payload

    def rerun_failed(self):
        """Запустить заново только упавшие тесты."""
        if self._report is not None:
            return
        ids = self.failed_nodeids()
        if not ids:
            self.status.setText("Упавших тестов нет — перезапуск не требуется.")
            return
        self.start(ids)

    def _update_actions(self):
        running = self._report is not None
        selected = self._selected()
        self.run_button.setEnabled(not running)
        self.run_file_button.setEnabled(not running)
        self.rerun_button.setEnabled(not running and bool(selected and not selected["collection"]))
        self.rerun_failed_button.setEnabled(not running and bool(self.failed_nodeids()))
        self.open_button.setEnabled(bool(selected))
        self.stop_button.setEnabled(running)

    def _rerun(self):
        row = self._selected()
        if row and not row["collection"]:
            self.start(row["id"])

    def _open(self, *_):
        row = self._selected()
        if not row:
            return
        path = (self.root / row["path"]).resolve()
        if path.is_relative_to(self.root) and path.is_file():
            self.navigate(str(path), row["line"])
        else:
            test_file = (self.root / row["id"].split("::", 1)[0]).resolve()
            if test_file.is_relative_to(self.root) and test_file.is_file():
                self.navigate(str(test_file), 1)

    def shutdown(self):
        if self._report is not None:
            self._cancelled = True
            self.process.kill()
            self.process.waitForFinished(1500)
