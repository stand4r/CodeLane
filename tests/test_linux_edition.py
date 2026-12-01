"""Linux desktop integration and the Debian package layout."""
from __future__ import annotations

import io
import os
import tarfile
from pathlib import Path

from core import linux_desktop, shell_integration
from installer.linux.build_deb import build_deb
from installer.linux.stage_app import stage


def test_linux_desktop_register_and_remove(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert linux_desktop.is_registered() is False
    ok, errors = linux_desktop.register()
    assert ok and errors == []
    desktop = (tmp_path / "applications" / "codelane.desktop").read_text(encoding="utf-8")
    assert "Name=CodeLane" in desktop
    assert "inode/directory" in desktop
    assert (tmp_path / "kio" / "servicemenus" / "codelane.desktop").is_file()
    script = tmp_path / "nautilus" / "scripts" / "Открыть в CodeLane"
    assert script.is_file()
    assert script.read_text(encoding="utf-8").startswith("#!/bin/sh\n")
    if os.name != "nt":
        assert script.stat().st_mode & 0o111
    assert (tmp_path / "icons" / "hicolor" / "256x256" / "apps" / "codelane.png").is_file()
    assert linux_desktop.is_registered() is True
    removed, remove_errors = linux_desktop.unregister()
    assert removed and remove_errors == []
    assert linux_desktop.is_registered() is False


def test_windows_prompt_keeps_windows_wording():
    from services.ai_service import SYSTEM_PROMPT
    from services.workbench_tools import TOOLS
    if os.name != "nt":
        assert "браузере по умолчанию" in SYSTEM_PROMPT
        assert "Windows" not in TOOLS["browser_control"][1]
        return
    assert "браузере Windows по умолчанию" in SYSTEM_PROMPT
    assert "браузере Windows по умолчанию" in TOOLS["workbench_control"][1]
    assert "браузер Windows по умолчанию" in TOOLS["browser_control"][1]


def test_windows_integration_copy_stays_about_explorer():
    if os.name != "nt":
        copy = shell_integration.ui_copy()
        assert copy["settings_title"] == "Файловый менеджер"
        return
    copy = shell_integration.ui_copy()
    assert copy["settings_title"] == "Проводник Windows"
    assert "HKEY_CURRENT_USER" in copy["dialog_description"]


def test_stage_skips_git_and_keeps_sources(tmp_path):
    source = tmp_path / "src-tree"
    (source / ".git").mkdir(parents=True)
    (source / ".git" / "config").write_text("secret", encoding="utf-8")
    (source / "main.py").write_text("print('ok')\n", encoding="utf-8")
    (source / "pkg").mkdir()
    (source / "pkg" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    dest = tmp_path / "prefix"
    written = stage(source, dest)
    names = {path.relative_to(dest).as_posix() for path in written}
    assert names == {"main.py", "pkg/mod.py"}


def _ar_members(payload: bytes) -> dict[str, bytes]:
    assert payload.startswith(b"!<arch>\n")
    offset = 8
    members = {}
    while offset + 60 <= len(payload):
        header = payload[offset:offset + 60]
        name = header[:16].decode("ascii").strip()
        size = int(header[48:58])
        offset += 60
        members[name] = payload[offset:offset + size]
        offset += size + (size % 2)
    return members


def test_deb_contains_launcher_and_desktop_entry(tmp_path):
    source = tmp_path / "app"
    source.mkdir()
    (source / "main.py").write_text("print('codelane')\n", encoding="utf-8")
    (source / "requirements.txt").write_text("PyQt6==6.12.1\n", encoding="utf-8")
    (source / "src").mkdir()
    (source / "src" / "icon_app_16.png").write_bytes(b"\x89PNG\r\n")
    package = build_deb(source, tmp_path / "codelane_test.deb")
    members = _ar_members(package.read_bytes())
    assert set(members) >= {"debian-binary", "control.tar.gz", "data.tar.gz"}
    assert members["debian-binary"] == b"2.0\n"
    control = tarfile.open(fileobj=io.BytesIO(members["control.tar.gz"]), mode="r:gz")
    text = control.extractfile("./control").read().decode("utf-8")
    assert text.startswith("Package: codelane\n")
    assert "python3-venv" in text
    postinst = control.extractfile("./postinst").read().decode("utf-8")
    assert 'python3 -m venv "$APP/.venv"' in postinst
    data = tarfile.open(fileobj=io.BytesIO(members["data.tar.gz"]), mode="r:gz")
    names = set(data.getnames())
    assert "opt/codelane/main.py" in names
    assert "usr/bin/codelane" in names
    assert "usr/share/applications/codelane.desktop" in names
    desktop = data.extractfile("usr/share/applications/codelane.desktop").read().decode("utf-8")
    assert "Exec=/usr/bin/codelane %F" in desktop
    launcher = data.extractfile("usr/bin/codelane").read().decode("utf-8")
    assert "/opt/codelane/.venv/bin/python" in launcher
