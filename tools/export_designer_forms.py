"""Export isolated sample widgets for the initial Qt Designer migration.

Run with --output pointing at a NEW directory. Never overwrite edited forms.
No application session, credentials or user documents are used as samples.
"""
from __future__ import annotations

import argparse
import ast
import importlib
import inspect
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def registered_classes():
    paths = [*sorted((ROOT / "widgets").glob("*.py")), ROOT / "app/top_bar.py",
             ROOT / "app/main_window.py", ROOT / "design/brand_mark.py"]
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        names = [node.name for node in tree.body if isinstance(node, ast.ClassDef)
                 and any(isinstance(d, ast.Name) and d.id == "designer_form"
                         for d in node.decorator_list)]
        if names:
            module = importlib.import_module(".".join(path.relative_to(ROOT).with_suffix("").parts))
            for name in names:
                yield getattr(module, name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--missing", action="store_true", help="Only add missing forms; never overwrite existing forms")
    args = parser.parse_args()
    if args.output.exists() and not args.missing:
        parser.error("The output directory must not exist; keep your edited .ui files safe.")
    from PyQt6 import QtCore, QtGui, QtWidgets
    from ui.designer import begin_export, end_export, form_name
    from utils import settings_manager
    from widgets import ProjectManager

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    keep_alive = []
    failed = {}
    with tempfile.TemporaryDirectory(prefix="kvelyra-designer-") as temporary:
        sample = Path(temporary)
        (sample / "main.py").write_text("print('Hello')\n", encoding="utf-8")
        # Isolate all settings/project/session access before constructing widgets.
        settings_manager.init_settings_manager(str(sample / "settings.json"),
                                               agent_path=str(sample / "agent.json"))
        ProjectManager.project_manager.projects = {}
        ProjectManager.project_manager.config_file = sample / "projects.json"
        from app.application import ApplicationManager
        from app.main_window import ModernMainWindow
        from widgets.UpdateDialog import UpdateDialog
        from widgets.TerminalWidget import TerminalWidget, TerminalTab

        begin_export(args.output)
        # Export must not check releases, restore a terminal session, launch a
        # shell, load extensions, or restore the user's open files.
        with patch.object(UpdateDialog, "_start_check"), \
             patch.object(TerminalWidget, "restore_session"), \
             patch.object(TerminalWidget, "save_session"), \
             patch.object(ModernMainWindow, "load_session_files"), \
             patch.object(ModernMainWindow, "show_welcome_screen"):
            manager = ApplicationManager(ROOT, config_path=sample / "settings.json")
            manager.session_files = []
            manager.recent_files = []
            window = ModernMainWindow(manager)
            keep_alive.append(window)
            from widgets.QCodeEditor import ModernCodeEditor
            editor = ModernCodeEditor()
            keep_alive.append(editor)
            from widgets.ProjectManager import ProjectConfig
            project = ProjectConfig("Example", str(sample), "python main.py")
            from core.project_tasks import Task, TaskAnchor
            from core.project_intelligence import ProjectIntelligenceEngine
            from core.regex_replace import plan_replacements
            from extensions.manager import ExtensionManager

            image = QtGui.QImage(64, 64, QtGui.QImage.Format.Format_ARGB32)
            image.fill(QtGui.QColor("#67569d"))
            image.save(str(sample / "sample.png"))
            (sample / "sample.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" fill="#67569d"/></svg>', encoding="utf-8")
            (sample / "sample.csv").write_text("Name,Value\nExample,1\n", encoding="utf-8")
            (sample / "sample.md").write_text("# Example\n", encoding="utf-8")
            classes = list(registered_classes())
            exported = set()
            for cls in classes:
                if (args.output / form_name(cls)).is_file():
                    exported.add(form_name(cls))
                    continue
                parameters = inspect.signature(cls.__init__).parameters
                required = [p for p in parameters.values() if p.name != "self"
                            and p.default is p.empty
                            and p.kind not in (p.VAR_KEYWORD, p.VAR_POSITIONAL)]
                values = {
                    "main_window": window, "window": window,
                    "app_manager": manager, "parent": window,
                    "modern_editor": editor, "editor": editor,
                    "project": project, "project_config": project,
                    "root": sample, "directory": sample, "base_path": ROOT,
                    "file_path": str(sample / "sample.png"),
                    "text": "Example", "title": "Example", "name": "Example",
                    "object_name": "exampleLabel", "meta": "Example", "active": False,
                    "snippet": "print('Hello')", "code": "print('Hello')", "data": {},
                    "symbols": [], "locations": [], "on_jump": lambda *_: None,
                    "navigate": lambda *_: None, "executable": sys.executable,
                    "icon_name": "search", "tooltip": "Search", "tip": "Example",
                    "side": "out", "grouped": False,
                    "filename": "main.py", "scriptDir": str(sample),
                    "filepath": str(sample / "main.py"), "lang": "python",
                    "porcelain_line": " M main.py", "tab_id": 1,
                    "scene": QtWidgets.QGraphicsScene(), "screen": QtWidgets.QTextEdit(),
                    "terminal": window.console_widget.get_terminal(),
                    "explorer": window.file_explorer,
                    "task": Task("Example", anchor=TaskAnchor(kind="code", path="main.py", line=1)),
                    "anchor": TaskAnchor(kind="code", path="main.py", line=1),
                    "database_id": str(sample / "sample.sqlite"),
                    "panel": window.ai_panel, "agent_panel": window.ai_panel,
                    "extension_manager": ExtensionManager(ROOT, {}),
                    "engine": ProjectIntelligenceEngine(),
                    "group": window.tab_widget,
                    "templates": [], "plan": plan_replacements(sample, "Hello", "World"),
                    "owner": window, "rect": QtCore.QRect(0, 0, 64, 64),
                    "panel_image": QtGui.QPixmap.fromImage(image),
                    "color": QtGui.QColor("#67569d"), "alpha": 100,
                }
                try:
                    if cls.__name__ == "DatabaseWorkbench":
                        values["panel"] = window.database_manager
                    if cls.__name__ in ("ImageViewerWidget", "VectorImageViewerWidget", "DocumentViewerWidget", "DiagramViewerWidget"):
                        suffix = {"VectorImageViewerWidget": "svg", "DocumentViewerWidget": "txt",
                                  "DiagramViewerWidget": "drawio"}.get(cls.__name__, "png")
                        values["file_path"] = str(sample / ("sample." + suffix))
                    with patch.object(QtWidgets.QWidget, "setShortcutEnabled", lambda *_: None):
                        instance = cls(**{p.name: values[p.name] for p in required})
                    keep_alive.append(instance)
                    exported.add(form_name(cls))
                except Exception as exc:
                    failed[form_name(cls)] = f"{type(exc).__name__}: {exc}"
                    print("FAILED", form_name(cls), failed[form_name(cls)], flush=True)
            # Settings pages are created on selection, not in __init__.
            from widgets.SettingsWidget import SettingsWidget
            settings_widget = next(w for w in keep_alive if isinstance(w, SettingsWidget))
            for index in list(settings_widget._page_builders):
                settings_widget._select_page(index)
            # Inline dialogs do not have a separate Python class. Capture just
            # their construction block with sample locals, without executing
            # the command, SQL operation, task update or nested event loop.
            for cls in classes:
                module = importlib.import_module(cls.__module__)
                tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8-sig"))
                definition = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls.__name__)
                for method in definition.body:
                    if not isinstance(method, ast.FunctionDef):
                        continue
                    calls = [n for n in ast.walk(method) if isinstance(n, ast.Call)
                             and isinstance(n.func, ast.Name) and n.func.id == "exec_designer"]
                    if not calls:
                        continue
                    name = ast.literal_eval(calls[0].args[1])
                    if (args.output / name).is_file():
                        continue
                    owner = next((w for w in QtWidgets.QApplication.allWidgets() if type(w) is cls), None)
                    start = next(i for i, stmt in enumerate(method.body)
                                 if isinstance(stmt, ast.Assign)
                                 and any(isinstance(t, ast.Name) and t.id == "dialog" for t in stmt.targets))
                    stop = next(i for i, stmt in enumerate(method.body)
                                if any(n is calls[0] for n in ast.walk(stmt)))
                    local = dict(self=owner, entry={}, job=None, selected=None,
                                 text="Example document text", diff="-before\n+after",
                                 file_path=str(sample / "main.py"), title="Example",
                                 task=Task("Example"), value="Example", mode="insert",
                                 row={}, rows=[], fields=[], columns=[], name="Example",
                                 root=str(sample), project=str(sample), profile={})
                    try:
                        if isinstance(owner, ModernMainWindow):
                            owner.current_project = project
                        if cls.__name__ == "PDFViewerWidget":
                            owner.current_file_path = str(sample / "sample.pdf")
                        if method.name == "_show_changes":
                            owner._edits = [SimpleNamespace(path="main.py", diff=lambda: "-before\n+after")]
                        # The cell viewer's value is looked up before the block.
                        if method.name == "_show_result_cell":
                            owner.result_model.columns = ["Example"]
                            local["index"] = SimpleNamespace(column=lambda: 0)
                        function = ast.FunctionDef(
                            name="build_sample", args=ast.arguments(posonlyargs=[],
                                args=[ast.arg(arg=k) for k in local], kwonlyargs=[],
                                kw_defaults=[], defaults=[]),
                            body=method.body[start:stop] + [ast.Return(value=ast.Name(id="dialog", ctx=ast.Load()))],
                            decorator_list=[])
                        code = ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[]))
                        namespace = dict(vars(module))
                        exec(compile(code, module.__file__, "exec"), namespace)
                        dialog = namespace["build_sample"](**local)
                        from ui.designer import exec_designer
                        exec_designer(dialog, name)
                    except Exception as exc:
                        failed[name] = f"{type(exc).__name__}: {exc}"
                        print("FAILED inline", name, failed[name], flush=True)
            captured = end_export()
            print(f"Exported {len(captured)} forms", flush=True)
            for name in list(failed):
                if (args.output / name).is_file():
                    del failed[name]
            print("Missing:", failed, flush=True)
            # Teardown without saving application/terminal sessions.
            for widget in reversed(keep_alive):
                if isinstance(widget, QtWidgets.QWidget):
                    widget.deleteLater()
            app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    return bool(failed)


if __name__ == "__main__":
    raise SystemExit(main())
