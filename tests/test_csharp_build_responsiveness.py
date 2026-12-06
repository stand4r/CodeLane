"""C# compilation must not stop Qt repainting while the compiler runs."""

import os
from threading import Event
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore, QtWidgets

from app.main_window import ModernMainWindow


def test_csharp_compile_keeps_event_loop_responsive(qtbot):
    started, release = Event(), Event()
    completed = []

    def compile_file(_path):
        started.set()
        assert release.wait(2)
        return True, "program.exe", ""

    window = QtWidgets.QWidget()
    qtbot.addWidget(window)
    window.csharp_compiler = SimpleNamespace(dotnet_path=None, compile_single_file=compile_file)
    window.start_busy_indicator = lambda message, **kwargs: None
    window._csharp_compile_finished = lambda path, result: completed.append((path, result))

    ModernMainWindow.compile_csharp_file(window, "program.cs")
    try:
        assert started.wait(1)
        ticks = []
        QtCore.QTimer.singleShot(0, lambda: ticks.append(True))
        qtbot.waitUntil(lambda: bool(ticks), timeout=500)
        assert not completed
    finally:
        release.set()
    qtbot.waitUntil(lambda: bool(completed), timeout=500)
    assert completed == [("program.cs", (True, "program.exe", ""))]


def test_parallel_busy_operations_keep_indicator_visible(qtbot):
    window = QtWidgets.QWidget()
    qtbot.addWidget(window)
    events = []
    window._busy_operations = {}
    window.top_bar = SimpleNamespace(set_operation_busy=lambda *args: events.append(args))
    window.status_spinner = None
    window._propagate_status_to_editors = lambda **kwargs: None

    ModernMainWindow.start_busy_indicator(window, "Анализ", key="analysis")
    ModernMainWindow.start_busy_indicator(window, "Сборка", key="csharp")
    ModernMainWindow.stop_busy_indicator(window, key="csharp")
    assert window._is_busy
    assert window._current_status_message == "Анализ"
    assert events[-1][0] is True

    ModernMainWindow.stop_busy_indicator(window, key="analysis")
    assert not window._is_busy
    assert events[-1][0] is False
