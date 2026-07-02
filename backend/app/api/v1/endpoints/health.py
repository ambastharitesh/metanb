from fastapi import APIRouter
from sqlalchemy import text

from app.core.database import analytics_engine, app_engine

router = APIRouter()


@router.get("/health")
def health() -> dict:
    status = {"app_db": False, "analytics_db": False}
    try:
        with app_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        status["app_db"] = True
    except Exception:
        pass
    try:
        with analytics_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        status["analytics_db"] = True
    except Exception:
        pass
    return {"status": "ok", **status}
