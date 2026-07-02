"""Lazy Anthropic client accessor."""
from functools import lru_cache

import anthropic

from app.config import settings


@lru_cache
def get_client() -> anthropic.Anthropic:
    if not settings.ANTHROPIC_API_KEY:
        raise RuntimeError("ANTHROPIC_API_KEY is not configured.")
    return anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
