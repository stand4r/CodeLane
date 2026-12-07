"""MCP servers that ship with the Kvelyra agent.

External servers stay optional. These cover what the local file and terminal
tools do not: reading a web page, notes that survive the chat, and the project
scenario page.
"""
from __future__ import annotations

import ipaddress
import json
import re
import socket
import threading
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlsplit

from core.ai_store import program_dir
from services.mcp_client import MCPServerConfig, MCPTool

BUILTIN_NAMES = frozenset({"web", "memory", "scenario"})
_LOCKS: Dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
_NOTE_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")


class _PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: List[str] = []
        self._skip = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "svg"}:
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "section", "pre"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg"} and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def _identity(project_root) -> str:
    if not project_root:
        return ""
    try:
        return str(Path(project_root).resolve())
    except OSError:
        return str(project_root)


def memory_file(project_root) -> Path:
    """Notes for one project, beside the program rather than in the project tree."""
    folder = program_dir() / "config" / "ai_memory"
    identity = _identity(project_root)
    if not identity:
        return folder / "_default.json"
    import hashlib
    digest = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:16]
    stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in Path(identity).name)[:40]
    return folder / f"{stem or 'project'}-{digest}.json"


def _lock(path: Path) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(str(path), threading.Lock())


def _blocked_address(host: str) -> bool:
    host = host.lower().rstrip(".")
    if host in {"metadata.google.internal", "metadata.google"}:
        return True
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addresses = [ipaddress.ip_address(item[4][0]) for item in socket.getaddrinfo(host, None)]
        except OSError:
            return False
    return any(
        ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_reserved
        for ip in addresses
    )


def _page_tls():
    """Same trust settings as the agent API: system roots, Mozilla, optional CA file."""
    verify, bundle = True, ""
    try:
        from utils.settings_manager import get_settings_manager
        settings = get_settings_manager()
        value = settings.get_setting("ai_tls_verify", True)
        verify = value not in (False, "False", "false", 0, "0")
        bundle = str(settings.get_setting("ai_tls_ca_bundle", "") or "")
    except Exception:
        pass
    return verify, bundle


def check_fetch_url(url: str) -> str:
    """Return a cleaned http(s) URL or raise ValueError."""
    raw = str(url or "").strip()
    parts = urlsplit(raw)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
        raise ValueError("Нужен адрес http:// или https:// без логина и пароля в ссылке.")
    if _blocked_address(parts.hostname):
        raise ValueError("Этот адрес служебный, агент его не открывает.")
    return raw


def fetch_page(url: str, max_chars: int = 12000) -> str:
    """Download one page and return readable text."""
    import urllib.error
    import urllib.request

    target = check_fetch_url(url)
    try:
        limit = max(500, min(80000, int(max_chars)))
    except (TypeError, ValueError):
        limit = 12000

    class _Guard(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            check_fetch_url(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    handlers = [_Guard]
    verify, bundle = True, ""
    if target.startswith("https://"):
        import ssl

        from utils.tls import TLSProblem, build_ssl_context, describe_tls_error

        verify, bundle = _page_tls()
        try:
            context = build_ssl_context(verify, bundle)
        except TLSProblem as exc:
            raise ValueError(str(exc)) from None
        handlers.append(urllib.request.HTTPSHandler(context=context))
    opener = urllib.request.build_opener(*handlers)
    request = urllib.request.Request(target, headers={
        "Accept": "text/html, text/plain, application/json, application/xml;q=0.9",
        "User-Agent": "Kvelyra/1.0",
    })
    try:
        response = opener.open(request, timeout=12)
    except ValueError as exc:
        raise ValueError(str(exc)) from None
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", errors="replace").strip()
        raise ValueError(f"Страница ответила HTTP {exc.code}. {detail[:300]}".strip()) from None
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        if target.startswith("https://") and isinstance(reason, ssl.SSLError):
            host = urlsplit(target).hostname or ""
            raise ValueError(describe_tls_error(reason, host=host, verify=verify, ca_bundle=bundle)) from None
        raise ValueError(f"Не удалось открыть страницу: {reason}") from None
    except Exception as exc:
        raise ValueError(f"Не удалось открыть страницу: {exc}") from None
    with response:
        final_url = response.geturl()
        check_fetch_url(final_url)
        kind = response.headers.get_content_type()
        if kind not in {"text/html", "text/plain", "application/json", "application/xml", "text/xml"} and not kind.startswith("text/"):
            raise ValueError(f"Страница отдаёт {kind or 'неизвестный тип'}, а не текст.")
        payload = response.read(1_500_001)
    if len(payload) > 1_500_000:
        raise ValueError("Страница больше 1.5 МБ, прочитай нужный фрагмент другим способом.")
    text = payload.decode("utf-8", errors="replace")
    title = ""
    if kind == "text/html":
        parser = _PageText()
        parser.feed(text)
        title = " ".join(parser.title.split())
        text = "".join(parser.parts)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise ValueError("На странице нет текста.")
    clipped = text[:limit]
    header = title or urlsplit(final_url).hostname or "страница"
    suffix = "\n… (текст обрезан)" if len(text) > limit else ""
    return f"{header}\n{final_url}\n\n{clipped}{suffix}"


def _read_notes(path: Path) -> List[dict]:
    if not path.is_file():
        return []
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    notes = loaded.get("notes") if isinstance(loaded, dict) else None
    return [item for item in notes if isinstance(item, dict)] if isinstance(notes, list) else []


def _write_notes(path: Path, notes: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"notes": notes}, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def memory_write(project_root, title: str, body: str, note_id: str = "") -> str:
    title = " ".join(str(title or "").split())
    body = str(body or "").strip()
    if not title or not body:
        raise ValueError("Укажи заголовок и текст заметки.")
    if len(title) > 120 or len(body) > 4000:
        raise ValueError("Заголовок до 120 символов, текст до 4000.")
    path = memory_file(project_root)
    with _lock(path):
        notes = _read_notes(path)
        note_id = str(note_id or "").strip()
        if note_id and not _NOTE_ID.fullmatch(note_id):
            raise ValueError("Идентификатор заметки: латиница, цифры, _ или -, до 40 символов.")
        from datetime import datetime, timezone
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        existing = next((item for item in notes if item.get("id") == note_id), None) if note_id else None
        if existing is None and len(notes) >= 80:
            raise ValueError("Уже 80 заметок. Удали старую, прежде чем добавлять новую.")
        if existing is None:
            note_id = note_id or f"n{len(notes) + 1}"
            while any(item.get("id") == note_id for item in notes):
                note_id += "x"
            notes.append({"id": note_id, "title": title, "body": body, "updated": stamp})
        else:
            existing.update({"title": title, "body": body, "updated": stamp})
        _write_notes(path, notes)
    return json.dumps({"id": note_id, "title": title, "updated": stamp}, ensure_ascii=False)


def memory_search(project_root, query: str) -> str:
    needle = " ".join(str(query or "").split()).casefold()
    if not needle:
        raise ValueError("Укажи, что искать в заметках.")
    notes = _read_notes(memory_file(project_root))
    found = []
    for item in notes:
        haystack = f"{item.get('title', '')}\n{item.get('body', '')}".casefold()
        if needle in haystack:
            body = str(item.get("body") or "")
            found.append({"id": item.get("id"), "title": item.get("title"),
                          "snippet": body[:240], "updated": item.get("updated")})
        if len(found) == 20:
            break
    return json.dumps({"notes": found}, ensure_ascii=False)


def memory_read(project_root, note_id: str) -> str:
    note_id = str(note_id or "").strip()
    item = next((note for note in _read_notes(memory_file(project_root)) if note.get("id") == note_id), None)
    if item is None:
        raise ValueError(f"Заметка «{note_id}» не найдена.")
    return json.dumps({key: item.get(key) for key in ("id", "title", "body", "updated")}, ensure_ascii=False)


def memory_delete(project_root, note_id: str) -> str:
    note_id = str(note_id or "").strip()
    path = memory_file(project_root)
    with _lock(path):
        notes = _read_notes(path)
        kept = [item for item in notes if item.get("id") != note_id]
        if len(kept) == len(notes):
            raise ValueError(f"Заметка «{note_id}» не найдена.")
        _write_notes(path, kept)
    return json.dumps({"deleted": note_id}, ensure_ascii=False)


class _Builtin:
    builtin = True
    project_root = ""

    def __init__(self, name: str):
        self.config = MCPServerConfig(name=name, command="builtin")
        self.capabilities = {"tools": {}}
        self.tools: List[MCPTool] = []
        self.initialized = True

    def connect(self):
        self.tools = self._definitions()
        return self.tools

    def refresh_tools(self):
        return self.tools

    def close(self):
        return None

    def call_tool(self, name: str, arguments: Optional[dict]) -> str:
        if not isinstance(arguments, dict):
            return "Ошибка: аргументы инструмента должны быть объектом."
        try:
            return self._call(name, arguments)
        except ValueError as exc:
            return f"Ошибка: {exc}"
        except OSError as exc:
            return f"Ошибка: не удалось записать заметки — {exc}"
        except Exception as exc:
            return f"Ошибка: {type(exc).__name__}: {exc}"

    def _definitions(self) -> List[MCPTool]:
        raise NotImplementedError

    def _call(self, name: str, arguments: dict) -> str:
        raise NotImplementedError


class WebServer(_Builtin):
    def __init__(self):
        super().__init__("web")

    def _definitions(self):
        return [MCPTool(
            server="web", name="fetch_page",
            description=("Прочитать текст страницы по адресу http или https: документация, "
                         "ответ API, ошибка. Не открывает браузер и не выполняет скрипты страницы."),
            schema={"type": "object", "required": ["url"], "properties": {
                "url": {"type": "string"},
                "max_chars": {"type": "integer", "minimum": 500, "maximum": 80000},
            }},
        )]

    def _call(self, name, arguments):
        if name != "fetch_page":
            raise ValueError(f"Неизвестный инструмент web: {name}")
        return fetch_page(arguments.get("url", ""), arguments.get("max_chars", 12000))


class MemoryServer(_Builtin):
    def __init__(self, project_root):
        super().__init__("memory")
        self.project_root = _identity(project_root)

    def _definitions(self):
        private = " Не записывай сюда ключи API, пароли и содержимое файлов проекта."
        return [
            MCPTool("memory", "memory_search",
                    "Найти заметки проекта, сохранённые между запросами." + private,
                    {"type": "object", "required": ["query"], "properties": {"query": {"type": "string"}}}),
            MCPTool("memory", "memory_read",
                    "Прочитать одну заметку по идентификатору.",
                    {"type": "object", "required": ["id"], "properties": {"id": {"type": "string"}}}),
            MCPTool("memory", "memory_write",
                    "Сохранить или заменить заметку проекта: решение, договорённость, следующий шаг." + private,
                    {"type": "object", "required": ["title", "body"], "properties": {
                        "title": {"type": "string"}, "body": {"type": "string"},
                        "id": {"type": "string", "description": "Пусто — новая заметка"},
                    }}),
            MCPTool("memory", "memory_delete",
                    "Удалить заметку проекта по идентификатору.",
                    {"type": "object", "required": ["id"], "properties": {"id": {"type": "string"}}}),
        ]

    def _call(self, name, arguments):
        root = self.project_root
        if name == "memory_search":
            return memory_search(root, arguments.get("query", ""))
        if name == "memory_read":
            return memory_read(root, arguments.get("id", ""))
        if name == "memory_write":
            return memory_write(root, arguments.get("title", ""), arguments.get("body", ""), arguments.get("id", ""))
        if name == "memory_delete":
            return memory_delete(root, arguments.get("id", ""))
        raise ValueError(f"Неизвестный инструмент memory: {name}")


def project_roots(project_root) -> List[dict]:
    """The folder an external MCP server is allowed to treat as the workspace."""
    identity = _identity(project_root)
    if not identity:
        return []
    path = Path(identity)
    try:
        uri = path.as_uri()
    except ValueError:
        return []
    return [{"uri": uri, "name": path.name or "project"}]


class ScenarioServer(_Builtin):
    """Read and write pages in ``.kvelyra/scenarios/``."""

    def __init__(self, project_root):
        super().__init__("scenario")
        self.project_root = _identity(project_root)

    def _definitions(self):
        page = (
            "Страница проекта обычным языком: заголовок, раздел «Цель», раздел "
            "«Как пользоваться», при желании цитата. Фраза, которая ведёт в код, "
            "записывается так: [фраза](файл.py#L18). Жирный — **так**, курсив — *так*, "
            "цитата — строка с «> »."
        )
        return [
            MCPTool(
                "scenario", "scenario_list",
                "Список сценариев проекта: у каждого своё имя и заголовок. "
                "Пустое имя в чтении и записи — выбранный сценарий.",
                {"type": "object", "properties": {}},
            ),
            MCPTool(
                "scenario", "scenario_read",
                "Прочитать один сценарий открытого проекта. " + page,
                {"type": "object", "properties": {
                    "name": {"type": "string", "description": "Имя файла без .md. Пусто — выбранный сценарий"},
                }},
            ),
            MCPTool(
                "scenario", "scenario_write",
                "Записать один сценарий. Новое name создаёт ещё одну страницу. "
                "Передай content целиком либо title, goal и usage. " + page,
                {"type": "object", "properties": {
                    "name": {"type": "string", "description": "Имя страницы. Пусто — выбранный сценарий"},
                    "title": {"type": "string", "description": "Заголовок страницы"},
                    "goal": {"type": "string", "description": "Зачем эта программа, обычным языком"},
                    "usage": {"type": "string", "description": "Как человек ею пользуется"},
                    "quote": {"type": "string", "description": "Короткая цитата без знака >"},
                    "content": {"type": "string", "description": "Готовый Markdown. Если задан, заменяет остальные поля"},
                }},
            ),
        ]

    def _call(self, name, arguments):
        from core.scenario import compose_scenario, list_scenarios, load_scenario, save_scenario
        root = self.project_root
        if not root:
            raise ValueError("Проект не открыт — сценарий недоступен.")
        selected = str(arguments.get("name") or "").strip()
        if name == "scenario_list":
            pages = list_scenarios(root)
            if not pages:
                return "Сценариев пока нет."
            return "\n".join(f"{item.id}: {item.title}" for item in pages)
        if name == "scenario_read":
            text = load_scenario(root, selected or None)
            return text or "Сценарий пуст. Запиши его через scenario_write."
        if name == "scenario_write":
            text = compose_scenario(
                title=str(arguments.get("title") or ""),
                goal=str(arguments.get("goal") or ""),
                usage=str(arguments.get("usage") or ""),
                quote=str(arguments.get("quote") or ""),
                content=str(arguments.get("content") or ""),
            )
            if len(text.encode("utf-8")) > 200_000:
                raise ValueError("Сценарий слишком большой.")
            try:
                path = save_scenario(root, text, selected or None)
            except OSError as exc:
                raise ValueError(f"не удалось записать сценарий — {exc}") from exc
            return f"Сценарий записан в {path.as_posix()} ({len(text)} символов)."
        raise ValueError(f"Неизвестный инструмент scenario: {name}")


def attach_builtin(clients: dict, project_root) -> List[dict]:
    """Add web, memory and scenario unless the user configured a server with the same name."""
    root = _identity(project_root)
    factories = (
        ("web", lambda: WebServer()),
        ("memory", lambda: MemoryServer(root)),
        ("scenario", lambda: ScenarioServer(root)),
    )
    for name, factory in factories:
        current = clients.get(name)
        if current is not None and not getattr(current, "builtin", False):
            continue
        if (current is not None and name in {"memory", "scenario"}
                and getattr(current, "project_root", None) != root):
            current.close()
            clients.pop(name, None)
            current = None
        if current is None:
            current = factory()
            current.connect()
            clients[name] = current
    tools = []
    for name in ("web", "memory", "scenario"):
        client = clients.get(name)
        if getattr(client, "builtin", False):
            tools.extend(tool.as_openai_tool() for tool in client.tools)
    return tools
