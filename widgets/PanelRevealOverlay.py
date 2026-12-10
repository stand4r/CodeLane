"""Paint-only reveal for expensive splitter panels.

The splitter is laid out once. Animation frames repaint a cached image and do
not resize the editor, terminal, or their child widgets.
"""

from __future__ import annotations
from ui.designer import designer_form

from PyQt6 import QtCore, QtGui, QtWidgets

from widgets.animations import motion_duration


@designer_form
class PanelRevealOverlay(QtWidgets.QWidget):
    def __init__(self, owner, rect, panel_image, *, old_image=None, edge="left", opening=True):
        super().__init__(owner)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(rect)
        self.panel_image = panel_image
        self.old_image = old_image
        self.edge = edge
        self.opening = opening
        self.extent = self.width() if edge == "left" else self.height()
        self.progress = 0 if opening else self.extent
        self._animation = None

    def start(self, on_finished=None):
        self.raise_()
        self.show()
        animation = QtCore.QVariantAnimation(self)
        animation.setDuration(motion_duration(170))
        animation.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        animation.setStartValue(self.progress)
        animation.setEndValue(self.extent if self.opening else 0)
        animation.valueChanged.connect(self._set_progress)

        def finish():
            self.hide()
            if on_finished is not None:
                on_finished(self)
            self.deleteLater()

        animation.finished.connect(finish)
        self._animation = animation
        animation.start()

    def stop(self):
        if self._animation is not None:
            self._animation.stop()
            self._animation = None
        self.hide()
        self.deleteLater()

    def _set_progress(self, value):
        self.progress = max(0, min(self.extent, int(value)))
        self.update()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        if self.old_image is not None:
            painter.drawPixmap(self.rect(), self.old_image, self.old_image.rect())
        if self.edge == "left":
            visible = QtCore.QRect(0, 0, self.progress, self.height())
        else:
            visible = QtCore.QRect(0, self.height() - self.progress, self.width(), self.progress)
        painter.setClipRect(visible)
        painter.drawPixmap(self.rect(), self.panel_image, self.panel_image.rect())
