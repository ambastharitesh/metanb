from typing import Any

from pydantic import BaseModel

from app.schemas.common import FilterSpec


class QueryRequest(BaseModel):
    filter_spec: FilterSpec = FilterSpec()
    limit: int = 50
    offset: int = 0
    order_by: str = "video_id"
    order_dir: str = "desc"


class CountRequest(BaseModel):
    filter_spec: FilterSpec = FilterSpec()


class AggregateRequest(BaseModel):
    filter_spec: FilterSpec = FilterSpec()
    group_by: list[str]
    metric: str = "count"  # count | percent
    time_bucket: str | None = None  # day | week | month | year (for date_added)
    limit: int = 100


class FacetValue(BaseModel):
    value: Any
    count: int


class FacetsResponse(BaseModel):
    facets: dict[str, list[FacetValue]]
