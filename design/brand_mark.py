"""Resolution-independent Kvelyra monogram, shared by Qt and the icon exporter."""
from __future__ import annotations

import math

from PyQt6 import QtCore, QtGui, QtWidgets
from ui.designer import designer_form
from design.colors import workbench_accent


def _monogram() -> QtGui.QPainterPath:
    # Italic k. Its ascender, stem and curved foot share one continuous outline.
    path = QtGui.QPainterPath()
    path.moveTo(3.0, 1.0)
    path.lineTo(9.0, 0)
    path.lineTo(5.6, 16.8)
    path.cubicTo(8.9, 13.0, 12.5, 9.0, 16.3, 8.6)
    path.cubicTo(18.5, 8.4, 18.8, 11.8, 16.3, 12.1)
    path.cubicTo(14.7, 12.2, 14.6, 10.8, 13.3, 11.7)
    path.lineTo(9.2, 15.2)
    path.lineTo(13.3, 23.5)
    path.cubicTo(14.4, 25.7, 15.3, 25.5, 17.3, 23.2)
    path.lineTo(18.0, 23.9)
    path.cubicTo(15.6, 28.0, 12.1, 29.1, 10.3, 25.5)
    path.lineTo(6.9, 17.5)
    path.lineTo(5.1, 19.3)
    path.lineTo(3.5, 27.0)
    path.lineTo(0, 27.0)
    path.lineTo(4.8, 4.0)
    path.cubicTo(5.2, 2.0, 4.7, 2.0, 2.8, 2.0)
    path.closeSubpath()
    return path


_MARK = _monogram()
_BOUNDS = _MARK.boundingRect()
MARK_INK = QtGui.QColor("#A7BFD5")
_LIGHT_INK = QtGui.QColor("#3E5D79")


def mark_width(height: float) -> float:
    return height * _BOUNDS.width() / _BOUNDS.height()


def paint_mark(painter: QtGui.QPainter, rect: QtCore.QRectF, *, light=False, ink=None) -> None:
    scale = min(rect.width() / _BOUNDS.width(), rect.height() / _BOUNDS.height())
    painter.save()
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    painter.translate(rect.center())
    painter.scale(scale, scale)
    painter.translate(-_BOUNDS.center())
    painter.fillPath(_MARK, ink or (_LIGHT_INK if light else MARK_INK))
    painter.restore()


_WORD = "Kvelyra"


def wordmark_font(pixel_size: int) -> QtGui.QFont:
    """Italic serif for the full wordmark."""
    families = set(QtGui.QFontDatabase.families())
    chosen = "serif"
    for family in (
        "Georgia", "Palatino Linotype", "Liberation Serif", "Nimbus Roman",
        "DejaVu Serif", "Times New Roman",
    ):
        if family in families:
            chosen = family
            break
    font = QtGui.QFont(chosen)
    font.setItalic(True)
    font.setPixelSize(pixel_size)
    font.setWeight(QtGui.QFont.Weight.Normal)
    font.setKerning(True)
    font.setHintingPreference(QtGui.QFont.HintingPreference.PreferNoHinting)
    font.setStyleStrategy(
        QtGui.QFont.StyleStrategy.PreferAntialias
        | QtGui.QFont.StyleStrategy.PreferQuality
        | QtGui.QFont.StyleStrategy.NoSubpixelAntialias
    )
    return font


@designer_form
class KvelyraMark(QtWidgets.QWidget):
    """Transparent title-bar monogram."""

    def __init__(self, parent=None, height: int = 16):
        super().__init__(parent)
        self.setFixedSize(max(1, math.ceil(mark_width(height))), height)
        self.setAutoFillBackground(False)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        paint_mark(painter, QtCore.QRectF(self.rect()), ink=QtGui.QColor(workbench_accent()))
        painter.end()


@designer_form
class KvelyraLockup(QtWidgets.QWidget):
    """Welcome-page monogram and wordmark."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("welcomeBrand")
        self.setAutoFillBackground(False)
        self.setAccessibleName(_WORD)
        self.set_compact(False)

    def set_compact(self, compact):
        from app.ui_scale import scale_px
        size = scale_px(38 if compact else 56)
        if hasattr(self, "_font") and self._font.pixelSize() == size:
            return
        self._font = wordmark_font(size)
        self._layout = self._measure()
        self.setFixedSize(self._layout["size"])

    def _measure(self) -> dict:
        mark_h = self._font.pixelSize() * .77
        gap = self._font.pixelSize() * .05
        margin = 6.0
        width = mark_width(mark_h)
        ink = QtGui.QPainterPath()
        ink.addText(0, 0, self._font, _WORD[1:])
        bounds = ink.boundingRect()
        baseline = mark_h * .98
        text_x = width + gap - bounds.x()
        top = min(0.0, baseline + bounds.top())
        bottom = max(mark_h, baseline + bounds.bottom())
        right = text_x + bounds.right()
        shift_x = margin
        shift_y = margin - top
        ink.translate(text_x + shift_x, baseline + shift_y)
        return {
            "size": QtCore.QSize(
                math.ceil(right + shift_x + margin),
                math.ceil(bottom + shift_y + margin),
            ),
            "mark": QtCore.QPointF(shift_x, shift_y),
            "mark_h": mark_h,
            "text": ink,
        }

    def paintEvent(self, event):
        layout = self._layout
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing, True)
        h = layout["mark_h"]
        paint_mark(painter, QtCore.QRectF(layout["mark"], QtCore.QSizeF(mark_width(h), h)),
                   ink=QtGui.QColor(workbench_accent()))
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(self.palette().windowText())
        painter.drawPath(layout["text"])
        painter.end()
