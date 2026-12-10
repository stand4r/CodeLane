"""F5 запускает профиль из .kvelyra/run.json: выбор, env, pre-launch, отладка."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.main_window import ModernMainWindow
from core.run_profiles import run_file_path

# Редактор профилей — настоящий виджет, ему нужен QApplication (как в других
# тестовых модулях проекта). conftest уже выставил QT_QPA_PLATFORM до импорта.
from PyQt6 import QtWidgets  # noqa: E402

_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class _FakeDialog:
    """Подмена модального диалога: запоминает текст вместо показа."""

    messages = []

    def __init__(self, message="", *args, **kwargs):
        _FakeDialog.messages.append(str(message))

    def exec(self):
        return 0


@pytest.fixture(autouse=True)
def silent_dialogs(monkeypatch):
    _FakeDialog.messages = []
    monkeypatch.setattr("app.main_window.CustomDialog", _FakeDialog)
    return _FakeDialog


def _make_project(tmp_path, profiles, last=""):
    root = tmp_path / "ws"
    (root / ".kvelyra").mkdir(parents=True)
    (root / "main.py").write_text("print('hi')\n", encoding="utf-8")
    run_file_path(root).write_text(
        json.dumps({"version": 1, "last": last, "profiles": profiles}, ensure_ascii=False),
        encoding="utf-8",
    )
    return root


class _RunWindow(SimpleNamespace):
    """Заглушка окна: недостающие методы берём у настоящего ModernMainWindow."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        value = getattr(ModernMainWindow, name)
        if callable(value):
            return value.__get__(self, type(self))
        return value


def _owner(root, selected=""):
    launched = []
    announcements = []
    calls = {}
    owner = _RunWindow(
        current_project=SimpleNamespace(root_path=str(root)),
        top_bar=SimpleNamespace(run_profile_selector=SimpleNamespace(current_profile=lambda: selected)),
        workbench=SimpleNamespace(announce=announcements.append),
        console_widget=None,
        terminal_visible=True,
        launched=launched,
        announcements=announcements,
        calls=calls,
        run_in_terminal_command=lambda command, working_dir=None, env=None: launched.append(
            (command, working_dir, dict(env or {}))
        ),
        action_run_file=lambda: calls.setdefault("run_file", True),
        action_debug_file=lambda: calls.setdefault("debug_file", True),
        _current_editor_path=lambda: str(root / "main.py"),
    )
    return owner


def test_selected_profile_command_goes_to_terminal_with_workspace_dir(tmp_path):
    root = _make_project(
        tmp_path,
        [
            {"name": "Приложение", "command": "${python} main.py", "cwd": "${workspaceFolder}"},
            {"name": "Тесты", "command": "${python} -m pytest", "cwd": "${workspaceFolder}"},
        ],
    )
    owner = _owner(root, selected="Тесты")

    assert ModernMainWindow.action_run_profile(owner) is True

    assert len(owner.launched) == 1
    command, working_dir, env = owner.launched[0]
    assert "-m pytest" in command
    assert Path(working_dir) == root
    assert env == {}
    # Последний использованный профиль запоминается в run.json.
    assert json.loads(run_file_path(root).read_text(encoding="utf-8"))["last"] == "Тесты"
    assert "run_file" not in owner.calls


def test_profile_env_and_args_and_pre_launch_run_before_command(tmp_path):
    marker = tmp_path / "ws" / "prepared.txt"
    root = _make_project(
        tmp_path,
        [
            {
                "name": "Подготовка",
                "command": "${python} main.py",
                "args": ["--port", "8000"],
                "env": {"APP_MODE": "dev", "WS": "${workspaceFolder}"},
                "cwd": "${workspaceFolder}",
                "pre_launch": [
                    f'"{sys.executable}" -c "open(r\'{marker}\', \'w\', encoding=\'utf-8\').close()"'
                ],
            }
        ],
    )
    owner = _owner(root)

    assert ModernMainWindow.action_run_profile(owner) is True

    assert marker.exists(), "pre-launch шаг должен выполниться до команды"
    command, working_dir, env = owner.launched[0]
    assert "--port 8000" in command
    assert env == {"APP_MODE": "dev", "WS": str(root)}


def test_failed_pre_launch_step_blocks_launch(tmp_path, silent_dialogs):
    root = _make_project(
        tmp_path,
        [
            {
                "name": "Сломанная сборка",
                "command": "${python} main.py",
                "pre_launch": [f'"{sys.executable}" -c "raise SystemExit(3)"'],
            }
        ],
    )
    owner = _owner(root)

    assert ModernMainWindow.run_profile(owner, ModernMainWindow.active_run_profile(owner)) is False

    assert owner.launched == []
    assert any("кодом 3" in message for message in silent_dialogs.messages)


def test_debug_uses_debug_command_when_selected(tmp_path):
    root = _make_project(
        tmp_path,
        [
            {
                "name": "Отладка",
                "command": "${python} main.py",
                "debug_command": "${python} -m pdb main.py",
            }
        ],
    )
    owner = _owner(root)

    assert ModernMainWindow.action_run_profile(owner, debug=True) is True
    command, _working_dir, _env = owner.launched[0]
    assert "-m pdb" in command


def test_f5_falls_back_to_current_file_without_profiles(tmp_path):
    root = tmp_path / "plain"
    root.mkdir()
    owner = _owner(root)

    assert ModernMainWindow.action_run_from_f5(owner) is True

    assert owner.calls.get("run_file") is True
    assert owner.launched == []


def test_f5_prefers_profile_over_current_file(tmp_path):
    root = _make_project(tmp_path, [{"name": "Приложение", "command": "${python} main.py"}])
    owner = _owner(root)

    assert ModernMainWindow.action_run_from_f5(owner) is True

    assert "run_file" not in owner.calls
    assert "main.py" in owner.launched[0][0]


def test_shift_f5_debug_profile_and_fallback(tmp_path):
    root = _make_project(
        tmp_path,
        [{"name": "Отладка", "command": "${python} main.py", "debug_command": "${python} -m pdb main.py"}],
    )
    owner = _owner(root)
    assert ModernMainWindow.action_debug_from_shortcut(owner) is True
    assert "-m pdb" in owner.launched[0][0]

    plain = tmp_path / "plain"
    plain.mkdir()
    fallback = _owner(plain)
    assert ModernMainWindow.action_debug_from_shortcut(fallback) is True
    assert fallback.calls.get("debug_file") is True


def test_edit_action_creates_run_json_and_opens_editor_tab(tmp_path):
    root = tmp_path / "plain"
    root.mkdir()
    (root / "main.py").write_text("print(1)\n", encoding="utf-8")
    opened = []
    tabs = []
    tab_group = SimpleNamespace(
        addTab=lambda widget, title: (tabs.append((widget, title)), len(tabs) - 1)[1],
        setCurrentIndex=lambda index: None,
        widget=lambda index: tabs[index][0] if 0 <= index < len(tabs) else None,
        count=lambda: len(tabs),
    )
    owner = _owner(root)
    owner.file_manager = SimpleNamespace(open_file=lambda path: opened.append(path))
    owner.active_tab_widget = tab_group
    owner._find_special_tab = lambda kind: None
    owner._set_active_group = lambda group: None
    owner._sync_special_activity = lambda: None
    owner.editor_groups = lambda: [tab_group]
    owner.current_project = SimpleNamespace(root_path=str(root), name="plain")

    path = ModernMainWindow.action_edit_run_profiles(owner)

    assert path is not None and path.exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert any(item["name"].startswith("Запуск") for item in data["profiles"])
    assert tabs and tabs[0][0].property("pyscribeSpecial") == "projectRunProfiles"
    assert not opened
