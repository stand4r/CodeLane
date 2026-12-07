import ast
from bisect import bisect_left
from dataclasses import dataclass
from pathlib import Path
import re
import time
from typing import Dict, Iterable, List, Optional, Set, Tuple


SKIP_DIRS = {
    ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "env", "node_modules",
    "dist", "build", ".idea", ".vscode", ".kvelyra", ".codelane", ".pyscribe",
}
SOURCE_EXTENSIONS = {".py", ".pyw", ".js", ".jsx", ".ts", ".tsx", ".java", ".c", ".h", ".cpp", ".hpp", ".cs", ".go", ".rs", ".php", ".rb", ".kt", ".swift", ".css", ".html"}

# Completion only needs declaration names. Parsing a generated 15k-line module
# costs far more than the whole rest of a batch, so oversized files are skipped
# instead of stalling the GUI thread that runs the indexer.
MAX_INDEX_BYTES = 192 * 1024

# Виды символов для глобального поиска по рабочей области (Ctrl+T).
SYMBOL_CLASS = "class"
SYMBOL_FUNCTION = "function"
SYMBOL_METHOD = "method"
SYMBOL_KINDS = (SYMBOL_CLASS, SYMBOL_FUNCTION, SYMBOL_METHOD)
SYMBOL_KIND_LABELS = {
    SYMBOL_CLASS: "Класс",
    SYMBOL_FUNCTION: "Функция",
    SYMBOL_METHOD: "Метод",
}
MAX_SYMBOL_DEFINITIONS = 20000


@dataclass(frozen=True)
class SymbolDefinition:
    """Объявление символа проекта: имя, вид, файл и строка."""

    name: str
    kind: str
    file_path: str
    line: int
    container: str = ""
    end_line: int = 0

    @property
    def kind_label(self) -> str:
        return SYMBOL_KIND_LABELS.get(self.kind, self.kind)

    @property
    def qualified_name(self) -> str:
        return f"{self.container}.{self.name}" if self.container else self.name

    def contains_line(self, line: int) -> bool:
        """Строка попадает в объявление (для языков без границ — только его начало)."""
        if line < self.line:
            return False
        return line <= self.end_line if self.end_line >= self.line else True


_BLOCK_NODES = (ast.If, ast.Try, ast.With, ast.AsyncWith, ast.For, ast.AsyncFor, ast.While)


def _python_block(node) -> List[list]:
    """Вложенные списки операторов узелa (ветки if/try/with/for/while)."""
    blocks: List[list] = []
    for field in ("body", "orelse", "finalbody"):
        values = getattr(node, field, None)
        if values:
            blocks.append(values)
    for handler in getattr(node, "handlers", None) or []:
        blocks.append(handler.body)
    return blocks


def _walk_python_definitions(nodes, file_path: str, container: str,
                             out: List[SymbolDefinition]) -> None:
    for node in nodes:
        if isinstance(node, ast.ClassDef):
            out.append(SymbolDefinition(node.name, SYMBOL_CLASS, file_path,
                                        node.lineno, container,
                                        int(getattr(node, "end_lineno", 0) or 0)))
            _walk_python_definitions(node.body, file_path, node.name, out)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            kind = SYMBOL_METHOD if container else SYMBOL_FUNCTION
            out.append(SymbolDefinition(node.name, kind, file_path,
                                        node.lineno, container,
                                        int(getattr(node, "end_lineno", 0) or 0)))
            # Тела функций не разворачиваются: вложенные функции — не символы API.
        elif isinstance(node, _BLOCK_NODES):
            for block in _python_block(node):
                _walk_python_definitions(block, file_path, container, out)


def symbol_at_line(definitions: Iterable[SymbolDefinition], line: int
                   ) -> Optional[SymbolDefinition]:
    """Самый вложенный символ, накрывающий строку файла.

    Задачи привязываются к объекту кода, а не к номеру строки: курсор внутри
    метода должен дать ``Class.method``, а не ближайший объявленный выше класс.
    """
    if line <= 0:
        return None
    best: Optional[SymbolDefinition] = None
    for item in definitions:
        if not item.contains_line(line):
            continue
        if best is None or (item.line, len(item.qualified_name)) > (
                best.line, len(best.qualified_name)):
            best = item
    return best


_OTHER_LANGUAGE_DEFINITION = re.compile(
    r"(?m)^(?P<indent>[ \t]*)"
    r"(?:export\s+|public\s+|private\s+|protected\s+|internal\s+|static\s+|async\s+|override\s+)*"
    r"(?:(?P<type_kw>class|interface|struct|enum|trait|record)\s+(?P<type_name>[A-Za-z_$][\w$]*)"
    r"|(?:def|func|fn|function|fun|sub|procedure)\s+(?P<func_name>[A-Za-z_$][\w$]*))"
)

# Члены типов в C-подобных языках объявляются без ключевого слова: `fetchAll() {`.
_OTHER_LANGUAGE_MEMBER = re.compile(
    r"(?m)^(?P<indent>[ \t]+)"
    r"(?:(?:public|private|protected|internal|static|async|final|override|virtual)\s+)*"
    r"(?P<member_name>[A-Za-z_$][\w$]*)\s*\([^;{}]*\)\s*"
    r"(?::\s*[^;{}\n]+)?\s*(?:\{|=>)"
)
_NOT_MEMBERS = {
    "if", "for", "while", "switch", "catch", "return", "else", "do", "try",
    "with", "function", "def", "new", "await", "yield", "match", "when",
}


def definitions_in_source(path: Path, code: str) -> List[SymbolDefinition]:
    """Объявления в исходнике: AST для Python, регулярное выражение для остальных."""
    file_path = str(path)
    if path.suffix.lower() in {".py", ".pyw"}:
        try:
            tree = ast.parse(code)
        except (SyntaxError, ValueError):
            return []
        out: List[SymbolDefinition] = []
        _walk_python_definitions(tree.body, file_path, "", out)
        return out

    out: List[SymbolDefinition] = []
    seen: set = set()
    for match in _OTHER_LANGUAGE_DEFINITION.finditer(code):
        line = code.count("\n", 0, match.start()) + 1
        if match.group("type_name"):
            name, kind = match.group("type_name"), SYMBOL_CLASS
        else:
            name = match.group("func_name")
            # Отступ отличает метод в теле типа от функции верхнего уровня.
            kind = SYMBOL_METHOD if match.group("indent") else SYMBOL_FUNCTION
        out.append(SymbolDefinition(name, kind, file_path, line))
        seen.add((name, line))
    for match in _OTHER_LANGUAGE_MEMBER.finditer(code):
        name = match.group("member_name")
        if name.lower() in _NOT_MEMBERS:
            continue
        line = code.count("\n", 0, match.start()) + 1
        if (name, line) in seen:
            continue
        out.append(SymbolDefinition(name, SYMBOL_METHOD, file_path, line))
    return out


class WorkspaceIndex:
    """Lightweight project symbol index used by editor completion.

    It intentionally works without external language servers: Python files use
    the stdlib AST, while other supported source files use conservative
    declaration regexes. This gives project-wide completion while keeping the
    application self-contained.
    """

    def __init__(self, root: Optional[str] = None):
        self.root: Optional[Path] = None
        self.symbols: Dict[str, Set[str]] = {}
        self.file_symbols: Dict[str, Set[str]] = {}
        self.file_members: Dict[str, Set[str]] = {}
        self.class_members: Dict[str, Set[str]] = {}
        self.file_class_members: Dict[str, Set[str]] = {}
        self.structure_symbols: Dict[str, Set[str]] = {}
        self.structure_members: Dict[str, Set[str]] = {}
        # Кэш объявлений для глобального поиска: путь → (mtime, size, записи).
        self._definition_cache: Dict[str, Tuple[float, int, Tuple[SymbolDefinition, ...]]] = {}
        self._pending: List[Path] = []
        self._pending_index = 0
        self._generation = 0
        self._completion_symbols = None
        if root:
            self.set_root(root)

    @property
    def generation(self) -> int:
        """Bumped whenever the root changes, so stale parses can be dropped."""
        return self._generation

    def _clear(self) -> None:
        self.symbols.clear()
        self._definition_cache.clear()
        self._completion_symbols = None
        self.file_symbols.clear()
        self.file_members.clear()
        self.class_members.clear()
        self.file_class_members.clear()
        self.structure_symbols.clear()
        self.structure_members.clear()

    def set_root(self, root: Optional[str], defer: bool = False) -> None:
        """Point the index at a project.

        ``defer=True`` scans the file list but leaves parsing to
        :meth:`process_batch`. Opening a large project used to parse every file
        synchronously on the UI thread, which froze the window and could end in
        a crash on huge trees.
        """
        self.root = Path(root).resolve() if root else None
        self._clear()
        self._pending = []
        self._pending_index = 0
        self._generation += 1
        if self.root and self.root.exists():
            if defer:
                self._pending = list(self._iter_source_files())
            else:
                self.rebuild()

    # -- incremental building ------------------------------------------
    def prepare_root(self, root: Optional[str]) -> None:
        """Point the index at *root* without scanning the tree yet.

        The scan itself (thousands of ``scandir`` calls) is the expensive part
        and is run off the GUI thread; :meth:`set_pending_files` then feeds the
        discovered files to :meth:`process_batch`.
        """
        self.root = Path(root).resolve() if root else None
        self._clear()
        self._pending = []
        self._pending_index = 0
        self._generation += 1

    def scan_source_files(self) -> List[Path]:
        """Return the source files of the current root (safe in a worker thread)."""
        return list(self._iter_source_files())

    def set_pending_files(self, files: Iterable[Path]) -> None:
        """Load a file list produced by :meth:`scan_source_files`."""
        self._pending = list(files)
        self._pending_index = 0

    @property
    def pending_count(self) -> int:
        return max(0, len(self._pending) - self._pending_index)

    def process_batch(self, limit: int = 40,
                      budget_ms: Optional[float] = None) -> bool:
        """Index pending files. Returns True while work remains.

        ``budget_ms`` caps the time spent on the GUI thread. A fixed number of
        files per batch meant a batch of large modules blocked the event loop
        for hundreds of milliseconds, freezing every running animation; the
        time budget keeps one slice within a few frames.
        """
        if not self._pending:
            return False
        limit = max(1, int(limit))
        deadline = None
        if budget_ms is not None and float(budget_ms) > 0:
            deadline = time.perf_counter() + float(budget_ms) / 1000.0
        index = self._pending_index
        total = len(self._pending)
        processed = 0
        while index < total and processed < limit:
            path = self._pending[index]
            index += 1
            processed += 1
            try:
                self.update_file(path)
            except Exception:
                # One unreadable/odd file must not abort the whole index.
                pass
            if deadline is not None and time.perf_counter() >= deadline:
                break
        self._pending_index = index
        if index >= total:
            self._pending = []
            self._pending_index = 0
            return False
        return True

    def rebuild(self) -> None:
        if not self.root:
            return
        self._clear()
        self._pending = []
        self._pending_index = 0
        for path in self._iter_source_files():
            try:
                self.update_file(path)
            except Exception:
                continue

    def _iter_source_files(self) -> Iterable[Path]:
        """Source files for the completion index, with ignored dirs pruned.

        Building the index used to ``rglob`` the whole tree, so opening a large
        project spent its time on ``node_modules`` and virtualenv files.
        """
        if self.root is None:
            return []
        from core.ignore_rules import MAX_FILES_DEFAULT, MAX_SOURCE_BYTES, walk_files
        scan = walk_files(self.root, extensions=SOURCE_EXTENSIONS,
                          max_files=MAX_FILES_DEFAULT, max_bytes=MAX_SOURCE_BYTES)
        self.last_scan = scan
        return list(scan.files)

    def _read(self, path: Path) -> str:
        try:
            with path.open("rb") as source:
                data = source.read(MAX_INDEX_BYTES + 1)
        except OSError:
            return ""
        return data.decode("utf-8", errors="replace") if len(data) <= MAX_INDEX_BYTES else ""

    def update_file(self, path: Path, content: Optional[str] = None) -> None:
        path = Path(path).resolve()
        symbols, members = self._parse_one(path, content)
        self._store(str(path), symbols, members)

    def _parse_one(self, path: Path, content: Optional[str] = None
                   ) -> Tuple[Set[str], Dict[str, Set[str]]]:
        """Read + parse one file; touches no index state, so it is thread safe."""
        if path.suffix.lower() not in SOURCE_EXTENSIONS:
            return set(), {}
        code = content if content is not None else self._read(path)
        if not code:
            return set(), {}
        return self._extract(path, code)

    def symbol_definitions(self, limit: int = MAX_SYMBOL_DEFINITIONS
                           ) -> List[SymbolDefinition]:
        """Все объявления проекта (классы, функции, методы) для поиска по Ctrl+T.

        Файлы читаются один раз: результат кэшируется по ``mtime`` и размеру,
        поэтому повторное открытие палитры символов не перечитывает проект.
        """
        if self.root is None:
            return []
        definitions: List[SymbolDefinition] = []
        for path in self._iter_source_files():
            key = str(path)
            try:
                stat = path.stat()
            except OSError:
                continue
            cached = self._definition_cache.get(key)
            if cached is not None and cached[0] == stat.st_mtime and cached[1] == stat.st_size:
                records = cached[2]
            else:
                records = tuple(self._definition_records(path))
                self._definition_cache[key] = (stat.st_mtime, stat.st_size, records)
            definitions.extend(records)
            if len(definitions) >= limit:
                definitions = definitions[:limit]
                break
        definitions.sort(key=lambda item: (item.file_path.lower(), item.line, item.name.lower()))
        return definitions

    def _definition_records(self, path: Path) -> List[SymbolDefinition]:
        """Объявления одного файла; битый или слишком большой файл пропускается."""
        code = self._read(path)
        if not code:
            return []
        return definitions_in_source(path, code)

    def _store(self, path_key: str, symbols: Set[str],
               members: Dict[str, Set[str]]) -> None:
        """Replace the indexed symbols of one file."""
        old = self.file_symbols.get(path_key, set())
        if old != symbols:
            self._completion_symbols = None
        for symbol in old:
            locations = self.symbols.get(symbol)
            if locations:
                locations.discard(path_key)
                if not locations:
                    self.symbols.pop(symbol, None)
        self.file_members.pop(path_key, None)
        for class_name in self.file_class_members.pop(path_key, set()):
            self.class_members.pop(class_name, None)

        self.file_class_members[path_key] = set(members.keys())
        for class_name, class_members in members.items():
            self.class_members[class_name] = set(class_members)
        flat_members = set().union(*members.values()) if members else set()
        self.file_symbols[path_key] = symbols
        self.file_members[path_key] = flat_members
        for symbol in symbols:
            self.symbols.setdefault(symbol, set()).add(path_key)

    # -- parsing on a worker thread ------------------------------------
    def parse_buffer(self, path: Path, content: str):
        """Parse an editor snapshot without mutating the index."""
        path = Path(path).resolve()
        symbols, members = self._parse_one(path, content)
        return [(str(path), symbols, members)]

    def take_batch_paths(self, limit: int = 40) -> List[Path]:
        """Reserve the next pending paths so they can be parsed elsewhere."""
        if not self._pending:
            return []
        end = min(len(self._pending), self._pending_index + max(1, int(limit)))
        batch = self._pending[self._pending_index:end]
        self._pending_index = end
        if self._pending_index >= len(self._pending):
            self._pending = []
            self._pending_index = 0
        return batch

    def parse_files(self, paths: Iterable[Path]) -> List[Tuple[str, Set[str], Dict[str, Set[str]]]]:
        """Parse *paths* without touching index state (worker-thread safe)."""
        parsed = []
        for path in paths:
            try:
                path = Path(path)
                symbols, members = self._parse_one(path)
                parsed.append((str(path.resolve()), symbols, members))
            except Exception:
                # One unreadable/odd file must not abort the whole index.
                continue
        return parsed

    def apply_parsed(self, parsed) -> None:
        """Merge results of :meth:`parse_files` into the index (GUI thread)."""
        for path_key, symbols, members in parsed or []:
            self._store(path_key, symbols, members)

    def _extract(self, path: Path, code: str) -> Tuple[Set[str], Dict[str, Set[str]]]:
        symbols: Set[str] = set()
        members: Dict[str, Set[str]] = {}
        if path.suffix.lower() in {".py", ".pyw"}:
            try:
                tree = ast.parse(code)
            except SyntaxError:
                tree = None
            if tree is not None:
                self._collect_declarations(tree.body, symbols, members)
                return symbols, members

        patterns = [
            r"\b(?:class|interface|struct|enum|type)\s+([A-Za-z_]\w*)",
            r"\b(?:def|func|fn|function|fun)\s+([A-Za-z_]\w*)",
            r"\b(?:const|let|var|val|public|private|static)\s+([A-Za-z_]\w*)",
            r"\b([A-Za-z_]\w*)\s*=\s*(?:function|\([^\n]*\)\s*=>)",
        ]
        for pattern in patterns:
            symbols.update(re.findall(pattern, code))
        return symbols, members

    @classmethod
    def _collect_declarations(cls, statements, symbols: Set[str],
                              members: Dict[str, Set[str]]) -> None:
        """Collect top-level declarations without walking expressions.

        ``ast.walk`` visited every name of every expression, so refreshing the
        index for a 2.8k-line module blocked the GUI thread for ~100 ms — and
        while the GUI thread works, every animation in the window is frozen.
        Declarations live in statement lists, which are cheap to scan.
        """
        for node in statements:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                symbols.add(node.name)
            elif isinstance(node, ast.ClassDef):
                symbols.add(node.name)
                members[node.name] = cls._class_members(node.body)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    symbols.add(alias.asname or alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name != "*":
                        symbols.add(alias.asname or alias.name)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                cls._add_targets(node, symbols)
            elif isinstance(node, (ast.If, ast.Try, ast.With)):
                # Conditional imports and platform-dependent declarations.
                nested = list(getattr(node, "body", []) or [])
                nested += list(getattr(node, "orelse", []) or [])
                nested += list(getattr(node, "finalbody", []) or [])
                for handler in getattr(node, "handlers", []) or []:
                    nested += list(getattr(handler, "body", []) or [])
                cls._collect_declarations(nested, symbols, members)

    @staticmethod
    def _class_members(statements) -> Set[str]:
        names: Set[str] = set()
        for child in statements:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(child.name)
            elif isinstance(child, (ast.Assign, ast.AnnAssign)):
                WorkspaceIndex._add_targets(child, names)
        return names

    @staticmethod
    def _add_targets(node, out: Set[str]) -> None:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if isinstance(target, ast.Name):
                out.add(target.id)
            elif isinstance(target, (ast.Tuple, ast.List)):
                for element in target.elts:
                    if isinstance(element, ast.Name):
                        out.add(element.id)

    def apply_analysis(self, analysis) -> None:
        """Merge Project Intelligence's canonical structural tree into completion data."""
        self._completion_symbols = None
        self.structure_symbols.clear()
        self.structure_members.clear()
        nodes = getattr(analysis, "structure_nodes", []) or []
        by_parent = {}
        for node in nodes:
            by_parent.setdefault(getattr(node, "parent_id", ""), []).append(node)
            file_key = str(getattr(node, "file", ""))
            if file_key:
                self.structure_symbols.setdefault(file_key, set()).add(node.name)
        for node in nodes:
            children = by_parent.get(getattr(node, "id", ""), [])
            if children:
                self.structure_members[node.name] = {c.name for c in children if getattr(c, "name", None)}
                file_key = str(getattr(node, "file", ""))
                self.file_members.setdefault(file_key, set()).update(self.structure_members[node.name])
        for file_key, names in self.structure_symbols.items():
            self.file_symbols.setdefault(file_key, set()).update(names)
            for name in names:
                self.symbols.setdefault(name, set()).add(file_key)

    def complete_members(self, class_name: str, prefix: str = "") -> List[str]:
        values = set(self.class_members.get(class_name, set())) | set(self.structure_members.get(class_name, set()))
        p = prefix.lower()
        return sorted([v for v in values if v.lower().startswith(p)], key=str.lower)

    def complete(self, prefix: str = "", language: str = "", limit: Optional[int] = None) -> List[str]:
        if self._completion_symbols is None:
            self._completion_symbols = sorted((name.lower(), name) for name in self.symbols)
        folded = prefix.lower()
        start = bisect_left(self._completion_symbols, (folded, ""))
        result = []
        for index in range(start, len(self._completion_symbols)):
            key, name = self._completion_symbols[index]
            if not key.startswith(folded) or (limit is not None and len(result) >= limit):
                break
            result.append(name)
        return result

    def describe(self, symbol: str) -> str:
        locations = self.symbols.get(symbol, set())
        if not locations:
            return "Workspace symbol"
        if self.root:
            try:
                relative = Path(next(iter(locations))).relative_to(self.root)
                return f"Workspace • {relative}"
            except ValueError:
                pass
        return "Workspace symbol"

    def all_symbols(self) -> List[str]:
        return sorted(self.symbols)
