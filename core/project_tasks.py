"""Задачи проекта в ``.kvelyra/tasks.json`` (без зависимостей от Qt)."""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from core.project_state import project_state_file

__all__ = [
    "Task",
    "TaskAnchor",
    "TaskStore",
    "CodeTaskScanner",
    "locate_symbol",
    "refresh_anchor",
    "resolve_anchor_path",
    "STATUSES",
    "PRIORITIES",
    "ANCHOR_KINDS",
    "ANCHOR_STATES",
]

ANCHOR_KINDS = {
    "code": "Код",
    "symbol": "Объект кода",
    "document": "Документ",
    "asset": "Ресурс",
}

# Состояние привязки задачи к месту в проекте.
ANCHOR_STATES = {
    "none": "Без привязки",
    "ok": "Привязка актуальна",
    "moved": "Объект переместился",
    "missing": "Привязка потеряна",
}

SOURCE_EXTENSIONS = {
    ".py", ".pyw", ".js", ".jsx", ".ts", ".tsx", ".java", ".c", ".h",
    ".cpp", ".hpp", ".cs", ".go", ".rs", ".php", ".rb", ".kt", ".swift",
}

_SYMBOL_SEARCH_SKIP_DIRS = {
    ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "env",
    "node_modules", "dist", "build", ".idea", ".vscode", ".kvelyra",
    ".codelane", ".pyscribe", ".pytest_cache", ".mypy_cache",
}


def resolve_anchor_path(project_root: Optional[str | Path], anchor: TaskAnchor) -> str:
    """Turn a project-relative anchor path into an absolute filesystem path."""
    if not anchor.has_target() or not anchor.path:
        return ""
    path = Path(anchor.path)
    if path.is_absolute():
        return str(path.resolve())
    if project_root:
        return str((Path(project_root) / path).resolve())
    return str(path)

STATUSES = {
    "todo": "К выполнению",
    "doing": "В работе",
    "done": "Готово",
}

PRIORITIES = {
    "urgent": "Срочный",
    "high": "Высокий",
    "medium": "Средний",
    "low": "Низкий",
}

_PRIORITY_ORDER = {"urgent": 0, "high": 1, "medium": 2, "low": 3}
_STATUS_ORDER = {"doing": 0, "todo": 1, "done": 2}


@dataclass
class TaskAnchor:
    """Место в проекте, к которому привязана задача.

    ``code`` — строка файла, ``symbol`` — объект кода (класс/функция/метод),
    ``document`` — страница документа, ``asset`` — файл ресурса. Для символа
    хранится и номер строки на момент привязки: если код сдвинулся, строка
    пересчитывается по имени объекта.
    """

    kind: str = ""
    path: str = ""
    line: int = 0
    column: int = 0
    page: int = 0
    mark: str = ""
    symbol: str = ""
    symbol_kind: str = ""

    def normalize(self) -> "TaskAnchor":
        kind = (self.kind or "").strip().lower()
        self.kind = kind if kind in ANCHOR_KINDS else ""
        self.path = (self.path or "").replace("\\", "/").strip().lstrip("/")
        self.line = max(0, int(self.line or 0))
        self.column = max(0, int(self.column or 0))
        self.page = max(0, int(self.page or 0))
        self.mark = (self.mark or "").strip()
        self.symbol = (self.symbol or "").strip()
        self.symbol_kind = (self.symbol_kind or "").strip().lower()
        if self.symbol and not self.kind:
            self.kind = "symbol"
        if self.has_target() and not self.mark:
            self.mark = uuid.uuid4().hex[:10]
        if self.has_target() and not self.kind:
            self.kind = "code"
        return self

    def has_target(self) -> bool:
        return bool(self.path or self.symbol)

    @classmethod
    def from_dict(cls, raw) -> "TaskAnchor":
        if not isinstance(raw, dict):
            return cls()
        return cls(
            kind=str(raw.get("kind", "")),
            path=str(raw.get("path", "")),
            line=int(raw.get("line", 0) or 0),
            column=int(raw.get("column", 0) or 0),
            page=int(raw.get("page", 0) or 0),
            mark=str(raw.get("mark", "")),
            symbol=str(raw.get("symbol", "")),
            symbol_kind=str(raw.get("symbol_kind", "")),
        ).normalize()

    @classmethod
    def for_code(cls, path: str, line: int = 0, column: int = 0) -> "TaskAnchor":
        return cls(kind="code", path=path, line=line, column=column).normalize()

    @classmethod
    def for_symbol(cls, path: str, symbol: str, line: int = 0,
                   symbol_kind: str = "") -> "TaskAnchor":
        """Привязка к объекту кода: ``Class.method`` в файле ``path``."""
        return cls(kind="symbol", path=path, line=line, symbol=symbol,
                   symbol_kind=symbol_kind).normalize()

    @classmethod
    def for_document(cls, path: str, page: int = 1) -> "TaskAnchor":
        return cls(kind="document", path=path, page=max(1, int(page or 1))).normalize()

    @classmethod
    def for_asset(cls, path: str) -> "TaskAnchor":
        return cls(kind="asset", path=path).normalize()

    @property
    def is_symbol(self) -> bool:
        return self.kind == "symbol" and bool(self.symbol)

    @property
    def file_name(self) -> str:
        return Path(self.path).name if self.path else ""

    @property
    def label(self) -> str:
        """Короткая метка для карточки: понятная человеку, без полного пути."""
        if not self.has_target():
            return ""
        if self.is_symbol:
            where = f"{self.file_name}:{self.line}" if self.line else self.file_name
            return f"{self.symbol} · {where}" if where else self.symbol
        if self.kind == "document":
            page = f" · стр. {self.page}" if self.page > 1 else ""
            return f"{self.file_name or self.path}{page}"
        if self.kind == "asset":
            return self.file_name or self.path
        return f"{self.path}:{self.line}" if self.line else self.path

    @property
    def describe(self) -> str:
        """Полное описание привязки для подсказки."""
        if not self.has_target():
            return ANCHOR_STATES["none"]
        kind = ANCHOR_KINDS.get(self.kind, self.kind or "Код")
        parts = [kind, self.path or self.symbol]
        if self.is_symbol:
            parts.append(self.symbol)
        if self.line:
            parts.append(f"строка {self.line}")
        if self.page:
            parts.append(f"страница {self.page}")
        return " · ".join(part for part in parts if part)


def _read_source_text(path: Path) -> str:
    try:
        if path.stat().st_size > 2 * 1024 * 1024:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _definitions_in_file(path: Path) -> List:
    """Объявления символов одного файла (ленивый импорт, без Qt)."""
    from core.workspace_index import definitions_in_source

    code = _read_source_text(path)
    if not code:
        return []
    try:
        return definitions_in_source(path, code)
    except Exception:  # pragma: no cover - парсер не должен ломать доску задач
        return []


def _pick_definition(definitions: Iterable, symbol: str, symbol_kind: str = ""):
    exact = [item for item in definitions if item.qualified_name == symbol]
    if symbol_kind:
        exact = [item for item in exact if item.kind == symbol_kind] or exact
    if exact:
        return exact[0]
    short = symbol.rsplit(".", 1)[-1]
    loose = [item for item in definitions if item.name == short]
    if symbol_kind:
        loose = [item for item in loose if item.kind == symbol_kind] or loose
    return loose[0] if loose else None


def _project_source_files(root: Path, limit: int):
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames
                       if name not in _SYMBOL_SEARCH_SKIP_DIRS
                       and not name.startswith(".")]
        for name in filenames:
            if Path(name).suffix.lower() not in SOURCE_EXTENSIONS:
                continue
            count += 1
            if count > limit:
                return
            yield Path(dirpath) / name


def _relative_to_root(root: Optional[Path], path: str | Path) -> str:
    source = Path(path)
    if root is None:
        return str(source).replace("\\", "/")
    try:
        return str(source.resolve().relative_to(root)).replace("\\", "/")
    except (ValueError, OSError):
        return str(source).replace("\\", "/")


def locate_symbol(project_root: Optional[str | Path], anchor: TaskAnchor,
                  max_files: int = 400):
    """Найти объявление объекта кода, к которому привязана задача.

    Сначала ищется в сохранённом файле, затем — по проекту: файл мог быть
    переименован, а объект — переехать в другой модуль.
    """
    if not isinstance(anchor, TaskAnchor) or not anchor.symbol:
        return None
    root = Path(project_root).resolve() if project_root else None
    candidates: List[Path] = []
    if anchor.path:
        candidate = Path(anchor.path)
        if not candidate.is_absolute() and root is not None:
            candidate = root / anchor.path
        if candidate.is_file():
            candidates.append(candidate)
    for path in candidates:
        found = _pick_definition(_definitions_in_file(path), anchor.symbol,
                                 anchor.symbol_kind)
        if found is not None:
            return found
    if root is None or not root.is_dir():
        return None
    known = {path.resolve() for path in candidates}
    for path in _project_source_files(root, max_files):
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved in known:
            continue
        found = _pick_definition(_definitions_in_file(path), anchor.symbol,
                                 anchor.symbol_kind)
        if found is not None:
            return found
    return None


def refresh_anchor(project_root: Optional[str | Path],
                   anchor: TaskAnchor) -> tuple[str, TaskAnchor]:
    """Проверить привязку и подтянуть её к текущему состоянию проекта.

    Возвращает состояние из :data:`ANCHOR_STATES` и саму привязку: для объекта
    кода поля ``path``/``line``/``symbol`` обновляются на месте, поэтому задача
    следует за сдвинутым или переименованным объектом.
    """
    if not isinstance(anchor, TaskAnchor) or not anchor.has_target():
        return "none", anchor
    anchor.normalize()
    if not anchor.is_symbol:
        abs_path = resolve_anchor_path(project_root, anchor)
        if abs_path and Path(abs_path).is_file():
            return "ok", anchor
        return "missing", anchor
    found = locate_symbol(project_root, anchor)
    if found is None:
        return "missing", anchor
    root = Path(project_root).resolve() if project_root else None
    rel = _relative_to_root(root, found.file_path)
    moved = (int(found.line or 0) != int(anchor.line or 0)
             or rel != anchor.path
             or found.qualified_name != anchor.symbol)
    anchor.path = rel or anchor.path
    anchor.line = int(found.line or 0) or anchor.line
    anchor.symbol = found.qualified_name
    anchor.symbol_kind = found.kind
    return ("moved" if moved else "ok"), anchor


@dataclass
class Task:
    """One item on the project board."""

    title: str
    details: str = ""
    status: str = "todo"
    priority: str = "medium"
    file: str = ""
    line: int = 0
    anchor: TaskAnchor = field(default_factory=TaskAnchor)
    tag: str = "TASK"
    author: str = ""
    source: str = "manual"      # manual | code | analysis
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)
    spent_seconds: float = 0.0   # накопленное время в фокусе (помидоры)
    pomodoros: int = 0           # сколько завершённых интервалов зачтено

    def normalize(self) -> "Task":
        self.status = self.status if self.status in STATUSES else "todo"
        self.priority = self.priority if self.priority in PRIORITIES else "medium"
        self.title = (self.title or "").strip() or "Без названия"
        self.line = int(self.line or 0)
        if not isinstance(self.anchor, TaskAnchor):
            self.anchor = TaskAnchor.from_dict(self.anchor)
        self.anchor.normalize()
        if self.anchor.has_target():
            if self.anchor.kind == "code":
                self.file = self.anchor.path
                self.line = self.anchor.line
            elif self.anchor.kind == "symbol":
                self.file = self.anchor.path or self.file
                self.line = self.anchor.line or self.line
        elif self.file:
            self.anchor = TaskAnchor.for_code(self.file, self.line).normalize()
        self.tag = (self.tag or "TASK").upper()
        self.author = (self.author or "").strip()
        try:
            self.spent_seconds = max(0.0, float(self.spent_seconds or 0.0))
        except (TypeError, ValueError):
            self.spent_seconds = 0.0
        try:
            self.pomodoros = max(0, int(self.pomodoros or 0))
        except (TypeError, ValueError):
            self.pomodoros = 0
        return self

    @property
    def rel_file(self) -> str:
        return self.file

    @property
    def is_done(self) -> bool:
        return self.status == "done"

    @property
    def has_anchor(self) -> bool:
        return self.anchor.has_target()

    @property
    def anchor_label(self) -> str:
        """Метка задачи по проекту: «файл:строка», объект кода, страница."""
        return self.anchor.label

    @property
    def location_markdown(self) -> str:
        """Короткая ссылка на место в проекте для экспорта в Markdown."""
        anchor = self.anchor
        if anchor.has_target():
            if anchor.is_symbol:
                line = f":{anchor.line}" if anchor.line else ""
                return f"`{anchor.path}{line}` · `{anchor.symbol}`"
            if anchor.kind == "document":
                page = f", стр. {anchor.page}" if anchor.page else ""
                return f"`{anchor.path}`{page}"
            if anchor.kind == "asset":
                return f"`{anchor.path}`"
            line = f":{anchor.line}" if anchor.line else ""
            return f"`{anchor.path}{line}`"
        if self.file:
            return f"`{self.file}:{self.line}`" if self.line else f"`{self.file}`"
        return ""

    @property
    def sort_key(self):
        return (_STATUS_ORDER.get(self.status, 9),
                _PRIORITY_ORDER.get(self.priority, 9),
                self.file.lower(),
                self.line,
                self.title.lower())


class TaskStore:
    """Loads, edits and persists the task list of one project."""

    FILE_NAME = "tasks.json"

    def __init__(self, project_root: Optional[str] = None):
        self.root: Optional[Path] = None
        self.tasks: List[Task] = []
        self.error: str = ""
        if project_root:
            self.set_root(project_root)

    # -- storage -------------------------------------------------------
    @property
    def path(self) -> Optional[Path]:
        if self.root is None:
            return None
        return project_state_file(self.root, self.FILE_NAME)

    def set_root(self, project_root: Optional[str]) -> None:
        self.root = Path(project_root).resolve() if project_root else None
        self.tasks = []
        self.error = ""
        if self.root is not None:
            self.load()

    def load(self) -> List[Task]:
        """Read the board; a missing or broken file means an empty board."""
        self.tasks = []
        self.error = ""
        path = self.path
        if path is None or not path.is_file():
            return self.tasks
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self.error = f"Не удалось прочитать задачи: {exc}"
            return self.tasks
        items = data.get("tasks", []) if isinstance(data, dict) else data
        if not isinstance(items, list):
            return self.tasks
        for raw in items:
            if not isinstance(raw, dict):
                continue
            try:
                self.tasks.append(Task(
                    title=str(raw.get("title", "")),
                    details=str(raw.get("details", "")),
                    status=str(raw.get("status", "todo")),
                    priority=str(raw.get("priority", "medium")),
                    file=str(raw.get("file", "")),
                    line=int(raw.get("line", 0) or 0),
                    anchor=TaskAnchor.from_dict(raw.get("anchor")),
                    tag=str(raw.get("tag", "TASK")),
                    author=str(raw.get("author", "")),
                    source=str(raw.get("source", "manual")),
                    id=str(raw.get("id") or uuid.uuid4().hex[:12]),
                    created=float(raw.get("created", time.time())),
                    updated=float(raw.get("updated", time.time())),
                    spent_seconds=float(raw.get("spent_seconds", 0.0) or 0.0),
                    pomodoros=int(raw.get("pomodoros", 0) or 0),
                ).normalize())
            except (TypeError, ValueError):
                continue
        self._sort()
        return self.tasks

    def save(self) -> bool:
        """Write the board; never raises (returns False and sets ``error``)."""
        path = self.path
        if path is None:
            self.error = "Проект не открыт"
            return False
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "updated": time.time(),
                "tasks": [asdict(task) for task in self.tasks],
            }
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                            encoding="utf-8")
            self.error = ""
            return True
        except OSError as exc:
            self.error = f"Не удалось сохранить задачи: {exc}"
            return False

    # -- editing -------------------------------------------------------
    def add(self, title: str, details: str = "", priority: str = "medium",
            file: str = "", line: int = 0, source: str = "manual",
            tag: str = "TASK", author: str = "",
            anchor: Optional[TaskAnchor] = None, symbol: str = "",
            symbol_kind: str = "") -> Task:
        loc_anchor = anchor
        if loc_anchor is None and file:
            if symbol:
                loc_anchor = TaskAnchor.for_symbol(file, symbol, line, symbol_kind)
            else:
                loc_anchor = TaskAnchor.for_code(file, line)
        elif loc_anchor is not None and symbol and not loc_anchor.symbol:
            loc_anchor.symbol = symbol
            loc_anchor.symbol_kind = symbol_kind or loc_anchor.symbol_kind
            loc_anchor.normalize()
        task = Task(
            title=title,
            details=details,
            priority=priority,
            file=file,
            line=line,
            anchor=loc_anchor or TaskAnchor(),
            source=source,
            tag=tag,
            author=author,
        ).normalize()
        if task.has_anchor and task.anchor.is_symbol and not task.anchor.line:
            found = locate_symbol(self.root, task.anchor)
            if found is not None:
                task.anchor.line = int(found.line or 0)
                task.anchor.symbol = found.qualified_name
                task.anchor.symbol_kind = found.kind
                task.line = task.anchor.line
                task.file = task.anchor.path or task.file
        self.tasks.append(task)
        self._sort()
        self.save()
        return task

    def find(self, task_id: str) -> Optional[Task]:
        for task in self.tasks:
            if task.id == task_id:
                return task
        return None

    def update(self, task_id: str, **changes) -> Optional[Task]:
        task = self.find(task_id)
        if task is None:
            return None
        for key, value in changes.items():
            if hasattr(task, key) and key not in ("id", "created"):
                setattr(task, key, value)
        task.updated = time.time()
        task.normalize()
        self._sort()
        self.save()
        return task

    def set_status(self, task_id: str, status: str) -> Optional[Task]:
        return self.update(task_id, status=status)

    def set_anchor(self, task_id: str, anchor: Optional[TaskAnchor]) -> Optional[Task]:
        """Перепривязать задачу к месту в проекте или снять привязку."""
        task = self.find(task_id)
        if task is None:
            return None
        if anchor is None or not anchor.has_target():
            task.anchor = TaskAnchor()
            task.file = ""
            task.line = 0
            task.anchor_state = "none"
        else:
            task.anchor = anchor if isinstance(anchor, TaskAnchor) else TaskAnchor.from_dict(anchor)
            task.anchor.normalize()
            if task.anchor.is_symbol and not task.anchor.line:
                found = locate_symbol(self.root, task.anchor)
                if found is not None:
                    task.anchor.line = int(found.line or 0)
                    task.anchor.symbol = found.qualified_name
                    task.anchor.symbol_kind = found.kind
            task.file = task.anchor.path
            task.line = task.anchor.line
            task.anchor_state = "ok"
        task.updated = time.time()
        task.normalize()
        self._sort()
        self.save()
        return task

    def sync_anchors(self) -> Dict[str, int]:
        """Актуализировать привязки: задачи следуют за сдвинутым кодом.

        Возвращает счётчики по состояниям плюс ``checked`` — сколько привязок
        проверено. Файл задач перезаписывается только если что-то изменилось.
        """
        counts = {state: 0 for state in ANCHOR_STATES}
        counts["checked"] = 0
        changed = False
        for task in self.tasks:
            if not task.has_anchor:
                continue
            state, anchor = refresh_anchor(self.root, task.anchor)
            counts[state] = counts.get(state, 0) + 1
            counts["checked"] += 1
            task.anchor_state = state
            if state == "moved":
                changed = True
            if anchor.kind in ("code", "symbol") and anchor.path:
                if task.file != anchor.path or task.line != anchor.line:
                    task.file = anchor.path
                    task.line = anchor.line
                    changed = True
        if changed:
            self.save()
        return counts

    def add_spent(self, task_id: str, seconds: float, pomodoros: int = 0) -> Optional[Task]:
        """Book focused time to a task; returns the task or ``None`` if missing."""
        task = self.find(task_id)
        if task is None:
            return None
        try:
            extra = max(0.0, float(seconds or 0.0))
        except (TypeError, ValueError):
            extra = 0.0
        task.spent_seconds = max(0.0, float(task.spent_seconds or 0.0) + extra)
        task.pomodoros = max(0, int(task.pomodoros or 0) + max(0, int(pomodoros or 0)))
        task.updated = time.time()
        self.save()
        return task

    @staticmethod
    def duplicate_key(task: Task) -> tuple:
        """Identity used to skip re-adding the same analyzer finding."""
        anchor = task.anchor if isinstance(task.anchor, TaskAnchor) else TaskAnchor()
        path_key = (anchor.path if anchor.has_target() else task.file or "")
        file_key = str(path_key).replace("\\", "/").strip().lower()
        title_key = " ".join(str(task.title or "").split()).lower()
        return (
            str(task.source or "").strip().lower(),
            (anchor.kind or "code").strip().lower(),
            file_key,
            int(anchor.line or task.line or 0),
            int(anchor.page or 0),
            str(anchor.symbol or "").strip().lower(),
            title_key,
        )

    def add_many(self, tasks: Iterable[Task]) -> tuple[List[Task], int]:
        """Append several tasks at once, skipping duplicates, save once.

        Returns ``(added, skipped)``. A task is considered a duplicate when an
        existing task (any status) has the same source, file, line and title.
        """
        existing = {self.duplicate_key(task) for task in self.tasks}
        added: List[Task] = []
        skipped = 0
        for task in tasks:
            task.normalize()
            key = self.duplicate_key(task)
            if key in existing:
                skipped += 1
                continue
            existing.add(key)
            self.tasks.append(task)
            added.append(task)
        if added:
            self._sort()
            self.save()
        return added, skipped

    def toggle_done(self, task_id: str) -> Optional[Task]:
        task = self.find(task_id)
        if task is None:
            return None
        return self.set_status(task_id, "todo" if task.is_done else "done")

    def remove(self, task_id: str) -> bool:
        before = len(self.tasks)
        self.tasks = [t for t in self.tasks if t.id != task_id]
        if len(self.tasks) == before:
            return False
        self.save()
        return True

    def clear_done(self) -> int:
        done = [t for t in self.tasks if t.is_done]
        if not done:
            return 0
        self.tasks = [t for t in self.tasks if not t.is_done]
        self.save()
        return len(done)

    # -- queries -------------------------------------------------------
    def filtered(self, status: Optional[str] = None) -> List[Task]:
        if not status:
            return list(self.tasks)
        return [t for t in self.tasks if t.status == status]

    def stats(self) -> Dict[str, int]:
        result = {key: 0 for key in STATUSES}
        for task in self.tasks:
            result[task.status] = result.get(task.status, 0) + 1
        result["total"] = len(self.tasks)
        return result

    def _sort(self) -> None:
        self.tasks.sort(key=lambda task: task.sort_key)

    # -- export --------------------------------------------------------
    def export_markdown(
        self,
        filepath: Optional[str | Path] = None,
        include_code_tasks: Optional[List[Task]] = None,
        include_done: bool = True,
    ) -> str:
        """Export tasks into GitHub-flavored Markdown document."""
        lines = ["# Задачи проекта (Project Tasks & To Do)\n"]

        all_tasks = list(self.tasks)
        if include_code_tasks:
            all_tasks.extend(include_code_tasks)

        todo_tasks = [t for t in all_tasks if not t.is_done]
        done_tasks = [t for t in all_tasks if t.is_done]

        if todo_tasks:
            lines.append("## К выполнению\n")
            for t in todo_tasks:
                location = t.location_markdown
                loc = f" ({location})" if location else ""
                prio = f"**[{t.priority.upper()}]** " if t.priority in ("urgent", "high") else ""
                lines.append(f"- [ ] {prio}{t.title}{loc}")
            lines.append("")

        if done_tasks and include_done:
            lines.append("## Завершено\n")
            for t in done_tasks:
                location = t.location_markdown
                loc = f" ({location})" if location else ""
                lines.append(f"- [x] {t.title}{loc}")
            lines.append("")

        md_content = "\n".join(lines)
        if filepath:
            Path(filepath).write_text(md_content, encoding="utf-8")
        return md_content

    def export_json(self, filepath: Optional[str | Path] = None, include_code_tasks: Optional[List[Task]] = None) -> str:
        """Export tasks as JSON string and optionally save to file."""
        all_tasks = list(self.tasks)
        if include_code_tasks:
            all_tasks.extend(include_code_tasks)
        payload = {
            "version": 1,
            "exported": time.time(),
            "count": len(all_tasks),
            "tasks": [asdict(t) for t in all_tasks],
        }
        json_content = json.dumps(payload, ensure_ascii=False, indent=2)
        if filepath:
            Path(filepath).write_text(json_content, encoding="utf-8")
        return json_content


SKIP_DIRS = {
    ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "env",
    "node_modules", "dist", "build", ".idea", ".vscode", ".kvelyra", ".codelane", ".pyscribe",
    ".pytest_cache", ".mypy_cache"
}

CODE_TASK_REGEX = re.compile(
    r'(?:#|//|/\*|\*|--|;)\s*(TODO|FIXME|HACK|BUG|XXX|OPTIMIZE|TEMP)(?:\(([^)]+)\))?\s*[:\-]?\s*(.*)$',
    re.IGNORECASE
)

TAG_PRIORITIES = {
    "FIXME": "urgent",
    "BUG": "urgent",
    "HACK": "high",
    "XXX": "high",
    "TODO": "medium",
    "OPTIMIZE": "low",
    "TEMP": "low",
}


class CodeTaskScanner:
    """Scans project files for in-code TODO/FIXME/BUG/HACK task comments."""

    @classmethod
    def scan_text(
        cls,
        text: str,
        file_path: str = "",
        root: Optional[Path] = None,
        rel_path: str = "",
    ) -> List[Task]:
        """Scan buffer text and return extracted tasks."""
        tasks: List[Task] = []
        rel_file = rel_path
        if not rel_file and file_path:
            p = Path(file_path)
            if root:
                try:
                    rel_file = str(p.relative_to(root)).replace("\\", "/")
                except ValueError:
                    rel_file = str(p).replace("\\", "/")
            else:
                rel_file = str(p).replace("\\", "/")

        for line_num, line in enumerate(text.splitlines(), start=1):
            m = CODE_TASK_REGEX.search(line)
            if not m:
                continue
            tag = m.group(1).upper()
            opts = (m.group(2) or "").strip()
            raw_desc = (m.group(3) or "").strip().rstrip("*/").strip() or tag
            priority = TAG_PRIORITIES.get(tag, "medium")
            author = ""
            if opts:
                for part in opts.split(","):
                    p_clean = part.strip()
                    if p_clean.startswith("@"):
                        author = p_clean
                    elif p_clean.lower() in PRIORITIES:
                        priority = p_clean.lower()

            # Stable task id
            task_id = f"code_{hash(f'{rel_file}:{line_num}:{tag}') & 0xFFFFFFFF:08x}"
            rel = rel_file or file_path
            task = Task(
                id=task_id,
                title=f"[{tag}] {raw_desc}",
                details=raw_desc,
                status="todo",
                priority=priority,
                file=rel,
                line=line_num,
                anchor=TaskAnchor.for_code(rel, line_num),
                tag=tag,
                author=author,
                source="code",
            ).normalize()
            tasks.append(task)
        return tasks

    @classmethod
    def scan_file(cls, file_path: Path | str, root: Optional[Path] = None) -> List[Task]:
        """Scan a single file on disk."""
        p = Path(file_path)
        if not p.is_file():
            return []
        try:
            if p.stat().st_size > 2 * 1024 * 1024:
                return []
            text = p.read_text(encoding="utf-8", errors="replace")
            return cls.scan_text(text, file_path=str(p), root=root)
        except Exception:
            return []

    @classmethod
    def scan_project(cls, root_path: Path | str, max_files: int = 1500) -> List[Task]:
        """Walk project directory and collect all code tasks."""
        root = Path(root_path).resolve()
        if not root.is_dir():
            return []
        tasks: List[Task] = []
        count = 0
        valid_extensions = {
            ".py", ".js", ".ts", ".jsx", ".tsx", ".c", ".cpp", ".h", ".hpp",
            ".cs", ".go", ".rs", ".java", ".php", ".rb", ".sh", ".sql",
            ".yaml", ".yml", ".md", ".txt"
        }
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            for f in filenames:
                count += 1
                if count > max_files:
                    break
                fp = Path(dirpath) / f
                if fp.suffix.lower() in valid_extensions:
                    file_tasks = cls.scan_file(fp, root=root)
                    tasks.extend(file_tasks)
            if count > max_files:
                break
        return tasks
