"""Large editor content is inserted without starving the Qt event loop."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore

from widgets.QCodeEditor import ModernCodeEditor


def test_large_editor_load_is_incremental_and_cannot_save_partial_text(qtbot, tmp_path):
    editor = ModernCodeEditor(language="txt", settings={})
    qtbot.addWidget(editor)
    path = tmp_path / "large.txt"
    content = "line of text\n" * 45_000
    editor.load_large_file(content, str(path), snapshot=b"snapshot", text_format=None)

    assert editor._large_load_active
    assert not editor.save_file()
    assert "загрузки" in editor.last_save_error
    ticks = []
    QtCore.QTimer.singleShot(0, lambda: ticks.append(True))
    qtbot.waitUntil(lambda: bool(ticks), timeout=500)
    qtbot.waitUntil(lambda: not editor._large_load_active, timeout=10000)
    assert editor.get_code() == content
    assert not editor.editor.document().isModified()
    assert not editor.editor.isReadOnly()
