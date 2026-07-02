from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_analytics_db, get_current_user
from app.models import User
from app.schemas.query import AggregateRequest, CountRequest, QueryRequest
from app.services import video_service

router = APIRouter(prefix="/videos", tags=["videos"])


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
