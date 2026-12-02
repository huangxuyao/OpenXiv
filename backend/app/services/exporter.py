import re
from collections import deque
from dataclasses import dataclass
from io import BytesIO
from unicodedata import east_asian_width

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement as WordElement
from docx.oxml.ns import qn
from docx.shared import Inches as WordInches
from docx.shared import Pt as WordPt
from docx.shared import RGBColor as WordColor
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor as SlideColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_AUTO_SIZE, MSO_VERTICAL_ANCHOR, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from ..db import Library


INK = "17181B"
OBSIDIAN = "111214"
PAPER = "FAF9F6"
WHITE = "FFFFFF"
ACCENT = "C84E32"
DARK_ACCENT = "D95F43"
MUTED = "5C626E"
SLIDE_WIDTH = 40 / 3
SLIDE_HEIGHT = 7.5

FENCE = re.compile(r"^(`{3,}|~{3,})")
HEADING = re.compile(r"^(#{1,6})\s+(.+?)(?:\s+#+)?$")
LIST_ITEM = re.compile(r"^([-*+]|\d+[.)])\s+(.+)$")
TABLE_TOKEN = re.compile(r"\\.|\|")
TABLE_ALIGN = re.compile(r":?-+:?")
INLINE = re.compile(
    r"(?P<code>`[^`\n]+`)|(?P<formula>(?<!\\)\$[^$\n]+\$|\\\(.+?\\\))"
    r"|(?P<link>!?\[(?P<label>[^\]\n]+)\]\([^)\n]+\))|(?P<strong>\*\*.+?\*\*|__.+?__)"
    r"|(?P<emphasis>\*[^*\n]+\*|(?<!\w)_[^_\n]+_(?!\w))"
)
INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
SPEAKER_NOTE = re.compile(r"^(?:讲者备注|演讲者备注|speaker notes?)(?:\s*[:：]|$)", re.IGNORECASE)
WRAP_TOKEN = re.compile(r"[!-~]+|[^\S\n]+|.")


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
        if not line or HEADING.match(line) or FENCE.match(line) or LIST_ITEM.match(line) or line.startswith((">", "$$", r"\[")):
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
        if line and not (fence or heading or item or formula_end):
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
        caption = INVALID_XML.sub("", crop["caption"]).strip()
        yield Figure(data, width, height, crop["page"], caption)


def _serialized(package):
    output = BytesIO()
    package.save(output)
    return output.getvalue()


def _word_inline(paragraph, text, *, bold=False):
    for kind, value in _inline(text):
        run = paragraph.add_run(value)
        if bold or kind == "strong":
            run.bold = True
        if kind in {"code", "formula"}:
            run.font.name = "Consolas"
        elif kind == "emphasis":
            run.italic = True


def _word_table(doc, block):
    table = doc.add_table(rows=0, cols=len(block.alignment), style="Table Grid")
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
            paragraph = cell.paragraphs[0]
            paragraph.alignment = alignment
            paragraph.paragraph_format.space_before = WordPt(4)
            paragraph.paragraph_format.space_after = WordPt(4)
            _word_inline(paragraph, text, bold=heading)
            if heading:
                shade = WordElement("w:shd")
                shade.set(qn("w:fill"), PAPER)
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
    doc.add_paragraph(title, "Title")

    for block in _body(markdown):
        if block.kind == "table":
            _word_table(doc, block)
            continue
        if block.kind == "heading":
            paragraph = doc.add_heading(level=max(1, block.level - 1))
        else:
            styles = {"bullet": "List Bullet", "number": "List Number"}
            style = styles.get(block.kind)
            if style and block.level:
                style += f" {block.level + 1}"
            paragraph = doc.add_paragraph(style=style)
        if block.kind in {"code", "formula"}:
            paragraph.paragraph_format.left_indent = WordInches(.24)
            run = paragraph.add_run(block.text)
            run.font.name = "Consolas"
            run.font.size = WordPt(10)
            if block.kind == "formula":
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            continue
        _word_inline(paragraph, block.text)

    for index, figure in enumerate(_figures(crop_items, library, paper_id)):
        if index == 0:
            doc.add_heading("截图", level=1)
        width, height = figure.fit(min(6.5, figure.width / 96), 5.8)
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.keep_with_next = True
        paragraph.add_run().add_picture(figure.image, WordInches(width), WordInches(height))
        caption = doc.add_paragraph(figure.label, "Caption")
        caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    return _serialized(doc)


def _slide(deck, background):
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = SlideColor.from_string(background)
    return slide


def _rectangle(slide, box, color, stroke=None):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, *(Inches(value) for value in box))
    shape.fill.solid()
    shape.fill.fore_color.rgb = SlideColor.from_string(color)
    if stroke:
        shape.line.color.rgb = SlideColor.from_string(stroke)
        shape.line.width = Pt(.6)
    else:
        shape.line.fill.background()


def _text_frame(slide, box, *, vertical=MSO_VERTICAL_ANCHOR.TOP):
    frame = slide.shapes.add_textbox(*(Inches(value) for value in box)).text_frame
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
    frame.vertical_anchor = vertical
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    return frame


def _text(slide, box, text, size, color=INK, *, font="Calibri", bold=False, center=False,
          vertical=MSO_VERTICAL_ANCHOR.TOP):
    frame = _text_frame(slide, box, vertical=vertical)
    line = frame.paragraphs[0]
    line.text = text.replace("\n", "\v")
    line.font.name = font
    line.font.size = Pt(size)
    line.font.bold = bold
    line.font.color.rgb = SlideColor.from_string(color)
    if center:
        line.alignment = PP_ALIGN.CENTER


def _speaker_notes(slide, blocks):
    lines = []
    for block in blocks:
        if block.kind == "heading":
            lines.append("#" * block.level + " " + block.text)
        elif block.kind in {"bullet", "number"}:
            marker = "- " if block.kind == "bullet" else "1. "
            lines.append("  " * block.level + marker + block.text)
        elif block.kind in {"code", "formula"}:
            marker = "```" if block.kind == "code" else "$$"
            lines.append(f"{marker}\n{block.text}\n{marker}")
        else:
            lines.append(block.text)
    if lines:
        slide.notes_slide.notes_text_frame.text = "\n\n".join(lines)


def _line_count(text, size, width):
    columns = width * 72 / (size * .57)
    total = 0
    for line in text.split("\n"):
        used = 0
        total += 1
        for token in WRAP_TOKEN.findall(line):
            length = sum(2 if east_asian_width(char) in {"W", "F"} else 1 for char in token)
            if used and used + length > columns:
                total += 1
                used = 0
            if length > columns:
                extra = int(length // columns)
                total += extra
                length -= extra * columns
            used += length
    return total


def _section_content(blocks):
    notes = False
    for block in blocks:
        if block.kind == "table":
            if not notes:
                yield block, "\n".join(" · ".join(_plain(cell) for cell in row if cell) for row in block.rows)
            continue
        text = block.text if block.kind in {"code", "formula"} else _plain(block.text)
        if block.kind == "heading":
            notes = False
        if block.kind not in {"code", "formula"} and SPEAKER_NOTE.match(text):
            notes = True
        if not notes:
            yield block, text


def _preview_prefix(text, size, space):
    lower, upper = 0, len(text)
    while lower < upper:
        end = (lower + upper + 1) // 2
        if _line_count(text[:end] + "…", size, 10.8) * size * 1.18 + 8 <= space:
            lower = end
        else:
            upper = end - 1
    return text[:lower].rstrip() + "…" if lower else ""


def _section_slide(deck, title, blocks):
    slide = _slide(deck, PAPER)
    _text(slide, (.78, .52, 11.8, 1.18), _plain(title), 35, font="Georgia")
    _rectangle(slide, (.8, 1.76, 11.73, .014), "DDDAD3")
    _rectangle(slide, (.8, 1.76, .56, .025), ACCENT)
    if not blocks:
        return
    _speaker_notes(slide, blocks)
    content = list(_section_content(blocks))
    if not content:
        return
    frame = _text_frame(slide, (.85, 2.05, 11.63, 4.8))
    available = 4.8 * 72

    def height(text, size):
        return _line_count(text, size, 10.8) * size * 1.18 + 8

    size = 16
    for candidate in (23, 20, 18):
        if sum(height(text, candidate) for _, text in content) <= available:
            size = candidate
            break
    truncated = sum(height(text, size) for _, text in content) > available
    if truncated:
        available -= height("详细内容见演讲者备注", size)
    used = 0
    for index, (block, text) in enumerate(content):
        if used + height(text, size) > available:
            text = _preview_prefix(text, size, available - used)
            if not text:
                break
        line = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        line.font.color.rgb = SlideColor.from_string(INK)
        line.font.size = Pt(size)
        line.font.name = "Calibri"
        line.space_after = Pt(8)
        line.text = text.replace("\n", "\v")
        used += height(text, size)
        if block.kind in {"code", "formula"}:
            line.font.name = "Consolas"
        elif block.kind == "heading":
            line.font.bold = True
        else:
            properties = line._p.get_or_add_pPr()
            properties.set("marL", str(Inches(.28 + .24 * block.level)))
            properties.set("indent", str(-Inches(.23)))
            bullet = OxmlElement("a:buChar")
            bullet.set("char", "•")
            properties.insert_element_before(bullet, "a:tabLst", "a:defRPr", "a:extLst")
    if truncated:
        line = frame.add_paragraph() if frame.text else frame.paragraphs[0]
        line.text = "详细内容见演讲者备注"
        line.font.name = "Calibri"
        line.font.size = Pt(size)
        line.font.color.rgb = SlideColor.from_string(MUTED)


def _figure_slide(deck, figure):
    slide = _slide(deck, OBSIDIAN)
    portrait = figure.width / figure.height < .9
    panel = (.8, .72, 7.04, 6.06) if portrait else (.8, .66, 11.73, 5.52)
    _rectangle(slide, panel, WHITE, "3E3B39")
    x, y, width, height = panel
    picture_width, picture_height = figure.fit(width - .28, height - .28)
    picture = slide.shapes.add_picture(
        figure.image, Inches(x + (width - picture_width) / 2), Inches(y + (height - picture_height) / 2),
        Inches(picture_width), Inches(picture_height),
    )
    picture.name = figure.label
    if portrait:
        _rectangle(slide, (8.23, 2.25, .53, .025), DARK_ACCENT)
        _text(slide, (8.23, 2.48, 4.25, .32), f"P.{figure.page}", 15, DARK_ACCENT, bold=True)
        _text(slide, (8.23, 3.03, 4.25, 3.4), figure.caption, 24, PAPER, font="Georgia")
    else:
        _text(slide, (.92, 6.37, 11.49, .56), figure.label, 17, PAPER, center=True)
    slide.notes_slide.notes_text_frame.text = figure.label


def export_pptx(title: str, markdown: str, crop_items, library: Library, paper_id: str) -> bytes:
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(SLIDE_WIDTH), Inches(SLIDE_HEIGHT)
    title = INVALID_XML.sub("", title)
    deck.core_properties.title = title[:255]
    deck.core_properties.author = "OpenXiv"
    cover = _slide(deck, OBSIDIAN)
    _rectangle(cover, (.82, 1.23, .72, .04), DARK_ACCENT)
    _text(cover, (.8, 1.7, 11.45, 3.55), title, 48, PAPER, font="Georgia", vertical=MSO_VERTICAL_ANCHOR.MIDDLE)
    paper = library.get(paper_id)
    paper_title = INVALID_XML.sub("", paper["title"])
    if paper_title and paper_title != title:
        _text(cover, (.84, 5.52, 11.5, .62), paper_title, 20, PAPER)
    if paper["arxiv_id"]:
        _text(cover, (.84, 6.31, 11.5, .4), f"arXiv:{paper['arxiv_id']}", 17, DARK_ACCENT, font="Consolas")

    introduction, sections = [], []
    for block in _body(markdown):
        if block.kind == "heading" and block.level == 2:
            sections.append((block.text, []))
        else:
            (sections[-1][1] if sections else introduction).append(block)
    if sections:
        _speaker_notes(cover, introduction)
    elif introduction:
        sections.append(("归档正文", introduction))
    for heading, content in sections:
        _section_slide(deck, heading, content)
    for figure in _figures(crop_items, library, paper_id):
        _figure_slide(deck, figure)
    return _serialized(deck)
