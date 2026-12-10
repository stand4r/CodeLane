"""Vector Kvelyra lockup: sharp two-stroke mark and an italic word beside it.

The coloured app icon is a bitmap, and it turns soft as soon as it is scaled.
The strokes are filled polygons and the name is an outline, so the edges stay
cut at whatever size and screen density the window is painted.
"""
from __future__ import annotations
from ui.designer import designer_form

import math

from PyQt6 import QtCore, QtGui, QtWidgets

# Proportions measured from src/icon_mark_256.png: bar thickness, gap and
# the forward lean, all relative to the stroke height.
_THICK = 33 / 124
_GAP = 15 / 124
_SLANT = 36 / 124

_LEFT = QtGui.QColor("#258DFF")
_RIGHT = QtGui.QColor("#36B8F9")
_INK = QtGui.QColor("#F4F7FB")


def mark_width(height: float) -> float:
    return height * (_SLANT + _THICK * 2 + _GAP)


def paint_mark(painter: QtGui.QPainter, x: float, y: float, height: float) -> float:
    """Paint the two pen strokes. Returns the width they occupy."""
    thick = height * _THICK
    gap = height * _GAP
    slant = height * _SLANT
    for index, color in enumerate((_LEFT, _RIGHT)):
        origin = x + index * (thick + gap)
        path = QtGui.QPainterPath()
        path.moveTo(origin + slant, y)
        path.lineTo(origin + slant + thick, y)
        path.lineTo(origin + thick, y + height)
        path.lineTo(origin, y + height)
        path.closeSubpath()
        gradient = QtGui.QLinearGradient(origin, y, origin + thick * 0.4, y + height)
        gradient.setColorAt(0.0, color.lighter(114))
        gradient.setColorAt(1.0, color)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawPath(path)
    return mark_width(height)


_WORD = "Kvelyra"


def wordmark_font(pixel_size: int) -> QtGui.QFont:
    """Italic serif set beside the strokes. Georgia is the face in the chosen mark."""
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
    """The two strokes alone, for the title bar and other small slots."""

    def __init__(self, parent=None, height: int = 16):
        super().__init__(parent)
        self._height = height
        self.setFixedSize(max(1, math.ceil(mark_width(height))), height)
        self.setAutoFillBackground(False)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        paint_mark(painter, 0, 0, self._height)
        painter.end()


@designer_form
class KvelyraLockup(QtWidgets.QWidget):
    """Welcome-page lockup: the two strokes, then the name in italic."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("welcomeBrand")
        self.setAutoFillBackground(False)
        self._font = wordmark_font(34)
        self._layout = self._measure()
        self.setFixedSize(self._layout["size"])

    def _measure(self) -> dict:
        mark_h = 58.0
        gap = 16.0
        margin = 6.0
        width = mark_width(mark_h)
        ink = QtGui.QPainterPath()
        ink.addText(0, 0, self._font, _WORD)
        bounds = ink.boundingRect()
        # The italic sits on the vertical middle of the strokes.
        baseline = mark_h / 2 - bounds.center().y()
        text_x = width + gap - bounds.x()
        top = min(0.0, baseline + bounds.top())
        bottom = max(mark_h, baseline + bounds.bottom())
        right = text_x + bounds.right()
        shift_x = margin
        shift_y = margin - top
        return {
            "size": QtCore.QSize(
                math.ceil(right + shift_x + margin),
                math.ceil(bottom + shift_y + margin),
            ),
            "mark": QtCore.QPointF(shift_x, shift_y),
            "mark_h": mark_h,
            "text": QtCore.QPointF(text_x + shift_x, baseline + shift_y),
        }

    def paintEvent(self, event):
        layout = self._layout
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing, True)
        paint_mark(painter, layout["mark"].x(), layout["mark"].y(), layout["mark_h"])
        text = QtGui.QPainterPath()
        text.addText(layout["text"], self._font, _WORD)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(_INK)
        painter.drawPath(text)
        painter.end()
