"""Build a Debian package that installs Kvelyra and creates its virtualenv.

Run this on the machine that has the source tree. The resulting ``.deb`` is
installed on Linux with ``sudo dpkg -i``; its postinst script creates the
virtualenv and installs Python dependencies there.
"""
from __future__ import annotations

import io
import sys
import tarfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.app_version import app_root, current_version
from installer.linux.stage_app import desktop_file, stage

__all__ = ["build_deb"]


def _tar(members: dict[str, tuple[bytes, int]]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz", format=tarfile.GNU_FORMAT) as archive:
        for name, (payload, mode) in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            info.mode = mode
            info.mtime = 0
            info.uid = 0
            info.gid = 0
            info.uname = "root"
            info.gname = "root"
            archive.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


def _ar_member(name: str, payload: bytes) -> bytes:
    header = (
        f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(payload):<10}`\n"
    ).encode("ascii")
    if len(header) != 60:
        raise RuntimeError(f"Некорректный заголовок ar для {name}.")
    padding = b"\n" if len(payload) % 2 else b""
    return header + payload + padding


def _control(version: str) -> str:
    return (
        "Package: kvelyra\n"
        f"Version: {version}\n"
        "Section: devel\n"
        "Priority: optional\n"
        "Architecture: all\n"
        "Depends: python3 (>= 3.11), python3-venv, python3-pip\n"
        "Conflicts: codelane\n"
        "Replaces: codelane\n"
        "Recommends: git, fonts-liberation, fonts-dejavu-core\n"
        "Maintainer: Kvelyra <kvelyra@localhost>\n"
        "Description: Kvelyra — среда разработки для Linux\n"
        " Тёмный редактор на Python и PyQt6: терминал, Git и ИИ-агент.\n"
        " Пакет ставит исходники в /opt/kvelyra и создаёт окружение при установке.\n"
    )


def _postinst() -> str:
    return """#!/bin/sh
set -eu
APP=/opt/kvelyra
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install --disable-pip-version-check -r "$APP/requirements.txt"
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t /usr/share/icons/hicolor || true
fi
"""


def _prerm() -> str:
    return """#!/bin/sh
set -eu
rm -rf /opt/kvelyra/.venv
"""


def _postrm() -> str:
    return """#!/bin/sh
set -eu
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database /usr/share/applications || true
fi
"""


def _launcher() -> str:
    return """#!/bin/sh
exec /opt/kvelyra/.venv/bin/python /opt/kvelyra/main.py "$@"
"""


def build_deb(source: Path | None = None, output: Path | None = None) -> Path:
    """Stage the tree and write ``kvelyra_<version>_all.deb``."""
    root = (source or app_root()).resolve()
    version = current_version()
    destination = output or (root / "installer_output" / f"kvelyra_{version}_all.deb")
    stage_root = destination.parent / f".codelane-stage-{version}"
    if stage_root.exists():
        import shutil
        shutil.rmtree(stage_root)
    try:
        stage(root, stage_root / "opt" / "kvelyra")
        members: dict[str, tuple[bytes, int]] = {}
        opt = stage_root / "opt" / "kvelyra"
        for path in opt.rglob("*"):
            if not path.is_file():
                continue
            relative = Path("opt") / "kvelyra" / path.relative_to(opt)
            members[relative.as_posix()] = (path.read_bytes(), 0o644)
        members["usr/bin/kvelyra"] = (_launcher().encode("utf-8"), 0o755)
        members["usr/share/applications/kvelyra.desktop"] = (
            desktop_file("/usr/bin/kvelyra").encode("utf-8"), 0o644)
        icon_root = root / "src"
        for size, filename in (
            (16, "icon_app_16.png"), (32, "icon_app_32.png"), (64, "icon_app_64.png"),
            (128, "icon_app_128.png"), (256, "icon_app_256.png"),
        ):
            icon = icon_root / filename
            if icon.is_file():
                members[f"usr/share/icons/hicolor/{size}x{size}/apps/kvelyra.png"] = (
                    icon.read_bytes(), 0o644)
        control = {
            "./control": (_control(version).encode("utf-8"), 0o644),
            "./postinst": (_postinst().encode("utf-8"), 0o755),
            "./prerm": (_prerm().encode("utf-8"), 0o755),
            "./postrm": (_postrm().encode("utf-8"), 0o755),
        }
        archive = b"!<arch>\n"
        archive += _ar_member("debian-binary", b"2.0\n")
        archive += _ar_member("control.tar.gz", _tar(control))
        archive += _ar_member("data.tar.gz", _tar(members))
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(archive)
        return destination
    finally:
        import shutil
        shutil.rmtree(stage_root, ignore_errors=True)


def main() -> None:
    path = build_deb()
    print(path)


if __name__ == "__main__":
    main()
