"""Regex/plain replacement planning with a preview step (no Qt here).

The panel never rewrites files directly: first a :class:`ReplacementPlan` is
built from the exact same bytes that will later be written, the user reviews
it, and :func:`apply_plan` writes those prepared payloads. Preview and apply
therefore cannot disagree about what changed.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional

from core.file_snapshot import snapshot_bytes, snapshot_file, write_if_unchanged
from core.ignore_rules import walk_files

MAX_FILE_BYTES = 2 * 1024 * 1024

SKIP_DIRS = {'.git', '__pycache__', '.venv', 'venv', 'node_modules', 'dist', 'build'}
BINARY_SUFFIXES = {
    '.bin', '.exe', '.out', '.dll', '.so', '.dylib', '.pyd', '.pyc', '.zip', '.gz',
    '.png', '.jpg', '.jpeg', '.gif', '.bmp', '.ico', '.pdf', '.woff', '.woff2', '.ttf',
}
MAX_PREVIEW_FILES = 200
MAX_SAMPLES_PER_FILE = 3

_GROUP_REF = re.compile(r'\$(\$|\{(\d+|[A-Za-z_][A-Za-z_0-9]*)\}|(\d+))')


class ReplacementError(ValueError):
    """Bad pattern or bad group reference in the replacement string."""


# Building blocks
def compile_search(query: str, *, regex: bool = True, whole_word: bool = False,
                   case_sensitive: bool = False) -> re.Pattern:
    """Compile a search query exactly the way the panel's search box does."""
    if regex:
        pattern = query
    else:
        pattern = re.escape(query)
        if whole_word:
            pattern = r'\b' + pattern + r'\b'
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.compile(pattern, flags)


def translate_dollar_refs(replacement: str) -> str:
    """Convert ``$1`` / ``${name}`` group references to Python syntax.

    Unmatched ``$`` is left alone so literal prices survive.
    """
    def _sub(match: re.Match) -> str:
        if match.group(1) == '$':
            return '$'
        ref = match.group(2) or match.group(3)
        return r'\g<%s>' % ref

    return _GROUP_REF.sub(_sub, replacement)


def build_substitute(replacement: str, *, regex: bool = True):
    """Return the ``re.sub`` replacement for the given user input.

    Literal (non-regex) search keeps the replacement verbatim: no ``\\1`` or
    ``$`` interpolation happens, so text like ``C:\\temp`` stays intact.
    """
    if not regex:
        literal = replacement
        return lambda _match: literal
    return translate_dollar_refs(replacement)


def check_replacement(pattern: re.Pattern, replacement, regex: bool) -> None:
    """Raise :class:`ReplacementError` when the replacement cannot be applied."""
    if not regex:
        return
    try:
        pattern.sub(replacement, '')
    except re.error as exc:
        raise ReplacementError(str(exc)) from exc


# File iteration
def iter_text_files(root: Path, *, cancelled: Optional[Callable[[], bool]] = None,
                    max_bytes: int = MAX_FILE_BYTES) -> Iterable[tuple]:
    """Yield ``(path, text, encoding, bom)`` for text files under ``root``."""
    root = Path(root).resolve()
    scan = walk_files(
        root, extensions=None, max_files=None, max_bytes=max_bytes,
        cancelled=cancelled,
    )
    for path in scan.files:
        if cancelled is not None and cancelled():
            return
        if path.suffix.lower() in BINARY_SUFFIXES:
            continue
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                continue
            data = path.read_bytes()
            bom = b''
            encoding = 'utf-8'
            if data.startswith((b'\xff\xfe', b'\xfe\xff')):
                bom = data[:2]
                encoding = 'utf-16-le' if bom == b'\xff\xfe' else 'utf-16-be'
            body = data[len(bom):]
            text = body.decode(encoding)
        except (OSError, UnicodeDecodeError):
            continue
        yield path, text, encoding, bom


# Plan
@dataclass(frozen=True)
class LinePreview:
    """One changed line: text before and after the replacement."""
    line: int
    before: str
    after: str


@dataclass
class FilePreview:
    """Prepared rewrite of a single file."""
    path: Path
    rel: str
    encoding: str
    bom: bytes
    original: bytes
    updated: bytes
    count: int
    samples: list = field(default_factory=list)


@dataclass
class ReplacementPlan:
    """Everything the preview dialog shows and the writer later applies."""
    pattern_text: str
    replacement: str
    regex: bool = True
    files: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    failed: list = field(default_factory=list)
    truncated: bool = False

    @property
    def total_matches(self) -> int:
        return sum(f.count for f in self.files)

    @property
    def total_files(self) -> int:
        return len(self.files)

    @property
    def is_empty(self) -> bool:
        return not self.files

    def summary(self) -> str:
        if self.is_empty:
            return 'Нет совпадений для замены'
        return (f'Совпадений: {self.total_matches} '
                f'в файлах: {self.total_files}')


def plan_replacements(
    root,
    query: str,
    replacement: str,
    *,
    regex: bool = True,
    whole_word: bool = False,
    case_sensitive: bool = False,
    max_files: int = MAX_PREVIEW_FILES,
    samples: int = MAX_SAMPLES_PER_FILE,
    cancelled: Optional[Callable[[], bool]] = None,
) -> ReplacementPlan:
    """Scan the project and describe exactly what a replace-all would do."""
    try:
        pattern = compile_search(query, regex=regex, whole_word=whole_word,
                                 case_sensitive=case_sensitive)
    except re.error as exc:
        raise ReplacementError(str(exc)) from exc
    substitute = build_substitute(replacement, regex=regex)
    check_replacement(pattern, substitute, regex)

    plan = ReplacementPlan(pattern_text=query, replacement=replacement, regex=regex)
    if not query:
        return plan

    for path, text, encoding, bom in iter_text_files(
        Path(root), cancelled=cancelled,
    ):
        if cancelled is not None and cancelled():
            break
        try:
            updated, count = pattern.subn(substitute, text)
        except re.error as exc:  # bad group reference for this match
            plan.failed.append(f'{path.name} · {exc}')
            continue
        if not count or updated == text:
            continue
        if len(plan.files) >= max_files:
            plan.truncated = True
            break
        try:
            payload = bom + updated.encode(encoding)
        except UnicodeEncodeError:
            plan.skipped.append(f'{path.name} · замена не представима в {encoding}')
            continue
        plan.files.append(FilePreview(
            path=path,
            rel=_rel(path, root),
            encoding=encoding,
            bom=bom,
            original=bom + text.encode(encoding),
            updated=payload,
            count=count,
            samples=_line_samples(pattern, substitute, text, updated, samples),
        ))
    return plan


def _rel(path: Path, root) -> str:
    try:
        return path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _line_samples(pattern: re.Pattern, substitute, before: str, after: str,
                  limit: int) -> list:
    """First ``limit`` changed lines, line numbers from the original text."""
    old_lines = before.splitlines()
    new_lines = after.splitlines()
    samples = []
    for index, line in enumerate(old_lines):
        if not pattern.search(line):
            continue
        replaced = pattern.sub(substitute, line)
        if replaced == line:
            continue
        samples.append(LinePreview(line=index + 1, before=line, after=replaced))
        if len(samples) >= limit:
            break
    if not samples and len(new_lines) != len(old_lines):
        samples.append(LinePreview(line=1, before=old_lines[0] if old_lines else '',
                                   after=new_lines[0] if new_lines else ''))
    return samples


# Apply
@dataclass
class ApplyResult:
    changes: int = 0
    written: int = 0
    skipped_open: list = field(default_factory=list)
    failed: list = field(default_factory=list)

    @property
    def skipped_open_files(self) -> list:
        return sorted(set(self.skipped_open))

    def message(self, *, cancelled: bool = False) -> str:
        text = (f'Заменено совпадений: {self.changes}. '
                f'Изменено файлов: {self.written}.')
        if cancelled:
            text = 'Замена остановлена. ' + text
        if self.skipped_open:
            preview = ', '.join(self.skipped_open_files[:5])
            text += (f'\n\nПропущено файлов, открытых в редакторе: '
                     f'{len(self.skipped_open_files)} ({preview})')
        if self.failed:
            text += (f'\n\nПропущено из-за ошибок: {len(self.failed)}\n'
                     + '\n'.join(self.failed[:5]))
        return text


def apply_plan(plan: ReplacementPlan, *, protected: Iterable[str] = (),
               cancelled: Optional[Callable[[], bool]] = None) -> ApplyResult:
    """Write the prepared payloads of ``plan`` to disk."""
    protected_set = {os.path.normcase(str(Path(p).resolve())) for p in protected}
    result = ApplyResult()
    for item in plan.files:
        if cancelled is not None and cancelled():
            result.skipped_open.extend(plan.skipped)
            result.failed.extend(plan.failed)
            return result
        resolved = item.path.resolve()
        if os.path.normcase(str(resolved)) in protected_set:
            result.skipped_open.append(item.rel)
            continue
        try:
            expected = snapshot_bytes(item.original)
            if snapshot_file(resolved) != expected:
                result.failed.append(
                    f'{item.rel} · файл изменился после предпросмотра'
                )
                continue
            write_if_unchanged(resolved, item.updated, expected)
            result.changes += item.count
            result.written += 1
        except OSError as exc:
            result.failed.append(f'{item.rel} · {exc}')
    result.skipped_open.extend(plan.skipped)
    result.failed.extend(plan.failed)
    return result
