import base64
import binascii

from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response

from ..schemas import ArxivInput, Crop, CropEdit, Highlight, UrlInput
from ..services import parser

router = APIRouter(prefix="/papers")


@router.get("")
def papers(request: Request):
    return request.app.state.library.list()


@router.post("/ingest/arxiv")
async def ingest(body: ArxivInput, request: Request, detail: bool = False):
    library = request.app.state.library
    paper = await parser.ingest_arxiv(library, body)
    return library.detail(paper["id"]) if detail else paper


@router.post("/ingest/url")
async def ingest_url(body: UrlInput, request: Request):
    return await parser.ingest_url(request.app.state.library, body)


@router.post("/ingest/upload")
def upload(file: UploadFile, request: Request):
    return parser.ingest_upload(request.app.state.library, file.filename or "", file.file.read())


@router.get("/{paper_id}")
def detail(paper_id: str, request: Request):
    return request.app.state.library.detail(paper_id)


@router.delete("/{paper_id}", status_code=204)
def delete(paper_id: str, request: Request):
    request.app.state.library.delete(paper_id)


@router.get("/{paper_id}/pdf")
def pdf(paper_id: str, request: Request):
    paper = request.app.state.library.get(paper_id)
    return FileResponse(paper["pdf_path"], media_type="application/pdf",
                        headers={"Cache-Control": "private, max-age=3600"})


@router.get("/{paper_id}/cover")
def cover(paper_id: str, request: Request):
    paper = request.app.state.library.get(paper_id)
    return FileResponse(parser.local_cover(paper["pdf_path"]), media_type="image/png",
                        headers={"Cache-Control": "private, max-age=86400"})


@router.get("/{paper_id}/recommendations")
async def recommendations(paper_id: str, request: Request):
    paper = request.app.state.library.get(paper_id)
    return await request.app.state.discovery.recommendations(paper["arxiv_id"])


@router.post("/{paper_id}/highlights")
def highlight(paper_id: str, body: Highlight, request: Request):
    return request.app.state.library.add_annotation(paper_id, body.model_dump())


@router.delete("/{paper_id}/highlights/{highlight_id}", status_code=204)
def remove_highlight(paper_id: str, highlight_id: str, request: Request):
    request.app.state.library.delete_annotation(paper_id, highlight_id)


@router.post("/{paper_id}/crops")
def crop(paper_id: str, body: Crop, request: Request):
    encoded = body.image_base64.removeprefix("data:image/png;base64,")
    try:
        png = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(400, "Invalid base64 PNG") from None
    parser.validate_png(png)
    return request.app.state.library.add_annotation(paper_id, body.model_dump(exclude={"image_base64"}), png)


@router.patch("/{paper_id}/crops/{crop_id}")
def edit_crop(paper_id: str, crop_id: str, body: CropEdit, request: Request):
    return request.app.state.library.edit_crop(paper_id, crop_id, body.model_dump(exclude_none=True))


@router.delete("/{paper_id}/crops/{crop_id}", status_code=204)
def remove_crop(paper_id: str, crop_id: str, request: Request):
    request.app.state.library.delete_annotation(paper_id, crop_id, crop=True)


@router.get("/{paper_id}/crops/{crop_id}/image")
def crop_image(paper_id: str, crop_id: str, request: Request):
    lib = request.app.state.library
    lib.crop(paper_id, crop_id)
    return FileResponse(lib.png(paper_id, crop_id), media_type="image/png")


@router.delete("/{paper_id}/messages", status_code=204)
def clear(paper_id: str, request: Request):
    request.app.state.library.clear_messages(paper_id)


@router.delete("/{paper_id}/translations", status_code=204, response_class=Response)
def clear_translations(paper_id: str, request: Request):
    request.app.state.library.clear_translations(paper_id)


@router.delete("/{paper_id}/translations/{translation_id}", status_code=204, response_class=Response)
def remove_translation(paper_id: str, translation_id: str, request: Request):
    request.app.state.library.delete_translation(paper_id, translation_id)
