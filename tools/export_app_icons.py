"""Export the native Qt monogram to the desktop, tray and installer resources.

Run from the repository root with python -m tools.export_app_icons.
"""
from pathlib import Path
import struct

from PyQt6 import QtCore, QtGui

from design.brand_mark import paint_mark


def render(size: int, tile: bool) -> bytes:
    image = QtGui.QImage(size, size, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(image)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    rect = QtCore.QRectF(image.rect())
    if tile:
        stroke = max(0.65, size / 128)
        inset = stroke / 2
        painter.setPen(QtGui.QPen(QtGui.QColor("#424953"), stroke))
        painter.setBrush(QtGui.QColor("#191C21"))
        painter.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset), size * .22, size * .22)
    pad = round(size * (.11 if size < 32 else .15)) if tile else .5
    paint_mark(painter, rect.adjusted(pad, pad, -pad, -pad))
    painter.end()
    buffer = QtCore.QBuffer()
    buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise RuntimeError("Failed to encode icon")
    return bytes(buffer.data())


def export(folder: Path):
    frames = {n: render(n, True) for n in (16, 24, 32, 48, 64, 128, 256)}
    offset = 6 + 16 * len(frames)
    directory = bytearray(struct.pack("<HHH", 0, 1, len(frames)))
    for n, png in frames.items():
        directory.extend(struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(png), offset))
        offset += len(png)
    (folder / "Kvelyra.ico").write_bytes(directory + b"".join(frames.values()))
    for n in (16, 32, 64, 128, 256):
        (folder / f"icon_app_{n}.png").write_bytes(frames[n])
    (folder / "icon_app.png").write_bytes(render(512, True))
    for n in (128, 256, 512):
        suffix = "" if n == 512 else f"_{n}"
        (folder / f"icon_mark{suffix}.png").write_bytes(render(n, False))
    for name, n in (("icon_titlebar", 16), ("icon_titlebar_2x", 32)):
        (folder / f"{name}.png").write_bytes(render(n, False))
    (folder / "icon_tray.png").write_bytes(frames[32])
    (folder / "icon_tray_16.png").write_bytes(frames[16])


if __name__ == "__main__":
    export(Path(__file__).resolve().parents[1] / "src")
