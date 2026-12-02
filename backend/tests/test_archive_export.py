import base64
import json
from zipfile import ZipFile
from io import BytesIO
from urllib.parse import unquote

import httpx
import pymupdf
import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE


MARKDOWN = r"""# Original generated title

An edited opening paragraph with **emphasis** and $E=mc^2$.

## Method

- First method finding
- Second method finding

### Implementation

```python
result = model(x)
```

$$
f(x) = x^2
$$

## Results

The model found two effects.
"""

RESULTS_TABLE = r"""## 主要结果

| 方法 | 准确率 | 备注 |
| :--- | ---: | :---: |
| **Our model** | 91.7% | 对照 A \| B |
| `baseline_v1` | 83.2% |

两组使用相同的评估样本。
"""


async def test_docx_export_uses_edited_draft_and_embeds_selected_crop(client, paper, crop, png):
    route = f"/api/papers/{paper['id']}/archive/export/docx"
    response = await client.post(route, json={
        "title": "方法 / 结果", "markdown": MARKDOWN, "crop_ids": [crop["id"]],
    })
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert unquote(disposition.split("filename*=UTF-8''")[1]) == "方法 - 结果.docx"

    doc = Document(BytesIO(response.content))
    assert doc.core_properties.author == "OpenXiv"
    paragraphs = {p.text: p for p in doc.paragraphs}
    assert doc.paragraphs[0].text == "方法 / 结果"
    assert "Original generated title" not in paragraphs
    assert paragraphs["Method"].style.name == "Heading 1"
    assert paragraphs["Implementation"].style.name == "Heading 2"
    assert paragraphs["First method finding"].style.name == "List Bullet"
    assert paragraphs["result = model(x)"].runs[0].font.name == "Consolas"
    assert doc._element.xpath(".//m:oMathPara/m:oMath")
    opening = next(p for p in doc.paragraphs if p.text.startswith("An edited opening"))
    assert opening._p.xpath("m:oMath/following-sibling::w:r/w:t")[0].text == "."
    assert any(run.text == "emphasis" and run.bold for run in opening.runs)
    assert paragraphs["P.2 · Figure 2 accuracy"].alignment == WD_ALIGN_PARAGRAPH.CENTER
    picture = next(p for p in doc.paragraphs if p._p.xpath(".//w:drawing"))
    assert picture.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert [part.blob for part in doc.part.related_parts.values() if part.content_type == "image/png"] == [png]

    assert (await client.get(f"/api/papers/{paper['id']}")).json()["feishu_url"] is None


async def test_pptx_export_builds_widescreen_sections_and_preserves_crop_geometry(client, upstream, pdf):
    upstream(lambda req: httpx.Response(200, content=pdf("Study")) if req.url.path.endswith(".pdf") else httpx.Response(503))
    paper = (await client.post("/api/papers/ingest/arxiv", json={"input": "2611.17336"})).json()
    root = f"/api/papers/{paper['id']}"
    crops = []
    for index, (width, height) in enumerate([(450, 100), (180, 350), (200, 200)], start=1):
        with pymupdf.open() as document:
            png = document.new_page(width=width, height=height).get_pixmap().tobytes("png")
        response = await client.post(root + "/crops", json={
            "page": 2, "bbox": [0, 0, 1, 1], "image_base64": base64.b64encode(png).decode(), "caption": f"Figure {index}",
        })
        assert response.status_code == 200, response.text
        crops.append((response.json()["id"], png, width / height))

    response = await client.post(root + "/archive/export/pptx", json={
        "title": "Reading notes", "markdown": MARKDOWN.replace(
            "## Method", f"## Method\n\n![Figure 1](crop:{crops[0][0]})"
        ).replace("two effects.", "two effects. [P.2]"), "crop_ids": [crops[0][0], crops[1][0]],
    })
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    deck = Presentation(BytesIO(response.content))
    assert deck.core_properties.author == "OpenXiv"
    assert deck.slide_width / deck.slide_height == pytest.approx(16 / 9)
    assert len(deck.slides) >= 3

    def texts(slide):
        return "\n".join(shape.text for shape in slide.shapes if shape.has_text_frame)

    assert all(value in texts(deck.slides[0]) for value in ("Reading notes", "Study", "arXiv:2611.17336"))
    assert "Method" in texts(deck.slides[1]) and "First method finding" in texts(deck.slides[1])
    assert "Results" in texts(deck.slides[2]) and "The model found two effects." in texts(deck.slides[2])
    for index, (_, png, ratio) in enumerate(crops[:2], start=1):
        slide = next(s for s in deck.slides if any(
            shape.shape_type == MSO_SHAPE_TYPE.PICTURE and shape.image.blob == png for shape in s.shapes
        ))
        assert ("First method finding" if index == 1 else "The model found two effects.") in texts(slide)
        assert f"Figure {index}" in texts(slide)
        picture, = [shape for shape in slide.shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE]
        assert picture.image.blob == png and picture.width / picture.height == pytest.approx(ratio, rel=1e-5)
        assert 0 < picture.left < picture.left + picture.width <= deck.slide_width
        assert 0 < picture.top < picture.top + picture.height <= deck.slide_height


async def test_markdown_export_preserves_the_draft_as_utf8(client, paper):
    markdown = "# 实验笔记\n\n公式 $a^2$。\n"
    response = await client.post(f"/api/papers/{paper['id']}/archive/export/markdown", json={
        "title": "阅读笔记", "markdown": markdown,
    })
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "text/markdown; charset=utf-8"
    assert unquote(response.headers["content-disposition"].split("filename*=UTF-8''")[1]) == "阅读笔记.md"
    assert response.content == markdown.encode()


async def test_docx_exports_memo_results_as_an_editable_table(client, paper):
    response = await client.post(f"/api/papers/{paper['id']}/archive/export/docx", json={
        "title": "精读报告", "markdown": RESULTS_TABLE,
    })
    assert response.status_code == 200, response.text
    doc = Document(BytesIO(response.content))
    table, = doc.tables
    assert [[cell.text for cell in row.cells] for row in table.rows] == [
        ["方法", "准确率", "备注"], ["Our model", "91.7%", "对照 A | B"], ["baseline_v1", "83.2%", ""],
    ]
    assert table.cell(1, 0).paragraphs[0].runs[0].bold
    assert table.cell(2, 0).paragraphs[0].runs[0].font.name == "Consolas"
    assert table.cell(1, 1).paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.RIGHT
    assert table.cell(1, 2).paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert [p.text for p in doc.paragraphs] == ["精读报告", "主要结果", "两组使用相同的评估样本。"]


async def test_pptx_preserves_markdown_table_rows_in_speaker_notes(client, paper):
    response = await client.post(f"/api/papers/{paper['id']}/archive/export/pptx", json={
        "title": "Study", "markdown": RESULTS_TABLE,
    })
    assert response.status_code == 200, response.text
    slide = Presentation(BytesIO(response.content)).slides[1]
    editable, = [s.table for s in slide.shapes if s.has_table]
    assert editable.cell(1, 0).text == "Our model" and editable.cell(1, 1).text == "91.7%"
    notes = slide.notes_slide.notes_text_frame.text
    for row in RESULTS_TABLE.splitlines()[2:6]:
        assert row in notes.splitlines()


@pytest.mark.parametrize("format,read", [("docx", Document), ("pptx", Presentation)])
async def test_office_export_preserves_titles_beyond_the_metadata_limit(client, paper, format, read):
    title = "Methods and evaluation " * 14 + "on natural data"
    response = await client.post(f"/api/papers/{paper['id']}/archive/export/{format}", json={
        "title": title, "markdown": "## Method\n\nResults",
    })
    assert response.status_code == 200, response.text
    package = read(BytesIO(response.content))
    if format == "docx":
        assert package.paragraphs[0].text == title
    else:
        assert any(shape.has_text_frame and shape.text == title for shape in package.slides[0].shapes)


@pytest.mark.parametrize("notes", ["**讲者备注**：详见附录。", "### 讲者备注\n\n详见附录。"])
async def test_pptx_keeps_long_section_and_speaker_notes_available(client, paper, notes):
    saved = "Training data and evaluation results " * 100 + "Final evidence."
    response = await client.post(f"/api/papers/{paper['id']}/archive/export/pptx", json={
        "title": "Study", "markdown": f"## Details\n\n- {saved}\n\n{notes}",
    })
    assert response.status_code == 200, response.text
    deck = Presentation(BytesIO(response.content))
    slide = deck.slides[1]
    visible = "\n".join(shape.text for shape in slide.shapes if shape.has_text_frame)
    assert "Training data and evaluation results" in visible
    assert "详细内容见演讲者备注" not in visible and "详见附录。" not in visible
    notes = slide.notes_slide.notes_text_frame.text
    assert saved in notes and "详见附录。" in notes


@pytest.mark.parametrize("format", ["docx", "pptx", "markdown"])
async def test_export_rejects_a_crop_that_does_not_belong_to_the_paper(client, paper, format):
    response = await client.post(f"/api/papers/{paper['id']}/archive/export/{format}", json={
        "title": "Reading notes", "markdown": MARKDOWN, "crop_ids": ["unknown"],
    })
    assert response.status_code == 404
    assert response.json()["detail"] == "Selected crop does not belong to this paper"


@pytest.mark.parametrize("marker", ["![Inline evidence [P.2]](crop:%s)", "[[FIGURE:%s]]"])
async def test_docx_interleaves_crop_and_native_math(client, paper, crop, marker):
    markdown = "## Findings\n\nBefore " + marker % crop["id"] + r" After $\ell \times 2$."
    response = await client.post(f"/api/papers/{paper['id']}/archive/export/docx", json={
        "title": paper["title"], "markdown": markdown, "crop_ids": [crop["id"]],
    })
    assert response.status_code == 200
    doc = Document(BytesIO(response.content))
    before, picture, caption, after = doc.paragraphs[2:]
    assert before.text.strip() == "Before" and after.text.strip().startswith("After")
    assert picture._p.xpath(".//w:drawing") and picture.paragraph_format.keep_with_next
    assert caption.style.name == "Caption"
    assert after._p.xpath("m:oMath") and r"\times" not in after._p.xml


async def test_markdown_bundle_has_portable_relative_assets(client, paper, crop, png):
    from backend.app.services import exporter

    library = client._transport.app.state.library
    markdown = f"![结果 [P.2]](crop:{crop['id']})\n\n" + r"Gain \(x^2\)."
    data = exporter.export_markdown_bundle("../结果/A", markdown, [crop], library, paper["id"])
    asset = f"assets/fig_1_{crop['id']}.png"
    with ZipFile(BytesIO(data)) as bundle:
        article, = [name for name in bundle.namelist() if name.endswith(".md")]
        assert "/" not in article and not article.startswith(".")
        body = bundle.read(article).decode()
        assert f"![结果 [P.2]]({asset})" in body and "$x^2$" in body
        assert bundle.read(asset) == png


async def test_structured_deck_survives_json_markdown_and_office_roundtrip(client, paper, crop):
    from backend.app.services import exporter, pptx_builder

    data = {"title": paper["title"], "authors": "A. Author", "subtitle": "Evaluation",
            "slides": [{"title": "Faster inference.", "layout": "split_figure_left", "figure_id": crop["id"],
                        "figure_caption": "Accuracy [P.2]", "formula": r"r \ge t+2",
                        "bullets": [{"lead": "Speed", "text": r"$1.7\times$ faster with $\ell$."}],
                        "speaker_notes": "Explain the measurement."},
                       {"title": "Conclusions", "layout": "takeaways", "bullets": ["Evaluation is reproducible."]}]}
    deck = pptx_builder.parse_slide_deck("Here is the deck:\n```json\n" + json.dumps(data) + "\n```",
                                         "Draft", [crop], paper)
    assert deck["slides"][0]["title"] == "Faster inference"
    md = pptx_builder.deck_to_markdown(deck)
    assert f"(crop:{crop['id']})" in md and "Explain the measurement." in md
    ppt = Presentation(BytesIO(exporter.export_pptx("Draft", md, [crop], client._transport.app.state.library,
                                                     paper["id"], deck=deck)))
    slide = ppt.slides[1]
    visible = "\n".join(s.text for s in slide.shapes if s.has_text_frame)
    assert any(s.shape_type == MSO_SHAPE_TYPE.PICTURE for s in slide.shapes)
    assert all(value in visible for value in ("Speed", "1.7×", "ℓ", "≥", "[P.2]"))
    assert all(value not in visible for value in (r"\times", r"\ell", "$", "详细内容见演讲者备注"))
    assert "Explain the measurement." in slide.notes_slide.notes_text_frame.text


async def test_native_layouts_and_mixed_math_survive_export(client, paper):
    rows = [[f"Trial {i}", *[str(i + j) for j in range(6)]] for i in range(8)]
    slides = [
        {"title": "Measurements", "layout": "hero_stats", "metrics": [
            {"value": r"1.7\times", "label": "Throughput", "delta": "+0.2"},
            {"value": r"$\Delta\mathrm{PPL}$", "label": "Perplexity", "delta": "−3"},
        ], "columns": [{"heading": "Problem", "items": ["Latency"]}, {"heading": "Solution", "items": ["Caching"]}]},
        {"title": "Procedure", "layout": "method_steps",
         "columns": [{"heading": step, "items": ["Use common seeds"]} for step in ("Train", "Sample", "Evaluate")]},
        {"title": "Trials", "layout": "key_table", "table": {
            "headers": ["Trial", *[f"M{j}" for j in range(6)]], "rows": rows}},
        {"title": "Conclusions", "layout": "takeaways", "bullets": ["Measurements are repeatable."],
         "formula": r"$$\ell \ge 0$$"},
    ]
    response = await client.post(f"/api/papers/{paper['id']}/archive/export/pptx", json={
        "title": paper["title"], "deck": {"title": "LLM title", "slides": slides},
    })
    assert response.is_success
    ppt = Presentation(BytesIO(response.content))
    visible = lambda slide: "\n".join(s.text for s in slide.shapes if s.has_text_frame)
    assert paper["title"] in visible(ppt.slides[0]) and "LLM title" not in visible(ppt.slides[0])
    assert all(value in visible(ppt.slides[1]) for value in ("1.7×", "ΔPPL", "Problem", "Solution"))
    assert all(value in visible(ppt.slides[2]) for value in ("Train", "Sample", "Evaluate"))
    assert "$" not in visible(ppt.slides[-1]) and "ℓ" in visible(ppt.slides[-1])
    cells = {(row.cells[0].text, table.cell(0, j).text, cell.text)
             for slide in ppt.slides for shape in slide.shapes if shape.has_table for table in [shape.table]
             for i, row in enumerate(table.rows) if i for j, cell in enumerate(row.cells) if j}
    assert cells == {(f"Trial {i}", f"M{j}", str(i + j)) for i in range(8) for j in range(6)}


async def test_markdown_and_word_place_all_selected_figures_once(client, paper, crop, png):
    root = f"/api/papers/{paper['id']}"
    second = (await client.post(root + "/crops", json={
        "page": 1, "bbox": [0, 0, 1, 1], "image_base64": base64.b64encode(png).decode(), "caption": "Additional result",
    })).json()["id"]
    marker = f"[[FIGURE:{crop['id']}]]"
    md = f"## Results\n\n> Evidence {marker}\n\n```text\n{marker}\n```"
    payload = {"title": paper["title"], "markdown": md, "crop_ids": [crop["id"], second]}
    doc = Document(BytesIO((await client.post(root + "/archive/export/docx", json=payload)).content))
    assert len(doc.inline_shapes) == 2
    quote = next(p for p in doc.paragraphs if p.text == "Evidence")
    assert quote._p.xpath("w:pPr/w:shd") and quote._p.xpath("w:pPr/w:pBdr/w:left")
    assert doc.paragraphs[-2]._p.xpath(".//w:drawing") and "Additional result" in doc.paragraphs[-1].text
    bundle = await client.post(root + "/archive/export/markdown-bundle", json=payload)
    assert bundle.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(bundle.content)) as z:
        article = z.read("Main Study.md").decode()
        assert f"(assets/fig_1_{crop['id']}.png)" in article and f"(assets/fig_2_{second}.png)" in article
        assert f"```text\n{marker}\n```" in article and len(z.namelist()) == 3
    plain = (await client.post(root + "/archive/export/markdown", json=payload)).text
    assert "Additional result" in plain and "Figure 2 accuracy" in plain and plain.count(marker) == 1


async def test_word_places_table_figure_in_its_cell(client, paper, crop):
    md = f"| Variable | Evidence |\n| --- | --- |\n| Gain | ![Sample](crop:{crop['id']}) |"
    response = await client.post(f"/api/papers/{paper['id']}/archive/export/docx", json={
        "title": paper["title"], "markdown": md, "crop_ids": [crop["id"]],
    })
    doc = Document(BytesIO(response.content))
    cell = doc.tables[0].cell(1, 1)
    assert cell._tc.xpath(".//w:drawing") and "Sample" in cell.text
    assert not doc._element.xpath(".//w:body/w:p//w:drawing")
    assert doc.tables[0]._tbl.xpath("w:tblPr/w:tblW[@w:type='dxa']")
    assert doc.tables[0].rows[0]._tr.xpath("w:trPr/w:tblHeader")
    assert doc.styles["Heading 1"].element.xpath("w:rPr/w:rFonts[@w:eastAsia='PingFang SC']")


async def test_table_figure_reference_attaches_to_the_table_section(client, paper, crop):
    from backend.app.services.pptx_builder import markdown_to_slide_deck

    md = f"## Results\n\n| Group | Figure |\n| --- | --- |\n| B | ![Evidence](crop:{crop['id']}) |"
    deck = markdown_to_slide_deck(paper["title"], md, [crop], paper)
    slide, = deck["slides"]
    assert slide["figure_id"] == crop["id"] and slide["table"]["rows"] == [["B", "Evidence"]]


async def test_currency_remains_text_beside_inline_word_math(client, paper):
    response = await client.post(f"/api/papers/{paper['id']}/archive/export/docx", json={
        "title": paper["title"], "markdown": r"Budget $5 for $x$ trials at $3x$ speed.",
    })
    paragraph = Document(BytesIO(response.content)).paragraphs[1]
    assert "Budget $5 for " in paragraph.text
    assert len(paragraph._p.xpath("m:oMath")) == 2
