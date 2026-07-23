from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from sqlalchemy import text

from app.api.v1.router import api_router
from app.config import settings
from app.core.database import Base, app_engine

# Import models so create_all sees them.
import app.models  # noqa: F401


def _ensure_message_columns() -> None:
    """Add the Challenge & Defend columns to app_messages if they're missing.

    MySQL has no portable ADD COLUMN IF NOT EXISTS, so we check information_schema
    first. Idempotent and safe to run on every startup.
    """
    wanted = {
        "kind": "ADD COLUMN kind TEXT NULL",
        "parent_id": "ADD COLUMN parent_id INT NULL",
        "cache_key": "ADD COLUMN cache_key TEXT NULL",
    }
    try:
        with app_engine.begin() as conn:
            existing = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'app_messages'"
                    )
                )
            }
            missing = [ddl for col, ddl in wanted.items() if col not in existing]
            if missing:
                conn.execute(text(f"ALTER TABLE app_messages {', '.join(missing)}"))
                print(f"[startup] app_messages migrated: added {list(wanted)[:len(missing)]}")
    except Exception as exc:  # noqa: BLE001
        print(f"[startup] app_messages column migration skipped: {exc}")


def create_app() -> FastAPI:
    app = FastAPI(title=settings.APP_NAME, version=settings.APP_VERSION)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_router, prefix=settings.API_V1_PREFIX)

    @app.on_event("startup")
    def _startup():
        # Create app_* tables if missing. Safe: only creates tables defined on Base.
        try:
            Base.metadata.create_all(bind=app_engine)
        except Exception as exc:  # noqa: BLE001
            print(f"[startup] could not create app tables: {exc}")

        # Lightweight, idempotent column adds for app_messages (create_all won't
        # ALTER existing tables). Needed for the Challenge & Defend dispute threads.
        _ensure_message_columns()

        # Warm the facet cache in the background so the first New-chat dialog is
        # instant instead of blocking ~15s on cold GROUP BYs.
        import threading

        def _warm_facets():
            from app.core.database import AnalyticsSession
            from app.services import video_service

            db = AnalyticsSession()
            try:
                video_service.get_facets(db)
                print("[startup] facet cache warmed")
            except Exception as exc:  # noqa: BLE001
                print(f"[startup] facet warm failed: {exc}")
            finally:
                db.close()

        threading.Thread(target=_warm_facets, daemon=True).start()

    @app.get("/")
    def root():
        return {"name": settings.APP_NAME, "version": settings.APP_VERSION}

    return app


app = create_app()
