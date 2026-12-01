"""CodeLane top title bar, menu strip, and explorer header components."""
from __future__ import annotations

from pathlib import Path
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt, QSize
from design import icons as codicons
from design.brand_mark import CodeLaneMark
from widgets.RunProfileSelector import RunProfileSelector

# VS Code-like custom title bar. The menu strip inside it uses 24px hit areas
# and 13px text, matching the rest of the chrome typography.
TITLE_BAR_HEIGHT = 40
MENU_BUTTON_HEIGHT = 24
MENU_SEARCH_SPACING = 16
WINDOW_CONTROL_SIZE = QSize(46, 30)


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
        pill_layout.setContentsMargins(8, 0, 6, 0)
        pill_layout.setSpacing(6)

        self._lens_icon = QtWidgets.QLabel()
        self._lens_icon.setFixedSize(16, 16)
        self._lens_icon.setStyleSheet("background: transparent; border: none;")
        pill_layout.addWidget(self._lens_icon, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

        prompt = QtWidgets.QLabel("Поиск файлов и команд")
        prompt.setObjectName("omniSearchPrompt")
        prompt.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        pill_layout.addWidget(prompt, 1, QtCore.Qt.AlignmentFlag.AlignVCenter)
        self._prompt = prompt
        self._shortcut = QtWidgets.QLabel("Ctrl+P", self)
        self._shortcut.setObjectName("omniSearchShortcut")
        pill_layout.addWidget(self._shortcut)
        self.refresh_palette()

    def refresh_palette(self):
        from utils.settings_manager import get_settings_manager

        settings = get_settings_manager().get_all_settings()
        bar = QtGui.QColor(settings.get("app_background", "#0F141A"))
        fill = QtGui.QColor(settings.get("input_background", "#1A2430"))
        if abs(fill.lightness() - bar.lightness()) < 12:
            fill = bar.lighter(114)
        muted = QtGui.QColor(settings.get("text_secondary", "#9DAEC1"))
        border = self._mix(QtGui.QColor(settings.get("border_color", "#2A3542")), muted, 0.5)
        self._fill = fill
        self._hover_fill = QtGui.QColor(settings.get("hover_background", "#212C3A"))
        self._border = border
        self._accent = QtGui.QColor(settings.get("accent_color", "#5EA6FF"))
        text = settings.get("text_primary", "#E3ECF7")
        self._lens_icon.setPixmap(
            codicons.codicon_icon("search", 16, muted.name()).pixmap(16, 16)
        )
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
        self._prompt.setVisible(event.size().width() > 150)
        self._shortcut.setVisible(event.size().width() > 220)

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
        self._animation.setDuration(360)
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
            self._animation.setDuration(1200)
            self._animation.setLoopCount(-1)
            self._animation.setStartValue(0.55)
            self._animation.setKeyValueAt(0.5, 1.0)
            self._animation.setEndValue(0.55)
            self._animation.start()
        else:
            self._apply_level(0.0)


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
        layout = self._chrome_layout = QtWidgets.QHBoxLayout()
        stacked.addLayout(layout, 1)
        separator = QtWidgets.QFrame(self)
        separator.setObjectName("workbenchSeparator")
        separator.setFixedHeight(1)
        stacked.addWidget(separator)
        layout.setContentsMargins(12, 0, 0, 0)
        layout.setSpacing(4)
        self.menu_group = QtWidgets.QWidget(self)
        self.menu_group.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Preferred)
        menu_layout = QtWidgets.QHBoxLayout(self.menu_group)
        menu_layout.setContentsMargins(0, 0, 0, 0)
        menu_layout.setSpacing(4)
        layout.addWidget(self.menu_group)

        base_path = getattr(getattr(window, "app_manager", None), "base_path", Path(__file__).resolve().parent.parent)
        self._base_path = Path(base_path)

        # Drawn as vectors: the bitmap glyph goes soft at title-bar size.
        brand = CodeLaneMark(self.menu_group, height=16)
        brand.setObjectName("appBrandIcon")
        menu_layout.addWidget(brand, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

        title = QtWidgets.QLabel("CodeLane")
        title.setObjectName("appTitle")
        menu_layout.addWidget(title, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)
        menu_layout.addSpacing(10)

        self.menus = {}
        self.menu_strip = QtWidgets.QWidget()
        self.menu_strip.setObjectName("workbenchMenuStrip")
        strip = QtWidgets.QHBoxLayout(self.menu_strip)
        strip.setContentsMargins(0, 0, 0, 0)
        strip.setSpacing(3)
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
            strip.addWidget(button)
            overflow.addMenu(menu)
        menu_layout.addWidget(self.menu_strip)
        menu_layout.addWidget(self.compact_menu)
        self.compact_menu.hide()

        self.agent_button = AgentTopButton(self.menu_group)
        self.agent_button.setObjectName("topAgentToggle")
        self.agent_button.setText("Агент")
        self.agent_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.agent_button.setToolTip("Открыть вкладку агента (Ctrl+Shift+I)")
        self.agent_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.agent_button.clicked.connect(self.window.show_ai_agent)
        menu_layout.addWidget(self.agent_button, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)

        # Выбор профиля запуска из .codelane/run.json: F5 использует его.
        self.run_profile_selector = RunProfileSelector(self.menu_group)
        self.run_profile_selector.run_requested.connect(lambda: self._run_profile(False))
        self.run_profile_selector.debug_requested.connect(lambda: self._run_profile(True))
        self.run_profile_selector.profile_changed.connect(self._run_profile_changed)
        self.run_profile_selector.hide()
        menu_layout.addWidget(
            self.run_profile_selector, 0, QtCore.Qt.AlignmentFlag.AlignVCenter
        )

        layout.addSpacing(MENU_SEARCH_SPACING)

        self.search_pill = OmniSearchPill(self._base_path, self)
        self.search_pill.clicked.connect(self.window.action_quick_open)
        self.search_left_balance = QtWidgets.QSpacerItem(0, 0)
        layout.addItem(self.search_left_balance)
        layout.addStretch()
        layout.addWidget(self.search_pill, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch()
        self.search_balance = QtWidgets.QSpacerItem(0, 0)
        layout.addItem(self.search_balance)
        layout.addSpacing(6)

        self.window_controls = QtWidgets.QWidget(self)
        self.window_controls.setObjectName("windowControls")
        self.window_controls.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Preferred)
        controls = QtWidgets.QHBoxLayout(self.window_controls)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(0)

        self.minimize_button = self._window_button("chrome-minimize", "Свернуть", self.window.showMinimized, "windowControl")
        self.maximize_button = self._window_button("chrome-maximize", "Развернуть", self._toggle_maximize, "windowControl")
        self.close_button = self._window_button("chrome-close", "Закрыть", self.window.close, "windowClose")
        for b in (self.minimize_button, self.maximize_button, self.close_button):
            controls.addWidget(b)
        layout.addWidget(self.window_controls, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)
        self._drag_pos = None

    def _window_button(self, icon_name, tooltip, handler, object_name):
        button = QtWidgets.QToolButton(self)
        button.setProperty("windowControlGlyph", icon_name)
        self._refresh_window_icon(button)
        button.setIconSize(QtCore.QSize(16, 16))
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
        button.setIcon(codicons.codicon_icon(button.property("windowControlGlyph"), 16, color))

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
                    ("Открыть .codelane/run.json", None,
                     lambda *_: w.action_edit_run_profiles()),
                    ("Перечитать профили", None, lambda: w.refresh_run_profiles()),
                )),
                ("Терминал", (("Новый терминал", None, w.new_terminal),)),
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
                ("О CodeLane", (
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

    def _run_profile(self, debug=False):
        """Запустить выбранный профиль через главное окно (если метод доступен)."""
        handler = getattr(self.window, "action_run_profile", None)
        if callable(handler):
            handler(debug=debug)

    def _run_profile_changed(self, name):
        """Сообщить главному окну о смене профиля в тулбаре."""
        handler = getattr(self.window, "on_run_profile_changed", None)
        if callable(handler) and name:
            handler(name)

    def _fit_menu_strip(self):
        if not hasattr(self, "window_controls"):
            return
        self.agent_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonIconOnly if self.width() < 900
            else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        full_menu_width = (self.menu_strip.sizeHint().width()
                           + self.agent_button.sizeHint().width()
                           + 125)
        compact = self.width() < 2 * full_menu_width + 350
        self.menu_strip.setVisible(not compact)
        self.compact_menu.setVisible(compact)
        self._center_search()

    def set_agent_busy(self, busy: bool):
        """Иконка агента светится, пока выполняется команда пользователя."""
        setter = getattr(getattr(self, "agent_button", None), "set_busy", None)
        if callable(setter):
            setter(busy)

    def _center_search(self):
        layout = self._chrome_layout
        margins = layout.contentsMargins()
        left = margins.left() + self.menu_group.layout().sizeHint().width() + MENU_SEARCH_SPACING
        right = margins.right() + self.window_controls.sizeHint().width() + 6
        spare = max(0, self.width() - left - right - 240 - 2 * layout.spacing())
        for spacer, difference in ((self.search_left_balance, right - left),
                                   (self.search_balance, left - right)):
            balance = max(0, min(difference, spare))
            if balance != spacer.sizeHint().width():
                spacer.changeSize(balance, 0, QtWidgets.QSizePolicy.Policy.Fixed)
                layout.invalidate()

    def event(self, event):
        if event.type() == QtCore.QEvent.Type.LayoutRequest and hasattr(self, "window_controls"):
            self._center_search()
        return super().event(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_menu_strip()

    def refresh_search_pill(self):
        pill = getattr(self, "search_pill", None)
        if pill is not None and hasattr(pill, "refresh_palette"):
            pill.refresh_palette()

    def set_project(self, name):
        # Keep the search action discoverable while exposing the workspace name.
        self.search_pill._prompt.setText(name or "Поиск файлов и команд")
        self.search_pill.setToolTip(
            f"{name}\nПоиск файлов и команд (Ctrl+P)" if name else "Поиск файлов и команд (Ctrl+P)"
        )

    def on_ui_scale_changed(self, percent: int):
        """Resize the title bar and its fixed-size controls for the UI scale."""
        from app.ui_scale import scale_px
        self.setFixedHeight(scale_px(TITLE_BAR_HEIGHT))
        try:
            self.search_pill.setFixedHeight(scale_px(30))
            self.search_pill.setMaximumWidth(scale_px(420))
            self.refresh_search_pill()
        except Exception:
            pass
        for button in (self.minimize_button, self.maximize_button, self.close_button):
            button.setFixedSize(scale_px(46), scale_px(30))
            button.setIconSize(QtCore.QSize(scale_px(16), scale_px(16)))
            self._refresh_window_icon(button)
        self.agent_button.setIconSize(QtCore.QSize(scale_px(17), scale_px(17)))
        self.agent_button.set_base_size(scale_px(17))
        selector = getattr(self, "run_profile_selector", None)
        if selector is not None and hasattr(selector, "on_ui_scale_changed"):
            selector.on_ui_scale_changed(percent)
        self._fit_menu_strip()


class ExplorerHeader(QtWidgets.QFrame):
    """Explorer title and actions."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("explorerHeader")
