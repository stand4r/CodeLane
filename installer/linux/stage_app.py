"""Copy a Kvelyra checkout into an install prefix and write the Linux entry."""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "dist",
    "build",
    "installer_output",
    "installer",
    "tests",
    "tmp_we",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "htmlcov",
    ".kvelyra",
    ".codelane",
    ".idea",
    ".vscode",
    "tmp_we",
}
SKIP_SUFFIXES = {".pyc", ".pyo"}

ICON_SIZES = {
    16: "icon_app_16.png",
    32: "icon_app_32.png",
    64: "icon_app_64.png",
    128: "icon_app_128.png",
    256: "icon_app_256.png",
}


def stage(source: Path, dest: Path) -> list[Path]:
    """Copy the application tree. Returns paths written under *dest*."""
    source = source.resolve()
    dest = dest.resolve()
    written: list[Path] = []
    for path in source.rglob("*"):
        relative = path.relative_to(source)
        if any(part in SKIP_DIRS for part in relative.parts):
            continue
        if path.suffix.lower() in SKIP_SUFFIXES or not path.is_file():
            continue
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        written.append(target)
    return written


def desktop_file(executable: str) -> str:
    return (
        "[Desktop Entry]\n"
        "Version=1.0\n"
        "Type=Application\n"
        "Name=Kvelyra\n"
        "GenericName=Редактор кода\n"
        "Comment=Открыть файл или папку в Kvelyra\n"
        f"Exec={executable} %F\n"
        "Icon=kvelyra\n"
        "Terminal=false\n"
        "Categories=Development;IDE;TextEditor;\n"
        "StartupWMClass=Kvelyra\n"
        "MimeType=inode/directory;text/plain;text/x-python;text/x-script.python;"
        "application/json;application/xml;text/markdown;text/html;"
        "application/javascript;text/x-shellscript;\n"
    )


def install_entry(executable: str, applications: Path, icons: Path, icon_source: Path) -> None:
    applications.mkdir(parents=True, exist_ok=True)
    (applications / "kvelyra.desktop").write_text(
        desktop_file(executable), encoding="utf-8", newline="\n")
    for size, filename in ICON_SIZES.items():
        source = icon_source / filename
        if not source.is_file():
            continue
        dest = icons / f"{size}x{size}" / "apps"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest / "kvelyra.png")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Подготовить файлы Kvelyra для Linux.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    stage_cmd = sub.add_parser("stage")
    stage_cmd.add_argument("source")
    stage_cmd.add_argument("dest")
    entry_cmd = sub.add_parser("entry")
    entry_cmd.add_argument("--exec", required=True)
    entry_cmd.add_argument("--applications", required=True)
    entry_cmd.add_argument("--icons", required=True)
    entry_cmd.add_argument("--source", required=True)
    args = parser.parse_args(argv)
    if args.cmd == "stage":
        written = stage(Path(args.source), Path(args.dest))
        print(f"Скопировано файлов: {len(written)}")
        return 0
    install_entry(args.exec, Path(args.applications), Path(args.icons), Path(args.source))
    print("Запись рабочего стола обновлена.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
