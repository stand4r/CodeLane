"""Scenario markdown, editor round-trip and module bindings."""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6 import QtGui, QtWidgets  # noqa: E402

from core.project_tasks import TaskStore  # noqa: E402
from core.scenario import (  # noqa: E402
    compose_scenario,
    github_file_url,
    github_issue_url,
    link_label,
    load_scenario,
    markdown_to_html,
    parse_code_target,
    parse_github_remote,
    save_scenario,
    scenario_work_preview,
)
from widgets.ScenarioPanel import ScenarioPanel, document_to_markdown  # noqa: E402

SAMPLE = """# Заказы

## Вход

Сначала человек видит **окно входа** и пишет своё имя.

## Список

Потом перед ним **[список заказов](orders.py#L18)**: *номер* и *статус* в каждой строке.

> Пустой список говорит об этом одной фразой.

## Файл

Когда он заканчивает, список ложится в **файл**.
"""

_APP = None


def _qapp():
    global _APP
    if _APP is None:
        _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    return _APP


def test_scenario_work_preview_steps():
    preview = scenario_work_preview(SAMPLE)
    assert preview is not None
    assert preview.title == "Заказы"
    assert preview.step == "Шаг 2: список заказов"
    assert preview.link_target == "orders.py#L18"


def test_code_link_and_github_label():
    assert parse_code_target("orders.py#L18") == ("orders.py", 18)
    assert parse_code_target("https://github.com/a/b") == ("", 0)
    assert link_label("orders.py#L18") == "orders.py:18"
    assert link_label("https://github.com/stand4r/Kvelyra") == "GitHub"
    assert parse_github_remote("git@github.com:stand4r/CodeLane.git") == ("stand4r", "CodeLane")
    assert github_file_url(
        "https://github.com/stand4r/CodeLane.git", "main", "orders.py", 18,
    ) == "https://github.com/stand4r/CodeLane/blob/main/orders.py#L18"
    issue = github_issue_url("https://github.com/stand4r/CodeLane.git", "Список", "текст")
    assert issue.startswith("https://github.com/stand4r/CodeLane/issues/new?")
    assert "title=" in issue


def test_html_keeps_formatting_and_chip():
    html = markdown_to_html(SAMPLE)
    assert "<h1>" in html and "Заказы" in html
    assert "<h2>" in html and "Список" in html
    assert "<b>" in html and "окно входа" in html
    assert "<i>" in html and "номер" in html
    assert "<blockquote>" in html
    assert "orders.py#L18" in html
    assert "orders.py:18" in html
    assert "background-color:#264F78" in html


def test_editor_roundtrip_preserves_link():
    _qapp()
    panel = ScenarioPanel()
    panel._show_markdown(SAMPLE)
    markdown = document_to_markdown(panel.editor.document())
    assert "# Заказы" in markdown
    assert "## Список" in markdown
    assert "[список заказов](orders.py#L18)" in markdown
    assert "*номер*" in markdown or "*номер*" in markdown.replace("**", "")
    assert "> Пустой список говорит об этом одной фразой." in markdown
    assert "orders.py:18" not in markdown


def test_compose_scenario_keeps_goal_usage_and_link():
    page = compose_scenario(
        title="Kvelyra",
        goal="Писать программу в одном окне.",
        usage="Открой [сценарий](widgets/ScenarioPanel.py#L181) и читай сверху вниз.",
        quote="Сначала фраза, потом строка.",
    )
    assert page.startswith("# Kvelyra\n")
    assert "## Цель" in page and "## Как пользоваться" in page
    assert "[сценарий](widgets/ScenarioPanel.py#L181)" in page
    assert "> Сначала фраза, потом строка." in page
    try:
        compose_scenario()
    except ValueError as exc:
        assert "цель" in str(exc).lower() or "Нужна" in str(exc)
    else:
        raise AssertionError("empty scenario was accepted")


def test_mcp_scenario_tool_writes_the_page():
    from services.builtin_mcp import ScenarioServer
    with tempfile.TemporaryDirectory() as folder:
        server = ScenarioServer(folder)
        server.connect()
        names = {tool.full_name for tool in server.tools}
        assert names == {
            "scenario__scenario_read",
            "scenario__scenario_write",
            "scenario__scenario_list",
        }
        written = server.call_tool("scenario_write", {
            "title": "Kvelyra",
            "goal": "Одна страница о программе.",
            "usage": "Кликни [окно](app/application.py#L211).",
        })
        assert "Сценарий записан" in written
        text = server.call_tool("scenario_read", {})
        assert "## Цель" in text
        assert "[окно](app/application.py#L211)" in text
        assert text == load_scenario(folder)


def test_several_scenarios_and_legacy_file():
    from core.project_state import project_data_dir
    from core.scenario import active_scenario, create_scenario, list_scenarios
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        legacy = project_data_dir(root) / "scenario.md"
        legacy.parent.mkdir(parents=True)
        legacy.write_text("# Kvelyra\n\nПервая страница.\n", encoding="utf-8")
        pages = list_scenarios(root)
        assert not legacy.exists()
        assert [item.title for item in pages] == ["Kvelyra"]
        second = create_scenario(root, "Запуск")
        assert second.title == "Запуск"
        assert active_scenario(root) == second.id
        assert load_scenario(root).startswith("# Запуск")
        assert load_scenario(root, pages[0].id).startswith("# Kvelyra")
        titles = {item.title for item in list_scenarios(root)}
        assert titles == {"Kvelyra", "Запуск"}


def test_save_load_and_task_binding(tmp_path=None):
    _qapp()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "orders.py").write_text("def show_orders():\n    pass\n", encoding="utf-8")
        save_scenario(root, SAMPLE)
        assert "[список заказов](orders.py#L18)" in load_scenario(root)
        panel = ScenarioPanel()
        panel.set_project(root)
        assert "список заказов" in panel.editor.toPlainText()
        panel.focus_phrase("список заказов")
        panel.bind_task()
        store = TaskStore(str(root))
        store.load()
        task = next(item for item in store.tasks if item.source == "scenario")
        assert task.title
        assert "список" in task.title
        assert task.anchor.path == "orders.py"
        assert task.anchor.line == 18


def main():
    tests = [
        test_code_link_and_github_label,
        test_html_keeps_formatting_and_chip,
        test_compose_scenario_keeps_goal_usage_and_link,
        test_mcp_scenario_tool_writes_the_page,
        test_several_scenarios_and_legacy_file,
        test_editor_roundtrip_preserves_link,
        test_save_load_and_task_binding,
    ]
    failed = 0
    for test in tests:
        try:
            test()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {test.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"PASS {test.__name__}")
    print(f"{len(tests) - failed}/{len(tests)} tests passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
