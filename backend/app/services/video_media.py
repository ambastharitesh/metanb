"""Resolve playable CloudFront URLs for videos and cache their availability.

The metavideos `video_path` is appended to CFT_VIDEO_BASE_URL to form a URL. The
transcoded output bucket stores QuickTime (.mov/.MOV) sources as .mp4, and older
assets (roughly pre Aug-2025) simply aren't present, so we probe each candidate
URL with a tiny ranged GET and remember the verified result per video_id.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from urllib.parse import quote

import httpx
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from app.config import settings
from app.models import VideoAvailability

# Extensions that the transcoder re-encodes to .mp4 in the output bucket. For these
# we try the path as-is first, then the .mp4-swapped variant.
_TRANSCODED_EXTS = {"mov", "m4v", "avi", "mkv", "wmv", "qt", "3gp", "flv", "mpeg", "mpg", "webm"}


def _encode_path(video_path: str) -> str:
    """URL-encode each path segment, preserving the slashes."""
    return "/".join(quote(seg) for seg in video_path.split("/"))


def build_candidates(video_path: str) -> list[str]:
    """Ordered candidate URLs to try for a given stored video_path."""
    base = settings.CFT_VIDEO_BASE_URL
    path = video_path.strip().lstrip("/")
    candidates = [base + _encode_path(path)]

    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    if ext and ext != "mp4" and ext in _TRANSCODED_EXTS:
        swapped = path[: -(len(ext))] + "mp4"
        candidates.append(base + _encode_path(swapped))
    return candidates


def _probe(client: httpx.Client, url: str) -> bool:
    """True if the URL serves content (2xx/206) for a 1-byte ranged GET."""
    try:
        r = client.get(url, headers={"Range": "bytes=0-0"})
        return r.status_code in (200, 206)
    except httpx.HTTPError:
        return False


def _resolve_one(video_path: str | None) -> tuple[bool, str | None]:
    if not video_path:
        return False, None
    candidates = build_candidates(video_path)
    with httpx.Client(
        timeout=settings.VIDEO_CHECK_TIMEOUT_SECONDS, follow_redirects=True
    ) as client:
        for url in candidates:
            if _probe(client, url):
                return True, url
    return False, None


def _fresh_enough(entry: VideoAvailability) -> bool:
    """Available entries never go stale; misses are re-probed after N days."""
    if entry.available:
        return True
    cutoff = datetime.utcnow() - timedelta(days=settings.VIDEO_MISS_RECHECK_DAYS)
    return entry.checked_at is not None and entry.checked_at > cutoff


def resolve(app_db: Session, analytics_db: Session, video_ids: list[int]) -> dict[int, dict]:
    """Return {video_id: {"available": bool, "url": str|None}} for the given ids.

    Uses the app_video_availability cache; anything missing or stale is probed
    (in parallel) against CloudFront and the result is written back.
    """
    ids = [int(v) for v in dict.fromkeys(video_ids) if v is not None]
    if not ids:
        return {}

    cached = {
        row.video_id: row
        for row in app_db.query(VideoAvailability).filter(VideoAvailability.video_id.in_(ids)).all()
    }
    result: dict[int, dict] = {}
    to_probe: list[int] = []
    for vid in ids:
        entry = cached.get(vid)
        if entry is not None and _fresh_enough(entry):
            result[vid] = {"available": entry.available, "url": entry.url}
        else:
            to_probe.append(vid)

    if not to_probe:
        return result

    # Look up the stored paths for the ids we still need to verify.
    stmt = text(
        "SELECT video_id, video_path FROM v_metavideos WHERE video_id IN :ids"
    ).bindparams(bindparam("ids", expanding=True))
    rows = analytics_db.execute(stmt, {"ids": to_probe}).all()
    paths = {int(r[0]): r[1] for r in rows}

    def work(vid: int) -> tuple[int, bool, str | None]:
        available, url = _resolve_one(paths.get(vid))
        return vid, available, url

    workers = max(1, min(settings.VIDEO_CHECK_CONCURRENCY, len(to_probe)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        probed = list(pool.map(work, to_probe))

    now = datetime.utcnow()
    for vid, available, url in probed:
        result[vid] = {"available": available, "url": url}
        entry = cached.get(vid)
        if entry is None:
            app_db.add(
                VideoAvailability(video_id=vid, available=available, url=url, checked_at=now)
            )
        else:
            entry.available = available
            entry.url = url
            entry.checked_at = now
    try:
        app_db.commit()
    except Exception:  # noqa: BLE001 - caching is best-effort
        app_db.rollback()

    return result
