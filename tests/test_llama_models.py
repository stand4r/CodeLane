"""Offline tests for llama.cpp administration. No model weights or binaries required."""
import hashlib
import io
from threading import Event

import pytest

from services import llama_models as models
from services.ai_connections import Connections, select_provider, service_config
from services.ai_service import AIService
from services.llama_runtime import runtime


CONTENT = b"GGUF" + bytes(range(100))
DIGEST = hashlib.sha256(CONTENT).hexdigest()


def test_gguf_catalog_groups_shards_and_excludes_patches(monkeypatch):
    filenames = ["Q4-00002-of-00002.gguf", "Q4-00001-of-00002.gguf", "mmproj-test.gguf",
                 "patch-unsloth/sub/patch-1.gguf", "Q5-00001-of-00002.gguf", "README.md"]
    data = {"sha": "a" * 40,
            "siblings": [{"rfilename": name, "size": len(CONTENT), "lfs": {"sha256": DIGEST}}
                         for name in filenames]}
    monkeypatch.setattr(models, "_metadata", lambda url: data)
    repo = "https://huggingface.co/org/weights"
    only, = models.catalog(repo)
    assert only.label == "Q4"
    assert only.size == len(CONTENT) * 2
    assert only.files[0].filename == filenames[1]
    assert only == models.catalog(repo + "/blob/main/" + filenames[0] + "?download=true")[0]
    assert "/resolve/" + data["sha"] in only.files[0].url
    for invalid in ("../a", "https://wrong.example/org/model", "https://huggingface.co/a/b/resolve/main/../v"):
        with pytest.raises(ValueError):
            models.repository(invalid)


def test_gguf_resume_hash_and_cache(tmp_path, monkeypatch):
    asset = models.Asset("m.gguf", "https://example.invalid/m.gguf", len(CONTENT), DIGEST)
    model = models.Model("org/name", "a" * 40, (asset,))
    calls = []

    def response(url, headers):
        calls.append(headers)
        remaining = io.BytesIO(CONTENT[32:])
        remaining.status = 206
        remaining.headers = {"Content-Range": f"bytes 32-{len(CONTENT)-1}/{len(CONTENT)}"}
        return remaining

    monkeypatch.setattr(models, "_open", response)
    folder = tmp_path / "org--name" / ("a" * 12)
    folder.mkdir(parents=True)
    part = folder / "m.gguf.part"
    part.write_bytes(CONTENT[:32])
    stop = Event()
    stop.set()
    with pytest.raises(InterruptedError):
        models.download(model, tmp_path, stop, lambda *_: None)
    stop.clear()
    path = models.download(model, tmp_path, stop, lambda *_: None)
    assert path.read_bytes() == CONTENT and not part.exists()
    assert models.download(model, tmp_path, stop, lambda *_: None) == path
    assert calls == [{"Range": "bytes=32-"}]
    path.unlink()
    part.write_bytes(b"x" * 32)
    with pytest.raises(ValueError, match="SHA-256"):
        models.download(model, tmp_path, stop, lambda *_: None)
    assert not path.exists() and not part.exists()


def test_gguf_local_import_and_model_selection(tmp_path, monkeypatch):
    first = tmp_path / "demo-00001-of-00002.gguf"
    second = tmp_path / "demo-00002-of-00002.gguf"
    second.write_bytes(CONTENT)
    with pytest.raises(ValueError):
        models.local_files(second)
    first.write_bytes(CONTENT)
    assert models.local_files(second) == [first, second]
    executable = tmp_path / "llama-server.exe"
    executable.touch()
    config = {"file": str(first), "server": str(executable), "context": 8192}
    entry = {"id": "offline", "name": "Offline", "models": ["demo"], "llama": config,
             "kind": "openai", "base_url": "http://127.0.0.1/v1"}
    settings = {"ai_provider": "deepseek", "ai_api_key": "sk-fake", "ai_custom_providers": [entry]}
    assert select_provider(settings, "custom:offline", "stale")
    service = AIService(service_config(settings))
    assert service.provider.local and service.model == "demo"
    assert service.configuration_problem() is None and not service.api_key
    assert "sk-fake" not in str(service.config)

    def local(req, saved, alias, timeout, stopped):
        assert not req.has_header("Authorization")
        assert saved == config and alias == "demo" and not stopped()
        return io.BytesIO(b'{"choices":[{"message":{"content":"OK"}}]}')

    monkeypatch.setattr(runtime, "open", local)
    assert service.test_connection()[0]
    assert select_provider(settings, "deepseek")
    assert settings["ai_api_key"] == "sk-fake"
    draft = Connections(settings)
    draft.remove_provider(draft.find("custom:offline"))
    assert first.exists() and second.exists() and not draft.custom
