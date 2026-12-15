"""Built-in MCP: page reading, project notes, workspace roots and prompt templates."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtWidgets

_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_fetch_page_reads_html_and_drops_scripts():
    from services.builtin_mcp import fetch_page

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = ("<html><head><title>Docs</title><script>secret()</script></head>"
                    "<body><p>Visible guide</p></body></html>").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        text = fetch_page(f"http://127.0.0.1:{server.server_port}/guide")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
    assert "Visible guide" in text
    assert "Docs" in text
    assert "secret" not in text


def test_https_fetch_uses_the_agent_trust_store(monkeypatch):
    import ssl
    import urllib.error
    import urllib.request

    from services import builtin_mcp

    calls = []

    def context(verify=True, ca_bundle=""):
        calls.append((verify, ca_bundle))
        store = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        store.check_hostname = False
        store.verify_mode = ssl.CERT_NONE
        return store

    def reject(self, fullurl, data=None, timeout=None):
        raise urllib.error.URLError(ssl.SSLCertVerificationError(1, "unable to get local issuer certificate"))

    monkeypatch.setattr("utils.tls.build_ssl_context", context)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", reject)
    try:
        builtin_mcp.fetch_page("https://example.com", max_chars=500)
    except ValueError as exc:
        assert "Сертификат" in str(exc)
        assert calls == [(True, "")]
    else:
        raise AssertionError("ssl error was not explained")


def test_fetch_refuses_local_files_and_metadata():
    from services.builtin_mcp import check_fetch_url

    for url in (
        "file:///C:/Windows/win.ini",
        "http://169.254.169.254/latest/meta-data",
        "http://user:secret@example.com/docs",
    ):
        try:
            check_fetch_url(url)
        except ValueError:
            continue
        raise AssertionError(f"address was accepted: {url}")


def test_memory_notes_roundtrip(tmp_path, monkeypatch):
    from services.builtin_mcp import memory_delete, memory_read, memory_search, memory_write

    monkeypatch.setattr("services.builtin_mcp.memory_file", lambda _root: tmp_path / "notes.json")
    saved = json.loads(memory_write(str(tmp_path), "Сборка", "pytest перед коммитом"))
    found = json.loads(memory_search(str(tmp_path), "pytest"))
    assert found["notes"][0]["id"] == saved["id"]
    assert "коммитом" in json.loads(memory_read(str(tmp_path), saved["id"]))["body"]
    memory_delete(str(tmp_path), saved["id"])
    try:
        memory_read(str(tmp_path), saved["id"])
    except ValueError as exc:
        assert "не найдена" in str(exc)
    else:
        raise AssertionError("deleted note was still readable")


def test_user_server_keeps_the_web_name(tmp_path):
    from services.builtin_mcp import attach_builtin

    sentinel = type("UserServer", (), {"builtin": False, "tools": []})()
    clients = {"web": sentinel}
    names = {tool["function"]["name"] for tool in attach_builtin(clients, tmp_path)}
    assert clients["web"] is sentinel
    assert "web__fetch_page" not in names
    assert "memory__memory_write" in names
    clients["memory"].close()


def test_mcp_connects_in_parallel_and_reuses_only_matching_project(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from threading import Barrier
    from services.mcp_client import MCPClient, MCPServerConfig, MCPTool
    from widgets.AIAgentPanel import AIWorker

    configs = [MCPServerConfig(name=name, command="mock") for name in ("docs", "notes")]
    ready = Barrier(2, timeout=3)
    connected = []

    def connect(client):
        connected.append(client.config.name)
        if len(connected) <= 2:
            ready.wait()
        client.tools = [MCPTool(client.config.name, "get")]

    monkeypatch.setattr(MCPClient, "connect", connect)
    worker = AIWorker(None, "", mcp_servers=configs, local_tools=SimpleNamespace(root=tmp_path))
    for _ in range(2):
        definitions = worker._connect_mcp()
        assert not worker.mcp_errors
        assert [item["function"]["name"] for item in definitions] == ["docs__get", "notes__get"]
    assert len(connected) == 2
    worker.local_tools.root = tmp_path / "other"
    worker._connect_mcp()
    assert len(connected) == 4


def test_worker_exposes_builtin_servers(tmp_path):
    from services.agent_tools import LocalToolbox
    from widgets.AIAgentPanel import AIWorker

    class Provider:
        is_teaching = False

    worker = AIWorker(Provider(), "ping", mcp_enabled=True, local_tools=LocalToolbox(str(tmp_path)))
    names = {item["function"]["name"] for item in worker._connect_mcp()}
    assert {"web__fetch_page", "memory__memory_search", "memory__memory_write"} <= names
    assert worker.mcp_clients["web"].call_tool("fetch_page", {"url": "file:///secret"}).startswith("Ошибка:")


def test_page_and_notes_stay_visible_when_the_catalogue_is_large():
    from types import SimpleNamespace

    from services.agent_harness import AgentHarness

    tools = [{"type": "function", "function": {
        "name": f"extra_{index}", "description": "дополнительный", "parameters": {"type": "object"},
    }} for index in range(30)]
    tools.append({"type": "function", "function": {
        "name": "web__fetch_page", "description": "страница", "parameters": {"type": "object"},
    }})
    harness = AgentHarness(SimpleNamespace(), tools=tools, tool_runner=lambda *_args: "")
    names = {item["function"]["name"] for item in harness.tools}
    assert "web__fetch_page" in names


def test_external_server_can_ask_for_the_project_root(tmp_path):
    from services.builtin_mcp import project_roots
    from services.mcp_client import MCPClient, MCPServerConfig

    written = []
    client = MCPClient(MCPServerConfig(name="files", command="builtin"), roots=lambda: project_roots(tmp_path))
    client._write = written.append
    client._dispatch({"jsonrpc": "2.0", "id": 3, "method": "roots/list"})
    roots = written[0]["result"]["roots"]
    assert roots[0]["uri"].startswith("file:")
    assert roots[0]["name"] == tmp_path.name


def test_initialize_advertises_workspace_roots(monkeypatch):
    from services.mcp_client import MCPClient, MCPServerConfig

    calls = []

    def request(method, params=None, timeout=None):
        calls.append((method, params))
        return {"capabilities": {}, "protocolVersion": "2024-11-05", "serverInfo": {}}

    client = MCPClient(MCPServerConfig(name="docs", command="x"), roots=lambda: [{"uri": "file:///p", "name": "p"}])
    monkeypatch.setattr(client, "request", request)
    monkeypatch.setattr(client, "_write", lambda _payload: None)
    assert client.connect() == []
    assert calls[0][1]["capabilities"]["roots"] == {"listChanged": False}


def test_prompt_templates_are_listed_and_read(monkeypatch):
    from services.mcp_client import MCPClient, MCPServerConfig, prompt_tools, run_prompt_tool

    client = MCPClient(MCPServerConfig(name="docs"))
    client.capabilities = {"prompts": {}}

    def request(method, params=None, timeout=None):
        if method == "prompts/list":
            return {"prompts": [{"name": "review", "description": "Review",
                                 "arguments": [{"name": "path"}]}]}
        assert params["arguments"] == {"path": "src"}
        return {"description": "Review",
                "messages": [{"role": "user", "content": {"type": "text", "text": "Look at src"}}]}

    monkeypatch.setattr(client, "request", request)
    assert [item["function"]["name"] for item in prompt_tools({"docs": client})] == [
        "mcp_list_prompts", "mcp_get_prompt"]
    listing = json.loads(run_prompt_tool({"docs": client}, "mcp_list_prompts", {"server": "docs"}))
    assert listing["prompts"][0]["arguments"] == ["path"]
    text = run_prompt_tool({"docs": client}, "mcp_get_prompt",
                           {"server": "docs", "name": "review", "arguments": {"path": "src"}})
    assert "Look at src" in text


def test_team_can_save_a_note_without_an_external_server(monkeypatch, tmp_path):
    from threading import Event

    from services import agent_team

    monkeypatch.setattr("services.builtin_mcp.memory_file", lambda _root: tmp_path / "notes.json")

    class Lead:
        last_usage = {}

        def converse(self, _prompt, *, tools, tool_runner, should_stop, unlimited_rounds=False, **_rest):
            names = {spec["function"]["name"] for spec in tools}
            assert "web__fetch_page" in names and "memory__memory_write" in names
            saved = json.loads(tool_runner("memory__memory_write", {"title": "Решение", "body": "хранить заметку"}))
            found = tool_runner("memory__memory_search", {"query": "замет"})
            assert saved["id"] in found
            return "запомнил"

    class Box:
        root = tmp_path

        def definitions(self):
            return []

    result = agent_team.run_team(Lead(), Box(), "Запомни", lambda *_args: None, Event().is_set,
                                 include_builtin=True)
    assert result.answer == "запомнил"
