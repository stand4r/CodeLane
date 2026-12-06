"""Render document pages into one locally generated 4K image per batch."""
from __future__ import annotations

import html
from pathlib import Path
import shutil
import tempfile

MAX_WIDTH = 3840
MAX_HEIGHT = 2160
PAGES_PER_IMAGE = 3
MAX_PAGES_PER_IMAGE = 4
NATIVE_SUFFIXES = {".pdf", ".tif", ".tiff", ".xps", ".epub"}
SUPPORTED_SUFFIXES = NATIVE_SUFFIXES | {".docx", ".odt", ".xlsx", ".doc", ".xls",
                                       ".ppt", ".pptx", ".rtf", ".ods", ".odp"}


def _office_pdf(path: Path, destination: Path) -> Path:
    """Use a local office converter, with a Qt fallback for current formats."""
    executable = shutil.which("soffice") or shutil.which("libreoffice")
    if executable:
        from core.subprocess_utils import run_hidden

        result = run_hidden([executable, "-env:UserInstallation=file:///" + str(destination.parent).replace("\\", "/") + "/lo",
                             "--headless", "--convert-to", "pdf", "--outdir",
                             str(destination.parent), str(path)], capture_output=True, timeout=90)
        converted = destination.parent / (path.stem + ".pdf")
        if result.returncode == 0 and converted.is_file():
            return converted
    if path.suffix.lower() not in {".docx", ".odt", ".xlsx"}:
        raise ValueError(f"Для {path.suffix} нужен установленный LibreOffice.")

    from PyQt6 import QtGui
    from PyQt6.QtPrintSupport import QPrinter

    if path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook

        book = load_workbook(path, read_only=True, data_only=True)
        try:
            sections = []
            for sheet in book.worksheets:
                lines = [f"<h2>{html.escape(sheet.title)}</h2><table border='1' cellspacing='0' cellpadding='3'>"]
                for row in sheet.iter_rows(values_only=True):
                    lines.append("<tr>" + "".join(f"<td>{html.escape(str(cell) if cell is not None else '')}</td>"
                                                     for cell in row) + "</tr>")
                sections.append("".join(lines) + "</table>")
            markup = "".join(sections)
        finally:
            book.close()
    else:
        from services.office_reader import OfficeReader
        office = OfficeReader(path)
        markup = office.content
    document = QtGui.QTextDocument()
    if path.suffix.lower() != ".xlsx":
        for url, image in office.images:
            document.addResource(QtGui.QTextDocument.ResourceType.ImageResource, url, image)
    document.setHtml(markup)
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(destination))
    printer.setPageSize(QtGui.QPageSize(QtGui.QPageSize.PageSizeId.A4))
    document.print(printer)
    if not destination.is_file() or destination.stat().st_size == 0:
        raise ValueError("Не удалось локально преобразовать документ в PDF.")
    return destination


def document_page_count(path: Path) -> int:
    import pymupdf

    path = Path(path)
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ValueError(f"Формат {path.suffix} не поддерживается для просмотра страниц.")
    with tempfile.TemporaryDirectory(prefix="codelane-pages-") as temp:
        pdf_path = path if path.suffix.lower() in NATIVE_SUFFIXES else _office_pdf(path, Path(temp) / "document.pdf")
        with pymupdf.open(pdf_path) as document:
            if document.needs_pass:
                raise ValueError("Документ защищён паролем.")
            return document.page_count


def render_document_pages(path: Path, *, offset: int = 1, limit: int = PAGES_PER_IMAGE,
                          check_cancelled=None) -> dict:
    """Return one JPEG with numbered pages arranged left to right, at most 4K."""
    from PyQt6 import QtCore, QtGui
    import pymupdf

    path = Path(path)
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ValueError(f"Формат {path.suffix} не поддерживается для просмотра страниц.")
    if not path.is_file():
        raise ValueError(f"Файл не найден: {path}")
    if type(offset) is not int or type(limit) is not int or offset < 1 or not 1 <= limit <= MAX_PAGES_PER_IMAGE:
        raise ValueError("offset должен быть положительным, limit — от 1 до 4.")
    check_cancelled = check_cancelled or (lambda: None)
    with tempfile.TemporaryDirectory(prefix="codelane-pages-") as temp:
        pdf_path = path if path.suffix.lower() in NATIVE_SUFFIXES else _office_pdf(path, Path(temp) / "document.pdf")
        with pymupdf.open(pdf_path) as document:
            if document.needs_pass:
                raise ValueError("Документ защищён паролем.")
            total = document.page_count
            if offset > total:
                raise ValueError(f"Страницы {offset} нет; всего страниц: {total}.")
            end = min(total, offset + limit - 1)
            count = end - offset + 1
            margin, gap, label_height = 30, 18, 42
            slot_width = (MAX_WIDTH - 2 * margin - gap * (count - 1)) // count
            slot_height = MAX_HEIGHT - 2 * margin - label_height
            canvas = QtGui.QImage(MAX_WIDTH, MAX_HEIGHT, QtGui.QImage.Format.Format_RGB32)
            canvas.fill(QtCore.Qt.GlobalColor.white)
            painter = QtGui.QPainter(canvas)
            try:
                font = QtGui.QFont()
                font.setPixelSize(27)
                painter.setFont(font)
                painter.setPen(QtCore.Qt.GlobalColor.black)
                for position, index in enumerate(range(offset - 1, end)):
                    check_cancelled()
                    page = document[index]
                    scale = min(slot_width / max(1, page.rect.width),
                                slot_height / max(1, page.rect.height))
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                    image = QtGui.QImage.fromData(pix.tobytes("png"))
                    x = margin + position * (slot_width + gap)
                    painter.drawText(x, margin + 27, f"Страница {index + 1}")
                    painter.drawImage(x + (slot_width - image.width()) // 2, margin + label_height, image)
            finally:
                painter.end()
            buffer = QtCore.QBuffer()
            buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
            writer = QtGui.QImageWriter(buffer, b"jpeg")
            writer.setQuality(88)
            if not writer.write(canvas):
                raise ValueError("Не удалось собрать изображение страниц.")
            return {"jpeg": bytes(buffer.data()), "width": MAX_WIDTH, "height": MAX_HEIGHT,
                    "total": total, "pages": list(range(offset, end + 1)),
                    "next_offset": end + 1 if end < total else None}
