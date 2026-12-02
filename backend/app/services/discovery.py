import asyncio
from collections import OrderedDict
from datetime import date as calendar_date
from hashlib import sha256
from pathlib import Path
import os
import re
from time import monotonic

from fastapi import HTTPException
import httpx

from ..config import atomic_write
from .parser import ARXIV_ID, normalize_arxiv_id


FIELDS = "title,authors,year,abstract,externalIds,citationCount"


def authors(values):
    return [author if isinstance(author, str) else author["name"] for author in (values or [])
            if isinstance(author, str) or (isinstance(author, dict) and author.get("name"))]


def count(row, metrics, *names):
    for source in (metrics, row):
        for name in names:
            if isinstance(value := source.get(name), int):
                return value
    return None


def alpha(row):
    metrics = row.get("metrics") or {}
    abstract = row.get("abstract") or ""
    return {
        "source": "alphaxiv", "arxiv_id": row["universal_paper_id"], "title": row["title"],
        "authors": authors(row.get("authors")), "abstract": abstract,
        "summary": row.get("feed_description") or (row.get("paper_summary") or {}).get("summary") or abstract,
        "topics": row.get("topics") or [], "image_url": row.get("image_url"), "github_url": row.get("github_url"),
        "github_stars": row.get("github_stars"), "votes": metrics.get("public_total_votes", metrics.get("total_votes")),
        "comments_count": count(row, metrics, "comments_count", "comment_count", "num_comments", "total_comments", "comments"),
        "bookmarks_count": count(row, metrics, "bookmarks_count", "bookmark_count", "num_bookmarks", "total_bookmarks", "bookmarks"),
        "views": (metrics.get("visits_count") or {}).get("all"), "published_date": row.get("publication_date"),
    }


def daily(row):
    paper = row["paper"]
    abstract = row.get("summary") or paper.get("summary") or ""
    return {
        "source": "hf", "arxiv_id": paper["id"], "title": row.get("title") or paper["title"],
        "authors": authors(paper.get("authors")), "abstract": abstract, "summary": paper.get("ai_summary") or abstract,
        "image_url": row.get("thumbnail"), "github_url": paper.get("githubRepo"), "github_stars": paper.get("githubStars"),
        "votes": paper.get("upvotes"), "comments_count": row.get("numComments"), "published_date": row.get("publishedAt") or paper.get("publishedAt"),
    }


def openalex(row):
    primary = row.get("primary_location") or {}
    best = row.get("best_oa_location") or {}
    ids = row.get("ids") or {}
    candidates = [ids.get("arxiv"), ids.get("doi"), row.get("doi")]
    for location in [primary, best, *(row.get("locations") or [])]:
        candidates.extend([location.get("landing_page_url"), location.get("pdf_url")])
    arxiv_id = None
    for value in filter(None, candidates):
        value = re.sub(r"^(?:(?:https?://(?:dx\.)?doi\.org/)?10\.48550/arxiv\.|arxiv:)", "", value, flags=re.I)
        arxiv_id = normalize_arxiv_id(value)
        if arxiv_id:
            break

    index = row.get("abstract_inverted_index") or {}
    abstract = " ".join(word for _, word in sorted((pos, word) for word, positions in index.items() for pos in positions))
    return {
        "source": "openalex", "paper_id": row.get("id"), "arxiv_id": arxiv_id,
        "title": row.get("display_name") or row.get("title") or "Untitled",
        "authors": [author["display_name"] for entry in row.get("authorships") or []
                    if (author := entry.get("author")) and author.get("display_name")],
        "abstract": abstract, "summary": abstract, "year": row.get("publication_year"),
        "published_date": row.get("publication_date"), "citation_count": row.get("cited_by_count"),
        "venue": (primary.get("source") or {}).get("display_name"),
        "topics": [topic["display_name"] for topic in row.get("topics") or [] if topic.get("display_name")],
        "pdf_url": best.get("pdf_url") or (row.get("open_access") or {}).get("oa_url"),
    }


def scholar(row):
    return {
        "source": "semantic_scholar", "arxiv_id": (row.get("externalIds") or {}).get("ArXiv"),
        "paper_id": row.get("paperId"), "title": row["title"], "authors": authors(row.get("authors")),
        "abstract": row.get("abstract") or "", "summary": row.get("abstract") or "", "year": row.get("year"),
        "published_date": row.get("publicationDate"), "venue": row.get("venue"),
        "topics": row.get("fieldsOfStudy") or [], "citation_count": row.get("citationCount"), "pdf_url": (row.get("openAccessPdf") or {}).get("url"),
    }


def result(items):
    return {"items": items, "degraded": False, "message": None, "stale": False}


COVER_HOSTS = {"thumbnails.assets.alphaxiv.org", "cdn-thumbnails.huggingface.co", "huggingface.co"}


def validated_cover_url(raw):
    try:
        url = httpx.URL(raw)
        if url.scheme == "https" and url.host in COVER_HOSTS and not url.userinfo and url.port in (None, 443):
            return url.copy_with(fragment=None)
    except (ValueError, httpx.InvalidURL):
        pass
    raise HTTPException(400, "Invalid cover URL")


def cover_type(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    raise HTTPException(404, "Cover unavailable")


def validate_period(period, value):
    patterns = {"day": r"[0-9]{4}-[0-9]{2}-[0-9]{2}", "week": r"[0-9]{4}-W[0-9]{2}", "month": r"[0-9]{4}-[0-9]{2}"}
    try:
        if not re.fullmatch(patterns[period], value):
            raise ValueError
        calendar_date.fromisoformat(value + "-01" if period == "month" else value)
    except ValueError:
        raise HTTPException(422, "Invalid date for the selected period") from None


class Discovery:
    def __init__(self, directory: Path):
        self.covers = directory / "cache" / "covers"
        self.cache = OrderedDict()

    async def _fetch(self, url, params, collection, normalize):
        key = (url, tuple(params.items()))
        cached = self.cache.get(key)
        if cached and monotonic() - cached[0] < 600:
            self.cache.move_to_end(key)
            return cached[1]
        try:
            async with httpx.AsyncClient(trust_env=True, timeout=12.0) as client:
                response = await client.get(url, params=params)
                response.raise_for_status()
                payload = response.json()
                rows = payload
            for name in collection:
                if isinstance(rows, dict) and name in rows:
                    rows = rows[name]
            if not isinstance(rows, list):
                raise ValueError("Expected a list of papers")
            data = result([normalize(row) for row in rows])
            if collection == ("results",):
                data["total_count"] = (payload.get("meta") or {}).get("count")
            if collection == ("data",):
                data.update(total_count=payload.get("total"), next=payload.get("next"), token=payload.get("token"))
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            if isinstance(exc, httpx.HTTPStatusError):
                reason = f"HTTP {exc.response.status_code}"
            elif isinstance(exc, httpx.RequestError):
                reason = "connection unavailable"
            else:
                reason = "invalid feed response"
            return {**(cached[1] if cached else result([])), "degraded": True, "stale": bool(cached),
                    "message": f"Paper feed unavailable ({reason})."}
        self.cache[key] = (monotonic(), data)
        self.cache.move_to_end(key)
        if len(self.cache) > 512:
            self.cache.popitem(last=False)
        return data

    async def alphaxiv(self, sort, interval, page, page_size):
        return await self._fetch("https://api.alphaxiv.org/papers/v3/feed",
            {"sort": sort, "pageNum": page, "pageSize": page_size, "interval": interval}, ("data", "papers"), alpha)

    async def hf(self, limit, period="day", date=None, sort="upvotes"):
        params = {"limit": limit}
        if date is not None:
            validate_period(period, date)
            params["date" if period == "day" else period] = date
        elif period != "day":
            params[period] = calendar_date.today().strftime("%G-W%V" if period == "week" else "%Y-%m")
        if date is None and sort == "trending":
            params["sort"] = "trending"
        data = await self._fetch("https://huggingface.co/api/daily_papers", params, (), daily)
        items = data["items"]
        if sort != "trending":
            field = {"upvotes": "votes", "comments": "comments_count", "stars": "github_stars"}[sort]
            items = sorted(items, key=lambda row: row[field] or 0, reverse=True)
        return {**data, "items": items[:limit]}

    async def cover(self, url, arxiv_id):
        if url is None:
            match = ARXIV_ID.fullmatch(arxiv_id or "")
            if not match:
                raise HTTPException(400, "A cover URL or valid arXiv ID is required")
            url = f"https://thumbnails.assets.alphaxiv.org/{match[1]}v1.png"
        target = validated_cover_url(url)
        path = self.covers / (sha256(str(target).encode()).hexdigest() + ".bin")
        try:
            data = await asyncio.to_thread(path.read_bytes)
            return data, cover_type(data)
        except FileNotFoundError:
            pass
        try:
            async with httpx.AsyncClient(trust_env=True, timeout=10, follow_redirects=False) as client:
                for _ in range(5):
                    async with client.stream("GET", target) as response:
                        if response.has_redirect_location:
                            target = validated_cover_url(target.join(response.headers["location"]))
                            continue
                        response.raise_for_status()
                        data = bytearray()
                        async for chunk in response.aiter_bytes():
                            if len(data) + len(chunk) > 12 * 1024 * 1024:
                                raise HTTPException(404, "Cover too large")
                            data.extend(chunk)
                        media_type = cover_type(data)
                        self.covers.mkdir(parents=True, exist_ok=True)
                        await asyncio.to_thread(atomic_write, path, data)
                        return bytes(data), media_type
        except (httpx.HTTPError, httpx.InvalidURL):
            pass
        raise HTTPException(404, "Cover unavailable")

    async def search(self, query, sort="relevance", year_from=None, year_to=None, page=0, page_size=20):
        params = {"search": query, "page": page + 1, "per_page": page_size}
        if api_key := os.getenv("OPENALEX_API_KEY"):
            params["api_key"] = api_key
        if sort != "relevance":
            params["sort"] = "cited_by_count:desc" if sort == "citations" else "publication_date:desc"
        if year_from is not None or year_to is not None:
            if year_from is None:
                years = f"<{year_to + 1}"
            elif year_to is None:
                years = f">{year_from - 1}"
            else:
                years = f"{year_from}-{year_to}"
            params["filter"] = "publication_year:" + years
        data = await self._fetch("https://api.openalex.org/works", params, ("results",), openalex)
        total = data.get("total_count")
        data = {**data, "has_more": (page + 1) * page_size < total if total is not None else len(data["items"]) == page_size}
        if data["degraded"]:
            fallback = await self._scholar_search(query, sort, year_from, year_to, page * page_size, page_size)
            if not data["stale"] or not fallback["degraded"]:
                return fallback
        return data

    async def _scholar_search(self, query, sort, year_from, year_to, offset, size):
        url = "https://api.semanticscholar.org/graph/v1/paper/search"
        params = {"query": query, "fields": FIELDS + ",openAccessPdf,publicationDate,venue,fieldsOfStudy"}
        if year_from is not None or year_to is not None:
            lower = "" if year_from is None else year_from
            upper = "" if year_to is None else year_to
            params["publicationDateOrYear"] = f"{lower}:{upper}"
        if sort == "relevance":
            data = await self._fetch(url, {**params, "offset": offset, "limit": size}, ("data",), scholar)
            page = dict(data)
            next_offset = page.pop("next", None)
            page.pop("token", None)
            total = page.get("total_count")
            more = offset + size < total if total is not None else len(page["items"]) == size
            page["has_more"] = offset + size < 1000 and (next_offset is not None or more)
            return page

        # Bulk search supplies globally sorted batches and continuation tokens.
        params["sort"] = "citationCount:desc" if sort == "citations" else "publicationDate:desc"
        selected = []
        while True:
            data = await self._fetch(url + "/bulk", params, ("data",), scholar)
            rows = data["items"]
            needed = size - len(selected)
            selected.extend(rows[offset:offset + needed])
            remaining = len(rows) > offset + needed
            offset = max(0, offset - len(rows))
            token = data.get("token")
            if len(selected) == size or not token or data["degraded"] or not rows:
                page = {**data, "items": selected, "has_more": remaining or bool(token)}
                page.pop("token", None)
                page.pop("next", None)
                return page
            params["token"] = token

    async def recommendations(self, arxiv_id):
        if not arxiv_id:
            return result([])
        return await self._fetch(f"https://api.semanticscholar.org/recommendations/v1/papers/forpaper/ARXIV:{arxiv_id}",
            {"limit": 8, "fields": FIELDS}, ("recommendedPapers",), scholar)
