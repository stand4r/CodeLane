"""File-manager integration dialog: «Открыть с помощью» and the context menu."""
from __future__ import annotations
from ui.designer import designer_form

from PyQt6 import QtWidgets

from core import shell_integration

__all__ = ["ShellIntegrationDialog"]


@designer_form
class ShellIntegrationDialog(QtWidgets.QDialog):
    """One checkbox that registers or removes the per-user file-manager entries."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._copy = shell_integration.ui_copy()
        self.setWindowTitle(self._copy["dialog_title"])
        self.setModal(True)
        self.setMinimumWidth(560)
        self.setObjectName("shellIntegrationDialog")
        self._build()
        self._refresh()

    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 16)
        root.setSpacing(10)

        title = QtWidgets.QLabel(self._copy["dialog_heading"])
        title.setObjectName("updateTitle")
        root.addWidget(title)

        description = QtWidgets.QLabel(self._copy["dialog_description"])
        description.setWordWrap(True)
        description.setObjectName("updateVersion")
        root.addWidget(description)

        self.checkbox = QtWidgets.QCheckBox(self._copy["dialog_checkbox"])
        self.checkbox.toggled.connect(self._toggle)
        root.addWidget(self.checkbox)

        self.status = QtWidgets.QLabel("")
        self.status.setObjectName("updateStatus")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        hint = QtWidgets.QLabel(self._copy["dialog_hint"])
        hint.setObjectName("updateVersion")
        hint.setWordWrap(True)
        root.addWidget(hint)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        close_btn = QtWidgets.QPushButton("Готово")
        close_btn.setDefault(True)
        close_btn.clicked.connect(self.accept)
        buttons.addWidget(close_btn)
        root.addLayout(buttons)

    def _refresh(self):
        registered = shell_integration.is_registered()
        self.checkbox.blockSignals(True)
        self.checkbox.setChecked(registered)
        self.checkbox.blockSignals(False)
        self.status.setText(self._copy["status_on"] if registered else self._copy["status_off"])

    def _toggle(self, checked: bool):
        if checked:
            ok, errors = shell_integration.register()
            message = self._copy["added"] if ok \
                else self._copy["add_failed"] + "\n" + "\n".join(errors[:4])
        else:
            ok, errors = shell_integration.unregister()
            message = self._copy["removed"] if ok \
                else self._copy["remove_failed"] + "\n" + "\n".join(errors[:4])
        self.status.setText(message)
        if not ok:
            self.checkbox.blockSignals(True)
            self.checkbox.setChecked(not checked)
            self.checkbox.blockSignals(False)
