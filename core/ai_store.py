"""AI agent keys and chat transcripts, stored beside the installed program."""
from __future__ import annotations

import base64
import hashlib
import os
import tempfile
import json
import sys
from pathlib import Path

def program_dir() -> Path:
    """Folder that contains the installed program, not the user profile."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def agent_file() -> Path:
    """API keys, providers and the rest of the agent configuration."""
    return program_dir() / "config" / "ai_agent.json"


def chat_file(project_root: str | None) -> Path:
    """Conversation store for one project, inside the program folder.

    An older transcript in the project directory is copied across once.
    """
    folder = program_dir() / "config" / "ai_chats"
    if not project_root:
        target = folder / "_default.json"
        legacy = ()
    else:
        root = Path(project_root)
        try:
            identity = str(root.resolve())
        except OSError:
            identity = str(root)
        digest = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:16]
        stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in root.name)[:40]
        target = folder / f"{stem or 'project'}-{digest}.json"
        from core.project_state import LEGACY_PROJECT_FOLDERS, PROJECT_FOLDER

        legacy = tuple(
            root / folder / "ai_chat.json"
            for folder in (PROJECT_FOLDER,) + LEGACY_PROJECT_FOLDERS
        )
    if target.is_file():
        return target
    for previous in legacy:
        if not previous.is_file():
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(previous.read_bytes())
        except OSError:
            return previous
        break
    return target


def agent_payload(settings: dict) -> dict:
    """Only the agent fields. Theme and editor options stay in the main file."""
    if not isinstance(settings, dict):
        return {}
    return {key: value for key, value in settings.items() if str(key).startswith("ai_")}


_VAULT = "ai_protected_dpapi_v1"


def _dpapi(data: bytes, *, decrypt: bool) -> bytes:
    """DPAPI current-user protection. Never fall back to plaintext on error."""
    if sys.platform != "win32":
        raise OSError("Эти подключения защищены учётной записью Windows.")
    import ctypes as ct
    from ctypes import wintypes

    class Blob(ct.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ct.c_void_p)]

    crypt = ct.WinDLL("crypt32", use_last_error=True)
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    operation.argtypes = [ct.POINTER(Blob), ct.c_void_p, ct.c_void_p, ct.c_void_p,
                          ct.c_void_p, wintypes.DWORD, ct.POINTER(Blob)]
    operation.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ct.c_void_p]
    kernel.LocalFree.restype = ct.c_void_p
    buffer = ct.create_string_buffer(data)
    source = Blob(len(data), ct.addressof(buffer))
    output = Blob()
    if not operation(ct.byref(source), None, None, None, None, 1, ct.byref(output)):
        raise ct.WinError(ct.get_last_error())
    try:
        return ct.string_at(output.pbData, output.cbData)
    finally:
        kernel.LocalFree(output.pbData)


def _without_agent(settings):
    return {k: v for k, v in settings.items() if not str(k).startswith("ai_")}


def _encode(settings):
    # Seal credentials together with their recipients, including profile URLs.
    ai = agent_payload(settings)
    if sys.platform != "win32" or not any(ai.get(k) for k in (
            "ai_api_key", "ai_provider_keys", "ai_extra_keys", "ai_custom_providers",
            "ai_profiles", "ai_mcp_servers")):
        return settings
    data = json.dumps(ai, ensure_ascii=False).encode("utf-8")
    sealed = base64.b64encode(_dpapi(data, decrypt=False)).decode("ascii")
    return {**_without_agent(settings), _VAULT: sealed}


def read_settings_file(target: Path) -> dict:
    loaded = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("Некорректный файл настроек")
    if _VAULT in loaded:
        sealed = loaded[_VAULT]
        if not isinstance(sealed, str) or not sealed:
            raise ValueError("Некорректное хранилище подключений")
        plain = _dpapi(base64.b64decode(sealed, validate=True), decrypt=True)
        ai = json.loads(plain.decode("utf-8"))
        if not isinstance(ai, dict) or not agent_payload(ai):
            raise ValueError("Повреждены данные подключений")
        loaded = {**_without_agent(loaded), **agent_payload(ai)}
    return loaded


def read_agent_file(path: Path | None = None) -> dict | None:
    target = path or agent_file()
    if not target.is_file():
        return None
    return agent_payload(read_settings_file(target))


def _replace_bytes(target: Path, data: bytes):
    """Replace only a fully written file. Temporary files use mode 0600 on POSIX."""
    if target.is_dir():
        raise IsADirectoryError(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=target.parent, prefix=".kvelyra-", delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def write_settings_file(target: Path, settings: dict, *, agent_path: Path | None = None):
    payload = _without_agent(settings) if agent_path is not None else _encode(settings)
    data = json.dumps(payload, indent=4, ensure_ascii=False).encode("utf-8")
    if agent_path is None:
        _replace_bytes(target, data)
        return

    # A failed second write must not commit a cancelled key rotation. When
    # only the model or account changes, leave the editor file untouched.
    if target == agent_path:
        raise ValueError("Для настроек ИИ нужен отдельный файл.")
    update_editor = not target.exists() or target.read_bytes() != data
    previous = agent_path.read_bytes() if update_editor and agent_path.is_file() else None
    if not write_agent_file(settings, agent_path):
        raise OSError("Не удалось записать настройки ИИ.")
    if update_editor:
        try:
            _replace_bytes(target, data)
        except OSError:
            if previous is None:
                agent_path.unlink(missing_ok=True)
            else:
                _replace_bytes(agent_path, previous)
            raise


def write_agent_file(settings: dict, path: Path | None = None) -> bool:
    try:
        write_settings_file(path or agent_file(), agent_payload(settings))
        return True
    except (OSError, ValueError, TypeError):
        return False
