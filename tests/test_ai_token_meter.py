"""Token preview timing, multi-call accounting and the one-line chat footer."""
import os
import pytest
from utils import settings_manager

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6 import QtWidgets
from services.ai_token_meter import TokenMeter
from services.ai_service import AIService
from widgets.AIAgentPanel import AIWorker, AIAgentPanel

_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def panel(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_manager, "_settings_manager",
                        settings_manager.SettingsManager(tmp_path / "settings.json"))
    widget = AIAgentPanel(None)
    yield widget
    widget._worker = None
    widget.deleteLater()


def test_token_meter_combines_rounds_without_summing_cumulative_events():
    now = [0.]
    updates = []
    meter = TokenMeter(updates.append, lambda: now[0])
    meter.begin({"messages": [{"content": "hello"}]})
    for _ in range(100):
        meter.text("a")
    assert len(updates) == 2  # prompt and first token, independent of fragmentation
    now[0] = .25
    meter.text("b", thinking=True)
    assert updates[-1]["estimated"] and updates[-1]["output"] == 26
    meter.event({"usage": {"prompt_tokens": 20, "completion_tokens": 6, "total_tokens": 26}})
    meter.finish({"prompt_tokens": 20, "completion_tokens": 9, "total_tokens": 29})
    meter.begin({"messages": []})
    meter.event({"type": "message_start", "message": {"usage": {"input_tokens": 7,
                                                               "cache_read_input_tokens": 10}}})
    meter.event({"type": "content_block_delta", "delta": {"partial_json": '{"a":12}'}})
    assert meter.snapshot()["output"] == 11
    meter.finish({"output_tokens": 4})
    assert updates[-1]["total"] == 50 and updates[-1]["calls"] == 2
    assert updates[-1]["input"] == 37 and updates[-1]["cached"] == 10
    assert not updates[-1]["estimated"]


def test_worker_stream_reconciles_live_footer_and_does_not_save_estimates(monkeypatch, panel):
    service = AIService({"ai_provider": "custom", "ai_base_url": "http://localhost/v1", "ai_model": "demo"})
    worker = AIWorker(service, "test")
    now = [0.]
    worker.meter = TokenMeter(worker.tokens_changed.emit, lambda: now[0])
    worker.tokens_changed.connect(panel._preview_tokens)
    panel._record_session_stats({"total_tokens": 100})
    checks = []

    def events(path, payload):
        now[0] = .25
        yield {"choices": [{"delta": {"reasoning_content": "thinking"}}]}
        now[0] = 1.5
        yield {"choices": [{"delta": {"content": "Result"}}]}
        checks.append((panel.stats_label.text(), panel._session_stats["total"]))
        yield {"usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30,
                         "completion_tokens_details": {"reasoning_tokens": 5},
                         "prompt_tokens_details": {"cached_tokens": 10}}, "choices": []}

    monkeypatch.setattr(service, "_stream_events", events)
    worker.run()
    assert checks and "≈" in checks[0][0] and "ток/с" in checks[0][0] and checks[0][1] == 100
    panel._worker = worker
    panel._finish_tokens(worker.usage, True)
    panel._worker = None
    assert panel._session_stats["total"] == 130
    assert "≈" not in panel.stats_label.text()
    assert "из кэша 10 (50%)" in panel.stats_label.toolTip()
    assert "рассуждения 5" in panel.stats_label.toolTip()
    before = panel.stats_label.toolTip()
    panel._restore_session_stats(panel._session_stats)
    assert panel.stats_label.toolTip() == before


def test_draft_and_missing_usage_are_not_billed(panel):
    panel.input.setPlainText("Привет")
    panel._count_draft()
    assert "ввод ≈" in panel.stats_label.text() and panel._session_stats is None
    panel.input.clear()
    panel._count_draft()
    panel._preview_tokens(dict(estimated=True, input=28, output=6, total=34))
    panel._finish_tokens({}, True)
    assert "≈34" in panel.stats_label.text()
    assert panel._session_stats["total"] == 0 and panel._session_stats["unreported"] == 1
    panel._reset_session_stats()
    assert panel.stats_label.isHidden()
