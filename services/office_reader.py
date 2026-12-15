"""Read DOCX and ODT packages into a preview model off the GUI thread."""
from html import escape
from pathlib import Path
import re
from zipfile import ZipFile
try:
    from defusedxml import ElementTree as ET
except ImportError:  # Keep the application usable before optional deps are installed.
    import xml.etree.ElementTree as ET

from PyQt6 import QtCore, QtGui


def numbering_root(document):
    """Read the optional DOCX list definitions without creating a new part."""
    from docx.opc.constants import RELATIONSHIP_TYPE as Rel

    for rel in document.part.rels.values():
        if rel.reltype == Rel.NUMBERING and not rel.is_external:
            return getattr(rel.target_part, "element", None)
    return None


def paragraph_alignment(paragraph, style):
    """Resolve inherited and direction-relative Word alignment without rewriting XML."""
    from docx.oxml.ns import qn

    alignment = rtl = None
    seen = set()
    element = paragraph._p
    while element is not None:
        props = element.find(qn("w:pPr"))
        if props is not None:
            jc = props.find(qn("w:jc"))
            if alignment is None and jc is not None:
                alignment = jc.get(qn("w:val"))
            bidi = props.find(qn("w:bidi"))
            if rtl is None and bidi is not None:
                rtl = bidi.get(qn("w:val"), "1") not in ("0", "false", "off")
        if alignment and (alignment not in ("start", "end") or rtl is not None):
            break
        if style is None or style.style_id in seen:
            break
        seen.add(style.style_id)
        element = style.element
        style = style.base_style
    if alignment in ("start", "end"):
        return "right" if (alignment == "end") != bool(rtl) else "left"
    if alignment in ("both", "distribute", "thaiDistribute"):
        return "justify"
    return alignment if alignment in ("left", "center", "right") else None


def _text(value):
    return escape(value).replace("\n", "<br>").replace("\t", "&nbsp;" * 4)


def _pt(length):
    if length is None:
        return None
    return float(length.pt if hasattr(length, "pt") else length)


def _docx_rgb(color):
    if color is None:
        return None
    rgb = getattr(color, "rgb", None)
    if rgb is None:
        return None
    return f"#{rgb}"


_HIGHLIGHT_CSS = {
    "YELLOW": "#ffff00",
    "BRIGHT_GREEN": "#00ff00",
    "TURQUOISE": "#00ffff",
    "PINK": "#ff00ff",
    "BLUE": "#0000ff",
    "RED": "#ff0000",
    "DARK_BLUE": "#000080",
    "TEAL": "#008080",
    "GREEN": "#008000",
    "VIOLET": "#800080",
    "DARK_RED": "#800000",
    "DARK_YELLOW": "#808000",
    "GRAY_50": "#808080",
    "GRAY_25": "#c0c0c0",
    "BLACK": "#000000",
}


def _docx_highlight(color):
    if color is None:
        return None
    name = getattr(color, "name", None) if not isinstance(color, str) else color
    return _HIGHLIGHT_CSS.get(name)


def _split_page_break(text, page_break):
    return text.split(page_break) if page_break in text else [text]


def _map_page_break(text, page_break, transform):
    return page_break.join(transform(piece) if piece else "" for piece in _split_page_break(text, page_break))


def _roman(number):
    pairs = (
        (1000, "m"), (900, "cm"), (500, "d"), (400, "cd"),
        (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
        (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"),
    )
    remaining = max(0, int(number))
    parts = []
    for value, letters in pairs:
        while remaining >= value:
            parts.append(letters)
            remaining -= value
    return "".join(parts) or "0"


def _table(rows, break_before=False, grid=True):
    html = []
    for index, row in enumerate(rows):
        cells = []
        for cell in row:
            if len(cell) == 2:
                content, span = cell
                is_header, extra = index == 0, ""
            else:
                content, span, is_header, extra = cell
            tag = "th" if is_header or index == 0 else "td"
            shade = "tableHeader" if tag == "th" else "tableStripe" if index % 2 else "tableCell"
            style = f' style="{extra}"' if extra else ""
            cells.append(f'<{tag} class="{shade}" colspan="{span}"{style}>{content}</{tag}>')
        html.append("<tr>" + "".join(cells) + "</tr>")
    page = ' style="page-break-before:always"' if break_before else ""
    return f'<table{page} cellspacing="0" cellpadding="8" width="100%">' + "".join(html) + "</table>"


class OfficeReader:
    def __init__(self, path, *, docx_source=None):
        self.file_path = path
        self.sheet = QtCore.QSizeF(794, 1123)
        self.margins = QtCore.QMarginsF(88, 88, 88, 88)
        self.default_font_name = "Calibri"
        self.default_font_size_pt = 11.0
        self.default_line_height = 1.15
        self.images = []
        self.content = self._docx_html(docx_source) if Path(path).suffix.lower() == ".docx" else self._odt_html()

    def _embedded_image(self, data, width=None, height=None, floating=None):
        buffer = QtCore.QBuffer()
        buffer.setData(data)
        buffer.open(QtCore.QIODevice.OpenModeFlag.ReadOnly)
        reader = QtGui.QImageReader(buffer)
        size = reader.size()
        if not size.isValid() or size.width() * size.height() > 64_000_000:
            return ""
        content_width = self.sheet.width() - self.margins.left() - self.margins.right()
        content_height = self.sheet.height() - self.margins.top() - self.margins.bottom()
        width = width or size.width()
        height = height or size.height()
        factor = min(1.0, content_width / width, content_height / height)
        width, height = max(1, round(width * factor)), max(1, round(height * factor))
        if size.width() > width * 2 or size.height() > height * 2:
            size.scale(width * 2, height * 2, QtCore.Qt.AspectRatioMode.KeepAspectRatio)
            reader.setScaledSize(size)
        image = reader.read()
        if image.isNull():
            return ""
        url = QtCore.QUrl(f"office-image:{len(self.images)}")
        self.images.append((url, image))
        style = f' style="float:{floating}"' if floating else ""
        return f'<img src="{url.toString()}" width="{width}" height="{height}"{style}>'

    def _docx_html(self, source=None):
        from docx import Document
        from docx.oxml.ns import qn
        from docx.oxml.table import CT_Tbl
        from docx.oxml.text.paragraph import CT_P
        from docx.table import Table
        from docx.text.paragraph import Paragraph
        from docx.text.run import Run
        from docx.enum.section import WD_SECTION_START
        from docx.enum.style import WD_STYLE_TYPE
        from docx.enum.text import WD_LINE_SPACING

        page_break = "<!--page-break-->"
        alternate = "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent"
        vml_image = "{urn:schemas-microsoft-com:vml}imagedata"

        def legacy_images(element, part):
            images = []
            for node in element.iter(vml_image):
                relation = part.rels.get(node.get(qn("r:id")))
                if relation is not None and not relation.is_external:
                    images.append(self._embedded_image(relation.target_part.blob))
            return "".join(images)

        def inline_items(container):
            for item in container:
                if item.tag == qn("w:sdt"):
                    content = item.find(qn("w:sdtContent"))
                    if content is not None:
                        yield from inline_items(content)
                elif item.tag in {qn("w:ins"), qn("w:smartTag"), qn("w:customXml")}:
                    yield from inline_items(item)
                else:
                    yield item

        def image_html(drawing, part):
            parts = []
            for frame in drawing:
                if frame.tag not in {qn("wp:inline"), qn("wp:anchor")}:
                    continue
                extent = frame.find(qn("wp:extent"))
                try:
                    width, height = (max(0, int(extent.get(key, 0))) / 9525
                                     for key in ("cx", "cy")) if extent is not None else (0, 0)
                except ValueError:
                    width, height = 0, 0
                floating = None
                wrap = next((frame.find(qn(f"wp:{name}")) for name in
                             ("wrapSquare", "wrapTight", "wrapThrough")
                             if frame.find(qn(f"wp:{name}")) is not None), None)
                if wrap is not None:
                    side = wrap.get("wrapText")
                    align = frame.find(f"{qn('wp:positionH')}/{qn('wp:align')}")
                    offset = frame.find(f"{qn('wp:positionH')}/{qn('wp:posOffset')}")
                    if side in {"left", "right"}:
                        floating = "right" if side == "left" else "left"
                    elif align is not None and align.text in {"right", "left"}:
                        floating = align.text
                    else:
                        try:
                            x = int(offset.text) / 9525 if offset is not None else 0
                        except (TypeError, ValueError):
                            x = 0
                        floating = "right" if x + width / 2 > self.sheet.width() / 2 else "left"
                for node in frame.iter(qn("a:blip")):
                    relation = part.rels.get(node.get(qn("r:embed")))
                    if relation is not None and not relation.is_external:
                        image = self._embedded_image(relation.target_part.blob, width, height, floating)
                        if frame.find(qn("wp:wrapTopAndBottom")) is not None:
                            image = "<br>" + image + "<br>"
                        parts.append(image)
            return "".join(parts)

        inherited = {}

        def inherited_format(paragraph, style, name):
            value = getattr(paragraph.paragraph_format, name)
            if value is not None or style is None:
                return value
            key = style.style_id, name
            if key not in inherited:
                seen = set()
                while style is not None and style.style_id not in seen:
                    seen.add(style.style_id)
                    value = getattr(style.paragraph_format, name)
                    if value is not None:
                        break
                    style = style.base_style
                inherited[key] = value
            return inherited[key]

        def load_num_maps(document):
            maps = {}
            root = numbering_root(document)
            if root is None:
                return maps
            abstract = {}
            for node in root.findall(qn("w:abstractNum")):
                aid = node.get(qn("w:abstractNumId"))
                levels = {}
                for lvl in node.findall(qn("w:lvl")):
                    ilvl = int(lvl.get(qn("w:ilvl"), 0))
                    fmt = lvl.find(qn("w:numFmt"))
                    levels[ilvl] = fmt.get(qn("w:val")) if fmt is not None else "decimal"
                abstract[aid] = levels
            for node in root.findall(qn("w:num")):
                num_id = int(node.get(qn("w:numId")))
                aid_node = node.find(qn("w:abstractNumId"))
                if aid_node is None:
                    continue
                maps[num_id] = abstract.get(aid_node.get(qn("w:val")), {})
            return maps

        def list_marker(paragraph, style_name, list_state, num_maps):
            p_pr = paragraph._p.pPr
            num_pr = p_pr.find(qn("w:numPr")) if p_pr is not None else None
            if num_pr is not None:
                num_node = num_pr.find(qn("w:numId"))
                if num_node is None:
                    return ""
                num_id = int(num_node.get(qn("w:val")))
                if num_id == 0:
                    return ""
                ilvl_node = num_pr.find(qn("w:ilvl"))
                ilvl = int(ilvl_node.get(qn("w:val"))) if ilvl_node is not None else 0
                counters = list_state.setdefault(num_id, {})
                for level in [key for key in list(counters) if key > ilvl]:
                    del counters[level]
                counters[ilvl] = counters.get(ilvl, 0) + 1
                fmt = num_maps.get(num_id, {}).get(ilvl, "decimal")
                value = counters[ilvl]
                if fmt == "bullet":
                    return "•&nbsp;"
                if fmt == "lowerLetter" and 1 <= value <= 26:
                    return f"{chr(96 + value)}.&nbsp;"
                if fmt == "upperLetter" and 1 <= value <= 26:
                    return f"{chr(64 + value)}.&nbsp;"
                if fmt == "lowerRoman":
                    return f"{_roman(value)}.&nbsp;"
                if fmt == "upperRoman":
                    return f"{_roman(value).upper()}.&nbsp;"
                return f"{value}.&nbsp;"
            if style_name.startswith("List Bullet"):
                return "•&nbsp;"
            if style_name.startswith("List Number"):
                key = ("style", style_name)
                list_state[key] = list_state.get(key, 0) + 1
                return f"{list_state[key]}.&nbsp;"
            return ""

        def paragraph_css(paragraph, style):
            css = []
            label = paragraph_alignment(paragraph, style)
            if label:
                css.append(f"text-align:{label}")
            for prop, name in (
                ("space_before", "margin-top"),
                ("space_after", "margin-bottom"),
                ("left_indent", "margin-left"),
                ("right_indent", "margin-right"),
                ("first_line_indent", "text-indent"),
            ):
                points = _pt(inherited_format(paragraph, style, prop))
                if points is None or abs(points) < 0.5:
                    continue
                # Qt's HTML engine stacks huge Word spacing into overlapping lines.
                points = max(-48, min(36, points))
                css.append(f"{name}:{points:g}pt")
            if style is not None and style.name and style.name not in {"Normal", "List Paragraph"}:
                if style.font.size:
                    css.append(f"font-size:{max(8, min(28, style.font.size.pt)):g}pt")
                if style.font.bold:
                    css.append("font-weight:bold")
                if style.font.italic:
                    css.append("font-style:italic")
            return css

        def run_html(run):
            def render_element(element):
                if element.tag == qn("w:t"):
                    return _text(element.text or "")
                elif element.tag == qn("w:tab"):
                    return "&nbsp;" * 4
                elif element.tag in {qn("w:br"), qn("w:cr")}:
                    return page_break if element.get(qn("w:type")) == "page" else "<br>"
                elif element.tag == qn("w:drawing"):
                    return image_html(element, run.part)
                elif element.tag == qn("w:pict"):
                    return legacy_images(element, run.part)
                elif element.tag == alternate:
                    for branch in element:
                        rendered = "".join(render_element(child) for child in branch)
                        if rendered:
                            return rendered
                return ""

            part = "".join(render_element(element) for element in run._r)
            for enabled, tag in ((run.bold is True, "b"), (run.italic is True, "i")):
                if enabled:
                    part = _map_page_break(
                        part, page_break, lambda piece: f"<{tag}>{piece}</{tag}>" if piece else ""
                    )
            if run.underline:
                part = _map_page_break(part, page_break, lambda piece: f"<u>{piece}</u>" if piece else "")
            if run.font.strike:
                part = _map_page_break(part, page_break, lambda piece: f"<s>{piece}</s>" if piece else "")
            if run.font.subscript:
                part = _map_page_break(part, page_break, lambda piece: f"<sub>{piece}</sub>" if piece else "")
            if run.font.superscript:
                part = _map_page_break(part, page_break, lambda piece: f"<sup>{piece}</sup>" if piece else "")
            span_styles = []
            rgb = _docx_rgb(run.font.color)
            if rgb:
                span_styles.append(f"color:{rgb}")
            highlight = _docx_highlight(run.font.highlight_color)
            if highlight:
                span_styles.append(f"background-color:{highlight}")
            if run.font.size:
                span_styles.append(f"font-size:{max(4, min(100, run.font.size.pt)):g}pt")
            if run.font.small_caps:
                span_styles.append("font-variant:small-caps")
            if span_styles:
                style = ";".join(span_styles)
                part = _map_page_break(
                    part, page_break, lambda piece: f'<span style="{style}">{piece}</span>' if piece else ""
                )
            return part

        def link(body, target):
            url = QtCore.QUrl(target)
            bookmark = url.hasFragment() and not url.path() and not url.scheme()
            if bookmark or url.scheme().lower() in {"https", "http", "mailto"}:
                href = escape(target, quote=True)
                return page_break.join(f'<a href="{href}">{piece}</a>' if piece else ""
                                       for piece in body.split(page_break))
            return body

        def field_target(instruction):
            match = re.match(r'^\s*HYPERLINK\s+(?:"([^"]+)"|(\S+))', instruction or "", re.I)
            if not match:
                return ""
            local = re.search(r'\\l\s+"([^"]+)"', instruction, re.I)
            if local:
                return "#" + local[1]
            return match[1] or match[2]

        def paragraph_parts(paragraph):
            parts = []
            instruction = None
            target = ""
            for child in inline_items(paragraph._p):
                if child.tag == qn("w:r"):
                    for flag in child.findall(qn("w:fldChar")):
                        kind = flag.get(qn("w:fldCharType"))
                        if kind == "begin":
                            instruction, target = "", ""
                        elif kind == "separate":
                            target = field_target(instruction)
                            instruction = None
                        elif kind == "end":
                            instruction, target = None, ""
                    if instruction is not None:
                        instruction += "".join(node.text or "" for node in child.findall(qn("w:instrText")))
                    parts.append(link(run_html(Run(child, paragraph)), target))
                elif child.tag in {qn("w:hyperlink"), qn("w:fldSimple")}:
                    body = "".join(run_html(Run(run, paragraph)) for run in inline_items(child) if run.tag == qn("w:r"))
                    if child.tag == qn("w:fldSimple"):
                        parts.append(link(body, field_target(child.get(qn("w:instr")))))
                        continue
                    anchor = child.get(qn("w:anchor"))
                    relation = paragraph.part.rels.get(child.get(qn("r:id")))
                    destination = relation.target_ref if relation is not None and relation.is_external else ""
                    if anchor:
                        destination = destination.split("#", 1)[0] + "#" + anchor
                    parts.append(link(body, destination))
                elif child.tag == qn("w:bookmarkStart"):
                    name = child.get(qn("w:name"))
                    if name:
                        parts.append(f'<a name="{escape(name, quote=True)}">&#8203;</a>')
            return "".join(parts)

        def paragraph_html(paragraph, pending_break, list_state, num_maps):
            style = styles.get(paragraph._p.style, default_style)
            name = (style.name or "") if style else ""
            level = re.fullmatch(r"Heading ([1-6])", name)
            tag = f"h{level[1]}" if level else "h1" if name == "Title" else "p"
            marker = list_marker(paragraph, name, list_state, num_maps)
            text = f"{marker}{paragraph_parts(paragraph)}" if marker else paragraph_parts(paragraph)
            pending_break = pending_break or bool(inherited_format(paragraph, style, "page_break_before"))
            base_css = paragraph_css(paragraph, style)
            html = []
            pieces = text.split(page_break)
            for index, piece in enumerate(pieces):
                if index:
                    if pending_break:
                        html.append('<p style="page-break-before:always">&nbsp;</p>')
                    pending_break = True
                if not piece and len(pieces) > 1:
                    continue
                css = list(base_css)
                if pending_break:
                    css.append("page-break-before:always")
                style_attr = f' style="{";".join(css)}"' if css else ""
                html.append(f"<{tag}{style_attr}>{piece or '&nbsp;'}</{tag}>")
                pending_break = False
            return "".join(html), pending_break

        def row_header(row):
            tr_pr = row._tr.find(qn("w:trPr"))
            return tr_pr is not None and tr_pr.find(qn("w:tblHeader")) is not None

        def cell_style(cell):
            css = []
            tc_pr = cell._tc.tcPr
            if tc_pr is None:
                return ""
            shading = tc_pr.find(qn("w:shd"))
            if shading is not None:
                fill = shading.get(qn("w:fill"))
                if fill and fill.lower() not in {"auto", "ffffff"}:
                    css.append(f"background-color:#{fill}")
            valign = tc_pr.find(qn("w:vAlign"))
            if valign is not None:
                mapping = {"center": "middle", "bottom": "bottom", "top": "top"}
                value = mapping.get(valign.get(qn("w:val")))
                if value:
                    css.append(f"vertical-align:{value}")
            return ";".join(css)

        def table_html(table, pending_break, list_state, num_maps):
            rows = []
            for row in table.rows:
                cells = []
                previous = None
                header = row_header(row)
                for cell in row.cells:
                    if cell._tc is previous:
                        content, span, is_header, extra = cells[-1]
                        cells[-1] = (content, span + 1, is_header, extra)
                    else:
                        cells.append((blocks(cell._tc, cell, list_state=list_state, num_maps=num_maps), 1,
                                      header, cell_style(cell)))
                    previous = cell._tc
                rows.append(cells)
            return _table(rows, pending_break)

        def blocks(container, parent, sections=(), list_state=None, num_maps=None):
            if list_state is None:
                list_state = {}
            parts = []
            pending_break = False
            section_index = 0
            for element in inline_items(container):
                if isinstance(element, CT_P):
                    content, pending_break = paragraph_html(
                        Paragraph(element, parent), pending_break, list_state, num_maps or {}
                    )
                    parts.append(content)
                    if sections and element.find(f"{qn('w:pPr')}/{qn('w:sectPr')}") is not None:
                        section_index += 1
                        if section_index < len(sections):
                            kind = sections[section_index].start_type
                            if kind in {WD_SECTION_START.NEW_PAGE, WD_SECTION_START.EVEN_PAGE, WD_SECTION_START.ODD_PAGE}:
                                pending_break = True
                elif isinstance(element, CT_Tbl):
                    parts.append(table_html(Table(element, parent), pending_break, list_state, num_maps or {}))
                    pending_break = False
            if pending_break:
                parts.append('<p style="page-break-before:always">&nbsp;</p>')
            return "".join(parts)

        doc = Document(source if source is not None else self.file_path)
        list_state = {}
        num_maps = load_num_maps(doc)
        styles = {style.style_id: style for style in doc.styles if style.type == WD_STYLE_TYPE.PARAGRAPH}
        default_style = doc.styles.default(WD_STYLE_TYPE.PARAGRAPH)
        normal = doc.styles["Normal"] if "Normal" in doc.styles else default_style
        if normal is not None:
            if normal.font.name:
                self.default_font_name = normal.font.name
            if normal.font.size:
                self.default_font_size_pt = float(normal.font.size.pt)
            rule = normal.paragraph_format.line_spacing_rule
            spacing = normal.paragraph_format.line_spacing
            if rule is not None and spacing is not None:
                try:
                    if int(rule) == WD_LINE_SPACING.MULTIPLE:
                        self.default_line_height = float(spacing)
                except (TypeError, ValueError):
                    pass
        if not len(doc.sections):
            return blocks(doc.element.body, doc, (), list_state, num_maps)
        section = doc.sections[0]
        width = section.page_width
        height = section.page_height
        if width and height:
            self.sheet = QtCore.QSizeF(
                max(120, min(3000, width.inches * 96)),
                max(120, min(4000, height.inches * 96)),
            )
        dimensions = (section.left_margin, section.top_margin, section.right_margin, section.bottom_margin)
        defaults = (88, 88, 88, 88)
        margins = [max(0, value.inches * 96) if value is not None else default
                   for value, default in zip(dimensions, defaults)]
        for first, second, limit in ((0, 2, self.sheet.width()),
                                     (1, 3, self.sheet.height())):
            if margins[first] + margins[second] >= limit - 48:
                margins[first] = margins[second] = limit * 0.12
        self.margins = QtCore.QMarginsF(*margins)
        return blocks(doc.element.body, doc, doc.sections, list_state, num_maps)

    def _odt_html(self):
        ns = {
            "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
            "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
            "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
            "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
            "fo": "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0",
        }
        def key(prefix, name):
            return f"{{{ns[prefix]}}}{name}"

        def convert(node):
            if node.tag in {key("text", "p"), key("text", "h")}:
                level = node.get(key("text", "outline-level"), "1")
                tag = f"h{level}" if node.tag == key("text", "h") and level in {"1", "2", "3", "4", "5", "6"} else "p"
                before = node.get(key("text", "style-name")) in page_break_styles
                style = ' style="page-break-before:always"' if before else ""
                return f"<{tag}{style}>{_text(''.join(node.itertext()))}</{tag}>"
            if node.tag == key("text", "list"):
                items = [f"<li>{''.join(map(convert, item))}</li>" for item in node]
                return "<ul>" + "".join(items) + "</ul>"
            if node.tag == key("table", "table"):
                return _table([[("".join(map(convert, cell)), 1)
                                for cell in row.findall("table:table-cell", ns)]
                               for row in (node.findall("table:table-header-rows/table:table-row", ns)
                                           + node.findall("table:table-row", ns))])
            return ""

        def read_xml(package, name):
            if package.getinfo(name).file_size > 16 * 1024 * 1024:
                raise ValueError("Документ слишком большой для предпросмотра.")
            data = package.read(name)
            if b"\x00" in data or re.search(br"<!\s*(DOCTYPE|ENTITY)", data, re.I):
                raise ValueError("Неподдерживаемый XML документа.")
            return ET.fromstring(data)

        with ZipFile(self.file_path) as package:
            content = read_xml(package, "content.xml")
            styles = read_xml(package, "styles.xml") if "styles.xml" in package.namelist() else None
        style_roots = [styles, content] if styles is not None else [content]
        page_break_styles = set()
        for root in style_roots:
            for style in root.findall(".//style:style", ns):
                props = style.find("style:paragraph-properties", ns)
                if props is not None and props.get(key("fo", "break-before")) == "page":
                    name = style.get(key("style", "name"))
                    if name:
                        page_break_styles.add(name)
        for root in style_roots:
            page = root.find(".//style:page-layout-properties", ns)
            if page is not None:
                self._apply_odt_page_size(page, key)
                break
        body = content.find("office:body/office:text", ns)
        if body is None:
            raise ValueError("Текст документа не найден.")
        return "".join(map(convert, body))

    def _apply_odt_page_size(self, properties, key):
        def pixels(name, default):
            match = re.fullmatch(r"(\d+(?:\.\d+)?)(cm|mm|in|pt|px)",
                                 properties.get(key("fo", name), ""))
            if not match:
                return default
            units = {"cm": 96 / 2.54, "mm": 96 / 25.4, "in": 96, "pt": 96 / 72, "px": 1}
            return float(match[1]) * units[match[2]]

        width = max(120, min(3000, pixels("page-width", self.sheet.width())))
        height = max(120, min(4000, pixels("page-height", self.sheet.height())))
        default = pixels("margin", 88)
        self.sheet = QtCore.QSizeF(width, height)
        self.margins = QtCore.QMarginsF(
            min(width * 0.4, pixels("margin-left", default)),
            min(height * 0.4, pixels("margin-top", default)),
            min(width * 0.4, pixels("margin-right", default)),
            min(height * 0.4, pixels("margin-bottom", default)),
        )
