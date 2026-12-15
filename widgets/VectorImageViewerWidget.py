"""Viewer for SVG pictures. Zoom stays sharp because the file is drawn as vectors."""
from __future__ import annotations
from ui.designer import designer_form

from pathlib import Path

from design.icons import set_line_icon
from PyQt6 import QtCore, QtSvgWidgets, QtWidgets

from widgets.media_view import ZoomGraphicsView

VECTOR_EXTENSIONS = {".svg", ".svgz"}


def _svg_item(path: str) -> QtSvgWidgets.QGraphicsSvgItem:
    item = QtSvgWidgets.QGraphicsSvgItem(path)
    renderer = item.renderer()
    if renderer is None or not renderer.isValid() or item.boundingRect().isEmpty():
        raise ValueError("Файл SVG пуст или повреждён.")
    return item


@designer_form
class VectorImageViewerWidget(QtWidgets.QWidget):
    def __init__(self, file_path, parent=None):
        super().__init__(parent)
        self.file_path = str(Path(file_path).resolve())
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        toolbar = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel(Path(self.file_path).name)
        title.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        title.setObjectName("markdownTitle")
        title.setToolTip(self.file_path)
        title.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        toolbar.addWidget(title, 1)
        self.view = ZoomGraphicsView(self)
        self.view.zoom_changed.connect(self._show_zoom)
        for icon, tip, callback in (
            ("minus", "Уменьшить", lambda: self.view.change_zoom(1 / 1.15)),
            ("add", "Увеличить", lambda: self.view.change_zoom(1.15)),
            ("fit-page", "Вписать в окно", self.view.fit_view),
            ("rotate", "Повернуть на 90°", self.view.rotate_right),
        ):
            button = QtWidgets.QToolButton()
            set_line_icon(button, icon)
            button.setToolTip(tip)
            button.setAccessibleName(tip)
            button.clicked.connect(callback)
            toolbar.addWidget(button)
        actual = QtWidgets.QToolButton()
        actual.setText("100%")
        actual.setToolTip("Исходный размер")
        actual.clicked.connect(self.view.actual_size)
        toolbar.addWidget(actual)
        layout.addLayout(toolbar)
        layout.addWidget(self.view, 1)
        self.status = QtWidgets.QLabel()
        self.status.setObjectName("documentStatus")
        layout.addWidget(self.status)
        self._open()

    def _open(self):
        try:
            item = _svg_item(self.file_path)
        except (OSError, ValueError) as exc:
            self.status.setText(f"Не удалось открыть вектор: {exc}")
            return
        box = item.boundingRect()
        self.view.show_item(item)
        self._head = f"{box.width():.0f}×{box.height():.0f} · SVG"
        self._show_zoom(self.view.zoom_percent())

    def _show_zoom(self, percent: int):
        hint = "колёсико — масштаб без потери чёткости · перетаскивание — сдвиг"
        self.status.setText(f"{getattr(self, '_head', 'SVG')} · {percent}% · {hint}")
