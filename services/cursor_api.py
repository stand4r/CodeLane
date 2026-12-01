"""One Cursor API turn: text plus up to five photos.

The Cloud Agents API is not a chat-completions endpoint. A turn creates a
no-repo agent, then reads the run stream for assistant text, thinking, and
tool progress. Photos travel in ``prompt.images`` next to ``prompt.text``.
"""
from __future__ import annotations

import json
import urllib.request


class CursorAPIError(Exception):
    """The Cursor API answered, but the turn cannot be shown as a chat reply."""


def prompt_body(text: str, images, model: str) -> dict:
    """Request body for creating an agent or sending a follow-up."""
    prompt = {"text": text or ""}
    if images:
        prompt["images"] = list(images)
    body = {"prompt": prompt}
    if model:
        body["model"] = {"id": model}
    return body


def iter_sse(lines):
    """Yield ``(event_name, payload)`` from an SSE byte or text stream."""
    event = "message"
    data = []

    def flush():
        nonlocal event, data
        if not data:
            event = "message"
            return None
        raw = "\n".join(data)
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {"text": raw}
        item = (event or "message", parsed if isinstance(parsed, dict) else {"text": str(parsed)})
        event = "message"
        data = []
        return item

    for raw_line in lines:
        line = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, bytes) else str(raw_line)
        line = line.rstrip("\r\n")
        if line == "":
            item = flush()
            if item is not None:
                yield item
            continue
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event = line[6:].strip() or "message"
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    item = flush()
    if item is not None:
        yield item


def run_turn(service, text: str, images=None, *, on_text=None, on_reasoning=None,
             on_tool=None, should_stop=None) -> str:
    """Send text and photos, then return the assistant's reply."""
    created = service._post_json("/v1/agents", prompt_body(text, images, service.model))
    agent = (created.get("agent") or {}).get("id") or (created.get("run") or {}).get("agentId")
    run = (created.get("run") or {}).get("id") or (created.get("agent") or {}).get("latestRunId")
    if not agent or not run:
        raise CursorAPIError("Cursor API не вернул идентификатор запуска.")

    answer = []
    final = ""
    request = urllib.request.Request(
        service._endpoint(f"/v1/agents/{agent}/runs/{run}/stream"),
        headers={**service._headers(), "Accept": "text/event-stream"},
        method="GET",
    )
    try:
        with service._open(request) as response:
            for name, payload in iter_sse(response):
                if should_stop and should_stop():
                    _cancel(service, agent, run)
                    service.last_stop_reason = "stopped"
                    return "".join(answer).strip()
                if name == "assistant":
                    piece = str(payload.get("text") or "")
                    if piece:
                        answer.append(piece)
                        if on_text:
                            on_text(piece)
                elif name == "thinking":
                    piece = str(payload.get("text") or "")
                    if piece and on_reasoning:
                        on_reasoning(piece)
                elif name == "tool_call" and payload.get("status") == "running" and on_tool:
                    args = payload.get("args")
                    on_tool(str(payload.get("name") or "tool"), args if isinstance(args, dict) else {})
                elif name == "result":
                    final = str(payload.get("text") or "")
                    status = str(payload.get("status") or "")
                    if status in ("ERROR", "CANCELLED", "EXPIRED") and not final:
                        raise CursorAPIError(
                            str(payload.get("message") or f"Cursor завершил запрос со статусом {status}."))
                elif name == "error":
                    raise CursorAPIError(str(payload.get("message") or "Ошибка Cursor API."))
                elif name == "done":
                    break
    except CursorAPIError:
        raise
    service.last_stop_reason = "stop"
    return (final or "".join(answer)).strip()


def _cancel(service, agent: str, run: str) -> None:
    try:
        service._post_json(f"/v1/agents/{agent}/runs/{run}/cancel", {})
    except Exception:
        return
