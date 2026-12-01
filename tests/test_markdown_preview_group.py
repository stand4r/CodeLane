"""Предпросмотр Markdown открывается в той же группе вкладок, где открыт файл.

Run: py -3.14 -m pytest tests/test_markdown_preview_group.py
"""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest
from PyQt6 import QtWidgets

from app.file_manager import FileManager

_APP = None


def _app():
    global _APP
    if _APP is None:
        _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    return _APP


class _EditorTab(QtWidgets.QWidget):
    """Минимальный редактор: внешний виджет с вложенным .editor."""

    def __init__(self, file_path):
        super().__init__()
        self.file_path = str(file_path)
        self.editor = QtWidgets.QPlainTextEdit(self)
        QtWidgets.QVBoxLayout(self).addWidget(self.editor)
        self.editor.setPlainText("# Заголовок\n")

    def get_code(self):
        return self.editor.toPlainText()


class _Window(QtWidgets.QWidget):
    """Стенд ModernMainWindow с двумя группами вкладок (split-режим)."""

    def __init__(self):
        super().__init__()
        self.tabs = QtWidgets.QTabWidget()
        self.split_tabs = QtWidgets.QTabWidget()
        layout = QtWidgets.QHBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(self.split_tabs)
        self.tab_widget = self.tabs
        self.split_tab_widget = self.split_tabs
        self.active_tab_widget = self.tabs
        self.app_manager = SimpleNamespace(session_files=[], recent_files=[], logger=None)
        self.recent_files_menu = None
        self._welcome_tab = None

    def editor_groups(self):
        return [self.tabs, self.split_tabs]

    def _set_active_group(self, group):
        if group in self.editor_groups():
            self.active_tab_widget = group

    def find_tab_for_widget(self, widget):
        for group in self.editor_groups():
            for index in range(group.count()):
                tab = group.widget(index)
                if tab is widget or getattr(tab, "editor", None) is widget:
                    return group, index
        return None, -1

    def close_special_tab(self, *_args, **_kwargs):
        return None


@pytest.fixture
def window(monkeypatch):
    _app()
    # Не трогаем реальный список недавних файлов пользователя.
    monkeypatch.setattr("app.file_manager.saveRecent", lambda *a, **k: None)
    win = _Window()
    win.show()
    yield win
    win.close()
    win.deleteLater()
    _app().processEvents()


def _preview_tabs(group):
    return [
        group.widget(i)
        for i in range(group.count())
        if "Просмотр" in group.tabText(i) or "Предпросмотр" in group.tabText(i)
    ]


def test_preview_opens_in_group_with_markdown_editor(window, tmp_path):
    md = tmp_path / "readme.md"
    md.write_text("# Заголовок\n", encoding="utf-8")

    file_manager = FileManager(window)
    tab = _EditorTab(md)
    window.split_tabs.addTab(tab, md.name)
    window.split_tabs.setCurrentWidget(tab)
    # Активной остаётся левая группа — как при работе в другом окне редактора.
    window.active_tab_widget = window.tabs

    file_manager.open_markdown_file(str(md), source=tab.editor)

    assert not _preview_tabs(window.tabs), "предпросмотр не должен уходить в другую группу"
    previews = _preview_tabs(window.split_tabs)
    assert len(previews) == 1
    assert window.split_tabs.currentWidget() is previews[0]
    assert window.active_tab_widget is window.split_tabs


def test_preview_without_source_uses_group_of_open_file(window, tmp_path):
    md = tmp_path / "guide.md"
    md.write_text("текст\n", encoding="utf-8")

    file_manager = FileManager(window)
    tab = _EditorTab(md)
    window.split_tabs.addTab(tab, md.name)
    window.active_tab_widget = window.tabs

    file_manager.open_markdown_file(str(md))

    assert not _preview_tabs(window.tabs)
    assert len(_preview_tabs(window.split_tabs)) == 1


def test_preview_falls_back_to_active_group(window, tmp_path):
    md = tmp_path / "loose.md"
    md.write_text("текст\n", encoding="utf-8")

    file_manager = FileManager(window)
    window.active_tab_widget = window.tabs

    file_manager.open_markdown_file(str(md))

    assert len(_preview_tabs(window.tabs)) == 1
    assert not _preview_tabs(window.split_tabs)
