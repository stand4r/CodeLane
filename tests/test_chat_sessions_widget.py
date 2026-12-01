"""Список чатов проекта: карточки вместо строк таблицы."""
import pytest


class _FakePanel:
    """Минимальная замена панели агента для виджета списка чатов."""

    def __init__(self, records):
        from PyQt6 import QtCore

        class _Signal(QtCore.QObject):
            def __init__(self):
                super().__init__()
                self.slots = []

            def connect(self, slot):
                self.slots.append(slot)

            def emit(self):
                for slot in self.slots:
                    slot()

        self.sessions_changed = _Signal()
        self.records = records
        self._active_session_id = ""
        self.busy = False
        self.cleared = 0
        self.deleted = []

    def _read_session_index(self):
        return self.records

    def clear_conversation(self):
        self.cleared += 1

    def switch_chat_session(self, session_id):
        self._active_session_id = session_id

    def delete_chat_session(self, session_id):
        self.deleted.append(session_id)
        self.records = [row for row in self.records if row["id"] != session_id]


@pytest.fixture
def chats(tmp_path, monkeypatch):
    from PyQt6 import QtWidgets

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from utils.settings_manager import get_settings_manager, init_settings_manager

    try:
        get_settings_manager()
    except RuntimeError:
        init_settings_manager(str(tmp_path / "settings.json"))
    from widgets.ChatSessionsWidget import ChatSessionsWidget

    panel = _FakePanel([
        {"id": "s1", "title": "Длинный заголовок чата проекта про кеш запросов",
         "updated_at": "2024-05-12T10:00:00", "messages": [{"role": "user"}] * 4},
        {"id": "s2", "title": "Кеш запросов", "updated_at": "", "messages": []},
    ])
    widget = ChatSessionsWidget(panel)
    widget.resize(280, 200)
    yield Simple(widget=widget, panel=panel, app=app)
    widget.deleteLater()


class Simple:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


def test_chat_list_numbers_cards_by_position(chats):
    """Карточки называются «Чат 1», «Чат 2», … по порядку списка."""
    widget = chats.widget
    assert widget.list.count() == 2
    first = widget.list.itemWidget(widget.list.item(0))
    second = widget.list.itemWidget(widget.list.item(1))
    assert first.objectName() == "chatSessionCard"
    assert first.title.text() == "Чат 1"
    assert second.title.text() == "Чат 2"
    assert "сообщ." in first.meta.text()
    # the long first message of the chat never leaks into the card or tooltip
    assert widget.list.item(0).toolTip().startswith("Чат 1")
    assert "Длинный заголовок" not in widget.list.item(0).toolTip()


def test_active_chat_is_highlighted_and_switching_refreshes(chats):
    widget, panel = chats.widget, chats.panel
    panel._active_session_id = "s2"
    widget.refresh()
    states = [widget.list.itemWidget(widget.list.item(row)).property("active")
              for row in range(widget.list.count())]
    assert states == ["false", "true"]  # QSS attribute selectors compare strings
    assert widget.list.currentItem() is widget.list.item(1)

    widget._activate(widget.list.item(0))
    assert panel._active_session_id == "s1"
    again = [widget.list.itemWidget(widget.list.item(row)).property("active")
             for row in range(widget.list.count())]
    assert again == ["true", "false"]


def test_new_chat_clears_the_conversation_and_delete_removes_the_card(chats):
    widget, panel = chats.widget, chats.panel
    widget.new_button.click()
    assert panel.cleared == 1
    widget._delete("s1")
    assert panel.deleted == ["s1"]
    assert widget.list.count() == 1
    widget._delete("s2")
    assert widget.list.count() == 0
    assert widget.empty_label.isVisibleTo(widget)
