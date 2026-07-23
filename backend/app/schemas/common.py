from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class DateRange(BaseModel):
    # `from` is a Python keyword, so the field is `from_` with an explicit alias.
    # Without the alias, an incoming {"from": ...} was dropped and every consumer
    # (count, SQL scope CTE, qualitative filter) silently ignored the start date.
    from_: str | None = Field(default=None, alias="from")
    to: str | None = None

    model_config = {"populate_by_name": True}


class FilterSpec(BaseModel):
    """The locked scope of a chat / the active filters of an explore query."""

    date_range: DateRange | None = None
    filters: dict[str, list[str]] = {}
    keyword: str | None = None
