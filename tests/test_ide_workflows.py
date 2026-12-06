"""Core IDE workflows that must preserve user code."""

import subprocess
import sys

import pytest

from core.python_rename import RenameUnavailable, preview_python_rename
from core.snippet_runner import python_selection_command
from widgets.PythonDebugger import parse_pdb_location


def test_python_rename_respects_scope_strings_and_comments(tmp_path):
    path = tmp_path / "sample.py"
    source = "value = 1\nprint(value)\n# value\ntext = 'value'\ndef f():\n    value = 2\n    return value\n"
    path.write_text(source, encoding="utf-8")
    updated, diff = preview_python_rename(source, str(path), 1, 0, "renamed")
    assert "renamed = 1" in updated
    assert "print(renamed)" in updated
    assert "# value" in updated and "'value'" in updated
    assert "    value = 2" in updated
    assert "-value = 1" in diff


def test_python_rename_rejects_non_python_name(tmp_path):
    with pytest.raises(RenameUnavailable):
        preview_python_rename("x = 1", str(tmp_path / "a.py"), 1, 0, "not valid")


def test_selection_command_preserves_multiline_quotes_and_metacharacters():
    source = "text = 'a; $HOME & \\\"quoted\\\"'\nprint(text)\nprint(2 + 3)"
    command = python_selection_command(source, sys.executable)
    result = subprocess.run(command, shell=True, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ['a; $HOME & "quoted"', "5"]


def test_pdb_location_parser_uses_latest_position():
    assert parse_pdb_location("> C:\\work\\a.py(2)<module>()\n(Pdb) > C:\\work\\a.py(4)<module>()") == (
        "C:\\work\\a.py", 4
    )


def test_python_debugger_steps_and_stops(tmp_path, qtbot):
    from widgets.PythonDebugger import PythonDebugger

    path = tmp_path / "debug_me.py"
    path.write_text("x = 1\ny = x + 1\nprint(y)\n", encoding="utf-8")
    debugger = PythonDebugger()
    qtbot.addWidget(debugger)
    positions = []
    debugger.position_changed.connect(lambda _path, line: positions.append(line))
    try:
        debugger.toggle_breakpoint(str(path), 2)
        debugger.start(str(path), sys.executable, str(tmp_path))
        qtbot.waitUntil(lambda: "(Pdb)" in debugger.output.toPlainText(), timeout=10000)
        assert debugger.is_running
        assert debugger.command("c")
        qtbot.waitUntil(lambda: 2 in positions, timeout=10000)
        assert debugger.command("n")
        qtbot.waitUntil(lambda: 3 in positions, timeout=10000)
    finally:
        debugger.stop()


def test_python_debugger_launch_arguments_are_split(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from app.main_window import ModernMainWindow

    debugger = SimpleNamespace(start=Mock())
    window = SimpleNamespace(_ensure_python_debugger=lambda: debugger)
    ModernMainWindow.start_python_debugger(
        window, str(tmp_path / "sample.py"), str(tmp_path), {}, '--mode "two words"'
    )
    assert debugger.start.call_args.args[-1] == ["--mode", "two words"]
