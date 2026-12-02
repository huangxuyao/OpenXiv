from pathlib import Path
import socket

import httpx
import pytest


@pytest.fixture
def pdf_host(monkeypatch):
    original = socket.getaddrinfo

    def resolve(host, port, *args, **kwargs):
        numeric = {"papers.example": "93.184.216.34", "internal.example": "10.0.0.3"}.get(host, host)
        return original(numeric, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    constructor = httpx.AsyncClient

    def install(handler):
        def open_client(**kwargs):
            assert kwargs["trust_env"] is False
            return constructor(**kwargs, transport=httpx.MockTransport(handler))
        monkeypatch.setattr(httpx, "AsyncClient", open_client)
    return install


async def test_url_import_and_canonical_dedup(client, pdf_host, pdf):
    calls = []
    def download(req):
        calls.append(req.url)
        assert req.url.host == "93.184.216.34" and req.headers["host"] == "papers.example"
        return httpx.Response(200, content=pdf("PDF metadata"))
    pdf_host(download)
    metadata = {"title": "Historical work", "authors": ["A", "B"], "abstract": "Abstract", "published_date": "2015"}
    response = await client.post("/api/papers/ingest/url", json={"url": "https://PAPERS.example:443/a.pdf#page=2", **metadata})
    assert response.status_code == 200, response.text
    paper = response.json()
    assert all(paper[k] == v for k, v in metadata.items())
    assert paper["source"] == "url" and paper["page_count"] == 2
    assert "[Page 2]" in Path(paper["markdown_path"]).read_text()
    again = await client.post("/api/papers/ingest/url", json={"url": "https://papers.example/a.pdf"})
    assert again.json()["id"] == paper["id"] and len(calls) == 1


@pytest.mark.parametrize("url", ["http://127.0.0.1/a.pdf", "http://[::1]/", "https://169.254.169.254/",
                                 "http://192.168.1.2/", "http://internal.example/pdf", "file:///tmp/test.pdf", "https://papers.example:99999/"])
async def test_non_public_url(client, pdf_host, url):
    pdf_host(lambda req: pytest.fail("Unexpected network request"))
    assert (await client.post("/api/papers/ingest/url", json={"url": url})).status_code == 400


@pytest.mark.parametrize(("reply", "status"), [
    (httpx.Response(200, content=b"<html>"), 400),
    (httpx.Response(302, headers={"location": "http://127.0.0.1/private"}), 400),
    (httpx.Response(200, headers={"content-length": str(50 * 1024**2 + 1)}), 413),
])
async def test_invalid_download(client, pdf_host, reply, status):
    def respond(req):
        assert req.headers["host"] == "papers.example"
        return reply
    pdf_host(respond)
    response = await client.post("/api/papers/ingest/url", json={"url": "https://papers.example/a"})
    assert response.status_code == status
    assert (await client.get("/api/papers")).json() == []


async def test_streamed_download_size_limit(client, pdf_host, monkeypatch):
    from backend.app.services import parser

    monkeypatch.setattr(parser, "MAX_PDF_BYTES", 10)

    class ChunkedPDF(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"%PDF-"
            yield b"123456"

    pdf_host(lambda req: httpx.Response(200, stream=ChunkedPDF()))
    response = await client.post("/api/papers/ingest/url", json={"url": "https://papers.example/chunked"})
    assert response.status_code == 413
    assert (await client.get("/api/papers")).json() == []
