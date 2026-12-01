"""Ctrl+T: открытие диалога символов и переход к объявлению в редакторе."""
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6")

from PyQt6 import QtWidgets  # noqa: E402

from app.main_window import ModernMainWindow  # noqa: E402
from core.workspace_index import WorkspaceIndex  # noqa: E402

_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class _FakeEditorHost:
    """Минимальный редактор с документом из нескольких строк."""

    def __init__(self, text: str):
        self.editor = QtWidgets.QPlainTextEdit()
        self.editor.setPlainText(text)
        self.centered = 0

    def set_cursor_block(self):
        return self.editor.textCursor().blockNumber()


class _Window(SimpleNamespace):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        value = getattr(ModernMainWindow, name)
        if callable(value):
            return value.__get__(self, type(self))
        return value


def _make_index(tmp_path: Path) -> WorkspaceIndex:
    (tmp_path / "app.py").write_text(
        "class Widget:\n    def paint(self):\n        return 1\n", encoding="utf-8"
    )
    index = WorkspaceIndex(str(tmp_path))
    return index


def test_ctrl_t_shortcut_is_registered():
    source = Path("app/main_window.py").read_text(encoding="utf-8")
    assert '("Ctrl+T", self.action_goto_symbol)' in source
    assert callable(getattr(ModernMainWindow, "action_goto_symbol", None))


def test_action_goto_symbol_opens_dialog_with_project_symbols(tmp_path, monkeypatch):
    index = _make_index(tmp_path)
    opened = {}

    def fake_show(parent, idx, on_select=None, **kwargs):
        opened["parent"] = parent
        opened["index"] = idx
        opened["on_select"] = on_select
        return None

    import widgets.SymbolNavigationDialog as dialog_module

    monkeypatch.setattr(dialog_module, "show_workspace_symbols_dialog", fake_show)

    window = _Window(workspace_index=index, current_project=None)
    ModernMainWindow.action_goto_symbol(window)

    assert opened["index"] is index
    assert callable(opened["on_select"])

    records = index.symbol_definitions()
    names = {record.name for record in records}
    assert {"Widget", "paint"} <= names


def test_action_goto_symbol_ignores_missing_workspace():
    index = WorkspaceIndex()
    window = _Window(workspace_index=index, current_project=None)
    # без рабочей области и проекта диалог не открывается
    assert ModernMainWindow.action_goto_symbol(window) is None


def test_open_symbol_location_opens_file_and_moves_cursor(tmp_path):
    target = tmp_path / "app.py"
    target.write_text("class Widget:\n    def paint(self):\n        return 1\n", encoding="utf-8")

    host = _FakeEditorHost(target.read_text(encoding="utf-8"))
    opened_files = []
    window = _Window(
        file_manager=SimpleNamespace(open_file=opened_files.append),
        get_current_editor=lambda: host,
    )

    ModernMainWindow._open_symbol_location(window, str(target), 2, 4)

    assert opened_files == [str(target)]
    cursor = host.editor.textCursor()
    assert cursor.blockNumber() == 1
    assert cursor.positionInBlock() == 4


def test_open_symbol_location_without_editor_does_not_crash(tmp_path):
    target = tmp_path / "app.py"
    target.write_text("x = 1\n", encoding="utf-8")
    opened_files = []
    window = _Window(
        file_manager=SimpleNamespace(open_file=opened_files.append),
        get_current_editor=lambda: None,
    )
    ModernMainWindow._open_symbol_location(window, str(target), 1, 0)
    assert opened_files == [str(target)]
