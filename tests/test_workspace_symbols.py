"""Глобальный поиск символов: объявления из рабочей области для Ctrl+T."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.workspace_index import (
    SYMBOL_CLASS,
    SYMBOL_FUNCTION,
    SYMBOL_METHOD,
    SymbolDefinition,
    WorkspaceIndex,
    definitions_in_source,
    symbol_at_line,
)

PY_SOURCE = '''
import os

VALUE = 1


class Widget:
    def paint(self):
        def helper():
            return 1
        return helper()

    async def refresh(self):
        return 2


def build():
    if True:
        def nested():
            return 0
    return 1
'''


def _write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_python_definitions_include_kinds_and_lines():
    path = Path("sample.py")
    records = definitions_in_source(path, PY_SOURCE)
    found = {(item.name, item.kind, item.line) for item in records}

    assert ("Widget", SYMBOL_CLASS, 7) in found
    assert ("paint", SYMBOL_METHOD, 8) in found
    assert ("refresh", SYMBOL_METHOD, 13) in found
    assert ("build", SYMBOL_FUNCTION, 17) in found
    # вложенные функции не считаются символами API
    assert not any(item.name in {"helper", "nested"} for item in records)
    assert all(item.qualified_name for item in records)
    paint = next(item for item in records if item.name == "paint")
    assert paint.qualified_name == "Widget.paint"
    assert paint.kind_label == "Метод"


def test_python_definitions_survive_syntax_errors():
    assert definitions_in_source(Path("broken.py"), "def broken(:\n") == []


def test_other_language_definitions_use_offsets():
    source = (
        "export class Service {\n"
        "  start() {}\n"
        "}\n"
        "function run() {}\n"
        "const arrow = () => 1;\n"
    )
    records = definitions_in_source(Path("service.ts"), source)
    found = {(item.name, item.kind, item.line) for item in records}

    assert ("Service", SYMBOL_CLASS, 1) in found
    assert ("start", SYMBOL_METHOD, 2) in found
    assert ("run", SYMBOL_FUNCTION, 4) in found
    assert all(item.name != "arrow" for item in records)


def test_workspace_index_collects_symbols_from_project():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _write(root, "app.py", PY_SOURCE)
        _write(root, "web/service.ts", "class Api {\n  fetchAll() {}\n}\n")

        index = WorkspaceIndex(str(root))
        records = index.symbol_definitions()

        names = {(item.name, item.kind) for item in records}
        assert ("Widget", SYMBOL_CLASS) in names
        assert ("paint", SYMBOL_METHOD) in names
        assert ("build", SYMBOL_FUNCTION) in names
        assert ("Api", SYMBOL_CLASS) in names
        assert ("fetchAll", SYMBOL_METHOD) in names
        files = {Path(item.file_path).name for item in records}
        assert {"app.py", "service.ts"} <= files


def test_workspace_index_caches_definitions_until_file_changes():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        path = _write(root, "app.py", "def first():\n    return 1\n")

        index = WorkspaceIndex(str(root))
        first = index.symbol_definitions()
        assert [item.name for item in first] == ["first"]

        # без изменений файла результат берётся из кэша
        assert index.symbol_definitions() == first

        path.write_text("def second():\n    return 2\n", encoding="utf-8")
        changed = index.symbol_definitions()
        assert [item.name for item in changed] == ["second"]


def test_workspace_index_without_root_returns_nothing():
    assert WorkspaceIndex().symbol_definitions() == []


def test_definitions_are_sorted_by_file_and_line():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _write(root, "b.py", "def beta():\n    return 1\n")
        _write(root, "a.py", "def alpha():\n    return 2\n\ndef gamma():\n    return 3\n")

        index = WorkspaceIndex(str(root))
        order = [(Path(item.file_path).name, item.line) for item in index.symbol_definitions()]
        assert order == [("a.py", 1), ("a.py", 4), ("b.py", 1)]


def test_symbol_definition_limit():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _write(root, "many.py", "\n".join(f"def f{i}():\n    return {i}\n" for i in range(20)))
        index = WorkspaceIndex(str(root))
        assert len(index.symbol_definitions(limit=5)) == 5


def test_symbol_definition_data_class_helpers():
    record = SymbolDefinition("paint", SYMBOL_METHOD, "a.py", 7, "Widget")
    assert record.qualified_name == "Widget.paint"
    assert record.kind_label == "Метод"
    assert SymbolDefinition("build", SYMBOL_FUNCTION, "a.py", 1).qualified_name == "build"


def test_definitions_keep_end_line_for_containment():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _write(root, "app.py", "class A:\n    def one(self):\n        return 1\n")
        index = WorkspaceIndex(str(root))
        records = {item.qualified_name: item for item in index.symbol_definitions()}
        assert records["A"].line == 1 and records["A"].end_line == 3
        assert records["A.one"].line == 2 and records["A.one"].end_line == 3
        assert records["A"].contains_line(3) is True
        assert records["A"].contains_line(4) is False


def test_symbol_at_line_picks_innermost_definition():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _write(root, "app.py",
               "class A:\n    def one(self):\n        return 1\n\n"
               "    def two(self):\n        return 2\n")
        index = WorkspaceIndex(str(root))
        definitions = index.symbol_definitions()
        assert symbol_at_line(definitions, 1).qualified_name == "A"
        assert symbol_at_line(definitions, 3).qualified_name == "A.one"
        assert symbol_at_line(definitions, 6).qualified_name == "A.two"
        assert symbol_at_line(definitions, 99) is None
        assert symbol_at_line(definitions, 0) is None
