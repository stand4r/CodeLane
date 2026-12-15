import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from services.mcp_client import MCPClient, MCPError, MCPServerConfig, MCPTool, parse_servers, run_tool


def test_http_sse_returns_matching_event_before_socket_closes():
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            prefix = '{"jsonrpc":"2.0","method":"notifications/tools/list_changed"}'
            self.wfile.write((f"data: {prefix}\n\n"
                              f'data: {{"jsonrpc":"2.0","id":{request["id"]},\n'
                              'data: "result":{"tools":[]}}\n\n').encode())
            self.wfile.flush()
            release.wait(3)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = MCPClient(MCPServerConfig(name="events", transport="http",
                           url=f"http://127.0.0.1:{server.server_port}/mcp"), timeout=1)
        assert client.request("tools/list") == {"tools": []}
        assert client._tools_changed.is_set()
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        thread.join()


def test_structured_mcp_results_keep_prose_without_duplicate_json(monkeypatch):
    client = MCPClient(MCPServerConfig(name="docs"))
    value = {"text": "единственный", "items": [1, 2]}
    reply = {"structuredContent": value, "content": [
        {"type": "text", "text": "Готово"},
        {"type": "text", "text": json.dumps(value, indent=2, sort_keys=True)},
    ]}
    monkeypatch.setattr(client, "request", lambda *_: reply)
    output = client.call_tool("list", {})
    assert output.startswith("Готово\n") and output.count("единственный") == 1
    reply["content"] = []
    reply["isError"] = True
    assert client.call_tool("list", {}).startswith("Ошибка инструмента:")
    assert "единственный" in client.call_tool("list", {})


def test_prompt_pages_do_not_skip_templates(monkeypatch):
    from services.mcp_client import run_prompt_tool

    client = MCPClient(MCPServerConfig(name="docs"))
    client.capabilities = {"prompts": {}}
    monkeypatch.setattr(client, "request", lambda *_: {
        "prompts": [{"name": str(i)} for i in range(55)], "nextCursor": "next",
    })
    first = client.list_prompts("here")
    assert first["nextCursor"] == "here" and first["nextOffset"] == 50
    page = json.loads(run_prompt_tool({"docs": client}, "mcp_list_prompts", {
        "server": "docs", "cursor": first["nextCursor"], "offset": first["nextOffset"],
    }))
    assert [item["name"] for item in page["prompts"]] == ["50", "51", "52", "53", "54"]
    assert page["nextCursor"] == "next" and page["nextOffset"] is None


def test_cached_tools_refresh_only_after_notification(monkeypatch):
    client = MCPClient(MCPServerConfig(name="docs"))
    client.capabilities = {"tools": {}}
    calls = []
    monkeypatch.setattr(client, "list_tools", lambda: calls.append("list") or [MCPTool("docs", "lookup")])
    assert client.refresh_tools() == []
    client._dispatch({"method": "notifications/tools/list_changed"})
    assert [tool.name for tool in client.refresh_tools()] == ["lookup"]
    client.refresh_tools()
    assert calls == ["list"]


def test_tool_discovery_stops_on_a_repeated_cursor(monkeypatch):
    client = MCPClient(MCPServerConfig(name="docs"))
    calls = []

    def request(method, params):
        calls.append(params)
        return {"tools": [], "nextCursor": "same"}

    monkeypatch.setattr(client, "request", request)
    assert client.list_tools() == []
    assert calls == [{}, {"cursor": "same"}]


def test_resource_page_can_be_consumed_in_chunks(monkeypatch):
    client = MCPClient(MCPServerConfig(name="docs"))
    monkeypatch.setattr(client, "request", lambda method, params: {
        "resources": [{"uri": f"docs://{index}"} for index in range(55)], "nextCursor": "next",
    })
    first = client.list_resources("current")
    assert (first["nextCursor"], first["nextOffset"]) == ("current", 50)
    second = client.list_resources(first["nextCursor"], offset=first["nextOffset"])
    assert [item["uri"] for item in second["resources"]] == [f"docs://{i}" for i in range(50, 55)]
    assert (second["nextCursor"], second["nextOffset"]) == ("next", None)


def test_resource_only_server_advertises_paginated_read_tools(monkeypatch):
    from services.mcp_client import resource_tools, run_resource_tool
    import json

    client = MCPClient(MCPServerConfig(name="docs"))
    calls = []

    def request(method, params):
        calls.append((method, params))
        if method == "initialize":
            return {"capabilities": {"resources": {}}}
        if method == "resources/list":
            return {"resources": [{"uri": "docs://guide"}], "nextCursor": "next"}
        return {"contents": [{"text": "Guide"}, {"blob": "SENSITIVE_BINARY"}]}

    monkeypatch.setattr(client, "request", request)
    monkeypatch.setattr(client, "_write", lambda _: None)
    assert client.connect() == []
    assert [item["function"]["name"] for item in resource_tools({"docs": client})] == [
        "mcp_list_resources", "mcp_read_resource"]
    listing = json.loads(run_resource_tool({"docs": client}, "mcp_list_resources",
                                           {"server": "docs", "cursor": "first"}))
    assert listing["nextCursor"] == "next"
    assert ("resources/list", {"cursor": "first"}) in calls
    result = run_resource_tool({"docs": client}, "mcp_read_resource",
                               {"server": "docs", "uri": "docs://guide"})
    assert "Guide" in result and "SENSITIVE_BINARY" not in result


def test_parse_servers_validates_names_transports_and_duplicates():
    for payload in (
        '[{"name":"bad name","command":"node"}]',
        '[{"name":"same","command":"node"},{"name":"same","command":"node"}]',
        '[{"name":"legacy","transport":"sse","url":"http://localhost/mcp"}]',
    ):
        try:
            parse_servers(payload)
        except MCPError:
            continue
        raise AssertionError(f"invalid MCP configuration was accepted: {payload}")


def test_mcp_tools_list_follows_pagination():
    client = MCPClient(MCPServerConfig(name="docs"))
    pages = [
        {"tools": [{"name": "one", "inputSchema": {"type": "object"}}],
         "nextCursor": "page-2"},
        {"tools": [{"name": "two"}, {"name": "one"}]},
    ]
    calls = []

    def request(method, params=None, timeout=None):
        calls.append((method, params))
        return pages.pop(0)

    client.request = request
    tools = client.list_tools()
    assert [tool.name for tool in tools] == ["one", "two"]
    assert calls == [("tools/list", {}), ("tools/list", {"cursor": "page-2"})]


def test_mcp_tool_names_fit_provider_limits_and_route_back_to_original():
    original_name = "tool-" + ("x" * 90)
    tool = MCPTool(server="files", name=original_name)
    assert len(tool.full_name) <= 64
    assert tool.full_name.startswith("files__")
    assert len(tool.as_openai_tool()["function"]["name"]) <= 64

    class FakeClient:
        tools = [tool]

        def call_tool(self, name, arguments):
            return f"called:{name}:{arguments['ok']}"

    assert run_tool({"files": FakeClient()}, tool.full_name, {"ok": 1}) == (
        f"called:{original_name}:1")


def test_http_transport_keeps_session_and_custom_headers():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            seen.append((payload, dict(self.headers.items())))
            if payload.get("method") == "notifications/initialized":
                self.send_response(202)
                self.end_headers()
                return
            if payload.get("method") == "initialize":
                result = {"protocolVersion": "2024-11-05",
                          "serverInfo": {"name": "test-mcp"}, "capabilities": {"tools": {}}}
                extra_headers = {"Mcp-Session-Id": "session-42"}
            elif payload.get("method") == "tools/list":
                result = {"tools": [{"name": "ping", "inputSchema": {"type": "object"}}]}
                extra_headers = {}
            else:
                self.send_error(400)
                return
            body = json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": result}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            for key, value in extra_headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = MCPClient(MCPServerConfig(
        name="remote", transport="http",
        url=f"http://127.0.0.1:{server.server_port}/mcp",
        headers={"Authorization": "Bearer test-token"},
    ), timeout=2)
    try:
        tools = client.connect()
        assert [tool.name for tool in tools] == ["ping"]
        assert seen[1][0]["method"] == "notifications/initialized"
        list_payload, list_headers = seen[2]
        list_headers = {key.lower(): value for key, value in list_headers.items()}
        assert list_payload["method"] == "tools/list"
        assert list_headers["mcp-session-id"] == "session-42"
        assert list_headers["mcp-protocol-version"] == "2024-11-05"
        assert list_headers["authorization"] == "Bearer test-token"
    finally:
        client.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
