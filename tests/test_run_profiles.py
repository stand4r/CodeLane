"""Профили запуска и отладки: .codelane/run.json, F5 и pre-launch шаги."""
import json
import sys
from pathlib import Path

import pytest

from core.run_profiles import (
    FILE_PLACEHOLDER,
    PYTHON_PLACEHOLDER,
    WORKSPACE_PLACEHOLDER,
    RunProfile,
    RunProfileError,
    RunProfiles,
    default_profiles,
    ensure_run_file,
    expand,
    load_profiles,
    pre_launch_failure,
    record_last_used,
    run_file_path,
    save_profiles,
)


@pytest.fixture()
def project(tmp_path):
    root = tmp_path / "demo"
    root.mkdir()
    (root / ".codelane").mkdir()
    (root / "main.py").write_text("print('hi')\n", encoding="utf-8")
    return root


def _write(root, payload):
    path = run_file_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def test_load_profiles_reads_command_args_env_cwd_and_pre_launch(project):
    _write(
        project,
        {
            "version": 1,
            "last": "Тесты",
            "profiles": [
                {
                    "name": "Запуск",
                    "command": f"{PYTHON_PLACEHOLDER} main.py",
                    "args": ["--port", "8000"],
                    "env": {"APP_MODE": "dev"},
                    "cwd": WORKSPACE_PLACEHOLDER,
                    "pre_launch": [f"{PYTHON_PLACEHOLDER} -m pytest -q"],
                    "debug_command": f"{PYTHON_PLACEHOLDER} -m pdb main.py",
                },
                {"name": "Тесты", "command": f"{PYTHON_PLACEHOLDER} -m pytest"},
            ],
        },
    )

    profiles = load_profiles(project)

    assert profiles.names() == ("Запуск", "Тесты")
    assert profiles.last == "Тесты"
    launch = profiles.by_name("Запуск")
    assert launch.args == ("--port", "8000")
    assert launch.env == {"APP_MODE": "dev"}
    assert launch.cwd == WORKSPACE_PLACEHOLDER
    assert launch.pre_launch == (f"{PYTHON_PLACEHOLDER} -m pytest -q",)

    line = launch.command_line(project, current_file=str(project / "main.py"))
    assert "main.py" in line
    assert "--port 8000" in line
    assert launch.working_directory(project) == project
    assert launch.environment(project) == {"APP_MODE": "dev"}
    assert launch.pre_launch_commands(project)[0].endswith("-m pytest -q")

    debug_line = launch.command_line(project, debug=True)
    assert "-m pdb" in debug_line


def test_active_prefers_last_used_and_survives_save(project):
    profiles = RunProfiles(
        profiles=(RunProfile(name="A", command="a"), RunProfile(name="B", command="b")),
        last="B",
    )
    save_profiles(project, profiles)

    assert load_profiles(project).active().name == "B"
    assert record_last_used(project, "A").last == "A"
    assert load_profiles(project).active().name == "A"
    # Неизвестное имя не меняет сохранённое значение.
    assert record_last_used(project, "нет такого").last == "A"
    # Явное имя из тулбара важнее последнего использованного.
    assert load_profiles(project).active("B").name == "B"


def test_missing_file_and_broken_json_do_not_crash(project):
    assert load_profiles(project).profiles == ()

    path = run_file_path(project)
    path.write_text("{ это не json", encoding="utf-8")
    with pytest.raises(RunProfileError):
        load_profiles(project)


def test_ensure_run_file_creates_template_with_entry_point(project):
    path = ensure_run_file(project, entry_point="main.py")
    data = json.loads(path.read_text(encoding="utf-8"))

    assert data["last"].startswith("Запуск")
    commands = [item["command"] for item in data["profiles"]]
    assert f"{PYTHON_PLACEHOLDER} main.py" in commands
    # Повторный вызов не перезаписывает существующий файл.
    first = path.read_text(encoding="utf-8")
    ensure_run_file(project, entry_point="app.py")
    assert path.read_text(encoding="utf-8") == first


def test_placeholder_expansion_uses_project_root_and_python(project):
    text = expand(f"{PYTHON_PLACEHOLDER} -c {WORKSPACE_PLACEHOLDER}", project)
    assert str(project) in text
    assert text.startswith(sys.executable) or "python" in text.lower()

    file_text = expand(FILE_PLACEHOLDER, project, current_file=str(project / "main.py"))
    assert file_text.endswith("main.py")


def test_profile_without_command_reports_error():
    profile = RunProfile(name="Пустой")
    assert profile.is_runnable is False
    with pytest.raises(RunProfileError):
        profile.command_line(Path("."))


def test_pre_launch_failure_message_keeps_tail():
    profile = RunProfile(name="Сборка", command="echo hi")
    message = pre_launch_failure(profile, "pytest -q", 2, "line1\nline2\nboom")
    assert "Сборка" in message and "pytest -q" in message and "boom" in message


def test_default_profiles_offer_run_and_debug_variants(project):
    profiles = default_profiles(project)
    assert profiles.last == "Запуск активного файла"
    assert profiles.names() == ("Запуск активного файла", "Отладка активного файла")
    assert profiles.active().command == f"{PYTHON_PLACEHOLDER} {FILE_PLACEHOLDER}"
