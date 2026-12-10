"""Small interactive frontend for Python's built-in pdb debugger."""

from __future__ import annotations
from ui.designer import designer_form

import re
from pathlib import Path

from PyQt6 import QtCore, QtWidgets


_LOCATION = re.compile(r"(?m)(?:^|\(Pdb\)[ \t]*)> (.+?)\((\d+)\)")


def parse_pdb_location(output: str):
    matches = list(_LOCATION.finditer(output))
    if not matches:
        return None
    last = matches[-1]
    return last.group(1), int(last.group(2))


@designer_form
class PythonDebugger(QtWidgets.QWidget):
    position_changed = QtCore.pyqtSignal(str, int)
    start_requested = QtCore.pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = None
        self.breakpoints: set[tuple[str, int]] = set()
        self._initial_commands_sent = False
        self._output_tail = ""
        layout = QtWidgets.QVBoxLayout(self)
        controls = QtWidgets.QHBoxLayout()
        start_button = QtWidgets.QPushButton("Начать", self)
        start_button.clicked.connect(self.start_requested.emit)
        controls.addWidget(start_button)
        for label, method in (
            ("Продолжить", lambda: self.command("c")),
            ("Шаг через", lambda: self.command("n")),
            ("Шаг внутрь", lambda: self.command("s")),
            ("Шаг наружу", lambda: self.command("r")),
            ("Остановить", self.stop),
        ):
            button = QtWidgets.QPushButton(label, self)
            button.clicked.connect(method)
            controls.addWidget(button)
        layout.addLayout(controls)
        self.position_label = QtWidgets.QLabel("Отладчик не запущен", self)
        layout.addWidget(self.position_label)
        self.breakpoint_label = QtWidgets.QLabel("Точки останова: нет", self)
        layout.addWidget(self.breakpoint_label)
        self.output = QtWidgets.QPlainTextEdit(self)
        self.output.setReadOnly(True)
        layout.addWidget(self.output)

    def toggle_breakpoint(self, path: str, line: int):
        key = (str(Path(path).resolve()), int(line))
        if key in self.breakpoints:
            self.breakpoints.remove(key)
            if self.is_running:
                self.command(f"clear {key[0]}:{key[1]}")
        else:
            self.breakpoints.add(key)
            if self.is_running:
                self.command(f"b {key[0]}:{key[1]}")
        self.breakpoint_label.setText(
            "Точки останова: " + (
                ", ".join(f"{Path(path).name}:{line}" for path, line in sorted(self.breakpoints))
                if self.breakpoints else "нет"
            )
        )
        return key in self.breakpoints

    @property
    def is_running(self):
        return self.process is not None and self.process.state() != QtCore.QProcess.ProcessState.NotRunning

    def start(self, path: str, interpreter: str, working_dir: str, arguments=()):
        self.stop()
        self.output.clear()
        self._output_tail = ""
        self._initial_commands_sent = False
        process = QtCore.QProcess(self)
        self.process = process
        process.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.MergedChannels)
        process.setWorkingDirectory(working_dir)
        process.readyReadStandardOutput.connect(self._read_output)
        process.errorOccurred.connect(lambda _: self.output.appendPlainText(process.errorString()))
        process.finished.connect(self._finished)
        process.start(interpreter, ["-u", "-m", "pdb", path, *arguments])
        self.position_label.setText(f"Запуск: {Path(path).name}")

    def command(self, value: str):
        if not self.is_running:
            return False
        self.process.write((value + "\n").encode("utf-8"))
        return True

    def stop(self):
        if self.is_running:
            self.process.kill()
            self.process.waitForFinished(2000)
        self.position_label.setText("Отладчик остановлен")

    def _read_output(self):
        chunk = bytes(self.process.readAllStandardOutput()).decode("utf-8", errors="replace")
        self.output.insertPlainText(chunk)
        self.output.ensureCursorVisible()
        self._output_tail = (self._output_tail + chunk)[-8192:]
        position = parse_pdb_location(self._output_tail)
        if position:
            path, line = position
            self.position_label.setText(f"{path}:{line}")
            self.position_changed.emit(path, line)
            self._output_tail = self._output_tail[self._output_tail.rfind("> ") + 2:]
        if not self._initial_commands_sent and "(Pdb)" in self._output_tail:
            self._initial_commands_sent = True
            for path, line in sorted(self.breakpoints):
                self.command(f"b {path}:{line}")

    def _finished(self, exit_code, _status):
        self.output.appendPlainText(f"\nПроцесс завершился с кодом {exit_code}.")
        self.position_label.setText("Отладчик завершён")
