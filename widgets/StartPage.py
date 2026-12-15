"""Shared desktop start-page presentation."""

from PyQt6 import QtCore, QtGui, QtWidgets

from design.panoramas import panorama
from utils.settings_manager import get_settings_manager


def scale_px(value):
    # Import lazily because app.__init__ loads the main window and its tabs.
    from app.ui_scale import scale_px as scaled
    return scaled(value)


class FittedLabel(QtWidgets.QLabel):
    """Elide on resize, keeping the full string available to assistive tools."""
    def __init__(self, name, text="", middle=False):
        super().__init__()
        self.setObjectName(name)
        self.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.setIndent(0)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        self._mode = QtCore.Qt.TextElideMode.ElideMiddle if middle else QtCore.Qt.TextElideMode.ElideRight
        self.setText(text)

    def setText(self, text):
        self._full = text
        self.setToolTip(text)
        self.setAccessibleName(text)
        self._fit()

    def _fit(self):
        super().setText(self.fontMetrics().elidedText(self._full, self._mode, max(1, self.contentsRect().width())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QtCore.QEvent.Type.FontChange and hasattr(self, "_full"):
            self._fit()


class StartBanner(QtWidgets.QWidget):
    """A quiet, scalable landscape behind the page heading."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("startBanner")
        self.setMinimumHeight(scale_px(234))
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)

    def paintEvent(self, event):
        if self.width() < scale_px(345):
            return
        try:
            theme = get_settings_manager().get_setting("theme", "graphite")
        except RuntimeError:
            theme = "light" if self.palette().windowText().color().lightness() < 128 else "graphite"
        sky = panorama(theme, self.devicePixelRatioF())
        width = min(self.width() * (.76 if self.width() < scale_px(580) else .85), self.height() * 3.25)
        height = width * .31
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        target = QtCore.QRectF(self.width() - width, (self.height() - height) * .45, width, height)
        painter.drawPixmap(target, sky, QtCore.QRectF(sky.rect()))
        painter.end()


def start_page(owner, width):
    """Center short pages. Scroll the whole content in short or split editors."""
    outer = QtWidgets.QVBoxLayout(owner)
    outer.setContentsMargins(0, 0, 0, 0)
    scroll = QtWidgets.QScrollArea()
    scroll.setObjectName("startPageScroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.viewport().setObjectName("startPageViewport")
    outer.addWidget(scroll)
    body = QtWidgets.QWidget()
    body.setObjectName("startPageBody")
    scroll.setWidget(body)
    frame = QtWidgets.QVBoxLayout(body)
    frame.setContentsMargins(0, scale_px(12), 0, scale_px(24))
    frame.setSpacing(0)
    frame.addStretch(2)
    content = QtWidgets.QWidget()
    content.setObjectName("startPageContent")
    content.setMaximumWidth(scale_px(width))
    content.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Maximum)
    center = QtWidgets.QHBoxLayout()
    center.setSpacing(0)
    center.addStretch(1)
    center.addWidget(content, 100)
    center.addStretch(1)
    frame.addLayout(center)
    frame.addStretch(3)
    page = QtWidgets.QVBoxLayout(content)
    page.setContentsMargins(scale_px(20), 0, scale_px(20), 0)
    page.setSpacing(scale_px(16))
    return page
