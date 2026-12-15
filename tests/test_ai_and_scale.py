"""Tests for the AI agent service and the global UI scale (accessibility)."""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore, QtWidgets

_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_worker_delegates_read_only_project_subtask(tmp_path):
    from services.agent_tools import LocalToolbox
    from widgets.AIAgentPanel import AIWorker

    (tmp_path / "sample.py").write_text("value = 7", encoding="utf-8")
    usage = []

    class Provider:
        is_teaching = False

        def converse(self, prompt, *args, tools, tool_runner, max_rounds=None, **kwargs):
            names = {item["function"]["name"] for item in tools}
            if max_rounds is not None:
                assert "write_file" not in names and "delegate_task" not in names
                assert "недоступен" in tool_runner("write_file", {})
                assert "value = 7" in tool_runner("read_file", {"path": "sample.py"})
                self.last_usage = {"total_tokens": 9}
                return "sample.py содержит value"
            assert "delegate_task" in names
            result = json.loads(tool_runner("delegate_task", {"role": "code", "task": "Найди value"}))
            assert "sample.py" in result["result"]
            self.last_usage = {"total_tokens": 11}
            return "Готово"

    worker = AIWorker(Provider(), "Проверь код", local_tools=LocalToolbox(str(tmp_path)))
    worker.finished_ok.connect(lambda _: usage.append(worker.usage))
    worker.run()
    assert usage == [{"total_tokens": 20}]


def test_agent_search_opens_the_default_browser(monkeypatch):
    from app.agent_workbench import run_workbench

    opened = []
    monkeypatch.setattr(
        "services.system_browser.open_default_browser",
        lambda url="": opened.append(url) or url,
    )
    value = run_workbench(None, "browser_search", {"query": "Python documentation"}, lambda *_args, **_kwargs: None)
    assert value["status"] == "opened"
    assert opened == ["https://duckduckgo.com/?q=Python+documentation"]
    assert value["search_url"] == opened[0]


def test_agent_browser_navigation_uses_the_default_browser(monkeypatch):
    from types import SimpleNamespace
    from widgets.AIAgentPanel import AIAgentPanel

    opened = []
    monkeypatch.setattr(
        "services.system_browser.open_default_browser",
        lambda url="": opened.append(url) or url,
    )
    panel = SimpleNamespace(main_window=SimpleNamespace())
    text = AIAgentPanel._navigate_browser(panel, None, "https://example.test/")
    assert opened == ["https://example.test/"] and "Windows" in text
    done, result = threading.Event(), {}
    AIAgentPanel._on_ui_tool_requested(panel, "browser_read", {}, done, result)
    assert done.is_set() and "системного браузера" in result["error"]


# ----------------------------------------------------------------------
# Mock OpenAI-compatible server
# ----------------------------------------------------------------------
class _Handler(BaseHTTPRequestHandler):
    requests = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.endswith("/models"):
            body = json.dumps({"data": [{"id": "mock-a"}, {"id": "mock-b"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).requests.append({
            "path": self.path,
            "payload": payload,
            "auth": self.headers.get("Authorization"),
        })
        if payload.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for piece in ("Привет", ", мир"):
                chunk = {"choices": [{"delta": {"content": piece}}]}
                self.wfile.write(("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n").encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        body = json.dumps({"choices": [{"message": {"content": "OK"}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _start_server():
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def _config(port, **overrides):
    cfg = {
        "ai_enabled": True,
        # "custom" = generic OpenAI-compatible server: no provider-specific key
        # shape checks, which is exactly what the mock server is.
        "ai_provider": "custom",
        "ai_base_url": f"http://127.0.0.1:{port}/v1",
        "ai_model": "mock-a",
        "ai_api_key": "secret-key",
        "ai_temperature": 3,
        "ai_max_tokens": 256,
    }
    cfg.update(overrides)
    return cfg


# ----------------------------------------------------------------------
# AI service
# ----------------------------------------------------------------------
def test_ai_complete_and_stream():
    from services.ai_service import AIService
    server, port = _start_server()
    try:
        service = AIService(config=_config(port))
        assert service.configuration_problem() is None
        assert service.complete("hi") == "OK"
        text = "".join(service.stream("hi"))
        assert text == "Привет, мир"
        last = _Handler.requests[-1]
        assert last["path"] == "/v1/chat/completions"
        assert last["auth"] == "Bearer secret-key"
        assert last["payload"]["model"] == "mock-a"
        # temperature is stored as 0..20 ints and exposed as 0..2 floats
        assert abs(last["payload"]["temperature"] - 0.3) < 1e-6
    finally:
        server.shutdown()


def test_ai_configuration_validation():
    from services.ai_service import AIService
    disabled = AIService(config={"ai_enabled": False}).configuration_problem()
    assert disabled and ("отключ" in disabled)
    no_url = AIService(config={"ai_model": "m", "ai_api_key": "k", "ai_base_url": ""}).configuration_problem()
    assert no_url and ("URL" in no_url)
    # A missing key falls back to the default provider URL.
    assert AIService(config={"ai_model": "m", "ai_api_key": "k"}).base_url.startswith("https://")
    no_key = AIService(config={"ai_base_url": "https://api.example.com/v1",
                               "ai_model": "m"}).configuration_problem()
    assert no_key and ("ключ" in no_key)
    # local providers do not need a key
    local = AIService(config={"ai_base_url": "http://localhost:1234/v1", "ai_model": "m"})
    assert local.configuration_problem() is None
    assert local.requires_api_key() is False


def test_ai_error_message_is_friendly():
    from services.ai_service import AIService, AIError
    service = AIService(config=_config(9))  # nothing listens on port 9
    try:
        service.complete("hi")
    except AIError as exc:
        assert "соединени" in str(exc).lower() or "подключ" in str(exc).lower()
    else:
        raise AssertionError("expected AIError")


def test_ai_context_and_extraction():
    from services.ai_service import AIService, extract_code_blocks
    ctx = AIService.build_context_block("C:/p/a.py", "print(1)", "python", "print(1)", ["E1: x"])
    assert "<context>" in ctx and "a.py" in ctx and "E1: x" in ctx
    assert extract_code_blocks("text\n```python\nprint(1)\n```\n") == ["print(1)"]


def test_ai_panel_streams_against_mock():
    import time
    from services.ai_service import extract_code_blocks
    from utils.settings_manager import init_settings_manager, get_settings_manager
    server, port = _start_server()
    try:
        try:
            init_settings_manager(ROOT)
        except Exception:
            pass
        get_settings_manager().settings.update(_config(port))
        from widgets.AIAgentPanel import AIAgentPanel
        panel = AIAgentPanel(None)
        panel.show()
        panel.input.setPlainText("привет")
        panel.send_message()
        deadline = time.time() + 15
        while time.time() < deadline:
            _APP.processEvents()
            if panel._worker is None and panel._history:
                break
            time.sleep(0.02)
        _APP.processEvents()
        assert panel._history, "the answer must be appended to the conversation"
        assert "Привет" in panel.transcript_text()
        assert extract_code_blocks("```py\nx=1\n```") == ["x=1"]
    finally:
        server.shutdown()


def test_ai_panel_renders_user_bubble_widget():
    """User messages are real rounded widgets embedded in the transcript."""
    from widgets import AIAgentPanel as panel_module
    panel = panel_module.AIAgentPanel(None)
    panel.resize(380, 600)
    panel.show()
    _APP.processEvents()
    panel._append_user("Проверь функцию greet")
    for _ in range(10):
        _APP.processEvents()
    widgets = panel.findChildren(panel_module._UserBubble)
    assert widgets, "a user bubble widget must be embedded"
    assert "greet" in widgets[-1].label.text()
    assert widgets[-1].side == "out"
    # The bubble is really part of the message list, not a detached widget.
    assert widgets[-1].parent() is not None
    assert panel.messages.indexOf(widgets[-1]) >= 0


def test_ai_markdown_is_split_into_text_and_code():
    """Code fences become editor-backed widgets, prose stays rich text."""
    from widgets.ChatMessage import split_markdown_blocks
    blocks = split_markdown_blocks("text\n```python\nprint(1)\n```\nafter")
    kinds = [kind for kind, _ in blocks]
    assert kinds == ["text", "code", "text"], kinds
    language, code = blocks[1][1]
    assert language == "python"
    assert "print(1)" in code
    # Prose carries no <pre> and no leftover fences.
    prose = "".join(payload for kind, payload in blocks if kind == "text")
    assert "<pre" not in prose
    assert "```" not in prose
    assert "after" in prose


def test_ai_key_shape_diagnostics():
    """Wrong *shapes* of key are explained instead of a bare provider 401."""
    from services.ai_service import AIService, AIError

    base = {"ai_enabled": True, "ai_provider": "deepseek",
            "ai_base_url": "https://api.deepseek.com/v1",
            "ai_model": "deepseek-chat"}

    # The real support case: a UUID (a key *id*, not a key) was pasted.
    uuid_key = "3e0ff2db-f9cb-4888-ba7d-be13b833ffb0"
    svc = AIService(config={**base, "ai_api_key": uuid_key})
    assert svc.api_key == uuid_key
    assert "UUID" in svc.key_looks_like()
    problem = svc.configuration_problem()
    assert problem and "UUID" in problem and "sk-" in problem

    # A valid-looking key passes validation.
    assert AIService(config={**base, "ai_api_key": "sk-" + "a" * 32}).configuration_problem() is None

    # A "Bearer " prefix is stripped automatically instead of causing a 401.
    bearer = AIService(config={**base, "ai_api_key": "Bearer sk-" + "b" * 32})
    assert bearer.api_key == "sk-" + "b" * 32
    assert bearer.configuration_problem() is None

    # Pasted parameter names and URLs are rejected with advice.
    assert "api_key=" in AIService(config={**base, "ai_api_key": "api_key=sk-abc"}).key_format_problem()
    assert "URL" in AIService(config={**base, "ai_api_key": "https://x.y/keys"}).key_format_problem()

    # The 401 text names the problem and echoes the provider's masked tail.
    message = svc._describe_401("Authentication Fails, Your api key: ****ffb0 is invalid")
    assert "401" in message and "sk-" in message and "ffb0" in message


def test_ai_http_401_is_actionable():
    from services.ai_service import AIService, AIError
    svc = AIService(config={"ai_enabled": True, "ai_base_url": "https://api.deepseek.com/v1",
                            "ai_model": "deepseek-chat",
                            "ai_api_key": "3e0ff2db-f9cb-4888-ba7d-be13b833ffb0"})
    err = svc._friendly_http_error(
        401, '{"error":{"message":"Authentication Fails, Your api key: ****ffb0 is invalid"}}')
    assert isinstance(err, AIError)
    text = str(err)
    assert "UUID" in text and "platform.deepseek.com" in text


# ----------------------------------------------------------------------
# UI scale
# ----------------------------------------------------------------------
def test_provider_registry_covers_requested_services():
    """DeepSeek, OpenAI/ChatGPT, Claude, Gemini, opencode must all exist."""
    from services.ai_providers import PROVIDERS, get_provider
    for key in ("deepseek", "openai", "anthropic", "gemini", "opencode"):
        assert key in PROVIDERS, f"missing provider {key}"
        spec = get_provider(key)
        assert spec.base_url, f"{key} needs a base url"
        assert spec.models, f"{key} needs models"
        assert spec.key_url, f"{key} needs a key page"
    # Claude speaks its own protocol, Gemini stays on the OpenAI shape.
    assert get_provider("anthropic").kind == "anthropic"
    assert get_provider("gemini").kind == "openai"
    # Cursor Premium: Grok 4.7 on the Grok API, Composer 2.5 on the Cursor API.
    grok = get_provider("grok")
    cursor = get_provider("cursor")
    assert grok.kind == "openai"
    assert grok.base_url == "https://api.x.ai/v1"
    assert grok.default_model == "grok-4.7"
    assert cursor.kind == "cursor"
    assert cursor.default_model == "composer-2.5"


def test_free_models_are_offered():
    from services.ai_providers import PROVIDERS
    free = [m for spec in PROVIDERS.values() for m in spec.models if m.free]
    assert len(free) >= 8, "several free models must be advertised"
    assert any(":free" in m.id for m in free)      # OpenRouter
    assert any(m.id.startswith("gemini") for m in free)


def test_anthropic_protocol_uses_native_headers_and_payload():
    from services.ai_service import AIService
    svc = AIService(config={"ai_enabled": True, "ai_provider": "anthropic",
                            "ai_base_url": "https://api.anthropic.com/v1",
                            "ai_model": "claude-sonnet-4-5", "ai_api_key": "sk-ant-test"})
    headers = svc._headers()
    assert headers.get("x-api-key") == "sk-ant-test"
    assert "Authorization" not in headers
    assert headers.get("anthropic-version")
    payload = svc._payload([{"role": "system", "content": "sys"},
                            {"role": "user", "content": "hi"}], stream=True)
    # The system prompt is a cacheable block (prompt caching) for Anthropic.
    system = payload["system"]
    assert isinstance(system, list) and system[0]["text"] == "sys"
    assert system[0]["cache_control"] == {"type": "ephemeral"}
    assert all(m["role"] != "system" for m in payload["messages"])
    assert svc._endpoint("/messages") == "https://api.anthropic.com/v1/messages"


def test_gemini_key_shape_hint():
    from services.ai_service import AIService
    svc = AIService(config={"ai_enabled": True, "ai_provider": "gemini",
                            "ai_base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                            "ai_model": "gemini-2.5-flash", "ai_api_key": "sk-not-google"})
    problem = svc.key_format_problem()
    assert problem and "AIza" in problem


def test_chat_commands_and_mentions_parse():
    from services.ai_commands import COMMANDS, parse_input
    assert len(COMMANDS) >= 10
    parsed = parse_input("/model claude-sonnet-4-5")
    assert parsed.is_command and parsed.command.name == "model"
    assert parsed.command_arg == "claude-sonnet-4-5"
    parsed = parse_input("@src/app.py объясни код")
    assert parsed.mentions == ["src/app.py"]
    assert parsed.text == "объясни код"
    parsed = parse_input("обычный вопрос")
    assert not parsed.is_command and not parsed.mentions


def test_default_context_scope_is_none():
    """An independent request is the default (no project attached)."""
    from utils.settings_manager import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS.get("ai_context_scope") == "none"


def test_mcp_server_config_parsing():
    import json as _json
    from services.mcp_client import parse_servers, MCPError
    cfg = _json.dumps([
        {"name": "files", "transport": "stdio", "command": "npx", "args": ["-y", "srv"]},
        {"name": "docs", "url": "http://localhost:3001/mcp"},
    ])
    servers = parse_servers(cfg)
    assert [s.name for s in servers] == ["files", "docs"]
    assert servers[0].transport == "stdio" and servers[0].command == "npx"
    assert servers[1].transport == "http"
    assert parse_servers("") == []
    try:
        parse_servers("{not json")
    except MCPError:
        pass
    else:
        raise AssertionError("invalid JSON must raise MCPError")


def test_mcp_tool_is_namespaced_for_the_model():
    from services.mcp_client import MCPTool
    tool = MCPTool(server="files", name="read_file", description="read",
                   schema={"type": "object", "properties": {}})
    assert tool.full_name == "files__read_file"
    spec = tool.as_openai_tool()
    assert spec["type"] == "function"
    assert spec["function"]["name"] == "files__read_file"


def test_ai_welcome_is_removed_when_chat_starts():
    """Regression: the greeting hints stayed behind the first message."""
    from widgets import AIAgentPanel as panel_module
    panel = panel_module.AIAgentPanel(None)
    panel.resize(380, 600)
    panel.show()
    _APP.processEvents()
    assert panel._welcome_visible
    hint = "/ — команды · @ — файлы"
    assert hint in panel.transcript_text()
    panel._clear_welcome()
    _APP.processEvents()
    assert not panel._welcome_visible
    assert hint not in panel.transcript_text()
    # Clearing twice must be a no-op (and must not hang).
    panel._clear_welcome()


def test_ai_panel_has_model_and_scope_pickers(tmp_path):
    from widgets import AIAgentPanel as panel_module
    from utils.settings_manager import init_settings_manager
    init_settings_manager(tmp_path / "settings.json")
    panel = panel_module.AIAgentPanel(None)
    _APP.processEvents()
    assert panel.model_btn.text()
    assert panel.scope_btn.text() in panel_module.SCOPE_LABELS.values()
    scope_items = [a for a in panel._scope_menu.actions() if a.data() in panel_module.SCOPE_LABELS]
    assert len(scope_items) == 4
    assert {a.data() for a in scope_items} == set(panel_module.SCOPE_LABELS)
    assert any(a.text() == "Прикреплять выделение / строку"
               for a in panel._scope_menu.actions())
    assert any(a.text() for a in panel._model_menu.actions())
    panel.setFixedWidth(190)
    panel.resize(190, 620)
    panel.show()
    _APP.processEvents()
    assert panel.scope_btn.text() == "Конт."
    assert panel.model_btn.text() == "ИИ"
    controls = [panel.scope_btn, panel.model_btn, panel.send_btn, panel.mode_btn,
                panel.reasoning_btn, panel.access_button]
    for control in controls:
        point = control.mapTo(panel.composer, QtCore.QPoint(0, 0))
        assert point.x() >= 0
        assert point.x() + control.width() <= panel.composer.width()
    for index, first in enumerate(controls):
        for second in controls[index + 1:]:
            first_rect = QtCore.QRect(first.mapTo(panel.composer, QtCore.QPoint(0, 0)),
                                      first.size())
            second_rect = QtCore.QRect(second.mapTo(panel.composer, QtCore.QPoint(0, 0)),
                                       second.size())
            assert not first_rect.intersects(second_rect)
    panel.send_btn.hide()
    panel.stop_btn.show()
    panel._fit_composer_buttons()
    assert panel.stop_btn.isVisible()
    assert not panel.send_btn.isVisible()
    panel._restore_composer_after_request()
    assert panel.send_btn.isVisible()
    assert not panel.stop_btn.isVisible()


def test_open_files_context_includes_unsaved_editor_buffers():
    from types import SimpleNamespace
    from widgets.AIAgentPanel import AIAgentPanel

    class _Editor:
        file_path = "src/live.py"

        def get_code(self):
            return "value = 'unsaved'\n"

    class _Group:
        def count(self):
            return 1

        def widget(self, index):
            return _Editor()

    panel = AIAgentPanel(None)
    try:
        panel.main_window = SimpleNamespace(editor_groups=lambda: [_Group()])
        context = panel._collect_open_files_context()
        assert "src/live.py" in context
        assert "unsaved" in context
    finally:
        panel.deleteLater()


def test_agent_edit_updates_an_open_editor_buffer_and_keeps_it_dirty():
    from types import SimpleNamespace
    from widgets.AIAgentPanel import AIAgentPanel

    class _Editor:
        file_path = "app.py"

        def __init__(self):
            self.editor = QtWidgets.QPlainTextEdit()
            self.editor.setPlainText("value = 1\n")

        def get_code(self):
            return self.editor.toPlainText()

    editor = _Editor()

    class _Group:
        def count(self):
            return 1

        def widget(self, index):
            return editor

    class _Window:
        def editor_groups(self):
            return [_Group()]

        def save_current_session(self):
            pass

    panel = AIAgentPanel(None)
    try:
        panel.main_window = _Window()
        event, result = threading.Event(), {}
        panel._on_ui_tool_requested("edit_file", {
            "path": "app.py", "expected": "value = 1\n",
            "old_text": "value = 1", "new_text": "value = 2",
        }, event, result)
        assert event.is_set()
        assert not result.get("error"), result
        assert editor.get_code() == "value = 2\n"
        assert editor.editor.document().isModified()
    finally:
        panel.deleteLater()


def test_deepseek_models_are_current():
    """DeepSeek's current API models are deepseek-flash (V4.1-Flash-1017) and v4-pro."""
    from services.ai_providers import get_provider, models_for
    spec = get_provider("deepseek")
    ids = [m.id for m in spec.models]
    assert "deepseek-flash" in ids
    assert "deepseek-v4-pro" in ids
    flash = next(m for m in spec.models if m.id == "deepseek-flash")
    assert flash.version == "DeepSeek-V4.1-Flash-1017"
    # Retired names must not be offered as first-class choices.
    assert "deepseek-reasoner" not in ids
    assert spec.default_model == "deepseek-flash"


def test_ai_service_normalizes_legacy_model_labels():
    from services.ai_providers import get_provider
    from services.ai_service import AIService

    assert AIService(config={"ai_provider": "deepseek", "ai_model": "DeepSeek Flash"}).model == "deepseek-flash"
    assert AIService(config={"ai_provider": "deepseek", "ai_model": "deepseek-chat"}).model == "deepseek-flash"
    assert AIService(config={"ai_provider": "deepseek", "ai_model": "deepseek-v4-flash-vision-exp"}).model == "deepseek-flash"
    # The Anthropic-format endpoint is declared for Claude-compatible clients.
    assert get_provider("deepseek").anthropic_base_url \
        == "https://api.deepseek.com/anthropic"


def test_tokenator_provider_is_one_account_with_four_routes():
    """Tokenator: one key, four route/protocol entries (RF and VPN)."""
    from services.ai_providers import PROVIDERS, get_provider

    for key in ("tokenator", "tokenator-claude", "tokenator-vpn",
                "tokenator-claude-vpn"):
        assert key in PROVIDERS, f"missing provider {key}"
        spec = get_provider(key)
        assert spec.models, f"{key} needs models"
        assert spec.credential_key == "tokenator", "all routes share one key"
        assert spec.base_url.startswith("https://api.tokenator.")
    # Russia without a VPN vs. the VPN route.
    assert get_provider("tokenator").base_url == "https://api.tokenator.top/v1"
    assert get_provider("tokenator-claude").base_url == \
        "https://api.tokenator.top/anthropic"
    assert get_provider("tokenator-vpn").base_url == "https://api.tokenator.cloud/v1"
    assert get_provider("tokenator-claude-vpn").base_url == \
        "https://api.tokenator.cloud/anthropic"
    # OpenAI-compatible vs. the native Claude wire protocol.
    assert get_provider("tokenator").kind == "openai"
    assert get_provider("tokenator-vpn").kind == "openai"
    assert get_provider("tokenator-claude").kind == "anthropic"
    assert get_provider("tokenator-claude-vpn").kind == "anthropic"


def test_tokenator_catalogue_is_distinct_and_shared():
    from services.ai_providers import family_of, get_provider

    spec = get_provider("tokenator")
    ids = [m.id for m in spec.models]
    assert len(ids) == len(set(ids)), "duplicate model ids in the catalogue"
    assert len(ids) >= 80
    for model_id in ("claude-opus-5.5", "gpt-6.2-sol", "gemini-4-neon",
                     "deepseek-v4.1-flash-1017", "kimi-k3.1-pro", "qwen-4-max"):
        assert model_id in ids, f"{model_id} missing from the catalogue"
    # Every route serves the same catalogue, and a route's default is current.
    for key in ("tokenator-claude", "tokenator-vpn", "tokenator-claude-vpn"):
        assert [m.id for m in get_provider(key).models] == ids
    assert spec.default_model == "claude-opus-5.5"
    # The picker folds the catalogue into families.
    assert family_of("claude-opus-5.5") == "Claude"
    assert family_of("free-gpt-6.2-sol") == "GPT"
    assert family_of("qwen3.8-27b") == "Qwen"
    assert family_of("hy-mt2-7b") == "HY"


def test_tokenator_endpoints_and_key_format():
    from services.ai_providers import get_provider
    from services.ai_service import AIService

    key = "sk-tkn-00000000-0000-0000-0000-000000000000"
    openai = AIService(config={"ai_provider": "tokenator",
                               "ai_base_url": get_provider("tokenator").base_url,
                               "ai_model": "gpt-6.2-sol", "ai_api_key": key})
    assert openai._endpoint("/chat/completions") == \
        "https://api.tokenator.top/v1/chat/completions"
    assert openai._headers()["Authorization"] == f"Bearer {key}"
    assert openai.key_format_problem() is None

    claude = AIService(config={"ai_provider": "tokenator-claude",
                               "ai_base_url": get_provider("tokenator-claude").base_url,
                               "ai_model": "claude-opus-5.5", "ai_api_key": key})
    assert claude._endpoint("/messages") == \
        "https://api.tokenator.top/anthropic/v1/messages"
    assert claude._headers()["x-api-key"] == key
    assert "Authorization" not in claude._headers()

    wrong = AIService(config={"ai_provider": "tokenator",
                              "ai_base_url": get_provider("tokenator").base_url,
                              "ai_model": "gpt-6.2-sol", "ai_api_key": "abc"})
    assert "sk-tkn-" in (wrong.key_format_problem() or "")


def test_thinking_by_default_providers_need_reasoning_echo():
    """DeepSeek V4.x thinks by default: tool turns must echo reasoning back."""
    from services.ai_service import AIService

    deepseek = AIService(config={"ai_provider": "deepseek", "ai_api_key": "sk-test",
                                 "ai_base_url": "https://api.deepseek.com"})
    assert deepseek.reasoning_required is True
    # A custom endpoint on the same host has the same rule.
    custom = AIService(config={"ai_provider": "custom", "ai_api_key": "sk-test",
                               "ai_base_url": "https://api.deepseek.com/v1"})
    assert custom.reasoning_required is True
    # Providers with an optional thinking switch keep the old behaviour.
    openai = AIService(config={"ai_provider": "openai", "ai_api_key": "sk-test",
                               "ai_base_url": "https://api.openai.com/v1"})
    assert openai.reasoning_required is False
    tokenator = AIService(config={"ai_provider": "tokenator", "ai_api_key": "sk-tkn-test",
                                  "ai_base_url": "https://api.tokenator.top/v1"})
    assert tokenator.reasoning_required is False
    off = AIService(config={"ai_provider": "deepseek", "ai_api_key": "sk-test",
                            "ai_base_url": "https://api.deepseek.com",
                            "ai_reasoning_effort": "none"})
    assert off.reasoning_required is False
    disabled = off._payload([{"role": "user", "content": "hi"}], stream=False)
    assert disabled["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in disabled
    high = AIService(config={"ai_provider": "deepseek", "ai_api_key": "sk-test",
                             "ai_reasoning_effort": "high"})
    assert high._payload([{"role": "user", "content": "hi"}], stream=False)["reasoning_effort"] == "high"
    ceiling = AIService(config={"ai_provider": "deepseek", "ai_api_key": "sk-test",
                                "ai_reasoning_effort": "max"})
    assert ceiling._payload([{"role": "user", "content": "hi"}], stream=False)["reasoning_effort"] == "max"
    automatic = AIService(config={"ai_provider": "deepseek", "ai_api_key": "sk-test"})
    plain = automatic._payload([{"role": "user", "content": "hi"}], stream=False)
    assert "thinking" not in plain and "reasoning_effort" not in plain
    picture = {
        "role": "user",
        "content": [{"type": "text", "text": "смотри"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,aa"}}],
    }
    pro = AIService(config={"ai_provider": "deepseek", "ai_api_key": "sk-test",
                            "ai_model": "deepseek-v4-pro"})
    sent = pro._payload([picture], stream=False)["messages"][0]["content"]
    assert sent[1]["type"] == "text" and "deepseek-flash" in sent[1]["text"]


def test_reasoning_content_error_repairs_the_payload_instead_of_disabling_thinking():
    """The 400 about reasoning_content must not switch the session out of
    thinking mode: the assistant tool turn simply gets the missing field."""
    from services.ai_service import AIError, AIService

    service = AIService(config={"ai_provider": "openai", "ai_api_key": "sk-test",
                                "ai_base_url": "https://api.openai.com/v1",
                                "ai_reasoning_effort": "high"})
    payload = {
        "model": "m",
        "reasoning_effort": "high",
        "messages": [
            {"role": "user", "content": "прочитай"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "read_file",
                                          "arguments": '{"path": "a.py"}'}}]},
            {"role": "tool", "tool_call_id": "call_1", "content": "print(1)"},
        ],
    }
    error = AIError("The `reasoning_content` in the thinking mode must be passed "
                    "back to the API.", status=400)
    repaired = service._fallback_payload(payload, error)
    assert repaired is not None
    assert repaired["messages"][1]["reasoning_content"] == ""
    # Thinking stays enabled — it is not a "reasoning parameter" problem.
    assert repaired["reasoning_effort"] == "high"
    assert getattr(service, "_reasoning_unsupported", False) is False


def test_no_stale_models_advertised():
    """Guard against re-introducing models that providers no longer serve."""
    from services.ai_providers import PROVIDERS
    retired = {
        "deepseek-chat", "deepseek-reasoner", "gpt-4o", "o3-mini",
        "claude-opus-4-1-20250805", "gemini-2.0-flash", "gemini-2.0-flash-lite",
        "mixtral-8x7b-32768",
    }
    offered = {m.id for spec in PROVIDERS.values() for m in spec.models}
    assert not (offered & retired), f"stale models still offered: {offered & retired}"


def test_endpoint_building_matches_each_provider_style():
    from services.ai_service import AIService

    def url(base, provider, path):
        svc = AIService(config={"ai_provider": provider, "ai_base_url": base,
                                "ai_model": "m", "ai_api_key": "k"})
        return svc._endpoint(path)

    # Bare host and explicit /v1 must both work (DeepSeek docs list both).
    assert url("https://api.deepseek.com", "deepseek", "/chat/completions") == \
        "https://api.deepseek.com/v1/chat/completions"
    assert url("https://api.deepseek.com/v1", "deepseek", "/chat/completions") == \
        "https://api.deepseek.com/v1/chat/completions"
    # Gemini's compatibility endpoint keeps its own path.
    assert url("https://generativelanguage.googleapis.com/v1beta/openai", "gemini",
               "/chat/completions").endswith("/v1beta/openai/chat/completions")
    # Anthropic must never grow a /v1 prefix.
    assert url("https://api.anthropic.com/v1", "anthropic", "/messages") == \
        "https://api.anthropic.com/v1/messages"
    assert url("https://api.deepseek.com/anthropic", "anthropic", "/messages") == \
        "https://api.deepseek.com/anthropic/messages"
    # Tokenator: the dashboard base already contains /v1, and the Anthropic
    # root receives exactly one /v1 before /messages.
    assert url("https://api.tokenator.top/v1", "tokenator", "/chat/completions") == \
        "https://api.tokenator.top/v1/chat/completions"
    assert url("https://api.tokenator.top/v1/v1", "tokenator", "/chat/completions") == \
        "https://api.tokenator.top/v1/chat/completions"
    assert url("https://api.tokenator.top/anthropic", "tokenator-claude", "/messages") == \
        "https://api.tokenator.top/anthropic/v1/messages"


def test_tokenator_balance_uses_the_documented_path():
    from services.tokenator_api import balance_url, format_balance
    assert balance_url("https://api.tokenator.top/v1") == "https://api.tokenator.top/v1/tokens"
    assert balance_url("https://api.tokenator.top/anthropic") == \
        "https://api.tokenator.top/anthropic/v1/tokens"
    text = format_balance({
        "limit": 1000000, "used": 240000, "remaining": 760000,
        "free_models": [{"model": "free-grok-4.6", "tokens_remaining": 418000,
                         "resets_at": "2026-08-19T00:00:00Z"}],
    })
    assert "760000" in text and "free-grok-4.6" in text


def test_chat_messages_are_telegram_bubbles():
    """User bubbles align right ("out"), answers align left ("in"), with a stamp."""
    from widgets import AIAgentPanel as panel_module
    panel = panel_module.AIAgentPanel(None)
    panel.resize(420, 600)
    panel.show()
    _APP.processEvents()
    panel._clear_welcome()
    user = panel._append_user("Улучши greet")
    bot = panel._append_assistant("Готово.", mark_thinking=False)
    _APP.processEvents()
    assert user.side == "out" and bot.side == "in"
    # No time stamp: the bubbles stay clean (the design has no message clock).
    assert not hasattr(user, "time_label")
    # Author grouping: the second message from the same author is tighter.
    second = panel._append_assistant("Ещё.", mark_thinking=False)
    assert second._grouped is True
    assert user._grouped is False


def test_agent_stream_and_progress_are_separate_from_history(monkeypatch, tmp_path):
    from services.agent_harness import ToolRun
    from utils.settings_manager import init_settings_manager
    from widgets.AIAgentPanel import AIAgentPanel, AIWorker

    monkeypatch.setattr("core.ai_store.program_dir", lambda: tmp_path / "install")
    init_settings_manager(str(tmp_path / "settings.json"))
    panel = AIAgentPanel(None)
    panel._clear_welcome()
    panel._append_user("Исправь файл")

    class Provider:
        is_teaching = False

        def converse(self, *args, on_text, on_tool, on_tool_end, on_reasoning, **kwargs):
            on_reasoning("Скрытый текст")
            on_text("Нашёл ")
            on_text("ошибку.")
            on_tool("apply_patch", {})
            on_tool_end(ToolRun("apply_patch", {}, json.dumps({
                "ok": True, "changes": [{"path": "a.py", "unsaved": True}]})))
            assert "Нашёл ошибку." in panel.transcript_text()
            assert "a.py (в редакторе)" in panel.transcript_text()
            on_tool_end(ToolRun("exec_command", {}, '{"completed":true,"exit_code":2}'))
            on_text("Ответ поступает")
            panel._paint_preview()
            text = panel.transcript_text()
            assert "Промежуточные итоги" in text and "код 2" in text
            assert "Ответ поступает" in text and "Скрытый текст" not in text
            assert not panel._history
            return "Ответ поступает целиком."

    try:
        worker = AIWorker(Provider(), "Исправь файл")
        errors = []
        worker.chunk.connect(panel._on_chunk)
        worker.reasoning.connect(panel._on_reasoning)
        worker.tool_started.connect(panel._on_tool_started)
        worker.tool_finished.connect(panel._on_tool_finished)
        worker.finished_ok.connect(lambda answer: panel._on_finished("Исправь файл", answer))
        worker.failed.connect(errors.append)
        worker.run()
        assert not errors
        text = panel.transcript_text()
        assert text.count("Ответ поступает") == 1 and "Промежуточные итоги" not in text
        assert [m.content for m in panel._history] == ["Исправь файл", "Ответ поступает целиком."]
    finally:
        panel.deleteLater()


def test_reasoning_bubble_is_removed_on_finish():
    """The live "thinking" placeholder must not survive the final answer."""
    from widgets import AIAgentPanel as panel_module
    panel = panel_module.AIAgentPanel(None)
    panel.resize(420, 600)
    panel.show()
    _APP.processEvents()
    panel._clear_welcome()
    panel._append_user("вопрос")
    panel._on_chunk("Думаю про имя. ")
    _APP.processEvents()
    assert panel._thinking_bubble is not None
    assert "Думает" in panel.transcript_text()
    panel._on_finished("вопрос", "Финальный ответ.")
    _APP.processEvents()
    text = panel.transcript_text()
    assert "Думает" not in text, "thinking placeholder must be removed"
    assert "Финальный ответ." in text


def test_context_menu_is_exclusive():
    """Exactly one context scope can be active at a time."""
    from widgets import AIAgentPanel as panel_module
    from utils.settings_manager import init_settings_manager, get_settings_manager
    try:
        init_settings_manager(ROOT)
    except Exception:
        pass
    get_settings_manager().settings["ai_context_scope"] = "none"
    panel = panel_module.AIAgentPanel(None)
    panel._refresh_menus()
    panel._set_scope("file")
    checked = [a.text() for a in panel._scope_menu.actions() if a.isChecked()]
    assert len(checked) == 1, f"expected one checked scope, got {checked}"
    panel._set_scope("project")
    checked = [a.text() for a in panel._scope_menu.actions() if a.isChecked()]
    assert len(checked) == 1


def test_tokenator_settings_share_one_key_between_routes():
    """Switching connection routes preserves the partner key and resolves the saved model."""
    from utils.settings_manager import init_settings_manager, get_settings_manager
    from widgets.SettingsWidget import SettingsWidget

    try:
        init_settings_manager(ROOT)
    except Exception:
        pass
    settings = get_settings_manager().settings
    settings.update({"ai_provider": "tokenator", "ai_model": "gpt-6-luna",
                     "ai_api_key": "", "ai_provider_keys": {},
                     "ai_base_url": "https://api.tokenator.top/v1"})
    settings["ai_active_profile"] = ""
    widget = SettingsWidget(parent=None)
    widget._select_page(widget._compact_navigation.findText("ИИ-агент"))
    provider = widget.controls['ai_provider']
    offered = {provider.itemData(i) for i in range(provider.count())}
    assert {"tokenator", "tokenator-claude", "tokenator-vpn",
            "tokenator-claude-vpn"} <= offered
    provider.setCurrentIndex(provider.findData("tokenator"))
    assert widget.controls['ai_base_url'].text() == "https://api.tokenator.top/v1"
    # The saved model survives opening the page (it is not reset to the default).
    assert widget._collect_ai_settings()['ai_model'] == "gpt-6-luna"
    key_edit = widget.controls['ai_api_key']
    key_edit.setText("sk-tkn-test")
    key_edit.editingFinished.emit()
    # Switching the wire protocol keeps the same account key in the field.
    provider.setCurrentIndex(provider.findData("tokenator-claude"))
    assert widget.controls['ai_api_key'].text() == "sk-tkn-test"
    assert widget.controls['ai_base_url'].text() == \
            "https://api.tokenator.top/anthropic"
    values = widget._collect_ai_settings()
    assert values['ai_provider'] == "tokenator-claude"
    assert values['ai_model'] == "claude-opus-5.5"
    assert values['ai_provider_keys']['tokenator'] == "sk-tkn-test"


def test_models_hidden_without_api_key():
    """Providers without a key must not appear in the model menu."""
    from widgets import AIAgentPanel as panel_module
    from utils.settings_manager import init_settings_manager, get_settings_manager
    try:
        init_settings_manager(ROOT)
    except Exception:
        pass
    settings = get_settings_manager().settings
    settings.update({"ai_provider": "deepseek", "ai_api_key": "sk-test",
                     "ai_model": "deepseek-flash"})
    settings["ai_provider_keys"] = {}
    settings["ai_active_profile"] = ""
    panel = panel_module.AIAgentPanel(None)
    panel._refresh_menus()
    labels = " | ".join(a.text() for a in panel._model_menu.actions() if a.text())
    assert "Claude" not in labels, "Claude has no key and must be hidden"
    assert "Google Gemini" not in labels
    assert "OpenAI" not in labels
    assert "DeepSeek Flash" not in labels
    assert "Добавить профиль" in labels


def test_tokenator_models_are_selectable_in_chat():
    """The partner's catalogue is reachable from the chat model picker."""
    from widgets import AIAgentPanel as panel_module
    from utils.settings_manager import init_settings_manager, get_settings_manager
    try:
        init_settings_manager(ROOT)
    except Exception:
        pass
    settings = get_settings_manager().settings
    settings.update({"ai_provider": "tokenator", "ai_model": "claude-opus-5.5",
                     "ai_api_key": "sk-tkn-test",
                     "ai_base_url": "https://api.tokenator.top/v1"})
    settings["ai_active_profile"] = ""
    settings["ai_provider_keys"] = {}
    panel = panel_module.AIAgentPanel(None)
    panel._refresh_menus()
    submenu = next((a.menu() for a in panel._model_menu.actions()
                    if a.text().startswith("Tokenator")), None)
    assert submenu is not None, "a provider with a key must be offered"
    families = {a.text(): a.menu() for a in submenu.actions() if a.menu() is not None}
    assert any(title.startswith("Claude") for title in families)
    assert any(title.startswith("GPT") for title in families)
    # The four routes share one catalogue: a "Подключение" switch, not 4 lists.
    connection = families.get("Подключение")
    assert connection is not None
    routes = [a.text() for a in connection.actions()]
    assert set(routes) == {"РФ (OpenAI API)", "РФ (Claude API)",
                           "VPN (OpenAI API)", "VPN (Claude API)"}
    claude = next(a.menu() for a in submenu.actions()
                  if a.text().startswith("Claude"))
    models = {a.text(): a for a in claude.actions()}
    assert models["Claude Opus 5.5"].isChecked()
    models["Claude Sonnet 5.5"].trigger()
    _APP.processEvents()
    saved = get_settings_manager().settings
    assert saved["ai_model"] == "claude-sonnet-5.5"
    assert saved["ai_provider"] == "tokenator"
    # The key stays parked with its account, so switching routes keeps it.
    assert saved["ai_provider_keys"]["tokenator"] == "sk-tkn-test"
    assert saved["ai_api_key"] == "sk-tkn-test"


def test_messages_queue_while_busy(monkeypatch):
    """Sending during an answer must queue, not drop, the message."""
    from widgets import AIAgentPanel as panel_module
    panel = panel_module.AIAgentPanel(None)
    panel.resize(420, 600)
    panel.show()
    _APP.processEvents()
    # A live worker means "busy": _send must enqueue instead of starting a new one.
    panel._worker = object()
    try:
        panel._send("второе сообщение", "", None)
        panel._send("третье сообщение", "", None)
        assert panel.pending_count() == 2
        assert panel.queue_chip.isVisible()
        assert "2" in panel.queue_chip.text()
    finally:
        panel._worker = None
    # Check dispatch without leaving a real worker running into the next test.
    dispatched = []
    monkeypatch.setattr(panel, "_send", lambda *args: dispatched.append(args))
    panel._drain_queue()
    _APP.processEvents()
    assert panel.pending_count() == 1
    assert dispatched == [("второе сообщение", "", None)]
    panel.deleteLater()


def test_file_scope_is_not_overridden_by_project_sync():
    """Choosing "текущий файл" must survive a project open/close sync."""
    from widgets import AIAgentPanel as panel_module
    from utils.settings_manager import init_settings_manager, get_settings_manager
    try:
        init_settings_manager(ROOT)
    except Exception:
        pass
    panel = panel_module.AIAgentPanel(None)
    panel._set_scope("file")
    assert panel._scope() == "file"
    # No project open: syncing must keep "file", not fall back to none.
    panel.main_window = None
    panel.sync_scope_with_project()
    assert panel._scope() == "file"


def test_projects_file_uses_absolute_writable_path():
    """Regression: projects.json was a relative path → PermissionError on save."""
    from widgets.ProjectManager import ProjectManager
    manager = ProjectManager()
    path = Path(manager.projects_file)
    assert path.is_absolute(), f"projects file must be absolute, got {path}"
    # It must live in the user's profile, never in the working directory.
    assert str(path) != "projects.json"
    assert os.path.abspath(path) != os.path.abspath("projects.json")
    # Saving must succeed and be readable back.
    assert manager.save_projects() is True
    assert path.exists()
    import json as _json
    _json.loads(path.read_text(encoding="utf-8"))


def test_projects_file_survives_unwritable_cwd():
    """Saving must not depend on the process working directory."""
    import tempfile
    from widgets.ProjectManager import ProjectManager
    manager = ProjectManager()
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "projects.json"
        manager.projects_file = target
        manager.projects = {}
        assert manager.save_projects() is True
        assert target.exists()


def test_output_budget_is_not_limited_by_default():
    """There is no local token cap any more: the provider's limit applies."""
    from services.ai_service import AIService

    base = {"ai_enabled": True, "ai_provider": "deepseek",
            "ai_base_url": "https://api.deepseek.com",
            "ai_model": "deepseek-flash", "ai_api_key": "sk-test"}

    # No configured budget -> the field is not sent at all.
    assert AIService(config=base).max_tokens is None
    # The legacy saved budget must not keep limiting answers either.
    assert AIService(config={**base, "ai_max_tokens": 1600}).max_tokens is None
    assert AIService(config={**base, "ai_max_tokens": 8192}).max_tokens is None
    # A deliberate larger value is respected verbatim.
    assert AIService(config={**base, "ai_max_tokens": 32000}).max_tokens == 32000


def test_truncated_answer_is_auto_continued():
    """finish_reason=length must resume generation instead of showing half a sentence."""
    import json as _json
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            body = _json.loads(self.rfile.read(n) or b"{}")
            continued = any("Продолжи ответ" in str(m.get("content", ""))
                            for m in body.get("messages", []))
            calls.append(continued)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if not continued:
                pieces = ["Первая половина, "]
                finish = "length"
            else:
                pieces = ["вторая половина."]
                finish = "stop"
            for piece in pieces:
                chunk = {"choices": [{"delta": {"content": piece}}]}
                self.wfile.write(("data: " + _json.dumps(chunk, ensure_ascii=False)
                                  + "\n\n").encode())
                self.wfile.flush()
            final = {"choices": [{"delta": {}, "finish_reason": finish}]}
            self.wfile.write(("data: " + _json.dumps(final) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    from services.ai_service import AIService
    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        svc = AIService(config={"ai_enabled": True, "ai_provider": "custom",
                                "ai_base_url": f"http://127.0.0.1:{port}/v1",
                                "ai_model": "m", "ai_api_key": "k"})
        answer = svc.converse("вопрос")
    finally:
        server.shutdown()
    assert answer == "Первая половина, вторая половина."
    assert calls == [False, True], "a second continuation request must be made"
    assert svc.last_finish_reason == "stop"
    assert svc.truncated is False


def test_reasoning_content_rejection_is_repaired_on_the_next_attempt():
    """End-to-end: a thinking-mode server answers 400 when a tool round loses
    ``reasoning_content``. The client must repair the message and retry — not
    silently disable thinking mode for the rest of the session."""
    import json as _json
    from services.ai_service import AIService

    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            body = _json.loads(self.rfile.read(n) or b"{}")
            messages = body.get("messages", [])
            assistant_calls = [m for m in messages
                               if m.get("role") == "assistant" and m.get("tool_calls")]
            requests.append({"messages": messages, "body": body})
            if assistant_calls and "reasoning_content" not in assistant_calls[-1]:
                payload = _json.dumps({"error": {"message": (
                    "The `reasoning_content` in the thinking mode must be passed "
                    "back to the API."), "type": "invalid_request_error"}})
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload.encode())
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if not assistant_calls:
                chunk = {"choices": [{"delta": {"tool_calls": [{
                    "index": 0, "id": "call_1", "type": "function",
                    "function": {"name": "read_file",
                                 "arguments": '{"path": "a.py"}'}}]}}]}
                self.wfile.write(("data: " + _json.dumps(chunk) + "\n\n").encode())
                final = {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}
            else:
                final = {"choices": [{"delta": {"content": "Готово."},
                                      "finish_reason": "stop"}]}
            self.wfile.write(("data: " + _json.dumps(final) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        service = AIService(config={"ai_enabled": True, "ai_provider": "custom",
                                    "ai_base_url": f"http://127.0.0.1:{port}/v1",
                                    "ai_model": "m", "ai_api_key": "k",
                                    "ai_reasoning_effort": "medium"})
        answer = service.converse(
            "прочитай a.py", tools=[{"type": "function", "function": {
                "name": "read_file", "description": "Read a file",
                "parameters": {"type": "object", "properties": {}}}}],
            tool_runner=lambda *_: "print(1)")
    finally:
        server.shutdown()

    assert answer == "Готово."
    # The rejected attempt was retried with the field present.
    rejected = [m for m in requests[1]["messages"]
                if m.get("role") == "assistant"][-1]
    assert "reasoning_content" not in rejected
    repaired = [m for m in requests[-1]["messages"]
                if m.get("role") == "assistant"][-1]
    assert repaired["reasoning_content"] == ""
    assert requests[-1]["body"].get("reasoning_effort") == "medium"
    assert getattr(service, "_reasoning_unsupported", False) is False


def test_thinking_provider_echoes_reasoning_before_the_first_request():
    """DeepSeek thinks by default: the field must be present in the very first
    request, even when the tool round in the history was stored without it."""
    import json as _json
    from services.ai_service import AIService

    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            body = _json.loads(self.rfile.read(n) or b"{}")
            messages = body.get("messages", [])
            assistant_calls = [m for m in messages
                               if m.get("role") == "assistant" and m.get("tool_calls")]
            requests.append({"messages": messages, "body": body})
            if assistant_calls and "reasoning_content" not in assistant_calls[-1]:
                payload = _json.dumps({"error": {"message": (
                    "The `reasoning_content` in the thinking mode must be passed "
                    "back to the API."), "type": "invalid_request_error"}})
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload.encode())
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if not assistant_calls:
                chunk = {"choices": [{"delta": {"tool_calls": [{
                    "index": 0, "id": "call_1", "type": "function",
                    "function": {"name": "read_file",
                                 "arguments": '{"path": "a.py"}'}}]}}]}
                self.wfile.write(("data: " + _json.dumps(chunk) + "\n\n").encode())
                final = {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}
            else:
                final = {"choices": [{"delta": {"content": "Готово."},
                                      "finish_reason": "stop"}]}
            self.wfile.write(("data: " + _json.dumps(final) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        service = AIService(config={"ai_enabled": True, "ai_provider": "deepseek",
                                    "ai_base_url": f"http://127.0.0.1:{port}/v1",
                                    "ai_model": "deepseek-flash",
                                    "ai_api_key": "sk-test"})
        answer = service.converse(
            "прочитай a.py", tools=[{"type": "function", "function": {
                "name": "read_file", "description": "Read a file",
                "parameters": {"type": "object", "properties": {}}}}],
            tool_runner=lambda *_: "print(1)")
    finally:
        server.shutdown()

    assert answer == "Готово."
    assert len(requests) == 2, "no rejected attempt may be needed"
    assistant_turn = [m for m in requests[-1]["messages"]
                      if m.get("role") == "assistant" and m.get("tool_calls")][-1]
    assert assistant_turn["reasoning_content"] == ""

    # The echo is idempotent and stays off for providers without thinking mode.
    payload = {"model": "m", "messages": [assistant_turn]}
    assert service._ensure_reasoning_echo(
        service._ensure_reasoning_echo(payload))["messages"][0]["reasoning_content"] == ""
    plain = AIService(config={"ai_enabled": True, "ai_provider": "openai",
                              "ai_base_url": "https://api.openai.com/v1",
                              "ai_model": "gpt-4o-mini", "ai_api_key": "sk-test"})
    bare = {"model": "m", "messages": [{"role": "assistant", "content": "",
                                        "tool_calls": [{"id": "c1"}]}]}
    assert plain._ensure_reasoning_echo(bare) is bare


def test_slash_only_input_does_not_crash():
    """Regression: typing just "/" raised IndexError inside a Qt slot."""
    from services.ai_commands import find_command, parse_input
    assert find_command("/") is None
    assert find_command("") is None
    assert find_command("/   ") is None
    parsed = parse_input("/")
    assert parsed.command is None
    assert find_command("/help").name == "help"


def test_mcp_config_accepts_map_form():
    """The standard {"mcpServers": {...}} map must parse, not raise."""
    import json as _json
    from services.mcp_client import parse_servers
    payload = _json.dumps({"mcpServers": {
        "files": {"command": "npx", "args": ["-y", "srv"]},
        "docs": {"url": "http://localhost:3001/mcp"},
    }})
    servers = parse_servers(payload)
    assert sorted(s.name for s in servers) == ["docs", "files"]
    by_name = {s.name: s for s in servers}
    assert by_name["files"].transport == "stdio"
    assert by_name["docs"].transport == "http"


def test_clear_conversation_resets_queue_and_state():
    """A new dialog must not inherit the previous queue or request state."""
    from widgets import AIAgentPanel as panel_module
    panel = panel_module.AIAgentPanel(None)
    _APP.processEvents()
    panel._enqueue("старое сообщение", "", None)
    assert panel.pending_count() == 1
    panel._last_request = ("старое", "", None)
    panel.clear_conversation()
    _APP.processEvents()
    assert panel.pending_count() == 0
    assert panel._last_request is None
    assert not panel._history


def test_tool_call_signal_exists():
    """MCP tool calls used to raise AttributeError: no such signal."""
    from widgets import AIAgentPanel as panel_module
    panel = panel_module.AIAgentPanel(None)
    assert hasattr(panel_module.AIAgentPanel, "_tool_called")
    panel._tool_called.emit("files__list", "{}")
    _APP.processEvents()


def test_teaching_prompt_is_added_only_in_teach_mode():
    """The tutor rules must appear in the system prompt only in teach mode."""
    from services.ai_service import AIService
    base = {"ai_provider": "deepseek", "ai_base_url": "https://api.deepseek.com",
            "ai_model": "deepseek-flash", "ai_api_key": "sk-test"}
    solve = AIService(config=dict(base, ai_mode="solve"))
    teach = AIService(config=dict(base, ai_mode="teach"))
    assert solve.mode == "solve"
    assert teach.mode == "teach"
    assert "НАСТАВНИК" not in solve.build_system_prompt()
    assert "НАСТАВНИК" in teach.build_system_prompt()
    # The "give ready code" instruction must not fight the tutor rules.
    assert "готовый к запуску код" not in teach.build_system_prompt()


def test_teaching_filter_strips_long_code_blocks():
    """A long ready-made block is hidden in teach mode and kept in solve mode."""
    from services.ai_service import (
        AIService, enforce_teaching_rules, has_forbidden_solution,
        TEACHING_HIDDEN_NOTE, TEACHING_FOLLOWUP_QUESTION)
    fence = "```"
    long_block = ("Вот решение:\n" + fence + "python\n"
                  + "\n".join(f"x = {i}" for i in range(5))
                  + "\n" + fence + "\nГотово.")
    short_hint = ("Подсказка: " + fence + "python\nreturn x\n" + fence
                  + "\nЧто вернёт при пустом списке?")
    base = {"ai_provider": "deepseek", "ai_base_url": "https://api.deepseek.com",
            "ai_model": "deepseek-flash", "ai_api_key": "sk-test"}

    assert has_forbidden_solution(long_block) is True
    assert has_forbidden_solution(short_hint) is False

    teach = AIService(config=dict(base, ai_mode="teach"))
    filtered = enforce_teaching_rules(long_block, teach)
    assert TEACHING_HIDDEN_NOTE in filtered
    assert TEACHING_FOLLOWUP_QUESTION in filtered
    assert "x = 0" not in filtered

    solve = AIService(config=dict(base, ai_mode="solve"))
    assert enforce_teaching_rules(long_block, solve) == long_block
    # A single-line hint is explicitly allowed by the rules.
    assert enforce_teaching_rules(short_hint, teach) == short_hint


def test_mode_command_switches_and_persists(tmp_path):
    """The command and visible mode picker share the same setting."""
    from widgets import AIAgentPanel as panel_module
    from utils.settings_manager import init_settings_manager, get_settings_manager
    init_settings_manager(tmp_path / "settings.json")
    sm = get_settings_manager()
    sm.settings["ai_mode"] = "solve"

    panel = panel_module.AIAgentPanel(None)
    _APP.processEvents()
    assert panel.mode_btn.menu() is panel._mode_menu
    assert panel._mode_actions["solve"].isChecked()
    assert panel.mode_btn.text() == "Решение"
    assert panel.mode_badge.isHidden()

    assert panel.set_mode("teach") is True
    _APP.processEvents()
    assert sm.get_setting("ai_mode") == "teach"
    assert panel.mode_btn.text() == "Наставник"
    assert panel._mode_actions["teach"].isChecked()
    assert not panel.mode_badge.isHidden()

    assert panel.set_mode("solve") is True
    _APP.processEvents()
    assert sm.get_setting("ai_mode") == "solve"
    assert panel.mode_badge.isHidden()

    # Unknown values are rejected and do not change the mode.
    assert panel.set_mode("nonsense") is False
    assert sm.get_setting("ai_mode") == "solve"


def test_mode_defaults_to_solve():
    from services.ai_service import AIService
    svc = AIService(config={"ai_provider": "deepseek",
                            "ai_base_url": "https://api.deepseek.com",
                            "ai_model": "deepseek-flash", "ai_api_key": "sk-test"})
    assert svc.mode == "solve"
    assert AIService(config={"ai_mode": "bogus"}).mode == "solve"


def test_teaching_strictness_levels():
    """Each strictness level allows a different amount of code."""
    from services.ai_service import (
        AIService, TEACH_STRICTNESS_CODE_LINES, enforce_teaching_rules,
        has_forbidden_solution)
    fence = "```"

    def block(lines: int) -> str:
        body = "\n".join(f"x{i} = {i}" for i in range(lines))
        return f"Смотри:\n{fence}python\n{body}\n{fence}\nЧто скажешь?"

    base = {"ai_provider": "deepseek", "ai_base_url": "https://api.deepseek.com",
            "ai_model": "deepseek-flash", "ai_api_key": "sk-test",
            "ai_mode": "teach"}

    soft = AIService(config=dict(base, ai_teach_strictness="soft"))
    normal = AIService(config=dict(base, ai_teach_strictness="normal"))
    strict = AIService(config=dict(base, ai_teach_strictness="strict"))

    assert (soft.teach_code_limit, normal.teach_code_limit,
            strict.teach_code_limit) == (5, 3, 0)
    assert TEACH_STRICTNESS_CODE_LINES["soft"] > TEACH_STRICTNESS_CODE_LINES["normal"]

    # A 4-line block is fine for soft, forbidden for normal and strict.
    assert has_forbidden_solution(block(4), soft.teach_code_limit) is False
    assert has_forbidden_solution(block(4), normal.teach_code_limit) is True
    assert has_forbidden_solution(block(4), strict.teach_code_limit) is True

    # Strict forbids even a single line of code.
    assert has_forbidden_solution(block(1), strict.teach_code_limit) is True
    assert has_forbidden_solution(block(1), normal.teach_code_limit) is False

    # Enforcement follows the level.
    assert enforce_teaching_rules(block(4), soft) == block(4)
    assert "скрыт" in enforce_teaching_rules(block(4), normal)
    assert "скрыт" in enforce_teaching_rules(block(1), strict)

    # The strictness text reaches the system prompt.
    assert "МЯГКИЙ" in soft.build_system_prompt()
    assert "СТРОГИЙ" in strict.build_system_prompt()


def test_teaching_strictness_defaults_and_validation():
    from services.ai_service import AIService
    base = {"ai_provider": "deepseek", "ai_base_url": "https://api.deepseek.com",
            "ai_model": "deepseek-flash", "ai_api_key": "sk-test", "ai_mode": "teach"}
    assert AIService(config=base).teach_strictness == "normal"
    assert AIService(config=dict(base, ai_teach_strictness="bogus")).teach_strictness == "normal"
    assert AIService(config=dict(base, ai_teach_strictness="STRICT")).teach_strictness == "strict"


def test_strictness_command_and_panel_picker():
    from widgets import AIAgentPanel as panel_module
    from utils.settings_manager import init_settings_manager, get_settings_manager
    try:
        init_settings_manager(ROOT)
    except Exception:
        pass
    sm = get_settings_manager()
    sm.settings["ai_mode"] = "teach"
    sm.settings["ai_teach_strictness"] = "normal"

    panel = panel_module.AIAgentPanel(None)
    _APP.processEvents()
    assert set(panel._strictness_actions) == {"soft", "normal", "strict"}

    assert panel.set_strictness("strict") is True
    _APP.processEvents()
    assert sm.get_setting("ai_teach_strictness") == "strict"
    assert "строгий" in panel.mode_badge.text()

    assert panel.set_strictness("soft") is True
    assert "мягкий" in panel.mode_badge.text()

    assert panel.set_strictness("bogus") is False
    assert sm.get_setting("ai_teach_strictness") == "soft"


def test_ui_scale_stylesheet_math():
    from app.ui_scale import normalize_scale, scale_stylesheet
    assert normalize_scale(10) == 75
    assert normalize_scale(500) == 200
    assert normalize_scale("125") == 125
    assert normalize_scale("nonsense") == 100
    qss = "QWidget { font-size: 13px; border: 1px solid #FFFFFF; padding: 0 8px; }"
    scaled = scale_stylesheet(qss, 150)
    assert "font-size: 20px" in scaled
    assert "padding: 0 12px" in scaled
    assert "#FFFFFF" in scaled
    assert "border: 2px solid" in scaled
    tiny = scale_stylesheet("QLabel { border: 1px solid #000000; }", 75)
    assert "border: 1px solid" in tiny
    assert "0.5px" not in scale_stylesheet("QLabel { border: 1px solid #000000; }", 50)


def test_ui_scale_applies_and_restores():
    from app import ui_scale
    from PyQt6 import QtGui
    app = _APP
    base_point = app.font().pointSizeF()
    applied = ui_scale.apply_ui_scale(app, 150, stylesheet_provider=lambda: "QLabel { min-height: 20px; }")
    assert applied == 150
    assert ui_scale.current_scale() == 150
    assert ui_scale.scale_px(20) == 30
    assert app.font().pointSizeF() > base_point
    ui_scale.apply_ui_scale(app, 100, stylesheet_provider=lambda: "QLabel { min-height: 20px; }")
    assert ui_scale.current_scale() == 100
    assert ui_scale.scale_px(20) == 20


def test_ui_scale_presets_cover_range():
    from app.ui_scale import available_scales
    presets = available_scales()
    assert presets[0] == 75 and presets[-1] == 200
    assert 100 in presets and presets == sorted(presets)


def test_panel_reasoning_chip_reflects_setting():
    """The chat header offers every reasoning level and shows the current one."""
    from utils.settings_manager import get_settings_manager
    sm = get_settings_manager()
    previous = sm.settings.get("ai_reasoning_effort")
    sm.settings["ai_reasoning_effort"] = "high"
    try:
        from widgets.AIAgentPanel import AIAgentPanel
        panel = AIAgentPanel(None)
        try:
            panel._refresh_reasoning_menu()
            assert panel._reasoning_effort() == "high"
            assert "Выс" in panel.reasoning_btn.text(), panel.reasoning_btn.text()
            labels = [action.text() for action in panel._reasoning_menu.actions()]
            assert len(labels) == 6, labels
        finally:
            panel.deleteLater()
    finally:
        sm.settings["ai_reasoning_effort"] = previous


def test_chat_sessions_are_persisted_and_new_chat_keeps_previous_history(monkeypatch):
    """Starting a new chat keeps older project sessions available."""
    import tempfile
    from pathlib import Path as _Path
    from core.ai_store import chat_file
    from services.ai_service import AIMessage
    from widgets.AIAgentPanel import AIAgentPanel

    project = _Path(tempfile.mkdtemp(prefix="pyscribe_session_"))
    monkeypatch.setattr("core.ai_store.program_dir", lambda: project / "install")
    from utils.settings_manager import init_settings_manager
    init_settings_manager(str(project / "settings.json"))

    class _Project:
        root_path = str(project)

    class _Window:
        current_project = _Project()

    panel = AIAgentPanel(None)
    try:
        panel.main_window = _Window()
        panel._history = [AIMessage("user", "привет"), AIMessage("assistant", "ответ")]
        panel._record_session_stats({"input_tokens": 30, "output_tokens": 12})
        panel.save_chat_session()
        saved = chat_file(str(project))
        assert saved.is_file(), "session file must be written"
        assert "install" in saved.parts and saved.parent.name == "ai_chats"
        assert not (project / ".kvelyra" / "ai_chat.json").exists()
        panel._history = []
        assert panel.load_chat_session() == 2
        assert [m.role for m in panel._history] == ["user", "assistant"]
        assert "диалог 42" in panel.stats_label.text()
        panel.clear_conversation()
        assert panel.stats_label.isHidden()
        payload = __import__("json").loads(saved.read_text(encoding="utf-8"))
        assert payload["version"] == 2
        assert len(payload["sessions"]) == 2
        active = next(item for item in payload["sessions"]
                      if item["id"] == payload["active_session_id"])
        previous = next(item for item in payload["sessions"]
                        if item["id"] != payload["active_session_id"])
        assert active["messages"] == []
        assert len(previous["messages"]) == 2
        assert panel.switch_chat_session(previous["id"])
        assert [message.content for message in panel._history] == ["привет", "ответ"]
        assert "диалог 42" in panel.stats_label.text()
    finally:
        panel.deleteLater()


def test_agent_stats_footer_updates_and_resets():
    """The footer separates the last request from the known chat total."""
    from widgets.AIAgentPanel import AIAgentPanel

    panel = AIAgentPanel(None)
    try:
        panel._record_session_stats({"prompt_tokens": 100, "completion_tokens": 50})
        text = panel.stats_label.text()
        assert "запрос 150 · диалог 150" in text, text
        assert "вход 100 · выход 50" in panel.stats_label.toolTip()
        assert not panel.stats_label.isHidden()
        panel._record_session_stats({"total_tokens": 20})
        assert "запрос 20 · диалог 170" in panel.stats_label.text()
        panel._record_session_stats({})
        assert "запрос — · диалог 170+" in panel.stats_label.text()
        saved = json.loads(json.dumps(panel._session_stats))
        panel._reset_session_stats()
        assert panel.stats_label.isHidden()
        panel._restore_session_stats(saved)
        assert "диалог 170+" in panel.stats_label.text()
    finally:
        panel.deleteLater()


def test_stop_button_stops_a_running_team_request(monkeypatch, tmp_path):
    """The composer Stop control is the way to cancel the request in the chat."""
    from utils.settings_manager import init_settings_manager
    from widgets.AIAgentPanel import AIAgentPanel

    monkeypatch.setattr("core.ai_store.program_dir", lambda: tmp_path / "install")
    init_settings_manager(str(tmp_path / "settings.json"))
    panel = AIAgentPanel(None)
    panel.resize(420, 640)
    panel.show()
    try:
        assert not panel.stop_btn.isVisible()
        assert panel.send_btn.isVisible()
        panel._set_stop_available(True)
        assert panel.stop_btn.isVisible()
        assert not panel.send_btn.isVisible()

        class _Cancel:
            def __init__(self):
                self.stopped = False

            def is_set(self):
                return self.stopped

            def set(self):
                self.stopped = True

        class _Team:
            def __init__(self):
                self.busy = True
                self._cancel = _Cancel()
                self._applying = None
                self.stopped = False

            def stop(self):
                self.stopped = True
                self._cancel.set()

        team = _Team()
        monkeypatch.setattr(panel, "_agent_team_tab", lambda: team)
        panel.stop_request()
        assert team.stopped
        panel._set_stop_available(False)
        assert not panel.stop_btn.isVisible()
        assert panel.send_btn.isVisible()
    finally:
        panel.deleteLater()


def test_activity_line_stays_under_the_current_request(monkeypatch, tmp_path):
    """Reasoning and progress follow the request they belong to."""
    from utils.settings_manager import init_settings_manager
    from widgets.AIAgentPanel import AIAgentPanel

    monkeypatch.setattr("core.ai_store.program_dir", lambda: tmp_path / "install")
    init_settings_manager(str(tmp_path / "settings.json"))
    panel = AIAgentPanel(None)
    try:
        panel._clear_welcome()
        panel._show_activity("Запускаю задачу…")
        panel._append_user("исправь вход")
        panel._show_activity("Проверяю изменения")

        def widgets():
            found = []
            for index in range(panel.messages.count()):
                item = panel.messages.itemAt(index)
                widget = item.widget() if item is not None else None
                if widget is not None:
                    found.append(widget)
            return found

        rows = widgets()
        user_index = next(index for index, widget in enumerate(rows)
                          if getattr(widget, "_side", None) == "out")
        activity_index = rows.index(panel._activity_label)
        assert activity_index == user_index + 1
        assert "Проверяю изменения" in panel.transcript_text()
    finally:
        panel.deleteLater()


def test_request_indicator_shows_until_the_answer_lands(monkeypatch, tmp_path):
    """The chat shows a live line for the whole request, then drops it."""
    from utils.settings_manager import init_settings_manager
    from widgets.AIAgentPanel import AIAgentPanel

    monkeypatch.setattr("core.ai_store.program_dir", lambda: tmp_path / "install")
    init_settings_manager(str(tmp_path / "settings.json"))
    panel = AIAgentPanel(None)
    try:
        panel._clear_welcome()
        panel._show_activity("Запрос выполняется")
        assert "Запрос выполняется" in panel.transcript_text()
        assert panel._activity_timer.isActive()
        panel._on_finished("вопрос", "Готово.")
        text = panel.transcript_text()
        assert "Запрос выполняется" not in text
        assert "Готово." in text
        assert not panel._activity_timer.isActive()
    finally:
        panel.deleteLater()


def test_tool_activity_line_is_transient():
    """Tool calls appear while running and vanish when the answer lands."""
    from widgets.AIAgentPanel import AIAgentPanel

    panel = AIAgentPanel(None)
    try:
        panel._clear_welcome()
        panel._on_tool_started("run_terminal_command",
                               {"command": "python -m py_compile documentation_module.py"})
        text = panel.transcript_text()
        assert "run_terminal_command" in text
        # A second tool replaces the same single line instead of appending.
        panel._on_tool_started("write_file", {"path": "documentation_module.py"})
        text = panel.transcript_text()
        assert "run_terminal_command" not in text
        assert text.count("write_file") == 1
        panel._on_finished("исправь", "Готово: файл обновлён.")
        text = panel.transcript_text()
        assert "write_file" not in text, "tool trace must be removed after the answer"
        assert "Готово: файл обновлён." in text
    finally:
        panel.deleteLater()


def test_ai_panel_uses_one_row_header_and_readable_composer(tmp_path):
    """Settings travel with the prompt while session actions stay in the header."""
    from utils.settings_manager import init_settings_manager
    from widgets.AIAgentPanel import AIAgentPanel

    init_settings_manager(str(tmp_path / "settings.json"))
    panel = AIAgentPanel(None)
    try:
        header = panel.findChild(QtWidgets.QFrame, "aiHeader")
        assert header is not None
        assert header.height() <= 60, header.height()
        assert panel.more_btn.parent() is header
        for widget in (panel.model_btn, panel.mode_btn, panel.reasoning_btn,
                       panel.access_button, panel.scope_btn):
            assert widget.parent() is panel.composer
            assert widget.menu().actions()
        assert panel.input._min_height == 39, panel.input._min_height
        assert panel.input._max_height == 147
        assert panel.input.height() == 39, panel.input.height()
    finally:
        panel.deleteLater()


def test_ai_panel_typography_scale_matches_chat(monkeypatch):
    """Chat prose follows UI settings, while code keeps the editor font."""
    from types import SimpleNamespace
    from app.styling import user_appearance_qss
    from app.ui_scale import scale_px
    from utils import settings_manager
    from widgets.ChatMessage import chat_body_font, chat_code_font_px, chat_editor_font, chat_font_px
    import widgets.TerminalWidget as terminal_module

    settings = {
        "editor_font": "Consolas",
        "editor_font_size": 15,
        "ui_font": "Segoe UI",
        "ui_font_size": 14,
        "terminal_font_size": 14,
    }
    monkeypatch.setattr(settings_manager, "get_settings_manager", lambda: SimpleNamespace(get_setting=settings.get))
    monkeypatch.setattr(terminal_module, "get_settings_manager", settings_manager.get_settings_manager)
    terminal = terminal_module.InteractiveTerminalEdit(None)
    terminal.apply_terminal_settings()
    assert terminal.document().defaultFont().family() == "Segoe UI"
    assert chat_editor_font().family() == "Consolas"
    assert terminal.document().defaultFont().pointSize() == scale_px(14)
    assert chat_editor_font().pointSize() == scale_px(15)
    assert chat_body_font().family() == QtWidgets.QApplication.font().family()
    assert chat_font_px() == scale_px(15)
    assert chat_code_font_px() == max(11, chat_font_px() - 1)
    qss = user_appearance_qss(settings, 13)
    assert "QPlainTextEdit#aiInput" in qss
    assert "QPlainTextEdit#chatCodeView" not in qss
    assert "QToolButton#aiScopeButton" in qss
    assert "font-size: 15pt" in qss  # Editor only.
    assert "font-size: 9pt" not in qss


if __name__ == "__main__":
    tests = [(n, o) for n, o in list(globals().items())
             if n.startswith("test_") and callable(o)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}", flush=True)
        except Exception as exc:
            failed += 1
            import traceback
            print(f"FAIL {name}: {type(exc).__name__}: {exc}", flush=True)
            traceback.print_exc()
    print(f"\n{len(tests) - failed}/{len(tests)} tests passed", flush=True)
    sys.exit(1 if failed else 0)
