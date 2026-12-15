"""Agent spark painted at native display resolution."""
from ui.designer import designer_form
from design.colors import workbench_accent

from PyQt6 import QtCore, QtGui, QtWidgets


@designer_form
class AgentMark(QtWidgets.QWidget):
    def __init__(self, *, small=False, parent=None):
        super().__init__(parent)
        self.setFixedSize(20 if small else 46, 20 if small else 46)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.scale(self.width() / 20, self.height() / 20)
        path = QtGui.QPainterPath(QtCore.QPointF(10, 0))
        path.cubicTo(11, 6, 14, 9, 20, 10)
        path.cubicTo(14, 11, 11, 14, 10, 20)
        path.cubicTo(9, 14, 6, 11, 0, 10)
        path.cubicTo(6, 9, 9, 6, 10, 0)
        p.fillPath(path, QtGui.QColor(workbench_accent()))
