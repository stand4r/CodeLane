"""Visible list of project chats with quick switching and creation."""
from ui.designer import designer_form

from PyQt6 import QtCore, QtWidgets


def _relative_stamp(stamp: str) -> str:
    """Human date for a session card: «сегодня 14:32», «вчера», «12.05»."""
    if not stamp:
        return ""
    try:
        previous = QtCore.QDateTime.fromString(stamp, QtCore.Qt.DateFormat.ISODate)
        if not previous.isValid():
            previous = QtCore.QDateTime.fromString(stamp, "yyyy-MM-dd HH:mm:ss")
        if not previous.isValid():
            return stamp
    except (TypeError, ValueError):
        return stamp
    now = QtCore.QDateTime.currentDateTime()
    days = previous.date().daysTo(now.date())
    if days == 0:
        return "сегодня " + previous.toString("HH:mm")
    if days == 1:
        return "вчера " + previous.toString("HH:mm")
    if previous.date().year() == now.date().year():
        return previous.toString("dd.MM")
    return previous.toString("dd.MM.yy")


@designer_form
class _ElidedLabel(QtWidgets.QLabel):
    """Single-line label that shortens its text instead of widening the card."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self._full = str(text)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,
                           QtWidgets.QSizePolicy.Policy.Preferred)
        super().setText(self._full)

    def elide_to(self, width: int) -> None:
        """Shorten the text to the room the card really gives to the label."""
        width = max(0, int(width))
        shortened = self.fontMetrics().elidedText(
            self._full, QtCore.Qt.TextElideMode.ElideRight, width) if width else self._full
        if shortened != super().text():
            super().setText(shortened)


@designer_form
class _ChatCard(QtWidgets.QFrame):
    """One chat row: title on top, message count and date underneath."""

    def __init__(self, title: str, meta: str, active: bool) -> None:
        super().__init__()
        self.setObjectName("chatSessionCard")
        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(8, 5, 8, 5)
        box.setSpacing(1)
        self.title = _ElidedLabel(title)
        self.title.setObjectName("chatSessionCardTitle")
        self.meta = QtWidgets.QLabel(meta)
        self.meta.setObjectName("chatSessionCardMeta")
        for label in (self.title, self.meta):
            label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            # Clicks stay with the list so itemClicked/itemActivated keep working.
            label.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            box.addWidget(label)
        self.set_active(active)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        margins = self.layout().contentsMargins()
        self.title.elide_to(self.width() - margins.left() - margins.right())

    def set_active(self, active: bool) -> None:
        for widget in (self, self.title):
            widget.setProperty("active", "true" if active else "false")
            widget.style().unpolish(widget)
            widget.style().polish(widget)


@designer_form
class ChatSessionsWidget(QtWidgets.QWidget):
    """Every saved conversation of the current project in one compact list.

    Sits under the progress and delayed-task blocks so a new chat can be
    started and reopened without the agent context menu.
    """

    def __init__(self, panel, parent=None):
        super().__init__(parent)
        self.setObjectName("chatSessionsPanel")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self._panel = panel

        layout = QtWidgets.QVBoxLayout(self)
        # No right inset: the "+" must line up vertically with the "+" of the
        # delayed-task block above; the list keeps its own 3 px side padding.
        layout.setContentsMargins(0, 6, 0, 2)
        layout.setSpacing(4)

        header = QtWidgets.QHBoxLayout()
        header.setSpacing(6)
        title = QtWidgets.QLabel("Чаты проекта")
        title.setObjectName("chatSessionsTitle")
        header.addWidget(title)
        header.addStretch()
        self.new_button = QtWidgets.QToolButton()
        self.new_button.setObjectName("chatSessionsNew")
        self.new_button.setText("+")
        self.new_button.setFixedSize(22, 22)
        self.new_button.setToolTip("Новый чат проекта")
        self.new_button.clicked.connect(self.start_chat)
        header.addWidget(self.new_button)
        layout.addLayout(header)

        self.list = QtWidgets.QListWidget()
        self.list.setObjectName("chatSessionsList")
        self.list.setMaximumHeight(132)
        self.list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.viewport().installEventFilter(self)
        self.list.setToolTip("Клик открывает чат, правый клик — удалить")
        self.list.itemClicked.connect(self._activate)
        self.list.itemActivated.connect(self._activate)
        self.list.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        layout.addWidget(self.list)

        self.empty_label = QtWidgets.QLabel("Чатов пока нет — нажмите +")
        self.empty_label.setObjectName("chatSessionsEmpty")
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)

        changed = getattr(panel, "sessions_changed", None)
        if changed is not None and hasattr(changed, "connect"):
            changed.connect(self.refresh)
        self.refresh()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if watched is self.list.viewport() and event.type() == QtCore.QEvent.Type.Resize:
            self._fit_cards()
        return super().eventFilter(watched, event)

    def _fit_cards(self) -> None:
        """Give every card the width of the list so titles can be elided."""
        width = self.list.viewport().width() - 2
        if width <= 0:
            return
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item is not None:
                item.setSizeHint(QtCore.QSize(width, 40))

    # -- data -----------------------------------------------------------
    def refresh(self) -> None:
        """Rebuild the list from the project's session index."""
        panel = self._panel
        if panel is None:
            return
        active_id = str(getattr(panel, "_active_session_id", "") or "")
        try:
            records = panel._read_session_index()
        except Exception:
            records = []
        self.list.blockSignals(True)
        try:
            self.list.clear()
            current = None
            position = 0
            for record in records:
                if not isinstance(record, dict):
                    continue
                session_id = str(record.get("id") or "")
                if not session_id:
                    continue
                # Cards are numbered by their place in the list ("Чат 1",
                # "Чат 2", …) instead of repeating the first user message.
                position += 1
                label = f"Чат {position}"
                messages = record.get("messages")
                count = len(messages) if isinstance(messages, list) else 0
                stamp = str(record.get("updated_at") or "")
                meta = " · ".join(
                    part for part in (_relative_stamp(stamp),
                                      f"{count} сообщ." if count else "")
                    if part)
                item = QtWidgets.QListWidgetItem()
                item.setData(QtCore.Qt.ItemDataRole.UserRole, session_id)
                # The card paints the text, so keep the plain text only for
                # accessibility and for the tooltip.
                item.setData(QtCore.Qt.ItemDataRole.AccessibleTextRole,
                             f"{label} — {meta}" if meta else label)
                if stamp:
                    item.setToolTip(f"{label}\n{stamp}")
                item.setSizeHint(QtCore.QSize(self.list.viewport().width() - 2, 40))
                self.list.addItem(item)
                self.list.setItemWidget(item, _ChatCard(label, meta or "Без сообщений",
                                                       session_id == active_id))
                if session_id == active_id:
                    current = item
            self.list.setCurrentItem(current)
            self.empty_label.setVisible(not records)
        finally:
            self.list.blockSignals(False)

    def start_chat(self) -> None:
        panel = self._panel
        if panel is None or getattr(panel, "busy", False):
            return
        panel.clear_conversation()
        self.refresh()

    def _activate(self, item) -> None:
        if item is None:
            return
        session_id = str(item.data(QtCore.Qt.ItemDataRole.UserRole) or "")
        panel = self._panel
        if not session_id or panel is None or getattr(panel, "busy", False):
            return
        if session_id == str(getattr(panel, "_active_session_id", "") or ""):
            return
        panel.switch_chat_session(session_id)
        self.refresh()

    def _menu(self, position) -> None:
        item = self.list.itemAt(position)
        panel = self._panel
        if item is None or panel is None:
            return
        session_id = str(item.data(QtCore.Qt.ItemDataRole.UserRole) or "")
        active_id = str(getattr(panel, "_active_session_id", "") or "")
        menu = QtWidgets.QMenu(self.list)
        open_action = menu.addAction("Открыть чат")
        open_action.triggered.connect(lambda: self._activate(item))
        delete_action = menu.addAction("Удалить чат")
        delete_action.setEnabled(bool(session_id) and session_id != active_id)
        delete_action.triggered.connect(lambda: self._delete(session_id))
        menu.exec(self.list.viewport().mapToGlobal(position))

    def _delete(self, session_id: str) -> None:
        panel = self._panel
        delete = getattr(panel, "delete_chat_session", None) if panel is not None else None
        if callable(delete):
            delete(session_id)
        self.refresh()
