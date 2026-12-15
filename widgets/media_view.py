"""Shared zoom-and-pan surface for raster and vector pictures."""
from ui.designer import designer_form
from PyQt6 import QtCore, QtGui, QtWidgets


@designer_form
class ZoomGraphicsView(QtWidgets.QGraphicsView):
    """Wheel and toolbar zoom. Drag pans. The picture stays sharp as a scene item."""

    zoom_changed = QtCore.pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QtWidgets.QGraphicsScene(self))
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setDragMode(QtWidgets.QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QtWidgets.QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setRenderHints(
            QtGui.QPainter.RenderHint.Antialiasing
            | QtGui.QPainter.RenderHint.SmoothPixmapTransform
            | QtGui.QPainter.RenderHint.TextAntialiasing
        )
        self._item = None
        self._fit_on_resize = True
        self._checker = self._make_checker()
        self.setBackgroundBrush(self._checker)

    def _make_checker(self):
        tile = QtGui.QPixmap(16, 16)
        base = self.palette().window().color()
        shade = base.lighter(125) if base.lightness() < 128 else base.darker(108)
        tile.fill(base)
        painter = QtGui.QPainter(tile)
        painter.fillRect(0, 0, 8, 8, shade)
        painter.fillRect(8, 8, 8, 8, shade)
        painter.end()
        return QtGui.QBrush(tile)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QtCore.QEvent.Type.PaletteChange and hasattr(self, "_checker"):
            self._checker = self._make_checker()
            self.setBackgroundBrush(self._checker)

    def rotate_right(self):
        if self._item is None:
            return
        item = self._item
        item.setTransformOriginPoint(item.boundingRect().center())
        item.setRotation((item.rotation() + 90) % 360)
        self.scene().setSceneRect(item.sceneBoundingRect())
        if self._fit_on_resize:
            self.fit_view()
        else:
            self.centerOn(item)

    def mouseDoubleClickEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.actual_size() if self._fit_on_resize else self.fit_view()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def show_item(self, item):
        self.scene().clear()
        self._item = item
        self.scene().addItem(item)
        self.scene().setSceneRect(item.boundingRect())
        self.resetTransform()
        QtCore.QTimer.singleShot(0, self.fit_view)

    def clear_item(self):
        self.scene().clear()
        self._item = None
        self.resetTransform()

    def fit_view(self):
        if self._item is None or self.viewport().width() < 24 or self.viewport().height() < 24:
            return
        self._fit_on_resize = True
        self.resetTransform()
        self.fitInView(self._item.sceneBoundingRect(), QtCore.Qt.AspectRatioMode.KeepAspectRatio)
        if isinstance(self._item, QtWidgets.QGraphicsPixmapItem) and self.transform().m11() > 1:
            self.resetTransform()
        self.centerOn(self._item)
        self._emit_zoom()

    def actual_size(self):
        if self._item is None:
            return
        self._fit_on_resize = False
        self.resetTransform()
        self.centerOn(self._item)
        self._emit_zoom()

    def change_zoom(self, factor):
        if self._item is None or factor <= 0:
            return
        self._fit_on_resize = False
        current = self.transform().m11() or 1.0
        target = min(16.0, max(0.05, current * factor))
        self.scale(target / current, target / current)
        self._emit_zoom()

    def zoom_percent(self) -> int:
        return max(1, round((self.transform().m11() or 1.0) * 100))

    def _emit_zoom(self):
        self.zoom_changed.emit(self.zoom_percent())

    def wheelEvent(self, event):
        if event.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier:
            super().wheelEvent(event)
            return
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if delta:
            self.change_zoom(1.15 ** (delta / 120))
            event.accept()
            return
        super().wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fit_on_resize and self._item is not None:
            self.fit_view()
