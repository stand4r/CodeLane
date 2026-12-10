from ui.designer import designer_form
from PyQt6.QtWidgets import QPushButton
from PyQt6.QtGui import QIcon
from PyQt6.QtCore import QSize

@designer_form
class UpPushButton(QPushButton):
    def __init__(self, text):
        super(UpPushButton, self).__init__(text=" Up", parent=None)
        self.setIcon(QIcon("src/arrow.png"))
        self.setIconSize(QSize(22, 22))
        self.hide()
    
@designer_form
class DeletePushButton(QPushButton):
    def __init__(self, text):
        super(DeletePushButton, self).__init__(text=" Delete", parent=None)
        self.setIcon(QIcon("src/delete.png"))
        self.setIconSize(QSize(22, 22))
        self.hide()

@designer_form
class CopyPushButton(QPushButton):
    def __init__(self, text):
        super(CopyPushButton, self).__init__(text=" Copy", parent=None)
        self.setIcon(QIcon("src/copy.png"))
        self.setIconSize(QSize(22, 22))
        self.hide()

@designer_form
class PastePushButton(QPushButton):
    def __init__(self, text):
        super(PastePushButton, self).__init__(text=" Paste", parent=None)
        self.setIcon(QIcon("src/paste.png"))
        self.setIconSize(QSize(22, 22))
        self.hide()