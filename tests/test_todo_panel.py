"""Тесты панели задач (``widgets/TodoPanel.py``)."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6 import QtCore, QtWidgets
from core.project_tasks import CodeTaskScanner, Task, TaskAnchor, TaskStore
from widgets.TodoPanel import (
    AnchorChip,
    CheckCircleButton,
    StarButton,
    TaskCardWidget,
    TodoPanel,
)


@pytest.fixture(scope="session")
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication(sys.argv)
    return app


# =============================================================================
# 1. Custom Microsoft To Do Controls Tests
# =============================================================================
def test_check_circle_button(qapp):
    btn = CheckCircleButton(checked=False)
    assert not btn.isChecked()
    btn.click()
    assert btn.isChecked()
    btn.click()
    assert not btn.isChecked()


def test_star_button(qapp):
    star = StarButton(starred=False)
    assert not star.isChecked()
    star.click()
    assert star.isChecked()
    star.click()
    assert not star.isChecked()


# =============================================================================
# 2. TaskCardWidget Tests
# =============================================================================
def test_task_card_signals(qapp):
    task = Task(id="t1", title="Купить кофе", priority="medium", status="todo")
    card = TaskCardWidget(task)

    status_events = []
    card.task_status_changed.connect(lambda tid, status: status_events.append((tid, status)))
    card.check_circle.click()
    assert len(status_events) == 1
    assert status_events[0] == ("t1", "done")

    prio_events = []
    card.task_priority_changed.connect(lambda tid, prio: prio_events.append((tid, prio)))
    card.star_btn.click()
    assert len(prio_events) == 1
    assert prio_events[0] == ("t1", "urgent")


# =============================================================================
# 3. TodoPanel UI & Interaction Tests
# =============================================================================
class DummyEditor:
    def __init__(self, file_path="core/engine.py", line=42, code="# sample"):
        self.file_path = file_path
        self.line = line
        self.code = code

    def get_cursor_line(self):
        return self.line

    def get_code(self):
        return self.code


class DummyMainWindow:
    def __init__(self):
        self._current_editor = DummyEditor()

    def get_current_editor(self):
        return self._current_editor


class AnchoredMainWindow(DummyMainWindow):
    """Окно, которое «видит» место в проекте: объект кода под курсором."""

    def __init__(self, anchor: TaskAnchor | None = None):
        super().__init__()
        self.anchor = anchor or TaskAnchor.for_symbol(
            "src/app.py", "Widget.paint", 7, "method"
        )

    def capture_task_anchor(self):
        return self.anchor


def test_todo_panel_initialization(qapp):
    panel = TodoPanel()
    assert panel.objectName() == "todoPanel"
    assert not hasattr(panel, "search_input")
    assert not hasattr(panel, "_filter_chips")
    assert panel.findChildren(QtWidgets.QPushButton, "msFilterIcon") == []
    assert panel.cards_container is not None


def test_todo_panel_quick_add(qapp):
    main_win = DummyMainWindow()
    with tempfile.TemporaryDirectory() as td:
        panel = TodoPanel(main_window=main_win)
        panel.set_project(td)

        # 1. Normal task
        panel.input_task_title.setText("Подготовить релиз")
        panel._create_quick_task()

        assert len(panel.task_store.tasks) == 1
        t1 = panel.task_store.tasks[0]
        assert t1.title == "Подготовить релиз"
        assert t1.priority == "medium"
        assert panel.input_task_title.text() == ""

        # 2. Starred task
        panel.input_task_title.setText("Исправить баг в парсере")
        panel.add_star_btn.setChecked(True)
        panel._create_quick_task()

        assert len(panel.task_store.tasks) == 2
        t2 = next((t for t in panel.task_store.tasks if t.title == "Исправить баг в парсере"), None)
        assert t2 is not None
        assert t2.priority == "urgent"
        assert t2.file == ""
        assert t2.line == 0


def test_todo_panel_lists_every_task(qapp):
    with tempfile.TemporaryDirectory() as td:
        panel = TodoPanel()
        panel.set_project(td)

        panel.task_store.add("Срочная задача", priority="urgent")
        panel.task_store.add("В работе задача", priority="medium")
        doing = panel.task_store.tasks[-1]
        panel.task_store.set_status(doing.id, "doing")
        done = panel.task_store.add("Выполненная задача", priority="low")
        panel.task_store.set_status(done.id, "done")
        panel._render_tasks()

        titles = [card.task.title for card in panel.cards_container.findChildren(TaskCardWidget)]
        assert titles == ["В работе задача", "Срочная задача", "Выполненная задача"]


def test_todo_panel_loads_saved_project_tasks(qapp, tmp_path):
    import json

    state_dir = tmp_path / ".kvelyra"
    state_dir.mkdir()
    (state_dir / "tasks.json").write_text(json.dumps({
        "version": 1,
        "tasks": [{"id": "saved-task", "title": "Сохранённая задача", "status": "todo"}],
    }, ensure_ascii=False), encoding="utf-8")
    panel = TodoPanel()
    counts = []
    panel.task_count_changed.connect(lambda count, urgent: counts.append(count))

    panel.set_project(tmp_path)

    assert [card.task.title for card in panel.cards_container.findChildren(TaskCardWidget)] == ["Сохранённая задача"]
    assert counts[-1] == 1


def test_todo_panel_search_removed(qapp):
    with tempfile.TemporaryDirectory() as td:
        panel = TodoPanel()
        panel.set_project(td)

        assert not hasattr(panel, "search_input")
        assert not hasattr(panel, "_on_search_changed")
        assert not hasattr(panel, "_set_filter")

        first = panel.task_store.add("Оптимизировать UI рендер")
        panel.task_store.add("Написать документацию")
        panel.task_store.set_status(first.id, "done")
        panel._render_tasks()

        titles = [card.task.title for card in panel.cards_container.findChildren(TaskCardWidget)]
        assert titles == ["Написать документацию", "Оптимизировать UI рендер"]


def test_todo_panel_collapsible_completed(qapp):
    with tempfile.TemporaryDirectory() as td:
        panel = TodoPanel()
        panel.set_project(td)

        t = panel.task_store.add("Готовая задача")
        panel.task_store.set_status(t.id, "done")
        panel._render_tasks()

        assert panel.completed_collapsed is False
        panel._toggle_completed_section()
        assert panel.completed_collapsed is True
        panel._toggle_completed_section()
        assert panel.completed_collapsed is False


def test_todo_panel_location_jump_signal(qapp):
    with tempfile.TemporaryDirectory() as td:
        panel = TodoPanel()
        panel.set_project(td)

        rel_path = "src/main.py"
        file_path = os.path.join(td, rel_path)
        Path(file_path).parent.mkdir(parents=True, exist_ok=True)
        Path(file_path).write_text("pass\n", encoding="utf-8")
        panel.task_store.add("Задача с привязкой", file=rel_path, line=77)
        panel._render_tasks()

        jumped = []
        panel.open_location_requested.connect(lambda f, l: jumped.append((f, l)))

        anchor = panel.task_store.tasks[0].anchor
        panel._jump_to_task_anchor(anchor)
        assert len(jumped) == 1
        assert jumped[0] == (str(Path(file_path).resolve()), 77)


def test_todo_panel_live_badge_signal(qapp):
    with tempfile.TemporaryDirectory() as td:
        panel = TodoPanel()
        badges = []
        panel.task_count_changed.connect(lambda cnt, urg: badges.append((cnt, urg)))

        panel.set_project(td)
        panel.task_store.add("Обычная задача", priority="medium")
        panel._render_tasks()

        assert len(badges) >= 1
        last_count, last_urgent = badges[-1]
        assert last_count == 1
        assert last_urgent is False

        panel.task_store.add("Срочная задача", priority="urgent")
        panel._render_tasks()
        last_count, last_urgent = badges[-1]
        assert last_count == 2
        assert last_urgent is True


# =============================================================================
# 4. Метки задач по проекту
# =============================================================================
def test_todo_panel_anchor_hint_and_pin(qapp):
    with tempfile.TemporaryDirectory() as td:
        panel = TodoPanel(main_window=AnchoredMainWindow())
        panel.set_project(td)

        assert "Widget.paint" in panel.anchor_hint.text()
        assert "app.py:7" in panel.anchor_hint.text()

        panel.btn_pin.setChecked(False)
        assert "Без привязки" in panel.anchor_hint.text()

        panel.btn_pin.setChecked(True)
        panel.input_task_title.setText("Починить отрисовку виджета")
        panel._create_quick_task()

        task = panel.task_store.tasks[0]
        assert task.has_anchor
        assert task.anchor.kind == "symbol"
        assert task.anchor.symbol == "Widget.paint"
        assert task.file == "src/app.py" and task.line == 7


def test_todo_panel_without_pin_creates_task_without_mark(qapp):
    with tempfile.TemporaryDirectory() as td:
        panel = TodoPanel(main_window=AnchoredMainWindow())
        panel.set_project(td)
        panel.btn_pin.setChecked(False)
        panel.input_task_title.setText("Задача без метки")
        panel._create_quick_task()

        task = panel.task_store.tasks[0]
        assert not task.has_anchor
        assert task.file == "" and task.line == 0


def test_todo_panel_card_shows_anchor_chip(qapp):
    with tempfile.TemporaryDirectory() as td:
        panel = TodoPanel(main_window=AnchoredMainWindow())
        panel.set_project(td)
        panel.task_store.add(
            "Задача с меткой",
            anchor=TaskAnchor.for_symbol("src/app.py", "Widget.paint", 7, "method"),
        )
        panel._render_tasks()

        card = panel.cards_container.findChildren(TaskCardWidget)[0]
        chip = card.findChild(AnchorChip)
        assert chip is not None
        assert "Widget.paint" in chip.text()
        assert "app.py:7" in chip.text()
        assert not chip.isHidden()

        jumped = []
        panel.open_location_requested.connect(lambda f, l: jumped.append((f, l)))
        chip.click()
        assert jumped == [(str(Path(td).resolve() / "src" / "app.py"), 7)]


def test_todo_panel_rebind_and_unanchor_task(qapp):
    with tempfile.TemporaryDirectory() as td:
        window = AnchoredMainWindow(
            TaskAnchor.for_symbol("src/helper.py", "Helper.run", 3, "method")
        )
        panel = TodoPanel(main_window=window)
        panel.set_project(td)
        task = panel.task_store.add("Задача с кодом", file="src/old.py", line=4)
        panel._render_tasks()

        panel._on_task_rebind_requested(task.id)
        rebound = panel.task_store.find(task.id)
        assert rebound.anchor.kind == "symbol"
        assert rebound.anchor.symbol == "Helper.run"
        assert rebound.file == "src/helper.py" and rebound.line == 3

        panel._on_task_unanchor_requested(task.id)
        plain = panel.task_store.find(task.id)
        assert not plain.has_anchor
        assert plain.file == "" and plain.line == 0


def test_todo_panel_refresh_follows_moved_symbol(qapp, tmp_path):
    source = tmp_path / "app.py"
    source.write_text("class Widget:\n    def paint(self):\n        return 1\n",
                      encoding="utf-8")
    panel = TodoPanel(main_window=AnchoredMainWindow())
    panel.set_project(tmp_path)
    task = panel.task_store.add(
        "Доделать отрисовку",
        anchor=TaskAnchor.for_symbol("app.py", "Widget.paint"),
    )
    assert task.anchor.line == 2

    source.write_text("\n\n" + source.read_text(encoding="utf-8"), encoding="utf-8")
    panel.refresh_tasks()

    refreshed = panel.task_store.find(task.id)
    assert refreshed.anchor.line == 4
    assert getattr(refreshed, "anchor_state") == "moved"
    chip = panel.cards_container.findChild(AnchorChip)
    assert chip is not None and "перемещено" in chip.text()
