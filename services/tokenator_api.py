"""Tokenator key status, as documented on the partner dashboard.

OpenAI route: ``https://api.tokenator.top/v1`` and ``GET /v1/tokens``.
Anthropic route: ``https://api.tokenator.top/anthropic`` and
``GET /anthropic/v1/tokens``. The version segment is already in those paths,
so it must not be added a second time.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

__all__ = ["balance_url", "fetch_balance", "format_balance"]


def balance_url(base_url: str) -> str:
    """Balance endpoint for an OpenAI or Anthropic Tokenator base URL."""
    base = str(base_url or "").strip().rstrip("/")
    base = base.replace("/v1/v1", "/v1")
    if base.endswith("/anthropic/v1"):
        return base + "/tokens"
    if base.endswith("/anthropic"):
        return base + "/v1/tokens"
    if base.endswith("/v1"):
        return base + "/tokens"
    return base + "/v1/tokens"


def format_balance(payload: dict) -> str:
    """One short line: remaining quota and free-model leftovers."""
    if not isinstance(payload, dict):
        raise ValueError("Ответ баланса Tokenator не является объектом JSON.")
    remaining = payload.get("remaining")
    limit = payload.get("limit")
    used = payload.get("used")
    if remaining is None or limit is None:
        raise ValueError("В ответе Tokenator нет полей remaining и limit.")
    text = f"Осталось {remaining} из {limit} токенов, израсходовано {used}."
    free = payload.get("free_models") or []
    bits = []
    if isinstance(free, list):
        for item in free[:4]:
            if not isinstance(item, dict) or not item.get("model"):
                continue
            bits.append(
                f"{item.get('model')}: {item.get('tokens_remaining')} "
                f"до {item.get('resets_at')}"
            )
    if bits:
        text += " Бесплатные модели: " + "; ".join(bits) + "."
    return text


def fetch_balance(base_url: str, api_key: str, *, verify: bool = True,
                  ca_bundle: str = "", timeout: float = 15) -> str:
    """GET the key balance. Raises ValueError with a Russian explanation."""
    key = str(api_key or "").strip()
    if not key:
        raise ValueError("Вставьте ключ Tokenator, он начинается с «sk-tkn-».")
    url = balance_url(base_url)
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    request = urllib.request.Request(url, headers=headers, method="GET")
    context = None
    if url.lower().startswith("https://"):
        from utils.tls import TLSProblem, build_ssl_context
        try:
            context = build_ssl_context(verify, ca_bundle)
        except TLSProblem as exc:
            raise ValueError(str(exc)) from None
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            payload = json.loads(response.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise ValueError("Tokenator отклонил ключ (401). Проверьте, что скопирован ключ «sk-tkn-…».") from None
        if exc.code == 402:
            raise ValueError("Квота ключа Tokenator исчерпана (402).") from None
        raise ValueError(f"Tokenator ответил HTTP {exc.code}.") from None
    except Exception as exc:
        raise ValueError(f"Не удалось прочитать баланс ключа: {exc}") from None
    return format_balance(payload)
