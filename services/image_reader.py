"""Read raster image files off the GUI thread before decoding in Qt."""
from pathlib import Path

MAX_IMAGE_BYTES = 192 * 1024 * 1024

IMAGE_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".ico", ".tif", ".tiff",
}

_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", {".png"}),
    (b"\xff\xd8\xff", {".jpg", ".jpeg"}),
    (b"GIF87a", {".gif"}),
    (b"GIF89a", {".gif"}),
    (b"BM", {".bmp"}),
    (b"RIFF", {".webp"}),  # WEBP after RIFF....WEBP
    (b"\x00\x00\x01\x00", {".ico"}),
    (b"II*\x00", {".tif", ".tiff"}),
    (b"MM\x00*", {".tif", ".tiff"}),
)


def _looks_like_image(path: Path, data: bytes) -> bool:
    suffix = path.suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        return True
    for prefix, suffixes in _MAGIC:
        if data.startswith(prefix):
            return bool(suffixes & IMAGE_SUFFIXES)
    if data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP":
        return True
    return False


def load_image_file(path: str) -> dict:
    """Return raw bytes and metadata for :func:`ImageViewerWidget` decoding."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Файл не найден: {path}")
    size = file_path.stat().st_size
    if size > MAX_IMAGE_BYTES:
        raise ValueError("Изображение слишком большое для просмотра.")
    data = file_path.read_bytes()
    if not data:
        raise ValueError("Файл изображения пуст.")
    if not _looks_like_image(file_path, data):
        raise ValueError("Формат файла не распознан как изображение.")
    return {
        "path": str(file_path.resolve()),
        "data": data,
        "bytes": size,
        "suffix": file_path.suffix.lower(),
    }