"""Kvelyra's three flowing lanes, painted at native display resolution."""
from ui.designer import designer_form
from design.colors import workbench_accent

from PyQt6 import QtCore, QtGui, QtWidgets


@designer_form
class AgentMark(QtWidgets.QWidget):
    def __init__(self, *, small=False, parent=None):
        super().__init__(parent)
        self.setFixedSize(32 if small else 210, 24 if small else 82)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.scale(self.width() / 210, self.height() / 82)
        ink = QtGui.QColor(workbench_accent())
        gradient = QtGui.QLinearGradient(10, 58, 202, 20)
        gradient.setColorAt(0, ink.darker(115))
        gradient.setColorAt(.55, ink)
        gradient.setColorAt(1, ink.lighter(122))
        pen = QtGui.QPen(QtGui.QBrush(gradient), 4 if self.width() > 40 else 8)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        for lane in range(3):
            y = lane * 9
            path = QtGui.QPainterPath(QtCore.QPointF(9, 55 + y))
            path.cubicTo(48, 55 + y, 52, 4 + y, 84, 11 + y)
            path.cubicTo(110, 17 + y, 107, 57 + y, 135, 47 + y)
            path.cubicTo(159, 39 + y, 170, 6 + y, 200, 8 + y)
            p.drawPath(path)
