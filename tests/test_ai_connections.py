"""Connection administration with dummy credentials and no external requests."""
import json
import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6 import QtWidgets as W

from services.ai_connections import Connections, profile_connection, select_provider, url_problem
from services.ai_service import AIService
from utils.settings_manager import SettingsManager

_APP = W.QApplication.instance() or W.QApplication([])


def custom():
    return {"id": "demo", "name": "Demo", "kind": "anthropic", "models": ["mini"],
            "base_url": "https://example.invalid/v1", "api_key": "old-inline"}


def test_switch_and_remove_named_keys():
    draft = Connections({"ai_provider": "tokenator", "ai_api_key": "sk-tkn-first"})
    draft.add_key("tokenator", "Второй", "Bearer sk-tkn-second")
    with pytest.raises(ValueError):
        draft.add_key("tokenator", "дубль", "sk-tkn-first")
    values = draft.values()
    assert select_provider(values, "tokenator-claude")
    assert values["ai_api_key"] == "sk-tkn-second"
    draft = Connections(values)
    draft.remove_key("tokenator")
    assert draft.values()["ai_api_key"] == "sk-tkn-first"
    draft.remove_key("tokenator")
    assert not Connections(draft.values()).keys


def test_custom_provider_and_profile_never_borrow_another_key():
    config = {"ai_provider": "deepseek", "ai_api_key": "sk-example",
              "ai_custom_providers": [custom()], "ai_base_url": "https://proxy.invalid/v1",
              "ai_provider_keys": {"custom:demo": "updated"}}
    assert select_provider(config, "custom:demo")
    assert AIService(config).is_anthropic
    assert config["ai_api_key"] == "updated"
    assert "api_key" not in config["ai_custom_providers"][0]
    profile = {"provider": "custom:demo"}
    assert profile_connection(config, profile)["ai_api_key"] == "updated"
    profile["base_url"] = "https://another.invalid/v1"
    assert not profile_connection(config, profile)["ai_api_key"]
    assert not select_provider(config, "custom:removed")
    assert config["ai_provider"] == "custom:demo"
    assert select_provider(config, "deepseek")
    assert config["ai_api_key"] == "sk-example"
    assert config["ai_base_url"] == "https://proxy.invalid/v1"
    draft = Connections(config)
    draft.remove_provider(draft.find("custom:demo"))
    assert "updated" not in json.dumps(draft.values())


def test_cleared_legacy_custom_key_does_not_reappear(tmp_path):
    path = tmp_path / "main.json"
    path.write_text(json.dumps({"ai_provider": "custom:demo", "ai_custom_providers": [custom()]}))
    store = SettingsManager(path)
    assert store.settings["ai_api_key"] == "old-inline"
    assert store.settings["ai_base_url"] == custom()["base_url"]
    draft = Connections(store.settings)
    draft.set_key("custom:demo", "")
    store.settings.update(draft.values())
    assert store.save_settings()
    assert not SettingsManager(path).settings["ai_api_key"]


def test_protected_and_split_storage(tmp_path):
    path, agent = tmp_path / "main.json", tmp_path / "agent.json"
    store = SettingsManager(path, agent)
    store.settings.update(ai_profiles=[{"api_key": "test-private-profile"}],
                          ai_custom_providers=[custom()], ai_api_key="sk-test-active",
                          ai_extra_keys={"deepseek": [{"name": "Work", "key": "sk-test-spare"}]})
    assert store.save_settings()
    assert not any(k.startswith("ai_") for k in json.loads(path.read_text("utf-8")))
    if sys.platform == "win32":
        for secret in ("test-private-profile", "sk-test-active", "sk-test-spare", "old-inline"):
            assert secret not in agent.read_text("utf-8")
    else:
        assert agent.stat().st_mode & 0o077 == 0
    reloaded = SettingsManager(path, agent)
    assert reloaded.settings["ai_extra_keys"]["deepseek"][0]["key"] == "sk-test-spare"
    assert reloaded.settings["ai_provider_keys"]["custom:demo"] == "old-inline"
    broken = '{"ai_protected_dpapi_v1":"invalid!"}'
    agent.write_text(broken)
    locked = SettingsManager(path, agent)
    assert locked.storage_error and not locked.save_settings()
    assert agent.read_text() == broken


def test_draft_request_isolated_and_old_result_ignored(monkeypatch):
    from widgets import ProviderManager as ui
    jobs = []
    monkeypatch.setattr(ui, "run_async", lambda fn, on_done, on_error: jobs.append((fn, on_done)))
    settings = {"ai_provider": "deepseek", "ai_api_key": "sk-original",
                "ai_custom_providers": [custom()]}
    manager = ui.ProviderManager(settings)
    manager.key_edit.setText("sk-draft")
    manager.request("test")
    assert settings["ai_api_key"] == "sk-original"
    manager.provider.setCurrentIndex(manager.provider.findData("custom:demo"))
    before = manager.status.text()
    jobs[0][1]((True, "stale"))
    assert manager.status.text() == before
    manager.request("models")
    monkeypatch.setattr(ui.AIService, "list_models", lambda service: ["one", "two"] if service.is_anthropic else [])
    jobs[1][1](jobs[1][0]())
    assert manager.model.currentText() == "one"
    assert "two" in manager.values()["ai_custom_providers"][0]["models"]
    assert settings["ai_custom_providers"] == [custom()]
    manager.request("test")
    jobs[2][1]((False, "Invalid key old-inline"))
    assert "old-inline" not in manager.status.text()
    manager.key_edit.clear()
    assert not manager.values()["ai_api_key"]
    manager.deleteLater()


def test_chat_and_quick_switch_use_matching_provider(monkeypatch, tmp_path):
    from utils import settings_manager
    from widgets.AIAgentPanel import AIAgentPanel
    store = SettingsManager(tmp_path / "settings.json")
    monkeypatch.setattr(settings_manager, "_settings_manager", store)
    store.settings.update(ai_api_key="sk-primary", ai_custom_providers=[custom()],
                          ai_extra_keys={"custom:demo": [{"name": "Рабочий", "key": "second-key"}]})
    panel = AIAgentPanel(None)
    panel._apply_session_preferences({"provider": "custom:demo", "model": "mini"})
    assert panel._service().api_key == "old-inline"
    panel._switch_account("custom:demo", "Рабочий")
    _APP.processEvents()
    assert panel._service().api_key == "second-key"
    assert "sk-primary" not in json.dumps(panel._service().config)
    assert "second-key" not in repr(panel._service())
    panel._apply_session_preferences({"provider": "deepseek"})
    assert panel._service().api_key == "sk-primary"
    assert "second-key" not in json.dumps(panel._session_preferences())
    panel.deleteLater()


def test_local_address_and_url_validation():
    assert url_problem("https://user:pass@example.invalid")
    assert url_problem("https://example.invalid/v1?api_key=demo")
    assert url_problem("https://example.invalid:bad")
    assert not url_problem("http://[::1]:11434/v1")
    assert not AIService({"ai_base_url": "http://[::1]:11434/v1"}).requires_api_key()
    assert AIService({"ai_base_url": "https://localhost.example.invalid"}).requires_api_key()


def test_failed_editor_write_does_not_commit_key_change(tmp_path, monkeypatch):
    from core import ai_store

    path, agent = tmp_path / "main.json", tmp_path / "agent.json"
    store = SettingsManager(path, agent)
    store.settings["ai_api_key"] = "sk-original"
    assert store.save_settings()
    previous = agent.read_bytes()
    replace = ai_store.os.replace

    def locked_editor(source, target):
        if target == path:
            raise PermissionError("busy")
        replace(source, target)

    monkeypatch.setattr(ai_store.os, "replace", locked_editor)
    store.settings.update(ai_api_key="sk-new", theme="light")
    assert not store.save_settings()
    assert agent.read_bytes() == previous
    assert not list(tmp_path.glob(".kvelyra-*"))
