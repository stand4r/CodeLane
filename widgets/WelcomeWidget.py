from ui.designer import designer_form
from PyQt6 import QtCore, QtGui, QtWidgets
from design.brand_mark import KvelyraLockup
from widgets.StartPage import FittedLabel, StartBanner, scale_px, start_page
from design.icons import line_icon
from widgets.ProjectManager import project_manager


def _card_color(name, role):
    def read(card):
        return getattr(card, name, card.palette().color(role))

    def write(card, color):
        setattr(card, name, color)
        card.update()

    return QtCore.pyqtProperty(QtGui.QColor, read, write)


@designer_form
class AnimatedCard(QtWidgets.QFrame):
    """Card widget with smooth hover transitions, custom painting, and non-blocking children."""
    clicked = QtCore.pyqtSignal()
    cardSurface = _card_color("_surface", QtGui.QPalette.ColorRole.Base)
    cardHover = _card_color("_hover", QtGui.QPalette.ColorRole.AlternateBase)
    cardBorder = _card_color("_border", QtGui.QPalette.ColorRole.Mid)
    cardAccent = _card_color("_accent", QtGui.QPalette.ColorRole.Highlight)

    def __init__(self, parent=None, has_accent_bar=False):
        super().__init__(parent)
        self.has_accent_bar = has_accent_bar
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self._hover_progress = 0.0
        self.setCursor(QtGui.QCursor(QtCore.Qt.CursorShape.PointingHandCursor))
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_Hover, True)
        # Cards paint their own surface; QSS must not fill them.
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, False)
        self.anim = QtCore.QPropertyAnimation(self, b"hoverProgress", self)
        from widgets.animations import motion_duration
        self.anim.setDuration(motion_duration(140))
        self.anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)

    def getHoverProgress(self) -> float:
        return self._hover_progress

    def setHoverProgress(self, val: float):
        self._hover_progress = val
        self.update()

    hoverProgress = QtCore.pyqtProperty(float, getHoverProgress, setHoverProgress)

    def reset_hover(self):
        """Force the non-hovered look (used after construction)."""
        try:
            self.anim.stop()
        except RuntimeError:
            pass
        self._hover_progress = 0.0
        self.update()

    def showEvent(self, event):
        # A card can receive a synthetic Enter during layout; start clean.
        if not self.underMouse():
            self._hover_progress = 0.0
        super().showEvent(event)

    def enterEvent(self, event):
        from widgets.animations import motion_duration
        self.anim.setDuration(motion_duration(140))
        self.anim.stop()
        self.anim.setStartValue(self._hover_progress)
        self.anim.setEndValue(1.0)
        self.anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event):
        from widgets.animations import motion_duration
        self.anim.setDuration(motion_duration(140))
        self.anim.stop()
        self.anim.setStartValue(self._hover_progress)
        self.anim.setEndValue(0.0)
        self.anim.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter, QtCore.Qt.Key.Key_Space):
            if not event.isAutoRepeat():
                self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)

        p = 1.0 if self.hasFocus() else max(0.0, min(1.0, self._hover_progress))

        def blend(start, end, amount):
            return QtGui.QColor.fromRgbF(*(
                a + (b - a) * amount for a, b in zip(start.getRgbF(), end.getRgbF())
            ))

        bg_col = blend(self.cardSurface, self.cardHover, p)
        br_col = blend(self.cardBorder, self.cardAccent, 0.45 * p)

        rect = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self.has_accent_bar:
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            bg_col.setAlphaF(p)
        else:
            painter.setPen(QtGui.QPen(br_col, 1.0))
        painter.setBrush(bg_col)
        painter.drawRoundedRect(rect, 9.0, 9.0)
        if self.hasFocus():
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            painter.setPen(QtGui.QPen(self.cardAccent, 1.5))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 8, 8)
        if self.has_accent_bar:
            box = QtCore.QRectF(scale_px(6), (self.height() - scale_px(34)) / 2, scale_px(34), scale_px(34))
            ink = self.cardAccent
            fill = QtGui.QColor(ink)
            fill.setAlpha(29 if not p else 48)
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(box, scale_px(8), scale_px(8))
            symbol = box.adjusted(scale_px(7), scale_px(7), -scale_px(7), -scale_px(7)).toRect()
        else:
            edge = scale_px(21)
            y = (self.height() - edge) // 2 if getattr(self, "compact", False) else scale_px(14)
            symbol = QtCore.QRect(scale_px(15), y, edge, edge)
            ink = self.cardAccent
        line_icon(getattr(self, "symbol", "folder"), ink.name()).paint(painter, symbol)


# Alias for backward compatibility
ClickableFrame = AnimatedCard


@designer_form
class Ui_Welcome(QtWidgets.QWidget):
    recent_project_requested = QtCore.pyqtSignal(object)
    open_project_requested = QtCore.pyqtSignal()
    recent_file_requested = QtCore.pyqtSignal(str)

    def __init__(self, parent=None, settings=None, recent_files=None):
        super().__init__(parent)
        self.settings = settings or {}
        self.recent_files = list(recent_files or [])
        self.welcome = True
        self.setObjectName('Main')
        self._build()
        self.apply_styles()
        self.refresh_recent_projects()

    def _build(self):
        column = start_page(self, 880)
        self.banner = StartBanner()
        heading = QtWidgets.QVBoxLayout(self.banner)
        heading.setContentsMargins(0, 0, 0, 0)
        heading.setSpacing(scale_px(12))
        heading.addStretch()
        self.brand = KvelyraLockup(self.banner)
        heading.addWidget(self.brand, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self.commands_button = QtWidgets.QPushButton("Палитра команд    Ctrl+Shift+P")
        self.commands_button.setObjectName("welcomeCommands")
        self.commands_button.setToolTip("Палитра команд (Ctrl+Shift+P)")
        self.commands_button.setIcon(line_icon("terminal"))
        self.commands_button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.commands_button.clicked.connect(self._open_commands)
        heading.addWidget(self.commands_button, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        heading.addStretch()
        column.addWidget(self.banner)

        self.actions = QtWidgets.QBoxLayout(QtWidgets.QBoxLayout.Direction.LeftToRight)
        self.actions.setSpacing(scale_px(12))
        self.open_project_card = self.create_action_card("Открыть проект", "Ctrl+Shift+O", "folder")
        self.new_file_card = self.create_action_card("Новый файл", "Ctrl+N", "new-file")
        self.open_file_card = self.create_action_card("Открыть файл", "Ctrl+O", "file")
        for card in (self.open_project_card, self.new_file_card, self.open_file_card):
            self.actions.addWidget(card, 1)
        column.addLayout(self.actions)
        column.addSpacing(scale_px(4))
        section = QtWidgets.QFrame()
        section.setObjectName("welcomeRecentSection")
        sl = QtWidgets.QVBoxLayout(section)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(scale_px(10))
        header = QtWidgets.QHBoxLayout()
        label = QtWidgets.QLabel("Недавние проекты")
        label.setObjectName("welcomeSectionTitle")
        header.addWidget(label)
        separator = QtWidgets.QFrame()
        separator.setObjectName("welcomeRule")
        separator.setFixedHeight(1)
        header.addSpacing(scale_px(10))
        header.addWidget(separator, 1)
        sl.addLayout(header)
        self.recent_container = QtWidgets.QWidget()
        self.recent_layout = QtWidgets.QVBoxLayout(self.recent_container)
        self.recent_layout.setContentsMargins(0, 0, 0, 0)
        self.recent_layout.setSpacing(scale_px(2))
        self.recent_layout.addStretch()
        sl.addWidget(self.recent_container)
        self.empty_recent = QtWidgets.QLabel("Здесь появятся открытые проекты")
        self.empty_recent.setObjectName("welcomeMuted")
        self.empty_recent.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.empty_recent.setMinimumHeight(scale_px(64))
        sl.addWidget(self.empty_recent)
        column.addWidget(section)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.on_ui_scale_changed()

    def on_ui_scale_changed(self, scale=None):
        compact = self.width() < scale_px(610)
        self.banner.setMinimumHeight(scale_px(166 if compact else 234))
        self.brand.set_compact(compact)
        self.commands_button.setText("Команды" if compact else "Палитра команд    Ctrl+Shift+P")
        horizontal = QtWidgets.QBoxLayout.Direction.LeftToRight
        vertical = QtWidgets.QBoxLayout.Direction.TopToBottom
        self.actions.setDirection(vertical if compact else horizontal)
        for card in self.get_cards().values():
            card.compact = compact
            layout = card.layout()
            layout.setDirection(QtWidgets.QBoxLayout.Direction.RightToLeft if compact else vertical)
            layout.setContentsMargins(scale_px(48 if compact else 15), scale_px(12), scale_px(15), scale_px(12))
            layout.setSpacing(scale_px(8 if compact else 14))
            layout.setStretch(1, 1 if compact else 0)
            card.shortcut_label.setVisible(self.width() >= scale_px(342))
        for label in self.recent_container.findChildren(QtWidgets.QLabel, "welcomeProjectTime"):
            label.setVisible(self.width() >= scale_px(430))

    def _open_commands(self):
        show = getattr(self.window(), "show_command_palette", None)
        if show:
            show()

    def create_action_card(self, title, shortcut, symbol):
        card = AnimatedCard(has_accent_bar=False)
        card.setObjectName('welcomeAction')
        card.setAccessibleName(title)
        card.symbol = symbol
        layout = QtWidgets.QVBoxLayout(card)
        layout.setContentsMargins(15, 12, 15, 12)
        layout.setSpacing(14)
        key = QtWidgets.QLabel(shortcut)
        key.setObjectName("welcomeShortcut")
        key.setMinimumHeight(scale_px(26))
        card.shortcut_label = key
        layout.addWidget(key, 0, QtCore.Qt.AlignmentFlag.AlignRight)
        card.title_label = QtWidgets.QLabel(title)
        card.title_label.setObjectName("welcomeActionTitle")
        card.title_label.setWordWrap(True)
        card.title_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
        layout.addWidget(card.title_label)
        for label in (key, card.title_label):
            label.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        return card

    def _project_card(self, project):
        card = AnimatedCard(has_accent_bar=True)
        card.setObjectName('welcomeProject')
        layout = QtWidgets.QHBoxLayout(card)
        layout.setContentsMargins(scale_px(54), scale_px(8), scale_px(12), scale_px(8))
        card.setAccessibleName(project.get_display_name())

        name = FittedLabel("welcomeProjectName", project.get_display_name())
        name.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        path = FittedLabel("welcomeProjectPath", project.root_path, middle=True)
        card.setToolTip(project.root_path)
        path.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        info = QtWidgets.QVBoxLayout()
        info.setSpacing(2)
        info.addWidget(name)
        info.addWidget(path)
        layout.addLayout(info, 1)

        opened = QtWidgets.QLabel(project.get_last_opened_display())
        opened.setObjectName("welcomeProjectTime")
        opened.setVisible(self.width() >= scale_px(430))
        opened.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(opened)

        card.clicked.connect(lambda p=project: self.recent_project_requested.emit(p))
        card.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        def _on_custom_menu(pos, p=project, c=card):
            menu = QtWidgets.QMenu(c)
            open_act = menu.addAction("Открыть проект")
            del_act = menu.addAction("Удалить из недавних")
            chosen = menu.exec(c.mapToGlobal(pos))
            if chosen == open_act:
                self.recent_project_requested.emit(p)
            elif chosen == del_act:
                project_manager.delete_project(p.root_path)
                self.refresh_recent_projects()
        card.customContextMenuRequested.connect(_on_custom_menu)
        return card


    def refresh_recent_projects(self):
        while self.recent_layout.count() > 1:
            item = self.recent_layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        projects = project_manager.get_recent_projects(8)
        for project in projects:
            self.recent_layout.insertWidget(self.recent_layout.count() - 1, self._project_card(project))
        self.empty_recent.setVisible(not projects)
        self.recent_container.setVisible(bool(projects))

    def showEvent(self, event):
        """Stagger the action cards in the first time the page appears."""
        super().showEvent(event)
        if getattr(self, "_cards_animated", False):
            return
        self._cards_animated = True
        cards = [self.open_project_card, self.new_file_card, self.open_file_card]
        cards = [c for c in cards if c is not None]
        if not cards:
            return
        try:
            from widgets.animations import stagger, fade_in, DURATION
            stagger(cards, 55, lambda card: fade_in(card, duration=DURATION["normal"]))
        except Exception:
            pass

    def set_recent_files(self, files):
        self.recent_files = list(files or [])

    def apply_styles(self):
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        for card in (getattr(self, 'open_project_card', None), getattr(self, 'new_file_card', None),
                     getattr(self, 'open_file_card', None)):
            if card is not None:
                card.reset_hover()

    def retranslateUi(self):
        self.new_file_card.title_label.setText('Новый файл')
        self.open_file_card.title_label.setText('Открыть файл')
        self.open_project_card.title_label.setText('Открыть проект')

    def connect_signals(self, new_file_handler, open_file_handler, open_project_handler=None):
        self.new_file_card.clicked.connect(new_file_handler)
        self.open_file_card.clicked.connect(open_file_handler)
        if open_project_handler:
            self.open_project_card.clicked.connect(open_project_handler)

    def get_cards(self):
        return {'new_file': self.new_file_card, 'open_file': self.open_file_card, 'open_project': self.open_project_card}
