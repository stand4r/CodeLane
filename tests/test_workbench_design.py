import json

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from design.themes import LEGACY_GRAPHITE, THEMES
from utils.settings_manager import SettingsManager


def test_existing_graphite_settings_keep_custom_colors(tmp_path):
    path = tmp_path / "settings.json"
    saved = dict(LEGACY_GRAPHITE, theme="graphite", text_primary="#FAF9F8")
    path.write_text(json.dumps(saved), encoding="utf-8")
    manager = SettingsManager(path)
    assert manager.get_setting("text_primary") == "#FAF9F8"
    assert manager.get_setting("accent_color") == THEMES["graphite"]["accent_color"]
    assert json.loads(path.read_text(encoding="utf-8")) == saved


def test_launcher_navigation_from_input(qtbot, tmp_path):
    from widgets.CommandPalette import CommandPalette
    from widgets.QuickOpenDialog import QuickOpenDialog

    files = [tmp_path / "one.py", tmp_path / "two.py"]
    for path in files:
        path.touch()
    commands = CommandPalette([("One", "one"), ("Two", "two")])
    quick = QuickOpenDialog(None, files)
    for dialog, signal, expected in (
        (commands, commands.command_triggered, "two"),
        (quick, quick.file_selected, str(files[1].resolve())),
    ):
        qtbot.addWidget(dialog)
        dialog.show()
        query = dialog.launcher.query
        query.setText("missing")
        assert dialog.launcher.empty.isVisible()
        query.clear()
        QTest.keyClick(query, Qt.Key.Key_Down)
        assert dialog.list.currentRow() == 1
        with qtbot.waitSignal(signal) as result:
            QTest.keyClick(query, Qt.Key.Key_Return)
        assert result.args == [expected]


def test_project_dialog_hides_unused_command_row(qtbot):
    from widgets.ProjectDialog import NewProjectDialog

    dialog = NewProjectDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    edit = dialog.custom_command_edit
    label = dialog.form_layout.labelForField(edit)
    assert not label.isVisible() and not edit.isVisible()
    dialog.command_combo.setCurrentIndex(dialog.command_combo.count() - 1)
    assert label.isVisible() and edit.isVisible()
    dialog.command_combo.setCurrentIndex(0)
    assert not label.isVisible() and not edit.isVisible()


def test_project_center_reflows_without_losing_metrics(qtbot):
    from widgets.ProjectCenter import ProjectCenter

    center = ProjectCenter()
    qtbot.addWidget(center)
    center.show()
    for width, columns in ((1020, 4), (620, 2), (1020, 4)):
        center.resize(width, 720)
        grid = center.analysis_grid
        assert grid.count() == 4
        for index, cell in enumerate(center.analysis_cells):
            assert grid.itemAtPosition(*divmod(index, columns)).layout() is cell
        assert center._stacked_cards == (columns == 2)

    from PyQt6.QtWidgets import QLabel
    for _ in range(5):
        center.task_list.addWidget(QLabel("Task"))
    center._relayout_cards(False)
    assert center.card_grid.itemAtPosition(2, 0).widget() is center._card_task
    assert center.card_grid.itemAtPosition(2, 1).widget() is center._card_tools
    center.analysis_snapshot = lambda: {"files": 12}
    center._refresh_analysis_summary()
    assert not center.analysis_section.isHidden()
    center.analysis_snapshot = None
    center._refresh_analysis_summary()
    assert center.analysis_section.isHidden()


def test_top_bar_keeps_agent_and_title_separate(qtbot, monkeypatch):
    from PyQt6.QtWidgets import QLabel, QWidget
    from app import ui_scale
    from app.top_bar import WorkbenchTopBar

    window = QWidget()
    qtbot.addWidget(window)
    window.action_quick_open = lambda: None
    window.show_ai_agent = lambda: None
    splits = []
    window.split_editor = lambda: splits.append(True)
    monkeypatch.setattr(WorkbenchTopBar, "_definitions", lambda self: {})
    bar = WorkbenchTopBar(window)
    title = bar.findChild(QLabel, "appTitle")
    bar.resize(1100, bar.height())
    window.resize(1100, 160)
    window.show()
    bar.set_agent_enabled(True)
    assert bar.agent_button.isHidden()
    bar.split_button.click()
    assert splits == [True]
    assert bar.split_button.x() < bar.minimize_button.x()
    for scale in (75, 90, 100, 125, 200):
        monkeypatch.setattr(ui_scale, "_current", scale)
        bar.on_ui_scale_changed(scale)
        for project in ("", "Very long project name " * 12):
            bar.set_agent_busy(False)
            bar.set_project(project)
            bar.set_agent_busy(True)
            qtbot.waitUntil(lambda: title.geometry().right() < bar.agent_button.x())
            assert bar.agent_button.isVisible()
            assert bar.menu_group.layout().indexOf(bar.agent_button) >= 0
            assert bar.menu_group.geometry().right() < bar.search_pill.x()
            assert bar.search_pill.geometry().right() < bar.window_controls.x()
            assert bar.chrome.geometry().bottom() < bar.menu_strip.y()
            assert bar.menu_strip.geometry().bottom() < bar.height()
            if project:
                assert bar.project_chip.geometry().right() < bar.agent_button.x()
                assert bar.project_chip.toolTip() == project.strip()

    bar.set_agent_busy(False)
    assert bar.agent_button.isHidden()


def test_monogram_resources_are_in_sync(tmp_path):
    from pathlib import Path
    from PyQt6.QtGui import QImage, QImageReader
    from tools.export_app_icons import export

    source = Path(__file__).resolve().parents[1] / "src"
    export(tmp_path)
    for icon in tmp_path.glob("*.png"):
        actual = QImage(str(source / icon.name))
        assert not actual.isNull()
        assert actual == QImage(str(icon)), icon.name
    reader = QImageReader(str(source / "Kvelyra.ico"))
    assert reader.imageCount() == 7
    for index, size in enumerate((16, 24, 32, 48, 64, 128, 256)):
        assert reader.jumpToImage(index)
        image = reader.read()
        assert image.width() == image.height() == size
