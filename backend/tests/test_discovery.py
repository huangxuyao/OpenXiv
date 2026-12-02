import httpx
import pytest


async def test_alphaxiv_normalization_cache_and_degradation(client, upstream, monkeypatch):
    from backend.app.services import discovery

    clock = [1000.]
    monkeypatch.setattr(discovery, "monotonic", lambda: clock[0])
    calls = []

    def fetch(request):
        calls.append(request.url)
        if len(calls) > 1:
            return httpx.Response(429)
        assert request.url.host == "api.alphaxiv.org"
        assert dict(request.url.params) == {"pageNum": "1", "pageSize": "3", "sort": "Likes", "interval": "30 Days"}
        return httpx.Response(200, json={"papers": [{
            "universal_paper_id": "2611.17336", "title": "Alpha", "authors": [{"name": "A"}],
            "abstract": "abstract", "feed_description": "short", "paper_summary": {"summary": "long"},
            "metrics": {"total_votes": 9, "visits_count": {"all": 23}, "comments_count": 7},
            "bookmarks_count": 3, "github_stars": 2,
        }]})

    upstream(fetch)
    url = "/api/discover/alphaxiv?page=1&page_size=3&sort=Likes&interval=30%20Days"
    data = (await client.get(url)).json()
    item = data["items"][0]
    assert (item["summary"], item["authors"], item["votes"], item["views"]) == ("short", ["A"], 9, 23)
    assert (item["comments_count"], item["bookmarks_count"]) == (7, 3)
    clock[0] += 599
    assert (await client.get(url)).json()["items"] == [item] and len(calls) == 1
    clock[0] += 2
    stale = (await client.get(url)).json()
    assert stale["degraded"] and stale["stale"] and stale["message"] and stale["items"] == [item]
    empty = (await client.get("/api/discover/alphaxiv")).json()
    assert empty["degraded"] and not empty["stale"] and empty["items"] == []


async def test_daily_papers_and_search(client, upstream):
    def fetch(request):
        if request.url.host == "huggingface.co":
            assert request.url.path == "/api/daily_papers" and request.url.params["limit"] == "30"
            return httpx.Response(200, json=[{"title": "HF", "thumbnail": "thumb.png",
                "publishedAt": "2026-11-20", "paper": {"id": "2611.17336", "ai_summary": "short",
                "authors": [{"name": "A"}], "githubStars": 42, "upvotes": 3}}])
        if request.url.host == "api.openalex.org":
            raise httpx.ReadTimeout("timed out")
        assert request.url.path == "/graph/v1/paper/search"
        assert request.url.params["query"] == "graph & vision" and request.url.params["limit"] == "20"
        assert "openAccessPdf" in request.url.params["fields"]
        return httpx.Response(200, json={"data": [{"title": "Search", "authors": [{"name": "B"}],
            "year": 2025, "externalIds": {"ArXiv": "2510.12345"}, "citationCount": 22,
            "openAccessPdf": {"url": "https://example.org/paper.pdf"}}]})

    upstream(fetch)
    hf = (await client.get("/api/discover/hf")).json()["items"][0]
    assert (hf["arxiv_id"], hf["github_stars"], hf["votes"], hf["image_url"]) == ("2611.17336", 42, 3, "thumb.png")
    item = (await client.get("/api/discover/search", params={"q": "graph & vision"})).json()["items"][0]
    assert (item["authors"], item["citation_count"], item["pdf_url"]) == (["B"], 22, "https://example.org/paper.pdf")


@pytest.mark.parametrize("endpoint", ["/api/discover/hf", "/api/discover/search?q=x"])
async def test_malformed_feed_is_degraded(client, upstream, endpoint):
    upstream(lambda _: httpx.Response(200, json={"unexpected": "not a list"}))
    result = await client.get(endpoint)
    assert result.status_code == 200 and result.json()["degraded"] and result.json()["message"]


@pytest.mark.parametrize(("sort", "years", "expected_sort", "year_filter"), [
    ("relevance", {}, None, None),
    ("citations", {"year_from": 2015, "year_to": 2020}, "cited_by_count:desc", "publication_year:2015-2020"),
    ("recent", {"year_from": 2025}, "publication_date:desc", "publication_year:>2024"),
    ("recent", {"year_to": 2019}, "publication_date:desc", "publication_year:<2020"),
])
async def test_openalex_search(client, upstream, sort, years, expected_sort, year_filter):
    def fetch(req):
        assert req.url.host == "api.openalex.org" and req.url.path == "/works"
        params = req.url.params
        assert (params["search"], params["page"], params["per_page"]) == ("attention", "2", "3")
        assert params.get("sort") == expected_sort and params.get("filter") == year_filter
        work = {"id": "https://openalex.org/W123", "display_name": "Attention", "publication_date": "2017-06-12",
                "publication_year": 2017, "cited_by_count": 129000, "abstract_inverted_index": {"is": [1], "this": [0, 2]},
                "authorships": [{"author": {"display_name": "A"}}], "topics": [{"display_name": "AI"}],
                "primary_location": {"source": {"display_name": "NeurIPS"}},
                "best_oa_location": {"pdf_url": "https://papers.example/paper.pdf"}}
        return httpx.Response(200, json={"meta": {"count": 6}, "results": [
            {**work, "ids": {"arxiv": "1706.03762v3"}},
            {**work, "doi": "https://doi.org/10.48550/arXiv.1706.03762"},
            {**work, "locations": [{"landing_page_url": "https://arxiv.org/abs/1706.03762"}]},
        ]})

    upstream(fetch)
    response = await client.get("/api/discover/search", params={"q": "attention", "sort": sort, "page": 1,
                                                                "page_size": 3, **years})
    data = response.json()
    assert data["total_count"] == 6 and not data["has_more"]
    assert [row["arxiv_id"] for row in data["items"]] == ["1706.03762"] * 3
    item = data["items"][0]
    assert (item["source"], item["abstract"], item["authors"], item["topics"]) == ("openalex", "this is this", ["A"], ["AI"])
    assert (item["venue"], item["year"], item["published_date"], item["citation_count"]) == ("NeurIPS", 2017, "2017-06-12", 129000)
    assert item["pdf_url"] == "https://papers.example/paper.pdf"


async def test_sorted_scholar_fallback(client, upstream):
    def fetch(req):
        if req.url.host == "api.openalex.org":
            return httpx.Response(503)
        assert req.url.path.endswith("/search/bulk")
        assert req.url.params["sort"] == "citationCount:desc"
        assert req.url.params["publicationDateOrYear"] == ":2019"
        return httpx.Response(200, json={"total": 2, "data": [{"title": "A"}, {"title": "B", "year": 2017,
            "publicationDate": "2017-06-12", "venue": "NeurIPS", "citationCount": 42}]})
    upstream(fetch)
    data = (await client.get("/api/discover/search?q=attention&sort=citations&year_to=2019&page=1&page_size=1")).json()
    assert not data["degraded"] and not data["has_more"] and data["total_count"] == 2
    row, = data["items"]
    assert (row["title"], row["published_date"], row["venue"], row["citation_count"]) == ("B", "2017-06-12", "NeurIPS", 42)


async def test_sorted_fallback_page_spans_batches(client, upstream):
    def fetch(req):
        if req.url.host == "api.openalex.org":
            return httpx.Response(429)
        assert req.url.params["sort"] == "publicationDate:desc"
        if req.url.params.get("token") == "second":
            return httpx.Response(200, json={"total": 5, "data": [{"title": "D"}, {"title": "E"}]})
        return httpx.Response(200, json={"total": 5, "token": "second", "data": [{"title": n} for n in "ABC"]})

    upstream(fetch)
    data = (await client.get("/api/discover/search?q=attention&sort=recent&page=1&page_size=2")).json()
    assert [item["title"] for item in data["items"]] == ["C", "D"]
    assert data["has_more"] and data["total_count"] == 5


async def test_openalex_empty_page_is_success(client, upstream):
    def fetch(req):
        assert req.url.host == "api.openalex.org"
        return httpx.Response(200, json={"meta": {"count": 0}, "results": []})

    upstream(fetch)
    data = (await client.get("/api/discover/search?q=absent")).json()
    assert data["items"] == [] and not data["degraded"] and not data["has_more"]


@pytest.mark.parametrize(("period", "date", "sort", "expected", "order"), [
    ("day", "2026-11-20", "upvotes", {"date": "2026-11-20"}, ["B", "A", "C"]),
    ("week", "2026-W47", "comments", {"week": "2026-W47"}, ["C", "B", "A"]),
    ("month", "2026-11", "stars", {"month": "2026-11"}, ["B", "C", "A"]),
    ("day", None, "trending", {"sort": "trending"}, ["A", "B", "C"]),
    ("day", "2026-11-20", "trending", {"date": "2026-11-20"}, ["A", "B", "C"]),
])
async def test_hf_history(client, upstream, period, date, sort, expected, order):
    def fetch(req):
        assert dict(req.url.params) == {"limit": "30", **expected}
        return httpx.Response(200, json=[{"paper": {"id": title, "title": title, "githubStars": stars,
            "upvotes": votes}, "numComments": comments} for title, votes, comments, stars in [
            ("A", 2, 0, None), ("B", 8, 1, 3), ("C", None, 4, 1)]])

    upstream(fetch)
    params = {"period": period, "sort": sort}
    if date:
        params["date"] = date
    data = (await client.get("/api/discover/hf", params=params)).json()
    assert [r["title"] for r in data["items"]] == order
    assert next(r for r in data["items"] if r["title"] == "C")["comments_count"] == 4


@pytest.mark.parametrize(("period", "date"), [("week", "2026-11"), ("week", "2025-W53"), ("day", "2026-02-31"), ("month", "2026-13")])
async def test_hf_rejects_invalid_period_date(client, upstream, period, date):
    upstream(lambda _: pytest.fail("Invalid date reached upstream"))
    assert (await client.get("/api/discover/hf", params={"period": period, "date": date})).status_code == 422


async def test_cover_cache(client, upstream, png, tmp_path):
    calls = []
    def fetch(req):
        calls.append(str(req.url))
        return httpx.Response(200, content=png)
    upstream(fetch)
    query = {"arxiv_id": "2611.17336v2"}
    for _ in range(2):
        response = await client.get("/api/discover/cover", params=query)
        assert response.content == png and response.headers["content-type"] == "image/png"
        assert response.headers["cache-control"] == "public, max-age=86400"
    assert calls == ["https://thumbnails.assets.alphaxiv.org/2611.17336v1.png"]
    cached, = (tmp_path / "cache/covers").glob("*.bin")
    assert cached.read_bytes() == png


@pytest.mark.parametrize("url", ["https://example.org/x", "https://huggingface.co.example.org/a",
                                 "file:///etc/passwd", "https://huggingface.co@localhost/x"])
async def test_cover_allowlist(client, upstream, url):
    upstream(lambda _: pytest.fail("Untrusted cover was fetched"))
    assert (await client.get("/api/discover/cover", params={"url": url})).status_code == 400


async def test_cover_validates_redirect(client, upstream):
    def fetch(req):
        assert req.url.host == "huggingface.co"
        return httpx.Response(302, headers={"Location": "https://example.org/private"})
    upstream(fetch)
    assert (await client.get("/api/discover/cover", params={"url": "https://huggingface.co/a"})).status_code == 400


@pytest.mark.parametrize(("period", "fmt"), [("week", "%G-W%V"), ("month", "%Y-%m")])
async def test_hf_current_period_trending(client, upstream, period, fmt):
    from datetime import date

    def fetch(req):
        assert req.url.params[period] == date.today().strftime(fmt)
        assert req.url.params["sort"] == "trending"
        return httpx.Response(200, json=[])
    upstream(fetch)
    assert not (await client.get("/api/discover/hf", params={"period": period, "sort": "trending"})).json()["degraded"]


async def test_missing_cover_is_not_cached(client, upstream, tmp_path):
    upstream(lambda _: httpx.Response(404))
    response = await client.get("/api/discover/cover", params={"url": "https://cdn-thumbnails.huggingface.co/x.png"})
    assert response.status_code == 404
    assert not list((tmp_path / "cache/covers").glob("*.bin"))
