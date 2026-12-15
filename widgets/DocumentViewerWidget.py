"""Paginated Office reader with a local DOCX editor."""
from ui.designer import designer_form
from pathlib import Path
from io import BytesIO
import logging

from widgets.FocusWorkbench import tool, toolbar_viewport
from PyQt6 import QtCore, QtGui, QtWidgets

from services.background import run_async
from services.office_reader import OfficeReader

DOCUMENT_EXTENSIONS = {".docx", ".odt"}


class _ReadingDocument(QtGui.QTextDocument):
    def __init__(self, images=(), parent=None):
        super().__init__(parent)
        self._images = {url.toString(): image for url, image in images}

    def loadResource(self, resource_type, url):
        if resource_type == QtGui.QTextDocument.ResourceType.ImageResource:
            return self._images.get(url.toString())
        return None


def _make_layout(path, preview, dark, gui_thread):
    preview = preview or OfficeReader(path)
    paper = QtGui.QColor("#232731" if dark else "#fffdf9")
    ink = QtGui.QColor("#cbd4e0" if dark else "#303943")
    document = _ReadingDocument(preview.images)
    document.setDocumentMargin(0)
    margins = preview.margins
    document.setPageSize(QtCore.QSizeF(
        max(1, preview.sheet.width() - margins.left() - margins.right()),
        max(1, preview.sheet.height() - margins.top() - margins.bottom()),
    ))
    def tint(amount):
        return QtGui.QColor(*(round(a + (b - a) * amount)
                              for a, b in zip(paper.getRgb()[:3], ink.getRgb()[:3]))).name()

    link = "#a2bccd" if paper.lightness() < 128 else "#426478"
    font = preview.default_font_name or "Segoe UI"
    size = preview.default_font_size_pt or 11
    document.setDefaultStyleSheet(f"""
        body {{ font-family: "{font}", "Segoe UI", "Calibri"; font-size: {size:g}pt; color: {ink.name()}; }}
        p, li {{ margin-top: 2px; margin-bottom: 8px; }}
        h1 {{ font-size: 20pt; margin-top: 16px; margin-bottom: 8px; color: {ink.name()}; }}
        h2 {{ font-size: 16pt; margin-top: 14px; margin-bottom: 6px; color: {ink.name()}; }}
        h3, h4, h5, h6 {{ font-size: 13pt; margin-top: 12px; margin-bottom: 4px; color: {ink.name()}; }}
        a {{ color: {link}; }}
        td, th {{ border-bottom: 1px solid {tint(0.20)}; }}
        th {{ text-align: left; }}
        .tableHeader {{ background-color: {tint(0.13)}; }}
        .tableStripe {{ background-color: {tint(0.045)}; }}
    """)
    document.setHtml("<body>" + (preview.content or "<p>Документ пуст.</p>") + "</body>")
    page_count = max(1, document.pageCount())
    document.moveToThread(gui_thread)
    return preview, document, page_count, paper, ink


@designer_form
class _LoadingArc(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(28, 28)
        self._angle = 0
        self._timer = QtCore.QTimer(self, interval=30)
        self._timer.timeout.connect(self._advance)

    def showEvent(self, event):
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _advance(self):
        self._angle = (self._angle + 12) % 360
        self.update()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        rect = QtCore.QRectF(self.rect()).adjusted(3, 3, -3, -3)
        painter.setPen(QtGui.QPen(self.palette().mid().color(), 2))
        painter.drawEllipse(rect)
        painter.setPen(QtGui.QPen(self.palette().text().color(), 2))
        painter.drawArc(rect, -self._angle * 16, 105 * 16)
        painter.end()


@designer_form
class _PageCanvas(QtWidgets.QAbstractScrollArea):
    """Paint only visible pages of a locally laid-out text document."""

    page_changed = QtCore.pyqtSignal(int, int)
    gap = 24

    def __init__(self, parent=None):
        super().__init__(parent)
        self.document = _ReadingDocument(parent=self)
        self.sheet = QtCore.QSizeF(794, 1123)  # A4 at 96 dpi
        self.margins = QtCore.QMarginsF(88, 88, 88, 88)
        self.paper = QtGui.QColor("#fffdf9")
        self.ink = QtGui.QColor("#303943")
        self.zoom = 1.0
        self.page_count = 1
        self._wheel_remainder = 0.0
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.verticalScrollBar().setSingleStep(48)
        self.verticalScrollBar().valueChanged.connect(self._emit_page)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.viewport().setMouseTracking(True)

    def show_document(self, document, page_count, sheet, margins):
        old = self.document
        self.hit = None
        self.document = document
        document.setParent(self)
        old.deleteLater()
        self.page_count = page_count
        self.sheet = sheet
        self.margins = margins
        self._sync_scrollbars()

    def _scale(self):
        available = max(1, self.viewport().width() - 2 * self.gap)
        return min(1.0, available / self.sheet.width()) * self.zoom

    def _page_pitch(self):
        return self.sheet.height() * self._scale() + self.gap

    def _sync_scrollbars(self):
        count = self.page_count
        height = round(count * self._page_pitch() + self.gap)
        width = round(self.sheet.width() * self._scale() + 2 * self.gap)
        for bar, extent, viewport in (
            (self.verticalScrollBar(), height, self.viewport().height()),
            (self.horizontalScrollBar(), width, self.viewport().width()),
        ):
            bar.setPageStep(viewport)
            bar.setRange(0, max(0, extent - viewport))
        self._emit_page()
        self.viewport().update()

    def _emit_page(self, *_args):
        count = self.page_count
        bar = self.verticalScrollBar()
        page = min(count, int((bar.value() + self.viewport().height() / 2) / self._page_pitch()) + 1)
        self.page_changed.emit(page, count)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_scrollbars()

    def change_zoom(self, factor):
        bar = self.verticalScrollBar()
        page_offset = bar.value() / self._page_pitch()
        self.zoom = min(3.0, max(0.5, self.zoom * factor))
        self._sync_scrollbars()
        bar.setValue(round(page_offset * self._page_pitch()))

    def wheelEvent(self, event):
        if event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y() or event.pixelDelta().y()
            self.change_zoom(1.12 ** (delta / 120))
            event.accept()
            return
        if not event.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier:
            pixels = event.pixelDelta().y()
            angle = event.angleDelta().y()
            if pixels or angle:
                delta = pixels * 2.0 if pixels else angle * 1.5
                self._wheel_remainder += delta
                step = int(self._wheel_remainder)
                self._wheel_remainder -= step
                bar = self.verticalScrollBar()
                bar.setValue(bar.value() - step)
                event.accept()
                return
        super().wheelEvent(event)

    def _sheet_left(self, scale):
        width = self.sheet.width() * scale
        return max(self.gap, (self.viewport().width() - width) / 2) - self.horizontalScrollBar().value()

    def _link_at(self, point):
        scale = self._scale()
        pitch = self._page_pitch()
        offset = point.y() + self.verticalScrollBar().value() - self.gap
        page = int(offset // pitch)
        size = self.document.pageSize()
        x = (point.x() - self._sheet_left(scale)) / scale - self.margins.left()
        y = (offset - page * pitch) / scale - self.margins.top()
        if 0 <= page < self.page_count and 0 <= x < size.width() and 0 <= y < size.height():
            return self.document.documentLayout().anchorAt(QtCore.QPointF(x, page * size.height() + y))
        return ""

    def mouseMoveEvent(self, event):
        link = self._link_at(event.pos())
        self.viewport().setCursor(QtCore.Qt.CursorShape.PointingHandCursor if link else QtCore.Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def _goto_bookmark(self, name):
        block = self.document.begin()
        while block.isValid():
            fragments = block.begin()
            while not fragments.atEnd():
                fragment = fragments.fragment()
                if fragment.isValid() and name in fragment.charFormat().anchorNames():
                    rect = self.document.documentLayout().blockBoundingRect(block)
                    height = self.document.pageSize().height()
                    page = int(rect.top() // height)
                    within_page = self.margins.top() + rect.top() - page * height
                    self.verticalScrollBar().setValue(
                        round(page * self._page_pitch() + within_page * self._scale()))
                    return
                fragments += 1
            block = block.next()

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            url = QtCore.QUrl(self._link_at(event.pos()))
            if url.scheme().lower() in {"http", "https", "mailto"}:
                QtGui.QDesktopServices.openUrl(url)
                return
            if url.hasFragment() and not url.scheme() and not url.path():
                self._goto_bookmark(url.fragment())
                return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self.viewport())
        painter.fillRect(event.rect(), self.palette().base())
        scale = self._scale()
        pitch = self._page_pitch()
        offset = self.verticalScrollBar().value()
        first = max(0, int((offset - self.gap) // pitch))
        last = min(self.page_count,
                   int((offset + self.viewport().height()) // pitch) + 1)
        width = self.sheet.width() * scale
        height = self.sheet.height() * scale
        left = self._sheet_left(scale)
        size = self.document.pageSize()
        context = QtGui.QAbstractTextDocumentLayout.PaintContext()
        if getattr(self, "hit", None):
            selection = QtGui.QAbstractTextDocumentLayout.Selection()
            selection.cursor = self.hit
            selection.format.setBackground(QtGui.QColor("#ffcb80"))
            selection.format.setForeground(QtGui.QColor("#262125"))
            context.selections = [selection]
        context.palette.setColor(QtGui.QPalette.ColorRole.Text, self.ink)
        for page in range(first, last):
            top = self.gap + page * pitch - offset
            rect = QtCore.QRectF(left, top, width, height)
            painter.fillRect(rect.translated(2, 3), QtGui.QColor(0, 0, 0, 38))
            painter.fillRect(rect, self.paper)
            painter.save()
            painter.translate(left + self.margins.left() * scale,
                              top + self.margins.top() * scale)
            painter.scale(scale, scale)
            painter.setClipRect(QtCore.QRectF(0, 0, size.width(), size.height()))
            painter.translate(0, -page * size.height())
            context.clip = QtCore.QRectF(0, page * size.height(), size.width(), size.height())
            self.document.documentLayout().draw(painter, context)
            painter.restore()
        painter.end()


@designer_form
class DocumentViewerWidget(QtWidgets.QWidget):
    """Read document packages and lay out their pages without a converter."""

    modified = QtCore.pyqtSignal(bool)
    path_changed = QtCore.pyqtSignal(str, str)
    is_office_tab = True

    def __init__(self, file_path, parent=None):
        super().__init__(parent)
        self.file_path = str(file_path)
        self.setObjectName("documentViewer")
        # QWidget subclasses do not paint stylesheet backgrounds on their own;
        # opt in so the reading surface matches the active editor tab.
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        self.word = None
        self._preview_revision = None
        self.edit_when_ready = False
        self.last_save_error = ""
        strip = QtWidgets.QFrame()
        strip.setObjectName("wordToolbar")
        toolbar = QtWidgets.QHBoxLayout(strip)
        toolbar.setContentsMargins(4, 2, 4, 2)
        name = QtWidgets.QLabel(Path(self.file_path).name)
        name.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        name.setObjectName("markdownTitle")
        name.setToolTip(self.file_path)
        name.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        toolbar.addWidget(name, 1)
        self.name = name
        layout.addWidget(toolbar_viewport(strip))
        self.stack = QtWidgets.QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.status = QtWidgets.QLabel()
        self.status.setObjectName("documentStatus")
        layout.addWidget(self.status)

        suffix = Path(self.file_path).suffix.lower()
        if suffix == ".xlsx":
            from widgets.TableViewerWidget import TableViewerWidget
            self.stack.addWidget(TableViewerWidget(self.file_path, parent=self))
            self.status.hide()
            return

        self.canvas = _PageCanvas(self)
        self.canvas.page_changed.connect(self._show_page_number)
        self.stack.addWidget(self.canvas)
        self._theme = QtWidgets.QComboBox()
        self._theme.setAccessibleName("Тема страницы")
        self._theme.addItems(["Белая страница", "Тёмная страница"])
        self.page = QtWidgets.QSpinBox()
        self.page.setMinimum(1)
        self.page.setAccessibleName("Страница")
        self.page.editingFinished.connect(lambda: self.go_to_page(self.page.value()))
        self.reader_tools = [self._theme, self.page,
            tool(self, "minus", "Уменьшить", lambda: self.canvas.change_zoom(1 / 1.15)),
            tool(self, "fit-width", "По ширине", lambda: self.canvas.change_zoom(1 / self.canvas.zoom)),
            tool(self, "add", "Увеличить", lambda: self.canvas.change_zoom(1.15))]
        for widget in self.reader_tools:
            toolbar.addWidget(widget)
        toolbar.addWidget(tool(self, "search", "Поиск · Ctrl+F", self.show_find_bar))
        self.edit_button = QtWidgets.QPushButton("Редактировать")
        if suffix == ".docx":
            self.edit_button.clicked.connect(self._toggle_mode)
            toolbar.addWidget(self.edit_button)
            self.save_button = tool(self, "save", "Сохранить · Ctrl+S", self.save_file)
            self.save_button.setEnabled(False)
            toolbar.addWidget(self.save_button)
            self.modified.connect(self.save_button.setEnabled)
        else:
            self.edit_button.hide()
        menu_button = tool(self, "more", "Действия с документом", lambda: None)
        menu = QtWidgets.QMenu(menu_button)
        if suffix == ".docx":
            menu.addAction("Сохранить как…").triggered.connect(self.save_as)
        menu.addAction("Экспорт PDF…").triggered.connect(lambda: self._print(True))
        menu.addAction("Печать…").triggered.connect(lambda: self._print(False))
        menu_button.setMenu(menu)
        menu_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        toolbar.addWidget(menu_button)
        find_row = QtWidgets.QFrame()
        row = QtWidgets.QHBoxLayout(find_row)
        row.setContentsMargins(2, 1, 2, 1)
        self.query = QtWidgets.QLineEdit()
        self.query.setPlaceholderText("Найти в документе")
        self.query.setClearButtonEnabled(True)
        self.query.returnPressed.connect(self.find)
        self.query.textChanged.connect(self._clear_hit)
        row.addWidget(self.query, 1)
        row.addWidget(tool(self, "arrow-up", "Предыдущее", lambda: self.find(True)))
        row.addWidget(tool(self, "arrow-down", "Следующее", self.find))
        self.replacement = QtWidgets.QLineEdit()
        self.replacement.setPlaceholderText("Заменить на")
        self.replace_tools = [self.replacement, tool(self, "replace", "Заменить", lambda: self.word.replace()),
                              QtWidgets.QPushButton("Заменить все")]
        self.replace_tools[-1].clicked.connect(lambda: self.word.replace(True))
        for item in self.replace_tools:
            row.addWidget(item)
        self.find_row = toolbar_viewport(find_row)
        row.addWidget(tool(self, "close", "Закрыть поиск", self._close_find))
        layout.insertWidget(1, self.find_row)
        self.find_row.hide()
        for key, action in (("Ctrl+F", self.show_find_bar), ("Escape", self._close_find)):
            shortcut = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(action)
        self._theme.currentIndexChanged.connect(self._render)
        self._preview = None
        self._busy = False
        self._loading = QtWidgets.QWidget()
        wait_layout = QtWidgets.QVBoxLayout(self._loading)
        wait_layout.addStretch(1)
        label = QtWidgets.QLabel("Открываем документ…")
        label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        wait_layout.addWidget(label)
        wait_layout.addWidget(_LoadingArc(), 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        wait_layout.addStretch(1)
        self.stack.addWidget(self._loading)
        self._render()

    def _show_page_number(self, page, total):
        if self.word and self.stack.currentWidget() is self.word:
            return
        self.page.setMaximum(total)
        if not self.page.hasFocus():
            self.page.setValue(page)
        self.status.setText(f"Страница {page} из {total}   ·   {self.canvas.zoom:.0%}   ·   Чтение")

    def _clear_hit(self):
        self.canvas.hit = None
        self.canvas.viewport().update()

    def _close_find(self):
        self.find_row.hide()
        self._clear_hit()
        (self.word.text if self._editing() else self.canvas).setFocus()

    def show_find_bar(self):
        for item in self.replace_tools:
            item.setVisible(self._editing())
        self.find_row.show()
        self.query.setFocus()
        self.query.selectAll()

    def find(self, backward=False):
        needle = self.query.text()
        if not needle or self._busy:
            return
        editing = self._editing()
        doc = self.word.model.qt if editing else self.canvas.document
        current = self.word.text.textCursor() if editing else getattr(self.canvas, "hit", None)
        flags = QtGui.QTextDocument.FindFlag
        direction = flags.FindBackward if backward else flags(0)
        edge = doc.characterCount() - 1 if backward else 0
        pos = (current.selectionStart() if backward else current.selectionEnd()) if current else edge
        hit = doc.find(needle, pos, direction)
        if hit.isNull() and pos != edge:
            hit = doc.find(needle, edge, direction)
        if hit.isNull():
            self.status.setText("Совпадений нет")
            return
        if editing:
            self.word.text.setTextCursor(hit)
            self.word.text.ensureCursorVisible()
            self.word.show_status()
            return
        self.canvas.hit = hit
        block = hit.block()
        rect = doc.documentLayout().blockBoundingRect(block)
        line = block.layout().lineForTextPosition(hit.selectionStart() - block.position())
        y = rect.top() + (line.y() if line.isValid() else 0)
        scale = self.canvas._scale()
        page = int(y // doc.pageSize().height())
        top = (y + self.canvas.margins.top()) * scale + (page + 1) * self.canvas.gap
        self.canvas.verticalScrollBar().setValue(round(top - self.canvas.viewport().height() / 3))
        self.canvas._emit_page()
        self.canvas.viewport().update()

    def _editing(self):
        return self.word is not None and self.stack.currentWidget() is self.word

    def _toggle_mode(self):
        if self._busy:
            return
        self.find_row.hide()
        if self._editing():
            self._render()
            return
        if self.word:
            self._show_editor()
            return
        self._busy = True
        self.edit_button.setEnabled(False)
        self._theme.setEnabled(False)
        self.status.setText("Подготовка редактора…")
        path, thread = self.file_path, self.thread()

        def load():
            from services.docx_edit import DocxEdit
            return DocxEdit(path, thread)

        run_async(load, self._editor_ready, self._editor_error)

    def _editor_error(self, error):
        self._busy = False
        self._theme.setEnabled(True)
        self.edit_button.setEnabled(True)
        QtWidgets.QMessageBox.warning(self, "Редактирование DOCX", str(error))

    def _editor_ready(self, model):
        from widgets.WordEditor import WordEditor
        self.word = WordEditor(model, self)
        self._preview_revision = model.qt.revision()
        self.stack.addWidget(self.word)
        model.qt.modificationChanged.connect(self.modified)
        self._busy = False
        self._theme.setEnabled(True)
        self.edit_button.setEnabled(True)
        self._show_editor()

    def _show_editor(self):
        self.stack.setCurrentWidget(self.word)
        self.edit_button.setText("Просмотр")
        for item in self.reader_tools:
            item.hide()
        self.word.text.setFocus()
        self.word.show_status()

    def _snapshot(self):
        if self.word and self.word.model.qt.revision() != self._preview_revision:
            return self.word.model.encode()
        return None

    def is_modified(self):
        return self.word is not None and self.word.model.qt.isModified()

    def save_file(self):
        if not self.is_modified():
            return True
        return self._save(Path(self.file_path))

    def save_as(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Сохранить как", str(self.file_path), "Word (*.docx)")
        if not path:
            return False
        target = Path(path).resolve()
        if target.suffix.lower() != ".docx":
            target = Path(str(target) + ".docx")
            if target.exists():
                QtWidgets.QMessageBox.warning(self, "Сохранение", "Файл уже существует. Выберите другое имя.")
                return False
        return self._save(target)

    def _save(self, target):
        from hashlib import sha256
        original = Path(self.file_path)
        try:
            if self._busy:
                return False
            if self.word:
                if target == original and target.exists() and sha256(target.read_bytes()).digest() != self.word.model.digest:
                    raise ValueError("Файл изменён другой программой. Используйте «Сохранить как».")
                self.word.model.write(target)
            elif original != target:
                data = original.read_bytes()
                out = QtCore.QSaveFile(str(target))
                if not out.open(QtCore.QIODevice.OpenModeFlag.WriteOnly) or out.write(data) != len(data) or not out.commit():
                    raise OSError(out.errorString())
            if target != original:
                self.file_path = target
                self.name.setText(target.name)
                self.name.setToolTip(str(target))
                self.path_changed.emit(str(original), str(target))
            self.last_save_error = ""
            self.status.setText("Документ сохранён")
            return True
        except Exception as exc:
            self.last_save_error = str(exc)
            QtWidgets.QMessageBox.warning(self, "Не удалось сохранить DOCX", str(exc))
            return False

    def _print(self, pdf):
        from PyQt6.QtPrintSupport import QPrinter, QPrintDialog
        if self._busy:
            return
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        if pdf:
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Экспорт PDF",
                str(Path(self.file_path).with_suffix(".pdf")), "PDF (*.pdf)")
            if not path:
                return
            if not path.lower().endswith(".pdf"):
                QtWidgets.QMessageBox.warning(self, "Экспорт", "Укажите файл с расширением .pdf")
                return
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(path)
        elif QPrintDialog(printer, self).exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        try:
            payload = self._snapshot()
            preview = OfficeReader(self.file_path, docx_source=BytesIO(payload)) if payload else self._preview
            if preview is None:
                return
            if payload or self._theme.currentIndex():
                _, document, _, _, _ = _make_layout(self.file_path, preview, False, self.thread())
            else:
                document = self.canvas.document
            margins = preview.margins
            printer.setPageSize(QtGui.QPageSize(preview.sheet * .75, QtGui.QPageSize.Unit.Point))
            printer.setPageMargins(QtCore.QMarginsF(margins.left() * .75, margins.top() * .75,
                                                     margins.right() * .75, margins.bottom() * .75),
                                   QtGui.QPageLayout.Unit.Point)
            document.print(printer)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Печать документа", str(exc))

    def go_to_page(self, page: int) -> None:
        """Scroll the reading canvas to a 1-based page number."""
        if not hasattr(self, "canvas") or self.canvas.page_count < 1:
            return
        page = max(1, min(int(page or 1), self.canvas.page_count))
        pitch = self.canvas._page_pitch()
        self.canvas.verticalScrollBar().setValue(round((page - 1) * pitch))

    def _render(self, *_args):
        if self._busy:
            return
        self._scroll_position = self.canvas.verticalScrollBar().value()
        try:
            data = self._snapshot()
        except Exception as exc:
            self._editor_error(exc)
            return
        self._busy = True
        self.edit_button.setEnabled(False)
        self._theme.setEnabled(False)
        self.stack.setCurrentWidget(self._loading)
        self.status.setText("Чтение и раскладка страниц…")
        path, preview = self.file_path, self._preview
        dark = self._theme.currentIndex() == 1
        gui_thread = self.thread()

        def render():
            try:
                source = OfficeReader(path, docx_source=BytesIO(data)) if data is not None else preview
                return _make_layout(path, source, dark, gui_thread)
            except Exception as exc:
                logging.getLogger("pyscribe").exception("Не удалось подготовить документ для просмотра")
                if not str(exc).strip():
                    raise ValueError(f"Ошибка чтения документа ({type(exc).__name__})") from exc
                raise

        run_async(render, self._document_ready, self._show_error)

    def _document_ready(self, result):
        preview, document, page_count, paper, ink = result
        self._preview = preview
        self.canvas.paper, self.canvas.ink = paper, ink
        self.canvas.show_document(document, page_count, preview.sheet, preview.margins)
        self.stack.setCurrentWidget(self.canvas)
        self.canvas.verticalScrollBar().setValue(self._scroll_position)
        self._busy = False
        self._theme.setEnabled(True)
        self.edit_button.setEnabled(True)
        self.edit_button.setText("Редактировать")
        for item in self.reader_tools:
            item.show()
        if self.word:
            self._preview_revision = self.word.model.qt.revision()
        self.canvas._emit_page()
        if self.edit_when_ready:
            self.edit_when_ready = False
            self._toggle_mode()

    def _show_error(self, message):
        if self.word:
            self._show_editor()
            self._editor_error(message)
            return
        error = QtWidgets.QLabel(f"Не удалось открыть документ:\n{message}")
        error.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        error.setWordWrap(True)
        error.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(error)
        self.stack.setCurrentWidget(error)
        self.status.setText("Ошибка чтения")
        self._busy = False
        self.edit_button.setEnabled(True)
