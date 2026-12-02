from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response

router = APIRouter(prefix="/discover")


@router.get("/alphaxiv")
async def alphaxiv(request: Request, sort: Literal["Hot", "Likes", "Views"] = "Hot",
                   interval: Literal["7 Days", "30 Days", "All time"] = "7 Days",
                   page: int = Query(0, ge=0), page_size: int = Query(20, ge=1, le=100)):
    return await request.app.state.discovery.alphaxiv(sort, interval, page, page_size)


@router.get("/hf")
async def hf(request: Request, period: Literal["day", "week", "month"] = "day", date: str | None = None,
             sort: Literal["upvotes", "trending", "comments", "stars"] = "upvotes", limit: int = Query(30, ge=1, le=100)):
    return await request.app.state.discovery.hf(limit, period, date, sort)


@router.get("/cover")
async def cover(request: Request, url: str | None = None, arxiv_id: str | None = None):
    data, media_type = await request.app.state.discovery.cover(url, arxiv_id)
    return Response(data, media_type=media_type, headers={"Cache-Control": "public, max-age=86400"})


@router.get("/search")
async def search(request: Request, q: str = Query(min_length=1),
                 sort: Literal["relevance", "citations", "recent"] = "relevance",
                 year_from: int | None = None, year_to: int | None = None,
                 page: int = Query(0, ge=0), page_size: int = Query(20, ge=1, le=50)):
    if not q.strip() or (year_from is not None and year_to is not None and year_from > year_to):
        raise HTTPException(422, "Enter a query and an ordered year range")
    return await request.app.state.discovery.search(q.strip(), sort, year_from, year_to, page, page_size)
