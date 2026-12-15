"""Editable WordprocessingML mapped to a Qt text document, without an HTML round trip."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PyQt6 import QtCore, QtGui
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.table import Table
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH as Align
from docx.opc.constants import CONTENT_TYPE as Content, RELATIONSHIP_TYPE as Rel
from docx.parts.numbering import NumberingPart

from services.office_reader import numbering_root, paragraph_alignment

SOURCE = QtGui.QTextFormat.Property.UserProperty.value + 1
STYLE = SOURCE + 1
ORIGINAL_LIST = STYLE + 1
ALIGNMENTS = {
    Align.LEFT: QtCore.Qt.AlignmentFlag.AlignLeft, Align.RIGHT: QtCore.Qt.AlignmentFlag.AlignRight,
    Align.CENTER: QtCore.Qt.AlignmentFlag.AlignHCenter, Align.JUSTIFY: QtCore.Qt.AlignmentFlag.AlignJustify,
}
SIMPLE_RUN = {qn("w:" + tag) for tag in ("rPr", "t", "tab", "br", "cr")}
BOLD = QtGui.QFont.Weight.Bold
NORMAL = QtGui.QFont.Weight.Normal
LIST = QtGui.QTextListFormat.Style
VERTICAL = QtGui.QTextCharFormat.VerticalAlignment
PAGE = QtGui.QTextFormat.PageBreakFlag


def grid_format():
    fmt = QtGui.QTextTableFormat()
    fmt.setWidth(QtGui.QTextLength(QtGui.QTextLength.Type.PercentageLength, 100))
    fmt.setCellPadding(5)
    fmt.setCellSpacing(0)
    fmt.setBorder(1)
    fmt.setBorderCollapse(True)
    fmt.setBorderBrush(QtGui.QColor("#b8bec6"))
    fmt.setBorderStyle(QtGui.QTextFrameFormat.BorderStyle.BorderStyle_Solid)
    return fmt


class WordDocument(QtGui.QTextDocument):
    def loadResource(self, kind, url):
        # Only embedded images are registered. Do not fetch remote or file URLs.
        return None


def _inherit(styles, key):
    for style in styles:
        while style is not None:
            value = getattr(style.font, key)
            if value is not None:
                return value
            style = getattr(style, 'base_style', None)


def _cell_blocks(cell):
    block = cell.firstCursorPosition().block()
    end = cell.lastCursorPosition().position()
    while block.isValid() and block.position() <= end:
        yield block
        block = block.next()


def _frames(frame):
    it = frame.begin()
    while not it.atEnd():
        yield it.currentFrame() or it.currentBlock()
        it += 1


class DocxEdit:
    """Retain source XML and relationships for content Qt cannot represent."""
    def __init__(self, path, gui_thread):
        self.source = Path(path).read_bytes()
        self.digest = sha256(self.source).digest()
        self.word = Document(BytesIO(self.source))
        settings = self.word.settings.element.find(qn("w:documentProtection"))
        if settings is not None and settings.get(qn("w:enforcement"), "").lower() in ("true", "1", "on"):
            raise ValueError("Редактирование ограничено автором документа.")
        self.originals = {}
        self.objects = {}
        self.protected = set()
        self.pictures = {}
        self.qt = WordDocument()
        self.qt.setUndoRedoEnabled(False)
        self.styles = {style.style_id: style for style in self.word.styles}
        self.normal = self.word.styles.default(WD_STYLE_TYPE.PARAGRAPH)
        self._font_cache = {}
        self.list_formats = {}
        root = numbering_root(self.word)
        if root is not None:
            for abstract in root.findall(qn("w:abstractNum")):
                abstract_id = abstract.get(qn("w:abstractNumId"))
                for level in abstract.findall(qn("w:lvl")):
                    kind = level.find(qn("w:numFmt"))
                    if kind is not None:
                        self.list_formats[abstract_id, level.get(qn("w:ilvl"))] = kind.get(qn("w:val"))
            self.number_ids = {item.get(qn("w:numId")): item.find(qn("w:abstractNumId")).get(qn("w:val"))
                               for item in root.findall(qn("w:num")) if item.find(qn("w:abstractNumId")) is not None}
        else:
            self.number_ids = {}
        normal = self.styles.get("Normal", self.normal)
        default = normal.font if normal else None
        font = QtGui.QFont((default.name if default else None) or "Calibri")
        font.setPointSizeF(default.size.pt if default and default.size else 11)
        self.qt.setDefaultFont(font)
        self.qt.setDocumentMargin(28)
        self._read_body(QtGui.QTextCursor(self.qt), self.word._element.body, self.word)
        self.qt.setUndoRedoEnabled(True)
        self.qt.setModified(False)
        self.qt.moveToThread(gui_thread)

    def _record(self, fmt, element):
        key = len(self.originals) + 1
        fmt.setProperty(SOURCE, key)
        self.originals[key] = (element, type(fmt)(fmt))

    def _object(self, cursor, element, block=False):
        name = "word:" + uuid4().hex
        image = QtGui.QImage()
        blip = next(element.iter(qn("a:blip")), None)
        if blip is not None:
            part = self.word.part.related_parts.get(blip.get(qn("r:embed")))
            if part:
                image = QtGui.QImage.fromData(part.blob)
        if image.isNull():
            self.protected.add(name)
            label = {"tbl": "Таблица", "hyperlink": "Ссылка", "sdt": "Элемент управления"}.get(
                element.tag.split("}")[-1], "Объект Word")
            text = "".join(t.text or "" for t in element.iter(qn("w:t")))[:52] or label
            image = QtGui.QImage(min(470, len(text)*9 + 20), 22, QtGui.QImage.Format.Format_RGB32)
            image.fill(QtGui.QColor("#e5ebf3"))
            painter = QtGui.QPainter(image)
            painter.setPen(QtGui.QColor("#425975"))
            painter.drawText(5, 16, text)
            painter.end()
        self.objects[name] = (element, block)
        extent = next(element.iter(qn("wp:extent")), None)
        width = int(extent.get("cx")) / 9525 if extent is not None else image.width()
        self._insert_picture(cursor, name, image, width)

    def _insert_picture(self, cursor, name, image, width):
        self.qt.addResource(QtGui.QTextDocument.ResourceType.ImageResource, QtCore.QUrl(name), image)
        fmt = QtGui.QTextImageFormat()
        fmt.setName(name)
        fmt.setWidth(min(600, width))
        fmt.setHeight(fmt.width() * image.height() / image.width())
        cursor.insertImage(fmt)

    def add_picture(self, cursor, image):
        if image.isNull():
            raise ValueError("Не удалось прочитать изображение.")
        name = "picture:" + uuid4().hex
        self.pictures[name] = image
        self._insert_picture(cursor, name, image, image.width())

    def _char_format(self, run, style):
        # Resolve the base style once per character / paragraph style pair.
        key = (run._r.style, style.style_id if style else None)
        if key not in self._font_cache:
            styles = (self.styles.get(key[0]), style)
            self._font_cache[key] = {name: _inherit(styles, name) for name in
                                     ("bold", "italic", "underline", "strike", "size", "name")}
        defaults = self._font_cache[key]
        font = run.font

        def value(name):
            direct = getattr(font, name)
            return direct if direct is not None else defaults[name]

        char = QtGui.QTextCharFormat()
        char.setFontWeight(BOLD if value("bold") else NORMAL)
        char.setFontItalic(bool(value("italic")))
        char.setFontUnderline(bool(value("underline")))
        char.setFontStrikeOut(bool(value("strike")))
        if font.superscript:
            char.setVerticalAlignment(VERTICAL.AlignSuperScript)
        elif font.subscript:
            char.setVerticalAlignment(VERTICAL.AlignSubScript)
        if family := value("name"):
            char.setFontFamilies([family])
        if size := value("size"):
            char.setFontPointSize(size.pt)
        if font.color.rgb is not None:
            char.setForeground(QtGui.QColor("#" + str(font.color.rgb)))
        fill = run._r.find(qn("w:rPr") + "/" + qn("w:shd"))
        if fill is not None and len(fill.get(qn("w:fill"), "")) == 6:
            char.setBackground(QtGui.QColor("#" + fill.get(qn("w:fill"))))
        return char

    def _list_format(self, element, style):
        for node in (element, style.element if style else None):
            if node is None:
                continue
            props = node.find(qn("w:pPr") + "/" + qn("w:numPr"))
            if props is None or props.find(qn("w:numId")) is None:
                continue
            number = props.find(qn("w:numId")).get(qn("w:val"))
            level = props.find(qn("w:ilvl"))
            level = level.get(qn("w:val")) if level is not None else "0"
            kind = self.list_formats.get((self.number_ids.get(number), level))
            if kind in {"bullet", "decimal"}:
                return number, level, LIST.ListDisc if kind == "bullet" else LIST.ListDecimal
            break
        return None

    @staticmethod
    def _simple(element):
        return element.tag == qn("w:r") and all(part.tag in SIMPLE_RUN and not part.get(qn("w:type"))
                                                for part in element)

    def _read_body(self, cursor, body, parent):
        first = True
        lists = {}
        for element in body:
            if element.tag in (qn("w:sectPr"), qn("w:tcPr")):
                continue
            if element.tag == qn("w:tbl") and parent is self.word and not element.xpath(
                    ".//w:gridSpan|.//w:vMerge|.//w:gridBefore|.//w:gridAfter|.//w:hMerge|./w:sdt"):
                table = Table(element, parent)
                if len(table.rows) and len(table.columns) and all(
                        len(row.cells) == len(table.columns) for row in table.rows):
                    fmt = grid_format()
                    self._record(fmt, element)
                    grid = cursor.insertTable(len(table.rows), len(table.columns), fmt)
                    for i, row in enumerate(table.rows):
                        for j, cell in enumerate(row.cells):
                            self._read_body(grid.cellAt(i, j).firstCursorPosition(), cell._tc, cell)
                    cursor.setPosition(grid.lastPosition() + 1)
                    first = True
                    continue
            if not first:
                cursor.insertBlock(QtGui.QTextBlockFormat(), QtGui.QTextCharFormat())
            first = False
            if element.tag != qn("w:p"):
                self._object(cursor, element, True)
                continue
            paragraph = Paragraph(element, parent)
            fmt = QtGui.QTextBlockFormat()
            style = self.styles.get(paragraph._p.style, self.normal)
            if style:
                fmt.setProperty(STYLE, style.name)
            if paragraph.paragraph_format.page_break_before:
                fmt.setPageBreakPolicy(QtGui.QTextFormat.PageBreakFlag.PageBreak_AlwaysBefore)
            alignment = paragraph_alignment(paragraph, style)
            fmt.setAlignment(ALIGNMENTS[Align[alignment.upper()]] if alignment else QtCore.Qt.AlignmentFlag.AlignLeft)
            spacing = paragraph.paragraph_format
            fmt.setBottomMargin(spacing.space_after.pt * 4 / 3 if spacing.space_after is not None else 7)
            if spacing.left_indent:
                fmt.setLeftMargin(spacing.left_indent.pt * 4 / 3)
            listing = self._list_format(element, style)
            if listing:
                fmt.setProperty(ORIGINAL_LIST, listing[2].value)
            self._record(fmt, element)
            cursor.setBlockFormat(fmt)
            if listing:
                if listing in lists:
                    lists[listing].add(cursor.block())
                else:
                    list_fmt = QtGui.QTextListFormat()
                    list_fmt.setStyle(listing[2])
                    list_fmt.setIndent(int(listing[1]) + 1)
                    lists[listing] = cursor.createList(list_fmt)
            for child in element:
                if child.tag == qn("w:pPr"):
                    continue
                link = None
                if child.tag == qn("w:hyperlink") and len(child) and all(self._simple(run) for run in child):
                    relation = self.word.part.rels.get(child.get(qn("r:id")))
                    if relation and relation.is_external and not child.get(qn("w:anchor")):
                        link = relation.target_ref
                if not link and not self._simple(child):
                    self._object(cursor, child)
                    continue
                for part in child if link else (child,):
                    run = Run(part, paragraph)
                    if not run.text:
                        continue
                    char = self._char_format(run, style)
                    if link:
                        char.setAnchor(True)
                        char.setAnchorHref(link)
                        char.setForeground(QtGui.QColor("#326ca7"))
                        char.setFontUnderline(True)
                    self._record(char, part)
                    cursor.insertText(run.text.replace("\n", "\u2028"), char)

    def _run(self, paragraph, fragment):
        fmt = fragment.charFormat()
        if fmt.isImageFormat():
            picture = fmt.toImageFormat()
            key = picture.name()
            if key in self.objects:
                element, block = self.objects[key]
                self.remaining.discard(key)
                if block:
                    return deepcopy(element)
                paragraph._p.append(deepcopy(element))
            elif key in self.pictures:
                data = QtCore.QBuffer()
                data.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
                self.pictures[key].save(data, "PNG")
                paragraph.add_run().add_picture(BytesIO(bytes(data.data())), width=Pt(picture.width()*0.75))
            else:
                raise ValueError("Вставьте изображение через меню «Вставка».")
            return
        old, before = self.originals.get(fmt.property(SOURCE), (None, QtGui.QTextCharFormat()))
        if old is None:
            run = paragraph.add_run()
        else:
            node = deepcopy(old)
            paragraph._p.append(node)
            run = Run(node, paragraph)
        text = fragment.text().replace("\u2028", "\n")
        if run.text != text:
            run.text = text
        font = run.font
        for getter, key in (("fontItalic", "italic"), ("fontUnderline", "underline"),
                            ("fontStrikeOut", "strike"), ("fontWeight", "bold")):
            value = getattr(fmt, getter)()
            if value != getattr(before, getter)():
                setattr(font, key, value >= BOLD if key == "bold" else value)
        if fmt.isAnchor() and fmt.anchorHref():
            link = OxmlElement("w:hyperlink")
            rid = self.output.part.relate_to(fmt.anchorHref(), Rel.HYPERLINK, is_external=True)
            link.set(qn("r:id"), rid)
            link.append(run._r)
            paragraph._p.append(link)
        if fmt.verticalAlignment() != before.verticalAlignment():
            font.superscript = fmt.verticalAlignment() == VERTICAL.AlignSuperScript
            font.subscript = fmt.verticalAlignment() == VERTICAL.AlignSubScript
        if fmt.fontFamilies() and fmt.fontFamilies() != before.fontFamilies():
            font.name = fmt.fontFamilies()[0]
        if fmt.fontPointSize() and fmt.fontPointSize() != before.fontPointSize():
            font.size = Pt(fmt.fontPointSize())
        if fmt.foreground() != before.foreground():
            font.color.rgb = RGBColor.from_string(fmt.foreground().color().name()[1:])
        if fmt.background() != before.background():
            props = run._r.get_or_add_rPr()
            for tag in ("w:shd", "w:highlight"):
                for node in props.findall(qn(tag)):
                    props.remove(node)
            shade = OxmlElement("w:shd")
            shade.set(qn("w:fill"), fmt.background().color().name()[1:])
            props.append(shade)

    def _paragraph(self, block):
        fmt = block.blockFormat()
        key = fmt.property(SOURCE)
        old, before = self.originals.get(key, (None, QtGui.QTextBlockFormat()))
        if old is None and block.length() == 1 and key is None and not fmt.hasProperty(STYLE):
            # Qt inserts structural empty blocks on both sides of a table.
            if any(b.isValid() and QtGui.QTextCursor(b).currentTable() for b in (block.next(), block.previous())):
                return None
        node = deepcopy(old) if old is not None else OxmlElement("w:p")
        paragraph = Paragraph(node, self.output)
        paragraph.clear()
        if old is not None and key in self.seen:
            node.attrib.clear()
            for sect in node.xpath("./w:pPr/w:sectPr"):
                sect.getparent().remove(sect)
        self.seen.add(key)
        style = fmt.property(STYLE)
        if style and style != before.property(STYLE) and style in self.output.styles:
            paragraph.style = style
        if fmt.pageBreakPolicy() != before.pageBreakPolicy():
            paragraph.paragraph_format.page_break_before = bool(
                fmt.pageBreakPolicy() & QtGui.QTextFormat.PageBreakFlag.PageBreak_AlwaysBefore)
        if fmt.alignment() != before.alignment():
            paragraph.alignment = next((k for k, v in ALIGNMENTS.items() if fmt.alignment() & v), Align.LEFT)
        if fmt.leftMargin() != before.leftMargin():
            paragraph.paragraph_format.left_indent = Pt(fmt.leftMargin() * .75)
        if fmt.lineHeight() != before.lineHeight():
            paragraph.paragraph_format.line_spacing = fmt.lineHeight() / 100
        listing = block.textList()
        original_list = before.property(ORIGINAL_LIST)
        if listing is not None and listing.format().style().value != original_list:
            self._number(paragraph, listing)
        elif listing is None and original_list is not None:
            props = paragraph._p.get_or_add_pPr().get_or_add_numPr()
            props.get_or_add_numId().val = 0
        it = block.begin()
        while not it.atEnd():
            item = self._run(paragraph, it.fragment())
            if item is not None:
                if block.length() != 2:
                    raise ValueError("Объект Word должен оставаться на отдельной строке.")
                return item
            it += 1
        return node

    def _number(self, paragraph, listing):
        key = listing.objectIndex()
        if key not in self.numbers:
            root = numbering_root(self.output)
            if root is None:
                package = self.output.part.package
                root = OxmlElement("w:numbering")
                name = package.next_partname("/word/numbering%d.xml")
                part = NumberingPart(name, Content.WML_NUMBERING, root, package)
                self.output.part.relate_to(part, Rel.NUMBERING)
            decimal = listing.format().style() == LIST.ListDecimal
            kind = "decimal" if decimal else "bullet"
            options = root.xpath(f'./w:abstractNum[w:lvl[@w:ilvl="0"]/w:numFmt[@w:val="{kind}"]]')
            if options:
                abstract_id = int(options[0].get(qn("w:abstractNumId")))
            else:
                abstract_id = max((int(x.get(qn("w:abstractNumId"))) for x in
                                   root.findall(qn("w:abstractNum"))), default=-1) + 1
                abstract = OxmlElement("w:abstractNum")
                abstract.set(qn("w:abstractNumId"), str(abstract_id))
                level = OxmlElement("w:lvl")
                level.set(qn("w:ilvl"), "0")
                for tag, value in (("start", "1"), ("numFmt", kind), ("lvlText", "%1." if decimal else "•")):
                    item = OxmlElement("w:" + tag)
                    item.set(qn("w:val"), value)
                    level.append(item)
                abstract.append(level)
                root.insert_element_before(abstract, "w:num", "w:numIdMacAtCleanup")
            num = root.add_num(abstract_id)
            num.add_lvlOverride(ilvl=0).add_startOverride(1)
            self.numbers[key] = num.numId
        props = paragraph._p.get_or_add_pPr().get_or_add_numPr()
        props.get_or_add_numId().val = self.numbers[key]
        props.get_or_add_ilvl().val = 0

    def _table(self, grid):
        original = self.originals.get(grid.format().property(SOURCE))
        if original:
            table = Table(deepcopy(original[0]), self.output)
            while len(table.rows) < grid.rows():
                table.add_row()
            if (len(table.rows), len(table.columns)) != (grid.rows(), grid.columns()):
                raise ValueError("Структура исходной таблицы изменилась. Отмените удаление ячеек.")
        else:
            table = self.output.add_table(rows=grid.rows(), cols=grid.columns())
            if "Table Grid" in self.output.styles:
                table.style = "Table Grid"
        for i, row in enumerate(table.rows):
            for j, cell in enumerate(row.cells):
                cell._tc.clear_content()
                for block in _cell_blocks(grid.cellAt(i, j)):
                    if not isinstance(block, QtGui.QTextBlock):
                        raise ValueError("Вложенные таблицы не поддерживаются.")
                    item = self._paragraph(block)
                    if item is not None:
                        cell._tc.append(item)
                if not len(cell.paragraphs):
                    cell.add_paragraph()
        return table._tbl

    def encode(self):
        """Rebuild from the original parts so undo works across multiple saves."""
        self.output = Document(BytesIO(self.source))
        self.seen, self.numbers, self.remaining = set(), {}, self.protected.copy()
        body = self.output._element.body
        body.clear_content()
        for frame in _frames(self.qt.rootFrame()):
            node = self._table(frame) if isinstance(frame, QtGui.QTextTable) else self._paragraph(frame)
            if node is not None:
                body.insert_element_before(node, "w:sectPr")
        if self.remaining:
            raise ValueError("Удалён защищённый объект Word. Отмените удаление перед сохранением.")
        data = BytesIO()
        self.output.save(data)
        self.output = None
        return data.getvalue()

    def write(self, path):
        payload = self.encode()
        target = QtCore.QSaveFile(str(path))
        if not target.open(QtCore.QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(target.errorString())
        if target.write(payload) != len(payload) or not target.commit():
            raise OSError(target.errorString())
        self.digest = sha256(payload).digest()
        self.qt.setModified(False)
