from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class DateRange(BaseModel):
    from_: str | None = None
    to: str | None = None

    model_config = {"populate_by_name": True}


class FilterSpec(BaseModel):
    """The locked scope of a chat / the active filters of an explore query."""

    date_range: DateRange | None = None
    filters: dict[str, list[str]] = {}
    keyword: str | None = None
