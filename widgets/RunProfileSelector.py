"""Выбор профиля запуска (.kvelyra/run.json) в верхней панели Kvelyra."""
from __future__ import annotations
from ui.designer import designer_form

from PyQt6 import QtCore, QtWidgets

from design.icons import codicon_icon
from widgets.editor_tab_chrome import editor_tab_codicon_color


@designer_form
class RunProfileSelector(QtWidgets.QWidget):
    """Комбобокс профилей запуска с кнопками «Запустить» и «Отладка».

    Сигналы повторяют действия главного окна; сам виджет не знает о проекте.
    """

    profile_changed = QtCore.pyqtSignal(str)
    run_requested = QtCore.pyqtSignal()
    debug_requested = QtCore.pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("runProfileSelector")
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        self.combo = QtWidgets.QComboBox(self)
        self.combo.setObjectName("runProfileCombo")
        self.combo.setToolTip("Профиль запуска из .kvelyra/run.json")
        self.combo.setMinimumWidth(130)
        self.combo.setMaximumWidth(220)
        self.combo.currentTextChanged.connect(self.profile_changed.emit)
        layout.addWidget(self.combo)

        self.run_button = QtWidgets.QToolButton(self)
        self.run_button.setObjectName("runProfileRun")
        self.run_button.setAccessibleName("Запустить профиль")
        self.run_button.setToolTip("Запустить выбранный профиль (F5)")
        self.run_button.clicked.connect(self.run_requested.emit)
        layout.addWidget(self.run_button)

        self.debug_button = QtWidgets.QToolButton(self)
        self.debug_button.setObjectName("runProfileDebug")
        self.debug_button.setAccessibleName("Отладка профиля")
        self.debug_button.setToolTip("Отладка выбранного профиля (Shift+F5)")
        self.debug_button.clicked.connect(self.debug_requested.emit)
        layout.addWidget(self.debug_button)

        self.on_ui_scale_changed()
        self.set_profiles((), "")

    def on_ui_scale_changed(self, scale=None):
        from app.ui_scale import scale_px

        size = scale_px(28)
        icon = scale_px(16)
        color = editor_tab_codicon_color()
        self.run_button.setFixedSize(size, size)
        self.debug_button.setFixedSize(size, size)
        for button, name in ((self.run_button, "run"), (self.debug_button, "debug")):
            button.setIcon(codicon_icon(name, icon, color))
            button.setIconSize(QtCore.QSize(icon, icon))
        self.combo.setFixedHeight(size)

    def set_profiles(self, names, current: str = "", *, tooltip_prefix: str = "") -> None:
        """Заполнить список профилей, выбрав ``current`` (или первый)."""
        names = [str(name) for name in names if str(name).strip()]
        blocked = self.combo.blockSignals(True)
        try:
            self.combo.clear()
            self.combo.addItems(names)
            if current:
                index = self.combo.findText(current)
                if index >= 0:
                    self.combo.setCurrentIndex(index)
        finally:
            self.combo.blockSignals(blocked)
        has_profiles = bool(names)
        self.combo.setEnabled(has_profiles)
        self.run_button.setEnabled(has_profiles)
        self.debug_button.setEnabled(has_profiles)
        self.setVisible(has_profiles)
        self.combo.setToolTip(self._tooltip(tooltip_prefix, names))

    @staticmethod
    def _tooltip(prefix: str, names) -> str:
        base = prefix or "Профиль запуска из .kvelyra/run.json"
        if not names:
            return base
        return base + "\n" + "\n".join(f"• {name}" for name in names)

    def current_profile(self) -> str:
        """Имя выбранного профиля или пустая строка."""
        return self.combo.currentText().strip()
