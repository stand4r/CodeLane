import os
from pathlib import Path

import pytest
from docx import Document
from docx.shared import Inches, Pt, RGBColor

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from services.office_reader import OfficeReader, _roman


def test_roman_numerals():
    assert _roman(4) == "iv"
    assert _roman(9) == "ix"


def test_docx_preserves_run_and_paragraph_formatting(tmp_path):
    path = tmp_path / "formatted.docx"
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    paragraph = doc.add_paragraph("Lead ")
    run = paragraph.add_run("accent")
    run.bold = True
    run.italic = True
    run.underline = True
    run.font.color.rgb = RGBColor(192, 0, 0)
    run.font.size = Pt(14)
    paragraph.paragraph_format.space_after = Pt(12)
    paragraph.paragraph_format.left_indent = Inches(0.25)
    doc.add_paragraph("Second", style="List Number")
    doc.add_paragraph("Third", style="List Number")
    doc.add_heading("Section", level=1)
    doc.save(path)

    preview = OfficeReader(str(path))
    html = preview.content

    assert preview.default_font_name == "Calibri"
    assert preview.default_font_size_pt == 11
    assert "<b>" in html and "<i>" in html and "<u>" in html
    assert "#c00000" in html.lower()
    assert "margin-left:18pt" in html or "margin-left:18" in html
    assert "1.&nbsp;" in html and "2.&nbsp;" in html
    assert "<h1" in html


def test_docx_table_grid_and_shading(tmp_path):
    path = tmp_path / "table.docx"
    doc = Document()
    table = doc.add_table(rows=2, cols=2)
    table.rows[0].cells[0].text = "Name"
    table.rows[0].cells[1].text = "Value"
    table.rows[1].cells[0].text = "Item"
    table.rows[1].cells[1].text = "42"
    doc.save(path)

    html = OfficeReader(str(path)).content
    assert "tableHeader" in html
    assert "Name" in html and "42" in html