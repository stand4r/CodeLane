"""Markdown preview stays inside the file's editor tab."""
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
    def __init__(self, file_path):
        super().__init__()
        self.file_path = str(file_path)
        self.editor = QtWidgets.QPlainTextEdit(self)
        QtWidgets.QVBoxLayout(self).addWidget(self.editor)
        self.preview = None

    def get_code(self):
        return self.editor.toPlainText()

    def show_markdown_preview(self, file_path, *, toggle=False):
        from widgets.MarkdownViewerWidget import MarkdownViewerWidget
        if self.preview is None:
            self.preview = MarkdownViewerWidget(file_path=file_path, parent=self)
            self.layout().addWidget(self.preview)
            self.preview.bind_source(self.editor)
        elif toggle and self.preview.isVisible():
            self.preview.hide()
            return self.preview
        self.preview.show()
        return self.preview


class _Window(QtWidgets.QWidget):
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
        self.active_tab_widget = group

    def close_special_tab(self, *_args, **_kwargs):
        return None

    def create_editor_tab(self, content, file_path, **_kwargs):
        tab = _EditorTab(file_path)
        tab.editor.setPlainText(content)
        index = self.active_tab_widget.addTab(tab, Path(file_path).name)
        self.active_tab_widget.setCurrentIndex(index)


@pytest.fixture
def window(monkeypatch):
    _app()
    monkeypatch.setattr("app.file_manager.saveRecent", lambda *a, **k: None)
    win = _Window()
    win.show()
    yield win
    win.close()
    win.deleteLater()
    _app().processEvents()


def test_preview_stays_in_existing_markdown_tab(window, tmp_path):
    md = tmp_path / "readme.md"
    md.write_text("# Title\n", encoding="utf-8")
    manager = FileManager(window)
    tab = _EditorTab(md)
    tab.editor.setPlainText("# Unsaved title\n")
    window.split_tabs.addTab(tab, md.name)
    window.active_tab_widget = window.tabs

    manager.open_markdown_file(str(md), source=tab.editor)

    assert window.tabs.count() == 0
    assert window.split_tabs.count() == 1
    assert window.split_tabs.currentWidget() is tab
    assert window.active_tab_widget is window.split_tabs
    assert tab.preview is not None
    assert tab.preview._raw_content == "# Unsaved title\n"

    tab.editor.setPlainText("# Updated\n")
    tab.preview.reload()
    assert tab.preview._raw_content == "# Updated\n"


def test_repeated_preview_reuses_same_widget(window, tmp_path):
    md = tmp_path / "guide.md"
    md.write_text("Guide\n", encoding="utf-8")
    manager = FileManager(window)
    tab = _EditorTab(md)
    window.split_tabs.addTab(tab, md.name)

    manager.open_markdown_file(str(md))
    preview = tab.preview
    manager.open_markdown_file(str(md))

    assert tab.preview is preview
    assert window.split_tabs.count() == 1
    assert window.tabs.count() == 0

    manager.open_markdown_file(str(md), toggle=True)
    assert not preview.isVisible()
    manager.open_markdown_file(str(md), toggle=True)
    assert preview.isVisible()
    assert window.split_tabs.count() == 1


def test_unopened_markdown_creates_only_editor_tab(window, tmp_path):
    md = tmp_path / "loose.md"
    md.write_text("Guide\n", encoding="utf-8")
    manager = FileManager(window)

    manager.open_markdown_file(str(md))

    assert window.tabs.count() == 1
    assert window.split_tabs.count() == 0
    tab = window.tabs.currentWidget()
    assert isinstance(tab, _EditorTab)
    assert tab.preview is not None
    assert tab.preview._raw_content == "Guide\n"
