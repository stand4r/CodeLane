"""Пакет приложения CodeLane (точка сборки публичных API модулей app/)."""
from __future__ import annotations

from app.application import ApplicationManager, main
from app.code_runner import CodeRunner
from app.controller import WorkbenchController
from app.file_manager import FileManager
from app.main_window import ModernMainWindow
from app.project_handler import ProjectHandler
from app.styling import setup_application_style
from app.top_bar import ExplorerHeader, TITLE_BAR_HEIGHT, WorkbenchTopBar
from app.ui_manager import UIManager

__all__ = [
    "ApplicationManager",
    "ModernMainWindow",
    "WorkbenchController",
    "WorkbenchTopBar",
    "ExplorerHeader",
    "TITLE_BAR_HEIGHT",
    "UIManager",
    "FileManager",
    "ProjectHandler",
    "CodeRunner",
    "setup_application_style",
    "main",
]
