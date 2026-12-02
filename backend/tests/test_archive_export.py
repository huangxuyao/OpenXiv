import base64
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
    assert "f(x) = x^2" in paragraphs
    opening = paragraphs["An edited opening paragraph with emphasis and E=mc^2."]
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
        "title": "Reading notes", "markdown": MARKDOWN, "crop_ids": [crops[0][0], crops[1][0]],
    })
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    deck = Presentation(BytesIO(response.content))
    assert deck.core_properties.author == "OpenXiv"
    assert deck.slide_width / deck.slide_height == pytest.approx(16 / 9)
    assert len(deck.slides) == 5

    def texts(slide):
        return "\n".join(shape.text for shape in slide.shapes if shape.has_text_frame)

    assert {"Reading notes", "Study", "arXiv:2611.17336"} <= set(texts(deck.slides[0]).splitlines())
    assert "Method" in texts(deck.slides[1]) and "First method finding" in texts(deck.slides[1])
    assert "Results" in texts(deck.slides[2]) and "The model found two effects." in texts(deck.slides[2])
    for index, (_, png, ratio) in enumerate(crops[:2], start=1):
        slide = deck.slides[index + 2]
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
    assert "详见附录。" not in visible
    notes = slide.notes_slide.notes_text_frame.text
    assert saved in notes and "详见附录。" in notes


@pytest.mark.parametrize("format", ["docx", "pptx", "markdown"])
async def test_export_rejects_a_crop_that_does_not_belong_to_the_paper(client, paper, format):
    response = await client.post(f"/api/papers/{paper['id']}/archive/export/{format}", json={
        "title": "Reading notes", "markdown": MARKDOWN, "crop_ids": ["unknown"],
    })
    assert response.status_code == 404
    assert response.json()["detail"] == "Selected crop does not belong to this paper"
