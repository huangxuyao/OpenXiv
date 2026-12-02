import asyncio
import base64
from pathlib import Path

import httpx
import pytest


@pytest.mark.parametrize("raw", [
    "2611.17336", "2611.17336v2", "https://arxiv.org/abs/2611.17336v1",
    "arxiv.org/pdf/2611.17336.pdf", "https://arxiv.org/html/2611.17336v2#S1",
    "https://www.alphaxiv.org/pdf/2611.17336", "alphaxiv.org/overview/2611.17336",
    "https://alphaxiv.org/abs/2611.17336?view=mobile",
])
def test_normalization(raw):
    from backend.app.services.parser import normalize_arxiv_id

    assert normalize_arxiv_id(raw) == "2611.17336"


@pytest.mark.parametrize("raw", ["../escape", "123", "https://arxiv.org.fake/abs/2611.17336",
                                 "https://arxiv.org/abs/2611.17336/extra", "2613.17336"])
async def test_invalid_arxiv(client, raw):
    assert (await client.post("/api/papers/ingest/arxiv", json={"input": raw})).status_code == 400


async def test_arxiv_dedup_metadata_and_recommendations(client, upstream, pdf):
    calls = []
    file = pdf()

    async def fetch(request):
        calls.append(request.url.path)
        if request.url.path == "/pdf/2611.17336.pdf":
            await asyncio.sleep(0)
            return httpx.Response(200, content=file)
        if request.url.path == "/abs/2611.17336":
            return httpx.Response(200, text="""
                <meta name="citation_title" content="Indexed study">
                <meta name="citation_author" content="First">
                <meta name="citation_author" content="Second">
                <meta name="citation_date" content="2026/11/20">
                <blockquote class="abstract"><span>Abstract:</span> Paper abstract</blockquote>""")
        assert request.url.path.endswith("/forpaper/ARXIV:2611.17336")
        assert request.url.params["limit"] == "8"
        return httpx.Response(200, json={"recommendedPapers": [{"title": "Related",
                                      "externalIds": {"ArXiv": "2510.12345"}}]})

    upstream(fetch)
    async def ingest(raw):
        response = await client.post("/api/papers/ingest/arxiv", json={"input": raw})
        assert response.status_code == 200, response.text
        return response.json()

    a, b = await asyncio.gather(ingest("2611.17336"), ingest("2611.17336v2"))
    assert a["id"] == b["id"]
    call_count = len(calls)
    record = await ingest("https://arxiv.org/pdf/2611.17336.pdf")
    assert len(calls) == call_count
    assert record["title"] == "Indexed study"
    assert record["authors"] == ["First", "Second"]
    assert record["abstract"] == "Paper abstract" and record["published_date"]
    assert len((await client.get("/api/papers")).json()) == 1
    rec = await client.get(f"/api/papers/{a['id']}/recommendations")
    assert rec.json()["items"][0]["arxiv_id"] == "2510.12345"


async def test_local_upload_and_library_lifecycle(client, paper, crop, png, pdf, tmp_path):
    path = f"/api/papers/{paper['id']}"
    directory = tmp_path / "papers" / paper["id"]
    assert paper["title"] == "Main Study" and paper["page_count"] == 2
    assert Path(paper["pdf_path"]) == directory / "paper.pdf"
    markdown = Path(paper["markdown_path"]).read_text()
    assert markdown.index("[Page 1]") < markdown.index("First page evidence") < markdown.index("[Page 2]")
    assert "Second page result" in markdown
    response = await client.get(path + "/pdf", headers={"Range": "bytes=0-4"})
    assert (response.status_code, response.content) == (206, b"%PDF-")
    crop_path = path + "/crops/" + crop["id"]
    assert (await client.get(crop_path + "/image")).content == png
    another = (await client.post("/api/papers/ingest/upload", files={
        "file": ("../../fallback.pdf", pdf())
    })).json()
    assert another["title"] == "fallback"
    assert (await client.get("/api/papers")).json()[0]["id"] == another["id"]
    mark = (await client.post(path + "/highlights", json={
        "page": 1, "text": "evidence", "rects": [{"x": 1, "y": 2, "width": 3, "height": 4}],
        "note": "review later",
    })).json()
    first = (await client.get("/api/papers")).json()[0]
    assert first["id"] == paper["id"]
    assert [first[k] for k in ("message_count", "highlight_count", "crop_count", "ppt_clip_count")] == [0, 1, 1, 1]
    assert first["feishu_url"] is None
    detail = (await client.get(path)).json()
    assert detail["highlights"][0]["rects"] == mark["rects"]
    assert detail["crops"][0]["caption"] == "Figure 2 accuracy"
    assert (await client.get(f"/api/papers/{another['id']}/crops/{crop['id']}/image")).status_code == 404
    assert (await client.patch(crop_path, json={"caption": "edited", "is_ppt_clip": False})).json()["caption"] == "edited"
    assert (await client.get("/api/papers")).json()[0]["ppt_clip_count"] == 0
    assert (await client.delete(path + "/highlights/" + mark["id"])).is_success
    assert (await client.delete(crop_path)).is_success
    assert not (directory / "crops" / (crop["id"] + ".png")).exists()
    assert (await client.delete(path)).is_success
    assert not directory.exists() and (await client.get(path)).status_code == 404


@pytest.mark.parametrize("content", [b"HTML", b"%PDF-invalid body"])
async def test_invalid_pdf_leaves_no_paper(client, content):
    result = await client.post("/api/papers/ingest/upload", files={"file": ("x.pdf", content)})
    assert result.status_code == 400
    assert (await client.get("/api/papers")).json() == []


async def test_unsafe_ids_and_non_png(client, paper):
    root = f"/api/papers/{paper['id']}"
    for path in ("/api/papers/..%5Coutside/pdf", root + "/crops/..%5Coutside/image"):
        assert (await client.get(path)).status_code in {400, 404, 422}
    response = await client.post(root + "/crops", json={
        "page": 1, "bbox": [0, 0, 1, 1], "image_base64": base64.b64encode(b"invalid").decode()
    })
    assert response.status_code == 400


async def test_health_and_local_cors(client):
    for origin in ("http://localhost:5178", "http://127.0.0.1:5178"):
        response = await client.get("/api/health", headers={"Origin": origin})
        assert response.is_success and response.headers["access-control-allow-origin"] == origin


async def test_interrupted_arxiv_import_can_be_retried(client, tmp_path, upstream, pdf):
    orphan = tmp_path / "papers" / "2611.17336"
    orphan.mkdir()
    (orphan / "paper.pdf").write_bytes(b"%PDF-partial")
    file = pdf("Recovered")
    upstream(lambda req: httpx.Response(200, content=file) if req.url.path.endswith(".pdf") else httpx.Response(503))
    result = await client.post("/api/papers/ingest/arxiv", json={"input": "2611.17336"})
    assert result.status_code == 200 and result.json()["title"] == "Recovered"
    assert (orphan / "paper.pdf").read_bytes() == file


async def test_truncated_png_rejected(client, paper):
    result = await client.post(f"/api/papers/{paper['id']}/crops", json={
        "page": 1, "bbox": [0, 0, 1, 1], "image_base64": base64.b64encode(b"\x89PNG\r\n\x1a\n").decode(),
    })
    assert result.status_code == 400
    assert (await client.get("/api/papers")).json()[0]["crop_count"] == 0


async def test_feed_metadata_skips_abstract_request(client, upstream, pdf):
    calls = []
    def fetch(req):
        calls.append(req.url.path)
        return httpx.Response(200, content=pdf())
    upstream(fetch)
    metadata = {"title": "Feed title", "abstract": "Feed abstract", "authors": ["Ada"], "published_date": "2026-11-20"}
    for _ in range(2):
        response = await client.post("/api/papers/ingest/arxiv", json={"input": "2611.17336v2", **metadata})
        assert response.is_success and metadata.items() <= response.json().items()
    assert calls == ["/pdf/2611.17336.pdf"]


async def test_arxiv_fetches_pdf_and_abstract_concurrently(client, upstream, pdf):
    started = set()
    both = asyncio.Event()
    async def fetch(req):
        started.add(req.url.path.split("/")[1])
        if started == {"abs", "pdf"}:
            both.set()
        await asyncio.wait_for(both.wait(), 1)
        return httpx.Response(200, content=pdf() if "/pdf/" in req.url.path else b"<html></html>")
    upstream(fetch)
    assert (await client.post("/api/papers/ingest/arxiv", json={"input": "2611.17336"})).is_success


async def test_cached_local_cover_and_pdf_ranges(client, paper):
    import pymupdf

    base = f"/api/papers/{paper['id']}"
    cover = await client.get(base + "/cover")
    assert cover.is_success and cover.headers["cache-control"] == "private, max-age=86400"
    assert pymupdf.Pixmap(cover.content).width == 640
    path = Path(paper["pdf_path"]).with_name("cover.png")
    mtime = path.stat().st_mtime_ns
    assert (await client.get(base + "/cover")).content == path.read_bytes() == cover.content
    assert path.stat().st_mtime_ns == mtime
    response = await client.get(base + "/pdf", headers={"Range": "bytes=0-4"})
    assert response.status_code == 206 and response.headers["cache-control"] == "private, max-age=3600"
