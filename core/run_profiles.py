"""Профили запуска и отладки проекта: хранилище ``.kvelyra/run.json``.

Формат файла::

    {
      "version": 1,
      "last": "Запуск main.py",
      "profiles": [
        {
          "name": "Запуск main.py",
          "command": "${python} main.py",
          "args": ["--verbose"],
          "env": {"APP_MODE": "dev"},
          "cwd": "${workspaceFolder}",
          "pre_launch": ["${python} -m pytest -q"],
          "debug_command": "${python} -m pdb main.py"
        }
      ]
    }

Подстановки в строках: ``${workspaceFolder}`` — корень проекта,
``${python}`` — интерпретатор Python проекта, ``${file}`` — активный файл.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from core.project_state import PROJECT_FOLDER, find_project_file

RUN_DIR_NAME = PROJECT_FOLDER
RUN_FILE_NAME = "run.json"
RUN_FILE_VERSION = 1

WORKSPACE_PLACEHOLDER = "${workspaceFolder}"
PYTHON_PLACEHOLDER = "${python}"
FILE_PLACEHOLDER = "${file}"

_PLACEHOLDERS = (WORKSPACE_PLACEHOLDER, PYTHON_PLACEHOLDER, FILE_PLACEHOLDER)


class RunProfileError(ValueError):
    """Ошибка конфигурации профиля запуска."""


def run_file_path(root) -> Path:
    """Путь к файлу профилей запуска для проекта ``root``."""
    return Path(str(root)) / RUN_DIR_NAME / RUN_FILE_NAME


def python_interpreter() -> str:
    """Интерпретатор Python для подстановки ``${python}``."""
    try:
        from utils.toolchain_detector import python_interpreter as detect

        return str(detect())
    except Exception:
        return sys.executable


def _as_text(value) -> str:
    return "" if value is None else str(value)


def _as_str_tuple(value) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value if str(item).strip())
    raise RunProfileError(f"Ожидался список строк, получено: {type(value).__name__}")


def _as_env(value) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise RunProfileError(f"Переменные окружения должны быть объектом, получено: {type(value).__name__}")
    return {str(key): _as_text(item) for key, item in value.items() if str(key).strip()}


@dataclass(frozen=True)
class RunProfile:
    """Одна конфигурация запуска проекта."""

    name: str
    command: str = ""
    args: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    cwd: str = ""
    pre_launch: tuple[str, ...] = ()
    debug_command: str = ""

    @property
    def is_runnable(self) -> bool:
        """Есть ли команда для запуска (в обычном или отладочном режиме)."""
        return bool(self.command.strip() or self.debug_command.strip())

    def raw_command(self, *, debug: bool = False) -> str:
        """Команда профиля без подстановок."""
        if debug and self.debug_command.strip():
            return self.debug_command.strip()
        return self.command.strip()

    def command_line(self, root, *, debug: bool = False, current_file: str = "") -> str:
        """Полная командная строка с аргументами и подстановками."""
        command = self.raw_command(debug=debug)
        if not command:
            raise RunProfileError(f"Профиль «{self.name}» не содержит команды запуска.")
        parts = [expand(command, root, current_file=current_file)]
        parts.extend(expand(arg, root, current_file=current_file) for arg in self.args)
        return " ".join(part for part in parts if part).strip()

    def working_directory(self, root) -> Path:
        """Рабочая папка профиля (по умолчанию корень проекта)."""
        root_path = Path(str(root))
        raw = expand(self.cwd.strip(), root)
        if not raw:
            return root_path
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = root_path / candidate
        return candidate

    def environment(self, root, *, current_file: str = "") -> dict[str, str]:
        """Переменные окружения профиля с подстановками."""
        return {
            key: expand(value, root, current_file=current_file)
            for key, value in self.env.items()
        }

    def pre_launch_commands(self, root, *, current_file: str = "") -> tuple[str, ...]:
        """pre-launch шаги профиля с подстановками."""
        return tuple(
            expand(step, root, current_file=current_file)
            for step in self.pre_launch
            if step.strip()
        )

    def to_dict(self) -> dict:
        data: dict = {"name": self.name, "command": self.command}
        if self.args:
            data["args"] = list(self.args)
        if self.env:
            data["env"] = dict(self.env)
        if self.cwd:
            data["cwd"] = self.cwd
        if self.pre_launch:
            data["pre_launch"] = list(self.pre_launch)
        if self.debug_command:
            data["debug_command"] = self.debug_command
        return data

    @classmethod
    def from_dict(cls, data) -> "RunProfile":
        if not isinstance(data, dict):
            raise RunProfileError("Профиль должен быть объектом JSON.")
        name = _as_text(data.get("name")).strip()
        if not name:
            raise RunProfileError("У профиля запуска отсутствует имя (поле «name»).")
        return cls(
            name=name,
            command=_as_text(data.get("command")),
            args=_as_str_tuple(data.get("args")),
            env=_as_env(data.get("env")),
            cwd=_as_text(data.get("cwd")),
            pre_launch=_as_str_tuple(data.get("pre_launch")),
            debug_command=_as_text(data.get("debug_command")),
        )


@dataclass
class RunProfiles:
    """Набор профилей проекта и имя последнего использованного."""

    profiles: tuple[RunProfile, ...] = ()
    last: str = ""

    def names(self) -> tuple[str, ...]:
        return tuple(profile.name for profile in self.profiles)

    def by_name(self, name: str):
        for profile in self.profiles:
            if profile.name == name:
                return profile
        return None

    def active(self, name: str = ""):
        """Профиль по имени, иначе последний использованный, иначе первый."""
        if name:
            found = self.by_name(name)
            if found is not None:
                return found
        if self.last:
            found = self.by_name(self.last)
            if found is not None:
                return found
        return self.profiles[0] if self.profiles else None

    def to_dict(self) -> dict:
        return {
            "version": RUN_FILE_VERSION,
            "last": self.last,
            "profiles": [profile.to_dict() for profile in self.profiles],
        }

    @classmethod
    def from_dict(cls, data) -> "RunProfiles":
        if not isinstance(data, dict):
            raise RunProfileError("Корень run.json должен быть объектом JSON.")
        raw_profiles = data.get("profiles") or []
        if not isinstance(raw_profiles, list):
            raise RunProfileError("Поле «profiles» должно быть списком.")
        return cls(
            profiles=tuple(RunProfile.from_dict(item) for item in raw_profiles),
            last=_as_text(data.get("last")).strip(),
        )


def expand(value: str, root, *, current_file: str = "") -> str:
    """Подставить ``${workspaceFolder}``, ``${python}`` и ``${file}`` в строку."""
    text = _as_text(value)
    if not text:
        return ""
    replacements = {
        WORKSPACE_PLACEHOLDER: str(Path(str(root))) if root else "",
        PYTHON_PLACEHOLDER: python_interpreter(),
        FILE_PLACEHOLDER: _as_text(current_file),
    }
    for placeholder in _PLACEHOLDERS:
        if placeholder in text:
            text = text.replace(placeholder, replacements[placeholder])
    return text


def load_profiles(root) -> RunProfiles:
    """Прочитать профили проекта; при отсутствии файла вернуть пустой набор."""
    path = find_project_file(root, RUN_FILE_NAME) or run_file_path(root)
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return RunProfiles()
    if not raw.strip():
        return RunProfiles()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RunProfileError(f"{path.name}: некорректный JSON ({exc.msg}, строка {exc.lineno})") from exc
    return RunProfiles.from_dict(data)


def save_profiles(root, profiles: RunProfiles) -> Path:
    """Сохранить профили проекта, вернув путь к файлу."""
    path = run_file_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(profiles.to_dict(), ensure_ascii=False, indent=2) + "\n"
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(payload, encoding="utf-8")
    os.replace(temporary, path)
    return path


def record_last_used(root, name: str) -> RunProfiles:
    """Запомнить последний использованный профиль в run.json."""
    profiles = load_profiles(root)
    if not name or profiles.by_name(name) is None:
        return profiles
    updated = RunProfiles(profiles=profiles.profiles, last=name)
    try:
        save_profiles(root, updated)
    except OSError:
        return profiles
    return updated


def default_profiles(root) -> RunProfiles:
    """Профили по умолчанию для проекта: запуск и отладка активного файла."""
    root_path = Path(str(root))
    template = RunProfiles(
        profiles=(
            RunProfile(
                name="Запуск активного файла",
                command=f"{PYTHON_PLACEHOLDER} {FILE_PLACEHOLDER}",
                cwd=WORKSPACE_PLACEHOLDER,
            ),
            RunProfile(
                name="Отладка активного файла",
                command=f"{PYTHON_PLACEHOLDER} -m pdb {FILE_PLACEHOLDER}",
                cwd=WORKSPACE_PLACEHOLDER,
            ),
        ),
        last="Запуск активного файла",
    )
    if not root_path.exists():
        raise RunProfileError(f"Корень проекта не найден: {root_path}")
    return template


def ensure_run_file(root, *, entry_point: str = "") -> Path:
    """Создать ``.kvelyra/run.json`` с шаблоном, если файла ещё нет."""
    path = run_file_path(root)
    if path.is_file():
        return path
    if find_project_file(root, RUN_FILE_NAME) is not None:
        return save_profiles(root, load_profiles(root))
    profiles = default_profiles(root)
    if entry_point:
        profiles = RunProfiles(
            profiles=(
                RunProfile(
                    name=f"Запуск {entry_point}",
                    command=f"{PYTHON_PLACEHOLDER} {entry_point}",
                    cwd=WORKSPACE_PLACEHOLDER,
                ),
                *profiles.profiles,
            ),
            last=f"Запуск {entry_point}",
        )
    return save_profiles(root, profiles)


def pre_launch_failure(profile: RunProfile, step: str, returncode: int, output: str) -> str:
    """Текст сообщения об ошибке pre-launch шага."""
    tail = (output or "").strip().splitlines()[-8:]
    details = "\n".join(tail)
    message = f"Шаг перед запуском профиля «{profile.name}» завершился с кодом {returncode}:\n{step}"
    return f"{message}\n\n{details}".strip() if details else message
