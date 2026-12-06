"""Installed application catalog and current user's default associations."""
from __future__ import annotations

import os
import json
import shutil
from pathlib import Path
from typing import Any

from core.subprocess_utils import run_hidden


def _windows_apps() -> list[dict[str, str]]:
    import winreg

    apps: dict[tuple[str, str], dict[str, str]] = {}
    uninstall = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive, scope in ((winreg.HKEY_LOCAL_MACHINE, "machine"),
                        (winreg.HKEY_CURRENT_USER, "user")):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                root = winreg.OpenKey(hive, uninstall, 0, winreg.KEY_READ | view)
            except OSError:
                continue
            with root:
                for index in range(winreg.QueryInfoKey(root)[0]):
                    try:
                        with winreg.OpenKey(root, winreg.EnumKey(root, index)) as key:
                            def value(name: str) -> str:
                                try:
                                    return str(winreg.QueryValueEx(key, name)[0] or "")
                                except OSError:
                                    return ""
                            name = value("DisplayName").strip()
                            if not name or value("SystemComponent") == "1":
                                continue
                            row = {"name": name, "version": value("DisplayVersion"),
                                   "publisher": value("Publisher"), "location": value("InstallLocation"),
                                   "source": "registry", "scope": scope}
                            apps[(name.casefold(), row["version"])] = row
                    except OSError:
                        continue
    # Start menu entries cover portable applications and apps without an uninstall key.
    menu_roots = [Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
                  Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft/Windows/Start Menu/Programs"]
    for root in menu_roots:
        if not root.is_dir():
            continue
        for shortcut in root.rglob("*.lnk"):
            name = shortcut.stem.strip()
            key = (name.casefold(), "")
            if name and not any(existing[0] == key[0] for existing in apps):
                apps[key] = {"name": name, "version": "", "publisher": "",
                             "location": str(shortcut), "source": "start_menu", "scope": "user"}
    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if powershell:
        try:
            result = run_hidden([powershell, "-NoProfile", "-NonInteractive", "-Command",
                                 "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                                 "Get-AppxPackage | Select-Object Name,Version,Publisher,InstallLocation "
                                 "| ConvertTo-Json -Compress"],
                                capture_output=True, timeout=20)
            if result.returncode == 0 and result.stdout:
                packages = json.loads(result.stdout.decode("utf-8-sig", errors="replace"))
                for package in packages if isinstance(packages, list) else [packages]:
                    name = str(package.get("Name") or "")
                    if name:
                        version = str(package.get("Version") or "")
                        apps[(name.casefold(), version)] = {
                            "name": name, "version": version,
                            "publisher": str(package.get("Publisher") or ""),
                            "location": str(package.get("InstallLocation") or ""),
                            "source": "appx", "scope": "user"}
        except (OSError, ValueError, TimeoutError):
            pass
    return list(apps.values())


def _linux_apps() -> list[dict[str, str]]:
    roots = [Path.home() / ".local/share/applications", Path("/usr/local/share/applications"),
             Path("/usr/share/applications")]
    apps = {}
    for root in roots:
        if not root.is_dir():
            continue
        for desktop in root.glob("*.desktop"):
            try:
                lines = desktop.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            fields = dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
            if fields.get("Type", "Application") != "Application" or fields.get("Hidden") == "true":
                continue
            name = fields.get("Name", desktop.stem)
            apps.setdefault(desktop.name, {"name": name, "version": "", "publisher": "",
                                           "location": fields.get("Exec", ""), "source": "desktop_file",
                                           "scope": "user" if root == roots[0] else "machine"})
    return list(apps.values())


def installed_apps(offset: int = 0, limit: int = 100, query: str = "") -> dict[str, Any]:
    apps = _windows_apps() if os.name == "nt" else _linux_apps()
    if query:
        apps = [app for app in apps if query.casefold() in app["name"].casefold()]
    apps.sort(key=lambda app: (app["name"].casefold(), app["source"]))
    start, size = max(0, int(offset)), max(1, min(500, int(limit)))
    return {"count": len(apps), "offset": start,
            "next_offset": start + size if start + size < len(apps) else None,
            "apps": apps[start:start + size]}


def default_apps(offset: int = 0, limit: int = 100, query: str = "") -> dict[str, Any]:
    """Return user selected file and URL handlers; Windows reads UserChoice."""
    rows = []
    if os.name == "nt":
        import winreg

        def registry_value(hive, path, field="ProgId"):
            try:
                with winreg.OpenKey(hive, path) as key:
                    return str(winreg.QueryValueEx(key, field)[0])
            except OSError:
                return ""

        app_names = {}
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r"Software\RegisteredApplications") as key:
                    registrations = [(winreg.EnumValue(key, i)[0], winreg.EnumValue(key, i)[1])
                                     for i in range(winreg.QueryInfoKey(key)[1])]
            except OSError:
                registrations = []
            for name, capabilities in registrations:
                for category in ("FileAssociations", "UrlAssociations"):
                    try:
                        with winreg.OpenKey(hive, str(capabilities) + "\\" + category) as key:
                            for i in range(winreg.QueryInfoKey(key)[1]):
                                prog_id = str(winreg.EnumValue(key, i)[1])
                                app_names.setdefault(prog_id.casefold(), name)
                    except OSError:
                        continue

        groups = [
            (r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts", "file"),
            (r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations", "url"),
        ]
        for base, kind in groups:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as key:
                    names = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
            except OSError:
                names = []
            for name in names:
                prog_id = registry_value(winreg.HKEY_CURRENT_USER, base + "\\" + name + r"\UserChoice")
                if not prog_id and kind == "file":
                    prog_id = registry_value(winreg.HKEY_CLASSES_ROOT, name, "")
                if prog_id:
                    label = registry_value(winreg.HKEY_CLASSES_ROOT, prog_id, "")
                    rows.append({"association": name, "kind": kind, "program_id": prog_id,
                                 "application": app_names.get(prog_id.casefold()) or label or prog_id})
        # Include machine defaults even when the user has not overridden them.
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "") as key:
                extensions = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
        except OSError:
            extensions = []
        known = {row["association"] for row in rows}
        for extension in extensions:
            if not extension.startswith(".") or extension in known:
                continue
            prog_id = registry_value(winreg.HKEY_CLASSES_ROOT, extension, "")
            if prog_id:
                label = registry_value(winreg.HKEY_CLASSES_ROOT, prog_id, "")
                rows.append({"association": extension, "kind": "file", "program_id": prog_id,
                             "application": app_names.get(prog_id.casefold()) or label or prog_id})
    else:
        import configparser

        paths = [Path.home() / ".config/mimeapps.list", Path.home() / ".local/share/applications/mimeapps.list",
                 Path("/usr/share/applications/defaults.list")]
        for path in paths:
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            if not path.is_file():
                continue
            try:
                parser.read(path, encoding="utf-8")
            except (OSError, configparser.Error):
                continue
            for association, application in parser.items("Default Applications") if parser.has_section("Default Applications") else ():
                rows.append({"association": association, "kind": "mime", "program_id": application,
                             "application": application})
    unique = {row["association"]: row for row in rows}
    rows = sorted(unique.values(), key=lambda row: row["association"].casefold())
    if query:
        rows = [row for row in rows if query.casefold() in (row["association"] + " " + row["application"]).casefold()]
    start, size = max(0, int(offset)), max(1, min(500, int(limit)))
    page = rows[start:start + size]
    if os.name == "nt":
        # Windows resolves packaged AppX ProgIDs through its association API.
        import ctypes
        from ctypes import wintypes

        assoc = ctypes.windll.shlwapi.AssocQueryStringW
        assoc.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR,
                          wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        assoc.restype = ctypes.HRESULT
        for row in page:
            length = wintypes.DWORD(512)
            buffer = ctypes.create_unicode_buffer(length.value)
            if assoc(0, 4, row["association"], None, buffer, ctypes.byref(length)) == 0 and buffer.value:
                row["application"] = buffer.value
    return {"count": len(rows), "offset": start,
            "next_offset": start + size if start + size < len(rows) else None,
            "defaults": page}
