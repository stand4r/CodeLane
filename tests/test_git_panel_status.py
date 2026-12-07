"""Git-панель: подписи строк строятся по настоящим колонкам ``git status``.

Регрессия: ``_run`` возвращал ``stdout.strip()``, из-за чего у первой строки
пропадал ведущий пробел (« M file») и путь сдвигался на символ — в списке
появлялся ``ervices/agent_tools.py``. Второй случай — панель не перечитывала
состояние при повторном показе, поэтому уже закоммиченные файлы оставались
с подписью «Не отслеживается».
"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtWidgets  # noqa: E402

_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _pump(ms: int):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        _APP.processEvents()
        time.sleep(0.005)


def _rows(panel):
    return [panel.files.item(row).text() for row in range(panel.files.count())]


def test_porcelain_rows_keep_paths_and_labels():
    from widgets.GitPanel import GitPanel

    panel = GitPanel()
    try:
        panel._apply_state({
            "is_dir": True,
            "branch_ok": True,
            "branch": "main",
            "status_ok": True,
            "status": " M app/main.py\n?? notes.txt\nA  new.py\nUU conflict.py\nR  old.py -> new_name.py",
        })
        assert _rows(panel) == [
            "Изменён    app/main.py",
            "Не отслеживается    notes.txt",
            "Добавлен    new.py",
            "Конфликт    conflict.py",
            "Переименован    new_name.py",
        ], _rows(panel)
    finally:
        panel.deleteLater()


def test_tracked_change_is_never_reported_as_untracked():
    """« M file» — рабочая копия изменена, файл отслеживается."""
    from widgets.GitPanel import GitPanel

    panel = GitPanel()
    try:
        panel._apply_state({
            "is_dir": True,
            "branch_ok": True,
            "branch": "main",
            "status_ok": True,
            "status": " M services/agent_tools.py",
        })
        assert _rows(panel) == ["Изменён    services/agent_tools.py"], _rows(panel)
    finally:
        panel.deleteLater()


def test_git_run_preserves_leading_status_space(tmp_path):
    git = shutil.which("git")
    if not git:
        return
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run([git, "-C", str(repo), "init", "-q"], check=True)
    subprocess.run([git, "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
    subprocess.run([git, "-C", str(repo), "config", "user.name", "Test"], check=True)
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run([git, "-C", str(repo), "add", "-A"], check=True)
    subprocess.run([git, "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")

    from widgets.GitPanel import GitPanel

    panel = GitPanel()
    panel.root_path = str(repo)
    try:
        ok, out = panel._run(["status", "--porcelain"])
        assert ok, out
        assert out == " M app.py", repr(out)
    finally:
        panel.deleteLater()


def test_panel_rereads_git_every_time_it_is_shown():
    from widgets.GitPanel import GitPanel

    class _Panel(GitPanel):
        def __init__(self):
            super().__init__()
            self.refreshes = 0

        def refresh(self):
            self.refreshes += 1

    panel = _Panel()
    try:
        panel.root_path = str(ROOT)
        panel.show()
        _pump(200)
        assert panel.refreshes == 1, panel.refreshes
        panel.hide()
        panel.show()
        _pump(200)
        assert panel.refreshes == 2, "состояние Git перечитывается при каждом показе"
    finally:
        panel.hide()
        panel.deleteLater()


def test_window_activation_refreshes_a_visible_panel():
    from PyQt6 import QtCore

    from widgets.GitPanel import GitPanel

    class _Panel(GitPanel):
        def __init__(self, parent=None):
            super().__init__(parent)
            self.refreshes = 0

        def refresh(self):
            self.refreshes += 1

    window = QtWidgets.QWidget()
    panel = _Panel(window)
    try:
        panel.set_root(str(ROOT))
        assert panel._watched_window is window, "панель слушает активацию окна"
        window.show()
        panel.show()
        _pump(200)
        before = panel.refreshes
        panel.eventFilter(window, QtCore.QEvent(QtCore.QEvent.Type.WindowActivate))
        assert panel.refreshes == before + 1, panel.refreshes
    finally:
        panel.deleteLater()
        window.deleteLater()
