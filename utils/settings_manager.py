import os
from pathlib import Path
from typing import Any, Dict

from design.themes import LEGACY_GRAPHITE, PREVIOUS_GRAPHITE, THEMES

BUILTIN_EXTENSIONS = {
    "todo": ("To Do", "Список задач проекта и личные задачи."),
    "ai": ("ИИ-агент", "Чат с моделью и действия в редакторе."),
    "git": ("Git", "Управление версиями и репозиториями."),
    "intelligence": ("Анализ проекта", "Структура, зависимости и граф проекта."),
    "task_manager": ("Диспетчер задач", "Процессы проекта, CPU и память."),
}

DEFAULT_SETTINGS = {
    **{f"extension_{key}": True for key in BUILTIN_EXTENSIONS},
    "theme": "graphite",
    **THEMES["graphite"],
    "editor_font": "Consolas" if os.name == "nt" else "DejaVu Sans Mono",
    "editor_font_size": 12,
    "terminal_font_size": 12,
    # Empty = auto: the best installed interface face is picked at startup
    # (see app/styling.py: resolve_ui_font).
    "ui_font": "",
    "ui_font_size": 13,
    # Global workbench scale in percent (accessibility / low vision support).
    "ui_scale_percent": 100,
    "animation_speed": "medium",
    # AI assistant (OpenAI-compatible chat completions API).
    "ai_enabled": True,
    "ai_provider": "deepseek",
    "ai_base_url": "https://api.deepseek.com",
    "ai_model": "deepseek-flash",
    "ai_api_key": "",
    "ai_profiles": [],
    "ai_custom_providers": [],
    "ai_active_profile": "",
    # Verify HTTPS certificates. Turning this off is unsafe; a corporate
    # proxy/antivirus certificate is better pointed at with ai_tls_ca_bundle.
    "ai_tls_verify": True,
    # Optional PEM/DER file with a root CA added to the system trust store.
    "ai_tls_ca_bundle": "",
    # Per-provider keys: {"deepseek": "sk-...", "gemini": "AIza..."}.
    "ai_provider_keys": {},
    "ai_provider_options": {},
    "ai_extra_keys": {},
    "ai_key_names": {},
    "ai_temperature": 3,
    # 0 = no local output budget (the provider's own maximum applies).
    "ai_max_tokens": 0,
    # How hard the model should think: auto | none | low | medium | high.
    "ai_reasoning_effort": "auto",
    "ai_system_prompt": "",
    # What the agent attaches: project | file | none (default: no context).
    "ai_context_scope": "none",
    # Project tools for the agent: file edits, terminal, launching apps.
    "ai_allow_file_edits": True,
    "ai_access_mode": "full",
    "ai_allow_commands": True,
    # Delete scratch files the agent created during a request when it finishes.
    "ai_cleanup_temp_files": True,
    # Agent behaviour: solve (full answers) | teach (Socratic tutor).
    "ai_mode": "solve",
    # Tutor strictness: soft | normal | strict.
    "ai_teach_strictness": "normal",
    # Show the model's reasoning ("размышления") while it is working.
    "ai_show_reasoning": True,
    # JSON list of MCP servers (see services/mcp_client.py).
    "ai_mcp_servers": "",
    "ai_mcp_enabled": True,
    # Updates from GitHub releases (services/updater.py).
    "update_auto_check": True,
    "update_last_check": "",
    "update_skipped_version": "",
    "sidebar_width": 280,
    "bottom_panel_height": 240,
    "terminal_panel_height": 240,
    "tab_height": 36,
    "show_line_numbers": True,
    "syntax_highlighting": True,
    "word_wrap": False,
    "auto_completion": True,
    "completion_parentheses": True,
    "completion_signatures": True,
    "auto_save_interval": 30,
    "format_on_save": False,
    "restore_session": False,
    "show_welcome": True,
    "terminal_highlighting": True,
    "toolchains": {},
    "run_arguments": "",
    "run_working_directory": "",
    "run_save_before_launch": True,
    "run_use_terminal": True,
    "run_confirm_unsafe": True,
    "analysis_enabled": True,
    "analysis_on_open": True,
    "analysis_on_save": True,
    "analysis_delay_ms": 350,
    "analysis_max_file_mb": 32,
    "recent_projects_limit": 10,
    "project_restore_last": True,
    "project_open_readme": True,
    "project_deduplicate_recent": True,
    "floating_terminal": True,
    "reuse_settings_tab": True,
    "reuse_welcome_tab": True,
    "focus_new_tabs": True,
    "remember_window_geometry": True,
}


class SettingsManager:
    def __init__(self, config_path: str, agent_path: str | None = None):
        self.config_path = Path(config_path)
        self.agent_path = Path(agent_path) if agent_path else None
        self.settings = {}
        self.load_settings()
    
    def load_settings(self):
        """Загрузить настройки из файла"""
        from core.ai_store import read_settings_file
        self.storage_error = ""
        self._storage_locked = False
        loaded = {}
        if self.config_path.is_file():
            try:
                loaded = read_settings_file(self.config_path)
                self.settings = dict(DEFAULT_SETTINGS)
                if isinstance(loaded, dict):
                    name = loaded.get("theme", "graphite")
                    if isinstance(name, str) and name in THEMES:
                        self.settings.update(THEMES[name])
                    if name == "graphite":
                        loaded = {key: value for key, value in loaded.items()
                                  if key not in LEGACY_GRAPHITE or value not in (LEGACY_GRAPHITE[key], PREVIOUS_GRAPHITE[key])}
                    self.settings.update(loaded)
            except (OSError, ValueError, TypeError):
                self._storage_locked = True
                self.storage_error = "Не удалось прочитать настройки. Файл сохранён без изменений."
                self.settings = dict(DEFAULT_SETTINGS)
        else:
            self.settings = dict(DEFAULT_SETTINGS)
        # Agent keys and providers live next to the program. That file wins
        # over a copy left in the user profile from an older install.
        if self.agent_path is not None:
            from core.ai_store import read_agent_file
            try:
                stored = read_agent_file(self.agent_path)
            except (OSError, ValueError, TypeError):
                self._storage_locked = True
                self.storage_error = "Хранилище ИИ недоступно. Проверьте файл и учётную запись Windows."
                stored = {}
            if stored is not None:
                # An old profile can contain a stale copy of a deleted key.
                self.settings = {k: v for k, v in self.settings.items() if not str(k).startswith("ai_")}
                self.settings.update({k: v for k, v in DEFAULT_SETTINGS.items() if k.startswith("ai_")})
                self.settings.update(stored)
                loaded = stored
        # The selected key is also exposed to legacy callers of AIService.
        from services.ai_connections import Connections
        if "ai_provider" in loaded:
            for field in ("ai_base_url", "ai_model"):
                if field not in loaded:
                    self.settings.pop(field, None)
        self.settings.update(Connections(self.settings).values())

    def save_settings(self):
        """Persist AI data only once and never overwrite an unreadable vault."""
        from core.ai_store import write_settings_file
        if self._storage_locked:
            return False
        self.storage_error = ""
        try:
            write_settings_file(self.config_path, self.settings, agent_path=self.agent_path)
            return True
        except (OSError, ValueError, TypeError):
            self.storage_error = "Не удалось сохранить настройки."
            return False

    def get_setting(self, key: str, default: Any = None) -> Any:
        """Получить значение настройки"""
        return self.settings.get(key, default)

    def get(self, key: str, default: Any = None) -> Any:
        """Совместимость с dict.get()"""
        return self.get_setting(key, default)

    def __getitem__(self, key: str) -> Any:
        return self.settings[key]

    def __setitem__(self, key: str, value: Any):
        self.settings[key] = value

    def __contains__(self, key: str) -> bool:
        return key in self.settings

    def keys(self):
        return self.settings.keys()

    def values(self):
        return self.settings.values()

    def items(self):
        return self.settings.items()
    
    def set_setting(self, key: str, value: Any) -> bool:
        """Установить значение настройки"""
        self.settings[key] = value
        return self.save_settings()
    
    def get_all_settings(self) -> Dict[str, Any]:
        """Получить все настройки"""
        return self.settings.copy()
    
    def reset_to_default(self, default_settings: object) -> bool:
        """Сбросить настройки к значениям по умолчанию.

        Only real data is copied: iterating ``dir()`` also picked up bound
        methods (``to_dict``/``from_dict``), which made the later ``json.dump``
        fail and the reset silently do nothing.
        """
        values: Dict[str, Any] = {}
        if isinstance(default_settings, dict):
            values = dict(default_settings)
        else:
            if hasattr(default_settings, "__dict__"):
                values = {k: v for k, v in vars(default_settings).items()
                          if not k.startswith('_') and not callable(v)}
            if not values:
                # Dataclass or plain object: fall back to the known defaults.
                values = dict(DEFAULT_SETTINGS)
        for key, value in values.items():
            if callable(value):
                continue
            self.settings[key] = value
        return self.save_settings()

# Глобальный экземпляр менеджера настроек
_settings_manager = None

def init_settings_manager(config_path: str, agent_path: str | None = None):
    global _settings_manager
    _settings_manager = SettingsManager(config_path, agent_path=agent_path)

def get_settings_manager() -> SettingsManager:
    global _settings_manager
    if _settings_manager is None:
        raise RuntimeError("Settings manager not initialized")
    return _settings_manager
