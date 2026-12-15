"""Compact editing surface for local DOCX tabs."""

from PyQt6 import QtCore, QtGui, QtWidgets

from services.docx_edit import BOLD, NORMAL, LIST, STYLE, PAGE, VERTICAL, grid_format
from widgets.FocusWorkbench import tool, toolbar_viewport


class _Paper(QtWidgets.QTextEdit):
    def __init__(self, model):
        super().__init__()
        self.model = model
        self.setDocument(model.qt)
        self.setObjectName("wordPaper")
        self.setAcceptRichText(True)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setMaximumWidth(840)
        self.setTabStopDistance(48)

    def createMimeDataFromSelection(self):
        data = super().createMimeDataFromSelection()
        self._clip = QtGui.QTextDocumentFragment(self.textCursor())
        self._clip_data = data
        return data

    def insertFromMimeData(self, data):
        if data is getattr(self, "_clip_data", None):
            self.textCursor().insertFragment(self._clip)
        elif data.hasImage():
            self.model.add_picture(self.textCursor(), QtGui.QImage(data.imageData()))
        else:
            self.insertPlainText(data.text())

    def canInsertFromMimeData(self, data):
        return data.hasImage() or data.hasText()


class WordEditor(QtWidgets.QWidget):
    def __init__(self, model, owner):
        super().__init__(owner)
        self.model = model
        self.owner = owner
        self.text = _Paper(model)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        strip = QtWidgets.QFrame()
        strip.setObjectName("wordToolbar")
        row = QtWidgets.QHBoxLayout(strip)
        row.setContentsMargins(4, 3, 4, 3)
        row.setSpacing(3)
        layout.addWidget(toolbar_viewport(strip))
        page = QtWidgets.QHBoxLayout()
        page.addStretch(1)
        page.addWidget(self.text, 100)
        page.addStretch(1)
        layout.addLayout(page, 1)
        for icon, label, slot, signal, state in (
            ("undo", "Отменить · Ctrl+Z", self.text.undo, self.text.undoAvailable, model.qt.isUndoAvailable),
            ("redo", "Повторить · Ctrl+Y", self.text.redo, self.text.redoAvailable, model.qt.isRedoAvailable),
        ):
            button = tool(self, icon, label, slot)
            button.setEnabled(state())
            signal.connect(button.setEnabled)
            row.addWidget(button)
        self.style_box = QtWidgets.QComboBox()
        self.style_box.setAccessibleName("Стиль абзаца")
        for title, name in (("Обычный", "Normal"), ("Название", "Title"), ("Заголовок 1", "Heading 1"),
                            ("Заголовок 2", "Heading 2"), ("Заголовок 3", "Heading 3"), ("Цитата", "Quote")):
            if name in model.word.styles:
                self.style_box.addItem(title, name)
        self.style_box.activated.connect(self._style)
        row.addWidget(self.style_box)
        self.family = QtWidgets.QFontComboBox()
        self.family.setFixedWidth(145)
        self.family.setAccessibleName("Гарнитура")
        self.family.activated.connect(lambda: self._format("FontFamilies", [self.family.currentFont().family()]))
        row.addWidget(self.family)
        self.size_box = QtWidgets.QDoubleSpinBox()
        self.size_box.setDecimals(1)
        self.size_box.setRange(1, 400)
        self.size_box.setAccessibleName("Размер шрифта")
        self.size_box.setKeyboardTracking(False)
        self.size_box.valueChanged.connect(lambda size: self._format("FontPointSize", size))
        row.addWidget(self.size_box)
        self.marks = {}
        for name, key, label in (("FontWeight", "B", "Полужирный"), ("FontItalic", "I", "Курсив"),
                                 ("FontUnderline", "U", "Подчёркнутый"), ("FontStrikeOut", "S", "Зачёркнутый")):
            button = QtWidgets.QToolButton()
            button.setCheckable(True)
            button.setText(key)
            button.setObjectName(name)
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.clicked.connect(lambda value, attr=name: self._format(
                attr, (BOLD if value else NORMAL) if attr == "FontWeight" else value))
            if key != "S":
                button.setShortcut(QtGui.QKeySequence("Ctrl+" + key))
            row.addWidget(button)
            self.marks[name] = button
        for icon, title, attr in (("font-color", "Цвет текста", "Foreground"),
                                  ("highlight", "Выделение цветом", "Background")):
            row.addWidget(tool(self, icon, title, lambda _, a=attr: self._color(a)))
        self._menu(row, "Абзац", [
            ("По левому краю", lambda: self._align("AlignLeft")),
            ("По центру", lambda: self._align("AlignHCenter")),
            ("По правому краю", lambda: self._align("AlignRight")),
            ("По ширине", lambda: self._align("AlignJustify")),
            ("Маркированный список", lambda: self._list(LIST.ListDisc)),
            ("Нумерованный список", lambda: self._list(LIST.ListDecimal)),
            ("Увеличить отступ", lambda: self._indent(24)),
            ("Уменьшить отступ", lambda: self._indent(-24)),
            *((f"Интервал {n/100:g}", lambda _, v=n: self._spacing(v)) for n in (100, 115, 150, 200)),
        ])
        self._menu(row, "Вставка", [
            ("Таблица…", self._table), ("Строка таблицы в конце", self._add_row),
            ("Изображение…", self._picture), ("Гиперссылка…", self._link),
            ("Разрыв страницы", self._page_break),
            ("Верхний индекс", lambda: self._script(VERTICAL.AlignSuperScript)),
            ("Нижний индекс", lambda: self._script(VERTICAL.AlignSubScript)),
        ])
        row.addStretch()
        self.text.currentCharFormatChanged.connect(self._sync)
        self.text.cursorPositionChanged.connect(self._sync)
        self._count_timer = QtCore.QTimer(self, singleShot=True, interval=350)
        self._count_timer.timeout.connect(self.show_status)
        self.text.textChanged.connect(lambda: self._count_timer.start())
        self._sync()

    def show_status(self):
        if self.owner.stack.currentWidget() is self:
            text = self.text.toPlainText()
            state = "Изменено" if self.model.qt.isModified() else "Сохранено"
            self.owner.status.setText(f"{state}   ·   Слов {len(text.split())}   ·   Знаков {len(text)}")

    def _menu(self, row, title, items):
        button = QtWidgets.QToolButton()
        button.setText(title)
        button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QtWidgets.QMenu(button)
        for text, callback in items:
            menu.addAction(text).triggered.connect(callback)
        button.setMenu(menu)
        row.addWidget(button)

    def _sync(self, *_):
        cursor = self.text.textCursor()
        if cursor.atBlockStart() and not cursor.hasSelection() and not cursor.atBlockEnd():
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.NextCharacter)
        font = cursor.charFormat().font().resolve(self.model.qt.defaultFont())
        with QtCore.QSignalBlocker(self.size_box):
            self.size_box.setValue(font.pointSizeF())
        self.family.setCurrentFont(font)
        for button, state in zip(self.marks.values(), (font.bold(), font.italic(), font.underline(), font.strikeOut())):
            button.setChecked(state)
        style = self.text.textCursor().blockFormat().property(STYLE) or "Normal"
        self.style_box.setCurrentIndex(self.style_box.findData(style))

    def _format(self, key, value):
        fmt = QtGui.QTextCharFormat()
        getattr(fmt, "set" + key)(value)
        self.text.mergeCurrentCharFormat(fmt)
        self.text.setFocus()

    def _color(self, key):
        color = QtWidgets.QColorDialog.getColor(self.text.textColor(), self)
        if color.isValid():
            self._format(key, color)

    def _style(self, index):
        name = self.style_box.itemData(index)
        cursor = self.text.textCursor()
        cursor.beginEditBlock()
        fmt = QtGui.QTextBlockFormat()
        fmt.setProperty(STYLE, name)
        cursor.mergeBlockFormat(fmt)
        if not cursor.hasSelection():
            cursor.select(QtGui.QTextCursor.SelectionType.BlockUnderCursor)
        char = QtGui.QTextCharFormat()
        size = {"Heading 1": 20, "Heading 2": 16, "Heading 3": 14, "Title": 26}.get(name)
        char.setFontWeight(BOLD if size else NORMAL)
        char.setFontPointSize(size or self.model.qt.defaultFont().pointSizeF())
        char.setFontItalic(name == "Quote")
        cursor.mergeCharFormat(char)
        cursor.endEditBlock()
        self.text.setFocus()

    def _align(self, key):
        fmt = QtGui.QTextBlockFormat()
        fmt.setAlignment(getattr(QtCore.Qt.AlignmentFlag, key))
        self.text.textCursor().mergeBlockFormat(fmt)

    def _spacing(self, value):
        fmt = QtGui.QTextBlockFormat()
        fmt.setLineHeight(value, QtGui.QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        self.text.textCursor().mergeBlockFormat(fmt)

    def _indent(self, amount):
        cursor = self.text.textCursor()
        fmt = QtGui.QTextBlockFormat()
        fmt.setLeftMargin(max(0, cursor.blockFormat().leftMargin() + amount))
        cursor.mergeBlockFormat(fmt)

    def _list(self, style):
        cursor = self.text.textCursor()
        current = cursor.currentList()
        if current and current.format().style() == style:
            current.remove(cursor.block())
        else:
            cursor.createList(style)

    def _script(self, alignment):
        current = self.text.currentCharFormat().verticalAlignment()
        self._format("VerticalAlignment", VERTICAL.AlignNormal if current == alignment else alignment)

    def _link(self):
        cursor = self.text.textCursor()
        url, ok = QtWidgets.QInputDialog.getText(self, "Гиперссылка", "Адрес", text="https://")
        if not ok:
            return
        address = QtCore.QUrl.fromUserInput(url.strip())
        if not address.isValid() or address.scheme() not in {"http", "https", "mailto"}:
            QtWidgets.QMessageBox.warning(self, "Ссылка", "Укажите адрес HTTP, HTTPS или mailto.")
            return
        fmt = QtGui.QTextCharFormat()
        fmt.setAnchor(True)
        fmt.setAnchorHref(address.toString())
        fmt.setFontUnderline(True)
        fmt.setForeground(QtGui.QColor("#326ca7"))
        if cursor.hasSelection():
            cursor.mergeCharFormat(fmt)
        else:
            cursor.insertText(url, fmt)
        self.text.setFocus()

    def _page_break(self):
        cursor = self.text.textCursor()
        cursor.beginEditBlock()
        if not cursor.atBlockStart():
            cursor.insertBlock()
        fmt = cursor.blockFormat()
        before = PAGE.PageBreak_AlwaysBefore
        fmt.setPageBreakPolicy(PAGE.PageBreak_Auto if fmt.pageBreakPolicy() & before else before)
        cursor.setBlockFormat(fmt)
        cursor.endEditBlock()
        self.text.setTextCursor(cursor)

    def _add_row(self):
        table = self.text.textCursor().currentTable()
        if table is not None:
            table.appendRows(1)
            self.text.setTextCursor(table.cellAt(table.rows()-1, 0).firstCursorPosition())

    def _table(self):
        cursor = self.text.textCursor()
        if cursor.currentTable():
            return
        rows, ok = QtWidgets.QInputDialog.getInt(self, "Таблица", "Строки", 3, 1, 250)
        if ok:
            cols, ok = QtWidgets.QInputDialog.getInt(self, "Таблица", "Столбцы", 3, 1, 32)
            if ok:
                table = cursor.insertTable(rows, cols, grid_format())
                self.text.setTextCursor(table.firstCursorPosition())
                self.text.setFocus()

    def _picture(self):
        name, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Вставить изображение", "", "Изображения (*.jpg *.jpeg *.png *.bmp *.webp)")
        if name:
            reader = QtGui.QImageReader(name)
            reader.setAutoTransform(True)
            try:
                self.model.add_picture(self.text.textCursor(), reader.read())
            except ValueError as error:
                QtWidgets.QMessageBox.warning(self, "Изображение", str(error))

    def replace(self, all_matches=False):
        needle = self.owner.query.text()
        replacement = self.owner.replacement.text()
        if not needle:
            return
        cursor = self.text.textCursor()
        if not all_matches:
            if cursor.selectedText().casefold() == needle.casefold():
                cursor.insertText(replacement)
            self.owner.find()
            return
        cursor.beginEditBlock()
        start, changed = 0, 0
        while True:
            hit = self.model.qt.find(needle, start)
            if hit.isNull():
                break
            hit.insertText(replacement)
            start = hit.position()
            changed += 1
        cursor.endEditBlock()
        self.owner.status.setText(f"Заменено совпадений · {changed}")
