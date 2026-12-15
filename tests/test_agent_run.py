"""Offline contracts for the interactive agent loop and chat handoff."""

import json
from dataclasses import asdict

from services.agent_harness import AgentHarness, ToolRun
from services.agent_run import AgentRun, RunRecord
from services.ai_service import AIError, AIService, ToolCall


class Provider:
    is_anthropic = truncated = False

    def __init__(self, *turns):
        self.turns = iter(turns)
        self.requests = []

    def _openai_tool_round(self, messages, *_):
        self.requests.append(messages)
        return next(self.turns)


def test_pending_process_is_polled_before_accepting_the_answer():
    run = AgentRun("Запусти тесты")
    provider = Provider(
        ("", [ToolCall("start", "exec_command", {"cmd": "pytest"})]),
        ("Готово", []),
        ("", [ToolCall("poll", "write_stdin", {"session_id": "process1"})]),
        ("Тесты прошли.", []),
    )
    calls = []

    def execute(name, args):
        calls.append(name)
        done = name == "write_stdin"
        return json.dumps({"session_id": "process1", "command": "pytest", "output": "",
                           "exit_code": 0 if done else None, "completed": done})

    tools = [{"function": {"name": name}} for name in ("exec_command", "write_stdin")]
    result = AgentHarness(provider, tools, execute, agent_run=run).run([{"role": "user", "content": run.record.goal}])
    assert calls == ["exec_command", "write_stdin"]
    assert "process1" in str(provider.requests[2]) and result.stop_reason == "answer"
    assert run.evidence.tests_passed() and run.record.rounds == 4


def test_changed_files_invalidate_test_claims_without_rerunning_tests():
    run = AgentRun("Исправь модуль и запусти тесты")
    provider = Provider(
        ("", [ToolCall("check", "pytest", {})]),
        ("", [ToolCall("write", "write_file", {"path": "a.py", "content": "private"})]),
        ("Тесты прошли.", []),
        ("Тесты прошли.", []),
    )
    results = iter(["Код возврата: 0", "Создан файл a.py"])
    result = AgentHarness(provider, [{}], lambda *_: next(results), agent_run=run).run([])
    assert result.stop_reason == "incomplete" and "не подтверждён" in result.stop_detail
    assert len(result.tool_runs) == 2 and len(provider.requests) == 4
    assert "После последней правки" in run.record.checks


def test_restored_run_does_not_replay_command_data_or_assume_saved_buffers():
    state = AgentRun("Обнови код")
    state.observe(ToolRun("apply_patch", {"patch": "private"}, json.dumps(
        {"ok": True, "changes": [{"path": "app.py", "unsaved": True}]})))
    state.observe(ToolRun("exec_command", {"cmd": "private"}, '{"output":"private","exit_code":0}'))
    state.observe(ToolRun("update_plan", {"plan": [{"step": "Проверить", "status": "pending"}]}, "ok"))
    saved = json.dumps(asdict(state.snapshot()))
    assert "private" not in saved
    restored = RunRecord.restore(json.loads(saved))
    assert restored.phase == "stopped" and "Проверить" in restored.brief()
    resumed = AgentRun(restored.goal, previous=restored)
    resumed.observe(ToolRun("pytest", {}, "Код возврата: 0"))
    assert not resumed.evidence.tests_passed()
    resumed.observe(ToolRun("editor_save", {"path": "app.py"}, '{"saved":true}'))
    resumed.observe(ToolRun("pytest", {}, "Код возврата: 0"))
    assert resumed.evidence.tests_passed() and not resumed.record.buffers
    assert restored.buffers == ["app.py"]


def test_installing_pytest_is_not_proof_that_tests_passed():
    state = AgentRun("Запусти тесты")
    for command in ("pip install pytest", "echo pytest", "pytest --version"):
        state.observe(ToolRun("exec_command", {"cmd": command}, '{"exit_code":0,"completed":true}'))
    assert not state.evidence.tests_passed()
    assert state.remaining("Тесты прошли.", {})


def test_invalid_streamed_arguments_never_execute_with_defaults():
    provider = Provider(("", [ToolCall.from_stream("a", "action", '{"bad":'),
                              ToolCall.from_stream("b", "action", "[]")]), ("ok", []))
    called = []
    result = AgentHarness(provider, [{}], lambda *args: called.append(args)).run([])
    assert not called and not any(run.ok for run in result.tool_runs)
    assert [m["tool_call_id"] for m in result.messages if m["role"] == "tool"] == ["a", "b"]
    assert not AgentHarness._is_retryable(AIError("Ошибка соединения", status=400))


def test_resume_after_provider_failure_is_isolated_by_chat(qtbot, tmp_path, monkeypatch):
    from widgets.AIAgentPanel import AIAgentPanel
    from services.agent_tools import LocalToolbox
    from utils.settings_manager import init_settings_manager, get_settings_manager

    monkeypatch.setattr("core.ai_store.program_dir", lambda: tmp_path)
    init_settings_manager(str(tmp_path / "settings.json"))
    config = get_settings_manager().settings
    config.update(ai_provider="deepseek", ai_enabled=True, ai_api_key="sk-" + "a" * 32,
                  ai_access_mode="full", ai_mcp_enabled=False)
    service = AIService(config=config)
    calls = []

    def respond(messages, *_):
        calls.append(messages)
        if len(calls) == 1:
            return "", [ToolCall("w", "write_file", {"path": "a.py", "content": "value = 42"})]
        if len(calls) == 2:
            raise AIError("Сбой провайдера", status=400)
        return "Завершено.", []

    service._openai_tool_round = respond

    def create():
        panel = AIAgentPanel(None)
        qtbot.addWidget(panel)
        panel._service = lambda: service
        panel._build_local_tools = lambda should_stop: LocalToolbox(str(tmp_path), should_stop=should_stop)
        return panel

    panel = create()
    panel._send("Напиши модуль", "")
    qtbot.waitUntil(lambda: panel._worker is None)
    assert panel._run_record.phase == "failed"
    assert "value = 42" not in panel._session_path().read_text(encoding="utf-8")
    previous = panel._active_session_id
    panel.clear_conversation()
    assert panel._run_record is None and panel._last_request is None
    assert panel.switch_chat_session(previous) and panel._task_card is not None
    panel.shutdown()

    restored = create()
    restored.load_chat_session()
    assert len(calls) == 2 and restored._run_record.files == ["a.py"]
    restored.resume_task()
    qtbot.waitUntil(lambda: restored._worker is None)
    assert restored._run_record.phase == "completed" and restored._task_card is None
    assert len(calls) == 3 and "a.py" in calls[-1][-1]["content"]
    assert restored._run_record.steps == 1
    restored.shutdown()
