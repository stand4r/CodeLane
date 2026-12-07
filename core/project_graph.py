"""Offline project graph: analyzers, scenario links, tasks and git.

A symbol question is answered from this index. The model receives the
definition, its neighbours, an open task, a scenario link and the git mark
instead of the surrounding source.
"""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Dict, List, Optional, Tuple

from core.analyzers.registry import analyzer_map
from core.logging_config import get_logger
from core.subprocess_utils import run_hidden

logger = get_logger("project_graph")

ALL_ANALYZERS = frozenset(analyzer_map())
_SKIP_DIRS = {
    ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "env", "node_modules",
    "dist", "build", ".idea", ".vscode", ".kvelyra", ".codelane", ".pyscribe",
}
_SOURCE_SUFFIXES = {
    ".py", ".pyw", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".java", ".c", ".h",
    ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx", ".go", ".rs", ".cs", ".php", ".rb",
    ".swift", ".kt", ".kts", ".scala", ".dart", ".lua", ".sh", ".bash", ".sql",
}
_IDENTIFIER = re.compile(r"^[A-Za-z_][\w.]*$")
_LOCK = Lock()
_CACHE: Dict[str, Tuple[tuple, "ProjectGraph"]] = {}


@dataclass
class ProjectGraph:
    root: str
    symbols: Dict[str, List[dict]] = field(default_factory=dict)
    issues: Dict[str, List[dict]] = field(default_factory=dict)
    imports_of: Dict[str, List[str]] = field(default_factory=dict)
    imported_by: Dict[str, List[str]] = field(default_factory=dict)
    tasks: List[dict] = field(default_factory=list)
    scenarios: List[dict] = field(default_factory=list)
    git: Dict[str, str] = field(default_factory=dict)
    git_state: str = "не репозиторий"
    files: int = 0
    symbol_count: int = 0
    edge_count: int = 0
    backends: Dict[str, str] = field(default_factory=dict)
    health: str = ""
    analyzers: Tuple[str, ...] = ()

    def lookup(self, terms: List[str], limit: int = 8) -> Optional[str]:
        """Compact answer when every term is a symbol, issue or debt tag."""
        blocks = []
        for term in terms:
            key = term.casefold()
            hits = self.symbols.get(key) or self.issues.get(key)
            if not hits:
                return None
            blocks.append(self._format_term(term, hits[:limit], len(hits)))
        text = "\n\n".join(blocks)
        return text if text else None

    def overview(self, limit: int = 12) -> str:
        lines = [
            "Офлайн-граф проекта. Анализаторы: " + ", ".join(self.analyzers) + ".",
            f"Файлов {self.files}, символов {self.symbol_count}, связей {self.edge_count}.",
        ]
        if self.health:
            lines.append("Качество: " + self.health)
        if self.backends:
            lines.append("Движки: " + ", ".join(f"{name}={state}" for name, state in sorted(self.backends.items())))
        modules = sorted(self.imports_of, key=lambda path: (-len(self.imported_by.get(path, [])), path))
        if modules:
            lines.append("Модули:")
            for path in modules[:limit]:
                lines.append(
                    f"  {path} — импортирует {len(self.imports_of.get(path, []))}, "
                    f"его импортируют {len(self.imported_by.get(path, []))}"
                )
        if self.tasks:
            lines.append("Задачи:")
            for task in self.tasks[:limit]:
                mark = task.get("anchor") or (
                    f"{task['file']}:{task['line']}" if task.get("file") else ""
                )
                place = f" — {mark}" if mark else ""
                lines.append(f"  [{task['status']}] {task['title']}{place}")
        if self.scenarios:
            lines.append("Сценарии:")
            for page in self.scenarios[:limit]:
                links = ", ".join(f"{label} {path}:{line}" for label, path, line in page["links"][:3])
                lines.append(f"  {page['title']}" + (f" — {links}" if links else ""))
        lines.append("Git: " + self._git_summary(limit))
        return "\n".join(lines)

    def _format_term(self, term: str, hits: List[dict], total: int) -> str:
        lines = [f"{term} — офлайн-граф, без текста файла."]
        for hit in hits:
            place = f"{hit['file']}:{hit['line']}"
            detail = hit.get("detail") or hit["kind"]
            lines.append(f"{place}: {hit['kind']} {hit['name']} — {detail}")
            path = hit["file"]
            imports = self.imports_of.get(path) or []
            callers = self.imported_by.get(path) or []
            if imports:
                lines.append("  импортирует: " + ", ".join(imports[:6]))
            if callers:
                lines.append("  импортируют: " + ", ".join(callers[:6]))
            linked = [task for task in self.tasks if task.get("file") == path]
            for task in linked[:3]:
                lines.append(f"  задача [{task['status']}] {task['title']}")
            for page in self.scenarios:
                for label, link_path, line in page["links"]:
                    if link_path == path:
                        lines.append(f"  сценарий {page['title']}: {label} {link_path}:{line}")
            mark = self.git.get(path)
            if mark:
                lines.append(f"  git: {mark} {path}")
        if total > len(hits):
            lines.append(f"ещё {total - len(hits)}")
        return "\n".join(lines)

    def _git_summary(self, limit: int) -> str:
        if not self.git:
            return self.git_state
        shown = list(self.git.items())[:limit]
        body = ", ".join(f"{mark} {path}" for path, mark in shown)
        extra = len(self.git) - len(shown)
        return body + (f" и ещё {extra}" if extra else "")


def answer_identifiers(root, terms: List[str], limit: int = 8) -> Optional[str]:
    if not terms or any(_IDENTIFIER.fullmatch(term) is None for term in terms):
        return None
    try:
        graph = load_graph(root)
    except Exception:
        logger.warning("Offline graph was not built", exc_info=True)
        return None
    if graph is None:
        return None
    return graph.lookup(terms, limit)


def project_overview(root, limit: int = 12) -> str:
    try:
        graph = load_graph(root)
    except Exception:
        logger.warning("Offline graph was not built", exc_info=True)
        return "Офлайн-граф недоступен."
    if graph is None:
        return "Проект не открыт."
    return graph.overview(limit)


def load_graph(root) -> Optional[ProjectGraph]:
    if not root:
        return None
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        return None
    stamp = _fingerprint(root_path)
    key = str(root_path)
    with _LOCK:
        cached = _CACHE.get(key)
        if cached is not None and cached[0] == stamp:
            return cached[1]
    graph = _build(root_path)
    with _LOCK:
        _CACHE[key] = (stamp, graph)
    return graph


def clear_graph_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def _fingerprint(root: Path) -> tuple:
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in _SKIP_DIRS and not name.startswith(".")]
        for name in filenames:
            if Path(name).suffix.lower() not in _SOURCE_SUFFIXES:
                continue
            path = Path(dirpath) / name
            try:
                stat = path.stat()
            except OSError:
                continue
            files.append((path.relative_to(root).as_posix(), stat.st_mtime_ns, stat.st_size))
    files.sort()
    # File stats and the git index clock are enough. Running ``git status``
    # on every lookup cost more than the scan it was meant to replace.
    return (tuple(files), _state_stamp(root), _git_stamp(root))


def _state_stamp(root: Path) -> tuple:
    from core.project_state import project_data_dir, project_state_file

    parts = []
    tasks = project_state_file(root, "tasks.json")
    parts.append(_stat_stamp(tasks))
    folder = project_data_dir(root) / "scenarios"
    if folder.is_dir():
        for path in sorted(folder.glob("*.md")):
            parts.append((path.name, _stat_stamp(path)))
    return tuple(parts)


def _stat_stamp(path: Optional[Path]):
    if path is None or not path.is_file():
        return None
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def _build(root: Path) -> ProjectGraph:
    from core.project_intelligence import ProjectIntelligenceEngine

    engine = ProjectIntelligenceEngine(str(root), enabled_analyzers=set(ALL_ANALYZERS))
    engine.time_budget_sec = 20.0
    analysis = engine.analyze()
    graph = ProjectGraph(root=str(root), analyzers=tuple(sorted(ALL_ANALYZERS)))
    graph.files = len(analysis.files)
    graph.symbol_count = len(analysis.symbols)
    graph.backends = dict(analysis.backend_status)
    if analysis.health_summary:
        summary = analysis.health_summary
        graph.health = f"{summary.get('grade', analysis.health_grade)} {summary.get('score', analysis.health_score)}"
    module_file = {}
    for info in analysis.files.values():
        module_file[info.module] = _rel(root, info.path)
    for info in analysis.files.values():
        rel = _rel(root, info.path)
        graph.imports_of.setdefault(rel, [])
    for source, target in analysis.dependencies:
        src = module_file.get(source)
        dst = module_file.get(target)
        if not src or not dst or src == dst:
            continue
        if dst not in graph.imports_of[src]:
            graph.imports_of[src].append(dst)
        graph.imported_by.setdefault(dst, [])
        if src not in graph.imported_by[dst]:
            graph.imported_by[dst].append(src)
        graph.edge_count += 1
    for symbol in analysis.symbols:
        record = {
            "name": symbol.name,
            "kind": symbol.kind,
            "file": _rel(root, symbol.file),
            "line": symbol.line,
            "detail": symbol.signature or symbol.kind,
        }
        graph.symbols.setdefault(symbol.name.casefold(), []).append(record)
    for issue in analysis.issues:
        record = {
            "name": issue.code,
            "kind": issue.severity,
            "file": _rel(root, issue.file),
            "line": issue.line,
            "detail": issue.message[:180],
        }
        graph.issues.setdefault(issue.code.casefold(), []).append(record)
    for item in analysis.health_debt_items:
        tag = str(item.get("tag") or "")
        if not tag:
            continue
        record = {
            "name": tag,
            "kind": str(item.get("kind") or "debt"),
            "file": _rel(root, item.get("file") or ""),
            "line": int(item.get("line") or 1),
            "detail": str(item.get("description") or tag)[:180],
        }
        graph.issues.setdefault(tag.casefold(), []).append(record)
    graph.tasks = _tasks(root)
    graph.scenarios = _scenarios(root)
    graph.git, graph.git_state = _git(root)
    return graph


def _rel(root: Path, path) -> str:
    candidate = Path(str(path))
    try:
        return candidate.resolve().relative_to(root).as_posix()
    except (OSError, ValueError):
        text = str(path).replace("\\", "/")
        prefix = str(root).replace("\\", "/") + "/"
        return text[len(prefix):] if text.startswith(prefix) else text


def _tasks(root: Path) -> List[dict]:
    from core.project_tasks import TaskStore

    store = TaskStore(str(root))
    rows = []
    for task in store.tasks:
        if task.status == "done":
            continue
        path = (task.file or task.anchor.path or "").replace("\\", "/").lstrip("/")
        rows.append({
            "title": task.title,
            "status": task.status,
            "file": path,
            "line": task.line or task.anchor.line or 0,
            # Метка задачи по проекту: объект кода, строка, страница или ресурс.
            "symbol": task.anchor.symbol,
            "anchor_kind": task.anchor.kind,
            "anchor": task.anchor.label,
        })
    return rows


def _scenarios(root: Path) -> List[dict]:
    from core.scenario import list_scenarios, load_scenario, parse_code_target
    import re

    link = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
    pages = []
    for entry in list_scenarios(root):
        text = load_scenario(root, entry.id) or ""
        links = []
        for match in link.finditer(text):
            path, line = parse_code_target(match.group(2))
            if path:
                links.append((match.group(1), path, line))
        pages.append({"title": entry.title, "links": links[:8]})
    return pages


def _git(root: Path):
    text = _git_text(root)
    if text is None:
        return {}, "не репозиторий"
    marks = {}
    for raw in text.splitlines():
        if len(raw) < 4:
            continue
        mark = raw[:2].strip() or raw[:2]
        path = raw[3:].strip().strip('"').replace("\\", "/")
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        marks[path] = mark
    return marks, "чисто" if not marks else f"{len(marks)} изменений"


def _git_stamp(root: Path):
    git_dir = root / ".git"
    if not git_dir.exists():
        return None
    return (_stat_stamp(git_dir / "HEAD"), _stat_stamp(git_dir / "index"))


def _git_text(root: Path) -> Optional[str]:
    try:
        result = run_hidden(
            ["git", "-C", str(root), "status", "--porcelain"],
            capture_output=True, text=True, timeout=4,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout or ""
