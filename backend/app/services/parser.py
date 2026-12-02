import asyncio
from hashlib import sha256
from ipaddress import ip_address
import socket
from pathlib import Path, PurePosixPath
import re
from urllib.parse import urlsplit
from threading import Lock
from uuid import uuid4

from bs4 import BeautifulSoup
from fastapi import HTTPException
import httpx
import pymupdf
from starlette.concurrency import run_in_threadpool

from ..config import atomic_write
from ..db import Library
from ..schemas import ArxivInput, UrlInput


# MuPDF document and pixmap operations must not run concurrently in worker threads.
MUPDF_LOCK = Lock()

MODERN_ID = r"[0-9]{2}(?:0[1-9]|1[0-2])\.[0-9]{4,5}"
LEGACY_ID = r"[a-z][a-z0-9.-]*/[0-9]{2}(?:0[1-9]|1[0-2])[0-9]{3}"
ARXIV_ID = re.compile(rf"({MODERN_ID}|{LEGACY_ID})(?:v[1-9][0-9]*)?")


def normalize_arxiv_id(raw: str) -> str | None:
    value = raw.strip()
    if "://" in value or re.match(r"(?:www\.)?(?:arxiv|alphaxiv)\.org/", value, re.I):
        try:
            url = urlsplit(value if "://" in value else "https://" + value)
            host = (url.hostname or "").removeprefix("www.")
            if url.scheme not in {"http", "https"} or host not in {"arxiv.org", "alphaxiv.org"}:
                return None
        except ValueError:
            return None
        modes = {"abs", "pdf", "html"} if host == "arxiv.org" else {"abs", "pdf", "overview"}
        mode, _, value = url.path.strip("/").partition("/")
        if mode not in modes:
            return None
        if mode == "pdf":
            value = value.removesuffix(".pdf")
    match = ARXIV_ID.fullmatch(value)
    return match.group(1) if match else None


def clean_title(text):
    return " ".join(text.split())


def extract(pdf: bytes):
    if not pdf.startswith(b"%PDF-"):
        raise HTTPException(400, "Expected a PDF beginning with %PDF-")
    try:
        with MUPDF_LOCK, pymupdf.open(stream=pdf, filetype="pdf") as doc:
            if not doc.is_pdf or doc.needs_pass or not len(doc):
                raise HTTPException(400, "An unlocked PDF with at least one page is required")
            meta = doc.metadata or {}
            pages = [f"[Page {page.number + 1}]\n{page.get_text().strip()}" for page in doc]
    except (RuntimeError, ValueError, pymupdf.FileDataError, pymupdf.mupdf.FzErrorBase) as exc:
        raise HTTPException(400, "Could not read this PDF") from exc
    return {
        "title": clean_title(meta.get("title") or ""), "authors": [meta["author"]] if meta.get("author") else [],
        "abstract": "", "published_date": None, "page_count": len(pages),
    }, "\n\n".join(pages) + "\n"


def validate_png(data: bytes):
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise HTTPException(400, "Expected a PNG crop")
    try:
        with MUPDF_LOCK:
            pymupdf.Pixmap(data)
    except (ValueError, RuntimeError, pymupdf.mupdf.FzErrorBase) as exc:
        raise HTTPException(400, "Could not decode this PNG crop") from exc


def ingest_upload(library: Library, filename: str, pdf: bytes):
    metadata, markdown = extract(pdf)
    stem = PurePosixPath(filename.replace("\\", "/")).stem
    metadata["title"] = metadata["title"] or clean_title(stem) or "Untitled paper"
    metadata.update(source="upload", arxiv_id=None)
    return library.create(uuid4().hex, metadata, pdf, markdown)


def abs_metadata(html):
    soup = BeautifulSoup(html, "html.parser")

    def values(name):
        return [tag["content"].strip() for tag in soup.select(f'meta[name="{name}"][content]') if tag["content"].strip()]

    abstract = soup.select_one("blockquote.abstract")
    result = {
        "title": next(iter(values("citation_title")), None),
        "authors": values("citation_author"),
        "published_date": next(iter(values("citation_date") or values("citation_publication_date")), None),
        "abstract": re.sub(r"^Abstract\s*:\s*", "", abstract.get_text(" ", strip=True)) if abstract else
                    next(iter(values("description")), None),
    }
    return {key: value for key, value in result.items() if value}


def local_cover(pdf_path):
    cover = Path(pdf_path).with_name("cover.png")
    if not cover.is_file():
        with MUPDF_LOCK:
            if not cover.is_file():
                with pymupdf.open(pdf_path) as doc:
                    page = doc[0]
                    scale = 640 / page.rect.width
                    image = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                    atomic_write(cover, image.tobytes("png"))
    return cover


async def fetch_abstract(client, arxiv_id):
    try:
        response = await client.get(f"https://arxiv.org/abs/{arxiv_id}")
        response.raise_for_status()
        return abs_metadata(response.text)
    except httpx.HTTPError:
        return {}


async def ingest_arxiv(library: Library, body: ArxivInput):
    arxiv_id = normalize_arxiv_id(body.input)
    if not arxiv_id:
        raise HTTPException(400, "Enter a valid arXiv ID or arXiv/alphaXiv paper URL")
    paper_id = arxiv_id.replace("/", "-")
    try:
        return await run_in_threadpool(library.get, paper_id, body.source_item)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
    try:
        async with httpx.AsyncClient(trust_env=True, timeout=45.0, follow_redirects=True) as client:
            download = client.get(f"https://arxiv.org/pdf/{arxiv_id}.pdf")
            supplied = {k: v for k, v in body.model_dump(exclude={"input", "source_item"}).items()
                        if v and (not isinstance(v, str) or v.strip())}
            if "title" in supplied and "abstract" in supplied:
                response, remote = await download, {}
            else:
                response, remote = await asyncio.gather(download, fetch_abstract(client, arxiv_id))
            if response.status_code == 404:
                raise HTTPException(404, "Paper not found on arXiv")
            response.raise_for_status()
            pdf = response.content
            metadata, markdown = await run_in_threadpool(extract, pdf)
            metadata.update(remote)
            metadata.update(supplied)
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Unable to download the paper from arXiv") from exc
    metadata.update(title=metadata["title"] or arxiv_id, source="arxiv", arxiv_id=arxiv_id)
    return await run_in_threadpool(library.create, paper_id, metadata, pdf, markdown, body.source_item)


MAX_PDF_BYTES = 50 * 1024 * 1024


def public_http_url(raw):
    url = httpx.URL(raw).copy_with(fragment=None)
    if url.scheme not in {"http", "https"} or not url.host or url.userinfo or "%" in url.host:
        raise HTTPException(400, "Expected a public HTTP(S) PDF URL")
    if url.port is not None and not 1 <= url.port <= 65535:
        raise HTTPException(400, "Invalid PDF URL port")
    return url.copy_with(raw_path=url.raw_path)


async def download_pdf(url):
    for _ in range(6):
        port = url.port or (443 if url.scheme == "https" else 80)
        records = await asyncio.get_running_loop().getaddrinfo(url.raw_host.decode(), port, type=socket.SOCK_STREAM)
        addresses = [ip_address(record[4][0]) for record in records]
        if not addresses or any(not ip.is_global or ip.is_multicast for ip in addresses):
            raise HTTPException(400, "The PDF URL must resolve to a public IP address")
        # Connect to a validated address. Preserve the original Host and TLS identity.
        address = min(addresses, key=lambda ip: ip.version)
        target = url.copy_with(host=str(address))
        headers = {"Host": url.netloc.decode(), "Accept-Encoding": "identity"}
        async with httpx.AsyncClient(trust_env=False, timeout=15) as client:
            async with client.stream("GET", target, headers=headers,
                                     extensions={"sni_hostname": url.raw_host.decode()}) as response:
                if response.has_redirect_location:
                    url = public_http_url(url.join(response.headers["location"]))
                    continue
                response.raise_for_status()
                length = response.headers.get("content-length", "")
                if length.isdigit() and int(length) > MAX_PDF_BYTES:
                    raise HTTPException(413, "PDF exceeds the 50 MB limit")
                data = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
                    if len(data) + len(chunk) > MAX_PDF_BYTES:
                        raise HTTPException(413, "PDF exceeds the 50 MB limit")
                    data.extend(chunk)
                    if len(data) >= 5 and not data.startswith(b"%PDF-"):
                        raise HTTPException(400, "Expected a PDF beginning with %PDF-")
                return bytes(data)
    raise HTTPException(502, "Too many PDF redirects")


async def ingest_url(library: Library, body: UrlInput):
    try:
        url = public_http_url(body.url)
        paper_id = "url-" + sha256(str(url).encode()).hexdigest()
        try:
            return await run_in_threadpool(library.get, paper_id, body.source_item)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
        async with asyncio.timeout(45):
            pdf = await download_pdf(url)
    except httpx.InvalidURL as exc:
        raise HTTPException(400, "Invalid PDF URL") from exc
    except (httpx.HTTPError, OSError) as exc:
        raise HTTPException(502, "Unable to download this PDF") from exc
    metadata, markdown = await run_in_threadpool(extract, pdf)
    metadata.update({k: v for k, v in body.model_dump(exclude={"url", "source_item"}).items() if v})
    metadata.update(title=metadata["title"] or PurePosixPath(url.path).stem or "Untitled paper",
                    source="url", arxiv_id=None)
    return await run_in_threadpool(library.create, paper_id, metadata, pdf, markdown, body.source_item)
