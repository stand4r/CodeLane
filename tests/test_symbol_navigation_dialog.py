"""Диалог символов: фильтр по виду и переход к объявлению (Ctrl+T)."""

import pytest

pytest.importorskip("PyQt6")

from PyQt6 import QtWidgets  # noqa: E402

from core.code_analysis.lsp_client import LspLocation  # noqa: E402
from core.workspace_index import SymbolDefinition  # noqa: E402
from widgets.SymbolNavigationDialog import (  # noqa: E402
    SymbolNavigationDialog,
    show_workspace_symbols_dialog,
    workspace_symbol_location,
)

_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _definition(name, kind, line, container=""):
    return SymbolDefinition(name, kind, "C:/project/app.py", line, container)


def _locations():
    return [
        workspace_symbol_location(_definition("Widget", "class", 10)),
        workspace_symbol_location(_definition("paint", "method", 12, "Widget")),
        workspace_symbol_location(_definition("build", "function", 30)),
    ]


def test_workspace_location_keeps_kind_and_badge():
    loc = workspace_symbol_location(_definition("paint", "method", 12, "Widget"))
    assert isinstance(loc, LspLocation)
    assert loc.kind == "method"
    assert loc.badge == "[Метод]"
    assert loc.preview == "Widget.paint"
    assert (loc.file_path, loc.line, loc.col) == ("C:/project/app.py", 12, 0)


def test_dialog_without_kind_filter_has_no_combo():
    dlg = SymbolNavigationDialog("Тест", [LspLocation("a.py", 1, 0)])
    assert dlg.kind_filter is None
    assert dlg.tree.topLevelItemCount() == 1
    dlg.deleteLater()


def test_kind_filter_narrows_list():
    dlg = SymbolNavigationDialog("Символы", _locations(), kind_of=lambda loc: loc.kind)

    assert dlg.tree.topLevelItemCount() == 3
    method_index = dlg.kind_filter.findData("method")
    assert method_index > 0

    dlg.kind_filter.setCurrentIndex(method_index)
    assert dlg.tree.topLevelItemCount() == 1
    assert dlg.tree.topLevelItem(0).text(3) == "Widget.paint"

    dlg.kind_filter.setCurrentIndex(dlg.kind_filter.findData("class"))
    assert dlg.tree.topLevelItem(0).text(0) == "[Класс]"

    dlg.kind_filter.setCurrentIndex(0)
    assert dlg.tree.topLevelItemCount() == 3
    dlg.deleteLater()


def test_query_filter_combines_with_kind_filter():
    dlg = SymbolNavigationDialog("Символы", _locations(), kind_of=lambda loc: loc.kind)
    dlg.filter_edit.setText("paint")
    assert dlg.tree.topLevelItemCount() == 1
    dlg.filter_edit.setText("widget")
    # по запросу находится класс и метод класса (Widget.paint)
    assert dlg.tree.topLevelItemCount() == 2
    dlg.kind_filter.setCurrentIndex(dlg.kind_filter.findData("class"))
    assert dlg.tree.topLevelItemCount() == 1
    dlg.deleteLater()


def test_set_locations_after_background_index():
    dlg = SymbolNavigationDialog("Символы", [], kind_of=lambda loc: loc.kind)
    dlg.set_loading(True)
    assert dlg._loading_label.isVisibleTo(dlg)
    dlg.set_loading(False)
    assert not dlg._loading_label.isVisibleTo(dlg)

    dlg.set_locations(_locations())
    assert dlg.tree.topLevelItemCount() == 3
    assert "3" in dlg.count_label.text()
    dlg.deleteLater()


def test_selection_emits_file_and_line():
    dlg = SymbolNavigationDialog("Символы", _locations(), kind_of=lambda loc: loc.kind)
    emitted = []
    dlg.location_selected.connect(lambda path, line, col: emitted.append((path, line, col)))

    dlg.tree.setCurrentItem(dlg.tree.topLevelItem(1))
    dlg._on_jump_clicked()
    assert emitted == [("C:/project/app.py", 12, 0)]
    dlg.deleteLater()


def test_show_workspace_symbols_dialog_uses_ready_definitions(monkeypatch):
    opened = {}
    selected = []

    def fake_exec(self):
        opened["dlg"] = self
        self.accept()
        return 0

    monkeypatch.setattr(SymbolNavigationDialog, "exec", fake_exec, raising=False)
    dlg = show_workspace_symbols_dialog(
        None,
        None,
        on_select=lambda path, line, col: selected.append((path, line, col)),
        definitions=[_definition("Widget", "class", 10)],
    )

    assert opened["dlg"] is dlg
    assert dlg.tree.topLevelItemCount() == 1
    assert dlg.kind_filter is not None

    dlg.tree.setCurrentItem(dlg.tree.topLevelItem(0))
    dlg._on_jump_clicked()
    assert selected == [("C:/project/app.py", 10, 0)]
