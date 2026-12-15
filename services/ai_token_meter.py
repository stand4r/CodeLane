"""Per-answer token previews. All mutations happen on the request worker."""
from __future__ import annotations

from time import monotonic
from services.ai_budget import input_tokens, request_size


def count(value):
    return value if type(value) is int and value >= 0 else None


def breakdown(usage):
    """Resolve provider aliases without adding cache or reasoning a second time."""
    prompt = input_tokens(usage)
    output = count(usage.get("completion_tokens"))
    if output is None:
        output = count(usage.get("output_tokens"))
    total = count(usage.get("total_tokens"))
    if total is None and prompt is not None and output is not None:
        total = prompt + output
    cached = count(usage.get("cache_read_input_tokens"))
    if cached is None:
        cached = count(usage.get("prompt_cache_hit_tokens"))
    reasoning = count(usage.get("reasoning_tokens"))
    for key in ("prompt_tokens_details", "input_tokens_details"):
        if cached is None and isinstance(usage.get(key), dict):
            cached = count(usage[key].get("cached_tokens"))
    for key in ("completion_tokens_details", "output_tokens_details"):
        if reasoning is None and isinstance(usage.get(key), dict):
            reasoning = count(usage[key].get("reasoning_tokens"))
    uncached = count(usage.get("uncached_input_tokens"))
    if uncached is None and prompt is not None and cached is not None:
        uncached = max(0, prompt - cached)
    return dict(input=prompt, output=output, total=total, cached=cached,
                uncached=uncached, reasoning=reasoning)


def _estimate(size):
    # A coarse byte estimate is independent of how the provider splits SSE chunks.
    return (size + 3) // 4


def estimate_draft(text):
    text = text.strip()
    return _estimate(len(text.encode("utf-8", errors="replace")))


class TokenMeter:
    """A preview includes completed model calls plus the active stream exactly once."""

    def __init__(self, notify, clock=monotonic):
        self.notify = notify
        self.clock = clock
        self.started = clock()
        self._last_update = float("-inf")
        self.calls = 0
        self._done = {}
        self._estimated = False
        self._seconds = 0.0
        self._reset()

    def _reset(self):
        self._active = False
        self._prompt = self._bytes = self._reported_bytes = self._thoughts = 0
        self._usage = {}
        self._first = self._last = None

    def begin(self, payload):
        self._reset()
        self.calls += 1
        self._active = True
        # request_size treats an attachment as a fixed allowance instead of
        # counting a multi-megabyte base64 string as text.
        self._prompt = _estimate(request_size(payload, limit=4_000_000)) if payload else 0
        self.publish(force=True)

    def text(self, piece, thinking=False):
        if not isinstance(piece, str) or not piece:
            return
        if not self._active:  # Cursor and providers without the HTTP stream hook
            self._active = True
            self.calls += 1
        now = self.clock()
        first = self._first is None
        if first:
            self._first = now
        self._last = now
        size = len(piece.encode("utf-8", errors="replace"))
        self._bytes += size
        if thinking:
            self._thoughts += size
        self.publish(force=first)

    def event(self, event):
        # Text and reasoning are observed through the worker callbacks. Streamed
        # tool arguments and provider usage are not part of those callbacks.
        usage = event.get("usage")
        if event.get("type") == "message_start":
            usage = (event.get("message") or {}).get("usage", usage)
        if isinstance(usage, dict) and usage:
            self._usage.update(usage)
            if usage.get("completion_tokens") is not None or usage.get("output_tokens") is not None:
                self._reported_bytes = self._bytes
            self.publish()
        if event.get("type") == "content_block_delta":
            self.text((event.get("delta") or {}).get("partial_json"))
        choices = event.get("choices")
        if choices:
            for tool in (choices[0].get("delta") or {}).get("tool_calls") or ():
                self.text((tool.get("function") or {}).get("arguments"))

    def _current(self, final=False):
        row = breakdown(self._usage)
        if final and row["total"] is not None:
            return row, False
        missing = row["input"] is None or row["output"] is None
        if row["input"] is None:
            row["input"] = self._prompt or None
        pending = self._bytes - self._reported_bytes
        if pending or row["output"] is None:
            row["output"] = (row["output"] or 0) + _estimate(pending)
        if row["reasoning"] is None and self._thoughts:
            row["reasoning"] = _estimate(self._thoughts)
        if row["total"] is None or pending:
            row["total"] = (row["input"] or 0) + (row["output"] or 0)
        return row, missing or bool(pending)

    def _duration(self):
        return self._last - self._first if self._first is not None else 0

    def _plus(self, row):
        result = self._done.copy()
        for key, value in row.items():
            if value is not None:
                result[key] = result.get(key, 0) + value
        return result

    def finish(self, usage):
        if not self._active:
            return
        if usage:
            self._usage.update(usage)
        row, estimated = self._current(final=True)
        self._estimated |= estimated
        self._done = self._plus(row)
        self._seconds += self._duration()
        self._reset()
        self.publish(force=True)

    def delegated(self, usage):
        if usage:
            self.calls += 1
            self._done = self._plus(breakdown(usage))
            self.publish(force=True)

    def snapshot(self):
        row, estimated = self._current() if self._active else ({}, False)
        values = self._plus(row)
        seconds = self._seconds + self._duration()
        values.update(calls=self.calls, estimated=estimated or self._estimated,
                      elapsed_ms=round(1000 * (self.clock() - self.started)),
                      generation_ms=round(1000 * seconds))
        return values

    def publish(self, force=False):
        now = self.clock()
        if force or now - self._last_update >= .20:
            self._last_update = now
            self.notify(self.snapshot())
