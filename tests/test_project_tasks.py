"""Tests for the project task board (`core/project_tasks.py`).

Run: python tests/test_project_tasks.py
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.project_tasks import (
    PRIORITIES,
    STATUSES,
    Task,
    TaskAnchor,
    TaskStore,
    locate_symbol,
    refresh_anchor,
)


def test_empty_store_has_no_file():
    with tempfile.TemporaryDirectory() as td:
        store = TaskStore(td)
        assert store.tasks == []
        assert store.path.name == "tasks.json"
        assert store.path.parent.name == ".kvelyra"
        assert not store.path.exists()
        assert store.stats()["total"] == 0


def test_add_persist_and_reload():
    with tempfile.TemporaryDirectory() as td:
        store = TaskStore(td)
        first = store.add("Разобрать модуль импорта", priority="high",
                          file="core/a.py", line=42, source="analysis")
        store.add("Проверить пустой ввод")
        assert store.stats()["total"] == 2
        assert store.path.is_file()

        reloaded = TaskStore(td)
        assert reloaded.stats()["total"] == 2
        again = reloaded.find(first.id)
        assert again is not None
        assert again.title == "Разобрать модуль импорта"
        assert again.priority == "high"
        assert again.line == 42


def test_status_transitions_and_done_cleanup():
    with tempfile.TemporaryDirectory() as td:
        store = TaskStore(td)
        task = store.add("Сделать X")
        assert task.status == "todo"
        store.set_status(task.id, "doing")
        assert store.find(task.id).status == "doing"
        store.toggle_done(task.id)
        assert store.find(task.id).is_done
        store.toggle_done(task.id)
        assert store.find(task.id).status == "todo"
        store.set_status(task.id, "done")
        assert store.clear_done() == 1
        assert store.stats()["total"] == 0


def test_remove_and_update():
    with tempfile.TemporaryDirectory() as td:
        store = TaskStore(td)
        task = store.add("Старое имя")
        store.update(task.id, title="Новое имя", priority="low")
        assert store.find(task.id).title == "Новое имя"
        assert store.find(task.id).priority == "low"
        assert store.remove(task.id) is True
        assert store.remove(task.id) is False
        assert store.stats()["total"] == 0


def test_sorting_puts_active_high_priority_first():
    with tempfile.TemporaryDirectory() as td:
        store = TaskStore(td)
        low = store.add("низкий приоритет", priority="low")
        high = store.add("высокий приоритет", priority="high")
        done = store.add("готовое", priority="high")
        store.set_status(done.id, "done")
        doing = store.add("в работе", priority="medium")
        store.set_status(doing.id, "doing")
        order = [task.id for task in store.tasks]
        assert order.index(doing.id) < order.index(high.id)
        assert order.index(high.id) < order.index(low.id)
        assert order.index(low.id) < order.index(done.id)


def test_broken_file_is_reported_not_raised():
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td) / ".kvelyra"
        folder.mkdir()
        (folder / "tasks.json").write_text("{ broken", encoding="utf-8")
        store = TaskStore(td)
        assert store.tasks == []
        assert store.error


def test_unknown_values_are_normalized():
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td) / ".pyscribe"
        folder.mkdir()
        (folder / "tasks.json").write_text(
            '{"tasks": [{"title": "x", "status": "bogus", "priority": "nonexistent_priority"}]}',
            encoding="utf-8")
        store = TaskStore(td)
        assert store.path.is_file()
        task = store.tasks[0]
        assert task.status in STATUSES
        assert task.status == "todo"
        assert task.priority in PRIORITIES
        assert task.priority == "medium"


def test_switching_project_resets_the_board():
    with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
        store = TaskStore(first)
        store.add("задача первого проекта")
        assert store.stats()["total"] == 1
        store.set_root(second)
        assert store.stats()["total"] == 0
        store.set_root(None)
        assert store.path is None
        assert store.save() is False


def test_tasks_migrate_from_codelane_folder():
    with tempfile.TemporaryDirectory() as td:
        legacy = Path(td) / ".codelane"
        legacy.mkdir()
        (legacy / "tasks.json").write_text(
            '{"tasks": [{"title": "из CodeLane", "status": "todo", "priority": "medium"}]}',
            encoding="utf-8",
        )
        store = TaskStore(td)
        assert store.path.parent.name == ".kvelyra"
        assert store.path.is_file()
        assert store.tasks[0].title == "из CodeLane"


def test_task_anchor_roundtrip_and_legacy_file_sync():
    with tempfile.TemporaryDirectory() as td:
        store = TaskStore(td)
        doc_anchor = TaskAnchor.for_document("docs/guide.docx", page=3)
        task = store.add("Правки в документе", anchor=doc_anchor)
        assert task.anchor.kind == "document"
        assert task.anchor.page == 3
        assert task.anchor.mark

        code_anchor = TaskAnchor.for_code("src/app.py", line=12, column=4)
        store.add("Рефакторинг", anchor=code_anchor)
        store.add("Старый формат", file="legacy.py", line=5)

        reloaded = TaskStore(td)
        by_title = {item.title: item for item in reloaded.tasks}
        assert by_title["Правки в документе"].anchor.page == 3
        assert by_title["Рефакторинг"].anchor.line == 12
        legacy = by_title["Старый формат"]
        assert legacy.file == "legacy.py"
        assert legacy.anchor.kind == "code"
        assert legacy.anchor.path == "legacy.py"
        assert legacy.anchor.line == 5


def test_add_many_skips_duplicates_and_persists():
    with tempfile.TemporaryDirectory() as td:
        store = TaskStore(td)
        store.add("Уже в задачах", file="a.py", line=3, source="analysis")
        added, skipped = store.add_many([
            Task(title="Уже в задачах", file="a.py", line=3, source="analysis"),
            Task(title="Новая рекомендация", file="a.py", line=9,
                 source="analysis", priority="high"),
            Task(title="Новая рекомендация", file="a.py", line=9, source="analysis"),
        ])
        assert len(added) == 1, added
        assert skipped == 2, skipped
        assert store.stats()["total"] == 2

        reloaded = TaskStore(td)
        assert reloaded.stats()["total"] == 2
        assert reloaded.tasks[0].priority == "high"


def test_symbol_anchor_label_and_description():
    anchor = TaskAnchor.for_symbol("core/store.py", "TaskStore.add", 12, "method")
    assert anchor.kind == "symbol"
    assert anchor.is_symbol
    assert anchor.label == "TaskStore.add · store.py:12"
    assert "Объект кода" in anchor.describe
    assert anchor.mark

    document = TaskAnchor.for_document("docs/guide.docx", page=3)
    assert document.label == "guide.docx · стр. 3"
    assert TaskAnchor.for_code("src/app.py", 7).label == "src/app.py:7"


def test_symbol_anchor_is_located_and_follows_shifted_code():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        source = root / "app.py"
        source.write_text("class Widget:\n    def paint(self):\n        return 1\n",
                          encoding="utf-8")
        store = TaskStore(td)
        task = store.add("Доделать отрисовку",
                         anchor=TaskAnchor.for_symbol("app.py", "Widget.paint"))
        # Номер строки подтянулся при добавлении задачи.
        assert task.anchor.line == 2
        assert task.line == 2
        assert task.file == "app.py"

        source.write_text("\n\n\n\n" + source.read_text(encoding="utf-8"), encoding="utf-8")
        counts = store.sync_anchors()
        assert counts["checked"] == 1
        assert counts["moved"] == 1
        assert task.anchor.line == 6
        assert task.anchor.symbol == "Widget.paint"
        assert getattr(task, "anchor_state") == "moved"

        reloaded = TaskStore(td)
        saved = reloaded.tasks[0]
        assert saved.anchor.kind == "symbol"
        assert saved.anchor.symbol == "Widget.paint"
        assert saved.anchor.line == 6
        assert saved.line == 6


def test_symbol_anchor_is_reported_missing_when_object_disappears():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        source = root / "app.py"
        source.write_text("class Widget:\n    def paint(self):\n        return 1\n",
                          encoding="utf-8")
        store = TaskStore(td)
        task = store.add("Задача", anchor=TaskAnchor.for_symbol("app.py", "Widget.paint"))
        source.write_text("class Widget:\n    pass\n", encoding="utf-8")

        state, _anchor = refresh_anchor(td, task.anchor)
        assert state == "missing"
        counts = store.sync_anchors()
        assert counts["missing"] == 1


def test_locate_symbol_searches_another_file():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "moved.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
        anchor = TaskAnchor.for_symbol("old.py", "helper")
        found = locate_symbol(td, anchor)
        assert found is not None
        assert Path(found.file_path).name == "moved.py"
        assert found.line == 1
        # Несуществующий объект не находится.
        assert locate_symbol(td, TaskAnchor.for_symbol("old.py", "no_such")) is None


def test_set_anchor_rebinds_and_removes_project_mark():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "app.py").write_text("class Widget:\n    def paint(self):\n        pass\n",
                                     encoding="utf-8")
        store = TaskStore(td)
        task = store.add("Задача без метки")
        assert not task.has_anchor

        store.set_anchor(task.id, TaskAnchor.for_symbol("app.py", "Widget.paint"))
        rebound = store.find(task.id)
        assert rebound.has_anchor and rebound.anchor.symbol == "Widget.paint"
        assert rebound.file == "app.py" and rebound.line == 2

        store.set_anchor(task.id, TaskAnchor.for_code("app.py", 1))
        recoded = store.find(task.id)
        assert recoded.anchor.kind == "code" and recoded.line == 1

        store.set_anchor(task.id, None)
        plain = store.find(task.id)
        assert not plain.has_anchor
        assert plain.file == "" and plain.line == 0


def test_markdown_export_shows_symbol_mark():
    with tempfile.TemporaryDirectory() as td:
        store = TaskStore(td)
        store.add("Правка отрисовки",
                  anchor=TaskAnchor.for_symbol("src/app.py", "Widget.paint", 12))
        markdown = store.export_markdown()
        assert "`src/app.py:12` · `Widget.paint`" in markdown


if __name__ == "__main__":
    tests = [
        ("test_empty_store_has_no_file", test_empty_store_has_no_file),
        ("test_add_persist_and_reload", test_add_persist_and_reload),
        ("test_status_transitions_and_done_cleanup", test_status_transitions_and_done_cleanup),
        ("test_remove_and_update", test_remove_and_update),
        ("test_sorting_puts_active_high_priority_first",
         test_sorting_puts_active_high_priority_first),
        ("test_broken_file_is_reported_not_raised", test_broken_file_is_reported_not_raised),
        ("test_unknown_values_are_normalized", test_unknown_values_are_normalized),
        ("test_switching_project_resets_the_board", test_switching_project_resets_the_board),
        ("test_tasks_migrate_from_codelane_folder", test_tasks_migrate_from_codelane_folder),
        ("test_task_anchor_roundtrip_and_legacy_file_sync",
         test_task_anchor_roundtrip_and_legacy_file_sync),
        ("test_add_many_skips_duplicates_and_persists", test_add_many_skips_duplicates_and_persists),
        ("test_symbol_anchor_label_and_description",
         test_symbol_anchor_label_and_description),
        ("test_symbol_anchor_is_located_and_follows_shifted_code",
         test_symbol_anchor_is_located_and_follows_shifted_code),
        ("test_symbol_anchor_is_reported_missing_when_object_disappears",
         test_symbol_anchor_is_reported_missing_when_object_disappears),
        ("test_locate_symbol_searches_another_file", test_locate_symbol_searches_another_file),
        ("test_set_anchor_rebinds_and_removes_project_mark",
         test_set_anchor_rebinds_and_removes_project_mark),
        ("test_markdown_export_shows_symbol_mark", test_markdown_export_shows_symbol_mark),
    ]
    failures = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except AssertionError as exc:
            failures += 1
            print(f"FAIL {name}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
    print(f"{len(tests) - failures}/{len(tests)} tests passed")
    sys.exit(1 if failures else 0)
