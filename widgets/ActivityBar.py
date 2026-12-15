"""Adaptive command strip shared by the editor groups."""
from ui.designer import designer_form
from design.colors import workbench_accent
from PyQt6 import QtCore, QtGui, QtWidgets

from design import icons as codicons

ICON_SIZE = 16


@designer_form
class ActivityBar(QtWidgets.QFrame):
    """Navigation remains available when both side panels are closed."""

    activity_changed = QtCore.pyqtSignal(str)
    terminal_requested = QtCore.pyqtSignal()

    ITEMS = [
        ("explorer", "files", "Проводник (Ctrl+Shift+E)"),
        ("search", "search", "Поиск (Ctrl+Shift+F)"),
        ("scenario", "scenario", "Сценарий проекта"),
        ("git", "source-control", "Управление версиями"),
        ("todo", "todo", "Задачи проекта (Ctrl+Shift+T)"),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("activityBar")
        self.buttons = {}
        self.active_sidebar_key = None
        self.terminal_active = False
        self.settings_active = False
        self.analysis_active = False
        self._build()

    def _build(self):
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(10, 3, 10, 3)
        layout.setSpacing(3)
        labels = {"explorer": "Файлы", "search": "Поиск", "git": "Git",
                  "todo": "Задачи", "scenario": "Сценарии", "intelligence": "Анализаторы"}
        for key, icon_name, tooltip in self.ITEMS + [("intelligence", "intelligence", "Анализ проекта")]:
            button = self._button(icon_name, tooltip)
            button.setText(labels[key])
            button.clicked.connect(lambda checked=False, k=key: self._activate_or_toggle(k))
            self.buttons[key] = button
        for key in ("explorer", "search", "git"):
            layout.addWidget(self.buttons[key])
        self.terminal_button = self._button("terminal", "Терминал (Ctrl+`)")
        self.terminal_button.setText("Терминал")
        self.terminal_button.clicked.connect(self.terminal_requested)
        layout.addWidget(self.terminal_button)
        for key in ("todo", "scenario", "intelligence"):
            layout.addWidget(self.buttons[key])
        self.settings_button = self._button("settings-gear", "Настройки")
        self.settings_button.setText("Настройки")
        self.settings_button.clicked.connect(lambda: self._activate_special("settings"))
        layout.addWidget(self.settings_button)
        self.status_host = QtWidgets.QHBoxLayout()
        self.status_host.addStretch(1)
        layout.addLayout(self.status_host, 1)
        self._editor = None
        self._labels = [*self.buttons.values(), self.terminal_button, self.settings_button]
        for button in self._labels:
            button.setAccessibleName(button.text())
        self.on_ui_scale_changed(100)

    def bind_editor(self, editor):
        # The native status actions and their menus belong to the document.
        # Return them to their owner before displaying the next document.
        if self._editor is editor:
            return
        if self._editor is not None:
            frame = self._editor.status_bar_frame
            self.status_host.removeWidget(frame)
            frame.hide()
            frame.setParent(self._editor)
        self._editor = editor
        if editor is not None:
            frame = editor.status_bar_frame
            frame.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
            self.status_host.addWidget(frame, 12)
            frame.show()
        self._adapt()

    def _adapt(self):
        # Reserve space for the cursor position on narrow windows.
        buttons = [b for b in self._labels if not b.isHidden()]
        scale = self._scale
        full = sum(b.fontMetrics().horizontalAdvance(b.text()) + b.iconSize().width()
                   + round(24 * scale) for b in buttons)
        compact = self.width() < full + (round(174 * scale) if self._editor else 24)
        style = QtCore.Qt.ToolButtonStyle
        for button in self._labels:
            button.setToolButtonStyle(style.ToolButtonIconOnly if compact else style.ToolButtonTextBesideIcon)
        if self._editor is not None:
            available = self.width() - sum(b.sizeHint().width() + self.layout().spacing() for b in buttons)
            self._editor.center_status_widget.setVisible(available > 480 * scale)
            self._editor.language_label.setVisible(available > 290 * scale)
            self._editor.status_bar.setVisible(available > 190 * scale)

    def _button(self, icon_name, tooltip):
        button = QtWidgets.QToolButton(self)
        button.setIcon(self._icon_for(icon_name, self._icon_color(False)))
        button.setIconSize(QtCore.QSize(ICON_SIZE, ICON_SIZE))
        button.setToolTip(tooltip)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        button.setObjectName("activityAction")
        button.setProperty("iconName", icon_name)
        button.setCheckable(True)
        button.setAutoRaise(True)
        button.setFocusPolicy(QtCore.Qt.FocusPolicy.TabFocus)
        button.installEventFilter(self)
        return button

    def eventFilter(self, watched, event):
        if isinstance(watched, QtWidgets.QToolButton) and watched.property("iconName"):
            if event.type() == QtCore.QEvent.Type.Enter:
                self._set_hover(watched, True)
            elif event.type() == QtCore.QEvent.Type.Leave:
                self._set_hover(watched, False)
        return super().eventFilter(watched, event)

    def _icon_for(self, name: str, color: str, size: int = None):
        """Build the right icon for an activity item (the AI item is vector)."""
        size = size or ICON_SIZE
        if name == "source-control":
            return codicons.git_icon("git")
        if name == "ai-agent":
            return codicons.ai_icon(size, color)
        if name in ("todo", "scenario", "intelligence", "settings-gear"):
            return codicons.line_icon("nav-" + name, color)
        return codicons.codicon_icon(name, size, color)

    def _icon_color(self, highlighted: bool) -> str:
        palette = QtWidgets.QApplication.palette()
        if palette.window().color().lightness() >= 128:
            role = QtGui.QPalette.ColorRole
            return palette.color(role.WindowText).name() if highlighted else "#5A5A5A"
        return workbench_accent() if highlighted else "#BDB6AF"

    def _set_hover(self, button, hovering: bool):
        if button is None:
            return
        name = button.property("iconName")
        active = button.isChecked()
        color = self._button_color(button, active or hovering)
        try:
            button.setIcon(self._icon_for(name, color, button.iconSize().width()))
        except Exception:
            pass

    def _button_color(self, button, active):
        if not active and button.property("badgeColor"):
            return button.property("badgeColor")
        return self._icon_color(active)

    def _update_button_visual(self, button, active: bool):
        if not button:
            return
        button.setChecked(active)
        icon_name = button.property("iconName")
        if not icon_name:
            return
        button.setIcon(self._icon_for(icon_name, self._button_color(button, active), button.iconSize().width()))

    def set_sidebar_active(self, key):
        self.active_sidebar_key = key
        for name, button in self.buttons.items():
            self._update_button_visual(button, self.analysis_active if name == "intelligence" else name == key)

    def set_terminal_active(self, active: bool):
        self.terminal_active = bool(active)
        self._update_button_visual(self.terminal_button, active)

    def set_settings_active(self, active: bool):
        self.settings_active = bool(active)
        self._update_button_visual(self.settings_button, active)

    def set_badge(self, key: str, count: int, color: str | None = None):
        """Include counts in the measured label so they never cover a caption."""
        button = self.buttons.get(key)
        if button is None:
            return
        if not button.property("baseTip"):
            button.setProperty("baseTip", button.toolTip())
        suffix = ("  " + (str(count) if count <= 99 else "99+")) if count > 0 else ""
        button.setText(button.accessibleName() + suffix)
        button.setToolTip(button.property("baseTip") + suffix)
        button.setProperty("badgeColor", (color or workbench_accent()) if suffix else None)
        self._update_button_visual(button, button.isChecked())
        self._adapt()

    @property
    def active_key(self):
        return self.active_sidebar_key

    @active_key.setter
    def active_key(self, value):
        self.active_sidebar_key = value

    def _activate_special(self, key):
        if key == "settings":
            self.activity_changed.emit("settings")
        elif key == "terminal":
            self.terminal_requested.emit()

    def _activate_or_toggle(self, key):
        if key == "intelligence":
            self.activity_changed.emit(key)
            return
        if self.active_sidebar_key == key:
            self.set_sidebar_active(None)
            self.activity_changed.emit("toggle_sidebar")
            return
        self.set_sidebar_active(key)
        self.activity_changed.emit(key)

    def set_active_visual(self, key):
        if key == "terminal":
            self.set_terminal_active(True)
        elif key == "settings":
            self.set_settings_active(True)
        else:
            self.set_sidebar_active(key)

    def sync_special_state(self, terminal_visible=False, settings_open=False, analysis_open=None):
        self.set_terminal_active(terminal_visible)
        self.set_settings_active(settings_open)
        if analysis_open is not None:
            self.analysis_active = analysis_open
            self._update_button_visual(self.buttons.get("intelligence"), analysis_open)

    def set_activity(self, key):
        if key in self.buttons and self.buttons[key].isHidden():
            return
        if key == "settings":
            self._activate_special("settings")
        elif key == "terminal":
            self._activate_special("terminal")
        elif key == "intelligence":
            self.activity_changed.emit(key)
        else:
            self.set_sidebar_active(key)
            self.activity_changed.emit(key)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._adapt()

    def on_ui_scale_changed(self, percent):
        self._scale = percent / 100
        extent = max(14, round(16 * self._scale))
        for button in self._labels:
            button.setIconSize(QtCore.QSize(extent, extent))
            button.setMinimumHeight(max(23, round(27 * self._scale)))
            self._update_button_visual(button, button.isChecked())
        self._adapt()
