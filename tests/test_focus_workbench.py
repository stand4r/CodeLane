"""Regression tests for the editor-first layout and right side tools."""
from types import SimpleNamespace

import pytest
from PyQt6 import QtWidgets


def test_quick_prompt_keeps_existing_draft_and_attachments(qtbot):
    from widgets.FocusWorkbench import AgentPrompt

    window = QtWidgets.QWidget()
    qtbot.addWidget(window)
    field = QtWidgets.QPlainTextEdit(window)
    sent = []
    window.ai_panel = SimpleNamespace(input=field, _attachments=[], isVisible=lambda: True,
                                      send_message=lambda: sent.append(field.toPlainText()))
    window.show_ai_agent = lambda: prompt.transfer()
    prompt = AgentPrompt(window)
    field.setPlainText("Черновик")
    prompt.query.setText("Вопрос")
    prompt.submit()
    assert field.toPlainText() == "Черновик\nВопрос"
    assert prompt.query.text() == "" and not sent
    field.clear()
    window.ai_panel._attachments.append("notes.md")
    prompt.query.setText("Ещё вопрос")
    prompt.submit()
    assert not sent
    field.clear()
    window.ai_panel._attachments.clear()
    prompt.query.setText("Проверить")
    prompt.submit()
    assert sent == ["Проверить"]


def test_git_branch_hint_resets_without_starting_git(qtbot, tmp_path, monkeypatch):
    from widgets.GitPanel import GitPanel

    panel = GitPanel()
    qtbot.addWidget(panel)
    hints = []
    panel.branch_hint.connect(hints.append)
    monkeypatch.setattr(panel, "refresh", lambda: pytest.fail("hidden panel ran Git"))
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/feat/editor\n", encoding="utf-8")
    panel.set_root(tmp_path)
    panel.set_root(None)
    assert hints == ["feat/editor", ""]


def test_editor_status_moves_between_tabs_and_keeps_encoding(qtbot):
    from widgets.ActivityBar import ActivityBar
    from widgets.QCodeEditor import ModernCodeEditor

    bar = ActivityBar()
    qtbot.addWidget(bar)
    editors = [ModernCodeEditor(language="Python") for _ in range(2)]
    for editor in editors:
        qtbot.addWidget(editor)
    first, second = editors
    first._text_file_format = SimpleNamespace(encoding="cp1251")
    first.update_status_bar()
    bar.bind_editor(first)
    assert "CP1251" in first.status_bar.text()
    assert first.status_bar_frame.parentWidget() is bar
    assert not first.status_bar_frame.findChildren(QtWidgets.QToolButton)
    bar.bind_editor(second)
    assert first.status_bar_frame.parentWidget() is first
    assert second.status_bar_frame.parentWidget() is bar
    bar.bind_editor(None)
    assert second.status_bar_frame.parentWidget() is second


def test_diff_colors_reset_when_switching_files(qtbot):
    from widgets.FocusWorkbench import highlight_patch

    view = QtWidgets.QPlainTextEdit()
    qtbot.addWidget(view)
    view.setPlainText("@@ -1 +1 @@\n-old\n+new\n unchanged")
    highlight_patch(view)
    assert len(view.extraSelections()) == 3
    view.setPlainText("no changes")
    highlight_patch(view)
    assert not view.extraSelections()


def test_only_current_group_displays_run_controls(qtbot):
    from widgets.EditorRunControls import EditorRunControls

    stack = QtWidgets.QStackedWidget()
    qtbot.addWidget(stack)
    window = SimpleNamespace(current_project="demo")
    for _ in range(2):
        group = QtWidgets.QTabWidget(stack)
        stack.addWidget(EditorRunControls(window, group, stack))
    stack.show()
    for active in (0, 1, 0):
        stack.setCurrentIndex(active)
        for i in range(stack.count()):
            stack.widget(i).refresh()
            assert stack.widget(i).isVisible() == (i == active)


def test_data_toolbar_scrolls_inside_a_narrow_editor_group(qtbot):
    from widgets.FocusWorkbench import toolbar_viewport

    toolbar = QtWidgets.QWidget()
    layout = QtWidgets.QHBoxLayout(toolbar)
    action = QtWidgets.QPushButton("Экспорт")
    action.setMinimumWidth(420)
    layout.addWidget(action)
    area = toolbar_viewport(toolbar)
    qtbot.addWidget(area)
    area.resize(260, 80)
    area.show()
    qtbot.waitUntil(lambda: area.horizontalScrollBar().maximum() > 0)
    assert area.width() == 260
    area.resize(650, 80)
    qtbot.waitUntil(lambda: area.horizontalScrollBar().maximum() == 0)


def test_navigation_has_eight_commands_and_consistent_labels(qtbot):
    from PyQt6.QtCore import Qt
    from widgets.ActivityBar import ActivityBar

    bar = ActivityBar()
    qtbot.addWidget(bar)
    bar.resize(1460, 38)
    bar.show()
    commands = [bar.layout().itemAt(i).widget() for i in range(8)]
    assert [button.text() for button in commands] == [
        "Файлы", "Поиск", "Git", "Терминал", "Задачи", "Сценарии", "Анализаторы", "Настройки"
    ]
    assert not hasattr(bar, "test_button")
    bar.set_badge("todo", 104)
    assert commands[4].text().endswith("99+")
    bar.set_badge("todo", 0)
    assert commands[4].text() == "Задачи"
    for index, key in enumerate(("todo", "scenario", "intelligence", "settings"), 4):
        with qtbot.waitSignal(bar.activity_changed) as event:
            commands[index].click()
        assert event.args == [key]
    for width, style in [(550, Qt.ToolButtonStyle.ToolButtonIconOnly),
                         (1460, Qt.ToolButtonStyle.ToolButtonTextBesideIcon)]:
        bar.resize(width, 38)
        qtbot.waitUntil(lambda: all(button.toolButtonStyle() == style for button in commands))
        assert all(button.isVisible() and not button.icon().isNull() for button in commands)
        assert all(left.geometry().right() < right.x() for left, right in zip(commands, commands[1:]))


def test_prompt_wraps_long_paths_and_copies_literal_markup(qtbot):
    from widgets.AIAgentPanel import _UserBubble

    text = "Открой <a> **путь** " + "имя_" * 40 + ".py"
    prompt = _UserBubble(text, side="out")
    qtbot.addWidget(prompt)
    prompt.show()
    for width in (300, 610, 320):
        prompt.resize(width, 250)
        prompt.apply_width(width)
        qtbot.waitUntil(lambda: prompt.label.verticalScrollBar().maximum() == 0)
        assert prompt.label.horizontalScrollBar().maximum() == 0
        assert prompt.label.text() == prompt.label.toPlainText() == text
        assert prompt.label.document().size().height() > prompt.label.fontMetrics().height()
