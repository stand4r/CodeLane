"""Shared keyboard-first dialog for files and commands."""
from PyQt6 import QtCore, QtWidgets

from design.icons import line_icon


class Launcher(QtCore.QObject):
    def __init__(self, dialog, title, placeholder, icon):
        super().__init__(dialog)
        dialog.setWindowTitle(title)
        dialog.setWindowFlags(QtCore.Qt.WindowType.Dialog | QtCore.Qt.WindowType.FramelessWindowHint)
        dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground)
        dialog.setModal(True)
        dialog.resize(670, 450)
        outer = QtWidgets.QVBoxLayout(dialog)
        outer.setContentsMargins(0, 0, 0, 0)
        self.surface = QtWidgets.QFrame()
        self.surface.setObjectName("launcher")
        outer.addWidget(self.surface)
        layout = QtWidgets.QVBoxLayout(self.surface)
        layout.setContentsMargins(10, 10, 10, 8)
        layout.setSpacing(8)
        self.query = QtWidgets.QLineEdit()
        self.query.setPlaceholderText(placeholder)
        self.query.setAccessibleName(title)
        self.query.addAction(line_icon(icon), QtWidgets.QLineEdit.ActionPosition.LeadingPosition)
        self.query.setClearButtonEnabled(True)
        self.query.installEventFilter(self)
        layout.addWidget(self.query)
        self.results = QtWidgets.QListWidget()
        self.results.setAccessibleName(title)
        self.results.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setUniformItemSizes(True)
        layout.addWidget(self.results, 1)
        self.empty = QtWidgets.QLabel("Совпадений нет")
        self.empty.setObjectName("dialogHint")
        self.empty.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)
        footer = QtWidgets.QFrame()
        footer.setObjectName("launcherFooter")
        row = QtWidgets.QHBoxLayout(footer)
        row.setContentsMargins(8, 8, 8, 2)
        self.count = QtWidgets.QLabel()
        row.addWidget(self.count, 1)
        row.addWidget(QtWidgets.QLabel("↑ ↓   Выбор      Enter   Открыть      Esc   Закрыть"))
        layout.addWidget(footer)
        self.query.setFocus()

    def update_results(self):
        count = self.results.count()
        self.results.setVisible(bool(count))
        self.empty.setVisible(not count)
        self.count.setText(f"Показано: {count}")
        if count:
            self.results.setCurrentRow(0)

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Type.KeyPress:
            key = event.key()
            if key in (QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Down):
                if self.results.count():
                    step = 1 if key == QtCore.Qt.Key.Key_Down else -1
                    self.results.setCurrentRow((self.results.currentRow() + step) % self.results.count())
                return True
        return super().eventFilter(obj, event)
