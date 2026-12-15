"""Kvelyra application styling and visual design system integration."""

from __future__ import annotations

import os
import re
from pathlib import Path
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPalette
from PyQt6.QtWidgets import QApplication

from core.logging_config import get_logger
from design.themes import THEMES, terminal_colors
from utils.settings_manager import get_settings_manager

logger = get_logger("styling")

# Typography aligned with Cursor: Inter (UI) + JetBrains Mono (code), with sane fallbacks.
DEFAULT_EDITOR_FONT = "Consolas" if os.name == "nt" else "DejaVu Sans Mono"
DEFAULT_EDITOR_FONT_SIZE = 12
DEFAULT_UI_FONT_SIZE = 13

UI_FONT_CANDIDATES = (
    "Inter",
    "Segoe UI Variable Text",
    "Segoe UI Variable Display",
    "Segoe UI",
    "SF Pro Text",
    "Corbel",
    "Arial",
)
MONO_FONT_CANDIDATES = (
    "JetBrains Mono",
    "Cascadia Code",
    "Consolas",
    "Fira Code",
    "Courier New",
)
LINUX_UI_FONT_CANDIDATES = (
    "Ubuntu",
    "Noto Sans",
    "DejaVu Sans",
    "Liberation Sans",
) + UI_FONT_CANDIDATES
LINUX_MONO_FONT_CANDIDATES = (
    "JetBrains Mono",
    "DejaVu Sans Mono",
    "Liberation Mono",
    "Noto Sans Mono",
    "Ubuntu Mono",
    "Fira Code",
    "Courier New",
)


def _ui_candidates() -> tuple:
    return UI_FONT_CANDIDATES if os.name == "nt" else LINUX_UI_FONT_CANDIDATES


def _mono_candidates() -> tuple:
    return MONO_FONT_CANDIDATES if os.name == "nt" else LINUX_MONO_FONT_CANDIDATES


def is_font_available(family: str) -> bool:
    """True when the desktop actually has this family installed."""
    if not family:
        return False
    try:
        return QtGui.QFontInfo(QtGui.QFont(family)).exactMatch()
    except Exception:
        return False


def resolve_ui_font() -> str:
    """Pick the interface font: user choice, else the first installed candidate."""
    try:
        preferred = str(get_settings_manager().get_setting("ui_font", "") or "").strip()
    except Exception:
        preferred = ""
    if preferred and is_font_available(preferred):
        return preferred
    for candidate in _ui_candidates():
        if is_font_available(candidate):
            return candidate
    return "Segoe UI" if os.name == "nt" else "sans-serif"


def resolve_mono_font() -> str:
    """Pick the monospace font used by the editor and terminal."""
    try:
        preferred = str(get_settings_manager().get_setting("editor_font", "") or "").strip()
    except Exception:
        preferred = ""
    if preferred and is_font_available(preferred):
        return preferred
    for candidate in _mono_candidates():
        if is_font_available(candidate):
            return candidate
    return "Consolas" if os.name == "nt" else "monospace"


def editor_font_families() -> list[str]:
    """Faces the editor can switch to. Proportional UI faces come first.

    Segoe UI is the stock VS Code interface font on Windows. Monospace faces
    stay available after it.
    """
    database = QtGui.QFontDatabase
    installed = list(database.families())
    proportional_names = (
        "Segoe UI Variable",
        "Segoe UI",
        "Ubuntu",
        "Noto Sans",
        "DejaVu Sans",
    )
    proportional = [name for name in proportional_names if name in installed]
    preferred = [
        name for name in _mono_candidates() if name in installed and name not in proportional
    ]
    fixed = sorted(
        name
        for name in installed
        if name not in proportional and name not in preferred and database.isFixedPitch(name)
    )
    families = proportional + preferred + fixed
    if families:
        return families
    return ["Segoe UI"] if os.name == "nt" else ["sans-serif"]


_ui_font_cache: dict = {"key": None, "value": None}


def ui_font_family() -> str:
    """Cached resolved interface font for painters that build ``QFont`` objects.

    Recomputing ``QFontInfo`` on every repaint would be wasteful, so the result
    is cached and invalidated when the ``ui_font`` setting changes.
    """
    try:
        key = str(get_settings_manager().get_setting("ui_font", "") or "")
    except Exception:
        key = ""
    if _ui_font_cache["value"] is None or _ui_font_cache["key"] != key:
        _ui_font_cache["key"] = key
        _ui_font_cache["value"] = resolve_ui_font()
    return _ui_font_cache["value"]


def ui_qfont(point_size: int = 9, weight=None, bold: bool = False) -> QFont:
    """Interface font as a configured ``QFont``."""
    font = QFont(ui_font_family(), int(point_size))
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
    if bold:
        font.setBold(True)
    elif weight is not None:
        font.setWeight(weight)
    return font


def _set_windows_app_identity():
    """Give Windows a stable AppUserModelID so the taskbar uses Kvelyra identity.

    When running from Python, Windows can otherwise group the window under the
    Python/Qt host and display the generic Python icon.
    """
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Kvelyra.Kvelyra.1")
    except Exception:
        pass


def _load_design_qss(base_path: Path) -> str:
    """Load the single source of truth for the Kvelyra visual system."""
    qss_path = base_path / "design" / "theme.qss"
    try:
        qss = qss_path.read_text(encoding="utf-8")
        icons = base_path / "design" / "icons"
        qss = re.sub(
            r"url\(icons/([\w.-]+)\)", lambda match: f'url("{(icons / match[1]).as_posix()}")', qss
        )
        # The base stylesheet uses design tokens rather than hard-coded theme islands.
        # This keeps every widget on the same surface when the user changes theme.
        sm = get_settings_manager()
        settings = sm.get_all_settings()
        theme = str(settings.get("theme", "dark"))
        preset = THEMES.get(theme, THEMES["dark"])
        colors = {key: settings.get(key, value) for key, value in preset.items()}
        accent = colors.get("accent_color", "#5EA6FF")
        selection = colors.get("selection_background", "#243B5C")
        token_map = {
            "#181818": colors.get("app_background", "#181818"),
            "#1E1E1E": colors.get("editor_background", "#1E1E1E"),
            "#242424": colors.get("input_background", "#242424"),
            "#2A2D2E": colors.get("hover_background", "#2A2D2E"),
            "#37373D": colors.get("active_background", "#37373D"),
            "#264F78": selection,
            "#04395E": selection,
            "#2B2B2B": colors.get("border_color", "#2B2B2B"),
            "#0078D4": accent,
            "#007FD4": accent,
            "#00F2FE": accent,
            "#1A8BE0": QColor(accent).lighter(112).name(),
            "#D4D4D4": colors.get("text_primary", "#D4D4D4"),
            "#A8A8A8": colors.get("text_secondary", "#A8A8A8"),
        }
        # Flat surfaces derived from the active palette keep both light and
        # dark themes readable without gradients or decorative highlights.
        surface = QColor(colors.get("panel_background", "#252526"))
        foreground = QColor(colors.get("text_primary", "#D4D4D4"))

        def tint(amount):
            return QColor(
                *[
                    round(a + (b - a) * amount)
                    for a, b in zip(surface.getRgb()[:3], foreground.getRgb()[:3])
                ]
            ).name()

        light = theme == "light"
        # Resolve legacy literals in one pass, including user overrides.
        for literals, target in (
            ("151517 141416 252526 202024", colors["panel_background"]),
            ("1F1F22 18181B 313131", colors["input_background"]),
            ("232325 2C2C2E 2C2C30 343436 343437 3A3A3A", colors["hover_background"]),
            ("2A2A2A 2A2D33 313134 323234 333335 3D3D40 4D4D4D", colors["active_background"]),
            ("2A2A2C 2E2E32 353539 3A3A3C 3A3A3E 3A3A3F 3D434D", colors["border_color"]),
            ("3C3C3C 404046 424242 454545 4A4A4C", tint(0.27)),
            ("4F4F4F", tint(0.42)),
            ("CCCCCC E7E7E7 EDEDED F0F0F0 E6E6E8 D8D8DA", colors["text_primary"]),
            (
                "BBBBBB 8C8C8C 9D9D9D 868686 A0A0A2 AAAAAD 8A8A8E 8B949E "
                "90959E 777A80 A4AAB5 6E6E6E 6E6E70 5E5E62 5A5A5A",
                colors["text_secondary"],
            ),
            ("1A2433 1A2330 1C2D42 2C5A7A", selection),
            ("234E7B 3D4A5C 3D5A78", colors["border_color"]),
            ("58A6FF 5EA6FF 79B8FF 7FB3E8 8FB4D9 0E639C", accent),
        ):
            token_map.update({"#" + value: target for value in literals.split()})
        qss = re.sub(r"#[0-9A-Fa-f]{6}\b", lambda m: token_map.get(m[0].upper(), m[0]), qss)

        # Choose the more legible black/white foreground by relative luminance.
        def linear(c):
            return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

        r, g, b, _ = QColor(accent).getRgbF()
        luminance = 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)
        dark_ink = luminance > 0.179
        glass_tokens = {
            "@on_accent@": "#000000" if dark_ink else "#FFFFFF",
            "@accent_hover@": (
                QColor(accent).lighter(110) if dark_ink else QColor(accent).darker(110)
            ).name(),
            "@card_hover@": colors["hover_background"],
            "@card_border@": colors["border_color"],
            "@agent_canvas@": "#f8f8fb" if light else "#18191e",
            "@agent_panel@": "#f1f2f7" if light else "#202127",
            "@agent_card@": "#ffffff" if light else "#292b33",
            "@agent_edge@": "#d9dbe5" if light else "#393b46",
            "@agent_composer_edge@": "#9a9daa" if light else "#777a88",
            "@agent_accent@": "#67569d" if light else "#b8a9eb",
            "@agent_tint@": "#eae6f5" if light else "#322e40",
            "@glass_surface@": tint(0.035),
            "@glass_border@": tint(0.32 if light else 0.18),
            "@glass_hover@": tint(0.14),
            "@glass_menu@": tint(0.025),
            "@glass_text@": foreground.name(),
            "@chat_warning@": "#825100" if surface.lightness() >= 128 else "#E2B86B",
            "@markdown_paper@": tint(0.075),
            "@markdown_text@": colors["text_primary"],
            "@glass_focus@": accent,
            "@soft_border@": tint(0.25 if light else 0.10),
            "@splitter_border@": tint(0.32) if light else colors["border_color"],
            "@muted_text@": colors.get("text_secondary", "#9DAEC1"),
            "@interaction_text@": foreground.name() if light else "#FFFFFF",
            "@tab_indicator@": colors["accent_color"] if light else colors["editor_background"],
            "@ai_panel_background@": (
                colors["panel_background"] if light else colors["app_background"]
            ),
            "@omni_pill_bg@": colors.get("input_background", "#1A2430"),
            "@omni_pill_border@": colors.get("border_color", "#2A3542"),
            "@omni_pill_border_hover@": QColor(colors.get("border_color", "#2A3542"))
            .lighter(112)
            .name(),
        }
        if theme == "graphite":
            glass_tokens.update(
                {
                    "@agent_canvas@": colors["editor_background"],
                    "@agent_panel@": colors["panel_background"],
                    "@agent_card@": colors["input_background"],
                    "@agent_edge@": colors["border_color"],
                    "@agent_composer_edge@": tint(0.32),
                    "@agent_accent@": accent,
                    "@agent_tint@": selection,
                }
            )
        glass_tokens["@title_surface@"] = colors["app_background"]
        glass_tokens["@title_divider@"] = colors["border_color"]
        glass_tokens["@panel@"] = colors["panel_background"]
        for token, value in glass_tokens.items():
            qss = qss.replace(token, value)
        for role, value in terminal_colors(theme).items():
            qss = qss.replace(f"@terminal_{role}@", value)
        # Typography tokens: the family is resolved once and substituted here so
        # every rule uses the same interface font.
        qss = qss.replace("@ui_font@", resolve_ui_font())
        qss = qss.replace("@mono_font@", resolve_mono_font())
        return qss
    except OSError:
        logger.exception("Kvelyra operation failed")
        return ""


def user_appearance_qss(settings: dict, ui_font_size: int) -> str:
    """Appearance overrides a user can change, appended to the design system.

    Only *values* live here; the block must never paint a background on a
    generic ``QWidget``. That selector also matches labels, tool buttons and
    check boxes, and because this block is appended last it would override the
    design's ``background: transparent`` rule: the text would then paint the
    window colour on top of cards, inputs and buttons — visible as rectangles
    whose background does not match the widget they sit on.
    """
    app_background = settings.get('app_background', '#181818')
    text_primary = settings.get('text_primary', '#CCCCCC')
    editor_background = settings.get('editor_background', '#1E1E1E')
    input_background = settings.get('input_background', '#313131')
    ui_family = resolve_ui_font()
    editor_font = settings.get("editor_font", DEFAULT_EDITOR_FONT)
    editor_font_size = int(
        settings.get("editor_font_size", DEFAULT_EDITOR_FONT_SIZE) or DEFAULT_EDITOR_FONT_SIZE
    )
    terminal_font_size = int(settings.get("terminal_font_size", 12) or 12)
    tab_height = int(settings.get('tab_height', 35) or 35)
    chip_px = max(12, ui_font_size)
    return f"""QWidget {{ font-family: '{ui_family}'; font-size: {ui_font_size}px; }}
* {{ color: {text_primary}; }}
QMainWindow, QDialog {{ background: {app_background}; }}
QFrame#activityBar, QFrame#sidePanel, QFrame#explorerHeader {{ background: {app_background}; }}
QLabel#aiUserBubbleText, QLabel#aiAssistantBubbleText, QPlainTextEdit#aiInput {{
    font-size: {ui_font_size + 1}px;
}}
QToolButton#aiAccessMode, QToolButton#aiScopeButton, QToolButton#aiModelButton {{
    font-size: {chip_px}px;
}}
QLabel#aiStatsLine {{ font-size: {max(13, chip_px)}px; }}
QPlainTextEdit, QTextEdit#codeEditor {{
    background: {editor_background};
    color: {text_primary};
    font-family: '{editor_font}';
    font-size: {editor_font_size}pt;
}}
QTextEdit#terminalScreen {{ font-family: '{editor_font}'; font-size: {terminal_font_size}pt; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {input_background}; color: {text_primary}; }}
QTabWidget#editorGroupPrimary QTabBar::tab, QTabWidget#editorGroupSecondary QTabBar::tab {{
    min-height: {tab_height}px;
}}
"""


class _DesignSystemEventFilter(QtCore.QObject):
    """Legacy event filter retained for the main module's re-export."""

    def eventFilter(self, watched, event):
        return False


class _WorkbenchStyle(QtWidgets.QProxyStyle):
    """Collapse vertical scrollbar rails without changing scroll ranges."""

    def pixelMetric(self, metric, option=None, widget=None):
        if (
            metric == QtWidgets.QStyle.PixelMetric.PM_ScrollBarExtent
            and isinstance(widget, QtWidgets.QScrollBar)
            and widget.orientation() == Qt.Orientation.Vertical
        ):
            return 0
        return super().pixelMetric(metric, option, widget)


def _apply_palette(app, settings):
    preset = THEMES.get(str(settings.get("theme", "dark")), THEMES["dark"])
    colors = {k: settings.get(k, v) for k, v in preset.items()}
    signature = tuple(
        colors[key]
        for key in (
            "app_background",
            "text_primary",
            "editor_background",
            "panel_background",
            "input_background",
            "selection_background",
        )
    )
    if getattr(app, "_codelane_palette_signature", None) == signature:
        return
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(colors["app_background"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(colors["text_primary"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(colors["editor_background"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(colors["panel_background"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(colors["input_background"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(colors["text_primary"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(colors["text_primary"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(colors["input_background"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(colors["text_primary"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(colors["selection_background"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(colors["text_primary"]))
    app.setPalette(palette)
    app._codelane_palette_signature = signature


def apply_workbench_style(app, base_path, screen, settings):
    """Install the final stylesheet before constructing the widget tree."""
    from app.ui_scale import apply_ui_scale, effective_scale

    _apply_palette(app, settings)
    size = max(12, min(15, int(settings.get("ui_font_size", 13))))
    qss = _load_design_qss(base_path) + "\n" + user_appearance_qss(settings, size)
    scale = effective_scale(screen, settings.get("ui_scale_percent", 100))
    apply_ui_scale(app, scale, stylesheet_provider=lambda: qss)
    font = ui_qfont(9)
    font.setPointSizeF(9 * scale / 100)
    if app.font() != font:
        app.setFont(font)
    return scale


def setup_application_style(app: QApplication, base_path: Path):
    """Apply persisted theme and uniform typography before the first workbench widget is created."""
    app.setStyle(_WorkbenchStyle("Fusion"))
    app.setFont(ui_qfont(9))
    apply_workbench_style(
        app, base_path, app.primaryScreen(), get_settings_manager().get_all_settings()
    )
    # Prefer the official mark (two slashes) for the window/taskbar icon.
    icon_candidates = [
        base_path / "src" / "Kvelyra.ico",
        base_path / "src" / "icon_app_256.png",
        base_path / "src" / "icon_app.png",
    ]
    app_icon = next((p for p in icon_candidates if p.exists()), icon_candidates[-1])
    app.setWindowIcon(QIcon(str(app_icon)))
    _set_windows_app_id(app_icon)


def _set_windows_app_id(icon_path=None):
    """Group Kvelyra under its own taskbar button on Windows.

    Without an explicit AppUserModelID, Windows attributes the window to
    ``python.exe``/the launcher and shows *their* icon in the taskbar, even
    though ``setWindowIcon`` is set. The ID must be set before the first
    top-level window is shown.
    """
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Kvelyra.Workbench.1")
    except Exception:
        get_logger("styling").debug("AppUserModelID not set", exc_info=True)
