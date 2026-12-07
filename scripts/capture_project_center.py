"""Capture Project Center widget for visual QA (offscreen)."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6 import QtWidgets

from app.styling import _load_design_qss, setup_application_style
from core.project_tasks import TaskStore
from utils.settings_manager import init_settings_manager
from core.scenario import save_scenario
from widgets.ProjectCenter import ProjectCenter

SAMPLE = """# Релиз v2.0

## Вход

Окно входа.

## Список

Потом **[список заказов](orders.py#L18)** в таблице.
"""


def main() -> Path:
    app = QtWidgets.QApplication([])
    init_settings_manager(str(ROOT / "config" / "default_settings.json"))
    setup_application_style(app, ROOT)
    app.setStyleSheet(_load_design_qss(ROOT))

    td = tempfile.mkdtemp()
    root = Path(td)
    save_scenario(root, SAMPLE, "release")
    store = TaskStore(str(root))
    task = store.add("Добавить фильтр по дате", file="app.py", line=42)
    store.set_status(task.id, "doing")

    center = ProjectCenter()
    center.resize(980, 760)
    center.set_project(str(root), "Kvelyra", ai_enabled=True, launch_command="python main.py")
    center.show()
    app.processEvents()

    out = ROOT / "assets" / "project-center-capture.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    center.grab().save(str(out))
    return out


if __name__ == "__main__":
    print(main())