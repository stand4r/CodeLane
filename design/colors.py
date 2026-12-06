"""Central workbench visual tokens (aligned with the Midnight preset)."""

from design.themes import THEMES


COLORS = {
    "bg_app": "#0F141A",
    "bg_editor": "#181F28",
    "bg_sidebar": "#0F141A",
    "bg_activity": "#121923",
    "bg_panel": "#121923",
    "bg_input": "#1A2430",
    "bg_hover": "#212C3A",
    "bg_active": "#293748",
    "bg_selection": "#243B5C",
    "border": "#2A3542",
    "border_focus": "#5EA6FF",
    "accent": "#5EA6FF",
    "accent_hover": "#7BB5FF",
    "text_primary": "#E3ECF7",
    "text_secondary": "#9DAEC1",
    "text_muted": "#7A8B9E",
    "text_disabled": "#5C6A7A",
    "danger": "#E8877F",
    "warning": "#D4B06A",
    "success": "#7BC89A",
    "info": "#7EB8E8",
    "secondary_accent": "#8BA3B8",
    "secondary_accent_hover": "#9DB4C8",
    "teal": "#6BB8A8",
}


def workbench_accent(fallback: str | None = None) -> str:
    """Resolved accent for inline styles (respects theme preset + overrides)."""
    from utils.settings_manager import get_settings_manager

    try:
        sm = get_settings_manager()
    except RuntimeError:
        return fallback or COLORS["accent"]
    theme = str(sm.get_setting("theme", "midnight"))
    preset = THEMES.get(theme, THEMES["midnight"])
    default = fallback or preset.get("accent_color", "#5EA6FF")
    return str(sm.get_setting("accent_color", default))
