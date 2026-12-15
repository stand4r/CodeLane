"""DOCX editing must preserve the rest of the package and survive an undo/save cycle."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from PyQt6 import QtGui

from services.docx_edit import DocxEdit, grid_format
from widgets.DocumentViewerWidget import DocumentViewerWidget


def test_docx_edit_preview_and_save(qtbot, tmp_path):
    path = tmp_path / "sample.docx"
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = "Header"
    doc.add_heading("Раздел", 1)
    doc.add_paragraph("Hello ").add_run("World").bold = True
    doc.add_table(2, 2).cell(1, 1).text = "Cell"
    doc.add_paragraph("Item", style="List Bullet")
    doc.save(path)
    viewer = DocumentViewerWidget(path)
    qtbot.addWidget(viewer)
    qtbot.waitUntil(lambda: not viewer._busy)
    viewer._toggle_mode()
    qtbot.waitUntil(viewer._editing)
    model = viewer.word.model
    assert model.qt.find("Item").currentList()
    model.qt.find("Cell").insertText("Ячейка")
    viewer.query.setText("Hello")
    viewer.replacement.setText("Привет")
    viewer.word.replace(True)
    assert viewer.is_modified()
    viewer._toggle_mode()
    qtbot.waitUntil(lambda: not viewer._busy)
    assert "Привет" in viewer.canvas.document.toPlainText()
    assert "Hello" in Document(path).paragraphs[1].text
    assert viewer.save_file()
    assert not viewer.is_modified()
    reopened = Document(path)
    assert reopened.sections[0].header.paragraphs[0].text == "Header"
    assert reopened.paragraphs[0].style.name == "Heading 1"
    assert reopened.paragraphs[1].text == "Привет World"
    assert reopened.paragraphs[1].runs[-1].bold
    assert reopened.tables[0].cell(1, 1).text == "Ячейка"
    model.qt.undo()
    assert viewer.is_modified()
    assert viewer.save_file()
    assert Document(path).paragraphs[1].text == "Hello World"


def test_docx_insert_picture_and_table(qapp, tmp_path):
    path = tmp_path / "new.docx"
    Document().save(path)
    model = DocxEdit(path, qapp.thread())
    cursor = QtGui.QTextCursor(model.qt)
    image = QtGui.QImage(48, 32, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtGui.QColor("#f39770"))
    model.add_picture(cursor, image)
    table = cursor.insertTable(2, 3, grid_format())
    table.cellAt(1, 2).firstCursorPosition().insertText("Total")
    model.write(path)
    second = DocxEdit(path, qapp.thread())
    second.qt.find("Total").insertText("Итого")
    second.write(path)
    result = Document(path)
    assert result.tables[0].cell(1, 2).text == "Итого"
    assert len(result.inline_shapes) == 1


def test_docx_does_not_drop_unknown_field(qapp, tmp_path):
    path = tmp_path / "field.docx"
    doc = Document()
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "DATE")
    doc.add_paragraph("Date: ")._p.append(field)
    doc.save(path)
    model = DocxEdit(path, qapp.thread())
    model.qt.find("Date").insertText("Дата")
    model.write(path)
    assert Document(path).paragraphs[0]._p.find(qn("w:fldSimple")) is not None
    saved = path.read_bytes()
    model.qt.clear()
    with pytest.raises(ValueError, match="объект Word"):
        model.write(path)
    assert path.read_bytes() == saved


def test_docx_without_numbering_and_relative_alignment(qapp, tmp_path):
    from docx.opc.constants import RELATIONSHIP_TYPE as Rel
    from PyQt6.QtCore import Qt
    from services.office_reader import OfficeReader, numbering_root

    path = tmp_path / "relative.docx"
    doc = Document()
    rid = next(rel.rId for rel in doc.part.rels.values() if rel.reltype == Rel.NUMBERING)
    doc.part.drop_rel(rid)
    style = doc.styles["Normal"]
    style.element.get_or_add_pPr().get_or_add_jc().set(qn("w:val"), "start")
    doc.add_paragraph("Начало")
    para = doc.add_paragraph("Конец")
    para._p.get_or_add_pPr().get_or_add_jc().set(qn("w:val"), "end")
    doc.save(path)
    assert numbering_root(Document(path)) is None
    html = OfficeReader(path).content
    assert "text-align:left" in html and "text-align:right" in html
    model = DocxEdit(path, qapp.thread())
    cursor = model.qt.find("Конец")
    assert cursor.blockFormat().alignment() == Qt.AlignmentFlag.AlignRight
    cursor.createList(QtGui.QTextListFormat.Style.ListDecimal)
    model.write(path)
    assert "1.&nbsp;" in OfficeReader(path).content
    assert Document(path).paragraphs[1]._p.pPr.jc.get(qn("w:val")) == "end"
