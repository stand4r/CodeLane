from ui.designer import designer_form
from PyQt6 import QtCore, QtGui, QtWidgets
from design.brand_mark import KvelyraLockup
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
            symbol = QtCore.QRect(10, (self.height() - 20) // 2, 20, 20)
            ink = self.cardAccent if p else self.palette().windowText().color()
        else:
            symbol = QtCore.QRect(14, 14, 24, 24)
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
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(24, 42, 24, 24)
        content = QtWidgets.QWidget(self)
        content.setObjectName('welcomeContent')
        content.setMaximumWidth(760)
        row = QtWidgets.QHBoxLayout()
        root.addLayout(row, 1)
        row.addStretch(1)
        row.addWidget(content, 20)
        row.addStretch(1)
        column = QtWidgets.QVBoxLayout(content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(24)

        brand = KvelyraLockup(content)
        heading = QtWidgets.QHBoxLayout()
        heading.addWidget(brand)
        heading.addStretch()
        command = QtWidgets.QPushButton("Палитра команд    Ctrl+Shift+P")
        command.setObjectName("welcomeCommands")
        command.setToolTip("Палитра команд (Ctrl+Shift+P)")
        self.commands_button = command
        command.setIcon(line_icon("terminal"))
        command.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        command.clicked.connect(self._open_commands)
        heading.addWidget(command)
        column.addLayout(heading)

        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(10)
        self.open_project_card = self.create_action_card('Открыть проект', 'Ctrl+Shift+O', 'folder')
        self.new_file_card = self.create_action_card('Новый файл', 'Ctrl+N', 'new-file')
        self.open_file_card = self.create_action_card('Открыть файл', 'Ctrl+O', 'file')
        actions.addWidget(self.open_project_card, 1)
        actions.addWidget(self.new_file_card, 1)
        actions.addWidget(self.open_file_card, 1)
        column.addLayout(actions)

        section = QtWidgets.QFrame()
        section.setObjectName('welcomeRecentSection')
        sl = QtWidgets.QVBoxLayout(section)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(10)
        header = QtWidgets.QHBoxLayout()
        label = QtWidgets.QLabel('Недавние проекты')
        label.setObjectName('welcomeSectionTitle')
        header.addWidget(label); header.addStretch()
        sl.addLayout(header)

        self.recent_scroll = QtWidgets.QScrollArea()
        self.recent_scroll.setWidgetResizable(True)
        self.recent_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.recent_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.recent_scroll.setMinimumHeight(0)
        self.recent_container = QtWidgets.QWidget()
        self.recent_layout = QtWidgets.QVBoxLayout(self.recent_container)
        self.recent_layout.setContentsMargins(0, 0, 0, 0)
        self.recent_layout.setSpacing(1)
        self.recent_layout.addStretch()
        self.recent_scroll.setWidget(self.recent_container)
        sl.addWidget(self.recent_scroll, 1)
        column.addWidget(section)

        self.empty_recent = QtWidgets.QLabel('Нет недавних проектов')
        self.empty_recent.setObjectName('welcomeMuted')
        self.empty_recent.setVisible(False)
        sl.addWidget(self.empty_recent)
        column.addStretch(1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = event.size().width() < 570
        self.commands_button.setText("Команды" if compact else "Палитра команд    Ctrl+Shift+P")
        for card in self.get_cards().values():
            label = card.shortcut_label
            label.setVisible(not compact)
            card.layout().setContentsMargins(14, 50 if compact else 12, 14, 14)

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
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(12)
        key = QtWidgets.QLabel(shortcut)
        key.setObjectName("welcomeShortcut")
        key.setMinimumHeight(26)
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
        layout.setContentsMargins(42, 8, 12, 8)
        card.setAccessibleName(project.get_display_name())

        name = QtWidgets.QLabel(project.get_display_name())
        name.setObjectName('welcomeProjectName')
        name.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        path = QtWidgets.QLabel(project.root_path)
        path.setObjectName('welcomeProjectPath')
        path.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        card.setToolTip(project.root_path)
        path.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        info = QtWidgets.QVBoxLayout()
        info.setSpacing(2)
        info.addWidget(name)
        info.addWidget(path)
        layout.addLayout(info, 1)

        opened = QtWidgets.QLabel(project.get_last_opened_display())
        opened.setObjectName('welcomeProjectTime')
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
            if item.widget(): item.widget().deleteLater()
        projects = project_manager.get_recent_projects(8)
        for project in projects:
            self.recent_layout.insertWidget(self.recent_layout.count() - 1, self._project_card(project))
        self.recent_scroll.setMaximumHeight(min(310, self.recent_layout.sizeHint().height()))
        self.empty_recent.setVisible(not projects)
        self.recent_scroll.setVisible(bool(projects))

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
