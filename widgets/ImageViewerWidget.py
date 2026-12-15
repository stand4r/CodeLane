"""Viewer for common raster images: fit, 100%, wheel zoom, drag to pan."""
from __future__ import annotations
from ui.designer import designer_form

from pathlib import Path

from design.icons import set_line_icon
from PyQt6 import QtCore, QtGui, QtWidgets

from services.background import run_async
from services.image_reader import load_image_file
from widgets.media_view import ZoomGraphicsView

IMAGE_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".ico", ".tif", ".tiff",
}

DECODE_PIXEL_LIMIT = 24_000_000


def _decode_raster(path: str, data: bytes, *, max_pixels: int | None = None):
    buffer = QtCore.QBuffer()
    buffer.setData(data)
    if not buffer.open(QtCore.QIODevice.OpenModeFlag.ReadOnly):
        raise ValueError("Не удалось прочитать буфер изображения.")
    reader = QtGui.QImageReader(buffer)
    reader.setAutoTransform(True)
    if not reader.canRead():
        raise ValueError(reader.errorString() or "Не удалось декодировать изображение.")
    natural = reader.size()
    fmt = (reader.format().data().decode("ascii").upper()
           if reader.format() else Path(path).suffix.lstrip(".").upper())
    limit = max_pixels or DECODE_PIXEL_LIMIT
    if natural.isValid() and natural.width() * natural.height() > limit:
        scale = (limit / (natural.width() * natural.height())) ** 0.5
        reader.setScaledSize(QtCore.QSize(
            max(1, round(natural.width() * scale)),
            max(1, round(natural.height() * scale)),
        ))
    image = reader.read()
    if image.isNull():
        raise ValueError(reader.errorString() or "Декодирование вернуло пустое изображение.")
    if not natural.isValid():
        natural = image.size()
    return image, natural, fmt


def _read_picture(path):
    payload = load_image_file(path)
    data = payload.pop("data")
    image, natural, fmt = _decode_raster(payload["path"], data)
    gif = data if fmt == "GIF" and natural.width() * natural.height() <= DECODE_PIXEL_LIMIT else None
    return payload, image, natural, fmt, gif


@designer_form
class ImageViewerWidget(QtWidgets.QWidget):
    def __init__(self, file_path, parent=None):
        super().__init__(parent)
        self.file_path = str(Path(file_path).resolve())
        self._busy = False
        self._meta = {}
        self._movie = None
        self._movie_device = None
        self._status_head = ""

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
        self.movie_button = QtWidgets.QToolButton()
        self.movie_button.clicked.connect(self._toggle_movie)
        self.movie_button.hide()
        toolbar.addWidget(self.movie_button)
        for icon, tip, callback in (
            ("reload", "Перечитать файл", self.reload),
            ("minus", "Уменьшить", lambda: self.view.change_zoom(1 / 1.15)),
            ("add", "Увеличить", lambda: self.view.change_zoom(1.15)),
            ("fit-page", "Вписать в окно", self.view.fit_view),
            ("rotate", "Повернуть на 90°", self.view.rotate_right),
            ("copy", "Копировать", self._copy_image),
        ):
            button = QtWidgets.QToolButton()
            set_line_icon(button, icon)
            button.setToolTip(tip)
            button.setAccessibleName(tip)
            button.clicked.connect(callback)
            toolbar.addWidget(button)
        actual = QtWidgets.QToolButton()
        actual.setText("100%")
        actual.setToolTip("Реальный размер")
        actual.setAccessibleName("Реальный размер")
        actual.clicked.connect(self.view.actual_size)
        toolbar.addWidget(actual)
        layout.addLayout(toolbar)
        layout.addWidget(self.view, 1)
        self.status = QtWidgets.QLabel("Открываем изображение…")
        self.status.setObjectName("documentStatus")
        self.status.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        self.status.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.reload()

    def reload(self):
        if self._busy:
            return
        self._busy = True
        self._stop_movie()
        self.status.setText("Чтение файла…")
        path = self.file_path
        run_async(lambda: _read_picture(path), self._loaded, self._failed)

    def _loaded(self, result):
        self._meta, image, natural, fmt, animation = result
        try:
            if animation and self._start_gif(animation):
                return
            pixmap = QtGui.QPixmap.fromImage(image)
            picture = QtWidgets.QGraphicsPixmapItem(pixmap)
            picture.setTransformationMode(QtCore.Qt.TransformationMode.SmoothTransformation)
            self.view.show_item(picture)
            self._status_head = self._describe(natural, fmt)
            self._show_zoom(self.view.zoom_percent())
        except Exception as exc:
            self._failed(str(exc))
            return
        self._busy = False

    def _start_gif(self, data: bytes) -> bool:
        device = QtCore.QBuffer()
        device.setData(data)
        if not device.open(QtCore.QIODevice.OpenModeFlag.ReadOnly):
            return False
        movie = QtGui.QMovie(device, b"GIF")
        if not movie.isValid() or movie.frameCount() < 2:
            return False
        movie.jumpToFrame(0)
        pixmap = movie.currentPixmap()
        if pixmap.isNull():
            return False
        picture = QtWidgets.QGraphicsPixmapItem(pixmap)
        picture.setTransformationMode(QtCore.Qt.TransformationMode.SmoothTransformation)
        self.view.show_item(picture)
        self._movie_device = device
        self._movie = movie
        movie.frameChanged.connect(lambda _index: picture.setPixmap(movie.currentPixmap()))
        self._paused = False
        self.movie_button.show()
        movie.start()
        self._sync_movie()
        natural = movie.frameRect().size()
        self._status_head = self._describe(natural, "GIF", frames=movie.frameCount())
        self._show_zoom(self.view.zoom_percent())
        self._busy = False
        return True

    def _describe(self, natural: QtCore.QSize, fmt: str, frames=0) -> str:
        size_kb = self._meta.get("bytes", 0) / 1024
        parts = [f"{natural.width()}×{natural.height()} px", fmt, f"{size_kb:.1f} КБ"]
        if frames:
            parts.append(f"{frames} кадров")
        return " · ".join(parts)

    def _show_zoom(self, percent: int):
        hint = "колёсико — масштаб · перетаскивание — сдвиг · Shift+колёсико — прокрутка"
        head = self._status_head or Path(self.file_path).name
        self.status.setText(f"{head} · {percent}%")
        self.status.setToolTip(f"{head} · {hint} · двойной щелчок — 100%")

    def _failed(self, message: str):
        self.view.clear_item()
        self.status.setText(f"Не удалось открыть изображение: {message}")
        self._busy = False

    def _toggle_movie(self):
        self._paused = not self._paused
        self._sync_movie()

    def _sync_movie(self):
        if self._movie is not None:
            self._movie.setPaused(self._paused or not self.isVisible())
            set_line_icon(self.movie_button, "play" if self._paused else "pause")
            self.movie_button.setToolTip("Продолжить" if self._paused else "Пауза")

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_movie()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._sync_movie()

    def _stop_movie(self):
        self.movie_button.hide()
        if self._movie is not None:
            self._movie.stop()
            self._movie.deleteLater()
        self._movie = None
        self._movie_device = None

    def _copy_image(self):
        item = self.view._item
        pixmap = item.pixmap() if isinstance(item, QtWidgets.QGraphicsPixmapItem) else QtGui.QPixmap()
        if pixmap.isNull():
            return
        if item.rotation():
            pixmap = pixmap.transformed(QtGui.QTransform().rotate(item.rotation()))
        QtWidgets.QApplication.clipboard().setPixmap(pixmap)
        self._show_zoom(self.view.zoom_percent())
        self.status.setText(self.status.text() + " · Скопировано")
