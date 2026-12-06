"""Capture real Kvelyra screens for the short product overview.

Run with the project's virtualenv Python. The demo uses a temporary settings
file and sample files, so it does not change the user's workspace or session.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore, QtGui, QtWidgets

from app.application import ApplicationManager
from app.main_window import ModernMainWindow
from app.styling import setup_application_style
import app.main_window as main_window_module


def settle(app, seconds=0.45):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)


def main(output: Path):
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="codelane-overview-") as temp:
        temp = Path(temp)
        config = json.loads((ROOT / "config" / "settings.default.json").read_text(encoding="utf-8"))
        config.update({
            "last_workspace": "Z:/codelane-overview-no-project",
            "restore_session": False,
            "show_welcome": True,
            "update_auto_check": False,
            "animation_speed": "fast",
            "ai_api_key": "sk-demo-example-key-for-overview",
        })
        config_path = temp / "settings.json"
        config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        main_window_module.restore_backup = lambda: None
        main_window_module.saveSession = lambda *_args, **_kwargs: None

        app = QtWidgets.QApplication([])
        app.setApplicationName("Kvelyra")
        manager = ApplicationManager(str(ROOT), config_path=config_path)
        setup_application_style(app, ROOT)
        window = ModernMainWindow(manager)
        window.resize(1440, 810)
        window.show()
        settle(app, 0.7)

        def capture(name):
            settle(app)
            pixmap = window.grab()
            if pixmap.isNull() or not pixmap.save(str(output / f"{name}.png")):
                raise RuntimeError(f"Could not capture {name}")
            print(f"captured {name}: {pixmap.width()}x{pixmap.height()}", flush=True)

        capture("welcome")

        code = '''from pathlib import Path

def summarize_project(root: Path) -> dict[str, int]:
    """Count source files in a project."""
    counts: dict[str, int] = {}
    for path in root.rglob("*"):
        if path.is_file() and path.suffix in {".py", ".md", ".json"}:
            counts[path.suffix] = counts.get(path.suffix, 0) + 1
    return counts

if __name__ == "__main__":
    print(summarize_project(Path.cwd()))
'''
        demo = temp / "demo_project"
        demo.mkdir()
        code_path = demo / "project_summary.py"
        code_path.write_text(code, encoding="utf-8")
        (demo / "data").mkdir()
        (demo / "data" / "sample.json").write_text('{"files": 3}', encoding="utf-8")
        window.file_explorer.set_root_path(str(demo))
        window.close_special_tab("welcome")
        window.create_editor_tab(code, str(code_path))
        capture("editor")

        window.toggle_terminal()
        capture("terminal")
        window.toggle_terminal()
        settle(app, 0.3)

        markdown = '''# Проект в одном окне

Kvelyra объединяет редактор, терминал и инструменты проекта.

## Быстрый старт

1. Откройте папку проекта.
2. Найдите файл через **Ctrl+P**.
3. Запустите код клавишей **F5**.

## Документация

Предпросмотр Markdown обновляется вместе с текстом файла.
'''
        md_path = demo / "README.md"
        md_path.write_text(markdown, encoding="utf-8")
        window.create_editor_tab(markdown, str(md_path))
        window.action_preview_markdown()
        capture("markdown")

        window.action_open_settings()
        capture("settings")

        window.show_ai_agent()
        capture("agent")

        # Some workbench services keep background threads alive. The capture
        # helper is isolated, and all PNGs have been flushed at this point.
        os._exit(0)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
