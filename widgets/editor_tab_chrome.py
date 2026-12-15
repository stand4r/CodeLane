"""Размеры и codicon-иконки для кнопок запуска и разделения редактора."""

from __future__ import annotations

from PyQt6 import QtCore, QtGui, QtWidgets

from design.icons import codicon_icon


def editor_tab_codicon_color() -> str:
    palette = QtWidgets.QApplication.palette()
    return palette.color(QtGui.QPalette.ColorRole.ButtonText).name()


def set_editor_tab_codicon(button, name: str, icon_px: int, *, color: str | None = None) -> None:
    color = color or editor_tab_codicon_color()
    button.setIcon(codicon_icon(name, icon_px, color))
    button.setIconSize(QtCore.QSize(icon_px, icon_px))
    button.setProperty("editorCodicon", name)


def refresh_editor_group_chrome(group, scale=None) -> None:
    """Единые hit-area и размер глифов для run + split в углу вкладок редактора."""
    from app.ui_scale import scale_px

    btn = scale_px(28)
    icon = scale_px(16)
    chevron = scale_px(14)
    dropdown_w = scale_px(25)
    color = editor_tab_codicon_color()

    run_controls = getattr(group, "run_controls", None)
    if run_controls is not None:
        run_controls.play.setFixedHeight(btn)
        run_controls.dropdown.setFixedSize(dropdown_w, btn)
        from design.colors import workbench_accent
        set_editor_tab_codicon(run_controls.play, "run", icon, color=workbench_accent())
        set_editor_tab_codicon(run_controls.dropdown, "chevron-down", chevron, color=color)

    for button in getattr(group, "split_buttons", ()):
        button.setFixedSize(btn, btn)
        name = button.property("editorCodicon") or "split-horizontal"
        set_editor_tab_codicon(button, str(name), icon, color=color)
