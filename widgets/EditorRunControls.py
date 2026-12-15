from ui.designer import designer_form
from pathlib import Path

from PyQt6 import QtWidgets

from core.assembly import EXTENSIONS as ASSEMBLY_EXTENSIONS
from widgets.editor_tab_chrome import refresh_editor_group_chrome


RUNNABLE_SUFFIXES = ASSEMBLY_EXTENSIONS | {
    ".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".sh", ".bash", ".zsh",
    ".go", ".rs", ".c", ".cpp", ".cc", ".cxx", ".java", ".cs", ".php",
    ".rb", ".kt", ".swift", ".lua",
}


def is_runnable_file(path):
    return bool(path) and Path(path).suffix.lower() in RUNNABLE_SUFFIXES


@designer_form
class EditorRunControls(QtWidgets.QWidget):
    def __init__(self, window, group, parent):
        super().__init__(parent)
        self.window = window
        self.group = group
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.setObjectName("projectRunControls")
        layout.setSpacing(0)

        self.play = QtWidgets.QToolButton(self)
        self.play.setAccessibleName("Запустить файл")
        from PyQt6.QtCore import Qt
        self.play.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.play.setText("Запуск")
        self.play.setObjectName("focusRun")
        self.play.clicked.connect(self._run_primary)
        layout.addWidget(self.play)

        self.dropdown = QtWidgets.QToolButton(self)
        self.dropdown.setObjectName("editorRunDropdown")
        self.dropdown.setAccessibleName("Варианты запуска")
        self.dropdown.setToolTip("Варианты запуска")
        self.dropdown.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        layout.addWidget(self.dropdown)

        menu = QtWidgets.QMenu(self.dropdown)
        self.file_action = menu.addAction("Запустить файл", self._run_file)
        self.project_action = menu.addAction("Запустить проект", self._run_project)
        self.analyze_separator = menu.addSeparator()
        self.analyze_action = menu.addAction("Запуск и анализ", self._run_and_analyze)
        menu.aboutToShow.connect(self.refresh)
        self.dropdown.setMenu(menu)
        self.refresh()
        group.destroyed.connect(self.deleteLater)

    def on_ui_scale_changed(self, scale=None):
        refresh_editor_group_chrome(self.group, scale)

    def _file_path(self):
        tab = self.group.currentWidget()
        path = getattr(tab, "file_path", None)
        if hasattr(tab, "get_code") and hasattr(tab, "set_code") and is_runnable_file(path):
            return path
        return None

    def refresh(self):
        path = self._file_path()
        has_project = bool(self.window.current_project)
        parent = self.parentWidget()
        active = not isinstance(parent, QtWidgets.QStackedWidget) or parent.currentWidget() is self
        available = bool(path) or has_project
        if active and isinstance(parent, QtWidgets.QStackedWidget):
            parent.setVisible(available)
        self.setVisible(active and available)
        if has_project:
            target = "Запустить проект (Ctrl+F5)"
        elif path:
            target = f"Запустить файл {Path(path).name}"
        else:
            target = "Запуск"
        self.play.setToolTip(target)
        self.play.setAccessibleName(target)
        self.file_action.setEnabled(bool(path))
        self.project_action.setEnabled(has_project)
        can_analyze = bool(path) and has_project
        self.analyze_separator.setVisible(can_analyze)
        self.analyze_action.setVisible(can_analyze)

    def _run_primary(self):
        if self.window.current_project:
            self._run_project()
        else:
            self._run_file()

    def _run_file(self):
        if self._file_path():
            self.window._set_active_group(self.group)
            self.window.action_run_file()

    def _run_project(self):
        if self.window.current_project:
            self.window._set_active_group(self.group)
            self.window.action_run_project()

    def _run_and_analyze(self):
        path = self._file_path()
        if path and self.window.current_project:
            self.window._set_active_group(self.group)
            self.window.run_and_analyze(path)
