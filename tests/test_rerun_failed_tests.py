"""Перезапуск только упавших тестов из панели результатов."""
import sys

import pytest

pytest.importorskip("PyQt6")

from PyQt6 import QtCore, QtWidgets  # noqa: E402

from widgets.TestResultsPanel import TestResultsPanel as ResultsPanel  # noqa: E402
from widgets.TestResultsPanel import normalize_nodeids  # noqa: E402

_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _row(name, outcome, collection=False, detail="", line=1):
    return {"id": name, "outcome": outcome, "collection": collection,
            "detail": detail, "line": line}


@pytest.fixture()
def panel(tmp_path):
    widget = ResultsPanel(tmp_path, sys.executable, lambda *_: None)
    widget._launch = lambda: None
    yield widget
    widget.shutdown()
    widget._report = None
    widget.deleteLater()


def test_normalize_nodeids_accepts_str_sequence_and_dedupes():
    assert normalize_nodeids(None) == []
    assert normalize_nodeids("") == []
    assert normalize_nodeids("tests/a.py::test_x") == ["tests/a.py::test_x"]
    assert normalize_nodeids(["a::t1", " a::t1 ", "b::t2"]) == ["a::t1", "b::t2"]
    assert normalize_nodeids(("x",)) == ["x"]


def test_failed_nodeids_skips_passed_and_collection_errors(panel):
    panel.results = [
        _row("tests/a.py::test_ok", "passed"),
        _row("tests/a.py::test_bad", "failed"),
        _row("tests/b.py", "failed", collection=True, detail="ImportError"),
        _row("tests/b.py::test_skip", "skipped"),
        _row("tests/c.py::test_also_bad", "failed"),
    ]
    assert panel.failed_nodeids() == ["tests/a.py::test_bad", "tests/c.py::test_also_bad"]


def test_rerun_failed_launches_only_failed_ids(panel, monkeypatch):
    panel.results = [
        _row("tests/a.py::test_ok", "passed"),
        _row("tests/a.py::test_bad", "failed"),
        _row("tests/c.py::test_also_bad", "failed"),
    ]
    launched = []
    monkeypatch.setattr(panel, "_launch", lambda: launched.append(list(panel.nodeids)))

    panel.rerun_failed()

    assert launched == [["tests/a.py::test_bad", "tests/c.py::test_also_bad"]]
    assert panel.nodeids == ["tests/a.py::test_bad", "tests/c.py::test_also_bad"]
    # одиночный nodeid остаётся доступен для отчётов агента
    assert panel.nodeid is None


def test_rerun_failed_without_failures_reports_status(panel, monkeypatch):
    panel.results = [_row("tests/a.py::test_ok", "passed")]
    launched = []
    monkeypatch.setattr(panel, "_launch", lambda: launched.append(True))

    panel.rerun_failed()

    assert launched == []
    assert "Упавших тестов нет" in panel.status.text()


def test_rerun_failed_button_enabled_only_with_failures(panel):
    panel.results = [_row("tests/a.py::test_ok", "passed")]
    panel._update_actions()
    assert not panel.rerun_failed_button.isEnabled()

    panel.results = [_row("tests/a.py::test_bad", "failed")]
    panel._update_actions()
    assert panel.rerun_failed_button.isEnabled()


def test_rerun_failed_ignored_while_running(panel, monkeypatch):
    panel.results = [_row("tests/a.py::test_bad", "failed")]
    launched = []
    monkeypatch.setattr(panel, "_launch", lambda: launched.append(True))
    panel._report = QtCore.QTemporaryDir()

    panel.rerun_failed()
    assert launched == []


def test_single_selected_rerun_still_passes_one_nodeid(panel, monkeypatch):
    panel.results = [_row("tests/a.py::test_bad", "failed")]
    panel._populate()
    panel.tree.setCurrentItem(panel.tree.topLevelItem(0))
    panel._update_actions()
    launched = []
    monkeypatch.setattr(panel, "_launch", lambda: launched.append(list(panel.nodeids)))

    panel._rerun()

    assert launched == [["tests/a.py::test_bad"]]
    assert panel.nodeid == "tests/a.py::test_bad"


def test_all_tests_launch_has_no_nodeids(panel, monkeypatch):
    launched = []
    monkeypatch.setattr(panel, "_launch", lambda: launched.append(list(panel.nodeids)))

    panel.start()

    assert launched == [[]]
    assert panel.nodeid is None


def test_last_run_is_saved_and_restored_between_sessions(tmp_path, monkeypatch):
    first = ResultsPanel(tmp_path, sys.executable, lambda *_: None)
    first._launch = lambda: None
    first.results = [_row("tests/a.py::test_bad", "failed"),
                     _row("tests/a.py::test_ok", "passed")]
    first._populate()
    first._save_last_run(1)
    saved_path = first.last_run_path
    assert saved_path.exists()

    second = ResultsPanel(tmp_path, sys.executable, lambda *_: None)
    second._launch = lambda: None
    assert second.failed_nodeids() == ["tests/a.py::test_bad"]
    assert second.rerun_failed_button.isEnabled()
    assert "Прошлый прогон" in second.status.text()

    launched = []
    monkeypatch.setattr(second, "_launch", lambda: launched.append(list(second.nodeids)))
    second.rerun_failed()
    assert launched == [["tests/a.py::test_bad"]]

    first.shutdown()
    second.shutdown()


def test_corrupted_last_run_file_is_ignored(tmp_path):
    state = tmp_path / ".codelane" / "last_test_run.json"
    state.parent.mkdir(parents=True)
    state.write_text("{not json", encoding="utf-8")
    panel = ResultsPanel(tmp_path, sys.executable, lambda *_: None)
    panel._launch = lambda: None
    assert panel.failed_nodeids() == []
    assert not panel.rerun_failed_button.isEnabled()


def test_successful_run_clears_saved_failures(tmp_path):
    panel = ResultsPanel(tmp_path, sys.executable, lambda *_: None)
    panel._launch = lambda: None
    panel.results = [_row("tests/a.py::test_bad", "failed")]
    panel._populate()
    panel._save_last_run(1)
    assert panel.last_run["failed"] == ["tests/a.py::test_bad"]

    panel.results = [_row("tests/a.py::test_ok", "passed")]
    panel._save_last_run(0)
    reloaded = ResultsPanel(tmp_path, sys.executable, lambda *_: None)
    reloaded._launch = lambda: None
    assert reloaded.failed_nodeids() == []
    assert not reloaded.rerun_failed_button.isEnabled()
    panel.shutdown()
    reloaded.shutdown()


def test_end_to_end_rerun_failed_uses_real_pytest(tmp_path):
    """Настоящий прогон: падают два теста, после исправления файла перезапуск зелёный."""
    test_file = tmp_path / "test_demo.py"
    test_file.write_text(
        "def test_ok():\n    assert True\n\n"
        "def test_bad():\n    assert False\n\n"
        "def test_bad_two():\n    assert 1 == 2\n",
        encoding="utf-8",
    )
    panel = ResultsPanel(tmp_path, sys.executable, lambda *_: None)
    finished = []
    panel.run_finished.connect(finished.append)

    panel.start()
    waited = 0
    while not finished and waited < 200:
        QtCore.QCoreApplication.processEvents()
        QtCore.QThread.msleep(50)
        waited += 1
    panel.process.waitForFinished(5000)
    QtCore.QCoreApplication.processEvents()

    assert finished, "панель не сообщила о завершении прогона"
    failed = panel.failed_nodeids()
    assert sorted(item.rsplit("::", 1)[1] for item in failed) == ["test_bad", "test_bad_two"]
    assert panel.rerun_failed_button.isEnabled()

    test_file.write_text(
        "def test_ok():\n    assert True\n\n"
        "def test_bad():\n    assert True\n\n"
        "def test_bad_two():\n    assert 1 == 1\n",
        encoding="utf-8",
    )
    panel.shutdown()
    panel._report = None
    finished.clear()
    panel.results = failed_rows = panel.results
    panel.rerun_failed()
    waited = 0
    while not finished and waited < 200:
        QtCore.QCoreApplication.processEvents()
        QtCore.QThread.msleep(50)
        waited += 1
    panel.process.waitForFinished(5000)
    QtCore.QCoreApplication.processEvents()

    assert finished
    assert panel.failed_nodeids() == []
    assert len(failed_rows) >= 3
    assert not panel.rerun_failed_button.isEnabled()
    panel.shutdown()
