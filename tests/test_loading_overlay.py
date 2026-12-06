"""Loading indicators should not flash for work that finishes immediately."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtWidgets

from widgets.LoadingSpinner import LoadingOverlay
from widgets.SearchPanel import SearchPanel


def test_overlay_delays_show_and_cancels_pending_show(qtbot):
    parent = QtWidgets.QWidget()
    parent.resize(400, 300)
    qtbot.addWidget(parent)
    parent.show()
    overlay = LoadingOverlay(parent)

    overlay.start("Загрузка", delay_ms=80)
    assert not overlay.isVisible()
    overlay.stop()
    qtbot.wait(110)
    assert not overlay.isVisible()
    assert not overlay.spinner._timer.isActive()

    overlay.start("Загрузка", delay_ms=20)
    qtbot.waitUntil(overlay.isVisible, timeout=500)
    assert overlay.spinner._timer.isActive()
    overlay.stop()
    assert not overlay.isVisible()
    assert not overlay.spinner._timer.isActive()


def test_search_spinner_does_not_flash_for_fast_work(qtbot):
    panel = SearchPanel()
    qtbot.addWidget(panel)
    panel._start_loading()
    panel._stop_loading()
    qtbot.wait(180)
    assert not panel.search_spinner.isVisible()
    assert not panel.search_spinner._timer.isActive()
