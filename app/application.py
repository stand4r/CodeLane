"""CodeLane application lifecycle, settings management, and bootstrap."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, List

from PyQt6 import QtCore, QtGui
from PyQt6.QtWidgets import QApplication

from app.styling import _set_windows_app_identity, setup_application_style
from core.logging_config import configure_logging, get_logger
from core.single_instance import SingleInstance
from utils.programs import loadRecent, loadSession
from utils.settings_manager import get_settings_manager, init_settings_manager

logger = get_logger("application")


class ApplicationManager:
    """
    Класс `ApplicationManager`.
    Отвечает за инкапсуляцию бизнес-логики и управление состоянием объекта.
    Ключевые методы: colors, fonts, languages, supported_formats.
    """

    def __init__(self, base_path: str, *, config_path=None):
        """
        Назначение и краткое описание функции `__init__`.

        Args:
            base_path (str): Назначение и ожидаемые данные аргумента.
        """
        self.base_path = Path(base_path)
        self.logger = configure_logging(self.base_path)

        explicit_config = config_path is not None
        config_path = config_path or self._resolve_config_path(self.base_path)
        # API keys and provider records stay in the install folder. A smoke
        # run passes its own settings file and must not touch that copy.
        agent_path = None
        if not explicit_config:
            from core.ai_store import program_dir
            agent_path = str(program_dir() / "config" / "ai_agent.json")
        init_settings_manager(str(config_path), agent_path=agent_path)
        self.settings = self._load_settings()
        self.recent_files = loadRecent()
        self.session_files = loadSession()

    @staticmethod

    def _resolve_config_path(base_path: Path) -> Path:
        """
        Назначение и краткое описание функции `_resolve_config_path`.

        Args:
            base_path (Path): Назначение и ожидаемые данные аргумента.

        Returns:
             (Path)
        """
        bundled = base_path / "config" / "settings.default.json"
        if os.name != "nt":
            raw_home = os.environ.get("XDG_CONFIG_HOME", "").strip()
            config_root = Path(raw_home) if raw_home else Path.home() / ".config"
            config_path = config_root / "CodeLane" / "settings.json"
        elif getattr(sys, "frozen", False):
            user_root = Path(os.environ.get("APPDATA", Path.home())) / "PyScribe"
            config_path = user_root / "settings.json"
        else:
            config_path = base_path / "config" / "settings.json"
        if not config_path.exists() and bundled.exists():
            try:
                config_path.parent.mkdir(parents=True, exist_ok=True)
                config_path.write_text(bundled.read_text(encoding="utf-8"), encoding="utf-8")
            except OSError:
                pass
        return config_path

    def _load_settings(self):
        """Загрузить настройки через менеджер"""
        settings_manager = get_settings_manager()

        if not settings_manager.settings:
            from utils.programs import EditorSettings
            default_settings = EditorSettings()
            settings_manager.reset_to_default(default_settings)

        return settings_manager.get_all_settings()

    @property

    def colors(self) -> Dict[str, str]:
        """
        Назначение и краткое описание функции `colors`.

        Returns:
             (Dict[str, str])
        """
        return {
            'main': self.settings["settings"]["main_color"],
            'text': self.settings["settings"]["text_color"],
            'first': self.settings["settings"]["first_color"],
            'second': self.settings["settings"]["second_color"],
            'tab': self.settings["settings"]["tab_color"]
        }

    @property

    def fonts(self) -> Dict[str, int]:
        """
        Назначение и краткое описание функции `fonts`.

        Returns:
             (Dict[str, int])
        """
        return {
            'size': int(self.settings["settings"]["fontsize"]),
            'tab_size': self.settings["settings"]["font_size_tab"]
        }

    @property

    def languages(self) -> Dict[str, Any]:
        """
        Назначение и краткое описание функции `languages`.

        Returns:
             (Dict[str, Any])
        """
        return {
            'list': self.settings["languages"],
            'types': self.settings["languages_type"]
        }

    @property

    def supported_formats(self) -> Dict[str, List[str]]:
        """
        Назначение и краткое описание функции `supported_formats`.

        Returns:
             (Dict[str, List[str]])
        """
        return {
            'pdf': ['.pdf'],
            'images': ['.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp', '.ico', '.tif', '.tiff'],
            'vectors': ['.svg', '.svgz'],
            'text': ['.txt', '.py', '.js', '.ts', '.tsx', '.java', '.c', '.cpp', '.h', '.cs', '.go', '.rs', '.php', '.rb', '.kt', '.swift', '.html', '.css', '.json', '.xml', '.yaml', '.yml', '.md', '.sql'],
            'office': ['.xlsx', '.docx']
        }


def open_external_target(window, argument) -> str:
    """Open one Explorer/CLI target. Returns ``file``, ``folder`` or ``missing``.

    A directory becomes the current project without the analysis-profile
    dialog, because «Открыть с помощью» must feel instant. Split from
    :func:`main` so the behaviour is unit-testable with a stub window.
    """
    path = Path(argument)
    if path.is_file():
        window.file_manager.open_file(str(path))
        return "file"
    if path.is_dir():
        from widgets.ProjectManager import ProjectConfig
        config = ProjectConfig(
            name=path.name,
            root_path=str(path),
            analyzers=["structure", "dependencies"],
        )
        window.project_handler.on_project_opened(config)
        return "folder"
    if path.exists():
        window.file_manager.open_file(str(path))
        return "file"
    return "missing"


def _run_smoke_test(app, window, project, python):
    """Exercise the frozen workbench and its real pytest entry point."""
    def start():
        try:
            if open_external_target(window, project) != "folder":
                app.exit(2)
                return
            current = getattr(window.current_project, "root_path", "")
            if not current or Path(current).resolve() != Path(project).resolve():
                app.exit(3)
                return
            panel = window.run_tests(python=python)
            if panel is None:
                app.exit(4)
                return

            def check(code):
                passed = any(row["outcome"] == "passed" for row in panel.results)
                app.exit(0 if code == 0 and passed else 5)

            panel.run_finished.connect(check)
            if panel.exit_code is not None:
                check(panel.exit_code)
        except Exception:
            logger.exception("Ошибка проверки собранного приложения")
            app.exit(6)

    QtCore.QTimer.singleShot(0, start)
    QtCore.QTimer.singleShot(60_000, lambda: app.exit(7))


def main():
    """CodeLane main entry function."""
    _set_windows_app_identity()
    smoke = sys.argv[2:] if sys.argv[1:2] == ["--smoke-test"] else None
    if smoke is not None and (len(smoke) != 2 or not Path(smoke[0]).is_dir()):
        sys.exit(2)
    QtGui.QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        QtCore.Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    if getattr(sys, "frozen", False):
        base_path = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    else:
        # Resolve to project root (parent directory of app/)
        base_path = Path(__file__).resolve().parent.parent

    app = QApplication(sys.argv)
    app.setApplicationName("CodeLane")
    if os.name != "nt":
        app.setDesktopFileName("codelane")
    from utils.toolchain_detector import start_toolchain_detection
    start_toolchain_detection()

    instance = SingleInstance("PyScribe")
    if smoke is None and not instance.acquire(sys.argv[1:]):
        return
    app._pyscribe_instance = instance

    from core.logging_config import install_diagnostics
    install_diagnostics(base_path)
    smoke_config = Path(smoke[0]) / ".smoke-settings.json" if smoke else None
    app_manager = ApplicationManager(str(base_path), config_path=smoke_config)
    from core.activity_log import install_activity_log
    install_activity_log(app, base_path)
    setup_application_style(app, base_path)

    # Отложенные задания, чей экземпляр CodeLane закрылся аварийно, остаются
    # в состоянии running и блокируют проект. Восстанавливаем их до первого
    # тика планировщика; сбой восстановления не должен ломать запуск.
    from core.job_recovery import recover_interrupted, start_heartbeat
    try:
        recovered = recover_interrupted() if smoke is None else 0
        if recovered:
            logger.info("Восстановлено прерванных отложенных заданий: %s", recovered)
    except Exception:  # noqa: BLE001 - запуск важнее восстановления
        logger.exception("Не удалось восстановить прерванные отложенные задания")
    try:
        if smoke is None:
            app._pyscribe_heartbeat = start_heartbeat(app)
    except Exception:  # noqa: BLE001 - без heartbeat задания просто приостановятся позже
        logger.exception("Не удалось запустить heartbeat отложенных заданий")

    # Load the optional native grammar extension before project-analysis
    # QThreads are started. On some Windows installs its first import from a
    # worker thread raises a fatal COM error (0x8001010d), which cannot be
    # caught by Python's exception handlers. Missing/broken installs still
    # fall back to the lightweight analyzers.
    try:
        import tree_sitter_language_pack  # noqa: F401
    except Exception as exc:  # noqa: BLE001 - optional acceleration
        logger.info("Tree-sitter language pack unavailable; using fallback parsers: %s", exc)

    from app.main_window import ModernMainWindow
    window = ModernMainWindow(app_manager)

    def handle_external(arguments):
        """Open files/folders passed by Explorer ("Открыть с помощью" / CLI).

        The window is brought to the front first, then every target is opened:
        a file in the editor, a directory as a project (without the analyzer
        dialog — the context menu must open instantly).
        """
        window.showNormal()
        window.showMaximized()
        window.raise_()
        window.activateWindow()
        for argument in arguments:
            try:
                open_external_target(window, argument)
            except Exception:  # noqa: BLE001 - never break the launch
                logger.exception("Не удалось открыть %s", argument)

    instance.message_received.connect(handle_external)
    app.aboutToQuit.connect(window.finalize_application)
    window.showMaximized()
    handle = window.windowHandle()
    handle.screenChanged.connect(window.apply_screen_metrics)
    window.apply_screen_metrics(handle.screen())
    QtCore.QTimer.singleShot(350, window.database_manager.discover_local_installations)
    if smoke is not None:
        _run_smoke_test(app, window, *smoke)
    elif len(sys.argv) > 1:
        # Explorer passes the clicked path as an argument; open it once the
        # window is actually on screen (the layout is not ready before that).
        QtCore.QTimer.singleShot(60, lambda: handle_external(sys.argv[1:]))
    sys.exit(app.exec())
