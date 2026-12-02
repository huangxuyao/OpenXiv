import re
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response

from ..schemas import ArchiveContent, ArchiveDraft, ArchivePublish
from ..services import exporter, feishu, llm

router = APIRouter(prefix="/papers/{paper_id}/archive")


@router.post("/draft")
async def draft(paper_id: str, request: Request, body: ArchiveDraft = ArchiveDraft()):
    state = request.app.state
    paper = state.library.detail(paper_id)
    skill = state.settings.resolve_skill("archive", body.skill_id)
    provider, model = state.settings.resolve("archive_model", body.model_ref)
    crops = feishu.selected_crops(paper, body.include_crop_ids)
    markdown = await llm.collect(provider, model, llm.archive_prompt(paper, crops, skill, body.output_lang))
    heading = next((line[2:].strip() for line in markdown.splitlines() if line.startswith("# ")), "")
    return {"title": heading or paper["title"], "markdown": markdown}


@router.post("/publish")
def publish(paper_id: str, body: ArchivePublish, request: Request):
    state = request.app.state
    paper = state.library.detail(paper_id)
    crops = feishu.selected_crops(paper, body.crop_ids)
    target = body.parent_node_token
    if target is None:
        config = state.settings.read().feishu
        target = config.parent_node_token
        if not target and config.wiki_url:
            target = feishu.resolve_wiki_target(config.wiki_url)["node_token"]
    return feishu.publish_to_feishu(body.title, body.markdown, crops, target, library=state.library, paper_id=paper_id)


@router.post("/export/{format}")
def export(paper_id: str, format: Literal["docx", "pptx", "markdown"], body: ArchiveContent, request: Request):
    library = request.app.state.library
    crops = feishu.selected_crops(library.detail(paper_id), body.crop_ids)
    exporters = {
        "docx": (exporter.export_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        "pptx": (exporter.export_pptx, "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    }
    if format == "markdown":
        content = body.markdown.encode("utf-8")
        media_type, extension = "text/markdown", "md"
    else:
        render, media_type = exporters[format]
        try:
            content = render(body.title, body.markdown, crops, library, paper_id)
        except FileNotFoundError as exc:
            raise HTTPException(404, "A selected screenshot is no longer available") from exc
        extension = format
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', "-", body.title)
    title = re.sub(r"\s+", " ", title)[:120].strip(" .-") or "paper-archive"
    filename = quote(f"{title}.{extension}")
    disposition = f"attachment; filename=\"paper-archive.{extension}\"; filename*=UTF-8''{filename}"
    return Response(content, media_type=media_type, headers={"Content-Disposition": disposition})
