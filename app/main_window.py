"""Kvelyra main workbench window."""
from __future__ import annotations
from ui.designer import exec_designer, designer_form

import json
import sys
import os
import subprocess
from pathlib import Path
from functools import partial
from typing import TYPE_CHECKING

from PyQt6 import QtWidgets, QtCore, QtGui
from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QFileDialog, QMessageBox,
    QDialog, QVBoxLayout, QLabel, QPushButton
)

from utils.FabricRunCode import *
from utils.programs import (
    saveRecent, load_session_state,
    saveSession, clearCache, clear_backup, restore_backup
)
from utils.settings_manager import get_settings_manager
from utils.CSharpCompiler import *
from widgets.ProjectDialog import ProjectConfigDialog
from widgets.KeyboardShortcutsDialog import KeyboardShortcutsDialog
from widgets.ChangeCapsuleDialog import ChangeCapsuleDialog
from widgets.Dialog import CustomDialog
from widgets.QArgsEditor import ArgsWindow
from widgets.SettingsWidget import SettingsWidget
from widgets.AboutDialog import AboutDialog
from widgets.ShellIntegrationDialog import ShellIntegrationDialog
from widgets.UpdateDialog import UpdateDialog
from widgets.WelcomeWidget import Ui_Welcome
from widgets.TabWidget import TabWidget
from widgets.PushButtons import *
from widgets.QCodeEditor import ModernCodeEditor
from widgets.ConsoleWidget import ConsoleWidget
from widgets.HexViewer import HexViewer
from widgets.CommandPalette import CommandPalette
from widgets.QuickOpenDialog import QuickOpenDialog
from core.activity_log import record_action
from core.project_tasks import TaskAnchor, refresh_anchor, resolve_anchor_path
from core.run_profiles import (
    RunProfileError,
    RunProfiles,
    ensure_run_file,
    load_profiles,
    pre_launch_failure,
    record_last_used,
    run_file_path,
)
from core.subprocess_utils import decode_console_output, run_hidden
from core.logging_config import get_logger
from core.file_templates import load_templates
from widgets.FileTemplateDialog import ask_template
from utils.WorkspaceIndex import WorkspaceIndex
from widgets.ProjectIntelligenceDashboard import ProjectGraphEditorWidget
from widgets.ProjectCenter import ProjectCenter
from widgets.EditorRunControls import EditorRunControls, is_runnable_file
from extensions import ExtensionManager

from app.ui_manager import UIManager
from app.file_manager import FileManager
from app.project_handler import ProjectHandler
from app.code_runner import CodeRunner
from app.controller import WorkbenchController
from app.styling import _load_design_qss, apply_workbench_style

if TYPE_CHECKING:
    from app.application import ApplicationManager

logger = get_logger("main_window")


def _cancel_panel_overlay(window, name):
    overlay = getattr(window, name, None)
    if overlay is not None:
        overlay.stop()
        setattr(window, name, None)


def _panel_animation_enabled(window):
    if not isinstance(window, QtWidgets.QWidget) or not window.isVisible():
        return False
    from widgets.animations import motion_duration

    return motion_duration(170) > 0


def _start_panel_overlay(window, name, rect, panel_image, *, old_image=None,
                         edge="left", opening=True):
    if not isinstance(window, QtWidgets.QWidget) or not window.isVisible():
        return
    from widgets.PanelRevealOverlay import PanelRevealOverlay
    from widgets.animations import motion_duration

    if motion_duration(170) <= 0 or rect.isEmpty():
        return
    overlay = PanelRevealOverlay(
        window, rect, panel_image, old_image=old_image, edge=edge, opening=opening
    )
    setattr(window, name, overlay)
    overlay.start(lambda finished: setattr(window, name, None)
                  if getattr(window, name, None) is finished else None)


@designer_form
class ModernMainWindow(QMainWindow):
    """Класс `ModernMainWindow`. Наследует: QMainWindow.

    Инкапсулирует бизнес-логику и состояние объекта.

    Attributes:
        app_manager: Параметр app manager.
        unsaved_files_count: Параметр unsaved files count.
        sidebar_visible: Параметр sidebar visible.
        terminal_visible: Параметр terminal visible.
        config_path: Параметр config path.
        current_project: Параметр current project.
        workspace_index: Параметр workspace index.
        extension_manager: Параметр extension manager.
        _welcome_tab: Параметр welcome tab.
        _settings_tab: Параметр settings tab.
        _extensions_tab: Параметр extensions tab.
        console_widget: Параметр console widget.
        terminal_window: Параметр terminal window.
        editor_splitter: Параметр editor splitter.
        workspace_path: Параметр workspace path.
        ui_manager: Параметр ui manager.
        file_manager: Параметр file manager.
        project_handler: Параметр project handler.
        code_runner: Параметр code runner.
        csharp_compiler: Параметр csharp compiler.
        csharp_project_manager: Параметр csharp project manager.
        workbench: Параметр workbench.

    Ключевые методы: toggle_terminal, apply_application_theme, apply_interface_settings, action_compile_csharp, action_build_csharp_project, compile_csharp_file, run_csharp_program, build_csharp_project, run_in_terminal_command, run_in_terminal, add_problem, start_busy_indicator, stop_busy_indicator, show_problems_tab, editor_groups, close_tab_from_group, show_command_palette, execute_command_palette, split_editor, unsplit_editor, new_terminal, toggle_sidebar, resizeEvent, keyPressEvent, load_session_files, action_new_file, action_open_file, action_open_project, action_save_file, action_save_all_files, action_save_as_file, action_close_file, action_close_all_files, action_clear_cache, action_clear_recent_files, close_all_editor_tabs, action_undo, action_redo, action_cut, action_copy, action_paste, action_select_all, action_zoom_in, action_zoom_out, action_reset_zoom, action_toggle_comment, action_duplicate_line, action_delete_line, action_toggle_word_wrap, action_run_code, action_launch_parameters, action_quick_open, action_goto_line, action_rename_symbol, action_open_settings, action_open_documentation, show_keyboard_shortcuts, action_about, action_change_capsule, action_open_extensions, action_set_shell, action_preview_markdown, action_github_issues, action_exit, action_run_project, action_run_file, action_run_selected_snippet, action_debug_file, run_target, run_project_target, run_and_analyze, run_tests, action_project_manager, action_project_settings, action_close_project, create_editor_tab, close_tab, has_unsaved_changes, ask_save_before_close, update_analysis_panels, open_graph_editor, open_defense_guide, on_project_analysis_ready, open_analysis_location, action_analyze_current_impact, open_search_match, open_file_from_explorer, close_special_tab, show_welcome_screen, is_special_widget, find_tab_for_widget, on_editor_modification_changed, on_text_changed, recalculate_unsaved_count, add_unsaved_marker, remove_unsaved_marker, get_open_file_paths, save_current_session, update_tab_title, refresh_extensions_panel, update_window_title, get_current_editor, load_launch_arguments, auto_save, show_run_options_dialog, run_project_from_dialog, run_file_from_dialog, run_single_file, closeEvent, finalize_application, on_project_opened.
    """

    def __init__(self, app_manager: ApplicationManager):
        """Инициализирует базовые компоненты соответствующий объект.

        Args:
            app_manager (ApplicationManager): Параметр app manager.
        """
        super().__init__()
        self.setWindowFlags(QtCore.Qt.WindowType.FramelessWindowHint | QtCore.Qt.WindowType.Window)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.apply_screen_metrics(self.screen())
        self.app_manager = app_manager
        self.unsaved_files_count = 0
        self.sidebar_visible = True
        self.terminal_visible = False
        self.config_path = self.app_manager.base_path / "config" / "launchArgs.json"
        self.current_project = None
        self.workspace_index = WorkspaceIndex()
        self.extension_manager = ExtensionManager(self.app_manager.base_path, self.app_manager.settings)
        self._welcome_tab = None
        self._settings_tab = None
        self._settings_dialog = None
        self._update_dialog = None
        self.console_widget = None
        self.terminal_window = None
        self._python_debugger = None
        self._python_debug_dock = None
        self.editor_splitter = None
        self.workspace_path = None

        self._initialize_attributes()

        self.ui_manager = UIManager(self)
        self.file_manager = FileManager(self)
        self.project_handler = ProjectHandler(self)
        self.code_runner = CodeRunner(self)
        self.csharp_compiler = CSharpCompiler()
        self.csharp_project_manager = CSharpProjectManager()

        self.project_handler.main_window = self

        self.ui_manager.setup_ui()
        if hasattr(self, 'status_bar') and self.status_bar:
            self.status_bar.showMessage = lambda msg, timeout=0: self._show_status_message(msg)
        self._setup_terminal()
        self.workbench = WorkbenchController(self)
        self.apply_application_theme()
        self._setup_tray_icon()
        self._setup_connections()
        breakpoint_shortcut = QtGui.QShortcut(QtGui.QKeySequence("F9"), self)
        breakpoint_shortcut.activated.connect(self.action_toggle_breakpoint)
        self._initialize_application()
        self.apply_interface_settings()
        self._sync_special_activity()
        # The Python version goes to the status strip, not into the terminal
        # buffer: a freshly opened terminal must show only its prompt.
        QtCore.QTimer.singleShot(
            250,
            lambda: self.status_bar.showMessage(f"Среда готова · Python {sys.version.split()[0]}")
        )
        # Silent update check once a day; a newer release opens the update dialog.
        QtCore.QTimer.singleShot(3200, self._maybe_check_updates)

    def _setup_tray_icon(self):
        """Create a native Windows tray icon with a small workbench menu."""
        self.tray_icon = None
        src = self.app_manager.base_path / "src"
        # A dedicated 32px tray asset reads better than a downscaled 256px icon.
        icon_candidates = [
            src / "icon_tray.png",
            src / "Kvelyra.ico",
            src / "icon_app_32.png",
            src / "icon_app.png",
        ]
        icon = QIcon()
        for path in icon_candidates:
            candidate = QIcon(str(path))
            if not candidate.pixmap(16, 16).isNull():
                icon = candidate
                break
        if icon.isNull():
            icon = self.style().standardIcon(QtWidgets.QStyle.StandardPixmap.SP_ComputerIcon)
        tray = QtWidgets.QSystemTrayIcon(icon, self)
        menu = QtWidgets.QMenu(self)
        show_action = menu.addAction("Показать Kvelyra")
        show_action.triggered.connect(lambda: (self.show(), self.raise_(), self.activateWindow()))
        menu.addAction("Открыть проект…", self.action_open_project)
        menu.addAction("Настройки", self.action_open_settings)
        menu.addSeparator()
        menu.addAction("Выход", self.action_exit)
        tray.setContextMenu(menu)
        tray.activated.connect(lambda reason: (self.show(), self.raise_(), self.activateWindow()) if reason == QtWidgets.QSystemTrayIcon.ActivationReason.Trigger else None)
        tray.setToolTip("Kvelyra")
        self.tray_icon = tray
        QtCore.QTimer.singleShot(0, tray.show)

    def _initialize_attributes(self):
        """Выполняет операцию  initialize attributes.
        """
        # Editor group state must exist before any startup action/callback can
        # query the current editor. UIManager replaces these with the real
        # widgets during setup_ui().
        self.tab_widget = None
        self.split_tab_widget = None
        self.active_tab_widget = None
        self.file_explorer = None
        self.explorer_buttons = {}
        self.explorer_layout = None
        self.central_widget = None
        self.menu_bar = None
        self.menus = {}
        self.status_bar = None
        self.auto_save_timer = None
        self.recent_files_menu = None
        self.action_clear_recent = None
        self.project_indicator = None
        self.git_panel = None
        self.top_bar = None
        self._current_status_message = "Готово"
        self._is_busy = False
        self._busy_operations = {}
        self.analysis_refresh_timer = QTimer(self)
        self.analysis_refresh_timer.setSingleShot(True)
        self.analysis_refresh_timer.timeout.connect(self._on_typing_settled)

    def _setup_terminal(self):
        """Create the terminal as an integrated bottom workbench panel."""
        self.console_widget = ConsoleWidget(self.editor_splitter)
        self.console_widget.setObjectName("consoleWidget")
        self.editor_splitter.addWidget(self.console_widget)
        self.editor_splitter.setStretchFactor(0, 1)
        self.editor_splitter.setStretchFactor(1, 0)
        self.editor_splitter.setSizes([self.editor_splitter.height() or 700, 0])
        self.terminal_window = None
        self.terminal_visible = False
        self.console_widget.hide()

    def _terminal_visibility_changed(self, visible):
        """Выполняет операцию  terminal visibility changed.

        Args:
            visible: Флаг активации или отображения соответствующего режима.
        """
        self.terminal_visible = bool(visible)
        if hasattr(self, "activity_bar"):
            self.activity_bar.sync_special_state(
                terminal_visible=self.terminal_visible,
                settings_open=self._settings_tab is not None and self._settings_tab.isVisible()
            )

    def toggle_terminal(self):
        """Animate a cached panel image while laying out the splitter once."""
        if not self.console_widget or not self.editor_splitter:
            return
        _cancel_panel_overlay(self, "_terminal_overlay")

        # Use the splitter's own measured size; before the first layout pass the
        # widget height can be tiny, which would collapse the panel.
        sizes_now = self.editor_splitter.sizes()
        measured = sum(sizes_now) if sizes_now and sum(sizes_now) > 0 else self.editor_splitter.height()
        total = max(320, measured)
        sm = get_settings_manager()
        s = sm.get_all_settings()
        cfg_h = int(s.get('terminal_panel_height', s.get('bottom_panel_height', 240)))
        min_panel = self._terminal_min_height()
        max_panel = max(min_panel, total - 140)
        target_height = max(min_panel, min(max(cfg_h, min_panel), max_panel))
        animate = _panel_animation_enabled(self)

        if self.terminal_visible:
            old_rect = QtCore.QRect(
                self.console_widget.mapTo(self, QtCore.QPoint(0, 0)),
                self.console_widget.size(),
            ) if animate else None
            old_image = self.console_widget.grab() if animate else None
            self.editor_splitter.setSizes([total, 0])
            self._on_terminal_hide_finished()
            if animate:
                _start_panel_overlay(self, "_terminal_overlay", old_rect, old_image,
                                     edge="bottom", opening=False)
            return

        if animate:
            origin = self.editor_splitter.mapTo(self, QtCore.QPoint(0, 0))
            target_rect = QtCore.QRect(
                origin.x(), origin.y() + max(0, total - target_height),
                self.editor_splitter.width(), target_height,
            )
            old_image = self.grab(target_rect)
        self.console_widget.show()
        self.editor_splitter.setSizes([max(1, total - target_height), target_height])
        self.console_widget.set_current_tab("Терминал")
        self._on_terminal_show_finished()
        if animate:
            actual_rect = QtCore.QRect(
                self.console_widget.mapTo(self, QtCore.QPoint(0, 0)),
                self.console_widget.size(),
            )
            _start_panel_overlay(
                self, "_terminal_overlay", actual_rect, self.console_widget.grab(),
                old_image=old_image, edge="bottom", opening=True,
            )
        terminal = self.console_widget.get_terminal()
        if terminal:
            terminal.focus_current()

    def _terminal_min_height(self) -> int:
        """Smallest panel height that keeps the terminal tab bar + prompt visible."""
        needed = 168
        try:
            bar = self.console_widget.tab_widget.tabBar()
            needed += max(0, bar.height())
            term = self.console_widget.get_terminal()
            if term is not None and getattr(term, "tab_widget", None) is not None:
                needed += max(0, term.tab_widget.tabBar().height()) + 12
        except Exception:
            pass
        return needed

    def _is_settings_tab_open(self) -> bool:
        """Проверяет, является ли settings tab open.

        Returns:
            bool: Результат выполнения операции или результирующий объект.
        """
        return self._settings_tab is not None and self._settings_tab.isVisible()

    def _on_terminal_hide_finished(self):
        """Обработчик события для terminal hide finished.
        """
        self.console_widget.hide()
        self.terminal_visible = False
        self._terminal_anim = None
        self.activity_bar.sync_special_state(
            terminal_visible=False,
            settings_open=self._is_settings_tab_open()
        )

    def _on_terminal_show_finished(self):
        """Обработчик события для terminal show finished.
        """
        self.terminal_visible = True
        self._terminal_anim = None
        self.activity_bar.sync_special_state(
            terminal_visible=True,
            settings_open=self._is_settings_tab_open()
        )

    def _apply_design_system(self):
        """Remove legacy per-widget styles so the centralized QSS is authoritative."""
        self.setStyleSheet("")
        for widget in self.findChildren(QtWidgets.QWidget):
            widget.setStyleSheet("")
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.setStyleSheet(_load_design_qss(self.app_manager.base_path))

    def apply_application_theme(self):
        """Reapply the centralized design system plus user appearance overrides."""
        # NOTE: per-widget stylesheets are deliberately NOT cleared here. Doing
        # so stripped the styling of widgets that set their own QSS in their
        # constructors (find bar, code lens, status strip) and they never got it
        # back. The application-level stylesheet is the single source of truth.
        app = QtWidgets.QApplication.instance()
        if app is not None:
            settings = get_settings_manager().get_all_settings()
            self.app_manager.settings = settings
            self._current_ui_scale = apply_workbench_style(
                app, self.app_manager.base_path, self.screen(), settings
            )
        self.apply_interface_settings()
        if getattr(self, "top_bar", None) is not None:
            self.top_bar.refresh_search_pill()
        self.apply_builtin_extensions()
        self.apply_accessibility_scale()

    def apply_screen_metrics(self, screen):
        from app.ui_scale import effective_scale

        if screen is None:
            return
        available = screen.availableGeometry()
        self.setMinimumSize(min(1000, available.width()), min(700, available.height()))
        if hasattr(self, "_current_ui_scale"):
            percent = get_settings_manager().get_setting("ui_scale_percent", 100)
            if effective_scale(screen, percent) != self._current_ui_scale:
                self.apply_application_theme()

    def start_index_batching(self, batch_size: int = 40, interval_ms: int = 24):
        """Feed the completion index in small slices so the UI stays responsive.

        Indexing a large project synchronously used to freeze the window right
        after opening it. Files are now reserved in small batches and parsed on
        the thread pool, so even a 3k-line module (≈60 ms of ``ast.parse``) no
        longer stops the event loop that drives every animation.
        """
        timer = getattr(self, "_index_timer", None)
        if timer is not None:
            timer.stop()
        else:
            self._index_timer = QtCore.QTimer(self)
            self._index_timer.timeout.connect(self._index_batch)
            timer = self._index_timer
        self._index_timer.setInterval(max(0, int(interval_ms)))
        self._index_batch_size = max(1, int(batch_size))
        self._index_worker_busy = False
        self._index_timer.start()

    def _index_batch(self):
        timer = getattr(self, "_index_timer", None)
        index = getattr(self, "workspace_index", None)
        if index is None:
            if timer is not None:
                timer.stop()
            return
        if getattr(self, "_index_worker_busy", False):
            # The previous slice is still being parsed off the GUI thread.
            return
        try:
            paths = index.take_batch_paths(getattr(self, "_index_batch_size", 40))
        except Exception:
            logger.exception("Не удалось построить индекс автодополнения")
            if timer is not None:
                timer.stop()
            return
        if not paths:
            if timer is not None:
                timer.stop()
            return
        from services.background import run_async
        generation = index.generation
        self._index_worker_busy = True
        run_async(
            lambda: index.parse_files(paths),
            on_done=lambda parsed: self._on_index_batch_parsed(parsed, generation),
            on_error=self._on_index_batch_failed,
        )

    def _on_index_batch_parsed(self, parsed, generation=None):
        """Merge a parsed slice back into the index (GUI thread)."""
        self._index_worker_busy = False
        index = getattr(self, "workspace_index", None)
        if index is None or generation != index.generation:
            # Another project replaced the index while this slice was parsed.
            return
        try:
            requests = getattr(self, "_editor_index_requests", {})
            index.apply_parsed(row for row in (parsed or []) if (generation, row[0]) not in requests)
        except Exception:
            logger.exception("Не удалось применить результаты индексации")

    def _on_index_batch_failed(self, message):
        self._index_worker_busy = False
        logger.warning("Индексация автодополнения прервана: %s", message)

    def apply_accessibility_scale(self):
        """Resize fixed-size chrome (activity bar, icons, sidebar) to the UI scale."""
        from app.ui_scale import current_scale, scale_px
        scale = current_scale()
        signature = (scale, get_settings_manager().get_setting('sidebar_width', 300))
        if getattr(self, '_accessibility_scale_signature', None) == signature:
            return
        self._accessibility_scale_signature = signature
        factor = scale / 100.0
        try:
            if hasattr(self, 'activity_bar') and self.activity_bar is not None:
                self.activity_bar.on_ui_scale_changed(scale)
        except Exception:
            logger.exception("Не удалось масштабировать activity bar")
        try:
            if hasattr(self, 'explorer_buttons'):
                for button in self.explorer_buttons.values():
                    button.setFixedSize(scale_px(24), scale_px(24))
                    button.setIconSize(QtCore.QSize(scale_px(16), scale_px(16)))
        except Exception:
            logger.exception("Не удалось масштабировать кнопки проводника")
        try:
            if hasattr(self, 'top_bar') and self.top_bar is not None:
                self.top_bar.on_ui_scale_changed(scale)
        except Exception:
            logger.exception("Не удалось масштабировать верхнюю панель")
        try:
            if getattr(self, 'console_widget', None) is not None:
                self.console_widget.on_ui_scale_changed(scale)
        except Exception:
            pass
        # Side panels and the terminal panel keep their configured pixel width /
        # height at 100%; scale them so text never gets clipped.
        try:
            if getattr(self, 'side_panel', None) is not None:
                self.side_panel.setMinimumWidth(scale_px(260))
                self.side_panel.setMaximumWidth(scale_px(620))
            if getattr(self, 'workspace_splitter', None) is not None:
                width = scale_px(int(get_settings_manager().get_setting('sidebar_width', 300)))
                total = max(width + scale_px(400), self.workspace_splitter.width())
                self.workspace_splitter.setSizes([width, max(1, total - width)])
        except Exception:
            pass
        if getattr(self, 'terminal_visible', False) and getattr(self, 'console_widget', None):
            QtCore.QTimer.singleShot(0, self._adjust_terminal_size)
        try:
            from widgets.editor_tab_chrome import refresh_editor_group_chrome
            for group in self.editor_groups():
                refresh_editor_group_chrome(group, scale)
        except Exception:
            logger.exception("Не удалось масштабировать кнопки редактора")
        self.status_bar.showMessage(f"Масштаб интерфейса: {int(factor * 100)}%")

    def action_zoom_interface_in(self):
        """Increase the whole workbench scale by one step (accessibility)."""
        self._step_interface_scale(+1)

    def action_zoom_interface_out(self):
        """Decrease the whole workbench scale by one step (accessibility)."""
        self._step_interface_scale(-1)

    def action_reset_interface_zoom(self):
        """Reset the workbench scale to 100%."""
        self._set_interface_scale(100)

    def _step_interface_scale(self, direction: int):
        from app.ui_scale import available_scales, normalize_scale
        presets = available_scales()
        now = normalize_scale(get_settings_manager().get_setting("ui_scale_percent", 100))
        if direction > 0:
            nxt = next((p for p in presets if p > now), presets[-1])
        else:
            nxt = next((p for p in reversed(presets) if p < now), presets[0])
        self._set_interface_scale(nxt)

    def _set_interface_scale(self, percent: int):
        from app.ui_scale import normalize_scale
        percent = normalize_scale(percent)
        sm = get_settings_manager()
        sm.settings['ui_scale_percent'] = percent
        sm.save_settings()
        self.app_manager.settings = sm.get_all_settings()
        self.apply_application_theme()

    def apply_interface_settings(self):
        """Apply dimensions and editor/terminal presentation settings immediately."""
        from app.ui_scale import scale_px

        sm = get_settings_manager()
        s = sm.get_all_settings()
        if hasattr(self, 'workspace_splitter') and self.workspace_splitter:
            width = scale_px(int(s.get('sidebar_width', 280)))
            total = max(width + scale_px(500), self.workspace_splitter.width())
            self.workspace_splitter.setSizes([width, max(1, total - width)])
        # Terminal presentation update
        if hasattr(self, 'console_widget') and self.console_widget and hasattr(self.console_widget, 'apply_terminal_settings'):
            self.console_widget.apply_terminal_settings()
        # Auto-save timer interval update
        interval = max(0, int(s.get('auto_save_interval', 30)))
        if getattr(self, 'auto_save_timer', None) is not None:
            if interval > 0:
                self.auto_save_timer.setInterval(interval * 1000)
                if not self.auto_save_timer.isActive():
                    self.auto_save_timer.start()
            else:
                self.auto_save_timer.stop()
        # Update editor widgets without forcing a destructive document reload.
        from app.styling import DEFAULT_EDITOR_FONT, DEFAULT_EDITOR_FONT_SIZE
        editor_font = str(s.get("editor_font", DEFAULT_EDITOR_FONT))
        editor_size = scale_px(int(s.get("editor_font_size", DEFAULT_EDITOR_FONT_SIZE)))
        word_wrap = bool(s.get('word_wrap', False))
        show_ln = bool(s.get('show_line_numbers', True))
        syntax_hl = bool(s.get('syntax_highlighting', True))
        for group in self.editor_groups():
            for i in range(group.count()):
                page = group.widget(i)
                if isinstance(page, ModernCodeEditor):
                    page.editor.set_syntax_palette(s.get("editor_background", "#1B1A19"))
                    for key in ("auto_completion", "completion_parentheses", "completion_signatures"):
                        page.editor.settings[key] = s.get(key, True)
                    if not page.editor.settings["auto_completion"]:
                        page.editor._dismiss_completion()
                    if not page.editor.settings["completion_signatures"]:
                        page.editor._hide_signature()
                self._apply_editor_preferences_to_widget(
                    page, editor_font, editor_size, word_wrap, show_ln, syntax_hl
                )

    def _apply_editor_preferences_to_widget(
        self, w, font_family: str, font_size: int,
        word_wrap: bool, show_ln: bool, syntax_hl: bool
    ):
        """Применяет настройки или изменения editor preferences to widget.

        Args:
            w: Параметр w.
            font_family (str): Параметр font family.
            font_size (int): Параметр font size.
            word_wrap (bool): Параметр word wrap.
            show_ln (bool): Параметр show ln.
            syntax_hl (bool): Параметр syntax hl.
        """
        ed = getattr(w, 'editor', None)
        if ed is None:
            return
        preferences = (font_family, font_size, word_wrap, show_ln, syntax_hl)
        if getattr(ed, "_codelane_preferences", None) == preferences:
            return
        ed._codelane_preferences = preferences
        if hasattr(ed, "apply_editor_font"):
            ed.apply_editor_font(font_family, font_size)
        else:
            font = ed.font()
            font.setFamily(font_family)
            font.setPointSize(font_size)
            ed.setFont(font)
        if hasattr(ed, 'setLineWrapMode'):
            wrap_mode = QtWidgets.QPlainTextEdit.LineWrapMode.WidgetWidth if word_wrap else QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap
            ed.setLineWrapMode(wrap_mode)
        if hasattr(ed, 'set_line_numbers_visible'):
            ed.set_line_numbers_visible(show_ln)
        if hasattr(ed, 'set_syntax_highlighting_enabled'):
            ed.set_syntax_highlighting_enabled(syntax_hl)

    def action_compile_csharp(self):
        """Compile current C# file"""
        current_editor = self.get_current_editor()
        if not current_editor or not hasattr(current_editor, 'file_path'):
            CustomDialog("Файл C# не открыт").exec()
            return
        file_path = getattr(current_editor, 'file_path')
        if file_path and str(file_path).endswith('.cs'):
            self.compile_csharp_file(str(file_path))
        else:
            CustomDialog("Текущий файл не является файлом C#").exec()

    def action_build_csharp_project(self):
        """Build C# project"""
        if hasattr(self, 'current_project') and self.current_project:
            self.build_csharp_project(self.current_project.root_path)
            return
        directory = QFileDialog.getExistingDirectory(self, "Выберите папку проекта C#")
        if directory:
            self.build_csharp_project(directory)

    def _prompt_run_csharp(self, output_path: str):
        """Выполняет операцию  prompt run csharp.

        Args:
            output_path (str): Параметр output path.
        """
        msg = f"Компиляция успешно завершена!\nВыходной файл: {output_path}\n\nЗапустить программу?"
        reply = QMessageBox.question(
            self, "Компиляция успешна", msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.run_csharp_program(output_path)

    def compile_csharp_file(self, file_path: str):
        """Compile and run C# file"""
        if not file_path.endswith('.cs'):
            CustomDialog("Выбранный файл не является файлом C#").exec()
            return
        if getattr(self, '_csharp_busy', False):
            return
        self._csharp_busy = True
        self.start_busy_indicator("Компиляция файла C#…", key="csharp")
        compiler = self.csharp_compiler
        from services.background import run_async
        run_async(
            lambda: (compiler.compile_with_dotnet(file_path) if compiler.dotnet_path
                     else compiler.compile_single_file(file_path)),
            on_done=lambda result: self._csharp_compile_finished(file_path, result),
            on_error=lambda error: self._csharp_compile_finished(file_path, (False, '', error)),
            parent=self,
        )

    def _csharp_compile_finished(self, file_path, result):
        self._csharp_busy = False
        success, output_path, message = result
        if success:
            self.stop_busy_indicator("Компиляция успешно завершена!", key="csharp")
            self._prompt_run_csharp(output_path)
        else:
            self.stop_busy_indicator("Ошибка компиляции!", key="csharp")
            self.show_problems_tab()
            self.add_problem("error", file_path, 0, f"Ошибка компиляции: {message}")

    def run_csharp_program(self, exe_path: str, args: str = ""):
        """Run C# program in terminal"""
        working_dir = Path(exe_path).parent
        if not self.terminal_visible:
            self.toggle_terminal()

        self.console_widget.set_current_tab("Terminal")
        terminal = self.console_widget.get_terminal()
        if terminal:
            terminal.run_code(f'"{exe_path}" {args}', "", str(working_dir))

    def build_csharp_project(self, project_path: str):
        """Build C# project or solution"""
        if getattr(self, '_csharp_busy', False):
            return
        self._csharp_busy = True
        self.start_busy_indicator("Сборка проекта C#…", key="csharp")
        manager = self.csharp_project_manager
        compiler = self.csharp_compiler

        def build():
            project_type = manager.detect_project_type(project_path)
            if project_type == "solution":
                return compiler.build_solution(project_path)
            if project_type == "project":
                csproj_files = list(Path(project_path).glob("*.csproj"))
                if csproj_files:
                    return compiler.compile_with_dotnet(str(csproj_files[0]))
                return False, "", "Файл .csproj не найден"
            return False, "", "Не является корректной папкой проекта C#"

        from services.background import run_async
        run_async(build, on_done=self._csharp_build_finished,
                  on_error=lambda error: self._csharp_build_finished((False, '', error)),
                  parent=self)

    def _csharp_build_finished(self, result):
        self._csharp_busy = False
        success, output, error = result
        if success:
            self.stop_busy_indicator("Сборка успешно завершена!", key="csharp")
        else:
            self.stop_busy_indicator("Ошибка сборки!", key="csharp")
        message = "\n".join(text.strip() for text in (output, error) if text and text.strip())
        if message:
            if self.console_widget.isHidden():
                self.toggle_terminal()
            self.console_widget.set_current_tab("Терминал")
            terminal = self.console_widget.get_terminal()._current()
            if terminal:
                terminal.append_system_line(message)

    def run_in_terminal_command(self, command, working_dir=None, env=None):
        """Выполняет запуск рабочего процесса in terminal command.

        Args:
            command: Параметр command.
            working_dir: Параметр working dir.
            env: Дополнительные переменные окружения (для профилей запуска).
        """
        if not self.terminal_visible:
            self.toggle_terminal()
        else:
            self.console_widget.set_current_tab("Terminal")
        terminal = self.console_widget.get_terminal()
        if terminal:
            if env:
                runner = getattr(terminal, "run_profile_command", None)
                if runner is not None:
                    runner(command, working_dir, env)
                    return
            database = getattr(self, "database_manager", None)
            if working_dir and database and database.runtime_url(working_dir):
                terminal.run_file(command, working_dir)
            else:
                terminal.run_command(command, working_dir)

    def run_in_terminal(self, file_path, args="", working_dir=None):
        """Запуск кода в терминале"""
        if not self.terminal_visible:
            self.toggle_terminal()

        self.console_widget.set_current_tab("Terminal")
        terminal = self.console_widget.get_terminal()
        if terminal:
            terminal.run_code(file_path, args, working_dir)

    def add_problem(self, problem_type, file_path, line, description):
        """Добавляет проблему в консоль"""
        if hasattr(self, 'console_widget') and self.console_widget:
            self.console_widget.add_problem(problem_type, file_path, line, description)

    def _show_status_message(self, message: str):
        if not self._busy_operations:
            self.stop_busy_indicator(ready_message=message)

    def start_busy_indicator(self, message: str = "Выполняется операция...", *, key: str = "default"):
        """Запускает процесс или таймер busy indicator.

        Args:
            message (str): Параметр message.
        """
        self._busy_operations[key] = message
        self._current_status_message = message
        self._is_busy = True
        top_bar = getattr(self, 'top_bar', None)
        if top_bar is not None:
            top_bar.set_operation_busy(True, message)
        if hasattr(self, "status_spinner") and self.status_spinner:
            self.status_spinner.start()
        self._propagate_status_to_editors(busy=True, message=message)

    def stop_busy_indicator(self, ready_message: str = "Готово", *, key: str = "default"):
        """Останавливает выполнение busy indicator.

        Args:
            ready_message (str): Параметр ready message.
        """
        self._busy_operations.pop(key, None)
        if self._busy_operations:
            message = self._busy_operations[next(reversed(self._busy_operations))]
            self._current_status_message = message
            self._is_busy = True
            top_bar = getattr(self, 'top_bar', None)
            if top_bar is not None:
                top_bar.set_operation_busy(True, message)
            self._propagate_status_to_editors(busy=True, message=message)
            return
        self._current_status_message = ready_message
        self._is_busy = False
        top_bar = getattr(self, 'top_bar', None)
        if top_bar is not None:
            top_bar.set_operation_busy(False)
        if hasattr(self, "status_spinner") and self.status_spinner:
            self.status_spinner.stop()
        self._propagate_status_to_editors(busy=False, message=ready_message)

    def _propagate_status_to_editors(self, busy: bool, message: str):
        """Выполняет операцию  propagate status to editors.

        Args:
            busy (bool): Параметр busy.
            message (str): Параметр message.
        """
        for tw in [getattr(self, 'tab_widget', None), getattr(self, 'split_tab_widget', None)]:
            if not tw:
                continue
            for i in range(tw.count()):
                w = tw.widget(i)
                if hasattr(w, 'start_busy_indicator') and hasattr(w, 'stop_busy_indicator'):
                    if busy:
                        w.start_busy_indicator(message)
                    else:
                        w.stop_busy_indicator(ready_message=message)

    def show_problems_tab(self):
        """Показывает вкладку Problems"""
        if not self.terminal_visible:
            self.toggle_terminal()
        self.console_widget.set_current_tab("Проблемы")

    def _setup_connections(self):
        """Выполняет операцию  setup connections.
        """
        self._connect_tab_group(self.tab_widget)
        QApplication.instance().focusChanged.connect(self._on_editor_focus_changed)
        self.tab_widget.currentChanged.connect(lambda _: self._set_active_group(self.tab_widget))

        self.file_explorer.doubleClicked.connect(self.open_file_from_explorer)
        self.file_explorer.open_file_requested.connect(self.file_manager.open_file)
        if hasattr(self.file_explorer, 'preview_markdown_requested'):
            self.file_explorer.preview_markdown_requested.connect(self.file_manager.open_markdown_file)
        self.file_explorer.close_project_requested.connect(self.action_close_project)
        if hasattr(self.file_explorer, 'open_text_requested'):
            self.file_explorer.open_text_requested.connect(self.file_manager.open_text_editor)
        # Explorer header buttons are connected exactly once in UIManager
        # (_setup_explorer_panel); connecting them here again opened two dialogs.

        self.activity_bar.activity_changed.connect(self._handle_activity)
        self.activity_bar.terminal_requested.connect(self.toggle_terminal)
        self.auto_save_timer = QTimer()
        self.auto_save_timer.timeout.connect(self.auto_save)
        self.auto_save_timer.start(max(0, int(get_settings_manager().get_setting('auto_save_interval', 30))) * 1000)

        self._global_shortcuts = []
        self._install_global_shortcuts()

    def _install_global_shortcuts(self):
        """Install robust application-level keyboard shortcuts across the workbench.

        Keep editor and viewer shortcuts in their own widgets. Qt treats
        overlapping shortcuts as ambiguous even when their contexts differ.
        """
        shortcuts = [
            ("Ctrl+N", self.action_new_file),
            ("Ctrl+O", self.action_open_file),
            ("Ctrl+Shift+O", self.action_open_project),
            ("Ctrl+S", self.action_save_file),
            ("Ctrl+Shift+S", self.action_save_as_file),
            ("Ctrl+W", self.action_close_file),
            ("Ctrl+P", self.action_quick_open),
            ("Ctrl+T", self.action_goto_symbol),
            ("Ctrl+Shift+P", self.show_command_palette),
            ("F1", self.action_open_documentation),
            ("Ctrl+Shift+V", self.action_preview_markdown),
            ("F5", self.action_run_from_f5),
            ("Ctrl+F5", self.action_run_project),
            ("Ctrl+`", self.toggle_terminal),
            ("Ctrl+\\", self.toggle_sidebar),
            ("Ctrl+G", self.action_goto_line),
            ("Ctrl+Z", self.action_undo),
            ("Ctrl+Y", self.action_redo),
            ("Ctrl+Shift+Z", self.action_redo),
            ("Ctrl+Shift+F", self._focus_search),
            ("Ctrl+A", self.action_select_all),
            ("Ctrl+X", self.action_cut),
            ("Ctrl+C", self.action_copy),
            ("Ctrl+V", self.action_paste),
            ("F2", self.action_rename_symbol),
            # Accessibility: whole-workbench scaling.
            ("Ctrl+Alt+=", self.action_zoom_interface_in),
            ("Ctrl+Alt++", self.action_zoom_interface_in),
            ("Ctrl+Alt+-", self.action_zoom_interface_out),
            ("Ctrl+Alt+0", self.action_reset_interface_zoom),
            # AI agent.
            ("Ctrl+Shift+I", self.show_ai_agent),
            ("Ctrl+Alt+E", self.action_ai_explain_selection),
            ("Ctrl+Alt+Shift+I", self.action_ai_apply_code),
            ("Ctrl+Shift+T", lambda: self.activity_bar.set_activity("todo")),
        ]
        self._global_shortcuts = []
        for key_seq, handler in shortcuts:
            sc = QtGui.QShortcut(QtGui.QKeySequence(key_seq), self)
            sc.setContext(QtCore.Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(handler)
            self._global_shortcuts.append(sc)

    def _connect_tab_group(self, group):
        """Устанавливает соединение tab group.

        Args:
            group: Параметр group.
        """
        group.tabCloseRequested.connect(lambda index, g=group: self.close_tab_from_group(g, index))
        group.currentChanged.connect(lambda index, g=group: self._on_editor_tab_changed(g))
        group.groupActivated.connect(self._set_active_group)
        group.tabMovedOut.connect(self._collapse_empty_editor_group)
        from widgets.editor_tab_chrome import refresh_editor_group_chrome, set_editor_tab_codicon
        controls = QtWidgets.QWidget(group)
        layout = QtWidgets.QHBoxLayout(controls)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(5)
        group.run_controls = EditorRunControls(self, group, controls)
        # Each group owns its run actions. Only the focused group is shown in the title.
        self.top_bar.run_stack.addWidget(group.run_controls)
        group.run_controls.refresh()
        add = QtWidgets.QToolButton(controls)
        add.setObjectName("editorTabAction")
        from design.icons import set_line_icon
        set_line_icon(add, "add")
        add.setToolTip("Новый файл")
        add.clicked.connect(lambda: (self._set_active_group(group), self.action_new_file()))
        layout.addWidget(add)
        group.split_buttons = []
        for icon, title, action in (
            ("split-horizontal", "Разделить вправо", partial(self.split_editor, orientation=Qt.Orientation.Horizontal)),
            ("split-vertical", "Разделить вниз", partial(self.split_editor, orientation=Qt.Orientation.Vertical)),
            ("editor-layout", "Закрыть разделение", self.unsplit_editor),
        ):
            button = QtWidgets.QToolButton(controls)
            button.setAutoRaise(True)
            button.setObjectName("editorTabAction")
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setToolTip(title)
            button.setAccessibleName(title)
            set_editor_tab_codicon(button, icon, 16)
            group.split_buttons.append(button)
            button.clicked.connect(lambda checked=False, fn=action: fn())
            layout.addWidget(button)
            if icon == "editor-layout":
                group.merge_split_button = button
                button.setVisible(self.split_tab_widget is not None)
        more = QtWidgets.QToolButton(controls)
        more.setObjectName("editorTabAction")
        more.setToolTip("Главное меню")
        set_line_icon(more, "more")
        more.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        more.setMenu(self.top_bar.compact_menu.menu())
        layout.addWidget(more)
        refresh_editor_group_chrome(group)
        group.setCornerWidget(controls, Qt.Corner.TopRightCorner)
        controls.show()

    def _on_editor_tab_changed(self, group):
        if group is self.active_tab_widget:
            self.top_bar.run_stack.setCurrentWidget(group.run_controls)
        group.run_controls.refresh()
        if getattr(self, "search_panel", None) is not None:
            self.search_panel.protect_open_files()
        if group is self.active_tab_widget:
            editor = self.get_current_editor()
            self.activity_bar.bind_editor(editor if isinstance(editor, ModernCodeEditor) else None)
            source = editor or group.currentWidget()
            path = getattr(source, "file_path", None) or getattr(source, "current_file_path", None)
            if path and getattr(self, "ai_panel", None) is not None:
                self.ai_panel._workspace_source_editor = source
            self.update_analysis_panels()
            self._sync_special_activity()

    def refresh_editor_run_controls(self):
        for group in self.editor_groups():
            group.run_controls.refresh()

    def _on_editor_focus_changed(self, previous, current):
        if current is not None:
            for group in self.editor_groups():
                if current is group or group.isAncestorOf(current):
                    self._set_active_group(group)
                    break

    def _set_active_group(self, group):
        """Устанавливает новое значение для active group.

        Args:
            group: Параметр group.
        """
        if group in self.editor_groups() and group is not self.active_tab_widget:
            self.active_tab_widget = group
            self._on_editor_tab_changed(group)

    def editor_groups(self):
        """Выполняет операцию editor groups.

        Returns:
            Результат выполнения операции или результирующий объект.
        """
        groups = [self.tab_widget]
        if self.split_tab_widget is not None:
            groups.append(self.split_tab_widget)
        return groups

    def close_tab_from_group(self, group, index):
        """Закрывает и освобождает системные ресурсы tab from group.

        Args:
            group: Параметр group.
            index: Смещение или индекс начального элемента для выборки.
        """
        if group is self.active_tab_widget:
            self.close_tab(index)
        else:
            old = self.active_tab_widget
            self.active_tab_widget = group
            self.close_tab(index)
            if old in self.editor_groups() and old.count():
                self._set_active_group(old)
                self.save_current_session()

    def show_ai_agent(self):
        """Open the AI workspace tab and focus the chat."""
        if not self.extension_enabled("ai"):
            return
        self._handle_activity("ai")

    def set_agent_busy(self, busy: bool):
        """Подсветить иконку агента, пока выполняется команда пользователя."""
        setter = getattr(getattr(self, "top_bar", None), "set_agent_busy", None)
        if callable(setter):
            setter(bool(busy))

    def action_ai_explain_selection(self):
        """Ask the AI agent to explain the current selection/line."""
        if not self.extension_enabled("ai"):
            return
        editor = self.get_current_editor()
        if editor is None:
            CustomDialog("Нет активного редактора").exec()
            return
        panel = getattr(self, "ai_panel", None)
        if panel is None:
            return
        panel.send_with_context("Объясни, что делает этот код, и подскажи, как его улучшить.", editor=editor)

    def action_ai_apply_code(self):
        """Apply the first code block of the AI answer to the editor."""
        if not self.extension_enabled("ai"):
            return
        panel = getattr(self, "ai_panel", None)
        applied = bool(panel is not None and panel.apply_last_code())
        if applied:
            self.status_bar.showMessage("Код из ответа ИИ вставлен в редактор")
        else:
            self.status_bar.showMessage("В ответе ИИ нет блока кода для применения")
        return applied

    def action_ai_copy_answer(self):
        """Copy the last AI answer to the clipboard."""
        if not self.extension_enabled("ai"):
            return
        panel = getattr(self, "ai_panel", None)
        copied = bool(panel is not None and panel.copy_last_answer())
        if not copied:
            self.status_bar.showMessage("Нет ответа ИИ для копирования")
        return copied

    def _handle_activity(self, key):
        """Обрабатывает событие или входящие данные activity.

        Args:
            key: Ключ доступа или идентификатор параметра.
        """
        panels = {
            "explorer": self.explorer_panel,
            "search": self.search_panel,
            "git": self.git_panel,
            "todo": getattr(self, "todo_panel", None),
            "scenario": getattr(self, "scenario_panel", None),
        }
        if key == "settings":
            self.action_open_settings()
            return
        if key in {"todo", "git", "intelligence"} and not self.extension_enabled(key):
            return
        if key == "intelligence":
            self.show_project_analysis()
            return
        if key == "ai":
            if not self.extension_enabled("ai"):
                return
            if getattr(self, "ai_panel", None) is not None:
                self.ai_panel._open_agent_team()
            return
        if key == "toggle_sidebar":
            self.toggle_sidebar()
            return
        panel = panels.get(key)
        if panel is None:
            return
        self.activity_bar.set_sidebar_active(key)
        self.side_panel.setMinimumWidth(325 if key == "git" else 260)
        # isHidden tracks the selected page even while the entire sidebar is collapsed.
        if panel.isHidden():
            previous = next((item for item in panels.values() if item is not None and not item.isHidden()), None)
            if previous is not None:
                previous.hide()
            panel.show()
            from widgets.animations import fade_in, DURATION
            fade_in(panel, duration=DURATION["normal"])

        if not self.sidebar_visible:
            self.toggle_sidebar()

        QtCore.QTimer.singleShot(0, lambda: self._refresh_side_panel(key, panel))

    def _refresh_side_panel(self, key, panel):
        if not panel.isVisible():
            return
        if key == "todo":
            panel.refresh_tasks()
        elif key == "search":
            panel.refresh_if_needed()

    def _ensure_intelligence_panel_project(self, root=None):
        """Привязать панель анализа к корню проекта без лишнего сброса результатов."""
        if not hasattr(self, "intelligence_panel"):
            return
        panel = self.intelligence_panel
        if root is None:
            project = self.current_project
            root = getattr(project, "root_path", None) if project else None
            if not root:
                root = panel._resolve_root_path()
        if not root:
            return
        root_path = Path(str(root)).resolve()
        engine = getattr(panel, "engine", None)
        engine_root = getattr(engine, "root", None) if engine else None
        if engine_root and Path(engine_root).resolve() == root_path:
            return
        analyzers = getattr(self.current_project, "analyzers", None) if self.current_project else None
        panel.set_project(str(root_path), analyzers)

    def _ensure_project_center_analysis_updates(self):
        """Обновлять сводку центра проекта после фонового анализа."""
        if getattr(self, "_project_center_analysis_updates", False):
            return
        panel = getattr(self, "intelligence_panel", None)
        if panel is None:
            return
        panel.analysis_ready.connect(self._update_project_center_analysis_metrics)
        self._project_center_analysis_updates = True

    def _update_project_center_analysis_metrics(self, _analysis=None):
        found = self._find_special_tab("projectCenter")
        if not found:
            return
        group, index = found
        center = group.widget(index)
        if isinstance(center, ProjectCenter):
            center._refresh_analysis_summary()

    def _kickoff_project_analysis_for_center(self, root):
        """Запустить анализ один раз, если для центра проекта ещё нет данных."""
        if not self.extension_enabled("intelligence") or not root:
            return
        panel = self.intelligence_panel
        if getattr(panel, "_thread", None) is not None:
            return
        analysis = getattr(panel, "analysis", None)
        files = getattr(analysis, "files", None) if analysis else None
        if files:
            return
        QtCore.QTimer.singleShot(0, panel.refresh)

    def _project_center_analysis_snapshot(self):
        """Метрики анализатора для сводки в центре проекта (только чтение, без запуска)."""
        if not self.extension_enabled("intelligence"):
            return None
        project = self.current_project
        if project is None:
            return None
        root = Path(str(getattr(project, "root_path", "") or "")).resolve()
        panel = getattr(self, "intelligence_panel", None)
        if panel is None:
            return None
        engine = getattr(panel, "engine", None)
        engine_root = getattr(engine, "root", None) if engine else None
        if not engine_root or Path(engine_root).resolve() != root:
            return None
        analysis = getattr(panel, "analysis", None) or getattr(engine, "analysis", None)
        files = getattr(analysis, "files", None) if analysis else None
        if not files:
            if getattr(panel, "_thread", None) is not None:
                return {"pending": True}
            return None
        metrics = engine.metrics()
        functions = len([
            symbol for symbol in analysis.symbols
            if symbol.kind in {"function", "method"}
        ])
        classes = len([
            symbol for symbol in analysis.symbols
            if symbol.kind in {"class", "struct", "interface"}
        ])
        return {
            "files": len(analysis.files),
            "lines": metrics.get("lines", analysis.total_lines),
            "functions": functions,
            "classes": classes,
        }

    def show_project_analysis(self):
        if not self.extension_enabled("intelligence"):
            return
        self._ensure_intelligence_panel_project()
        panel = self.intelligence_panel
        source = getattr(self.get_current_editor(), "file_path", None)
        if source:
            panel.editor_path_hint = str(source)
        self._show_analysis_workspace_tab("projectAnalysis", "Анализ проекта", panel)

    def _refresh_project_center_if_open(self):
        found = self._find_special_tab("projectCenter")
        if not found:
            return
        group, index = found
        center = group.widget(index)
        if isinstance(center, ProjectCenter):
            center.refresh()

    def _wire_project_center(self, center: ProjectCenter) -> None:
        center.on_run = self.action_run_from_f5
        center.on_tasks = lambda: self._handle_activity("todo")
        center.on_tasks_refresh = self.todo_panel.refresh_tasks
        center.on_git = lambda: self._handle_activity("git")
        center.on_scenario = lambda: self.activity_bar.set_activity("scenario")
        center.on_ai = self.show_ai_agent
        center.on_quick_open = self.action_quick_open
        center.on_terminal = (
            lambda: self.toggle_terminal()
            if not self.terminal_visible
            else self.console_widget.get_terminal().setFocus()
        )
        center.on_analyzers = self.show_project_analyzers
        center.on_run_settings = self.action_edit_run_profiles
        center.on_show_analysis = self.show_project_analysis

        def open_relative(rel_path: str, line: int = 1) -> None:
            root = self._project_root_path()
            if not root or not rel_path:
                return
            full = Path(root) / rel_path.replace("\\", "/").lstrip("/")
            self.open_analysis_location(str(full.resolve()), max(1, line))

        center.on_open_relative = open_relative
        center.on_open_task = self.open_task_anchor

    def show_project_center(self):
        project = self.current_project
        if project is None:
            self.project_handler.show_no_project_message()
            return
        if self._find_special_tab("welcome"):
            self.close_special_tab("welcome")
        found = self._find_special_tab("projectCenter")
        if found:
            group, index = found
            center = group.widget(index)
        else:
            center = ProjectCenter(self)
            group = self.active_tab_widget
            index = group.addTab(center, "Центр проекта")
        self._wire_project_center(center)
        root = getattr(project, "root_path", None) or (project.get("root") if isinstance(project, dict) else None)
        name = getattr(project, "name", None) or (project.get("name") if isinstance(project, dict) else None)
        command = getattr(project, "launch_command", "") or (project.get("launch_command", "") if isinstance(project, dict) else "")
        center.analysis_snapshot = self._project_center_analysis_snapshot
        center.set_project(root, name, self.extension_enabled("ai"), command)
        if root and self.extension_enabled("intelligence"):
            self._ensure_project_center_analysis_updates()
            self._ensure_intelligence_panel_project(root)
            self._kickoff_project_analysis_for_center(root)
        center.tasks_button.setVisible(self.extension_enabled("todo"))
        center.git_button.setVisible(self.extension_enabled("git"))
        self._set_active_group(group)
        group.setCurrentIndex(index)

    def show_home_screen(self):
        """Show the home tab that matches the current workspace state."""
        if self.current_project is not None:
            self.show_project_center()
        elif not self.get_open_file_paths():
            self.show_welcome_screen()

    def show_project_analyzers(self):
        if not self.extension_enabled("intelligence"):
            return
        project = self.current_project
        if project is None:
            self.project_handler.show_no_project_message()
            return
        if self._find_special_tab("projectAnalyzers") is None:
            from widgets.AnalysisProfilesDialog import AnalyzerProfilesEditor

            editor = AnalyzerProfilesEditor(project, current=project.analyzers, parent=self)
            editor.open_analysis_requested.connect(self.show_project_analysis)

            def apply(selected):
                current = self.current_project
                if current is not None and current.root_path == project.root_path:
                    if self.project_handler.apply_analyzers(current, selected):
                        editor.result_hint.setText("Набор проверок сохранён для проекта.")

            editor.apply_requested.connect(apply)
        else:
            editor = None
        self._show_analysis_workspace_tab("projectAnalyzers", "Анализаторы", editor)

    def _show_analysis_workspace_tab(self, kind, title, widget):
        existing = self._find_special_tab(kind)
        if existing:
            group, index = existing
        else:
            group = self.active_tab_widget
            index = group.addTab(widget, title)
            widget.show()
        self._set_active_group(group)
        group.setCurrentIndex(index)
        self._sync_special_activity()

    def show_command_palette(self):
        """Выполняет операцию show command palette.
        """
        commands = [
            ("Файл: Новый файл", "new"),
            ("Файл: Открыть файл", "open"),
            ("Файл: Сохранить", "save"),
            ("Файл: Сохранить всё", "save_all"),
            ("Файл: Открыть в HEX-просмотрщике…", "open_hex"),
            ("Файл: Открыть как таблицу…", "open_table"),
            ("Файл: Открыть PDF…", "open_pdf"),
            ("Вид: Переключить терминал", "terminal"),
            ("Вид: Разделить редактор", "split"),
            ("Вид: Проводник", "explorer"),
            ("Вид: Поиск", "search"),
            ("Вид: Архитектурный граф", "graph"),
            ("Вид: Предпросмотр Markdown / HTML", "preview_markdown"),
            ("Запуск: Запустить текущий файл", "run"),
            ("Запуск: Запустить тесты проекта", "tests"),
            ("Проект: Открыть проект", "project"),
            ("Настройки: Параметры", "settings"),
            ("Окно: Закрыть активный редактор", "close"),
            ("Перейти к файлу (Быстрое открытие)", "quick_open"),
            ("Перейти к символу проекта", "goto_symbol"),
            ("Перейти к строке", "goto_line"),
            ("Переименовать символ", "rename"),
            ("Проект: Анализ проекта", "intelligence"),
            ("Проект: Настроить анализаторы", "analyzers"),
            ("Проект: Анализ влияния текущего файла", "impact"),
            ("Проект: Изменить капсулу", "capsule"),
            ("Справка: Руководство пользователя (Документация)", "documentation"),
            ("Справка: Горячие клавиши", "shortcuts"),
            ("Справка: Проверить обновления…", "updates"),
            ("Справка: Интеграция с проводником…", "shell"),
            ("Справка: О программе", "about"),
        ]
        dialog = CommandPalette(commands, self)
        dialog.command_triggered.connect(self.execute_command_palette)
        dialog.exec()

    def execute_command_palette(self, command):
        """Исполняет команду или алгоритм command palette.

        Args:
            command: Параметр command.
        """
        actions = {
            "new": self.action_new_file, "open": self.action_open_file,
            "open_hex": self.action_open_hex_file, "open_table": self.action_open_table_file,
            "open_pdf": self.action_open_pdf_file,
            "save": self.action_save_file, "save_all": self.action_save_all_files,
            "terminal": self.toggle_terminal, "split": self.split_editor,
            "explorer": lambda: self.activity_bar.set_activity("explorer"),
            "search": lambda: self.activity_bar.set_activity("search"),
            "graph": lambda: self.open_graph_editor(self.intelligence_panel.engine, 'modules') if getattr(self.intelligence_panel, 'engine', None) else CustomDialog("Сначала откройте проект для просмотра графа").exec(),
            "preview_markdown": self.action_preview_markdown,
            "run": self.action_run_from_f5, "project": self.action_open_project,
            "tests": self.workbench.run_tests,
            "settings": self.action_open_settings, "close": self.action_close_file,
            "quick_open": self.action_quick_open, "goto_line": self.action_goto_line,
            "goto_symbol": self.action_goto_symbol,
            "rename": self.action_rename_symbol,
            "intelligence": self.show_project_analysis,
            "analyzers": self.show_project_analyzers,
            "todo": lambda: self.activity_bar.set_activity("todo"),
            "impact": self.action_analyze_current_impact,
            "adversary": self.action_adversary_test,
            "capsule": self.action_change_capsule,
            "documentation": self.action_open_documentation,
            "shortcuts": self.show_keyboard_shortcuts,
            "updates": self.action_check_updates,
            "shell": self.action_shell_integration,
            "about": self.action_about,
        }
        handler = actions.get(command)
        if handler:
            handler()

    def _move_active_tab_to_split(self):
        """Выполняет операцию  move active tab to split.
        """
        current_group = self.active_tab_widget or self.tab_widget
        index = current_group.currentIndex()
        if index < 0:
            return
        widget = current_group.widget(index)
        if widget and not isinstance(widget, Ui_Welcome):
            current_group.transfer_tab_to(index, self.split_tab_widget, notify=False)

    def split_editor(self, *, orientation=None):
        """Выполняет операцию split editor.
        """
        if self.split_tab_widget is not None:
            if orientation is None:
                self.unsplit_editor()
            else:
                self.editor_area_splitter.setOrientation(orientation)
                self.editor_area_splitter.setSizes([1, 1])
            return
        self.editor_area_splitter.setOrientation(orientation or QtCore.Qt.Orientation.Horizontal)
        self.split_tab_widget = TabWidget(self.editor_area_splitter, self.app_manager.settings)
        self.split_tab_widget.setObjectName("editorGroupSecondary")
        self.editor_area_splitter.addWidget(self.split_tab_widget)
        self._connect_tab_group(self.split_tab_widget)
        self.tab_widget.merge_split_button.show()
        self.split_tab_widget.show()
        self._move_active_tab_to_split()
        self._set_active_group(self.split_tab_widget)
        # Always start a split as a true 50/50 editor layout.
        QtCore.QTimer.singleShot(0, lambda: self.editor_area_splitter.setSizes([1, 1]))

    def unsplit_editor(self):
        """Remove the secondary editor group and keep its tabs in the primary group."""
        secondary = self.split_tab_widget
        if secondary is None:
            return
        primary = self.tab_widget
        active = (self.active_tab_widget.currentWidget()
                  or secondary.currentWidget() or primary.currentWidget())
        self.split_tab_widget = None
        widgets = []
        while secondary.count():
            widget = secondary.widget(0)
            title = secondary.tabText(0)
            icon = secondary.tabIcon(0)
            tip = secondary.tabToolTip(0)
            secondary.removeTab(0)
            widgets.append((widget, title, icon, tip))
        for widget, title, icon, tip in widgets:
            idx = primary.addTab(widget, icon, title)
            primary.setTabToolTip(idx, tip)
        if active is not None and primary.indexOf(active) >= 0:
            primary.setCurrentWidget(active)
        self.top_bar.run_stack.removeWidget(secondary.run_controls)
        secondary.run_controls.setParent(secondary)
        secondary.hide()
        secondary.setParent(None)
        secondary.deleteLater()
        primary.merge_split_button.hide()
        self.editor_area_splitter.setSizes([1])
        self._set_active_group(primary)
        if not primary.count() and not getattr(self, "_suspend_session_save", False):
            self.show_home_screen()

    def _collapse_empty_editor_group(self):
        if self.split_tab_widget is not None and any(not group.count() for group in self.editor_groups()):
            self.unsplit_editor()

    def new_terminal(self):
        """Выполняет операцию new terminal.
        """
        if not self.terminal_visible:
            self.toggle_terminal()
        if hasattr(self.console_widget, 'new_terminal'):
            self.console_widget.new_terminal()
        else:
            self.console_widget.get_terminal().setFocus()

    def _restore_last_project(self, settings) -> bool:
        """Выполняет операцию  restore last project.

        Args:
            settings: Словарь или объект параметров конфигурации.

        Returns:
            bool: Результат выполнения операции или результирующий объект.
        """
        try:
            from widgets.ProjectManager import project_manager
            root = settings.get("last_workspace")
            if root is None:
                recent = project_manager.get_recent_projects()
                root = next((p.root_path for p in recent if p.last_opened and Path(p.root_path).is_dir()), "")
            if not root or not Path(root).is_dir():
                return False
            project = project_manager.open_project(root)
            if project is None:
                return False
            self.project_handler.on_project_opened(project)
            return True
        except Exception:
            logger.exception("Failed to restore last project")
            return False

    def _restore_previous_session(self, settings) -> bool:
        """Выполняет операцию  restore previous session.

        Args:
            settings: Словарь или объект параметров конфигурации.

        Returns:
            bool: Результат выполнения операции или результирующий объект.
        """
        if not settings.get("restore_session", False):
            return False
        return self._restore_standalone_editors()

    def _initialize_application(self):
        """Выполняет операцию  initialize application.
        """
        restore_backup()
        self.setWindowTitle("Kvelyra")
        if hasattr(self, "top_bar"):
            self.top_bar.set_project("")
        sm = get_settings_manager()
        s = sm.get_all_settings()

        restored_project = self._restore_last_project(s)
        restored_session = False
        if not restored_project:
            restored_session = self._restore_previous_session(s)

        if self.active_tab_widget.count() == 0:
            self.show_home_screen()

        if not restored_project:
            self.intelligence_panel.set_project(None)

    def _set_explorer_location_title(self, path):
        """Report the current project/root folder as the Explorer header tooltip.

        The header keeps the section title ("ПРОВОДНИК" / "ПОИСК" / …) which is
        owned by _handle_activity(); writing the folder name into the same label
        produced the duplicated title strip.
        """
        label = getattr(self, 'explorer_section_title', None)
        if label is None:
            return
        folder = ""
        if self.current_project is not None:
            folder = str(getattr(self.current_project, 'name', '') or "")
        if not folder:
            try:
                p = Path(str(path))
                folder = p.name or p.anchor.replace('\\', '/') or str(path)
            except Exception:
                folder = str(path)
        label.setToolTip(f"Проводник: {folder}" if folder else "Проводник")

    def _activate_first_visible_panel(self):
        """Выполняет операцию  activate first visible panel.
        """
        panels = [
            ("explorer", self.explorer_panel),
            ("search", self.search_panel),
            ("git", self.git_panel),
            ("scenario", getattr(self, "scenario_panel", None)),
        ]
        if hasattr(self, "todo_panel") and self.todo_panel:
            panels.append(("todo", self.todo_panel))
        for key, p in panels:
            if p and p.isVisible():
                self.activity_bar.set_active_visual(key)
                return
        self.explorer_panel.show()
        self.activity_bar.set_active_visual("explorer")

    def toggle_sidebar(self):
        """Reveal a cached sidebar image without resizing the editor per frame."""
        if not getattr(self, "workspace_splitter", None):
            return
        _cancel_panel_overlay(self, "_sidebar_overlay")
        self.sidebar_visible = not self.sidebar_visible
        sizes = self.workspace_splitter.sizes()
        total = max(1, sum(sizes), self.workspace_splitter.width())
        target_width = int(get_settings_manager().get_setting("sidebar_width", 280)) if self.sidebar_visible else 0
        target_width = max(0, min(target_width, total - 1))
        animate = _panel_animation_enabled(self)
        if self.sidebar_visible:
            if animate:
                origin = self.workspace_splitter.mapTo(self, QtCore.QPoint(0, 0))
                target_rect = QtCore.QRect(
                    origin.x(), origin.y(), target_width, self.workspace_splitter.height()
                )
                old_image = self.grab(target_rect)
            self.side_panel.show()
            self._activate_first_visible_panel()
        elif animate:
            old_rect = QtCore.QRect(
                self.side_panel.mapTo(self, QtCore.QPoint(0, 0)), self.side_panel.size()
            )
            old_image = self.side_panel.grab()
        self.workspace_splitter.setSizes([target_width, max(1, total - target_width)])
        if not self.sidebar_visible:
            self.side_panel.hide()
            self.activity_bar.set_active_visual(None)
            if animate:
                _start_panel_overlay(self, "_sidebar_overlay", old_rect, old_image,
                                     edge="left", opening=False)
            return
        if animate:
            actual_rect = QtCore.QRect(
                self.side_panel.mapTo(self, QtCore.QPoint(0, 0)), self.side_panel.size()
            )
            _start_panel_overlay(
                self, "_sidebar_overlay", actual_rect, self.side_panel.grab(),
                old_image=old_image, edge="left", opening=True,
            )

    def _adjust_terminal_size(self):
        """Keep the integrated bottom panel at a sensible height after resize."""
        if self.terminal_visible and self.console_widget and self.editor_splitter:
            total = max(300, self.editor_splitter.height())
            current = self.editor_splitter.sizes()
            panel_height = current[1] if len(current) > 1 and current[1] > 0 else min(300, max(220, total // 3))
            self.editor_splitter.setSizes([max(200, total - panel_height), panel_height])

    def resizeEvent(self, event):
        """Выполняет операцию resizeEvent.

        Args:
            event: Параметр event.
        """
        super().resizeEvent(event)
        QtCore.QTimer.singleShot(0, self._adjust_terminal_size)

    def keyPressEvent(self, event):
        """Выполняет операцию keyPressEvent.

        Args:
            event: Параметр event.
        """
        ctrl = bool(event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier)
        shift = bool(event.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
        key = event.key()

        if ctrl and not shift and key == QtCore.Qt.Key.Key_S:
            self.action_save_file()
            return
        if ctrl and shift and key == QtCore.Qt.Key.Key_S:
            self.action_save_as_file()
            return
        if ctrl and not shift and key == QtCore.Qt.Key.Key_O:
            self.action_open_file()
            return
        if ctrl and shift and key == QtCore.Qt.Key.Key_O:
            self.action_open_project()
            return
        if ctrl and not shift and key == QtCore.Qt.Key.Key_N:
            self.action_new_file()
            return
        if ctrl and not shift and key == QtCore.Qt.Key.Key_W:
            self.action_close_file()
            return
        if ctrl and not shift and key == QtCore.Qt.Key.Key_P:
            self.action_quick_open()
            return
        if (ctrl and shift and key == QtCore.Qt.Key.Key_P) or key == QtCore.Qt.Key.Key_F1:
            self.show_command_palette()
            return
        if key == QtCore.Qt.Key.Key_F5:
            if ctrl: self.action_run_project()
            elif shift: self.action_debug_from_shortcut()
            else: self.action_run_from_f5()
            return
        if ctrl and key == QtCore.Qt.Key.Key_G:
            self.action_goto_line()
            return
        if ctrl and (key in (QtCore.Qt.Key.Key_QuoteLeft, QtCore.Qt.Key.Key_AsciiTilde) or event.text() == '`'):
            self.toggle_terminal()
            return
        if ctrl and (key == QtCore.Qt.Key.Key_Backslash or event.text() == '\\'):
            self.toggle_sidebar()
            return
        if ctrl and shift and key == QtCore.Qt.Key.Key_F:
            self._focus_search()
            return
        if ctrl and not shift and key == QtCore.Qt.Key.Key_F:
            self._trigger_find()
            return
        if ctrl and not shift and key == QtCore.Qt.Key.Key_H:
            self._trigger_replace()
            return
        super().keyPressEvent(event)

    def load_session_files(self):
        """Restore standalone session files only if no project is active."""
        if self.current_project:
            return
        if not self._restore_standalone_editors():
            if self.active_tab_widget.count() == 0:
                self.show_home_screen()

    def _restore_standalone_editors(self):
        state = load_session_state()
        files = state.get("files", [])
        for path in files:
            self.restore_session_file(path, state.get("cursors"))
        self.activate_session_file(state.get("active"))
        return bool(files)

    def activate_session_file(self, path):
        if isinstance(path, str):
            self.file_manager._find_and_focus_open_tab(path)

    def restore_session_file(self, path, cursors):
        previous = getattr(self, "_restoring_session_file", False)
        self._restoring_session_file = True
        try:
            if not Path(path).is_file():
                return
            self.file_manager.open_file(path)
            if not self.file_manager._find_and_focus_open_tab(path):
                return
            tab = self.get_current_editor()
            editor = getattr(tab, "editor", None)
            state = cursors.get(path) if isinstance(cursors, dict) else None
            if editor is None or not isinstance(state, dict) or type(state.get("position")) is not int:
                return
            cursor = editor.textCursor()
            end = editor.document().characterCount() - 1
            cursor.setPosition(min(end, max(0, state["position"])))
            editor.setTextCursor(cursor)
            editor.centerCursor()
            for key, bar in (("vertical", editor.verticalScrollBar()),
                             ("horizontal", editor.horizontalScrollBar())):
                if type(state.get(key)) is int:
                    bar.setValue(state[key])
        except Exception:
            logger.exception("Failed to restore session file")
        finally:
            self._restoring_session_file = previous

    def action_new_file(self):
        """Выполняет операцию action new file.
        """
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Создать новый файл", "", "Все файлы (*);;Документ Word (*.docx)"
        )
        if not file_path:
            return
        if Path(file_path).suffix.lower() == ".docx":
            try:
                from docx import Document
                from io import BytesIO
                path = str(Path(file_path).resolve())
                if self.file_manager._find_and_focus_open_tab(path):
                    return
                doc = Document()
                doc.add_paragraph()
                buffer = BytesIO()
                doc.save(buffer)
                target = QtCore.QSaveFile(path)
                if (not target.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
                        or target.write(buffer.getvalue()) != buffer.tell() or not target.commit()):
                    raise OSError(target.errorString())
                self.file_manager.open_document_file(path, edit=True)
            except Exception as exc:
                CustomDialog(f"Ошибка создания документа: {exc}").exec()
            return
        root = getattr(self.current_project, "root_path", None)
        try:
            templates = load_templates(root)
            content = ask_template(self, templates, file_path=file_path, root=root)
        except Exception:
            logger.exception("Не удалось применить шаблон нового файла")
            content = ""
        if content is None:
            return
        try:
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(content)
            self.file_manager.open_file(file_path)
            if file_path not in self.app_manager.session_files:
                self.app_manager.session_files.append(file_path)
        except Exception as e:
            CustomDialog(f"Ошибка создания файла: {str(e)}").exec()

    def action_open_file(self):
        """Выполняет операцию action open file.
        """
        file_paths, _ = QFileDialog.getOpenFileNames(
            self, "Открыть файл", "", "Все файлы (*)"
        )
        for file_path in file_paths:
            self.file_manager.open_file(file_path)

    def action_open_hex_file(self):
        """Открыть любой файл в HEX-просмотрщике."""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Открыть в HEX-просмотрщике", "", "Все файлы (*)"
        )
        if file_path:
            self.file_manager.open_binary_file(file_path)

    def action_open_table_file(self):
        """Открыть табличный файл в просмотрщике таблиц."""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Открыть таблицу", "", "Таблицы (*.csv *.tsv *.tab *.xlsx *.xlsm);;Все файлы (*)"
        )
        if file_path:
            self.file_manager.open_table_file(file_path)

    def action_open_pdf_file(self):
        """Открыть PDF файл в просмотрщике документов."""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Открыть PDF", "", "PDF документы (*.pdf);;Все файлы (*)"
        )
        if file_path:
            self.file_manager.open_pdf_file(file_path)

    def action_open_project(self):
        """Выполняет операцию action open project.
        """
        self.project_handler.open_project()

    def _refresh_intelligence_panel_if_visible(self):
        """Выполняет операцию  refresh intelligence panel if visible.
        """
        if self.intelligence_panel and self.intelligence_panel.isVisible():
            self.intelligence_panel.refresh()

    def action_save_file(self):
        """Выполняет операцию action save file.
        """
        tab = self.active_tab_widget.currentWidget()
        if getattr(tab, "is_office_tab", False):
            return tab.save_file()
        current_editor = self.get_current_editor()
        if not current_editor or self.is_special_widget(current_editor):
            return False
        if self.file_manager.save_file(current_editor):
            if hasattr(current_editor, "editor") and hasattr(current_editor.editor, "document"):
                current_editor.editor.document().setModified(False)
            if getattr(current_editor, "file_path", None) and self.workspace_index.root:
                self.workspace_index.update_file(Path(current_editor.file_path), current_editor.get_code())
                self._refresh_intelligence_panel_if_visible()
            current_index = self.active_tab_widget.currentIndex()
            self.remove_unsaved_marker(current_index)
            self.recalculate_unsaved_count()
            return True
        error = getattr(current_editor, "last_save_error", "")
        if error:
            self.status_bar.showMessage(error)
        return False

    def action_save_all_files(self):
        """Выполняет операцию action save all files.
        """
        self.file_manager.save_all_files()

    def action_save_as_file(self, *, utf8=False):
        """Выполняет операцию action save as file.

        Raises:
            IOError: При возникновении ошибки в процессе выполнения.
        """
        tab = self.active_tab_widget.currentWidget()
        if getattr(tab, "is_office_tab", False):
            return tab.save_as() if Path(tab.file_path).suffix.lower() == ".docx" else False
        current_editor = self.get_current_editor()
        if not current_editor or self.is_special_widget(current_editor):
            return

        old_path = getattr(current_editor, "file_path", None)
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить как UTF-8" if utf8 else "Сохранить файл как",
            str(old_path) if old_path else "", "Все файлы (*)"
        )
        if not file_path:
            return

        try:
            if isinstance(current_editor, HexViewer):
                CustomDialog("Двоичные файлы доступны только для чтения.").exec()
                return

            if not current_editor.save_file_as(file_path, utf8=utf8):
                raise IOError(getattr(current_editor, "last_save_error", "") or "Не удалось сохранить файл")
            if hasattr(current_editor, "editor") and hasattr(current_editor.editor, "document"):
                current_editor.editor.document().setModified(False)
            if self.workspace_index.root:
                self.workspace_index.update_file(Path(file_path), current_editor.get_code())

            if old_path and str(old_path) in self.app_manager.session_files:
                self.app_manager.session_files.remove(str(old_path))

            new_path = str(Path(file_path).resolve())
            if new_path not in self.app_manager.session_files:
                self.app_manager.session_files.append(new_path)
            self.save_current_session()

            index = self.active_tab_widget.currentIndex()
            self.update_tab_title(index, Path(file_path).name)
            self.active_tab_widget.run_controls.refresh()
            self.search_panel.protect_open_files()
            self.remove_unsaved_marker(index)
            self.recalculate_unsaved_count()
        except Exception as e:
            CustomDialog(f"Ошибка сохранения файла: {str(e)}").exec()

    def action_close_file(self):
        """Выполняет операцию action close file.
        """
        focused = QtWidgets.QApplication.focusWidget()
        terminal = getattr(self, "terminal_widget", None)
        if terminal is not None and focused is not None and terminal.isAncestorOf(focused):
            terminal.close_current_tab()
            return
        current_index = self.active_tab_widget.currentIndex()
        if current_index >= 0:
            self.close_tab(current_index)

    def action_close_all_files(self):
        """Выполняет операцию action close all files.
        """
        for i in range(self.active_tab_widget.count() - 1, -1, -1):
            self.close_tab(i)

    def action_clear_cache(self):
        """Выполняет операцию action clear cache.
        """
        try:
            clearCache()
            self.action_clear_recent_files()
            self.app_manager.session_files.clear()
            saveSession(self.app_manager.session_files)
            self.action_close_all_files()
            self.show_home_screen()
            CustomDialog("Кэш успешно очищен").exec()
        except Exception as e:
            CustomDialog(f"Ошибка очистки кэша: {str(e)}").exec()

    def action_clear_recent_files(self):
        """Выполняет операцию action clear recent files.
        """
        self.app_manager.recent_files.clear()
        saveRecent(self.app_manager.recent_files)
        if self.recent_files_menu is not None:
            self.ui_manager._update_recent_files_menu()
        if self._welcome_tab is not None:
            self._welcome_tab.set_recent_files([])

    def close_all_editor_tabs(self):
        """Validate all closes before removing any editor tab."""
        old = self.active_tab_widget
        planned = []
        self._suspend_session_save = True
        try:
            for group in self.editor_groups():
                self.active_tab_widget = group
                for index in range(group.count() - 1, -1, -1):
                    editor = group.widget(index)
                    if editor.property("pyscribeSpecial") in {"welcome", "settings", "extensions"}:
                        continue
                    if not self._confirm_tab_close(index, editor):
                        return False
                    planned.append((group, index, editor))
            self._suspend_session_save = False
            if self.current_project is not None or self.get_open_file_paths():
                self.save_current_session()
            self._suspend_session_save = True
            for group, index, editor in planned:
                self.active_tab_widget = group
                self._remove_editor_tab(index, editor)
            self.unsplit_editor()
            return True
        finally:
            self.active_tab_widget = old if old in self.editor_groups() else self.tab_widget
            self._suspend_session_save = False

    def action_undo(self):
        """Выполняет операцию action undo.
        """
        focused = QtWidgets.QApplication.focusWidget()
        if focused is not None and callable(getattr(focused, "undo", None)):
            focused.undo()
            return
        current_editor = self.get_current_editor()
        if current_editor:
            target = getattr(current_editor, 'editor', current_editor)
            if hasattr(target, 'undo'):
                target.undo()

    def action_redo(self):
        """Выполняет операцию action redo.
        """
        focused = QtWidgets.QApplication.focusWidget()
        if focused is not None and callable(getattr(focused, "redo", None)):
            focused.redo()
            return
        current_editor = self.get_current_editor()
        if current_editor:
            target = getattr(current_editor, 'editor', current_editor)
            if hasattr(target, 'redo'):
                target.redo()

    def action_cut(self):
        """Выполняет операцию action cut.
        """
        focused = QtWidgets.QApplication.focusWidget()
        if focused is not None and callable(getattr(focused, "cut", None)):
            focused.cut()
            return
        current_editor = self.get_current_editor()
        if current_editor:
            target = getattr(current_editor, 'editor', current_editor)
            if hasattr(target, 'cut'):
                target.cut()

    def action_copy(self):
        """Копирует выделенный текст из сфокусированного виджета.

        Текстовые поля обрабатывают Ctrl+C сами, а вот QLabel с выделяемым
        текстом (сообщения ИИ-агента, подсказки, панели) своей копии не имеют,
        поэтому копирование выполняется здесь.
        """
        focused = QtWidgets.QApplication.focusWidget()
        if self._copy_selection_from_widget(focused):
            return
        hovered = QtWidgets.QApplication.widgetAt(QtGui.QCursor.pos())
        if hovered is not None and hovered is not focused:
            if self._copy_selection_from_widget(hovered):
                return
        current_editor = self.get_current_editor()
        if current_editor:
            target = getattr(current_editor, 'editor', current_editor)
            if hasattr(target, 'copy'):
                target.copy()

    @staticmethod
    def _selected_text_of(widget):
        """Возвращает выделенный текст виджета или пустую строку."""
        if widget is None:
            return ""
        getter = getattr(widget, "selectedText", None)
        if callable(getter):
            try:
                text = getter()
            except Exception:
                text = ""
            if isinstance(text, str) and text:
                return text
        cursor_getter = getattr(widget, "textCursor", None)
        if callable(cursor_getter):
            try:
                cursor = cursor_getter()
                text = cursor.selectedText() if cursor is not None else ""
            except Exception:
                text = ""
            if isinstance(text, str) and text:
                return text
        return ""

    def _copy_selection_from_widget(self, widget):
        """Копирует выделение виджета или его родителей; True, если скопировано."""
        chain = []
        current = widget
        while current is not None:
            chain.append(current)
            current = current.parentWidget()
        for candidate in chain:
            text = self._selected_text_of(candidate)
            if not text:
                continue
            copy = getattr(candidate, "copy", None)
            if callable(copy):
                try:
                    copy()
                    return True
                except Exception:
                    pass
            QtWidgets.QApplication.clipboard().setText(text)
            return True
        return False

    def action_paste(self):
        """Выполняет операцию action paste.
        """
        focused = QtWidgets.QApplication.focusWidget()
        if focused is not None and callable(getattr(focused, "paste", None)):
            focused.paste()
            return
        current_editor = self.get_current_editor()
        if current_editor:
            target = getattr(current_editor, 'editor', current_editor)
            if hasattr(target, 'paste'):
                target.paste()

    def action_select_all(self):
        """Выполняет операцию action select all.
        """
        focused = QtWidgets.QApplication.focusWidget()
        if focused is not None and callable(getattr(focused, "selectAll", None)):
            focused.selectAll()
            return
        current_editor = self.get_current_editor()
        if not current_editor:
            return
        target = getattr(current_editor, 'editor', current_editor)
        if hasattr(target, 'selectAll'):
            target.selectAll()
        elif hasattr(target, 'select_all'):
            target.select_all()

    def _focus_search(self):
        """Focus the workspace search panel in the sidebar."""
        self.activity_bar.set_activity("search")
        if hasattr(self, 'search_panel') and hasattr(self.search_panel, 'query'):
            self.search_panel.query.setFocus()
            self.search_panel.query.selectAll()

    def _trigger_find(self):
        """Trigger find in the active code editor or open workspace search."""
        active = self.active_tab_widget.currentWidget()
        if getattr(active, "is_office_tab", False):
            if hasattr(active, "query"):
                active.show_find_bar()
            return
        ed = self.get_current_editor()
        if ed and hasattr(ed, 'show_find_bar'):
            ed.show_find_bar()
        else:
            self._focus_search()

    def _trigger_replace(self):
        """Trigger replace in the active code editor."""
        active = self.active_tab_widget.currentWidget()
        if getattr(active, "is_office_tab", False) and active.word and active._editing():
            active.show_find_bar()
            active.replacement.setFocus()
            return
        ed = self.get_current_editor()
        if ed and hasattr(ed, 'show_replace_bar'):
            ed.show_replace_bar()
        else:
            self._focus_search()

    def action_zoom_in(self):
        """Выполняет операцию action zoom in.
        """
        ed = self.get_current_editor()
        if ed and hasattr(ed, '_zoom_in'):
            ed._zoom_in()
        elif ed and hasattr(ed, 'editor') and hasattr(ed.editor, '_zoom_in'):
            ed.editor._zoom_in()

    def action_zoom_out(self):
        """Выполняет операцию action zoom out.
        """
        ed = self.get_current_editor()
        if ed and hasattr(ed, '_zoom_out'):
            ed._zoom_out()
        elif ed and hasattr(ed, 'editor') and hasattr(ed.editor, '_zoom_out'):
            ed.editor._zoom_out()

    def action_reset_zoom(self):
        """Выполняет операцию action reset zoom.
        """
        ed = self.get_current_editor()
        if ed and hasattr(ed, '_reset_zoom'):
            ed._reset_zoom()
        elif ed and hasattr(ed, 'editor') and hasattr(ed.editor, '_reset_zoom'):
            ed.editor._reset_zoom()

    def action_toggle_comment(self):
        """Выполняет операцию action toggle comment.
        """
        ed = self.get_current_editor()
        if ed and hasattr(ed, '_toggle_comment'):
            ed._toggle_comment()

    def action_duplicate_line(self):
        """Выполняет операцию action duplicate line.
        """
        ed = self.get_current_editor()
        if ed and hasattr(ed, '_duplicate_line'):
            ed._duplicate_line()

    def action_delete_line(self):
        """Выполняет операцию action delete line.
        """
        ed = self.get_current_editor()
        if ed and hasattr(ed, '_delete_line'):
            ed._delete_line()

    def action_toggle_word_wrap(self):
        """Выполняет операцию action toggle word wrap.
        """
        ed = self.get_current_editor()
        if ed and hasattr(ed, 'toggle_word_wrap'):
            ed.toggle_word_wrap()

    def action_run_code(self):
        """Выполняет операцию action run code.
        """
        self.code_runner.run_code()

    def action_launch_parameters(self):
        """Выполняет операцию action launch parameters.
        """
        current_editor = self.get_current_editor()
        if current_editor and hasattr(current_editor, 'file_path'):
            file_path = getattr(current_editor, 'file_path')
            language = getattr(current_editor, 'language', 'txt')
            args_window = ArgsWindow(Path(file_path).name, str(file_path), language)
            args_window.show()

    def _find_special_tab(self, kind: str):
        """Выполняет поиск и возвращает special tab.

        Args:
            kind (str): Параметр kind.

        Returns:
            Результат выполнения операции или результирующий объект.
        """
        if kind == "agentTeam" and getattr(self, "focus_deck", None) and self.focus_deck.team:
            return self.focus_deck, self.focus_deck.indexOf(self.focus_deck.team)
        for group in self.editor_groups():
            match = next((i for i in range(group.count()) if group.widget(i).property("pyscribeSpecial") == kind), None)
            if match is not None:
                return group, match
        return None

    def action_quick_open(self):
        """Выполняет операцию action quick open.
        """
        root = self.workspace_index.root or (self.current_project.root_path if self.current_project else None)
        dialog = QuickOpenDialog(root, self.app_manager.recent_files, self)
        dialog.file_selected.connect(self.file_manager.open_file)
        dialog.exec()

    def action_goto_symbol(self):
        """Глобальный поиск символов рабочей области (Ctrl+T)."""
        from widgets.SymbolNavigationDialog import show_workspace_symbols_dialog

        index = self.workspace_index
        if index.root is None:
            root = self.current_project.root_path if self.current_project else None
            if root:
                index.set_root(str(root))
        if index.root is None:
            return
        record_action("symbol_search_opened")
        show_workspace_symbols_dialog(self, index, on_select=self._open_symbol_location)

    def _open_symbol_location(self, path: str, line: int, col: int = 0) -> None:
        """Открыть файл объявления и поставить курсор на нужную строку."""
        self.file_manager.open_file(path)
        editor = self.get_current_editor()
        widget = getattr(editor, "editor", None)
        if widget is None:
            return
        block = widget.document().findBlockByNumber(max(0, int(line) - 1))
        if block.isValid():
            cursor = QtGui.QTextCursor(block)
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.Right,
                                QtGui.QTextCursor.MoveMode.MoveAnchor, max(0, int(col)))
            widget.setTextCursor(cursor)
            widget.centerCursor()

    def action_goto_line(self):
        """Выполняет операцию action goto line.
        """
        editor = self.get_current_editor()
        if not editor or not hasattr(editor, "editor"):
            return
        line, ok = QtWidgets.QInputDialog.getInt(self, "Перейти к строке", "Номер строки:", 1, 1, 1000000)
        if ok:
            cursor = editor.editor.textCursor()
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.Start)
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.Down, QtGui.QTextCursor.MoveMode.MoveAnchor, line - 1)
            editor.editor.setTextCursor(cursor)
            editor.editor.centerCursor()
            editor.editor.setFocus()

    def action_rename_symbol(self):
        """Preview a scope-aware Python rename before changing the open buffer."""
        editor = self.get_current_editor()
        if not editor or not hasattr(editor, "editor"):
            return
        from core.python_rename import RenameUnavailable, preview_python_rename

        path = getattr(editor, "file_path", None)
        if not path or Path(path).suffix.lower() not in {".py", ".pyw", ".pyi"}:
            QMessageBox.information(self, "Переименование", "Безопасное переименование доступно для Python.")
            return
        text_editor = editor.editor
        cursor = text_editor.textCursor()
        if not cursor.hasSelection():
            cursor.select(QtGui.QTextCursor.SelectionType.WordUnderCursor)
        old = cursor.selectedText()
        if not old or not old.isidentifier():
            return
        new, ok = QtWidgets.QInputDialog.getText(self, "Переименовать символ", f"Переименовать '{old}' в:", text=old)
        if not ok or not new or new == old:
            return
        source = editor.get_code()
        location = QtGui.QTextCursor(text_editor.document())
        location.setPosition(cursor.selectionStart())
        try:
            updated, diff = preview_python_rename(
                source, str(path), location.blockNumber() + 1,
                location.positionInBlock(), new,
            )
        except RenameUnavailable as exc:
            QMessageBox.information(self, "Переименование", str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Проверка переименования")
        dialog.resize(780, 500)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Проверьте изменения перед применением:"))
        preview = QtWidgets.QPlainTextEdit(diff, dialog)
        preview.setReadOnly(True)
        layout.addWidget(preview)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel, parent=dialog
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if exec_designer(dialog, 'app/main_window/ModernMainWindow/action_rename_symbol.ui') != QDialog.DialogCode.Accepted or editor.get_code() != source:
            return
        edit_cursor = text_editor.textCursor()
        edit_cursor.beginEditBlock()
        edit_cursor.select(QtGui.QTextCursor.SelectionType.Document)
        edit_cursor.insertText(updated)
        edit_cursor.endEditBlock()
        self.on_text_changed()

    def action_open_settings(self):
        """Open one window-modal editor while retaining the document selection."""
        record_action("settings_opened")
        if self._settings_dialog is not None:
            self._settings_dialog.raise_()
            self._settings_dialog.activateWindow()
            return
        from widgets.SettingsWidget import SettingsDialog
        dialog = SettingsDialog(self)
        self._settings_dialog = dialog
        self._settings_tab = dialog.settings
        dialog.finished.connect(self._settings_finished)
        dialog.open()
        self._sync_special_activity()

    def _settings_finished(self, _result):
        self._settings_dialog = None
        self._settings_tab = None
        self._sync_special_activity()

    def action_open_documentation(self):
        """Open the complete Kvelyra user guide in an interactive Markdown tab."""
        found = self._find_special_tab("documentation")
        if found:
            group, idx = found
            self._set_active_group(group)
            group.setCurrentIndex(idx)
            return

        from widgets.MarkdownViewerWidget import MarkdownViewerWidget
        doc_path = Path(self.app_manager.base_path) / "USER_GUIDE.md"
        content = ""
        if doc_path.is_file():
            try:
                content = doc_path.read_text(encoding="utf-8")
            except Exception:
                pass

        viewer = MarkdownViewerWidget(file_path=str(doc_path), content=content, parent=self)
        viewer.setProperty("pyscribeSpecial", "documentation")
        index = self.active_tab_widget.addTab(viewer, "📖 Руководство пользователя.md")
        self.active_tab_widget.setCurrentIndex(index)
        self.status_bar.showMessage("Руководство пользователя Kvelyra открыто")

    def show_keyboard_shortcuts(self):
        """Выполняет операцию show keyboard shortcuts.
        """
        KeyboardShortcutsDialog(self).exec()

    def action_about(self):
        """Показать диалог 'О программе'"""
        AboutDialog(self).exec()

    # Updates and Windows Explorer integration
    def action_check_updates(self):
        """«Справка → Проверить обновления…» (manual check, no throttle)."""
        self._open_update_dialog(auto=False)

    def action_shell_integration(self):
        """Register/unregister «Открыть в Kvelyra» and «Открыть с помощью»."""
        ShellIntegrationDialog(self).exec()

    def _maybe_check_updates(self):
        """Automatic daily check; skipped entirely when disabled in settings."""
        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return          # tests and headless runs must not touch the network
        try:
            from datetime import datetime, timedelta
            from utils.settings_manager import get_settings_manager
            manager = get_settings_manager()
            if not bool(manager.get_setting("update_auto_check", True)):
                return
            last = str(manager.get_setting("update_last_check", "") or "")
            if last:
                try:
                    previous = datetime.fromisoformat(last.replace("Z", "+00:00"))
                except ValueError:
                    previous = None
                if previous is not None:
                    now = datetime.now(previous.tzinfo) if previous.tzinfo else datetime.now()
                    if now - previous < timedelta(hours=20):
                        return
        except Exception:  # noqa: BLE001 - an update check must never break startup
            return
        self._open_update_dialog(auto=True)

    def _open_update_dialog(self, auto: bool = False):
        dialog = getattr(self, "_update_dialog", None)
        if dialog is not None:
            try:
                # Reuse the window and restart the check: never delete a dialog
                # while its QThread is still running.
                dialog.show()
                dialog.raise_()
                dialog.activateWindow()
                dialog._start_check()
                return
            except RuntimeError:
                self._update_dialog = None
        dialog = UpdateDialog(self, auto=auto)
        dialog.finished.connect(lambda *_: setattr(self, "_update_dialog", None))
        self._update_dialog = dialog
        if auto:
            # Stay hidden while checking: the dialog shows itself only when a
            # newer release exists, so a daily check never flashes a window.
            dialog.hide()
        else:
            dialog.exec()

    def action_change_capsule(self):
        """Выполняет операцию action change capsule.
        """
        ChangeCapsuleDialog(self, self).exec()

    def action_open_extensions(self):
        self.action_open_settings()
        self._settings_tab.open_extensions_page()

    def extension_enabled(self, key):
        return bool(get_settings_manager().get_setting(f"extension_{key}", True))

    def apply_builtin_extensions(self):
        activity = self.activity_bar
        enabled = {key: self.extension_enabled(key) for key in ("todo", "ai", "git", "intelligence")}
        self.top_bar.set_agent_enabled(enabled["ai"])
        if self.focus_deck.active() is not None and not enabled["ai"]:
            self.focus_deck.dismiss()
        self.agent_prompt.setVisible(enabled["ai"] and self.focus_deck.isHidden())
        self.top_bar.refresh_branch()
        center_tab = self._find_special_tab("projectCenter")
        if center_tab:
            center = center_tab[0].widget(center_tab[1])
            center.ai_button.setVisible(enabled["ai"])
            center.tasks_button.setVisible(enabled["todo"])
            center.git_button.setVisible(enabled["git"])
        for key, visible in enabled.items():
            button = activity.buttons.get(key)
            if button is not None:
                button.setVisible(visible)
        if activity.active_sidebar_key in enabled and not enabled[activity.active_sidebar_key]:
            activity.set_sidebar_active("explorer")
            self._handle_activity("explorer")

        if not enabled["ai"]:
            self.ai_panel._close_quick_result()
            self.ai_panel.clear_queue()
            self.ai_panel.stop_request()

        project = self.current_project
        root = project.root_path if project else None
        if not enabled["git"]:
            if self.git_panel.root_path:
                self.git_panel.set_root(None)
        elif root and not self.git_panel.root_path:
            self.git_panel.set_root(root)

        if not enabled["intelligence"]:
            self.close_special_tab("projectAnalysis")
            self.close_special_tab("projectAnalyzers")
            if self.intelligence_panel.engine is not None:
                self.intelligence_panel.set_project(None)
            for group in self.editor_groups():
                for index in range(group.count() - 1, -1, -1):
                    widget = group.widget(index)
                    if isinstance(widget, ProjectGraphEditorWidget):
                        group.removeTab(index)
                        widget.deleteLater()
        elif root and self.intelligence_panel.engine is None:
            self.intelligence_panel.set_project(root, getattr(project, "analyzers", None))

        if self.console_widget is not None:
            console = self.console_widget
            index = console.tab_widget.indexOf(console.task_manager)
            console.tab_widget.setTabVisible(index, self.extension_enabled("task_manager"))

    def action_set_shell(self):
        """Выполняет операцию action set shell.
        """
        self.action_open_settings()

    def action_preview_markdown(self):
        """Открыть rich-предпросмотр Markdown для текущего файла или содержимого редактора."""
        focused = QtWidgets.QApplication.focusWidget()
        if focused is not None and hasattr(focused, "write_signal_interrupt"):
            focused.paste()
            return
        editor = self.get_current_editor()
        if editor:
            file_path = getattr(editor, 'file_path', None)
            if file_path and Path(file_path).suffix.lower() in {'.md', '.markdown', '.html', '.htm'}:
                source = getattr(editor, "editor", editor)
                if not isinstance(source, (QtWidgets.QPlainTextEdit, QtWidgets.QTextEdit)):
                    source = None
                self.file_manager.open_markdown_file(str(file_path), source=source, toggle=True)
                return
            content = ""
            if hasattr(editor, "get_code"):
                content = editor.get_code()
            elif hasattr(editor, "toPlainText"):
                content = editor.toPlainText()
            elif hasattr(editor, "editor") and hasattr(editor.editor, "toPlainText"):
                content = editor.editor.toPlainText()
            if content:
                from widgets.MarkdownViewerWidget import MarkdownViewerWidget
                viewer = MarkdownViewerWidget(content=content, parent=self)
                source = getattr(editor, "editor", editor)
                if isinstance(source, (QtWidgets.QPlainTextEdit, QtWidgets.QTextEdit)):
                    viewer.bind_source(source)
                group, _index = self.find_tab_for_widget(editor)
                group = group if group is not None else self.active_tab_widget
                index = group.addTab(viewer, "Предпросмотр Markdown")
                group.setCurrentIndex(index)
                self._set_active_group(group)
                return
        self.status_bar.showMessage("Откройте Markdown или HTML для предпросмотра")

    def action_github_issues(self):
        """Выполняет операцию action github issues.
        """
        QtGui.QDesktopServices.openUrl(
            QtCore.QUrl("https://github.com/stand4r/Kvelyra/issues")
        )

    def action_send_log(self):
        from core.logging_config import log_directory
        from widgets.LogShareDialog import LogShareDialog

        LogShareDialog(log_directory(self.app_manager.base_path), self).exec()

    def action_exit(self):
        """Выполняет операцию action exit.
        """
        if getattr(self, 'tray_icon', None):
            self.tray_icon.hide()
        self.close()

    def action_run_project(self):
        """Выполняет операцию action run project.
        """
        self.workbench.run_project()

    # Профили запуска и отладки (.kvelyra/run.json)
    def run_profiles_root(self):
        """Корень проекта для run.json или ``None``, если проект не открыт."""
        project = getattr(self, "current_project", None)
        root = getattr(project, "root_path", None)
        if not root:
            return None
        return Path(str(root))

    def _selector_run_profiles(self):
        selector = getattr(self, "top_bar", None)
        return getattr(selector, "run_profile_selector", None) if selector is not None else None

    def load_run_profiles(self, *, create=False):
        """Прочитать профили запуска текущего проекта."""
        root = self.run_profiles_root()
        if root is None:
            return RunProfiles()
        if create:
            try:
                ensure_run_file(root, entry_point=self._detect_entry_point_name(root))
            except (OSError, RunProfileError):
                return RunProfiles()
        try:
            return load_profiles(root)
        except RunProfileError:
            return RunProfiles()

    def _detect_entry_point_name(self, root):
        """Имя файла точки входа проекта (для шаблона run.json)."""
        for candidate in self._ENTRY_CANDIDATES:
            if (Path(str(root)) / candidate).is_file():
                return candidate
        return ""

    def refresh_run_profiles(self, *, create=False):
        """Перечитать профили запуска текущего проекта."""
        root = self.run_profiles_root()
        profiles = self.load_run_profiles(create=create)
        selector = self._selector_run_profiles()
        setter = getattr(selector, "set_profiles", None)
        if callable(setter):
            active = profiles.active()
            prefix = f"Профили запуска: {run_file_path(root)}" if root is not None else ""
            setter(
                profiles.names(),
                active.name if active is not None else "",
                tooltip_prefix=prefix,
            )
        return profiles

    def active_run_profile(self):
        """Активный или последний использованный профиль запуска."""
        root = self.run_profiles_root()
        if root is None:
            return None
        profiles = self.load_run_profiles()
        selector = self._selector_run_profiles()
        name = selector.current_profile() if selector is not None else ""
        return profiles.active(name)

    def on_run_profile_changed(self, name):
        """Запомнить использованный профиль запуска."""
        root = self.run_profiles_root()
        if root is None or not name:
            return
        try:
            record_last_used(root, name)
        except (OSError, RunProfileError):
            pass

    def action_run_profile(self, debug=False):
        """Запустить (или отладить) выбранный профиль из .kvelyra/run.json."""
        profile = self.active_run_profile()
        if profile is None:
            if debug:
                self.action_debug_file()
            else:
                self.action_run_file()
            return False
        return self.run_profile(profile, debug=debug)

    def run_profile(self, profile, debug=False):
        """Выполнить профиль: pre-launch шаги, затем команда в терминале."""
        root = self.run_profiles_root()
        current_file = self._current_editor_path()
        try:
            command = profile.command_line(root, debug=debug, current_file=current_file)
        except RunProfileError as exc:
            CustomDialog(str(exc)).exec()
            return False
        working_dir = profile.working_directory(root)
        if not working_dir.is_dir():
            CustomDialog(f"Рабочая папка профиля не найдена: {working_dir}").exec()
            return False
        env = profile.environment(root, current_file=current_file)
        if not self._run_pre_launch_steps(profile, root, working_dir, env, current_file):
            return False
        if root is not None:
            self.on_run_profile_changed(profile.name)
        self.workbench.announce(
            f"{'Отладка' if debug else 'Запуск'} профиля «{profile.name}»: {command}"
        )
        self._launch_profile_command(command, working_dir, env)
        return True

    def _current_editor_path(self):
        """Путь файла, открытого в активном редакторе (может быть пустым)."""
        try:
            editor = self.get_current_editor()
        except Exception:
            return ""
        path = getattr(editor, "file_path", None)
        return str(path) if path else ""

    def _run_pre_launch_steps(self, profile, root, working_dir, env, current_file=""):
        """Выполнить pre-launch шаги профиля; ``False`` при первой ошибке."""
        steps = profile.pre_launch_commands(root, current_file=current_file)
        if not steps:
            return True
        process_env = dict(os.environ)
        process_env.update(env)
        for step in steps:
            self.workbench.announce(f"Профиль «{profile.name}»: шаг перед запуском — {step}")
            try:
                completed = run_hidden(
                    step,
                    shell=True,
                    cwd=str(working_dir),
                    env=process_env,
                    capture_output=True,
                    timeout=self.RUN_PRE_LAUNCH_TIMEOUT,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                CustomDialog(f"Шаг перед запуском не выполнен:\n{step}\n\n{exc}").exec()
                return False
            stdout = decode_console_output(completed.stdout or b"")
            stderr = decode_console_output(completed.stderr or b"")
            output = stdout + ("\n" if stdout and stderr and not stdout.endswith("\n") else "") + stderr
            if output:
                self._report_pre_launch_output(profile, step, output, completed.returncode)
            if completed.returncode != 0:
                CustomDialog(pre_launch_failure(profile, step, completed.returncode, output)).exec()
                return False
        return True

    def _report_pre_launch_output(self, profile, step, output, code=0):
        """Keep the complete output of both successful and failed launch steps."""
        console = getattr(self, "console_widget", None)
        terminal = console.get_terminal() if console is not None else None
        if terminal is not None and hasattr(terminal, "append_system_line"):
            terminal.append_system_line(output)
            return
        if code:
            return
        self.workbench.announce(
            f"Профиль «{profile.name}»: шаг выполнен — {step}"
        )

    def _launch_profile_command(self, command, working_dir, env):
        """Отправить команду профиля в интегрированный терминал."""
        self.run_in_terminal_command(command, str(working_dir), env=env)
        return True

    def action_edit_run_profiles(self):
        """Открыть редактор профилей запуска (.kvelyra/run.json)."""
        root = self.run_profiles_root()
        if root is None:
            CustomDialog("Сначала откройте проект.").exec()
            return None
        entry_point = self._detect_entry_point_name(root)
        try:
            path = ensure_run_file(root, entry_point=entry_point)
        except (OSError, RunProfileError) as exc:
            CustomDialog(f"Не удалось создать профили запуска:\n{exc}").exec()
            return None
        from widgets.RunProfilesEditor import RunProfilesEditor

        project_name = getattr(self.current_project, "name", "") if self.current_project else ""
        found = self._find_special_tab("projectRunProfiles")
        if found:
            group, index = found
            editor = group.widget(index)
            if isinstance(editor, RunProfilesEditor):
                editor.entry_point = entry_point or editor.entry_point
                editor.reload()
            self._set_active_group(group)
            group.setCurrentIndex(index)
        else:
            editor = RunProfilesEditor(
                root,
                project_name=project_name,
                entry_point=entry_point or "main.py",
                parent=self,
            )
            editor.profiles_saved.connect(self.refresh_run_profiles)
            editor.open_json_requested.connect(lambda: self.file_manager.open_file(str(path)))
            self._show_analysis_workspace_tab("projectRunProfiles", "Запуск", editor)
        self.refresh_run_profiles()
        return path

    def action_run_from_f5(self):
        """F5: профиль из run.json, иначе обычный запуск активного файла."""
        if self.active_run_profile() is not None:
            return self.action_run_profile()
        self.action_run_file()
        return True

    def action_debug_from_shortcut(self):
        """Shift+F5: отладка профиля, иначе отладка активного файла."""
        if self.active_run_profile() is not None:
            return self.action_run_profile(debug=True)
        self.action_debug_file()
        return True

    RUN_PRE_LAUNCH_TIMEOUT = 600

    def _stage_database_sql(self, source, source_path):
        if not self.database_manager.open_sql(source, source_path):
            CustomDialog("Откройте файл базы или положите рядом с SQL файл .dbconn с тем же именем.").exec()

    def action_run_file(self):
        """Выполняет операцию action run file.
        """
        current_editor = self.get_current_editor()
        if not current_editor:
            CustomDialog("Нет активного редактора").exec()
            return
        file_path = getattr(current_editor, 'file_path', None)
        if file_path:
            self.workbench.run_file(str(file_path))

    def action_run_selected_snippet(self):
        """Выполняет операцию action run selected snippet.
        """
        editor = self.get_current_editor()
        if not editor:
            CustomDialog("Нет активного редактора").exec()
            return
        ed = getattr(editor, 'editor', editor)
        if hasattr(ed, 'run_selected_code'):
            ed.run_selected_code()

    def action_debug_file(self):
        """Выполняет операцию action debug file.
        """
        current_editor = self.get_current_editor()
        if current_editor and getattr(current_editor, 'file_path', None):
            self.run_target(str(current_editor.file_path), True)
        else:
            CustomDialog("Нет активного исходного файла для отладки").exec()

    def _ensure_python_debugger(self):
        if self._python_debugger is None:
            from widgets.PythonDebugger import PythonDebugger

            self._python_debugger = PythonDebugger(self)
            self._python_debugger.position_changed.connect(self._show_debug_position)
            self._python_debugger.start_requested.connect(self.action_debug_file)
            dock = QtWidgets.QDockWidget("Отладка Python", self)
            dock.setWidget(self._python_debugger)
            self.addDockWidget(QtCore.Qt.DockWidgetArea.BottomDockWidgetArea, dock)
            self._python_debug_dock = dock
        self._python_debug_dock.show()
        return self._python_debugger

    def action_toggle_breakpoint(self):
        editor = self.get_current_editor()
        path = getattr(editor, "file_path", None) if editor else None
        if not path or Path(path).suffix.lower() not in {".py", ".pyw"}:
            self.status_bar.showMessage("Точки останова поддерживаются для Python.", 4000)
            return
        line = editor.editor.textCursor().blockNumber() + 1
        enabled = self._ensure_python_debugger().toggle_breakpoint(str(path), line)
        self.status_bar.showMessage(
            f"Точка останова {'добавлена' if enabled else 'удалена'}: {Path(path).name}:{line}", 4000
        )

    def start_python_debugger(self, path: str, working_dir: str, toolchains: dict, arguments: str = ""):
        import shlex
        from utils.toolchain_detector import python_interpreter, resolve_toolchain

        interpreter = python_interpreter(resolve_toolchain("python", None, toolchains))
        parsed_arguments = shlex.split(arguments or "", posix=os.name != "nt")
        if os.name == "nt":
            parsed_arguments = [
                value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value
                for value in parsed_arguments
            ]
        self._ensure_python_debugger().start(
            str(path), interpreter, str(working_dir), parsed_arguments
        )

    def _show_debug_position(self, path: str, line: int):
        if Path(path).is_file():
            self.open_analysis_location(path, line)
        self.status_bar.showMessage(f"Отладка: {Path(path).name}:{line}")
    def run_target(self, file_path, debug=False):
        self.code_runner.run_target(file_path, debug=debug)

    _ENTRY_CANDIDATES = (
        'main.py', 'app.py', 'run.py', '__main__.py', 'manage.py',
        'index.js', 'main.js', 'server.js', 'index.ts', 'main.ts',
        'main.go', 'main.rs',
    )

    def run_project_target(self, debug=False):
        """Запустить проект: явная команда запуска, точка входа или активный файл."""
        if not self.current_project:
            CustomDialog("Сначала откройте проект.").exec()
            return
        root = Path(str(self.current_project.root_path))
        if not root.is_dir():
            CustomDialog(f"Папка проекта не найдена:\n{root}").exec()
            return
        directories = (root, root / "src", root / "app", root / "package", root / "backend")
        candidates = (directory / name for directory in directories for name in self._ENTRY_CANDIDATES)
        entry = next((candidate for candidate in candidates if candidate.is_file()), None)
        if entry is not None:
            self.workbench.announce(f"Точка входа в проект: {entry.name}")
            self.run_target(str(entry), debug)
            return
        # Prefer the current editor if it belongs to this workspace.
        editor = self.get_current_editor()
        path = getattr(editor, "file_path", None)
        if is_runnable_file(path):
            source = Path(path).resolve()
            if source.is_file() and source.is_relative_to(root.resolve()):
                self.run_target(str(source), debug)
                return
        CustomDialog("Точка входа в проект не найдена. Откройте файл, который хотите запустить.").exec()

    def run_and_analyze(self, file_path):
        """Kvelyra-specific workflow: execute a target, then refresh the structural model."""
        self.run_target(file_path, False)
        if self.current_project and self.extension_enabled("intelligence"):
            self.activity_bar.set_activity("intelligence")
            QtCore.QTimer.singleShot(1200, self.intelligence_panel.refresh)

    def run_tests(self, *, python=None):
        """Open the Python test results tab or run the existing npm target."""
        if not self.current_project:
            self.project_handler.show_no_project_message()
            return
        root = Path(self.current_project.root_path)
        if (root / 'pytest.ini').exists() or (root / 'pyproject.toml').exists() or (root / 'tests').exists():
            from utils.toolchain_detector import python_interpreter, resolve_toolchain
            from widgets.TestResultsPanel import TestResultsPanel

            tools = get_settings_manager().get_setting("toolchains", {}) or {}
            try:
                executable = python or python_interpreter(resolve_toolchain("python", None, tools))
            except RuntimeError as exc:
                CustomDialog(str(exc)).exec()
                return
            location = self._find_special_tab("testResults")
            if location:
                group, index = location
                panel = group.widget(index)
                panel.executable = executable
                panel.root = root.resolve()
            else:
                group = self.active_tab_widget
                panel = TestResultsPanel(root, executable, self.open_analysis_location, group)
                index = group.addTab(panel, "Тесты")
            panel.current_file = lambda: getattr(self.get_current_editor(), "file_path", None)
            self._set_active_group(group)
            group.setCurrentIndex(index)
            panel.start()
            return panel
        elif (root / 'package.json').exists():
            self.workbench.announce(f"Тесты: npm test · cwd={root}")
            self.run_in_terminal('npm', 'test', root)
        else:
            CustomDialog("Конфигурация тестов не обнаружена.").exec()

    def action_project_manager(self):
        """Выполняет операцию action project manager.
        """
        self.action_open_project()

    def action_project_settings(self):
        """Выполняет операцию action project settings.
        """
        if not self.current_project:
            self.project_handler.show_no_project_message()
            return

        try:
            dialog = ProjectConfigDialog(self.current_project, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                config = dialog.get_config()
                from widgets.ProjectManager import project_manager
                project_manager.update_project_config(config)
                self.current_project = config
                self.status_bar.showMessage("Параметры проекта обновлены")
                self.project_indicator.setText(self.current_project.name)
                self.update_window_title()
        except Exception as e:
            CustomDialog(f"Ошибка открытия параметров проекта: {str(e)}").exec()

    def action_close_project(self):
        """Выполняет операцию action close project.
        """
        if not self.current_project:
            self.project_handler.show_no_project_message()
            return

        project_name = self.current_project.name

        reply = QMessageBox.question(
            self, "Закрыть проект",
            f"Закрыть проект '{project_name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply == QMessageBox.StandardButton.Yes:
            if not self.close_all_editor_tabs():
                return
            from widgets.ProjectManager import project_manager

            ai_panel = getattr(self, "ai_panel", None)
            if ai_panel is not None:
                ai_panel.save_chat_session()
            project_manager.close_project()
            self.current_project = None
            self.workspace_path = None
            self.file_explorer.set_root_path(QtCore.QDir.rootPath())
            self.file_explorer.set_workspace_root(None)
            self._set_explorer_location_title("")
            get_settings_manager().set_setting("last_workspace", "")
            self.refresh_editor_run_controls()
            self._project_session_restoring = False
            self.console_widget.get_terminal().switch_session(None)
            self.workspace_index.set_root(None)
            if getattr(self, "_index_timer", None):
                self._index_timer.stop()
            self.search_panel.set_root(None)
            self.database_manager.set_project(None)
            self.intelligence_panel.set_project(None)
            if hasattr(self, "todo_panel") and self.todo_panel:
                self.todo_panel.set_project(None)
            if getattr(self, "scenario_panel", None) is not None:
                self.scenario_panel.set_project(None)
            self.extension_manager.set_project_root(None)
            try:
                from core.code_analysis.service import UnifiedCodeAnalysisService
                UnifiedCodeAnalysisService.get_instance().set_project_root(None)
            except Exception:
                pass
            self.refresh_extensions_panel()
            self.git_panel.set_root(None)
            self.top_bar.set_project("")
            self.setWindowTitle("Kvelyra")
            self.project_indicator.setVisible(False)
            self.status_bar.showMessage(f"Проект закрыт: {project_name}")
            self._update_project_menu()
            # No project → the agent falls back to "без контекста".
            if ai_panel is not None:
                try:
                    ai_panel.close_project_context()
                except Exception:
                    logger.exception("Не удалось сбросить контекст ИИ-агента")
            self.show_welcome_screen()

    def _configure_editor_instance(self, editor, s):
        """Выполняет операцию  configure editor instance.

        Args:
            editor: Параметр editor.
            s: Параметр s.
        """
        ed = getattr(editor, 'editor', None)
        if not ed:
            return
        from app.styling import DEFAULT_EDITOR_FONT, DEFAULT_EDITOR_FONT_SIZE
        from app.ui_scale import scale_px
        family = str(s.get("editor_font", DEFAULT_EDITOR_FONT))
        point_size = scale_px(int(s.get("editor_font_size", DEFAULT_EDITOR_FONT_SIZE)))
        if hasattr(ed, "apply_editor_font"):
            ed.apply_editor_font(family, point_size)
        else:
            font = ed.font()
            font.setFamily(family)
            font.setPointSize(point_size)
            ed.setFont(font)
        if hasattr(ed, 'setLineWrapMode'):
            wrap = QtWidgets.QPlainTextEdit.LineWrapMode.WidgetWidth if s.get('word_wrap', False) else QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap
            ed.setLineWrapMode(wrap)
        if hasattr(ed, 'set_line_numbers_visible'):
            ed.set_line_numbers_visible(bool(s.get('show_line_numbers', True)))
        if hasattr(ed, 'set_syntax_highlighting_enabled'):
            ed.set_syntax_highlighting_enabled(bool(s.get('syntax_highlighting', True)))
        if hasattr(ed, 'document') and ed.document():
            ed.document().modificationChanged.connect(
                lambda mod, w=editor: self.on_editor_modification_changed(w, mod)
            )
        if hasattr(ed, 'textChanged'):
            ed.textChanged.connect(self.on_text_changed)

    def create_editor_tab(self, content: str, file_path: str, *, snapshot=..., text_format=None,
                          activate=True):
        """Создает и инициализирует новый экземпляр editor tab.

        Args:
            content (str): Полезная нагрузка или входные данные для обработки.
            file_path (str): Путь к целевому файлу или директории в файловой системе.
        """
        try:
            sm = get_settings_manager()
            s = sm.get_all_settings()
            suffix = Path(file_path).suffix.lower().lstrip(".") or "txt"
            editor = ModernCodeEditor(
                parent=self.active_tab_widget,
                language=suffix,
                settings=s,
                workspace_index=self.workspace_index,
                extension_manager=self.extension_manager
            )
            large_file = len(content) >= 4_000_000
            if large_file:
                editor.file_path = Path(file_path)
            else:
                editor.set_code(content)
                editor.set_file_path(file_path, snapshot=snapshot, text_format=text_format)
            self._configure_editor_instance(editor, s)
            if hasattr(self, '_current_status_message') and self._current_status_message:
                if getattr(self, '_is_busy', False):
                    editor.start_busy_indicator(self._current_status_message)
                else:
                    editor.stop_busy_indicator(self._current_status_message)

            tab_name = Path(file_path).name
            tab_index = self.active_tab_widget.addTab(editor, tab_name)
            if activate:
                self.active_tab_widget.setCurrentIndex(tab_index)
            self.save_current_session()
            if large_file:
                editor.load_large_file(content, file_path, snapshot=snapshot,
                                       text_format=text_format)
        except Exception as e:
            CustomDialog(f"Ошибка создания вкладки редактора: {str(e)}").exec()

    def close_tab(self, index: int):
        """Закрывает и освобождает системные ресурсы tab.

        Args:
            index (int): Смещение или индекс начального элемента для выборки.
        """
        record_action("tab_close_requested")
        if index < 0 or index >= self.active_tab_widget.count():
            return

        editor = self.active_tab_widget.widget(index)
        if editor and self._confirm_tab_close(index, editor):
            self._remove_editor_tab(index, editor)

    def _confirm_tab_close(self, index, editor):
        if editor.property("pyscribeSpecial") == "database" and not editor.confirm_close():
            return False
        if not self.has_unsaved_changes(index):
            return True
        reply = self.ask_save_before_close()
        if reply == QMessageBox.StandardButton.Yes:
            save = getattr(editor, "save_file", None)
            if not callable(save) or not save():
                self.status_bar.showMessage(getattr(editor, "last_save_error", "") or "Не удалось сохранить вкладку")
                return False
        return reply != QMessageBox.StandardButton.Cancel

    def _remove_editor_tab(self, index, editor):
        if editor.property("pyscribeSpecial") == "testResults":
            editor.shutdown()
        if editor.property("pyscribeSpecial") == "agentTeam":
            editor.stop()
            self.ai_panel.hide()
            self.ai_panel.setParent(self.side_panel)
        if hasattr(editor, 'file_path') and editor.file_path:
            file_path = str(getattr(editor, 'file_path'))
            if file_path in self.app_manager.session_files:
                self.app_manager.session_files.remove(file_path)
            if isinstance(editor, ModernCodeEditor):
                from core.code_analysis.service import UnifiedCodeAnalysisService
                UnifiedCodeAnalysisService.get_instance().on_document_closed(file_path)

        if editor is getattr(self, "_settings_tab", None) or editor.property("pyscribeSpecial") == "settings":
            self._settings_tab = None
        if editor is getattr(self, "_welcome_tab", None) or editor.property("pyscribeSpecial") == "welcome":
            self._welcome_tab = None

        self.active_tab_widget.removeTab(index)
        if editor.property("pyscribeSpecial") == "projectAnalysis":
            editor.hide()
            editor.setParent(self)
        else:
            editor.deleteLater()
        self.recalculate_unsaved_count()
        if not getattr(self, "_suspend_session_save", False):
            self._collapse_empty_editor_group()
        self.save_current_session()
        self._sync_special_activity()

        if (self.active_tab_widget.count() == 0 and self.split_tab_widget is None
                and not getattr(self, "_suspend_session_save", False)):
            self.show_home_screen()

    def has_unsaved_changes(self, index: int) -> bool:
        """Проверяет наличие unsaved changes.

        Args:
            index (int): Смещение или индекс начального элемента для выборки.

        Returns:
            bool: True, если проверка пройдена успешно; иначе False.
        """
        if index < 0 or index >= self.active_tab_widget.count():
            return False
        w = self.active_tab_widget.widget(index)
        if getattr(w, "is_office_tab", False):
            return w.is_modified()
        if self.is_special_widget(w):
            return False
        if hasattr(w, "is_modified"):
            return w.is_modified()
        if hasattr(w, "editor") and hasattr(w.editor, "document"):
            return w.editor.document().isModified()
        return "*" in self.active_tab_widget.tabText(index)

    def ask_save_before_close(self) -> int:
        """Выполняет операцию ask save before close.

        Returns:
            int: Результат выполнения операции или результирующий объект.
        """
        return QMessageBox.question(
            self,
            "Несохранённые изменения",
            "Сохранить изменения перед закрытием?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes
        )

    def update_analysis_panels(self, *, content=None):
        """Refresh problems for the active editor file."""
        if not getattr(self, "console_widget", None):
            return
        editor = self.get_current_editor()
        file_path = getattr(editor, "file_path", None) if editor else None
        engine = getattr(self.intelligence_panel, "engine", None)
        if file_path and engine:
            if content is None and hasattr(editor, "get_code"):
                content = editor.get_code()
            self.console_widget.set_file_context(str(file_path), engine=engine, content=content, background=True)
        elif file_path:
            self.console_widget.set_file_context(str(file_path))
        else:
            self.console_widget.set_file_context(None)

    def _resolve_intelligence_root(self, engine) -> str:
        """Выполняет операцию  resolve intelligence root.

        Args:
            engine: Параметр engine.

        Returns:
            str: Результат выполнения операции или результирующий объект.
        """
        if engine and getattr(engine, 'root', None):
            return engine.root
        if getattr(self, 'current_project', None) and getattr(self.current_project, 'root_path', None):
            return self.current_project.root_path
        editor = self.get_current_editor()
        fp = getattr(editor, 'file_path', None) if editor else None
        if fp and Path(fp).exists():
            return str(Path(fp).parent)
        return os.getcwd()

    @staticmethod
    def _analysis_ready(engine) -> bool:
        """True when *engine* holds a *completed* analysis.

        A fresh engine exposes an empty placeholder analysis, so only a real run
        (it records its duration and the files it saw) counts as finished.
        """
        analysis = getattr(engine, 'analysis', None)
        if analysis is None:
            return False
        if getattr(analysis, 'duration_ms', 0):
            return True
        return bool(getattr(analysis, 'files', None))

    @staticmethod
    def _analysis_disabled(engine) -> bool:
        """True when the project is configured without any analyzer."""
        try:
            return not set(getattr(engine, 'enabled_analyzers', ()) or ())
        except TypeError:
            return False

    def _ensure_engine_analysis(self, engine, root: str):
        """Make sure an analysis is *running* for the project — never run it inline.

        Analysing a project synchronously took seconds and blocked the GUI
        thread, which froze every animation in the window (Qt drives them all
        from that same event loop). The dashboard already runs the analysis on a
        worker thread; here we only kick it off. Callers that need the result
        should check :meth:`_analysis_ready` and schedule themselves with
        :meth:`_defer_until_analysis`.

        Args:
            engine: Engine of the analysis panel (may be ``None``).
            root (str): Project root the analysis should belong to.

        Returns:
            The engine that is (or will be) analysed.
        """
        if not root or self._analysis_ready(engine):
            return engine
        if getattr(self, '_analysis_failed', False):
            # Do not restart a failing analysis in a loop.
            return engine
        panel = getattr(self, 'intelligence_panel', None)
        if panel is None:
            return engine
        panel_root = getattr(getattr(panel, 'engine', None), 'root', None)
        try:
            same_project = bool(panel_root) and str(panel_root) == str(root)
        except (TypeError, ValueError):
            same_project = False
        if same_project:
            panel.refresh()          # starts the worker thread if it is idle
        else:
            panel.set_project(root)  # new engine, analysis starts in the worker
        return getattr(panel, 'engine', None) or engine

    def _defer_until_analysis(self, action):
        """Queue *action* to run once Project Intelligence finishes analysing."""
        if action is None:
            return
        if getattr(self, '_analysis_failed', False):
            self.status_bar.showMessage(
                "Анализ проекта не удался — действие отменено", 5000)
            return
        pending = getattr(self, '_analysis_pending_actions', None)
        if pending is None:
            pending = []
            self._analysis_pending_actions = pending
        if len(pending) < 8:
            pending.append(action)

    def _drain_analysis_actions(self):
        """Run everything that was waiting for the analysis to finish."""
        pending = getattr(self, '_analysis_pending_actions', None) or []
        self._analysis_pending_actions = []
        for action in pending:
            try:
                action()
            except Exception:
                logger.exception("Не удалось выполнить отложенное действие анализа")

    def _find_graph_in_group(self, group):
        """Выполняет поиск и возвращает graph in group.

        Args:
            group: Параметр group.

        Returns:
            Результат выполнения операции или результирующий объект.
        """
        for i in range(group.count()):
            w = group.widget(i)
            if isinstance(w, ProjectGraphEditorWidget):
                return i, w
        return None

    def _find_graph_widget(self):
        """Выполняет поиск и возвращает graph widget.

        Returns:
            Результат выполнения операции или результирующий объект.
        """
        for group in self.editor_groups():
            res = self._find_graph_in_group(group)
            if res is not None:
                i, w = res
                return group, i, w
        return None

    def _refresh_graph_widget(self, found, engine, mode: str, title: str):
        """Выполняет операцию  refresh graph widget.

        Args:
            found: Параметр found.
            engine: Параметр engine.
            mode (str): Параметр mode.
            title (str): Параметр title.
        """
        group, idx, w = found
        group.setCurrentIndex(idx)
        if engine:
            w.engine = engine
            w.analysis = getattr(engine, 'analysis', None)
        w.set_mode(mode)
        w.refresh()
        self.status_bar.showMessage(f"Граф проекта '{title}' обновлён")

    def open_graph_editor(self, engine=None, mode='modules'):
        """Open architecture graph in an editor tab (or focus and refresh if already open)."""
        if not self.extension_enabled("intelligence"):
            return
        try:
            if engine is None:
                engine = getattr(self.intelligence_panel, 'engine', None)
            root = self._resolve_intelligence_root(engine)
            engine = self._ensure_engine_analysis(engine, root)
            if not self._analysis_ready(engine) and not self._analysis_disabled(engine):
                # The analysis is running on the worker thread; waiting for it
                # here would freeze the whole window, so finish the job later.
                self._defer_until_analysis(lambda: self.open_graph_editor(None, mode))
                self.status_bar.showMessage(
                    "Анализ проекта выполняется — граф откроется после него", 5000)
                return
            title = Path(root).name if root else 'Проект'

            found = self._find_graph_widget()
            if found:
                self._refresh_graph_widget(found, engine, mode, title)
                return

            graph = ProjectGraphEditorWidget(engine, mode, None)
            graph.open_file_requested.connect(self.open_analysis_location)
            index = self.active_tab_widget.addTab(graph, f"Граф: {title}")
            self.active_tab_widget.setCurrentIndex(index)
            self.status_bar.showMessage(f"Открыт архитектурный граф проекта: {title}")
        except Exception as exc:
            CustomDialog(f"Ошибка открытия графа проекта: {exc}").exec()

    def _save_and_open_passport(self, guide_md: str, root: str) -> bool:
        """Сохраняет состояние в постоянное хранилище and open passport.

        Args:
            guide_md (str): Параметр guide md.
            root (str): Параметр root.

        Returns:
            bool: Результат выполнения операции или результирующий объект.
        """
        if not root or not Path(root).exists():
            return False
        guide_path = Path(root) / 'PROJECT_REPORT.md'
        try:
            guide_path.write_text(guide_md, encoding='utf-8')
            self.file_manager.open_markdown_file(str(guide_path))
            self.status_bar.showMessage(f"Архитектурный паспорт сформирован: {guide_path.name}")
            return True
        except Exception:
            return False

    def open_defense_guide(self):
        """Generate and open the Architecture Passport in an editor tab."""
        try:
            from services.code_intelligence_service import CodeIntelligenceService
            engine = getattr(self.intelligence_panel, 'engine', None)
            root = self._resolve_intelligence_root(engine)
            engine = self._ensure_engine_analysis(engine, root)
            if not self._analysis_ready(engine) and not self._analysis_disabled(engine):
                self._defer_until_analysis(self.open_defense_guide)
                self.status_bar.showMessage(
                    "Анализ проекта выполняется — паспорт сформируется после него", 5000)
                return

            analysis = getattr(engine, 'analysis', None)
            project_title = Path(root).name if root else 'Проект'
            guide_md = CodeIntelligenceService.generate_architecture_passport(analysis, project_title, root or '.')

            if self._save_and_open_passport(guide_md, root):
                return

            from widgets.MarkdownViewerWidget import MarkdownViewerWidget
            viewer = MarkdownViewerWidget(content=guide_md, parent=self)
            curr_idx = self.active_tab_widget.addTab(viewer, "Паспорт проекта.md")
            self.active_tab_widget.setCurrentIndex(curr_idx)
            self.status_bar.showMessage("Архитектурный паспорт проекта успешно сформирован")
        except Exception as exc:
            CustomDialog(f"Ошибка формирования паспорта проекта: {exc}").exec()

    def _apply_analysis_to_editor(self, editor, analysis):
        """Применяет настройки или изменения analysis to editor.

        Args:
            editor: Параметр editor.
            analysis: Параметр analysis.
        """
        if hasattr(editor, "set_completion_context"):
            editor.set_completion_context(self.workspace_index, self.extension_manager)
        if isinstance(editor, ProjectGraphEditorWidget) and getattr(self.intelligence_panel, "engine", None):
            editor.engine = self.intelligence_panel.engine
            editor.analysis = analysis
            editor.refresh()

    def _propagate_analysis_to_editors(self, analysis):
        """Выполняет операцию  propagate analysis to editors.

        Args:
            analysis: Параметр analysis.
        """
        for group in self.editor_groups():
            for i in range(group.count()):
                self._apply_analysis_to_editor(group.widget(i), analysis)

    def on_project_analysis_ready(self, analysis):
        """Use Project Intelligence's canonical tree as the completion source."""
        self._analysis_failed = False
        try:
            self.workspace_index.apply_analysis(analysis)
            self._propagate_analysis_to_editors(analysis)
            self.update_analysis_panels()
            self.stop_busy_indicator(f"✓ Анализ завершён")
        except Exception:
            logger.exception("Ошибка анализа")
        finally:
            # Graph/passport actions wait for exactly this moment instead of
            # running the analysis inline (which froze the workbench).
            self._drain_analysis_actions()

    def on_project_analysis_failed(self, message=""):
        """The analysis failed: queued actions must not wait forever."""
        self._analysis_failed = True
        self._analysis_pending_actions = []
        logger.warning("Анализ проекта не удался: %s", message)

    def _scroll_editor_to_line(self, text_editor, line_number: int):
        """Выполняет операцию  scroll editor to line.

        Args:
            text_editor: Параметр text editor.
            line_number (int): Параметр line number.
        """
        cursor = text_editor.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.Start)
        for _ in range(max(0, int(line_number) - 1)):
            if not cursor.movePosition(QtGui.QTextCursor.MoveOperation.Down):
                break
        text_editor.setTextCursor(cursor)
        text_editor.centerCursor()
        text_editor.setFocus()

    def _project_root_path(self) -> Path | None:
        project = getattr(self, "current_project", None)
        root = getattr(project, "root_path", None) if project is not None else None
        if not root:
            return None
        return Path(str(root)).resolve()

    def _relative_project_path(self, file_path: str | Path) -> str:
        root = self._project_root_path()
        path = Path(file_path).resolve()
        if root is None:
            return str(path).replace("\\", "/")
        try:
            return str(path.relative_to(root)).replace("\\", "/")
        except ValueError:
            return str(path).replace("\\", "/")

    def capture_task_anchor(self) -> TaskAnchor | None:
        """Bind a new task to the active editor tab: объект кода, строка, документ или ресурс."""
        root = self._project_root_path()
        if root is None:
            return None
        from widgets.DocumentViewerWidget import DocumentViewerWidget
        from widgets.ImageViewerWidget import ImageViewerWidget
        from widgets.VectorImageViewerWidget import VectorImageViewerWidget

        group = self.active_tab_widget or self.tab_widget
        if group is None or group.count() == 0:
            return None
        widget = group.currentWidget()
        if isinstance(widget, DocumentViewerWidget):
            page = 1
            if hasattr(widget, "canvas") and widget.canvas.page_count > 0:
                pitch = widget.canvas._page_pitch()
                bar = widget.canvas.verticalScrollBar()
                page = min(widget.canvas.page_count, int(bar.value() / pitch) + 1)
            return TaskAnchor.for_document(self._relative_project_path(widget.file_path), page)
        if isinstance(widget, (VectorImageViewerWidget, ImageViewerWidget)):
            path = getattr(widget, "file_path", "") or ""
            if path:
                return TaskAnchor.for_asset(self._relative_project_path(path))
        editor = self.get_current_editor()
        file_path = getattr(editor, "file_path", None) if editor else None
        if not file_path:
            return None
        line, column = 1, 0
        code = ""
        if editor is not None and hasattr(editor, "editor"):
            cursor = editor.editor.textCursor()
            line = cursor.blockNumber() + 1
            column = cursor.positionInBlock()
            try:
                code = editor.editor.toPlainText()
            except Exception:
                code = ""
        rel_path = self._relative_project_path(file_path)
        symbol_anchor = self._symbol_anchor_at(rel_path, file_path, line, code)
        if symbol_anchor is not None:
            return symbol_anchor
        return TaskAnchor.for_code(rel_path, line, column)

    def _symbol_anchor_at(self, rel_path: str, abs_path: str | Path, line: int,
                          code: str = "") -> TaskAnchor | None:
        """Привязка к объекту кода под курсором (класс, функция, метод).

        Номер строки сохраняется как подсказка, но восстанавливается по имени
        объекта: задача не «слетает», если код выше сдвинулся.
        """
        from core.workspace_index import definitions_in_source, symbol_at_line

        if not rel_path:
            return None
        if not code:
            try:
                code = Path(abs_path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                return None
        try:
            definitions = definitions_in_source(Path(abs_path), code)
        except Exception:
            return None
        symbol = symbol_at_line(definitions, max(1, int(line or 1)))
        if symbol is None:
            return None
        return TaskAnchor.for_symbol(rel_path, symbol.qualified_name,
                                     symbol.line, symbol.kind)

    def _focus_document_viewer(self, abs_path: str, page: int = 1) -> bool:
        from widgets.DocumentViewerWidget import DocumentViewerWidget

        target = str(Path(abs_path).resolve())
        for group in self.editor_groups():
            for index in range(group.count()):
                widget = group.widget(index)
                if not isinstance(widget, DocumentViewerWidget):
                    continue
                if str(Path(widget.file_path).resolve()) != target:
                    continue
                group.setCurrentIndex(index)
                if page > 1:
                    widget.go_to_page(page)
                return True
        return False

    def open_task_anchor(self, anchor: TaskAnchor, project_root=None) -> None:
        """Open the project location stored on a task anchor."""
        if not isinstance(anchor, TaskAnchor) or not anchor.has_target():
            return
        root = Path(project_root).resolve() if project_root else self._project_root_path()
        kind = anchor.kind or "code"
        if kind == "symbol":
            # Объект мог переехать: подтягиваем привязку по имени перед переходом.
            _state, anchor = refresh_anchor(root, anchor)
        abs_path = resolve_anchor_path(root, anchor)
        if not abs_path:
            return
        if kind == "document":
            self.file_manager.open_document_file(abs_path)
            if anchor.page > 1:
                self._focus_document_viewer(abs_path, anchor.page)
            return
        if kind == "asset":
            self.file_manager.open_file(abs_path)
            return
        self.open_analysis_location(abs_path, max(1, anchor.line or 1))

    def open_analysis_location(self, file_path, line_number=1):
        """Open a location reported by Project Intelligence and focus its line."""
        self.file_manager.open_file(file_path)
        editor = self.get_current_editor()
        if editor and hasattr(editor, "editor"):
            self._scroll_editor_to_line(editor.editor, line_number)

    def action_analyze_current_impact(self):
        """Выполняет операцию action analyze current impact.
        """
        if not self.extension_enabled("intelligence"):
            return
        if not self.current_project:
            CustomDialog("Сначала откройте проект.").exec()
            return
        editor = self.get_current_editor()
        path = getattr(editor, "file_path", None) if editor else None
        self.show_project_analysis()
        if path:
            self.intelligence_panel.set_impact_file(path)

    def action_adversary_test(self):
        """«Адвокат дьявола»: испытать текущий файл граничными входами."""
        if not self.extension_enabled("intelligence"):
            return
        editor = self.get_current_editor()
        path = getattr(editor, "file_path", None) if editor else None
        if not path:
            CustomDialog("Сначала откройте файл Python, который нужно испытать.").exec()
            return
        self.activity_bar.set_activity("intelligence")
        self.intelligence_panel.set_adversary_file(path)
        self.intelligence_panel._run_adversary()

    def open_search_match(self, file_path, line_number):
        """Открывает ресурс или дескриптор search match.

        Args:
            file_path: Путь к целевому файлу или директории в файловой системе.
            line_number: Параметр line number.
        """
        self.file_manager.open_file(file_path)
        editor = self.get_current_editor()
        if editor and hasattr(editor, "editor"):
            self._scroll_editor_to_line(editor.editor, line_number)

    def open_file_from_explorer(self, index):
        """Открывает ресурс или дескриптор file from explorer.

        Args:
            index: Смещение или индекс начального элемента для выборки.
        """
        if not self.file_explorer.model.isDir(index):
            file_path = self.file_explorer.model.filePath(index)
            self.file_manager.open_file(file_path)

    def _sync_special_activity(self):
        """Синхронизирует состояние между компонентами special activity.
        """
        settings_open = self._settings_dialog is not None or any(
            group.currentWidget() is not None and (
                group.currentWidget().property("pyscribeSpecial") == "settings"
                or (getattr(self, "_settings_tab", None) is not None and group.currentWidget() is self._settings_tab)
            )
            for group in self.editor_groups()
        )
        if not settings_open and getattr(self, "_settings_tab", None) is not None:
            still_exists = any(
                any(group.widget(i) is self._settings_tab for i in range(group.count()))
                for group in self.editor_groups()
            )
            if not still_exists:
                self._settings_tab = None
        if hasattr(self, "activity_bar"):
            self.activity_bar.sync_special_state(
                terminal_visible=self.terminal_visible,
                settings_open=settings_open,
                analysis_open=any(group.currentWidget() is not None and
                                  group.currentWidget().property("pyscribeSpecial") in {"projectAnalysis", "projectAnalyzers"}
                                  for group in self.editor_groups()),
            )

    def _remove_special_tab_from_group(self, group, kind: str):
        """Удаляет из коллекции special tab from group.

        Args:
            group: Параметр group.
            kind (str): Параметр kind.
        """
        for i in range(group.count() - 1, -1, -1):
            widget = group.widget(i)
            if widget.property("pyscribeSpecial") == kind:
                group.removeTab(i)
                if kind == "projectAnalysis":
                    widget.hide()
                    widget.setParent(self)
                elif kind in {"projectAnalyzers", "projectRunProfiles"}:
                    widget.deleteLater()

    def close_special_tab(self, kind: str):
        """Закрывает и освобождает системные ресурсы special tab.

        Args:
            kind (str): Параметр kind.
        """
        for group in self.editor_groups():
            self._remove_special_tab_from_group(group, kind)
        if kind == "welcome":
            self._welcome_tab = None
        elif kind == "settings":
            if self._settings_dialog is not None:
                self._settings_dialog.reject()
            self._settings_tab = None
        self._sync_special_activity()

    def show_welcome_screen(self):
        """Выполняет операцию show welcome screen.
        """
        if self.current_project is not None:
            self.show_project_center()
            return
        if self.get_open_file_paths():
            return
        found = self._find_special_tab("welcome")
        if found:
            group, idx = found
            self._set_active_group(group)
            group.setCurrentIndex(idx)
            widget = group.widget(idx)
            widget.set_recent_files(self.app_manager.recent_files)
            if hasattr(widget, 'refresh_recent_projects'):
                widget.refresh_recent_projects()
            return
        welcome_widget = Ui_Welcome(
            self.central_widget, self.app_manager.settings, self.app_manager.recent_files
        )
        welcome_widget.setProperty("pyscribeSpecial", "welcome")
        welcome_widget.new_file_card.clicked.connect(self.action_new_file)
        welcome_widget.open_file_card.clicked.connect(self.action_open_file)
        welcome_widget.open_project_card.clicked.connect(self.project_handler.open_project)
        welcome_widget.recent_project_requested.connect(self.project_handler.on_project_opened)
        welcome_widget.recent_file_requested.connect(self.file_manager.open_file)
        index = self.active_tab_widget.addTab(welcome_widget, "Начало работы")
        self.active_tab_widget.setCurrentIndex(index)
        self._welcome_tab = welcome_widget

    def is_special_widget(self, widget) -> bool:
        """Check if widget is a special pane (Welcome, Settings, etc.) that should not be tracked as an editable file."""
        if widget is None:
            return True
        prop = getattr(widget, "property", None)
        if prop and prop("pyscribeSpecial") in {"welcome", "settings", "extensions"}:
            return True
        cname = widget.__class__.__name__
        if cname in {"Ui_Welcome", "SettingsWidget", "DocumentViewerWidget", "HexViewer",
                     "MarkdownViewerWidget", "DiagramViewerWidget", "PDFViewerWidget",
                     "TableViewerWidget", "ImageViewerWidget", "VectorImageViewerWidget", "VideoViewerWidget"}:
            return True
        fp = getattr(widget, "file_path", None)
        if not fp:
            return True
        return False

    def _find_tab_in_group_widget(self, group, widget):
        """Выполняет поиск и возвращает tab in group widget.

        Args:
            group: Параметр group.
            widget: Параметр widget.

        Returns:
            Результат выполнения операции или результирующий объект.
        """
        for i in range(group.count()):
            w = group.widget(i)
            if w is widget or (hasattr(w, 'editor') and w.editor is widget):
                return i
        return -1

    def find_tab_for_widget(self, widget):
        """Find the QTabWidget group and index containing the given widget or inner editor."""
        if widget is None:
            return None, -1
        for group in self.editor_groups():
            idx = self._find_tab_in_group_widget(group, widget)
            if idx >= 0:
                return group, idx
        return None, -1

    def on_editor_modification_changed(self, editor, modified: bool):
        """Handle document modification signal: add/remove '*' marker on the exact matching tab."""
        if self.is_special_widget(editor) and not getattr(editor, "is_office_tab", False):
            return
        group, index = self.find_tab_for_widget(editor)
        if group is None or index < 0:
            return
        current_text = group.tabText(index)
        if modified and "*" not in current_text:
            group.setTabText(index, current_text + " *")
        elif not modified and "*" in current_text:
            clean_title = current_text.replace(" *", "").replace("*", "").strip()
            group.setTabText(index, clean_title)
        self.recalculate_unsaved_count()

    def _update_editor_index(self, editor, *, content=None):
        """Обновляет параметры editor index.

        Args:
            editor: Параметр editor.
        """
        if not editor or self.is_special_widget(editor) or not self.workspace_index.root:
            return
        fp = getattr(editor, "file_path", None)
        if not fp:
            return
        from services.background import run_async
        index = self.workspace_index
        generation = index.generation
        if getattr(self, "_editor_index_generation", None) != generation:
            self._editor_index_generation = generation
            self._editor_index_requests = {}
        path = Path(fp).resolve()
        if content is None:
            content = editor.get_code()
        key = (generation, str(path))
        request = object()
        self._editor_index_requests[key] = request

        def apply(parsed):
            if index.generation == generation and self._editor_index_requests.get(key) is request:
                index.apply_parsed(parsed)

        run_async(lambda: index.parse_buffer(path, content), on_done=apply)

    def on_text_changed(self):
        """Debounced live index and analysis update for genuine files without modifying tab titles.

        Re-indexing the file on every keystroke re-parsed the whole module (tens
        of milliseconds each time), so the index update waits for a short typing
        pause together with the diagnostics refresh.
        """
        if getattr(self, "analysis_refresh_timer", None):
            self.analysis_refresh_timer.start(500)
        else:
            self._on_typing_settled()

    def _on_typing_settled(self):
        """Typing stopped: refresh the completion index and the diagnostics."""
        editor = self.get_current_editor()
        fp = getattr(editor, "file_path", None)
        content = editor.get_code() if fp and hasattr(editor, "get_code") else None
        self._update_editor_index(editor, content=content)
        self.update_analysis_panels(content=content)
        if content is not None:
            try:
                from core.code_analysis.service import UnifiedCodeAnalysisService
                UnifiedCodeAnalysisService.get_instance().on_document_changed(str(fp), content)
            except Exception:
                logger.exception("Не удалось обновить буфер анализатора")

    def _count_group_unsaved(self, group) -> int:
        """Подсчитывает количество group unsaved.

        Args:
            group: Параметр group.

        Returns:
            int: Результат выполнения операции или результирующий объект.
        """
        count = 0
        for i in range(group.count()):
            w = group.widget(i)
            if getattr(w, "is_office_tab", False):
                count += int(w.is_modified())
            elif not self.is_special_widget(w) and "*" in group.tabText(i):
                count += 1
        return count

    def recalculate_unsaved_count(self):
        """Count only real open files with unsaved markers."""
        self.unsaved_files_count = sum(self._count_group_unsaved(g) for g in self.editor_groups())
        self.update_window_title()

    def add_unsaved_marker(self, index: int, group=None):
        """Выполняет операцию add unsaved marker.

        Args:
            index (int): Смещение или индекс начального элемента для выборки.
            group: Параметр group.
        """
        if group is None:
            group = self.active_tab_widget or self.tab_widget
        if group is None or index < 0 or index >= group.count():
            return
        w = group.widget(index)
        if self.is_special_widget(w):
            return
        current_text = group.tabText(index)
        if "*" not in current_text:
            group.setTabText(index, current_text + " *")
            self.recalculate_unsaved_count()

    def remove_unsaved_marker(self, index: int = None, group=None):
        """Удаляет из коллекции unsaved marker.

        Args:
            index (int): Смещение или индекс начального элемента для выборки.
            group: Параметр group.
        """
        if group is None:
            group = self.active_tab_widget or self.tab_widget
        if group is None:
            return
        if index is None:
            index = group.currentIndex()
        if 0 <= index < group.count():
            current_text = group.tabText(index)
            if "*" in current_text:
                clean_title = current_text.replace(" *", "").replace("*", "").strip()
                group.setTabText(index, clean_title)
                self.recalculate_unsaved_count()

    def _extract_open_paths_from_group(self, group, seen: set, paths: list):
        """Выполняет операцию  extract open paths from group.

        Args:
            group: Параметр group.
            seen (set): Параметр seen.
            paths (list): Параметр paths.
        """
        for i in range(group.count()):
            w = group.widget(i)
            if self.is_special_widget(w) and not getattr(w, "is_office_tab", False):
                continue
            fp = getattr(w, "file_path", None)
            if not fp:
                continue
            p = Path(fp)
            if not p.exists():
                continue
            p_str = str(p.resolve())
            if p_str not in seen:
                seen.add(p_str)
                paths.append(p_str)

    def get_open_file_paths(self) -> list:
        """Collect paths of all genuine files open across all editor tab groups."""
        paths = []
        seen = set()
        for group in self.editor_groups():
            self._extract_open_paths_from_group(group, seen, paths)
        return paths

    def save_current_session(self):
        """Persist open files scoped to current project, or standalone if no project is active."""
        if (getattr(self, "_restoring_session_file", False)
                or getattr(self, "_suspend_session_save", False)
                or getattr(self, "_project_session_restoring", False)):
            return
        current_files = self.get_open_file_paths()
        self.app_manager.session_files = current_files
        group = self.active_tab_widget
        current = getattr(group.currentWidget(), "file_path", None) if group is not None else None
        cursors = {}
        for group in self.editor_groups():
            for index in range(group.count()):
                tab = group.widget(index)
                path = getattr(tab, "file_path", None)
                editor = getattr(tab, "editor", None)
                if path and hasattr(editor, "textCursor"):
                    cursors[str(Path(path).resolve())] = {
                        "position": editor.textCursor().position(),
                        "vertical": editor.verticalScrollBar().value(),
                        "horizontal": editor.horizontalScrollBar().value(),
                    }
        root = getattr(self.current_project, "root_path", None)
        saveSession(current_files, project_path=root,
                    active=str(Path(current).resolve()) if current else None, cursors=cursors)

    def update_tab_title(self, index: int, title: str):
        """Обновляет параметры tab title.

        Args:
            index (int): Смещение или индекс начального элемента для выборки.
            title (str): Параметр title.
        """
        if index < 0 or index >= self.active_tab_widget.count():
            return

        from design.file_icons import file_icon

        self.active_tab_widget.setTabIcon(index, file_icon(title))
        current_text = self.active_tab_widget.tabText(index)
        if "*" in current_text:
            title += " *"
        self.active_tab_widget.setTabText(index, title)

    def refresh_extensions_panel(self):
        settings = self._settings_tab
        if settings is not None:
            manager = getattr(settings, "installed_extensions", None)
            if manager is not None:
                manager.refresh()

    def update_window_title(self):
        """Обновляет параметры window title.
        """
        base_title = "Kvelyra"
        if hasattr(self, 'current_project') and self.current_project:
            base_title += f" - {self.current_project.name}"
        if self.unsaved_files_count > 0:
            base_title += " (*)"
        self.setWindowTitle(base_title)
        if hasattr(self, 'top_bar'):
            self.top_bar.set_project(self.current_project.name if self.current_project else "")

    def get_current_editor(self):
        """Возвращает current editor.

        Returns:
            Результат выполнения операции или результирующий объект.
        """
        # During startup some actions/signals can fire before UIManager has
        # assigned active_tab_widget. Fall back to the primary editor group.
        group = self.active_tab_widget or self.tab_widget
        if group is None:
            return None

        current_index = group.currentIndex()
        if 0 <= current_index < group.count():
            editor = group.widget(current_index)
            if hasattr(editor, 'get_code') and hasattr(editor, 'set_code'):
                return editor
        return None

    def load_launch_arguments(self, file_path: str) -> str:
        """Загружает и десериализует launch arguments.

        Args:
            file_path (str): Путь к целевому файлу или директории в файловой системе.

        Returns:
            str: Результат выполнения операции или результирующий объект.
        """
        if not self.config_path.exists():
            return ""
        try:
            with open(self.config_path, 'r', encoding='utf-8') as f:
                args_config = json.load(f)
            return args_config.get(file_path, "")
        except Exception:
            logger.exception("Kvelyra operation failed")
            return ""

    def _tab_is_dirty(self, group, index: int, editor) -> bool:
        """Выполняет операцию  tab is dirty.

        Args:
            group: Параметр group.
            index (int): Смещение или индекс начального элемента для выборки.
            editor: Параметр editor.

        Returns:
            bool: Результат выполнения операции или результирующий объект.
        """
        if hasattr(editor, "is_modified") and editor.is_modified():
            return True
        if hasattr(editor, "editor") and hasattr(editor.editor, "document"):
            if editor.editor.document().isModified():
                return True
        return "*" in group.tabText(index)

    def _perform_tab_save(self, group, index: int, editor, file_path: str) -> bool:
        """Выполняет операцию  perform tab save.

        Args:
            group: Параметр group.
            index (int): Смещение или индекс начального элемента для выборки.
            editor: Параметр editor.
            file_path (str): Путь к целевому файлу или директории в файловой системе.

        Returns:
            bool: Результат выполнения операции или результирующий объект.
        """
        try:
            if not editor.save_file():
                return False
            if hasattr(editor, "editor") and hasattr(editor.editor, "document"):
                editor.editor.document().setModified(False)
            self.remove_unsaved_marker(index, group=group)
            if self.workspace_index.root:
                self.workspace_index.update_file(Path(file_path), editor.get_code())
            return True
        except Exception as e:
            logger.warning("Auto-save failed for %s: %s", file_path, e)
            return False

    def _save_modified_tab(self, group, index: int) -> bool:
        """Сохраняет состояние в постоянное хранилище modified tab.

        Args:
            group: Параметр group.
            index (int): Смещение или индекс начального элемента для выборки.

        Returns:
            bool: Результат выполнения операции или результирующий объект.
        """
        editor = group.widget(index)
        if self.is_special_widget(editor):
            return False
        file_path = getattr(editor, "file_path", None)
        if not file_path or not hasattr(editor, "save_file"):
            return False
        if not self._tab_is_dirty(group, index, editor):
            return False
        return self._perform_tab_save(group, index, editor, file_path)

    def auto_save(self):
        """Выполняет операцию auto save.
        """
        saved_any = False
        for group in self.editor_groups():
            for index in range(group.count()):
                saved_any |= self._save_modified_tab(group, index)
        if saved_any:
            self.recalculate_unsaved_count()
            if getattr(self, "status_bar", None):
                self.status_bar.showMessage("Автосохранение выполнено", 2000)

    def show_run_options_dialog(self, file_path):
        """Выполняет операцию show run options dialog.

        Args:
            file_path: Путь к целевому файлу или директории в файловой системе.
        """
        dialog = QDialog(self)
        dialog.setWindowTitle("Параметры запуска")
        dialog.setMinimumWidth(400)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        title_label = QLabel("Выберите вариант запуска:")
        title_label.setStyleSheet("font-size: 16px; font-weight: bold; color: #FFFFFF;")
        layout.addWidget(title_label)

        desc_label = QLabel(
            f"Текущий проект: <b>{self.current_project.name}</b>\n"
            f"Текущий файл: {Path(file_path).name}"
        )
        desc_label.setStyleSheet("color: #CCCCCC; line-height: 1.4;")
        desc_label.setWordWrap(True)
        layout.addWidget(desc_label)

        project_button = QPushButton("Запустить проект")
        project_button.setStyleSheet("font-size: 14px; padding: 12px;")
        project_button.clicked.connect(lambda: self.run_project_from_dialog(dialog))

        file_button = QPushButton("Запустить текущий файл")
        file_button.setStyleSheet("font-size: 14px; padding: 12px;")
        file_button.clicked.connect(lambda: self.run_file_from_dialog(dialog, file_path))

        cancel_button = QPushButton("Отмена")
        cancel_button.setObjectName("secondary")
        cancel_button.clicked.connect(dialog.reject)

        layout.addWidget(project_button)
        layout.addWidget(file_button)
        layout.addWidget(cancel_button)

        exec_designer(dialog, 'app/main_window/ModernMainWindow/show_run_options_dialog.ui')

    def run_project_from_dialog(self, dialog):
        """Выполняет запуск рабочего процесса project from dialog.

        Args:
            dialog: Параметр dialog.
        """
        dialog.accept()
        self.action_run_project()

    def run_file_from_dialog(self, dialog, file_path):
        """Выполняет запуск рабочего процесса file from dialog.

        Args:
            dialog: Параметр dialog.
            file_path: Путь к целевому файлу или директории в файловой системе.
        """
        dialog.accept()
        current_editor = self.get_current_editor()
        if current_editor:
            self.run_single_file(current_editor)

    def run_single_file(self, editor):
        """Выполняет запуск рабочего процесса single file.

        Args:
            editor: Параметр editor.
        """
        if hasattr(editor, 'save_file'):
            if not editor.save_file():
                CustomDialog("Не удалось сохранить файл перед выполнением").exec()
                return

        file_path = getattr(editor, 'file_path', None)
        if not file_path:
            CustomDialog("Нет связанного файла для текущей вкладки").exec()
            return

        args = self.load_launch_arguments(str(file_path))

        working_dir = None
        if hasattr(self, 'current_project') and self.current_project:
            working_dir = self.current_project.root_path

        self.run_in_terminal(str(file_path), args, working_dir)

    def _update_project_menu(self):
        """Обновляет параметры project menu.
        """
        has_project = hasattr(self, 'current_project') and self.current_project is not None
        if hasattr(self, 'project_indicator') and self.project_indicator:
            self.project_indicator.setText(self.current_project.name if has_project else "")
            self.project_indicator.setVisible(False)
        if hasattr(self, 'top_bar'):
            self.top_bar.set_project(self.current_project.name if has_project else "")

    def closeEvent(self, event):
        """Закрывает и освобождает системные ресурсы event.

        Args:
            event: Параметр event.
        """
        for group in self.editor_groups():
            for index in range(group.count()):
                widget = group.widget(index)
                if widget.property("pyscribeSpecial") == "database" and not widget.confirm_close():
                    event.ignore()
                    return
        if self.unsaved_files_count > 0:
            reply = QMessageBox.question(
                self,
                "Несохранённые изменения",
                "Сохранить все изменения перед выходом?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Yes
            )

            if reply == QMessageBox.StandardButton.Yes:
                self.action_save_all_files()
                if self.unsaved_files_count:
                    self.status_bar.showMessage("Не удалось сохранить все вкладки")
                    event.ignore()
                    return
                self.finalize_application()
                event.accept()
            elif reply == QMessageBox.StandardButton.No:
                self.finalize_application()
                event.accept()
            else:
                event.ignore()
                return
        else:
            self.finalize_application()
            event.accept()

    def finalize_application(self):
        """Выполняет операцию finalize application.
        """
        try:
            if self._python_debugger is not None:
                self._python_debugger.stop()
            location = self._find_special_tab("testResults")
            if location:
                group, index = location
                group.widget(index).shutdown()
            if getattr(self, "search_panel", None) is not None:
                self.search_panel.cancel_background()
            if hasattr(self, 'console_widget') and hasattr(self.console_widget, 'shutdown'):
                self.console_widget.shutdown()
            # Stop the AI worker and terminate any MCP servers it spawned.
            ai_panel = getattr(self, 'ai_panel', None)
            if ai_panel is not None and hasattr(ai_panel, 'shutdown'):
                try:
                    ai_panel.shutdown()
                except Exception:
                    logger.exception("Не удалось остановить ИИ-агента")
            # Stop analysis/index threads so no worker outlives the window.
            panel = getattr(self, 'intelligence_panel', None)
            if panel is not None and hasattr(panel, 'shutdown'):
                try:
                    panel.shutdown()
                except Exception:
                    logger.exception("Не удалось остановить анализ проекта")
            timer = getattr(self, '_index_timer', None)
            if timer is not None:
                timer.stop()
            self.save_current_session()
            settings = get_settings_manager()
            root = getattr(self.current_project, "root_path", "") or ""
            if settings.get_setting("last_workspace") != root:
                settings.set_setting("last_workspace", root)
            saveRecent(self.app_manager.recent_files)
            clear_backup()
        except Exception:
            logger.exception("Kvelyra operation failed")

    def on_project_opened(self, project_config):
        """Обработчик события для project opened.

        Args:
            project_config: Параметр project config.
        """
        self.project_handler.on_project_opened(project_config)
