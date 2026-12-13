from ui.designer import designer_form
from widgets.launcher import Launcher
from design.icons import line_icon
from PyQt6 import QtCore, QtWidgets


@designer_form
class CommandPalette(QtWidgets.QDialog):
    """Compact command launcher inspired by VS Code's Command Palette."""
    command_triggered = QtCore.pyqtSignal(str)

    def __init__(self, commands=None, parent=None):
        super().__init__(parent)
        self.commands = commands or []
        self.launcher = Launcher(self, "Палитра команд", "Найти команду…", "terminal")
        self.input = self.launcher.query
        self.list = self.launcher.results
        self.input.textChanged.connect(self._filter)
        self.input.returnPressed.connect(self._activate)
        self.list.itemActivated.connect(lambda _: self._activate())
        self._filter("")

    def _filter(self, text):
        self.list.clear()
        query = text.lower().strip()
        for label, command in self.commands:
            if query in label.lower():
                item = QtWidgets.QListWidgetItem(line_icon("chevron-right"), label)
                item.setData(QtCore.Qt.ItemDataRole.UserRole, command)
                self.list.addItem(item)
        self.launcher.update_results()

    def _activate(self):
        item = self.list.currentItem()
        if item:
            self.command_triggered.emit(item.data(QtCore.Qt.ItemDataRole.UserRole))
            self.accept()

    def showEvent(self, event):
        super().showEvent(event)
        self.input.setFocus()
        self.input.selectAll()
        # Smooth fade-in animation
        self._anim = QtCore.QPropertyAnimation(self, b"windowOpacity")
        from widgets.animations import motion_duration
        self._anim.setDuration(motion_duration(160))
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        self._anim.start()
