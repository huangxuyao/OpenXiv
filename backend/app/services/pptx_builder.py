"""Normalize academic slide drafts and render editable, widescreen PowerPoint presentations."""

import json
import re
from unicodedata import east_asian_width

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from .exporter import INVALID_XML, SPEAKER_NOTE, _body, _figure_parts, _figures, _inline, _plain, _serialized
from .mathfmt import latex_to_unicode, normalize_markdown_math, sanitize_latex


LAYOUTS = {"hero_stats", "split_figure_left", "split_figure_right", "top_figure_takeaways",
           "two_column", "key_table", "method_steps", "takeaways"}
CJK = re.compile(r"[\u3400-\u9fff]")
PAGE = re.compile(r"\[\s*P\.\s*(\d+)\s*\]", re.I)
WHITE, DARK, SLATE = "FFFFFF", "111318", "1A1D24"
STONE, LINE, INK, MUTED = "F5F4F0", "E5E2DA", "16181D", "5C626E"
ACCENT, BRIGHT, LIGHT = "C84E32", "DF6246", "BBC0CA"
WIDTH, HEIGHT = 40 / 3, 7.5
MARGIN, AREA = .65, 12.03


def _string(value):
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return INVALID_XML.sub("", str(value)).strip()
    return ""


def _list(value):
    return value if isinstance(value, list) else []


def _point(value):
    if isinstance(value, dict):
        return {"lead": _string(value.get("lead")), "text": _string(value.get("text"))}
    text = _string(value)
    lead = re.match(r"^\*\*(.+?)\*\*\s*[:：—–-]?\s*(.*)$", text)
    return {"lead": lead[1].rstrip(":："), "text": lead[2]} if lead else {"lead": "", "text": text}


def _joined(point):
    return " · ".join(v for v in (point["lead"], point["text"]) if v)


def _join_notes(*pieces):
    return "\n\n".join(dict.fromkeys(piece for piece in pieces if piece))


def _action_title(title):
    return title.rstrip("。.!！ ").strip()


def _citation(paper):
    authors = paper.get("authors") or ""
    if isinstance(authors, list):
        authors = ", ".join(_string(author) for author in authors)
    arxiv = _string(paper.get("arxiv_id"))
    return "  ·  ".join(v for v in (_string(authors), _string(paper.get("venue")), f"arXiv:{arxiv}" if arxiv else "") if v)


def _normalize_slide(raw, index, crops):
    title = _string(raw.get("title")) or f"Slide {index}"
    bullets = [point for value in _list(raw.get("bullets")) if any((point := _point(value)).values())]
    metrics = []
    for metric in _list(raw.get("metrics")):
        if isinstance(metric, dict) and _string(metric.get("value")):
            metrics.append({key: _string(metric.get(key)) for key in ("value", "label", "delta")})
    columns = []
    for column in _list(raw.get("columns")):
        if isinstance(column, dict):
            columns.append({"heading": _string(column.get("heading")),
                            "items": [s for item in _list(column.get("items")) if (s := _string(item))]})
    table = raw.get("table")
    table = table if isinstance(table, dict) else {}
    headers = [_string(cell) for cell in _list(table.get("headers"))]
    rows = [[_string(cell) for cell in (row + [""] * len(headers))[:len(headers)]]
            for row in _list(table.get("rows")) if isinstance(row, list)]
    figure = crops.get(_string(raw.get("figure_id")))
    caption = _string(raw.get("figure_caption"))
    if figure:
        caption = caption or _string(figure.get("caption"))
        if figure.get("page") and not PAGE.search(caption):
            caption = f"{caption} [P.{figure['page']}]".strip()
    layout = _string(raw.get("layout"))
    if layout not in LAYOUTS:
        layout = "key_table" if headers else "hero_stats" if metrics else "two_column"
    overflow = [_joined(p) for p in bullets[4:]]
    overflow.extend(" · ".join(m.values()) for m in metrics[4:])
    overflow.extend("\n".join([c["heading"], *c["items"]]) for c in columns[3:])
    action = _action_title(title)
    if action != title.rstrip("。.!！ "):
        action = _action_title(_clean(title))
    notes = _join_notes(_string(raw.get("speaker_notes")), title if action != title.rstrip("。.!！ ") else "", *overflow)
    return {
        "layout": layout, "kicker": _string(raw.get("kicker")), "title": action,
        "summary": _string(raw.get("summary")), "figure_id": figure["id"] if figure else None,
        "figure_caption": caption, "bullets": bullets[:4], "metrics": metrics[:4],
        "columns": columns[:3], "formula": _unframe_math(_string(raw.get("formula"))),
        "table": {"headers": headers, "rows": rows} if headers else {}, "speaker_notes": notes,
    }


def _attach_crops(slides, crops):
    placed = {s["figure_id"] for s in slides}
    # Compute provenance before adding figures, so a caption never causes a spurious match.
    pages = [set(PAGE.findall(json.dumps(s, ensure_ascii=False))) for s in slides]
    for crop_id, crop in crops.items():
        if crop_id in placed:
            continue
        page = str(crop.get("page", ""))
        matching = [s for s, cites in zip(slides, pages) if page in cites]
        target = next((s for s in matching if not s["figure_id"] and s["layout"] != "takeaways"), None)
        caption = _string(crop.get("caption"))
        if target is None:
            source = matching[0] if matching else {}
            target = _normalize_slide({
                "title": source.get("title") or caption or f"Figure · P.{page}",
                "layout": "split_figure_left", "bullets": source.get("bullets", []),
            }, len(slides) + 1, crops)
            # Keep an authored conclusion last.
            closing = bool(slides and slides[-1]["layout"] == "takeaways")
            slides.insert(len(slides) - int(closing), target)
            pages.insert(len(pages) - int(closing), set())
        target["figure_id"] = crop_id
        target["figure_caption"] = caption if PAGE.search(caption) else f"{caption} [P.{page}]".strip()


def parse_slide_deck(raw_text: str | dict, fallback_title: str, crop_items: list[dict], paper: dict | None = None) -> dict:
    """Parse a JSON object, optionally surrounded by a Markdown fence or LLM prose."""
    raw = raw_text
    if isinstance(raw, str):
        # Start at the first object. raw_decode permits prose or a closing fence after it.
        start = raw.find("{")
        if start < 0:
            raise ValueError("Slide deck must contain a JSON object")
        raw, _ = json.JSONDecoder().raw_decode(raw[start:])
    if not isinstance(raw, dict) or not isinstance(raw.get("slides"), list) or not raw["slides"]:
        raise ValueError("Slide deck requires a non-empty slides array")
    if not all(isinstance(s, dict) for s in raw["slides"]):
        raise ValueError("Each slide must be an object")
    paper = paper or {}
    crops = {crop["id"]: crop for crop in crop_items}
    slides = [_normalize_slide(s, i, crops) for i, s in enumerate(raw["slides"], 1)]
    _attach_crops(slides, crops)
    return {"title": _string(paper.get("title")) or _string(raw.get("title")) or fallback_title,
            "subtitle": _string(raw.get("subtitle")), "authors": _string(raw.get("authors")) or _citation(paper),
            "slides": slides}


def _table_lines(table):
    def row(cells):
        return "| " + " | ".join(cell.replace("|", r"\|").replace("\n", " ") for cell in cells) + " |"
    return [row(table["headers"]), row(["---"] * len(table["headers"])), *(row(r) for r in table["rows"])]


def deck_to_markdown(deck: dict) -> str:
    lines = ["# " + deck["title"]]
    lines.extend(v for v in (deck.get("subtitle"), deck.get("authors")) if v)
    for s in deck["slides"]:
        lines.append("## " + s["title"])
        lines.extend(v for v in (s.get("kicker"), s.get("summary")) if v)
        if s.get("figure_id"):
            lines.append(f"![{s.get('figure_caption', '')}](crop:{s['figure_id']})")
        for metric in s.get("metrics", []):
            lines.append("- " + " · ".join(v for v in metric.values() if v))
        for p in s.get("bullets", []):
            point = _point(p)
            lines.append("- " + (f"**{point['lead']}** " if point["lead"] else "") + point["text"])
        for col in s.get("columns", []):
            lines.append("### " + col["heading"] + "\n\n" + "\n".join("- " + item for item in col["items"]))
        if s.get("formula"):
            lines.append(f"$$\n{s['formula']}\n$$")
        if s.get("table"):
            lines.append("\n".join(_table_lines(s["table"])))
        if s.get("speaker_notes"):
            lines.append("### Speaker notes\n\n" + s["speaker_notes"])
    return "\n\n".join(lines).strip() + "\n"


def _markdown_section(heading, blocks, crop_ids):
    points, figures, tables, formulas, notes = [], [], [], [], []
    in_notes = False
    for block in blocks:
        plain = _plain(block.text).strip()
        label = SPEAKER_NOTE.match(plain)
        if label:
            in_notes = True
            notes.append(plain[label.end():].strip())
            continue
        if block.kind == "heading":
            in_notes = False
        if in_notes:
            notes.append(block.text)
        elif block.kind == "table":
            cells = []
            for row in block.rows:
                cell_row = []
                for cell in row:
                    parts = []
                    for kind, value, caption in _figure_parts(cell):
                        if kind == "figure" and value in crop_ids:
                            figures.append((value, caption))
                        parts.append(caption if kind == "figure" else value)
                    cell_row.append("".join(parts))
                cells.append(cell_row)
            tables.append({"headers": cells[0], "rows": cells[1:]})
            notes.append(block.text)
        elif block.kind == "formula":
            formulas.append(block.text)
        elif block.kind == "code":
            notes.append(f"```\n{block.text}\n```")
        else:
            for kind, value, caption in _figure_parts(block.text):
                if kind == "figure":
                    if value in crop_ids:
                        figures.append((value, caption))
                elif value.strip():
                    points.append(_point(value.strip()))
    # Additional referenced figures, equations and tables remain attached to the same section.
    count = max(1, len(figures), len(tables), len(formulas))
    for i in range(count):
        figure_id, caption = figures[i] if i < len(figures) else (None, "")
        yield {
            "title": heading, "bullets": points, "figure_id": figure_id, "figure_caption": caption,
            "formula": formulas[i] if i < len(formulas) else "", "table": tables[i] if i < len(tables) else {},
            "layout": "key_table" if i < len(tables) else (
                "takeaways" if re.search(r"takeaways?|conclusions?|结论|总结", heading, re.I) else "two_column"
            ),
            "speaker_notes": _join_notes(*notes),
        }


def markdown_to_slide_deck(title: str, markdown: str, crop_items: list[dict], paper: dict | None = None) -> dict:
    intro, sections = [], []
    for block in _body(normalize_markdown_math(markdown)):
        if block.kind == "heading" and block.level == 2:
            sections.append((block.text, []))
        else:
            (sections[-1][1] if sections else intro).append(block)
    crop_ids = {crop["id"] for crop in crop_items}
    introductory = "Overview" if not CJK.search(markdown) else "概览"
    cover_notes = ""
    if not sections:
        sections.append((introductory, intro))
    elif any(b.kind in {"formula", "table"} or any(k == "figure" for k, _, _ in _figure_parts(b.text)) for b in intro):
        sections.insert(0, (introductory, intro))
    else:
        cover_notes = _join_notes(*(b.text for b in intro))
    slides = [slide for heading, blocks in sections for slide in _markdown_section(heading, blocks, crop_ids)]
    deck = parse_slide_deck({
        "title": title, "subtitle": title if paper and paper.get("title") != title else "",
        "slides": slides,
    }, title, crop_items, paper)
    if cover_notes:
        deck["cover_notes"] = cover_notes
        if not deck["subtitle"]:
            deck["subtitle"] = cover_notes.splitlines()[0]
    return deck


def _unframe_math(expr):
    expr = expr.strip()
    for opening, closing in (("$$", "$$"), ("$", "$"), (r"\[", r"\]"), (r"\(", r"\)")):
        if expr.startswith(opening) and expr.endswith(closing) and len(expr) >= len(opening) + len(closing):
            expr = expr[len(opening):-len(closing)]
            break
    return sanitize_latex(expr)


def _math(expr):
    return latex_to_unicode(_unframe_math(expr))


def _clean(text):
    pieces = []
    for kind, value in _inline(normalize_markdown_math(text)):
        if kind == "formula":
            pieces.append(_math(value))
        elif kind in {"strong", "emphasis"}:
            pieces.append(_clean(value))
        elif re.search(r"\\[A-Za-z]+", value):
            # Metric values and labels from structured drafts may be bare TeX.
            pieces.append(_math(value))
        else:
            pieces.append(value)
    return "".join(pieces)


def _units(text):
    # Conservative em widths reserve space for CJK glyphs and font substitution.
    return sum(1.0 if east_asian_width(char) in {"W", "F"} else
               .84 if char in "MW@%" else .34 if char in " i.,:;!'" else .58 for char in text)


def _wraps(text, capacity):
    lines, used = 1, 0
    for token in re.findall(r"[A-Za-z0-9_]+|.", text, re.S):
        if token == "\n":
            lines, used = lines + 1, 0
            continue
        width = _units(token)
        if used and used + width > capacity:
            lines, used = lines + 1, 0
        used += width
        if used > capacity:
            extra = int(used // capacity)
            lines, used = lines + extra, used - extra * capacity
    return lines


def _fit(text, w, h, size, minimum, *, preserve=False):
    """Allow 12% horizontal slack; shorten prose at a word boundary after sizing."""
    while True:
        capacity = w * 72 * .88 / size
        max_lines = max(1, int(h * 72 / (size * 1.22)))
        if _wraps(text, capacity) <= max_lines or size <= minimum:
            break
        size = max(minimum, size - 1)
    if preserve or _wraps(text, capacity) <= max_lines:
        return text, size
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _wraps(text[:mid] + "…", capacity) <= max_lines:
            lo = mid
        else:
            hi = mid - 1
    prefix = text[:lo]
    if lo < len(text) and re.search(r"\s[\w-]+$", prefix, re.ASCII) and text[lo].isascii() and text[lo].isalnum():
        prefix = prefix.rsplit(None, 1)[0]
    return prefix.rstrip(" ,，、:：") + "…", size


def _font(run, size, color, bold=False, family="Calibri", italic=False):
    run.font.name, run.font.size, run.font.color.rgb = family, Pt(size), RGBColor.from_string(color)
    run.font.bold, run.font.italic = bold, italic
    props = run._r.get_or_add_rPr()
    east = OxmlElement("a:ea")
    east.set("typeface", "PingFang SC")
    props.insert_element_before(east, "a:cs", "a:sym", "a:hlinkClick", "a:extLst")


def _text(slide, box, value, size, color=INK, *, bold=False, minimum=None, center=False,
          family="Calibri", italic=False, preserve=False, vertical=MSO_ANCHOR.MIDDLE):
    if not value:
        return
    frame = slide.shapes.add_textbox(*(Inches(v) for v in box)).text_frame
    frame.word_wrap = True
    frame.margin_top = frame.margin_bottom = frame.margin_left = frame.margin_right = 0
    frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE if preserve else MSO_AUTO_SIZE.NONE
    frame.vertical_anchor = vertical
    text, size = _fit(value, box[2], box[3], size, minimum or size, preserve=preserve)
    para = frame.paragraphs[0]
    if center:
        para.alignment = PP_ALIGN.CENTER
    run = para.add_run()
    run.text = text
    _font(run, size, color, bold, family, italic)


def _panel(slide, x, y, w, h, fill=STONE, border=None, *, circle=False):
    shape = slide.shapes.add_shape(MSO_SHAPE.OVAL if circle else MSO_SHAPE.ROUNDED_RECTANGLE,
                                   Inches(x), Inches(y), Inches(w), Inches(h))
    if not circle:
        shape.adjustments[0] = .075
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor.from_string(fill)
    if border:
        shape.line.color.rgb = RGBColor.from_string(border)
        shape.line.width = Pt(.75)
    else:
        shape.line.fill.background()


def _new_slide(ppt, dark=False):
    slide = ppt.slides.add_slide(ppt.slide_layouts[6])
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor.from_string(DARK if dark else WHITE)
    return slide


def _footer(slide, title, index, count, *, dark=False):
    color = LIGHT if dark else MUTED
    _text(slide, (MARGIN, 7.04, 10.7, .21), _clean(title), 10, color)
    _text(slide, (11.55, 7.02, 1.13, .24), f"{index:02d} / {count:02d}", 11, color, center=True)


def _header(slide, s, index, *, dark=False):
    keywords = {"hero_stats": "RESULTS", "key_table": "EVIDENCE", "method_steps": "METHOD",
                "takeaways": "TAKEAWAYS", "two_column": "ANALYSIS"}
    kicker = s["kicker"] or f"{index - 1:02d}  ·  {keywords.get(s['layout'], 'FIGURE')}"
    _text(slide, (MARGIN, .27, AREA, .26), _clean(kicker).upper(), 12, BRIGHT if dark else ACCENT, bold=True)
    _text(slide, (MARGIN, .59, AREA, .64), _clean(s["title"]), 30, WHITE if dark else INK, bold=True, minimum=20)
    _text(slide, (MARGIN, 1.22, AREA, .28), _clean(s["summary"]), 15, LIGHT if dark else MUTED, minimum=14)


def _equation(slide, box, expr):
    x, y, w, h = box
    _panel(slide, x, y, w, h)
    _text(slide, (x + .13, y + .04, w - .26, h - .08), _math(expr), 24, family="Cambria Math",
          italic=True, center=True, minimum=14, preserve=True)


def _slide_points(s):
    if s["bullets"]:
        return s["bullets"]
    if s["columns"]:
        return [{"lead": c["heading"], "text": " · ".join(c["items"])} for c in s["columns"]]
    return [{"lead": m["value"], "text": " · ".join(v for v in (m["label"], m["delta"]) if v)} for m in s["metrics"]]


def _point_card(slide, box, point, *, dark=False, number=None):
    x, y, w, h = box
    _panel(slide, x, y, w, h, SLATE if dark else STONE)
    left, top, width = x + .23, y + .15, w - .46
    if number is not None:
        _panel(slide, left, top + .025, .42, .42, BRIGHT if dark else ACCENT, circle=True)
        _text(slide, (left, top + .025, .42, .42), str(number), 15, WHITE, bold=True, center=True)
        left, width = left + .62, width - .62
    lead, body = _clean(point["lead"]), _clean(point["text"])
    if lead and body:
        _text(slide, (left, top, width, .35), lead, 18, BRIGHT if dark else ACCENT, bold=True, minimum=14)
        top += .42
    _text(slide, (left, top, width, y + h - top - .13), body or lead, 20, WHITE if dark else INK,
          bold=not body, minimum=14, vertical=MSO_ANCHOR.TOP)


def _horizontal_cards(slide, points, y, h, *, dark=False, numbered=False):
    if not points:
        return
    gap = .16
    w = (AREA - gap * (len(points) - 1)) / len(points)
    for index, point in enumerate(points):
        _point_card(slide, (MARGIN + index * (w + gap), y, w, h), point, dark=dark,
                    number=index + 1 if numbered else None)


def _put_picture(slide, box, figure):
    x, y, w, h = box
    _panel(slide, x, y, w, h, WHITE, LINE)
    pw, ph = figure.fit(w - .22, h - .22)
    figure.image.seek(0)
    picture = slide.shapes.add_picture(figure.image, Inches(x + (w - pw) / 2), Inches(y + (h - ph) / 2),
                                       Inches(pw), Inches(ph))
    picture.name = figure.label


def _visual(slide, s, figure, right):
    caption = _clean(s["figure_caption"] or figure.label)
    points = _slide_points(s)
    if figure.width / figure.height >= 1.55:
        _put_picture(slide, (MARGIN, 1.55, AREA, 3.65), figure)
        if caption:
            _text(slide, (MARGIN + .05, 5.2, AREA - .1, .18), caption, 10, MUTED, center=True)
        if s["formula"]:
            count = min(2, len(points))
            gap = .16
            w = (AREA - count * gap) / (count + 1)
            for i, point in enumerate(points[:count]):
                _point_card(slide, (MARGIN + i * (w + gap), 5.38, w, 1.55), point)
            _equation(slide, (MARGIN + count * (w + gap), 5.38, w, 1.55), s["formula"])
        else:
            _horizontal_cards(slide, points[:3], 5.38, 1.55)
    else:
        figure_w, gap = 6.74, .34
        side_w = AREA - figure_w - gap
        fx, sx = (MARGIN + side_w + gap, MARGIN) if right else (MARGIN, MARGIN + figure_w + gap)
        _put_picture(slide, (fx, 1.65, figure_w, 4.8), figure)
        _text(slide, (fx + .04, 6.5, figure_w - .08, .38), caption, 13, MUTED, center=True, minimum=11)
        bottom = 5.8 if s["formula"] else 6.88
        points = points[:4]
        if points:
            h = min(1.65, (bottom - 1.65 - .12 * (len(points) - 1)) / len(points))
            for i, point in enumerate(points):
                _point_card(slide, (sx, 1.65 + i * (h + .12), side_w, h), point)
        if s["formula"]:
            _equation(slide, (sx, 5.96, side_w, .92), s["formula"])


def _columns(slide, columns, y, bottom):
    if not columns:
        return
    gap = .19
    w = (AREA - gap * (len(columns) - 1)) / len(columns)
    for i, column in enumerate(columns):
        x = MARGIN + i * (w + gap)
        _panel(slide, x, y, w, bottom - y)
        _panel(slide, x + .23, y + .24, .47, .47, ACCENT, circle=True)
        _text(slide, (x + .23, y + .24, .47, .47), str(i + 1), 16, WHITE, bold=True, center=True)
        _text(slide, (x + .85, y + .18, w - 1.1, .59), _clean(column["heading"]), 22, bold=True, minimum=16)
        items = column["items"][:4]
        if items:
            height = min(1.12, (bottom - y - 1.05) / len(items))
            for j, item in enumerate(items):
                top = y + .88 + j * height
                _text(slide, (x + .25, top, .18, .33), "•", 16, ACCENT)
                _text(slide, (x + .5, top, w - .76, height - .08), _clean(item), 19, minimum=14,
                      vertical=MSO_ANCHOR.TOP)


def _analysis(slide, s, bottom):
    if s["columns"]:
        _columns(slide, s["columns"], 1.72, bottom)
        return
    points = _slide_points(s)
    if not points:
        return
    # Two broad columns or a 2×2 grid keep narrative items at reading size.
    cols = min(2, len(points))
    rows = (len(points) + cols - 1) // cols
    w = (AREA - .18 * (cols - 1)) / cols
    h = min(2.5, (bottom - 1.72 - .18 * (rows - 1)) / rows)
    for i, p in enumerate(points):
        _point_card(slide, (MARGIN + (i % cols) * (w + .18), 1.72 + (i // cols) * (h + .18), w, h), p,
                    number=i + 1)


def _hero(slide, s, bottom):
    metrics = s["metrics"]
    w = (AREA - .17 * (len(metrics) - 1)) / len(metrics)
    for i, m in enumerate(metrics):
        x = MARGIN + i * (w + .17)
        _panel(slide, x, 1.7, w, 2.0)
        _text(slide, (x + .2, 1.84, w - .4, .76), _clean(m["value"]), 42, ACCENT, bold=True, minimum=36)
        _text(slide, (x + .2, 2.67, w - .4, .45), _clean(m["label"]), 19, bold=True, minimum=14)
        _text(slide, (x + .2, 3.15, w - .4, .35), _clean(m["delta"]), 15, MUTED, minimum=14)
    if s["columns"]:
        _columns(slide, s["columns"], 3.94, bottom)
    else:
        _horizontal_cards(slide, s["bullets"][:2], 3.94, bottom - 3.94)


def _table_pages(table):
    # Repeat the identifying column and header when a table spans multiple slides.
    headers, rows = table["headers"], table["rows"]
    groups = [[0, *range(i, min(i + 5, len(headers)))] for i in range(1, len(headers), 5)] or [[0]]
    for cols in groups:
        for start in range(0, max(1, len(rows)), 6):
            yield {"headers": [headers[i] for i in cols],
                   "rows": [[row[i] for i in cols] for row in rows[start:start + 6]]}


def _native_table(slide, s, bottom):
    table = s["table"]
    rows = [table["headers"], *table["rows"]]
    points = s["bullets"][:2]
    table_bottom = bottom - 1.13 if points else bottom
    h = min(.73 * len(rows), table_bottom - 1.65)
    frame = slide.shapes.add_table(len(rows), len(rows[0]), Inches(MARGIN), Inches(1.65), Inches(AREA), Inches(h))
    native = frame.table
    cell_w = AREA / len(rows[0])
    for i, row in enumerate(rows):
        for j, content in enumerate(row):
            cell = native.cell(i, j)
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor.from_string(DARK if i == 0 else STONE if i % 2 else WHITE)
            cell.margin_left = cell.margin_right = Inches(.11)
            cell.margin_top = cell.margin_bottom = Inches(.035)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            clean = _clean(content)
            text, size = _fit(clean, cell_w - .22, h / len(rows) - .07, 17, 14)
            para = cell.text_frame.paragraphs[0]
            if i and re.match(r"^[+−–-]?\d", clean):
                para.alignment = PP_ALIGN.RIGHT
            run = para.add_run()
            run.text = text
            _font(run, size, WHITE if i == 0 else INK, bold=not i)
    _horizontal_cards(slide, points, table_bottom + .13, 1.0)


def _full_notes(s):
    content = [s["speaker_notes"], s["summary"], *(_joined(p) for p in s["bullets"])]
    content.extend(" · ".join(v for v in m.values() if v) for m in s["metrics"])
    content.extend("\n".join([c["heading"], *c["items"]]) for c in s["columns"])
    if s["table"]:
        content.append("\n".join(_table_lines(s["table"])))
    return _join_notes(*content, s["formula"], s["figure_caption"])


def _render_plan(deck, crops):
    slides = []
    for spec in deck["slides"]:
        if spec["figure_id"] in crops and spec["table"]:
            slides.append({**spec, "table": {}})
            spec = {**spec, "figure_id": None, "layout": "key_table"}
        if spec["table"]:
            slides.extend({**spec, "layout": "key_table", "table": t} for t in _table_pages(spec["table"]))
        else:
            slides.append(spec)
    if not slides or slides[-1]["layout"] != "takeaways" or slides[-1]["figure_id"]:
        highlights = []
        for spec in reversed(deck["slides"]):
            candidates = _slide_points(spec)
            if candidates:
                highlights.insert(0, candidates[0])
            if len(highlights) >= 3:
                break
        if not highlights:
            title = deck["title"]
            highlights = [{"lead": "", "text": title}]
        slides.append(_normalize_slide({
            "layout": "takeaways", "title": "研究要点" if CJK.search(deck["title"] + deck["slides"][-1]["title"]) else "Takeaways",
            "bullets": highlights,
        }, len(slides) + 1, {}))
    return slides


def build_pptx(title: str, markdown: str, crop_items, library, paper_id: str, *, deck=None) -> bytes:
    paper = library.get(paper_id)
    crops = list(crop_items)
    if deck is None:
        deck = markdown_to_slide_deck(title, markdown, crops, paper)
    else:
        deck = parse_slide_deck(deck, title, crops, paper)
    figures = {f.id: f for f in _figures(crops, library, paper_id)}
    slides = _render_plan(deck, figures)
    ppt = Presentation()
    ppt.slide_width, ppt.slide_height = Inches(WIDTH), Inches(HEIGHT)
    ppt.core_properties.title, ppt.core_properties.author = deck["title"][:255], "OpenXiv"
    count = len(slides) + 1
    cover = _new_slide(ppt, dark=True)
    _text(cover, (.76, .55, 11.8, .4), "OpenXiv", 17, BRIGHT, bold=True)
    _text(cover, (.76, 1.27, 11.8, 3.45), _clean(deck["title"]), 44, WHITE, minimum=34, bold=True, preserve=True)
    _text(cover, (.8, 4.78, 11.65, .79), _clean(deck["subtitle"]), 22, LIGHT, minimum=16,
          preserve=deck["subtitle"] == title)
    _text(cover, (.8, 6.14, 11.55, .57), _clean(deck["authors"]), 16, WHITE, minimum=14)
    _footer(cover, "", 1, count, dark=True)
    cover.notes_slide.notes_text_frame.text = _join_notes(deck.get("cover_notes", ""), deck["subtitle"], deck["authors"])
    next_split_right = None
    for i, spec in enumerate(slides, 2):
        figure = figures.get(spec["figure_id"])
        closing = spec["layout"] == "takeaways" and figure is None
        slide = _new_slide(ppt, dark=closing)
        _header(slide, spec, i, dark=closing)
        bottom = 5.85 if spec["formula"] else 6.88
        if figure:
            right = (spec["layout"] == "split_figure_right") if next_split_right is None else next_split_right
            _visual(slide, spec, figure, right)
            if figure.width / figure.height < 1.55:
                next_split_right = not right
        elif closing:
            points = _slide_points(spec)[:3]
            for j, point in enumerate(points):
                h = min(1.53, (bottom - 1.67 - .14 * (len(points) - 1)) / len(points))
                _point_card(slide, (MARGIN, 1.67 + j * (h + .14), AREA, h), point, dark=True, number=j + 1)
        elif spec["table"]:
            _native_table(slide, spec, bottom)
        elif spec["layout"] == "hero_stats" and spec["metrics"]:
            _hero(slide, spec, bottom)
        else:
            _analysis(slide, spec, bottom)
        if spec["formula"] and not figure:
            _equation(slide, (MARGIN, 6.0, AREA, .87), spec["formula"])
        footer = "  ·  ".join(v for v in (deck["title"], deck["authors"]) if v) if closing else deck["title"]
        _footer(slide, footer, i, count, dark=closing)
        slide.notes_slide.notes_text_frame.text = _full_notes(spec)
    return _serialized(ppt)
