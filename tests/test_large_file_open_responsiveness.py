"""Large source files are read without blocking the Qt event loop."""

import os
from threading import Event

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore, QtWidgets

from app.file_manager import FileManager


def test_large_text_read_keeps_qt_responsive(qtbot, tmp_path, monkeypatch):
    path = tmp_path / "large.py"
    path.write_text("x" * 1_000_000, encoding="utf-8")
    monkeypatch.setattr("app.file_manager.backup", lambda _path: None)
    started, release = Event(), Event()
    completed = []
    window = QtWidgets.QWidget()
    qtbot.addWidget(window)
    window.start_busy_indicator = lambda *args, **kwargs: None
    manager = FileManager.__new__(FileManager)
    manager.main_window = window
    manager._pending_text_opens = set()

    def read(_path):
        started.set()
        assert release.wait(2)
        return ("content", b"snapshot", None)

    manager._read_text = read
    manager._large_text_ready = lambda *args: completed.append(args)
    manager._large_text_failed = lambda *args: completed.append(args)
    manager._open_large_text(path, str(path))
    try:
        assert started.wait(1)
        ticks = []
        QtCore.QTimer.singleShot(0, lambda: ticks.append(True))
        qtbot.waitUntil(lambda: bool(ticks), timeout=500)
        assert not completed
    finally:
        release.set()
    qtbot.waitUntil(lambda: bool(completed), timeout=500)
    assert completed[0][2][0] == "content"
