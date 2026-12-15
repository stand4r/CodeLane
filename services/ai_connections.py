"""Provider selection and named API keys shared by settings, profiles and chats."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from urllib.parse import urlsplit

from services.ai_providers import ModelSpec, get_provider, provider_choices


def clean_key(value):
    value = str(value or "").strip().strip("\"'")
    if value.lower().startswith("bearer "):
        value = value[7:].strip()
    return value


def endpoint(value):
    return str(value or "").strip().rstrip("/")


def url_problem(value):
    url = endpoint(value)
    try:
        parts = urlsplit(url)
        port = parts.port
        if (parts.scheme not in ("http", "https") or not parts.hostname or port == 0
                or "\\" in url or any(c.isspace() for c in url)):
            raise ValueError
    except ValueError:
        return "Укажите базовый URL, например https://host/v1"
    if parts.username is not None or parts.query or parts.fragment:
        return "Уберите из URL логин, пароль, параметры и фрагмент."
    if url.endswith(("/chat/completions", "/messages", "/models")):
        return "Укажите базовый URL без /chat/completions, /messages или /models."
    return ""


def is_local(url):
    try:
        return urlsplit(url).hostname in ("localhost", "127.0.0.1", "::1", "0.0.0.0")
    except ValueError:
        return False


def _mapping(value):
    return value if isinstance(value, dict) else {}


class Connections:
    """An isolated draft. Only values() is passed back to the settings store."""

    def __init__(self, settings):
        entries = settings.get("ai_custom_providers")
        self.custom = [deepcopy(item) for item in entries
                       if isinstance(item, dict) and item.get("id")] if isinstance(entries, list) else []
        self.options = deepcopy(_mapping(settings.get("ai_provider_options")))
        self.keys = {}
        # Older builds wrote the same secret in up to three places. Import
        # inline keys first, so the per-account map takes precedence.
        for item in self.custom:
            secret = clean_key(item.pop("api_key", ""))
            if secret:
                self.keys["custom:" + str(item["id"])] = secret
        for key, secret in _mapping(settings.get("ai_provider_keys")).items():
            spec = self.find(key)
            if spec:
                self.set_key(spec.credential_key, secret)
        self.names = dict(_mapping(settings.get("ai_key_names")))
        self.extra = {group: [{"name": str(item["name"]), "key": clean_key(item["key"])}
                              for item in items if isinstance(item, dict)
                              and item.get("name") and clean_key(item.get("key"))]
                      for group, items in _mapping(settings.get("ai_extra_keys")).items()
                      if isinstance(items, list) and self.find(group)}
        current = self.find(settings.get("ai_provider", "deepseek"))
        if current:
            group = current.credential_key
            flat = clean_key(settings.get("ai_api_key"))
            if group not in self.keys and flat and flat not in self.keys.values():
                self.set_key(group, flat)
            self.remember(current, settings.get("ai_base_url", self.url(current)),
                          settings.get("ai_model") or self.model(current))
        self.active = current or get_provider("deepseek")

    def find(self, key):
        spec = get_provider(key, self.custom)
        return spec if spec.key.casefold() == str(key).strip().casefold() else None

    def remember(self, spec, url, model):
        if spec.llama is not None:
            url, model = spec.base_url, spec.default_model
        self.options[spec.key] = {"base_url": endpoint(url), "model": str(model or "").strip()}

    def url(self, spec):
        return endpoint(_mapping(self.options.get(spec.key)).get("base_url", spec.base_url))

    def model(self, spec):
        return str(_mapping(self.options.get(spec.key)).get("model") or spec.default_model)

    def available(self):
        for spec in provider_choices(self.custom):
            model = self.model(spec)
            models = spec.models
            if model and all(m.id != model for m in models):
                models = [ModelSpec(model, model), *models]
            url = self.url(spec)
            yield replace(spec, models=models, base_url=url, local=is_local(url))

    def set_key(self, group, secret):
        secret = clean_key(secret)
        if secret:
            self.keys[group] = secret
        else:
            self.keys.pop(group, None)

    def name(self, group):
        return self.names.get(group) or "Основной"

    def add_key(self, group, name, secret):
        name = name.strip()
        secret = clean_key(secret)
        others = self.extra.setdefault(group, [])
        if not name or not secret or any(ch.isspace() for ch in secret):
            raise ValueError("Укажите имя и ключ без пробелов.")
        if self.keys.get(group):
            others = [*others, {"name": self.name(group), "key": self.keys[group]}]
        if any(row["name"].casefold() == name.casefold() for row in others):
            raise ValueError("Ключ с таким именем уже есть.")
        if any(row["key"] == secret for row in others):
            raise ValueError("Такой ключ уже добавлен.")
        self.extra[group] = others
        self.names[group] = name
        self.set_key(group, secret)

    def use_key(self, group, index):
        others = self.extra[group]
        item = others.pop(index)
        if self.keys.get(group):
            others.insert(index, {"name": self.name(group), "key": self.keys[group]})
        self.names[group] = item["name"]
        self.set_key(group, item["key"])

    def remove_key(self, group):
        self.keys.pop(group, None)
        self.names.pop(group, None)
        if self.extra.get(group):
            self.use_key(group, 0)

    def remove_provider(self, spec):
        if not spec.key.startswith("custom:"):
            raise ValueError("Встроенный провайдер")
        self.custom[:] = [item for item in self.custom if f"custom:{item['id']}" != spec.key]
        self.options.pop(spec.key, None)
        for store in (self.names, self.keys, self.extra):
            store.pop(spec.credential_key, None)
        self.active = get_provider("deepseek")

    def values(self):
        spec = self.active
        return deepcopy({
            "ai_provider": spec.key, "ai_model": self.model(spec),
            "ai_base_url": self.url(spec), "ai_api_key": self.keys.get(spec.credential_key, ""),
            "ai_provider_keys": self.keys, "ai_custom_providers": self.custom,
            "ai_provider_options": self.options, "ai_key_names": self.names,
            "ai_extra_keys": {k: v for k, v in self.extra.items() if v},
        })


def select_provider(settings, provider, model=None):
    """Change the full connection together. A removed provider is never substituted."""
    draft = Connections(settings)
    spec = draft.find(provider)
    if not spec:
        return False
    draft.active = spec
    draft.remember(spec, draft.url(spec), model or draft.model(spec))
    settings.update(draft.values(), ai_active_profile="")
    return True


def profile_connection(settings, profile):
    draft = Connections(settings)
    spec = draft.find(profile.get("provider") or draft.active.key)
    saved_url = draft.url(spec) if spec else ""
    url = endpoint(profile.get("base_url") or saved_url)
    secret = clean_key(profile.get("api_key"))
    if spec and saved_url and url == saved_url and not secret:
        secret = draft.keys.get(spec.credential_key, "")
    return {
        "ai_provider": spec.key if spec else "custom", "ai_base_url": url,
        "ai_model": str(profile.get("model") or (draft.model(spec) if spec else "")),
        "ai_api_key": secret,
        "ai_protocol": profile.get("protocol") or (spec.kind if spec else "openai"),
    }


def service_config(settings):
    """Limit request workers to the selected provider and its active credential."""
    private = {"ai_provider_keys", "ai_extra_keys", "ai_key_names", "ai_provider_options",
               "ai_custom_providers", "ai_profiles", "ai_mcp_servers"}
    config = {k: v for k, v in settings.items() if k.startswith("ai_") and k not in private}
    provider = str(settings.get("ai_provider", ""))
    if provider.startswith("custom:"):
        config["ai_custom_providers"] = [
            {k: v for k, v in item.items() if k != "api_key"}
            for item in settings.get("ai_custom_providers") or []
            if isinstance(item, dict) and "custom:" + str(item.get("id")) == provider
        ]
    return config
