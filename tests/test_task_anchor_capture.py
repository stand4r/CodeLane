"""Привязка задачи к объекту кода из редактора (``capture_task_anchor``)."""
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6")

from PyQt6 import QtGui, QtWidgets  # noqa: E402

from app.main_window import ModernMainWindow  # noqa: E402
from core.project_tasks import TaskAnchor  # noqa: E402

_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

SOURCE = (
    "import os\n"
    "\n"
    "class Widget:\n"
    "    def paint(self):\n"
    "        return 1\n"
    "\n"
    "def helper():\n"
    "    return 2\n"
)


class _BlockEditor:
    """Обёртка редактора с тем же API, что у вкладки кода."""

    def __init__(self, path: Path, text: str, line: int):
        self.file_path = str(path)
        self.editor = QtWidgets.QPlainTextEdit()
        self.editor.setPlainText(text)
        cursor = self.editor.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.Start)
        for _ in range(max(0, line - 1)):
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.Down)
        self.editor.setTextCursor(cursor)


class _TabGroup:
    def __init__(self, widget):
        self._widget = widget

    def count(self) -> int:
        return 1

    def currentWidget(self):
        return self._widget


class _Window(SimpleNamespace):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        value = getattr(ModernMainWindow, name)
        if callable(value):
            return value.__get__(self, type(self))
        return value


def _window(tmp_path: Path, editor, project=True):
    path = tmp_path / "app.py"
    path.write_text(SOURCE, encoding="utf-8")
    project_config = SimpleNamespace(root_path=str(tmp_path)) if project else None
    return _Window(
        current_project=project_config,
        active_tab_widget=_TabGroup(editor),
        tab_widget=None,
        get_current_editor=lambda: editor,
    ), path


def test_capture_anchor_binds_task_to_code_object(tmp_path):
    editor = _BlockEditor(tmp_path / "app.py", SOURCE, line=5)  # тело Widget.paint
    window, path = _window(tmp_path, editor)

    anchor = ModernMainWindow.capture_task_anchor(window)

    assert anchor is not None and anchor.has_target()
    assert anchor.kind == "symbol"
    assert anchor.symbol == "Widget.paint"
    assert anchor.symbol_kind == "method"
    assert anchor.path == "app.py"
    assert anchor.line == 4  # строка объявления метода, а не курсора
    assert anchor.label == "Widget.paint · app.py:4"
    assert path.exists()


def test_capture_anchor_binds_function_at_cursor(tmp_path):
    editor = _BlockEditor(tmp_path / "app.py", SOURCE, line=8)  # тело helper()
    window, _path = _window(tmp_path, editor)

    anchor = ModernMainWindow.capture_task_anchor(window)

    assert anchor is not None
    assert anchor.kind == "symbol"
    assert anchor.symbol == "helper"
    assert anchor.symbol_kind == "function"
    assert anchor.line == 7


def test_capture_anchor_outside_definitions_keeps_line(tmp_path):
    editor = _BlockEditor(tmp_path / "app.py", SOURCE, line=2)  # пустая строка между def
    window, _path = _window(tmp_path, editor)

    anchor = ModernMainWindow.capture_task_anchor(window)

    assert anchor is not None
    assert anchor.kind == "code"
    assert anchor.line == 2
    assert anchor.label == "app.py:2"


def test_capture_anchor_without_project_returns_none(tmp_path):
    editor = _BlockEditor(tmp_path / "app.py", SOURCE, line=3)
    window, _path = _window(tmp_path, editor, project=False)

    assert ModernMainWindow.capture_task_anchor(window) is None


def test_symbol_anchor_opens_at_recomputed_line(tmp_path, monkeypatch):
    """После сдвига кода переход по метке ведёт на новую строку объекта."""
    path = tmp_path / "app.py"
    path.write_text(SOURCE, encoding="utf-8")
    called = {}
    window = SimpleNamespace(
        _project_root_path=lambda: tmp_path,
        open_analysis_location=lambda file_path, line: called.update(
            {"path": Path(file_path).name, "line": line}
        ),
    )
    anchor = TaskAnchor.for_symbol("app.py", "Widget.paint", line=4)

    # Код сдвинулся на две строки вниз.
    path.write_text("\n\n" + SOURCE, encoding="utf-8")

    ModernMainWindow.open_task_anchor(window, anchor, tmp_path)

    assert called == {"path": "app.py", "line": 6}
    assert anchor.line == 6
