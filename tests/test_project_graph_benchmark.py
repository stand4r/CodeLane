"""Offline graph: symbol search stays smaller and faster than a source scan."""
import shutil
import statistics
import time

from core.analyzers.registry import analyzer_map
from core.project_graph import clear_graph_cache, project_overview
from core.project_tasks import TaskStore
from core.scenario import save_scenario
from core.subprocess_utils import run_hidden
from services.agent_tools import LocalToolbox
from services.project_search import search_project


def _project(tmp_path):
    (tmp_path / "billing.py").write_text(
        "def charge_order(order):\n    return order\n", encoding="utf-8")
    (tmp_path / "checkout.py").write_text(
        "import billing\n\ndef pay():\n    return billing.charge_order(1)\n", encoding="utf-8")
    for index in range(36):
        lines = [f"shared_marker = {index}"]
        lines.extend(f"value_{index}_{row} = {row}" for row in range(40))
        (tmp_path / f"module_{index}.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    save_scenario(tmp_path, "# Оплата\n\n[списать](billing.py#L1)\n", "Оплата")
    board = TaskStore(str(tmp_path))
    board.add("Проверить списание", file="billing.py", line=1)
    assert board.save()
    git = shutil.which("git")
    if git:
        run_hidden([git, "init"], cwd=str(tmp_path), capture_output=True, text=True)
    clear_graph_cache()
    return git


def test_symbol_search_uses_the_graph_and_keeps_literal_lines(tmp_path):
    _project(tmp_path)
    box = LocalToolbox(str(tmp_path))
    graph = box.search_in_project("charge_order")
    assert "офлайн-граф" in graph
    assert "billing.py:1:" in graph
    assert "charge_order" in graph
    assert "checkout.py" in graph
    assert "Проверить списание" in graph
    assert "Оплата" in graph
    assert "return order" not in graph
    if shutil.which("git"):
        assert "git:" in graph and "billing.py" in graph
    literal = box.search_in_project("shared_marker", context_lines=0, max_results=5)
    assert "shared_marker" in literal
    assert "офлайн-граф" not in literal
    overview = box.project_map(limit=8)
    for name in analyzer_map():
        assert name in overview
    assert "Проверить списание" in overview
    assert "Оплата" in overview


def test_graph_answer_is_smaller_and_the_warm_query_is_faster(tmp_path):
    _project(tmp_path)
    # Build the index once. The timed loop is the warm path an agent repeats.
    search_project(tmp_path, query="charge_order")

    def scan():
        started = time.perf_counter()
        text = search_project(tmp_path, query="shared_marker", regex=True, context_lines=2, max_results=80)
        return time.perf_counter() - started, text

    def warm():
        started = time.perf_counter()
        text = search_project(tmp_path, query="charge_order")
        return time.perf_counter() - started, text

    scan_times, scan_text = [], ""
    warm_times, warm_text = [], ""
    for _ in range(5):
        elapsed, scan_text = scan()
        scan_times.append(elapsed)
        elapsed, warm_text = warm()
        warm_times.append(elapsed)
    scan_ms = statistics.median(scan_times) * 1000
    warm_ms = statistics.median(warm_times) * 1000
    print(
        f"GRAPH_BYTES={len(warm_text)} TEXT_BYTES={len(scan_text)} "
        f"WARM_MS={warm_ms:.2f} SCAN_MS={scan_ms:.2f}"
    )
    assert "return order" in scan_text or "shared_marker" in scan_text
    assert len(warm_text) * 4 < len(scan_text)
    assert warm_ms < scan_ms
