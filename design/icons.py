"""Scalable Kvelyra workbench icons and bundled codicon glyphs."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Dict

from PyQt6 import QtCore, QtGui, QtSvg, QtWidgets

__all__ = [
    "CODICONS",
    "IconLabel",
    "git_icon",
    "ai_icon",
    "codicon_char",
    "codicon_font",
    "codicon_icon",
    "font_is_available",
    "FONT_FAMILY",
    "line_icon",
    "set_line_icon",
]

FONT_FAMILY = "codicon"

# Verified against the bundled ``codicon.ttf`` by rendering each glyph.
CODICONS: Dict[str, int] = {
    # Activity bar (matches VS Code's default activity bar)
    "files": 0xEA83,          # folder glyph (VS Code explorer icon is a folder
                              # silhouette; the "files" codepoint box reads as a
                              # 3D cube which looked wrong here)
    "document": 0xEB60,       # plain document
    "search": 0xEA6D,         # magnifier
    "arrow-left": 0xEA02,
    "arrow-right": 0xEA03,
    "home": 0xEA8A,
    "bookmark": 0xEA7A,
    "link-external": 0xED82,
    "cloud-download": 0xEAC2,
    "desktop-download": 0xE899,
    "account": 0xEB99,
    "source-control": 0xEA68, # branch graph
    "run": 0xEB2C,            # play triangle
    "debug": 0xEAD8,          # bug with play badge
    "split-horizontal": 0xEB56,
    "split-vertical": 0xEB57,
    "editor-layout": 0xEAE3,  # single editor group / close split
    "extensions": 0xEA64,     # connected nodes (blocks)
    "settings-gear": 0xEB51,  # gear
    "terminal": 0xEADF,       # terminal prompt
    "intelligence": 0xEB31,   # pulse / heartbeat
    # Explorer toolbar
    "new-file": 0xEA7F,       # document with plus
    "new-folder": 0xEA80,     # folder with plus
    "refresh": 0xEB37,        # circular arrows
    "collapse-all": 0xEAC5,   # double up-chevron
    "expand-all": 0xEAC4,     # double down-chevron
    # Trees / lists
    "chevron-right": 0xEAB6,
    "chevron-down": 0xEAB4,
    "chevron-up": 0xEAB7,
    "send": 0xEAB7,           # upward chevron used as the chat "send" affordance
    "folder": 0xEA8B,         # simple folder
    "folder-opened": 0xEAF7,  # open folder
    "file": 0xEA7B,           # document
    "file-code": 0xEA85,
    "symbol-file": 0xEB70,
    "symbol-class": 0xEB5B,
    "symbol-method": 0xEAB8,
    # Generic actions
    "close": 0xEA76,          # x
    "add": 0xEAB0,            # plus
    "more": 0xEA7C,           # three vertical dots (kebab)
    "trash": 0xEBE2,          # trash can
    "clear-all": 0xEABF,      # x over lines
    "chrome-minimize": 0xEABA, # underscore
    "chrome-maximize": 0xEAB9, # square outline
    "chrome-restore": 0xEABB,  # two squares
    "chrome-close": 0xEAB8,    # x
    "error": 0xEB47,          # octagon with x
    "stop": 0xEB47,
    "warning": 0xEA6C,        # triangle with !
    "check": 0xEAB2,          # check mark
    "checklist": 0xEB79,      # checklist / tasks
    "tasklist": 0xEB79,
    "tag": 0xEA85,
    "lightbulb": 0xEA61,
    "sparkle": 0xEBF0,
}

_FONT_LOADED: bool = False
_FONT_FAMILY_NAME: str = FONT_FAMILY


def _font_path() -> Path:
    return Path(__file__).resolve().parent / "fonts" / "codicon.ttf"


def _ensure_font() -> str:
    """Load the bundled codicon font once and return the usable family name."""
    global _FONT_LOADED, _FONT_FAMILY_NAME
    if _FONT_LOADED:
        return _FONT_FAMILY_NAME
    _FONT_LOADED = True
    path = _font_path()
    if not path.exists():
        return _FONT_FAMILY_NAME
    try:
        font_id = QtGui.QFontDatabase.addApplicationFont(str(path))
        if font_id >= 0:
            families = QtGui.QFontDatabase.applicationFontFamilies(font_id)
            if families:
                _FONT_FAMILY_NAME = families[0]
    except Exception:
        pass
    return _FONT_FAMILY_NAME


def font_is_available() -> bool:
    """True when the bundled codicon font was loaded successfully."""
    family = _ensure_font()
    try:
        return family in QtGui.QFontDatabase().families()
    except Exception:
        return False


def codicon_char(name: str) -> str:
    """Return the glyph character for a codicon name (empty if unknown)."""
    cp = CODICONS.get(name)
    return chr(cp) if cp else ""


def codicon_font(pixel_size: int = 16) -> QtGui.QFont:
    """QFont that renders codicon glyphs at *pixel_size* device-independent px."""
    family = _ensure_font()
    font = QtGui.QFont(family)
    font.setPixelSize(int(pixel_size))
    font.setStyleStrategy(QtGui.QFont.StyleStrategy.PreferAntialias)
    return font


@lru_cache(maxsize=2)
def _spark(cx, cy, radius, inner):
    path = QtGui.QPainterPath()
    path.moveTo(cx, cy - radius)
    d = inner / 2 ** 0.5
    path.quadTo(cx + d, cy - d, cx + radius, cy)
    path.quadTo(cx + d, cy + d, cx, cy + radius)
    path.quadTo(cx - d, cy + d, cx - radius, cy)
    path.quadTo(cx - d, cy - d, cx, cy - radius)
    path.closeSubpath()
    return path


@lru_cache(maxsize=1)
def _glyph_font():
    return QtGui.QRawFont(str(_font_path()), 16, QtGui.QFont.HintingPreference.PreferNoHinting)


@lru_cache(maxsize=128)
def _glyph_path(name):
    # The font is designed on a 16-unit grid with its baseline at the bottom.
    font = _glyph_font()
    indexes = font.glyphIndexesForString(codicon_char(name)) if font.isValid() else []
    if not indexes or not indexes[0]:
        return QtGui.QPainterPath()
    return font.pathForGlyph(indexes[0]).translated(0, 16)


def ai_icon(size: int = 16, color: str = "#868686", accent: str = "") -> QtGui.QIcon:
    """Scalable two-spark mark. The consuming widget sets the logical size."""
    return QtGui.QIcon(_VectorIconEngine("spark", "agent", color, accent))


def codicon_icon(name: str, size: int = 16, color: str = "#CCCCCC") -> QtGui.QIcon:
    """Keep the original glyph outline until the widget requests its target size."""
    if not codicon_char(name):
        return QtGui.QIcon()
    return QtGui.QIcon(_VectorIconEngine("glyph", name, color))


def codicon_pixmap(name: str, size: int = 16, color: str = "#CCCCCC") -> QtGui.QPixmap:
    return codicon_icon(name, size, color).pixmap(size, size)


def codicon_label(name: str, size: int = 16, color: str = "#CCCCCC", parent=None) -> QtWidgets.QLabel:
    """A QLabel that draws a single codicon glyph (used where QSS needs text)."""
    label = QtWidgets.QLabel(codicon_char(name), parent)
    label.setFont(codicon_font(size))
    label.setStyleSheet(f"background: transparent; border: none; color: {color};")
    label.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    label.setFixedSize(size + 4, size + 4)
    return label


# Shared stroke icons, in a 20 × 20 view box. These are rendered at paint
# time so the same outline stays crisp at different zoom levels and DPIs.
_LINE_PATHS = {
    "folder": "M2.5 6V4h6l2 2h7v10h-15z M3 8.5h14",
    "file": "M5 2.5h6l4 4v11H5z M11 3v4h4 M8 10h4 M8 13h3",
    "new-file": "M5 2.5h6l4 4v11H5z M11 3v4h4 M10 9v6 M7 12h6",
    "clear-terminal": "M3 5h14 M3 10h7 M3 15h6 M12 11l5 5 M17 11l-5 5",
    "terminal": "M3 5l5 5-5 5 M10 15h7",
    "sliders": "M3 6h4 M11 6h6 M3 14h7 M14 14h3 M7 6a2 2 0 1 0 4 0 2 2 0 1 0-4 0 M10 14a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
    "extensions": "M3 3h5v5H3z M12 3h5v5h-5z M3 12h5v5H3z M12 12h5v5h-5z",
    "spark": "M10 2c0 5.5 2.5 8 8 8-5.5 0-8 2.5-8 8 0-5.5-2.5-8-8-8 5.5 0 8-2.5 8-8z",
    "model": "M10 2l7 4v8l-7 4-7-4V6z M3 6l7 4 7-4 M10 10v8",
    "reasoning": "M7 13c0-2-3-2.5-3-6a6 6 0 0 1 12 0c0 3.5-3 4-3 6z M8 16h4 M9 18h2",
    "context": "M2 6l8-4 8 4-8 4z M2 10l8 4 8-4 M2 14l8 4 8-4",
    "paperclip": "M6 10l6-6a3 3 0 0 1 4 4l-8 8a4 4 0 0 1-6-6l8-8 M13 7l-6 6a1 1 0 0 1-2-2l5-5",
    "arrow-up": "M10 17V3M4 9l6-6 6 6",
    "arrow-down": "M10 3v14M4 11l6 6 6-6",
    "enter": "M16 4v7a2 2 0 0 1-2 2H4 M8 9l-4 4 4 4",
    "history": "M3 10a7 7 0 1 0 2-5L3 7 M3 3v4h4 M10 6v4l3 2",

    "back": "M12 5 7 10l5 5 M7 10h9",
    "forward": "M8 5l5 5-5 5 M4 10h9",
    "first": "M5 5v10 M13 5l-5 5 5 5 M8 10h8",
    "last": "M15 5v10 M7 5l5 5-5 5 M4 10h8",
    "up": "M5 12l5-5 5 5",
    "down": "M5 8l5 5 5-5",
    "add": "M4.5 10h11 M10 4.5v11",
    "tab-plus": "M2.2 10h15.6 M10 2.2v15.6",
    "minus": "M4.5 10h11",
    "close": "M5 5l10 10 M15 5 5 15",
    "reload": "M15.5 8a6 6 0 1 0 .4 4 M15.5 4v4h-4",
    "refresh": "M15.5 8a6 6 0 1 0 .4 4 M15.5 4v4h-4",
    "home": "M3 9l7-5.5L17 9 M5 8v8h3.5v-4h3v4H15V8",
    "bookmark": "M5.5 3.5h9V16L10 13l-4.5 3z",
    "external": "M9 5H4v11h11v-5 M11 3.5h5.5V9 M9 11l7.5-7.5",
    "profile": "M7 6a3 3 0 1 0 6 0 3 3 0 0 0-6 0 M4 16c0-6 12-6 12 0",
    "private": "M10 3l6 2.5-.5 6L13 15l-3 2-3-2-2.5-3.5L4 5.5z M7.5 10l1.5 1.5L12.5 8",
    "search": "M4 8a4 4 0 1 0 8 0 4 4 0 0 0-8 0m7 3 5 5",
    "download": "M10 2.8v9.2M6.6 9.2 10 12.6l3.4-3.4 M4.8 15.4h10.4",
    "replace": "M4 7h12l-3-3 M16 13H4l3 3",
    "outline": "M7 5h9 M7 10h9 M7 15h9 M4 5h.1 M4 10h.1 M4 15h.1",
    "fit-width": "M3 4v12 M17 4v12 M5 10h10 M7 8l-2 2 2 2 M13 8l2 2-2 2",
    "fit-page": "M8 4H4v4 M12 4h4v4 M16 12v4h-4 M8 16H4v-4",
    "rotate": "M13.5 6.5 10 3l-3.5 3.5 M10 3v5 M15.5 9a6 6 0 1 1-11 0",
    "moon": "M12 3.7A6.7 6.7 0 1 0 16.4 13 6 6 0 0 1 12 3.7z",
    # Navigation icons use the same 20-unit stroke grid as the workbench.
    "nav-todo": "M8 3h4l1 2H7z M6 4H4v13h12V4h-2 M7 11l2 2 4-5",
    "nav-scenario": "M3 4h14v12H3z M3 7h14 M7 4 5 7 M12 4l-2 3 M9 10l3 1.6L9 13z",
    "nav-intelligence": "M3 16.5h14 M5 13V9 M10 13V3 M15 13V6",
    "nav-settings-gear": (
        "M8 2.5h4l.5 2 1.6 1 2-.5 1.8 3-1.5 1.4v1.2L18 12l-2 3-2-.5-1.5 1-.5 2H8"
        "l-.5-2-1.6-1-2 .5-1.8-3 1.5-1.4V9.4L2 8l2-3 2 .5 1.5-1z "
        "M13 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0"
    ),
    # Сценарий: раскрытая книга (две страницы и корешок).
    "scenario": (
        "M10 4.4C8.4 3.3 5.6 3.3 3.8 4.6V15.8C5.6 14.6 8.4 14.6 10 15.8"
        "C11.6 14.6 14.4 14.6 16.2 15.8V4.6C14.4 3.3 11.6 3.3 10 4.4z"
        "M10 4.4V15.8"
    ),
    # Задачи: три пункта с галочками.
    "todo": (
        "M3.4 5.3l1.5 1.5 2.6-2.9 M9.2 5.6h7.4"
        "M3.4 10.2l1.5 1.5 2.6-2.9 M9.2 10.5h7.4"
        "M3.4 15.1l1.5 1.5 2.6-2.9 M9.2 15.4h7.4"
    ),
    "document": "M5 3h7l3 3v11H5z M12 3v4h3 M8 10h4 M8 13h4",
    "code": "M7 6l-4 4 4 4 M13 6l4 4-4 4 M11 5l-2 10",
    "copy": "M7 7h9v10H7z M4 13H3V3h9v1",
    "save": "M4 3h10l2 2v12H4z M7 3v5h6V3 M7 17v-5h6v5",
    "trash": "M4 5h12 M6 5l1 12h6l1-12 M8 5V3h4v2 M9 8v6 M11 8v6",
    "eye": "M2.5 10c2-4 5-5.5 7.5-5.5s5.5 1.5 7.5 5.5c-2 4-5 5.5-7.5 5.5S4.5 14 2.5 10z M8 10a2 2 0 1 0 4 0 2 2 0 0 0-4 0",
    "key": "M4 7a3.5 3.5 0 1 0 7 0 3.5 3.5 0 0 0-7 0m6 2.5 6 6m-1.5-1.5 1.5-1.5",
    "send": "M5 10l5-5 5 5 M10 5v11",
    "microphone": "M10 3.5a2 2 0 0 0-2 2v4a2 2 0 0 0 4 0v-4a2 2 0 0 0-2-2z M5.5 9a4.5 4.5 0 0 0 9 0 M10 13.5v3 M7.5 16.5h5",
    "stop": "M6 6h8v8H6z",
    "pause": "M7 4.5v11M13 4.5v11",
    "undo": "M7 4L3 8l4 4M3 8h9a4 4 0 1 1 0 8H9",
    "redo": "M13 4l4 4-4 4M17 8H8a4 4 0 1 0 0 8h3",
    "font-color": "M5 13 10 3l5 10 M7.5 9h5 M4 17h12",
    "highlight": "m6 10 7-7 4 4-7 7z M7 11l-3 3 2 2 3-3 M3 17h14",
    "volume": "M3 8h3l4-4v12l-4-4H3z M13 7q3 3 0 6 M15 4q6 6 0 12",
    "muted": "M3 8h3l4-4v12l-4-4H3z M13 8l4 4m0-4-4 4",
    "fullscreen": "M3 8V3h5 M12 3h5v5 M3 12v5h5 M12 17h5v-5",
    "loop": "M3 9V7q0-2 2-2h10m-2-2 2 2-2 2 M17 11v2q0 2-2 2H5m2 2-2-2 2-2",
    "play": "M6 4.5v11l9-5.5z",
    # Жук для кнопки отладки профиля запуска.
    "debug": "M7 8.5a3 3 0 0 1 6 0v3a3 3 0 0 1-6 0z M10 5.5V4 M8 4l-1.2-1.2 M12 4l1.2-1.2 M7 9H4 M16 9h-3 M7 12l-2.4 1.6 M13 12l2.4 1.6",
    "more": "M4.5 10h.1 M10 10h.1 M15.5 10h.1",
    "info": "M3 10a7 7 0 1 0 14 0 7 7 0 0 0-14 0 M10 9v5 M10 6h.1",
    "warning": "M10 3l7 13H3z M10 8v3.5 M10 14h.1",
    "check": "M4 10l4 4 8-8",
    "checklist": "M3 4h3v3H3z M8 5.5h9 M3 9h3v3H3z M8 10.5h9 M3 14h3v3H3z M8 15.5h9",
    "tasklist": "M3 4h3v3H3z M8 5.5h9 M3 9h3v3H3z M8 10.5h9 M3 14h3v3H3z M8 15.5h9",
    "tag": "M3 10l7-7h7v7l-7 7z M14 6h.1",
    "star": "M10 2.5l2.4 5.3 5.8.6-4.3 3.9 1.2 5.7L10 15l-5.1 3 1.2-5.7-4.3-3.9 5.8-.6z",
    "circle": "M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14z",
    "circle-check": "M10 2.5a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15z M6.5 10l2.4 2.4 4.6-4.6",
    "chevron-right": "M8 5l5 5-5 5",
    "chevron-down": "M5 8l5 5 5-5",
    "chevron-up": "M5 12l5-5 5 5",
    "split-right": "M3 4h14v12H3z M10 4v12",
    "split-down": "M3 4h14v12H3z M3 10h14",
    "unsplit": "M3 4h14v12H3z",

}


def _app_token():
    """Identify the running QApplication so cached renderers die with it."""
    app = QtWidgets.QApplication.instance()
    return id(app) if app is not None else None


@lru_cache(maxsize=96)
def _line_renderer(name, color, app_token=None):
    """Build a stroke renderer for one icon.

    ``app_token`` keeps the cache tied to the running QApplication: a renderer
    belongs to the application that created it, and reusing it after that
    application was torn down (tests, restart) raised
    "wrapped C/C++ object of type QSvgRenderer has been deleted".
    """
    path = _LINE_PATHS.get(name)
    if not path:
        if name in ("refresh", "reload"):
            path = _LINE_PATHS.get("reload") or _LINE_PATHS.get("refresh")
        else:
            path = _LINE_PATHS.get("info", "M5 5l10 10 M15 5 5 15")
    stroke_width = 1.55
    if name == "tab-plus":
        stroke_width = 1.85
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20">'
        f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{stroke_width}" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    return QtSvg.QSvgRenderer(QtCore.QByteArray(svg.encode("ascii")))


class _VectorIconEngine(QtGui.QIconEngine):
    """Render both QIcon.paint() and style-requested pixmaps from the original paths."""

    def __init__(self, kind, name, color, accent=None):
        super().__init__()
        self.kind = kind
        self.name = name
        self.color = QtGui.QColor(color).name() if color else None
        self.accent = QtGui.QColor(accent).name() if accent else None

    def clone(self):
        return _VectorIconEngine(self.kind, self.name, self.color, self.accent)

    def _ink(self):
        return self.color or QtWidgets.QApplication.palette().buttonText().color().name()

    def paint(self, painter, rect, mode, state):
        if rect.isEmpty():
            return
        color = self._ink()
        box = QtCore.QRectF(rect)
        edge = min(box.width(), box.height())
        painter.save()
        try:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            if mode == QtGui.QIcon.Mode.Disabled:
                painter.setOpacity(painter.opacity() * 0.42)
            painter.translate(box.center().x() - edge / 2, box.center().y() - edge / 2)
            if self.kind == "line":
                _line_renderer(self.name, color, _app_token()).render(
                    painter, QtCore.QRectF(0, 0, edge, edge)
                )
            else:
                painter.scale(edge / 16, edge / 16)
                if self.kind == "spark":
                    painter.fillPath(_spark(6.4, 6.2, 5.6, 1.5), QtGui.QColor(color))
                    painter.fillPath(_spark(12.2, 12.0, 3.0, 0.8), QtGui.QColor(self.accent or color))
                else:
                    painter.fillPath(_glyph_path(self.name), QtGui.QColor(color))
        finally:
            painter.restore()

    def pixmap(self, size, mode, state):
        return self.scaledPixmap(size, mode, state, 1.0)

    def scaledPixmap(self, size, mode, state, scale):
        # Qt 6.12 passes logical dimensions here. Rasterize at the target
        # pixel count before attaching the ratio, so there is no second resize.
        pixels = size * scale
        if pixels.isEmpty():
            return QtGui.QPixmap()
        key = (f"kvelyra:{self.kind}:{self.name}:{self._ink()}:{self.accent}:"
               f"{pixels.width()}x{pixels.height()}:{scale}:{mode == QtGui.QIcon.Mode.Disabled}")
        cached = QtGui.QPixmapCache.find(key)
        if cached is not None:
            return cached
        result = QtGui.QPixmap(pixels)
        result.fill(QtCore.Qt.GlobalColor.transparent)
        painter = QtGui.QPainter(result)
        try:
            self.paint(painter, result.rect(), mode, state)
        finally:
            painter.end()
        result.setDevicePixelRatio(scale)
        QtGui.QPixmapCache.insert(key, result)
        return result


@lru_cache(maxsize=24)
def git_icon(name):
    root = Path(__file__).resolve().parent
    path = root.parent / "src" / "icons" / "git.svg" if name == "git" else root / "icons" / f"git-{name}.svg"
    return QtGui.QIcon(str(path))


def line_icon(name, color=None):
    """Default strokes follow the active palette."""
    return QtGui.QIcon(_VectorIconEngine("line", name, color))


class IconLabel(QtWidgets.QLabel):
    """Keep the source icon so a screen change never upscales an old bitmap."""

    def __init__(self, size, icon=None, parent=None):
        super().__init__(parent)
        self._size = size
        self._icon = icon
        if icon is not None:
            self._refresh_icon()

    def setIcon(self, icon, size=None):
        self._icon = icon
        if size is not None:
            self._size = size
        self._refresh_icon()

    def _refresh_icon(self):
        size = QtCore.QSize(self._size, self._size)
        self.setPixmap(self._icon.pixmap(size, self.devicePixelRatioF()))

    def event(self, event):
        handled = super().event(event)
        if event.type() in (QtCore.QEvent.Type.DevicePixelRatioChange, QtCore.QEvent.Type.PaletteChange,
                            QtCore.QEvent.Type.Show) and getattr(self, "_icon", None) is not None:
            self._refresh_icon()
        return handled


def set_line_icon(control, name, size=16):
    control.setIcon(line_icon(name))
    if isinstance(control, QtWidgets.QToolButton) and control.text():
        control.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    if hasattr(control, "setIconSize"):
        control.setIconSize(QtCore.QSize(size, size))
