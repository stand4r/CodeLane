"""Every MCP entry point must answer, not raise, including empty and bad arguments."""
import json
import threading
from pathlib import Path

import pytest

from services.agent_tools import LocalToolbox
from services.builtin_mcp import MemoryServer, ScenarioServer, WebServer, attach_builtin
from services.ide_mcp import IDEMCP
from services.mcp_client import (
    MCPError,
    run_prompt_tool,
    run_resource_tool,
    run_tool,
)


class _Slow(Exception):
    pass


def _within(seconds, func):
    box = []

    def run():
        try:
            box.append((True, func()))
        except BaseException as exc:  # noqa: BLE001 - the sweep is looking for crashes
            box.append((False, exc))

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(seconds)
    if worker.is_alive():
        raise _Slow()
    ok, value = box[0]
    if not ok:
        raise value
    return value


def _ui(name, payload):
    if name == "read_buffer":
        return "__NO_OPEN_EDITOR_BUFFER__"
    if name == "capture_screen":
        return json.dumps({"__image__": "a", "media_type": "image/png", "description": "кадр"})
    return json.dumps({"tool": name, "ok": True})


def _toolbox(tmp_path):
    (tmp_path / "main.py").write_text("def answer():\n    return 42\n", encoding="utf-8")
    (tmp_path / "readme.md").write_text("# Заметка\n", encoding="utf-8")
    return LocalToolbox(
        str(tmp_path),
        allow_write=True,
        allow_commands=True,
        access_mode="full",
        ui_action=_ui,
        confirm=lambda *_: False,
    )


def test_every_ide_mcp_tool_answers_instead_of_crashing(tmp_path, monkeypatch):
    monkeypatch.setattr("services.builtin_mcp.memory_file", lambda root: Path(root) / "notes.json")
    box = _toolbox(tmp_path)
    mcp = IDEMCP(box)
    listed = mcp.request("tools/list")["tools"]
    assert listed
    crashes = []
    called = []
    for tool in listed:
        name = tool["name"]
        for label, args in (("empty", {}), ("none", None), ("list", [])):
            try:
                if label == "empty":
                    text = _within(20, lambda name=name: mcp.call(name, {}))
                else:
                    text = _within(20, lambda name=name, args=args: mcp.request(
                        "tools/call", {"name": name, "arguments": args}))
            except BaseException as exc:  # noqa: BLE001
                crashes.append(f"{name} {label}: {type(exc).__name__}: {exc}")
            else:
                called.append(name if label == "empty" else f"{name}:{label}")
                if label == "empty":
                    assert text is not None
                else:
                    assert "content" in text and text["content"]
    assert not crashes, "MCP calls crashed:\n" + "\n".join(crashes)
    assert len({item.split(':')[0] for item in called}) == len(listed)


def test_builtin_and_protocol_helpers_do_not_crash_on_bad_arguments(tmp_path, monkeypatch):
    monkeypatch.setattr("services.builtin_mcp.memory_file", lambda root: tmp_path / "notes.json")
    servers = {}
    tools = attach_builtin(servers, str(tmp_path))
    assert {tool["function"]["name"] for tool in tools} >= {
        "web__fetch_page", "memory__memory_search", "scenario__scenario_list",
    }
    crashes = []
    samples = [None, {}, [], "bad", 3]
    for server in (WebServer(), MemoryServer(str(tmp_path)), ScenarioServer(str(tmp_path))):
        server.connect()
        for tool in server.tools:
            for sample in samples:
                try:
                    _within(8, lambda server=server, tool=tool, sample=sample: server.call_tool(tool.name, sample))
                except BaseException as exc:  # noqa: BLE001
                    crashes.append(f"{server.config.name}.{tool.name} {sample!r}: {type(exc).__name__}: {exc}")
        try:
            _within(8, lambda server=server: server.call_tool("missing", {}))
        except BaseException as exc:  # noqa: BLE001
            crashes.append(f"{server.config.name}.missing: {type(exc).__name__}: {exc}")

    class Resources:
        capabilities = {"resources": {}, "prompts": {}}
        tools = []

        def list_resources(self, cursor="", templates=False, offset=0):
            return {"resources": [], "nextCursor": None}

        def read_resource(self, uri):
            return f"text:{uri}"

        def list_prompts(self, cursor="", offset=0):
            return {"prompts": [], "nextCursor": None}

        def get_prompt(self, name, arguments=None):
            return {"description": name, "messages": []}

    live = {"docs": Resources()}
    for payload in (None, [], "x", {}, {"server": "docs"}, {"server": "missing"}):
        for name, func in (
            ("mcp_list_resources", run_resource_tool),
            ("mcp_read_resource", run_resource_tool),
            ("mcp_list_prompts", run_prompt_tool),
            ("mcp_get_prompt", run_prompt_tool),
            ("docs__missing", run_tool),
        ):
            try:
                _within(5, lambda func=func, name=name, payload=payload: func(live, name, payload))
            except MCPError:
                continue
            except BaseException as exc:  # noqa: BLE001
                crashes.append(f"{name} {payload!r}: {type(exc).__name__}: {exc}")
    assert not crashes, "MCP helpers crashed:\n" + "\n".join(crashes)


def test_real_project_round_trip_through_mcp(tmp_path, monkeypatch):
    import shutil

    from core.subprocess_utils import run_hidden

    monkeypatch.setattr("services.builtin_mcp.memory_file", lambda root: tmp_path / "notes.json")
    git = shutil.which("git")
    if git:
        run_hidden([git, "init"], cwd=str(tmp_path), capture_output=True, text=True)
    box = _toolbox(tmp_path)
    mcp = IDEMCP(box)
    assert "return 42" in mcp.call("read_file", {"path": "main.py"})
    assert "answer" in mcp.call("search_in_project", {"query": "answer"})
    overview = mcp.call("project_map", {})
    assert "structure" in overview and "main.py" in overview
    listed = mcp.call("list_directory", {"path": "."})
    assert "main.py" in listed
    git_text = mcp.call("git", {"args": "status --short"})
    if git:
        assert not git_text.startswith("Ошибка MCP")
        assert "main.py" in git_text

    memory = MemoryServer(str(tmp_path))
    memory.connect()
    written = json.loads(memory.call_tool("memory_write", {"title": "Решение", "body": "Хранить офлайн"}))
    found = memory.call_tool("memory_search", {"query": "офлайн"})
    assert written["id"] in found
    assert "Хранить офлайн" in memory.call_tool("memory_read", {"id": written["id"]})
    assert written["id"] in memory.call_tool("memory_delete", {"id": written["id"]})

    scenario = ScenarioServer(str(tmp_path))
    scenario.connect()
    saved = scenario.call_tool("scenario_write", {
        "name": "Оплата", "title": "Оплата", "goal": "Списать заказ",
        "usage": "Открыть [счёт](main.py#L1)",
    })
    assert "Сценарий записан" in saved
    assert "main.py#L1" in scenario.call_tool("scenario_read", {"name": "Оплата"})
    assert "Оплата" in scenario.call_tool("scenario_list", {})

    web = WebServer()
    web.connect()
    refused = web.call_tool("fetch_page", {"url": "file:///C:/Windows/win.ini"})
    assert refused.startswith("Ошибка:")
