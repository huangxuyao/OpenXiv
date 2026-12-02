import re
from collections import deque
from dataclasses import dataclass
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement as WordElement
from docx.oxml.ns import qn
from docx.shared import Inches as WordInches
from docx.shared import Pt as WordPt
from docx.shared import RGBColor as WordColor
from PIL import Image

from ..db import Library
from .mathfmt import latex_to_omml_element, latex_to_unicode, normalize_markdown_math


INK = "17181B"
PAPER = "FAF9F6"
ACCENT = "C84E32"

FENCE = re.compile(r"^(`{3,}|~{3,})")
HEADING = re.compile(r"^(#{1,6})\s+(.+?)(?:\s+#+)?$")
LIST_ITEM = re.compile(r"^([-*+]|\d+[.)])\s+(.+)$")
TABLE_TOKEN = re.compile(r"\\.|\|")
TABLE_ALIGN = re.compile(r":?-+:?")
INLINE = re.compile(
    r"(?P<code>`[^`\n]+`)|(?P<formula>(?<!\\)\$(?![\s$])(?:\\.|[^\\$\n])+(?<!\s)\$(?!\d)|\\\(.+?\\\))"
    r"|(?P<link>!?\[(?P<label>[^\]\n]+)\]\([^)\n]+\))|(?P<strong>\*\*.+?\*\*|__.+?__)"
    r"|(?P<emphasis>\*[^*\n]+\*|(?<!\w)_[^_\n]+_(?!\w))"
)
INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
SPEAKER_NOTE = re.compile(r"^(?:讲者备注|演讲者备注|speaker notes?)(?:\s*[:：]|$)", re.IGNORECASE)
# Match nested page citations in alt text. Inline code is passed through literally.
CROP_REFERENCE = re.compile(
    r"(?P<code>`+[^`\n]*`+)|!\[(?P<caption>(?:\\.|\[[^\]\n]*\]|[^\[\]\n])*)\]\(crop:(?P<id>[\w.-]+)\)"
    r"|\[\[FIGURE:(?P<marker>[\w.-]+)\]\]", re.I,
)


@dataclass(frozen=True)
class Block:
    kind: str
    text: str
    level: int = 0
    rows: tuple[tuple[str, ...], ...] = ()
    alignment: tuple[str, ...] = ()


def _table_cells(line):
    cells, offset = [], 0
    for match in TABLE_TOKEN.finditer(line):
        if match[0] == "|":
            cells.append(line[offset:match.start()])
            offset = match.end()
    if not cells:
        return ()
    if offset < len(line):
        cells.append(line[offset:])
    if line.startswith("|"):
        cells.pop(0)
    return tuple(TABLE_TOKEN.sub(lambda token: "|" if token[0] == r"\|" else token[0], cell.strip()) for cell in cells)


def _table(raw, lines):
    if not lines or "|" not in raw:
        return None
    header = _table_cells(raw.strip())
    alignment = _table_cells(lines[0].strip())
    if not header or len(alignment) != len(header) or not all(TABLE_ALIGN.fullmatch(cell) for cell in alignment):
        return None
    original, rows = [raw, lines.popleft()], [header]
    while lines:
        line = lines[0].strip()
        if "|" not in line or HEADING.match(line) or FENCE.match(line) or LIST_ITEM.match(line) or line.startswith((">", "$$", r"\[")):
            break
        cells = _table_cells(line) or (line,)
        rows.append((cells + ("",) * len(header))[:len(header)])
        original.append(lines.popleft())
    return Block("table", "\n".join(original), rows=tuple(rows), alignment=alignment)


def _blocks(markdown):
    paragraph = []
    lines = deque(INVALID_XML.sub("", markdown).splitlines())
    while lines:
        raw = lines.popleft()
        line = raw.strip()
        fence = FENCE.match(line)
        heading = HEADING.match(line)
        item = LIST_ITEM.match(line)
        formula_end = {"$$": "$$", r"\[": r"\]"}.get(line[:2])
        table = None
        if line and not (fence or heading or item or formula_end or line.startswith(">")):
            table = _table(raw, lines)
            if table is None:
                paragraph.append(line)
                continue
        if paragraph:
            yield Block("paragraph", " ".join(paragraph))
            paragraph.clear()
        if table is not None:
            yield table
        elif fence or formula_end:
            if fence:
                delimiter = fence[1]
                end = re.compile(rf"^{re.escape(delimiter[0])}{{{len(delimiter)},}}$").fullmatch
            else:
                if len(line) > 2 and line.endswith(formula_end):
                    yield Block("formula", line[2:-2].strip())
                    continue
                delimiter = formula_end
                end = lambda candidate: candidate == delimiter
            source = [line[2:].lstrip()] if not fence and line[2:].strip() else []
            while lines:
                content = lines.popleft()
                candidate = content.strip()
                if end(candidate):
                    break
                if not fence and candidate.endswith(delimiter):
                    source.append(content.rstrip()[:-2].rstrip())
                    break
                source.append(content)
            yield Block("code" if fence else "formula", "\n".join(source))
        elif line.startswith(">"):
            quote = [line[1:].lstrip()]
            while lines and lines[0].lstrip().startswith(">"):
                quote.append(lines.popleft().lstrip()[1:].lstrip())
            yield Block("quote", "\n".join(quote))
        elif heading:
            yield Block("heading", heading[2], len(heading[1]))
        elif item:
            kind = "number" if item[1][0].isdigit() else "bullet"
            yield Block(kind, item[2], min((len(raw) - len(raw.lstrip())) // 2, 2))
    if paragraph:
        yield Block("paragraph", " ".join(paragraph))


def _body(markdown):
    blocks = list(_blocks(markdown))
    if blocks and blocks[0].kind == "heading" and blocks[0].level == 1:
        return blocks[1:]
    return blocks


def _inline(text):
    position = 0
    for match in INLINE.finditer(text):
        if match.start() > position:
            yield "text", text[position:match.start()]
        kind = match.lastgroup
        value = match.group()
        if kind == "link":
            yield kind, match["label"]
        else:
            width = 2 if kind == "strong" or value.startswith(r"\(") else 1
            yield kind, value[width:-width]
        position = match.end()
    if position < len(text):
        yield "text", text[position:]


def _plain(text):
    return "".join(value for _, value in _inline(text))


@dataclass
class Figure:
    image: BytesIO
    width: int
    height: int
    id: str
    page: int
    caption: str

    @property
    def label(self):
        return f"P.{self.page} · {self.caption}" if self.caption else f"P.{self.page}"

    def fit(self, width, height):
        scale = min(width / self.width, height / self.height)
        return self.width * scale, self.height * scale


def _figures(crop_items, library, paper_id):
    for crop in crop_items:
        data = BytesIO(library.png(paper_id, crop["id"]).read_bytes())
        with Image.open(data) as image:
            width, height = image.size
        data.seek(0)
        caption = INVALID_XML.sub("", (crop.get("caption") or "")).strip()
        yield Figure(data, width, height, crop["id"], crop["page"], caption)


def _serialized(package):
    output = BytesIO()
    package.save(output)
    return output.getvalue()


def _word_math(paragraph, expr, *, display=False):
    element = latex_to_omml_element(expr, display=display)
    if element is not None:
        paragraph._p.append(element)
    else:
        run = paragraph.add_run(latex_to_unicode(expr))
        run.font.name = "Cambria Math"
        run.italic = True


def _word_inline(paragraph, text, *, bold=False, italic=False):
    for kind, value in _inline(text):
        if kind == "formula":
            _word_math(paragraph, value)
        elif kind in {"strong", "emphasis"}:
            _word_inline(paragraph, value, bold=bold or kind == "strong", italic=italic or kind == "emphasis")
        else:
            run = paragraph.add_run(value)
            if bold:
                run.bold = True
            if italic:
                run.italic = True
            if kind == "code":
                run.font.name = "Consolas"


def _word_table(doc, block, figures, embedded):
    table = doc.add_table(rows=0, cols=len(block.alignment), style="Table Grid")
    table.autofit = False
    section = doc.sections[-1]
    width = section.page_width - section.left_margin - section.right_margin
    tbl_width = table._tbl.tblPr.find(qn("w:tblW"))
    tbl_width.set(qn("w:type"), "dxa")
    tbl_width.set(qn("w:w"), str(round(width / 635)))
    borders = WordElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        line = WordElement(f"w:{edge}")
        line.set(qn("w:val"), "single")
        line.set(qn("w:sz"), "4")
        line.set(qn("w:color"), "DDDAD3")
        borders.append(line)
    table._tbl.tblPr.insert_element_before(borders, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook")

    alignments = []
    for marker in block.alignment:
        if marker.startswith(":") and marker.endswith(":"):
            alignments.append(WD_ALIGN_PARAGRAPH.CENTER)
        elif marker.endswith(":"):
            alignments.append(WD_ALIGN_PARAGRAPH.RIGHT)
        else:
            alignments.append(WD_ALIGN_PARAGRAPH.LEFT)
    for index, values in enumerate(block.rows):
        row = table.add_row()
        heading = index == 0
        if heading:
            row._tr.get_or_add_trPr().append(WordElement("w:tblHeader"))
        for cell, text, alignment in zip(row.cells, values, alignments):
            _word_content(cell, text, figures, embedded, initial=cell.paragraphs[0], bold=heading,
                          alignment=alignment, max_width=max(.1, cell.width.inches - .18))
            if heading:
                shade = WordElement("w:shd")
                shade.set(qn("w:fill"), "F5F4F0")
                cell._tc.get_or_add_tcPr().insert_element_before(shade, "w:noWrap", "w:tcMar", "w:textDirection", "w:vAlign")


def export_docx(title: str, markdown: str, crop_items, library: Library, paper_id: str) -> bytes:
    doc = Document()
    title = INVALID_XML.sub("", title)
    doc.core_properties.title = title[:255]
    doc.core_properties.author = "OpenXiv"
    section = doc.sections[0]
    section.left_margin = section.right_margin = WordInches(.95)
    section.top_margin = section.bottom_margin = WordInches(.85)
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = WordPt(11)
    normal.font.color.rgb = WordColor.from_string(INK)
    normal.paragraph_format.line_spacing = 1.2
    normal.paragraph_format.space_after = WordPt(8)
    style = doc.styles["Title"]
    style.font.name = "Georgia"
    style.font.size = WordPt(30)
    style.font.color.rgb = WordColor.from_string(INK)
    for level in range(1, 6):
        style = doc.styles[f"Heading {level}"]
        style.font.color.rgb = WordColor.from_string(ACCENT if level == 1 else INK)
    for name in ("Normal", "Title", *(f"Heading {i}" for i in range(1, 10))):
        fonts = doc.styles[name].element.get_or_add_rPr().rFonts
        if fonts is None:
            fonts = doc.styles[name].element.rPr.get_or_add_rFonts()
        fonts.attrib.pop(qn("w:eastAsiaTheme"), None)
        fonts.set(qn("w:eastAsia"), "PingFang SC")
    _word_inline(doc.add_paragraph(style="Title"), title)
    figures = {figure.id: figure for figure in _figures(crop_items, library, paper_id)}
    embedded = set()

    for block in _body(normalize_markdown_math(markdown)):
        if block.kind == "table":
            _word_table(doc, block, figures, embedded)
        elif block.kind == "formula":
            paragraph = doc.add_paragraph()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            _word_math(paragraph, block.text, display=True)
        elif block.kind == "code":
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = WordInches(.24)
            run = paragraph.add_run(block.text)
            run.font.name = "Consolas"
            run.font.size = WordPt(10)
        else:
            style = {"bullet": "List Bullet", "number": "List Number"}.get(block.kind)
            if style and block.level:
                style += f" {block.level + 1}"
            if block.kind == "heading":
                style = f"Heading {max(1, block.level - 1)}"
            _word_content(doc, block.text, figures, embedded, style=style, quote=block.kind == "quote")

    remaining = [figure for figure in figures.values() if figure.id not in embedded]
    if remaining:
        doc.add_heading("附图" if re.search(r"[\u3400-\u9fff]", title + markdown) else "Figures", level=1)
        for figure in remaining:
            _word_picture(doc, doc.add_paragraph(), figure, "", 6.2)
    return _serialized(doc)


def _word_picture(container, paragraph, figure, caption, max_width):
    width, height = figure.fit(min(max_width, figure.width / 96), 5.8)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.keep_with_next = True
    figure.image.seek(0)
    paragraph.add_run().add_picture(figure.image, WordInches(width), WordInches(height))
    label = caption if re.search(r"\bP\.\s*\d+", caption, re.I) else (
        f"P.{figure.page} · {caption}" if caption else figure.label
    )
    paragraph = container.add_paragraph(style="Caption")
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _word_inline(paragraph, label, italic=True)


def _word_content(container, text, figures, embedded, *, style=None, quote=False, initial=None,
                  bold=False, alignment=None, max_width=6.2):
    for kind, value, caption in _figure_parts(text):
        if kind == "figure" and value in figures:
            paragraph = initial if initial is not None else container.add_paragraph()
            _word_picture(container, paragraph, figures[value], caption, max_width)
            embedded.add(value)
        else:
            content = caption if kind == "figure" else value
            if not content.strip():
                continue
            paragraph = initial if initial is not None else container.add_paragraph(style=style)
            if alignment is not None:
                paragraph.alignment = alignment
                paragraph.paragraph_format.space_before = WordPt(4)
                paragraph.paragraph_format.space_after = WordPt(4)
            if quote:
                _style_quote(paragraph)
            _word_inline(paragraph, content.strip(), bold=bold)
        initial = None


def _style_quote(paragraph):
    paragraph.paragraph_format.left_indent = WordInches(.2)
    paragraph.paragraph_format.right_indent = WordInches(.15)
    props = paragraph._p.get_or_add_pPr()
    borders = WordElement("w:pBdr")
    left = WordElement("w:left")
    for key, value in (("val", "single"), ("sz", "12"), ("color", ACCENT), ("space", "8")):
        left.set(qn("w:" + key), value)
    borders.append(left)
    props.insert_element_before(borders, "w:shd", "w:spacing", "w:ind")
    shade = WordElement("w:shd")
    shade.set(qn("w:fill"), PAPER)
    props.insert_element_before(shade, "w:spacing", "w:ind")


def _figure_parts(text):
    """Yield consecutive text/figure spans without interpreting inline code."""
    start = 0
    for match in CROP_REFERENCE.finditer(text):
        if match["code"]:
            continue
        if start < match.start():
            yield "text", text[start:match.start()], ""
        yield "figure", match["id"] or match["marker"], match["caption"] or ""
        start = match.end()
    if start < len(text):
        yield "text", text[start:], ""


def export_pptx(title: str, markdown: str, crop_items, library: Library, paper_id: str, *, deck=None) -> bytes:
    from .pptx_builder import build_pptx

    return build_pptx(title, markdown, crop_items, library, paper_id, deck=deck)


def _asset_names(crop_items):
    names = {}
    for index, crop in enumerate(crop_items, 1):
        safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", crop["id"])
        names[crop["id"]] = f"assets/fig_{index}_{safe_id}.png"
    return names


def _portable_markdown(title, markdown, crop_items, assets):
    crops = {crop["id"]: crop for crop in crop_items}
    placed = set()

    def reference(crop_id, caption):
        crop = crops.get(crop_id)
        if not crop:
            return caption
        placed.add(crop_id)
        label = caption or crop.get("caption") or f"P.{crop['page']}"
        if assets:
            # Bracketed page citations are valid nested Markdown alt text.
            return f"![{label}]({assets[crop_id]})"
        return f"*{label}*"  # A standalone .md has no companion assets directory.

    lines = []
    fence = ""
    for line in normalize_markdown_math(markdown).splitlines(keepends=True):
        marker = FENCE.match(line.lstrip())
        if fence:
            if line.strip() == fence or (line.strip().startswith(fence) and set(line.strip()) == {fence[0]}):
                fence = ""
            lines.append(line)
        elif marker:
            fence = marker[1]
            lines.append(line)
        else:
            lines.append("".join(reference(value, caption) if kind == "figure" else value
                                 for kind, value, caption in _figure_parts(line)))
    body = "".join(lines)
    appendix = [reference(crop_id, "") for crop_id in crops if crop_id not in placed]
    if appendix:
        heading = "附图" if re.search(r"[\u3400-\u9fff]", title + body) else "Figures"
        body = body.rstrip() + f"\n\n## {heading}\n\n" + "\n\n".join(appendix) + "\n"
    return body


def export_markdown(title: str, markdown: str, crop_items) -> bytes:
    return _portable_markdown(title, markdown, crop_items, {}).encode("utf-8")


def export_markdown_bundle(title: str, markdown: str, crop_items, library: Library, paper_id: str) -> bytes:
    crops = list(crop_items)
    assets = _asset_names(crops)
    safe_title = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', "-", title)
    safe_title = re.sub(r"\s+", " ", safe_title).encode("utf-8")[:220].decode("utf-8", "ignore")
    safe_title = safe_title.strip(" .-") or "paper-archive"
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(safe_title + ".md", _portable_markdown(title, markdown, crops, assets))
        for crop_id, asset in assets.items():
            archive.writestr(asset, library.png(paper_id, crop_id).read_bytes())
    return output.getvalue()
