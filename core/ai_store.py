"""AI agent keys and chat transcripts, stored beside the installed program."""
from __future__ import annotations

import hashlib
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


def read_agent_file(path: Path | None = None) -> dict | None:
    target = path or agent_file()
    if not target.is_file():
        return None
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(loaded, dict):
        return None
    return agent_payload(loaded)


def write_agent_file(settings: dict, path: Path | None = None) -> bool:
    target = path or agent_file()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(agent_payload(settings), indent=4, ensure_ascii=False),
            encoding="utf-8",
        )
        return True
    except OSError:
        return False
