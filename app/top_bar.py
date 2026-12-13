"""Kvelyra top title bar, menu strip, and explorer header components."""
from __future__ import annotations
from ui.designer import designer_form

from pathlib import Path
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt, QSize
from design import icons as codicons
from design.brand_mark import KvelyraMark

CHROME_HEIGHT = 49
MENU_STRIP_HEIGHT = 30
TITLE_BAR_HEIGHT = CHROME_HEIGHT + MENU_STRIP_HEIGHT + 1
MENU_BUTTON_HEIGHT = 26
WINDOW_CONTROL_SIZE = QSize(40, 36)
SEARCH_SIZE = QSize(204, 28)


@designer_form
class OmniSearchPill(QtWidgets.QFrame):
    """Top-bar quick-open target; border/background are painted (Fusion ignores QSS borders)."""

    clicked = QtCore.pyqtSignal()

    @staticmethod
    def _mix(a: QtGui.QColor, b: QtGui.QColor, amount: float) -> QtGui.QColor:
        return QtGui.QColor(*[
            round(x + (y - x) * amount)
            for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])
        ])

    def __init__(self, base_path: Path, parent=None):
        super().__init__(parent)
        self.setObjectName("omniSearchPill")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setAutoFillBackground(False)
        self.setStyleSheet("QFrame#omniSearchPill { background: transparent; border: none; }")
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(30)
        self.setMinimumWidth(36)
        self.setMaximumWidth(420)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setToolTip("Поиск файлов и команд (Ctrl+P)")
        self.setAccessibleName("Поиск файлов и команд")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._hover = False
        self._fill = QtGui.QColor("#1A2430")
        self._hover_fill = QtGui.QColor("#212C3A")
        self._border = QtGui.QColor("#4A5A6C")
        self._accent = QtGui.QColor("#5EA6FF")
        pill_layout = QtWidgets.QHBoxLayout(self)
        pill_layout.setContentsMargins(12, 0, 8, 0)
        pill_layout.setSpacing(6)

        self._lens_icon = QtWidgets.QLabel()
        self._lens_icon.setFixedSize(16, 16)
        self._lens_icon.setStyleSheet("background: transparent; border: none;")
        pill_layout.addWidget(self._lens_icon, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

        prompt = QtWidgets.QLabel("Файл или команда")
        prompt.setObjectName("omniSearchPrompt")
        prompt.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        pill_layout.addWidget(prompt, 1, QtCore.Qt.AlignmentFlag.AlignVCenter)
        self._prompt = prompt
        self._shortcut = QtWidgets.QLabel("Ctrl+P", self)
        self._shortcut.setObjectName("omniSearchShortcut")
        pill_layout.addWidget(self._shortcut)
        self.refresh_palette()

    def refresh_palette(self):
        from utils.settings_manager import DEFAULT_SETTINGS, get_settings_manager

        try:
            settings = get_settings_manager().get_all_settings()
        except RuntimeError:
            settings = DEFAULT_SETTINGS
        bar = QtGui.QColor(settings.get("app_background", "#0F141A"))
        fill = QtGui.QColor(settings.get("input_background", "#1A2430"))
        if abs(fill.lightness() - bar.lightness()) < 12:
            fill = bar.lighter(114)
        muted = QtGui.QColor(settings.get("text_secondary", "#9DAEC1"))
        border = self._mix(QtGui.QColor(settings.get("border_color", "#2A3542")), muted, 0.15)
        if settings.get("theme") == "graphite":
            from design.themes import THEMES
            preset = THEMES["graphite"]
            if fill == QtGui.QColor(preset["input_background"]):
                fill = QtGui.QColor("#26292F")
            if settings.get("border_color") == preset["border_color"]:
                border = QtGui.QColor("#41454D")
        self._fill = fill
        self._hover_fill = QtGui.QColor(settings.get("hover_background", "#212C3A"))
        self._border = border
        self._accent = QtGui.QColor(settings.get("accent_color", "#5EA6FF"))
        text = settings.get("text_primary", "#E3ECF7")
        size = self._lens_icon.width()
        self._lens_icon.setPixmap(codicons.codicon_icon("search", size, muted.name()).pixmap(size, size))
        self._prompt.setStyleSheet(f"color: {text}; background: transparent; border: none;")
        self._shortcut.setStyleSheet(
            f"QLabel#omniSearchShortcut {{"
            f"background: transparent; color: {muted.name()};"
            f"border: none; border-radius: 5px;"
            f"padding: 1px 6px; font-size: 11px;"
            f"}}"
        )
        self.update()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        inset = 0.75
        rect = QtCore.QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
        radius = min(9.0, max(4.0, rect.height() / 2.0 - 0.5))
        if self.hasFocus():
            fill = self._hover_fill
            border = self._accent
        elif self._hover:
            fill = self._hover_fill
            border = self._border.lighter(115)
        else:
            fill = self._fill
            border = self._border
        pen = QtGui.QPen(border)
        pen.setWidthF(0.5)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, radius, radius)
        painter.end()
        super().paintEvent(event)

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()

    def sizeHint(self):
        return QSize(self.maximumWidth(), self.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_prompt()

    def _sync_prompt(self):
        show_text = self.width() >= self._prompt.sizeHint().width() + self._lens_icon.width() + 28
        self._prompt.setVisible(show_text)
        self._shortcut.hide()
        self.layout().setContentsMargins(12 if show_text else 0, 0, 8 if show_text else 0, 0)
        self.layout().setAlignment(self._lens_icon, Qt.AlignmentFlag.AlignCenter)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


@designer_form
class AgentTopButton(QtWidgets.QToolButton):
    """Кнопка агента: пульсирует при обращении и светится во время работы.

    Пульсация и «свечение» рисуются цветом иконки и мягкой тенью, поэтому
    кнопка остаётся обычным QToolButton и не требует отдельной отрисовки.
    """

    BASE_COLOR = QtGui.QColor("#9D9D9D")
    ACCENT_COLOR = QtGui.QColor("#6FB8FF")

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False
        self._level = 0.0
        self._base_size = 17
        self._glow = QtWidgets.QGraphicsDropShadowEffect(self)
        self._glow.setOffset(0, 0)
        self._glow.setBlurRadius(0)
        self._glow.setColor(self.ACCENT_COLOR)
        self.setGraphicsEffect(self._glow)
        self._animation = QtCore.QVariantAnimation(self)
        from widgets.animations import motion_duration
        self._animation.setDuration(motion_duration(360))
        self._animation.valueChanged.connect(self._apply_level)
        self._animation.finished.connect(self._on_animation_finished)
        self._apply_level(0.0)

    @classmethod
    def _mixed_color(cls, level: float) -> QtGui.QColor:
        base, accent = cls.BASE_COLOR, cls.ACCENT_COLOR
        return QtGui.QColor(
            round(base.red() + (accent.red() - base.red()) * level),
            round(base.green() + (accent.green() - base.green()) * level),
            round(base.blue() + (accent.blue() - base.blue()) * level),
        )

    def _apply_level(self, value) -> None:
        self._level = max(0.0, min(1.0, float(value)))
        color = self._mixed_color(self._level)
        self.setIcon(codicons.ai_icon(self._base_size, color.name()))
        self._glow.setBlurRadius(round(18 * self._level))
        self._glow.setColor(color)

    def set_base_size(self, size: int) -> None:
        """Масштаб интерфейса задаёт базовый размер иконки."""
        self._base_size = max(8, int(size))
        self.setIconSize(QtCore.QSize(self._base_size, self._base_size))
        self._apply_level(self._level)

    def _on_animation_finished(self) -> None:
        if not self._busy:
            self._apply_level(0.0)

    def set_busy(self, busy: bool) -> None:
        """Во время выполнения команды иконка светится ровным акцентом."""
        busy = bool(busy)
        if busy == self._busy:
            return
        self._busy = busy
        self._animation.stop()
        self.setToolTip(
            "Агент выполняет команду…" if busy
            else "Открыть вкладку агента (Ctrl+Shift+I)"
        )
        if busy:
            from widgets.animations import motion_duration
            self._animation.setDuration(motion_duration(1200))
            self._animation.setLoopCount(-1)
            self._animation.setStartValue(0.55)
            self._animation.setKeyValueAt(0.5, 1.0)
            self._animation.setEndValue(0.55)
            self._animation.start()
        else:
            self._apply_level(0.0)


@designer_form
class WorkbenchTopBar(QtWidgets.QFrame):
    """Workspace title, command search and panel controls."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setObjectName("workbenchTopBar")
        self.setFixedHeight(TITLE_BAR_HEIGHT)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        stacked = QtWidgets.QVBoxLayout(self)
        stacked.setContentsMargins(0, 0, 0, 0)
        stacked.setSpacing(0)
        chrome = self.chrome = QtWidgets.QWidget(self)
        chrome.setObjectName("titleRow")
        chrome.setFixedHeight(CHROME_HEIGHT)
        layout = self._chrome_layout = QtWidgets.QHBoxLayout(chrome)
        layout.setContentsMargins(16, 0, 0, 0)
        layout.setSpacing(6)
        stacked.addWidget(chrome)
        self.menu_group = QtWidgets.QWidget(self)
        self.menu_group.setObjectName("brandGroup")
        self.menu_group.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Preferred)
        menu_layout = QtWidgets.QHBoxLayout(self.menu_group)
        menu_layout.setContentsMargins(0, 0, 0, 0)
        menu_layout.setSpacing(6)
        layout.addWidget(self.menu_group)

        base_path = getattr(getattr(window, "app_manager", None), "base_path", Path(__file__).resolve().parent.parent)
        self._base_path = Path(base_path)

        # Drawn as vectors: the bitmap glyph goes soft at title-bar size.
        brand = self.brand = KvelyraMark(self.menu_group, height=26)
        brand.setObjectName("appBrandIcon")
        menu_layout.addWidget(brand, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

        title = self.title = QtWidgets.QLabel("Kvelyra")
        title.setObjectName("appTitle")
        menu_layout.addWidget(title, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

        self._project_gap = QtWidgets.QSpacerItem(17, 0)
        menu_layout.addItem(self._project_gap)
        self.project_chip = QtWidgets.QToolButton(self.menu_group)
        self.project_chip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.project_chip.setIconSize(QSize(14, 14))
        self.project_chip.setIcon(codicons.line_icon("folder", "#898D95"))
        self.project_chip.setObjectName("topProjectChip")
        self.project_chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.project_chip.setAutoRaise(True)
        self.project_chip.setToolTip("Проекты")
        self.project_chip.clicked.connect(lambda: getattr(self.window, "action_project_manager", lambda: None)())
        self._project_name = ""
        self.project_chip.hide()
        menu_layout.addWidget(self.project_chip, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

        self.menus = {}
        self.menu_strip = QtWidgets.QWidget()
        self.menu_strip.setObjectName("workbenchMenuStrip")
        strip = QtWidgets.QHBoxLayout(self.menu_strip)
        strip.setContentsMargins(0, 0, 0, 0)
        strip.setSpacing(0)
        self.compact_menu = self._menu_button("Меню")
        overflow = QtWidgets.QMenu(self.compact_menu)
        overflow.setObjectName("workbenchPopup")
        self.compact_menu.setMenu(overflow)
        for name, sections in self._definitions().items():
            button = self._menu_button(name)
            menu = self._make_menu(sections)
            menu.setTitle(name)
            button.setMenu(menu)
            self.menus[name.lower()] = menu
            button.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
            button.setFixedHeight(MENU_BUTTON_HEIGHT)
            strip.addWidget(button)
            overflow.addMenu(menu)
        strip.addStretch(1)
        menu_layout.addWidget(self.compact_menu)
        self.compact_menu.hide()

        from widgets.LoadingSpinner import MiniSpinner
        self.operation_spinner = MiniSpinner(self.menu_group)
        self.operation_spinner.hide()
        self._operation_spinner_delay = QtCore.QTimer(self)
        self._operation_spinner_delay.setSingleShot(True)
        self._operation_spinner_delay.timeout.connect(self.operation_spinner.start)
        menu_layout.addWidget(self.operation_spinner, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

        self.agent_button = AgentTopButton(self.menu_group)
        self.agent_button.setObjectName("topAgentToggle")
        self.agent_button.setText("Агент")
        self.agent_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self._agent_enabled = True
        self._agent_busy = False
        self.agent_button.setToolTip("Открыть вкладку агента (Ctrl+Shift+I)")
        self.agent_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.agent_button.clicked.connect(self.window.show_ai_agent)
        menu_layout.addWidget(self.agent_button, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.agent_button.hide()

        layout.addStretch(1)

        self.search_pill = OmniSearchPill(self._base_path, self)
        self.search_pill.setMaximumWidth(SEARCH_SIZE.width())
        self.search_pill.setFixedHeight(SEARCH_SIZE.height())
        self.search_pill.clicked.connect(self.window.action_quick_open)
        self.search_pill._shortcut.hide()
        layout.addWidget(self.search_pill, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

        self.window_controls = QtWidgets.QWidget(self)
        self.window_controls.setObjectName("windowControls")
        self.window_controls.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Preferred)
        controls = QtWidgets.QHBoxLayout(self.window_controls)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(0)

        self.split_button = self._window_button(
            "split-horizontal", "Разделить или объединить редактор",
            lambda: self.window.split_editor(), "windowControl",
        )
        self.minimize_button = self._window_button("chrome-minimize", "Свернуть", self.window.showMinimized, "windowControl")
        self.maximize_button = self._window_button("chrome-maximize", "Развернуть", self._toggle_maximize, "windowControl")
        self.close_button = self._window_button("chrome-close", "Закрыть", self.window.close, "windowClose")
        self._controls = (self.split_button, self.minimize_button, self.maximize_button, self.close_button)
        for b in self._controls:
            controls.addWidget(b)
        layout.addWidget(self.window_controls, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.menu_strip.setFixedHeight(MENU_STRIP_HEIGHT)
        strip.setContentsMargins(47, 0, 8, 0)
        stacked.addWidget(self.menu_strip)
        separator = QtWidgets.QFrame(self)
        separator.setObjectName("workbenchSeparator")
        separator.setFixedHeight(1)
        stacked.addWidget(separator)
        self._drag_pos = None

    def _window_button(self, icon_name, tooltip, handler, object_name):
        button = QtWidgets.QToolButton(self)
        button.setProperty("windowControlGlyph", icon_name)
        button.setIconSize(QtCore.QSize(16, 16))
        self._refresh_window_icon(button)
        button.setToolTip(tooltip)
        button.setObjectName(object_name)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        button.setAutoRaise(True)
        button.setFixedSize(WINDOW_CONTROL_SIZE)
        button.clicked.connect(handler)
        return button

    def _toggle_maximize(self):
        if self.window.isMaximized():
            self.window.showNormal()
            self.maximize_button.setProperty("windowControlGlyph", "chrome-maximize")
        else:
            self.window.showMaximized()
            self.maximize_button.setProperty("windowControlGlyph", "chrome-restore")
        self._refresh_window_icon(self.maximize_button)

    @staticmethod
    def _refresh_window_icon(button):
        palette = QtWidgets.QApplication.palette()
        color = palette.windowText().color().name() if palette.window().color().lightness() >= 128 else "#CCCCCC"
        button.setIcon(codicons.codicon_icon(button.property("windowControlGlyph"), button.iconSize().width(), color))

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            child = self.childAt(event.position().toPoint())
            if child is None or child not in self.findChildren(QtWidgets.QToolButton):
                self._drag_pos = event.globalPosition().toPoint() - self.window.frameGeometry().topLeft()
                event.accept()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & QtCore.Qt.MouseButton.LeftButton and not self.window.isMaximized():
            self.window.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._toggle_maximize()
            event.accept()
        super().mouseDoubleClickEvent(event)

    @staticmethod
    def _menu_button(label):
        button = QtWidgets.QToolButton()
        button.setObjectName("workbenchMenuButton")
        button.setText(label)
        button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        return button

    def _definitions(self):
        w = self.window

        def activity(key):
            return lambda: w.activity_bar.set_activity(key)

        def git(method):
            def invoke():
                panel = getattr(w, "git_panel", None)
                if panel is None or not w.extension_enabled("git"):
                    return
                w.activity_bar.set_activity("git")
                if method == "commit":
                    panel.message.setFocus()
                else:
                    getattr(panel, method)()
            return invoke

        version_control = (
            ("Рабочая копия", (
                ("Панель Git", None, activity("git")),
                ("Подготовить коммит…", None, git("commit")),
                ("Добавить все файлы в индекс", None, git("stage_all")),
                ("Снять индексацию всех файлов", None, git("unstage_all")),
                ("Создать ветку…", None, git("_create_branch_dialog")),
                ("Капсула изменений", None, w.action_change_capsule),
            )),
            ("Удалённый репозиторий", (
                ("Получить изменения · Pull", None, git("git_pull")),
                ("Отправить изменения · Push", None, git("git_push")),
                ("Синхронизировать проект", None, git("git_sync")),
            )),
            ("GitHub", (
                ("Клонировать репозиторий…", None, git("show_clone_dialog")),
                ("Опубликовать проект…", None, git("_publish_to_github")),
                ("Мои репозитории…", None, git("_open_user_repos")),
                ("Аккаунт GitHub…", None, git("_handle_auth_action")),
                ("Открыть репозиторий на GitHub", None, git("open_github_repo")),
            )),
        )
        return {
            "Файл": (
                ("Создание и открытие", (
                    ("Новый файл", "Ctrl+N", w.action_new_file),
                    ("Новый файл подключения к БД…", None, lambda: w.database_manager.new_connection_file()),
                    ("Открыть файл…", "Ctrl+O", w.action_open_file),
                    ("Быстрый переход к файлу", "Ctrl+P", w.action_quick_open),
                )),
                ("Сохранение и закрытие", (
                    ("Сохранить", "Ctrl+S", w.action_save_file),
                    ("Сохранить как…", "Ctrl+Shift+S", w.action_save_as_file),
                    ("Сохранить как UTF-8…", None, lambda: w.action_save_as_file(utf8=True)),
                    ("Сохранить все файлы", None, w.action_save_all_files),
                    ("Закрыть вкладку", "Ctrl+W", w.action_close_file),
                    ("Выход", None, w.action_exit),
                )),
            ),
            "Правка": (
                ("История правок", (
                    ("Отменить", "Ctrl+Z", w.action_undo),
                    ("Повторить", "Ctrl+Y", w.action_redo),
                )),
                ("Буфер обмена", (
                    ("Вырезать", "Ctrl+X", w.action_cut),
                    ("Копировать", "Ctrl+C", w.action_copy),
                    ("Вставить", "Ctrl+V", w.action_paste),
                    ("Выделить всё", "Ctrl+A", w.action_select_all),
                )),
                ("Поиск и навигация", (
                    ("Найти в файле", "Ctrl+F", w._trigger_find),
                    ("Заменить в файле", "Ctrl+H", w._trigger_replace),
                    ("Перейти к строке…", "Ctrl+G", w.action_goto_line),
                )),
            ),
            "Проект": (
                ("Рабочая папка", (
                    ("Открыть проект…", "Ctrl+Shift+O", w.action_open_project),
                    ("Центр проекта", None, w.show_project_center),
                    ("Настройки проекта…", None, w.action_project_settings),
                    ("Закрыть проект", None, w.action_close_project),
                )),
                ("Анализ и версии", (
                    ("Анализ проекта", None, activity("intelligence")),
                    ("Анализаторы", None, w.show_project_analyzers),
                    ("Архитектурный граф", None, lambda: w.open_graph_editor(None, "modules")),
                    ("Архитектурный паспорт", None, w.open_defense_guide),
                    ("Git", None, version_control),
                )),
            ),
            "Вид": (
                ("Панели", (
                    ("Проводник", None, activity("explorer")),
                    ("Поиск по проекту", "Ctrl+Shift+F", w._focus_search),
                    ("Сценарий", None, activity("scenario")),
                    ("Показать или скрыть боковую панель", None, w.toggle_sidebar),
                    ("Показать или скрыть терминал", "Ctrl+`", w.toggle_terminal),
                )),
                ("Редактор", (
                    ("Разделить редактор", None, w.split_editor),
                    ("Объединить группы редактора", None, w.unsplit_editor),
                    ("Предпросмотр Markdown / HTML", "Ctrl+Shift+V", w.action_preview_markdown),
                )),
                ("Масштаб интерфейса", (
                    ("Увеличить", "Ctrl+Alt+=", w.action_zoom_interface_in),
                    ("Уменьшить", "Ctrl+Alt+−", w.action_zoom_interface_out),
                    ("Сбросить до 100%", "Ctrl+Alt+0", w.action_reset_interface_zoom),
                )),
            ),
            "Запуск": (
                ("Выполнение кода", (
                    ("Запустить текущий файл", "F5", w.action_run_file),
                    ("Запустить проект", "Ctrl+F5", w.action_run_project),
                    ("Запустить тесты проекта", "", lambda: w.workbench.run_tests()),
                    ("Запустить выделенный фрагмент", None, w.action_run_selected_snippet),
                )),
                ("Профили запуска", (
                    ("Запустить выбранный профиль", "F5",
                     lambda *_: w.action_run_profile()),
                    ("Отладка выбранного профиля", "Shift+F5",
                     lambda *_: w.action_run_profile(debug=True)),
                    ("Настроить запуск…", None,
                     lambda *_: w.action_edit_run_profiles()),
                    ("Перечитать профили", None, lambda: w.refresh_run_profiles()),
                )),
                ("Терминал", (("Новый терминал", None, w.new_terminal),)),
            ),
            "Git": version_control,
            "ИИ": (
                ("Ассистент", (
                    ("Открыть ИИ-агента", "Ctrl+Shift+I", w.show_ai_agent),
                    ("Объяснить код", "Ctrl+Alt+E", w.action_ai_explain_selection),
                )),
            ),
            "Инструменты": (
                ("Рабочая среда", (
                    ("Настройки", None, w.action_open_settings),
                    ("Интеграция с проводником…", None, w.action_shell_integration),
                )),
                ("ИИ-агент", (
                    ("Открыть ИИ-агента", "Ctrl+Shift+I", w.show_ai_agent),
                    ("Объяснить код", "Ctrl+Alt+E", w.action_ai_explain_selection)
                )),
            ),
            "Справка": (
                ("Документация", (
                    ("Руководство пользователя", "F1", w.action_open_documentation),
                    ("Горячие клавиши", None, w.show_keyboard_shortcuts),
                    ("Палитра команд", "Ctrl+Shift+P", w.show_command_palette),
                )),
                ("О Kvelyra", (
                    ("О программе", None, w.action_about),
                    ("Проверить обновления…", None, w.action_check_updates),
                    ("Сообщить о проблеме на GitHub", None, w.action_github_issues),
                    ("Отправить лог…", None, lambda: w.action_send_log()),
                )),
            ),
        }

    def _make_menu(self, sections):
        menu = QtWidgets.QMenu(self)
        menu.setObjectName("workbenchPopup")
        for index, (heading, items) in enumerate(sections):
            if index:
                menu.addSeparator()
            label = QtWidgets.QLabel(heading.upper())
            label.setObjectName("workbenchMenuSection")
            label.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            section = QtWidgets.QWidgetAction(menu)
            section.setDefaultWidget(label)
            menu.addAction(section)
            for text, shortcut, handler in items:
                if isinstance(handler, tuple):
                    submenu = self._make_menu(handler)
                    submenu.setTitle(text)
                    menu.addMenu(submenu)
                    continue
                # The suffix is presentation only; bindings live in the
                # workbench and its focused widgets.
                action = QtGui.QAction(f"{text}\t{shortcut}" if shortcut else text, menu)
                action.triggered.connect(handler)
                menu.addAction(action)
        return menu

    def _fit_menu_strip(self):
        if not hasattr(self, "window_controls"):
            return
        compact = self.width() < self.menu_strip.sizeHint().width() + 24
        self.menu_strip.setVisible(not compact)
        self.compact_menu.setVisible(compact)
        self._fit_project_name()
        rows = self.chrome.height() + (0 if compact else self.menu_strip.height())
        self.setFixedHeight(rows + 1)

    def set_agent_enabled(self, enabled: bool):
        self._agent_enabled = enabled
        self.agent_button.setVisible(enabled and self._agent_busy)

    def set_agent_busy(self, busy: bool):
        """Only show the activity indicator while the agent is working."""
        self._agent_busy = busy
        self.agent_button.setVisible(self._agent_enabled and busy)
        self.agent_button.set_busy(busy)

    def set_operation_busy(self, busy: bool, message: str = ""):
        if busy:
            self.operation_spinner.setToolTip(message)
            self._operation_spinner_delay.start(150)
        else:
            self._operation_spinner_delay.stop()
            self.operation_spinner.stop()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_menu_strip()

    def refresh_search_pill(self):
        pill = getattr(self, "search_pill", None)
        if pill is not None and hasattr(pill, "refresh_palette"):
            pill.refresh_palette()
            pill._sync_prompt()

    def _fit_project_name(self):
        from app.ui_scale import scale_px

        # Leave room for compact search and the window controls at high zoom.
        width = min(scale_px(240), self.width() // 5)
        compact = not self.compact_menu.isHidden()
        if compact:
            width = min(width, self.width() - scale_px(470))
        icon_only = width < scale_px(42)
        self.project_chip.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonIconOnly if icon_only else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        width = max(0, width)
        text = self.project_chip.fontMetrics().elidedText(
            self._project_name, Qt.TextElideMode.ElideRight, width
        )
        if self.project_chip.text() != text:
            self.project_chip.setText(text)

    def set_project(self, name):
        self._project_name = (name or "").strip()
        self._fit_project_name()
        self.project_chip.setVisible(bool(self._project_name))
        self.project_chip.setToolTip(self._project_name or "Проекты")
        self.search_pill._prompt.setText("Файл или команда")
        self.search_pill.setToolTip("Поиск файлов и команд (Ctrl+P)")

    def on_ui_scale_changed(self, percent: int):
        """Resize the title bar and its fixed-size controls for the UI scale."""
        from app.ui_scale import scale_px
        # Both rows share the scaled height, with one pixel for the separator.
        height = scale_px(TITLE_BAR_HEIGHT)
        self.chrome.setFixedHeight(scale_px(CHROME_HEIGHT))
        self._chrome_layout.setContentsMargins(scale_px(16), 0, 0, 0)
        self._chrome_layout.setSpacing(scale_px(6))
        self.menu_group.layout().setSpacing(scale_px(6))
        self._project_gap.changeSize(scale_px(17), 0)
        self.project_chip.setIconSize(QSize(scale_px(14), scale_px(14)))
        self.menu_strip.layout().setContentsMargins(scale_px(47), 0, scale_px(8), 0)
        self.menu_strip.setFixedHeight(height - self.chrome.height() - 1)
        for button in self.menu_strip.findChildren(
                QtWidgets.QToolButton, options=QtCore.Qt.FindChildOption.FindDirectChildrenOnly):
            button.setFixedHeight(scale_px(MENU_BUTTON_HEIGHT))
        self.brand.setFixedSize(scale_px(18), scale_px(26))
        self.search_pill.setMinimumWidth(scale_px(32))
        self.search_pill.setMaximumWidth(scale_px(SEARCH_SIZE.width()))
        self.search_pill.setFixedHeight(scale_px(SEARCH_SIZE.height()))
        self.search_pill._lens_icon.setFixedSize(scale_px(16), scale_px(16))
        self.refresh_search_pill()
        for button in self._controls:
            button.setFixedSize(scale_px(WINDOW_CONTROL_SIZE.width()), scale_px(WINDOW_CONTROL_SIZE.height()))
            button.setIconSize(QtCore.QSize(scale_px(16), scale_px(16)))
            self._refresh_window_icon(button)
        self.agent_button.setIconSize(QtCore.QSize(scale_px(17), scale_px(17)))
        self.agent_button.set_base_size(scale_px(17))
        self._fit_menu_strip()


@designer_form
class ExplorerHeader(QtWidgets.QFrame):
    """Explorer title and actions."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("explorerHeader")
