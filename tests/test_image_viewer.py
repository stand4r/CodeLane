from pathlib import Path

import pytest
from PyQt6 import QtGui

from services.image_reader import IMAGE_SUFFIXES, load_image_file
from widgets.ImageViewerWidget import IMAGE_EXTENSIONS, _decode_raster


@pytest.mark.parametrize("suffix", [".png", ".jpg", ".jpeg", ".gif", ".webp"])
def test_image_extensions_cover_chat_formats(suffix):
    assert suffix in IMAGE_EXTENSIONS
    assert suffix in IMAGE_SUFFIXES


def test_svg_renderer_reads_pixel_size(tmp_path):
    from PyQt6 import QtWidgets
    from PyQt6.QtSvg import QSvgRenderer

    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    path = tmp_path / "mark.svg"
    path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="40">'
        '<rect width="80" height="40" fill="#336699"/></svg>',
        encoding="utf-8",
    )
    renderer = QSvgRenderer(str(path))
    assert renderer.isValid()
    assert renderer.defaultSize().width() == 80
    assert renderer.defaultSize().height() == 40


def test_png_bytes_decode_to_expected_size(tmp_path):
    path = tmp_path / "shot.png"
    image = QtGui.QImage(120, 80, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtGui.QColor("#336699"))
    assert image.save(str(path), "PNG")
    payload = load_image_file(str(path))
    decoded, natural, fmt = _decode_raster(payload["path"], payload["data"])
    assert not decoded.isNull()
    assert natural.width() == 120 and natural.height() == 80
    assert fmt == "PNG"

