"""Git operations must leave the Qt event loop free to repaint loaders."""

import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore

from services.background import run_async
from services.github_service import GitHubService
from widgets.GitPanel import GitHubReposDialog


def test_git_job_runs_off_gui_thread(qtbot):
    gate = threading.Event()
    started = threading.Event()
    results = []

    def operation():
        started.set()
        assert gate.wait(2)
        return "done"

    run_async(operation, on_done=results.append)
    try:
        assert started.wait(1)
        ticks = []
        QtCore.QTimer.singleShot(0, lambda: ticks.append(True))
        qtbot.waitUntil(lambda: bool(ticks), timeout=500)
        assert not results
    finally:
        gate.set()
    qtbot.waitUntil(lambda: bool(results), timeout=500)
    assert results == ["done"]


def test_repository_dialog_loads_without_freezing(qtbot, monkeypatch):
    gate = threading.Event()
    started = threading.Event()

    class Service:
        def list_user_repos(self):
            started.set()
            assert gate.wait(2)
            return True, [], ""

    monkeypatch.setattr(GitHubService, "get_instance", lambda: Service())
    dialog = GitHubReposDialog()
    qtbot.addWidget(dialog)
    try:
        assert started.wait(1)
        ticks = []
        QtCore.QTimer.singleShot(0, lambda: ticks.append(True))
        qtbot.waitUntil(lambda: bool(ticks), timeout=500)
        assert dialog._git_job_busy
    finally:
        gate.set()
    qtbot.waitUntil(lambda: not dialog._git_job_busy, timeout=1000)
    assert dialog.repos == []


def test_commit_identity_comes_from_the_token_profile(tmp_path, monkeypatch):
    service = GitHubService(tmp_path)
    service._save_auth({
        "token": "token",
        "login": "octo",
        "name": "Octo Cat",
        "email": "",
        "id": 42,
    })
    monkeypatch.setattr(service, "_primary_email", lambda: "")
    assert service.commit_identity() == ("Octo Cat", "42+octo@users.noreply.github.com")
    assert service.author_env()["GIT_AUTHOR_EMAIL"] == "42+octo@users.noreply.github.com"
