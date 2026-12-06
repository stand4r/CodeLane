"""Repeated panel toggles must settle immediately, even under rapid input."""

from types import MethodType, SimpleNamespace

from PyQt6 import QtCore, QtWidgets

from app import main_window


class _TerminalPane(QtWidgets.QWidget):
    def set_current_tab(self, _name):
        pass

    def get_terminal(self):
        return None


def test_terminal_toggle_can_reverse_without_waiting(qtbot, monkeypatch):
    monkeypatch.setattr(
        main_window, "get_settings_manager",
        lambda: SimpleNamespace(get_all_settings=lambda: {"terminal_panel_height": 240}),
    )
    splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
    splitter.addWidget(QtWidgets.QWidget())
    pane = _TerminalPane()
    splitter.addWidget(pane)
    qtbot.addWidget(splitter)
    splitter.resize(800, 600)
    splitter.show()
    pane.hide()
    activity = SimpleNamespace(sync_special_state=lambda **_kwargs: None)
    window = SimpleNamespace(
        console_widget=pane, editor_splitter=splitter, terminal_visible=False,
        activity_bar=activity, _terminal_anim=None,
        _terminal_min_height=lambda: 168,
        _is_settings_tab_open=lambda: False,
    )
    window._on_terminal_hide_finished = MethodType(main_window.ModernMainWindow._on_terminal_hide_finished, window)
    window._on_terminal_show_finished = MethodType(main_window.ModernMainWindow._on_terminal_show_finished, window)
    toggle = MethodType(main_window.ModernMainWindow.toggle_terminal, window)

    toggle()
    assert window.terminal_visible and not pane.isHidden()
    toggle()
    assert not window.terminal_visible and pane.isHidden()
    toggle()
    assert window.terminal_visible and not pane.isHidden()


def test_sidebar_toggle_can_reverse_without_waiting(qtbot, monkeypatch):
    monkeypatch.setattr(
        main_window, "get_settings_manager",
        lambda: SimpleNamespace(get_setting=lambda _key, _default=None: 280),
    )
    splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
    pane = QtWidgets.QWidget()
    splitter.addWidget(pane)
    splitter.addWidget(QtWidgets.QWidget())
    qtbot.addWidget(splitter)
    splitter.resize(800, 600)
    splitter.show()
    visuals = []
    window = SimpleNamespace(
        workspace_splitter=splitter, side_panel=pane, sidebar_visible=True,
        activity_bar=SimpleNamespace(set_active_visual=visuals.append),
        _activate_first_visible_panel=lambda: None,
    )
    toggle = MethodType(main_window.ModernMainWindow.toggle_sidebar, window)

    toggle()
    assert not window.sidebar_visible and pane.isHidden()
    toggle()
    assert window.sidebar_visible and not pane.isHidden()


def test_visible_terminal_transition_relayouts_only_once(qtbot, monkeypatch):
    monkeypatch.setattr(
        main_window, "get_settings_manager",
        lambda: SimpleNamespace(get_all_settings=lambda: {"terminal_panel_height": 240}),
    )

    class CountingSplitter(QtWidgets.QSplitter):
        def __init__(self):
            super().__init__(QtCore.Qt.Orientation.Vertical)
            self.calls = 0

        def setSizes(self, sizes):
            self.calls += 1
            super().setSizes(sizes)

    class Window(QtWidgets.QMainWindow):
        toggle_terminal = main_window.ModernMainWindow.toggle_terminal
        _on_terminal_hide_finished = main_window.ModernMainWindow._on_terminal_hide_finished
        _on_terminal_show_finished = main_window.ModernMainWindow._on_terminal_show_finished
        _terminal_min_height = lambda self: 168
        _is_settings_tab_open = lambda self: False

    window = Window()
    splitter = CountingSplitter()
    splitter.addWidget(QtWidgets.QWidget())
    pane = _TerminalPane()
    splitter.addWidget(pane)
    window.setCentralWidget(splitter)
    window.editor_splitter = splitter
    window.console_widget = pane
    window.terminal_visible = False
    window.activity_bar = SimpleNamespace(sync_special_state=lambda **_kwargs: None)
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()
    pane.hide()

    window.toggle_terminal()
    assert splitter.calls == 1
    assert window.terminal_visible
    assert window._terminal_overlay is not None
    qtbot.wait(80)
    assert splitter.calls == 1
    window.toggle_terminal()
    assert splitter.calls == 2
    assert not window.terminal_visible


def test_visible_sidebar_transition_relayouts_only_once(qtbot, monkeypatch):
    monkeypatch.setattr(
        main_window, "get_settings_manager",
        lambda: SimpleNamespace(get_setting=lambda _key, _default=None: 280),
    )

    class CountingSplitter(QtWidgets.QSplitter):
        def __init__(self):
            super().__init__(QtCore.Qt.Orientation.Horizontal)
            self.calls = 0

        def setSizes(self, sizes):
            self.calls += 1
            super().setSizes(sizes)

    class Window(QtWidgets.QMainWindow):
        toggle_sidebar = main_window.ModernMainWindow.toggle_sidebar
        _activate_first_visible_panel = lambda self: None

    window = Window()
    splitter = CountingSplitter()
    pane = QtWidgets.QWidget()
    splitter.addWidget(pane)
    splitter.addWidget(QtWidgets.QWidget())
    window.setCentralWidget(splitter)
    window.workspace_splitter = splitter
    window.side_panel = pane
    window.sidebar_visible = True
    window.activity_bar = SimpleNamespace(set_active_visual=lambda _value: None)
    qtbot.addWidget(window)
    window.resize(900, 600)
    window.show()

    window.toggle_sidebar()
    assert splitter.calls == 1
    assert not window.sidebar_visible
    assert window._sidebar_overlay is not None
    qtbot.wait(80)
    assert splitter.calls == 1
    window.toggle_sidebar()
    assert splitter.calls == 2
    assert window.sidebar_visible
