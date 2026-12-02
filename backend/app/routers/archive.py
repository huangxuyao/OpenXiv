import json
import re
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response

from ..schemas import ArchiveContent, ArchiveDraft, ArchivePublish
from ..services import exporter, feishu, llm, mathfmt

router = APIRouter(prefix="/papers/{paper_id}/archive")


@router.post("/draft")
async def draft(paper_id: str, request: Request, body: ArchiveDraft = ArchiveDraft()):
    state = request.app.state
    paper = state.library.detail(paper_id)
    skill = state.settings.resolve_skill("archive", body.skill_id, fmt=body.format)
    provider, model = state.settings.resolve("archive_model", body.model_ref)
    crops = feishu.selected_crops(paper, body.include_crop_ids)
    messages = llm.archive_prompt(paper, crops, skill, body.output_lang, fmt=body.format)
    raw = await llm.collect(provider, model, messages)
    if body.format == "pptx":
        from ..services import pptx_builder

        try:
            deck = pptx_builder.parse_slide_deck(raw, paper["title"], crops, paper)
        except ValueError as exc:
            raise HTTPException(502, "The model returned an invalid slide deck. Regenerate the draft.") from exc
        return {"format": "pptx", "title": deck["title"], "markdown": pptx_builder.deck_to_markdown(deck), "deck": deck}

    markdown = mathfmt.normalize_markdown_math(raw)
    title = paper["title"]
    heading = re.search(r"(?m)^#[ \t]+([^\r\n]*)", markdown)
    if heading:
        original = heading[1].strip()
        if original and original != title:
            title = re.sub(r"^(?:精读卡|Reading Card)\s*[|｜]\s*", "", original, flags=re.I) or title
            if title != original:
                markdown = markdown[:heading.start(1)] + title + markdown[heading.end(1):]
    return {"format": body.format, "title": title, "markdown": markdown, "deck": None}


def _content_markdown(body: ArchiveContent, crops):
    if body.markdown.strip():
        return body.markdown
    from ..services import pptx_builder

    try:
        deck = pptx_builder.parse_slide_deck(json.dumps(body.deck, ensure_ascii=False), body.title, crops)
    except ValueError as exc:
        raise HTTPException(422, "Invalid slide deck") from exc
    return pptx_builder.deck_to_markdown(deck)


@router.post("/publish")
def publish(paper_id: str, body: ArchivePublish, request: Request):
    state = request.app.state
    paper = state.library.detail(paper_id)
    crops = feishu.selected_crops(paper, body.crop_ids)
    markdown = _content_markdown(body, crops)
    target = body.parent_node_token
    if target is None:
        config = state.settings.read().feishu
        target = config.parent_node_token
        if not target and config.wiki_url:
            target = feishu.resolve_wiki_target(config.wiki_url)["node_token"]
    return feishu.publish_to_feishu(body.title, markdown, crops, target, library=state.library, paper_id=paper_id)


@router.post("/export/{format}")
def export(paper_id: str, format: Literal["docx", "pptx", "markdown", "markdown-bundle"],
           body: ArchiveContent, request: Request):
    library = request.app.state.library
    crops = feishu.selected_crops(library.detail(paper_id), body.crop_ids)
    markdown = body.markdown if format == "pptx" else _content_markdown(body, crops)
    args = (body.title, markdown, crops)
    try:
        if format == "markdown":
            content = exporter.export_markdown(*args)
            media_type, extension = "text/markdown", "md"
        elif format == "markdown-bundle":
            content = exporter.export_markdown_bundle(*args, library, paper_id)
            media_type, extension = "application/zip", "zip"
        elif format == "pptx":
            try:
                content = exporter.export_pptx(*args, library, paper_id, deck=body.deck)
            except ValueError as exc:
                raise HTTPException(422, "Invalid slide content") from exc
            media_type, extension = "application/vnd.openxmlformats-officedocument.presentationml.presentation", "pptx"
        else:
            content = exporter.export_docx(*args, library, paper_id)
            media_type, extension = "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"
    except FileNotFoundError as exc:
        raise HTTPException(404, "A selected screenshot is no longer available") from exc
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', "-", body.title)
    title = re.sub(r"\s+", " ", title)[:120].strip(" .-") or "paper-archive"
    filename = quote(f"{title}.{extension}")
    disposition = f"attachment; filename=\"paper-archive.{extension}\"; filename*=UTF-8''{filename}"
    return Response(content, media_type=media_type, headers={"Content-Disposition": disposition})
