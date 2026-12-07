"""Project scripts stored as Markdown files in ``.kvelyra/scenarios/``.

Each page is ordinary Markdown. A phrase bound to code is a link:

``[список заказов](orders.py#L18)``

An older single file ``.kvelyra/scenario.md`` is moved into that folder on
the first read. GitHub addresses stay ordinary links. This module does not
import Qt.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from core.project_state import project_data_dir
from core.subprocess_utils import run_hidden

SCENARIO_NAME = "scenario.md"
SCENARIOS_DIR = "scenarios"
_ID = re.compile(r"[^\w.-]+", re.UNICODE)
_INLINE = re.compile(r"\*\*([^*]+)\*\*|\*([^*]+)\*|\[([^\]]+)\]\(([^)\s]+)\)")
_CODE_TARGET = re.compile(r"^([^#]+)#L(\d+)$")
_GITHUB_REMOTE = re.compile(
    r"github\.com[:/]([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)


@dataclass(frozen=True)
class ScenarioEntry:
    id: str
    title: str


@dataclass(frozen=True)
class ScenarioWorkPreview:
    """Active scenario headline for the project center dashboard."""

    title: str
    step: str
    link_target: str


_MD_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")


def scenarios_dir(root: str | Path) -> Path:
    return project_data_dir(root) / SCENARIOS_DIR


def scenario_title_from_text(text: str) -> str:
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        if line.startswith("# "):
            title = line[2:].strip()
            if title:
                return title
    return "Сценарий"


def scenario_id(title: str) -> str:
    text = _ID.sub("-", (title or "").strip().lower()).strip(".-")
    return (text or "scenario")[:48]


def _safe_id(value: str) -> str:
    return scenario_id(value)


def _active_path(root: str | Path) -> Path:
    return scenarios_dir(root) / "active"


def _read_active(root: str | Path) -> str:
    path = _active_path(root)
    if not path.is_file():
        return ""
    try:
        return _safe_id(path.read_text(encoding="utf-8").strip())
    except OSError:
        return ""


def set_active_scenario(root: str | Path, name: str) -> None:
    folder = scenarios_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    _active_path(root).write_text(_safe_id(name) + "\n", encoding="utf-8")


def _unique_id(folder: Path, base: str) -> str:
    ident = base or "scenario"
    candidate = ident
    number = 2
    while (folder / f"{candidate}.md").exists():
        candidate = f"{ident}-{number}"[:48].rstrip("-")
        number += 1
    return candidate


def _import_legacy(root: str | Path) -> None:
    legacy = project_data_dir(root) / SCENARIO_NAME
    if not legacy.is_file():
        return
    try:
        text = legacy.read_text(encoding="utf-8")
    except OSError:
        return
    folder = scenarios_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    ident = _unique_id(folder, scenario_id(scenario_title_from_text(text)))
    target = folder / f"{ident}.md"
    body = text if text.endswith("\n") or not text else text + "\n"
    target.write_text(body, encoding="utf-8")
    legacy.unlink(missing_ok=True)
    if not _read_active(root):
        set_active_scenario(root, ident)


def list_scenarios(root: str | Path) -> list[ScenarioEntry]:
    """Scenario pages in the project, oldest filename order."""
    _import_legacy(root)
    folder = scenarios_dir(root)
    if not folder.is_dir():
        return []
    entries: list[ScenarioEntry] = []
    for path in sorted(folder.glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        entries.append(ScenarioEntry(path.stem, scenario_title_from_text(text)))
    return entries


def active_scenario(root: str | Path) -> str:
    entries = list_scenarios(root)
    if not entries:
        return ""
    chosen = _read_active(root)
    if any(item.id == chosen for item in entries):
        return chosen
    return entries[0].id


def scenario_path(root: str | Path, name: str | None = None) -> Path:
    ident = _safe_id(name) if name else active_scenario(root)
    if not ident:
        ident = "scenario"
    return scenarios_dir(root) / f"{ident}.md"


def load_scenario(root: str | Path, name: str | None = None) -> str:
    ident = _safe_id(name) if name else active_scenario(root)
    if not ident:
        return ""
    path = scenarios_dir(root) / f"{ident}.md"
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def scenario_work_preview(text: str) -> ScenarioWorkPreview | None:
    """First code-bound phrase in the script, with its section index."""
    body = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not body.strip():
        return None
    title = scenario_title_from_text(body)
    section_no = 0
    for line in body.split("\n"):
        stripped = line.strip()
        if stripped.startswith("## "):
            section_no += 1
        match = _MD_LINK.search(line)
        if match is None:
            continue
        label = match.group(1).strip()
        target = match.group(2).strip()
        rel, _ = parse_code_target(target)
        if not rel:
            continue
        if section_no > 0:
            step = f"Шаг {section_no}: {label}"
        else:
            step = label
        return ScenarioWorkPreview(title=title, step=step, link_target=target)
    if title and title.lower() != "сценарий":
        return ScenarioWorkPreview(title=title, step="", link_target="")
    return None


def scenario_work_preview_for_root(root: str | Path) -> ScenarioWorkPreview | None:
    ident = active_scenario(root)
    if not ident:
        return None
    return scenario_work_preview(load_scenario(root, ident))


def create_scenario(root: str | Path, title: str) -> ScenarioEntry:
    """Add an empty page and make it the selected one."""
    _import_legacy(root)
    heading = (title or "").strip() or "Новый сценарий"
    folder = scenarios_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    ident = _unique_id(folder, scenario_id(heading))
    path = folder / f"{ident}.md"
    path.write_text(f"# {heading}\n", encoding="utf-8")
    set_active_scenario(root, ident)
    return ScenarioEntry(ident, heading)


def compose_scenario(*, title: str = "", goal: str = "", usage: str = "",
                     quote: str = "", content: str = "") -> str:
    """Build a scenario page. A full ``content`` replaces the structured fields."""
    raw = (content or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if raw:
        if not raw.startswith("#"):
            heading = (title or "Сценарий").strip() or "Сценарий"
            raw = f"# {heading}\n\n{raw}"
        return raw if raw.endswith("\n") else raw + "\n"
    heading = (title or "Сценарий").strip() or "Сценарий"
    goal_text = (goal or "").strip()
    usage_text = (usage or "").strip()
    if not goal_text and not usage_text:
        raise ValueError("Нужна цель, способ пользования или готовый текст сценария.")
    parts = [f"# {heading}", ""]
    if goal_text:
        parts.extend(["## Цель", "", goal_text, ""])
    if usage_text:
        parts.extend(["## Как пользоваться", "", usage_text, ""])
    quote_text = (quote or "").strip()
    if quote_text:
        quoted = "\n".join(
            line if line.startswith(">") else f"> {line}"
            for line in quote_text.splitlines()
        )
        parts.extend([quoted, ""])
    return "\n".join(parts).rstrip() + "\n"


def save_scenario(root: str | Path, text: str, name: str | None = None) -> Path:
    """Write one page. Without ``name``, the selected scenario is replaced."""
    _import_legacy(root)
    body = text.replace("\r\n", "\n").replace("\r", "\n")
    if body and not body.endswith("\n"):
        body += "\n"
    folder = scenarios_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    if name:
        ident = _safe_id(name)
    else:
        current = _read_active(root)
        ident = current if current and (folder / f"{current}.md").is_file() else ""
        if not ident:
            ident = _unique_id(folder, scenario_id(scenario_title_from_text(body)))
    path = folder / f"{ident}.md"
    path.write_text(body, encoding="utf-8")
    set_active_scenario(root, ident)
    return path


def parse_code_target(target: str) -> tuple[str, int]:
    """``orders.py#L18`` → ``('orders.py', 18)``. Empty when it is not a code link."""
    match = _CODE_TARGET.match((target or "").strip())
    if match is None:
        return "", 0
    return match.group(1).replace("\\", "/").lstrip("/"), max(1, int(match.group(2)))


def link_label(target: str) -> str:
    """Visible chip next to a bound phrase: ``orders.py:18`` or ``GitHub``."""
    rel, line = parse_code_target(target)
    if rel:
        return f"{rel}:{line}"
    match = _GITHUB_REMOTE.search((target or "").strip())
    if match is not None or "github.com" in (target or ""):
        return "GitHub"
    return target


def parse_github_remote(url: str) -> Optional[tuple[str, str]]:
    match = _GITHUB_REMOTE.search((url or "").strip())
    if match is None:
        return None
    return match.group(1), match.group(2)


def github_file_url(remote_url: str, branch: str, rel_path: str, line: int = 0) -> str:
    parsed = parse_github_remote(remote_url)
    if parsed is None or not rel_path:
        return ""
    owner, repo = parsed
    branch_name = (branch or "main").strip() or "main"
    path = rel_path.replace("\\", "/").lstrip("/")
    url = f"https://github.com/{owner}/{repo}/blob/{branch_name}/{path}"
    if line > 0:
        url += f"#L{line}"
    return url


def github_issue_url(remote_url: str, title: str, body: str) -> str:
    parsed = parse_github_remote(remote_url)
    if parsed is None:
        return ""
    owner, repo = parsed
    return (
        f"https://github.com/{owner}/{repo}/issues/new"
        f"?title={quote(title[:120])}&body={quote(body[:4000])}"
    )


def git_origin(root: str | Path) -> tuple[str, str]:
    """Return ``(origin url, branch)`` for a checkout. Empty strings when git is absent."""
    folder = str(root)
    remote = _git(folder, ["remote", "get-url", "origin"])
    branch = _git(folder, ["rev-parse", "--abbrev-ref", "HEAD"])
    if branch == "HEAD":
        branch = ""
    return remote, branch


def _git(folder: str, args: list[str]) -> str:
    try:
        result = run_hidden(
            ["git", *args], cwd=folder, timeout=8,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    except (OSError, ValueError):
        return ""
    if result.returncode != 0:
        return ""
    return (result.stdout or "").strip()


def markdown_to_html(markdown_text: str) -> str:
    """Render the scenario subset: headings, bold, italic, quotes, links."""
    lines = (markdown_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        if line.startswith("### "):
            blocks.append(f"<h3>{_inline(line[4:].strip())}</h3>")
        elif line.startswith("## "):
            blocks.append(f"<h2>{_inline(line[3:].strip())}</h2>")
        elif line.startswith("# "):
            blocks.append(f"<h1>{_inline(line[2:].strip())}</h1>")
        elif line.startswith("> "):
            parts = [line[2:].strip()]
            index += 1
            while index < len(lines) and lines[index].startswith("> "):
                parts.append(lines[index][2:].strip())
                index += 1
            inner = "<br>".join(_inline(part) for part in parts)
            blocks.append(f"<blockquote>{inner}</blockquote>")
            continue
        else:
            parts = [line.strip()]
            index += 1
            while index < len(lines) and lines[index].strip() and not _block_start(lines[index]):
                parts.append(lines[index].strip())
                index += 1
            blocks.append("<p>" + " ".join(_inline(part) for part in parts) + "</p>")
            continue
        index += 1
    return "\n".join(blocks)


def _block_start(line: str) -> bool:
    return line.startswith("#") or line.startswith("> ")


def _inline(text: str) -> str:
    parts: list[str] = []
    cursor = 0
    for match in _INLINE.finditer(text):
        if match.start() > cursor:
            parts.append(_escape(text[cursor:match.start()]))
        if match.group(1) is not None:
            parts.append(f"<b>{_inline(match.group(1))}</b>")
        elif match.group(2) is not None:
            parts.append(f"<i>{_inline(match.group(2))}</i>")
        else:
            parts.append(_link(match.group(3), match.group(4)))
        cursor = match.end()
    if cursor < len(text):
        parts.append(_escape(text[cursor:]))
    return "".join(parts)


def _link(phrase: str, target: str) -> str:
    label = link_label(target)
    href = _escape(target)
    if phrase.strip() == label:
        return f'<a href="{href}">{_escape(phrase)}</a>'
    words = f"<b>{_escape(phrase)}</b>"
    return (
        f'<a href="{href}"><span style="background-color:#264F78; color:#FFFFFF;">{words}</span></a>'
        f' <a href="{href}">{_escape(label)}</a>'
    )


def _escape(text: str) -> str:
    return html.escape(text, quote=True)
