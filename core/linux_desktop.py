"""Per-user Linux desktop integration: menu entry, icon and file-manager actions.

Windows Explorer registration stays in ``core.shell_integration``. This module
writes XDG files for the current user and never touches the registry.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from core.app_version import app_root

__all__ = [
    "desktop_entry",
    "is_registered",
    "kde_service",
    "launcher_command",
    "nautilus_script",
    "register",
    "unregister",
]

APP_ID = "kvelyra"
DESKTOP_NAME = "kvelyra.desktop"
SCRIPT_NAME = "Открыть в Kvelyra"
ICON_SIZES = {
    16: "icon_app_16.png",
    32: "icon_app_32.png",
    64: "icon_app_64.png",
    128: "icon_app_128.png",
    256: "icon_app_256.png",
}


def data_home() -> Path:
    raw = os.environ.get("XDG_DATA_HOME", "").strip()
    return Path(raw) if raw else Path.home() / ".local" / "share"


def launcher_command() -> str:
    """Command that starts this checkout or frozen build, shell-quoted."""
    if getattr(sys, "frozen", False):
        return shlex.quote(sys.executable)
    return f"{shlex.quote(sys.executable)} {shlex.quote(str(app_root() / 'main.py'))}"


def desktop_entry(command: str | None = None) -> str:
    exec_line = command or launcher_command()
    return (
        "[Desktop Entry]\n"
        "Version=1.0\n"
        "Type=Application\n"
        "Name=Kvelyra\n"
        "GenericName=Редактор кода\n"
        "Comment=Открыть файл или папку в Kvelyra\n"
        f"Exec={exec_line} %F\n"
        "Icon=kvelyra\n"
        "Terminal=false\n"
        "Categories=Development;IDE;TextEditor;\n"
        "StartupWMClass=Kvelyra\n"
        "MimeType=inode/directory;text/plain;text/x-python;text/x-script.python;"
        "application/json;application/xml;text/markdown;text/x-csrc;text/x-c++src;"
        "text/html;application/javascript;text/x-shellscript;\n"
    )


def kde_service(command: str | None = None) -> str:
    exec_line = command or launcher_command()
    return (
        "[Desktop Entry]\n"
        "Type=Service\n"
        "MimeType=all/allfiles;inode/directory;\n"
        "Actions=openInKvelyra;\n"
        "X-KDE-Priority=TopLevel\n"
        "\n"
        "[Desktop Action openInKvelyra]\n"
        "Name=Открыть в Kvelyra\n"
        "Icon=kvelyra\n"
        f"Exec={exec_line} %F\n"
    )


def nautilus_script(command: str | None = None) -> str:
    exec_line = command or launcher_command()
    return (
        "#!/bin/sh\n"
        "set --\n"
        "while IFS= read -r path; do\n"
        '    [ -n "$path" ] && set -- "$@" "$path"\n'
        "done <<EOF\n"
        "$NAUTILUS_SCRIPT_SELECTED_FILE_PATHS\n"
        "EOF\n"
        'if [ "$#" -eq 0 ]; then\n'
        f"    exec {exec_line}\n"
        "fi\n"
        f'exec {exec_line} "$@"\n'
    )


def _script_path(root: Path | None = None) -> Path:
    return (root or data_home()) / "nautilus" / "scripts" / SCRIPT_NAME


def _desktop_path(root: Path | None = None) -> Path:
    return (root or data_home()) / "applications" / DESKTOP_NAME


def is_registered() -> bool:
    root = data_home()
    return _desktop_path(root).is_file() and _script_path(root).is_file()


def _install_icons(root: Path) -> None:
    for size, filename in ICON_SIZES.items():
        source = app_root() / "src" / filename
        if not source.is_file():
            continue
        dest = root / "icons" / "hicolor" / f"{size}x{size}" / "apps"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest / f"{APP_ID}.png")


def register() -> tuple[bool, list[str]]:
    """Write the menu entry, icon, KDE action and Nautilus script."""
    root = data_home()
    command = launcher_command()
    try:
        desktop = _desktop_path(root)
        desktop.parent.mkdir(parents=True, exist_ok=True)
        desktop.write_text(desktop_entry(command), encoding="utf-8", newline="\n")
        service = root / "kio" / "servicemenus" / DESKTOP_NAME
        service.parent.mkdir(parents=True, exist_ok=True)
        service.write_text(kde_service(command), encoding="utf-8", newline="\n")
        script = _script_path(root)
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(nautilus_script(command), encoding="utf-8", newline="\n")
        script.chmod(0o755)
        _install_icons(root)
    except OSError as exc:
        return False, [str(exc)]
    _refresh_caches(root)
    return True, []


def unregister() -> tuple[bool, list[str]]:
    root = data_home()
    targets = [
        _desktop_path(root),
        root / "kio" / "servicemenus" / DESKTOP_NAME,
        _script_path(root),
    ]
    targets.extend(
        root / "icons" / "hicolor" / f"{size}x{size}" / "apps" / f"{APP_ID}.png"
        for size in ICON_SIZES
    )
    errors: list[str] = []
    for path in targets:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            errors.append(f"{path}: {exc}")
    return not errors, errors


def _refresh_caches(root: Path) -> None:
    commands = (
        ["update-desktop-database", str(root / "applications")],
        ["gtk-update-icon-cache", "-f", "-t", str(root / "icons" / "hicolor")],
    )
    for command in commands:
        try:
            from core.subprocess_utils import run_hidden
            run_hidden(command, timeout=10, capture_output=True, check=False)
        except (OSError, subprocess.SubprocessError):
            continue
