from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_analytics_db, get_current_user, get_db
from app.models import User
from app.schemas.query import AggregateRequest, CountRequest, QueryRequest
from app.services import video_media, video_service

router = APIRouter(prefix="/videos", tags=["videos"])


class StreamUrlsRequest(BaseModel):
    video_ids: list[int]


@router.get("/facets")
def facets(
    _: User = Depends(get_current_user), db: Session = Depends(get_analytics_db)
):
    return {"facets": video_service.get_facets(db)}


@router.post("/count")
def count(
    req: CountRequest,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_analytics_db),
):
    total = video_service.count_videos(db, req.filter_spec.model_dump(by_alias=True))
    return {"total": total}


@router.post("/query")
def query(
    req: QueryRequest,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_analytics_db),
):
    return video_service.query_videos(db, req)


@router.post("/aggregate")
def aggregate(
    req: AggregateRequest,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_analytics_db),
):
    return video_service.aggregate(db, req)


@router.post("/stream-urls")
def stream_urls(
    req: StreamUrlsRequest,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    analytics_db: Session = Depends(get_analytics_db),
):
    """Resolve playable CloudFront URLs (and availability) for a set of video ids.

    Returns {"items": {video_id: {"available": bool, "url": str|None}}}. Only
    videos with available=true should offer a "View" affordance.
    """
    items = video_media.resolve(db, analytics_db, req.video_ids[:200])
    return {"items": items}
