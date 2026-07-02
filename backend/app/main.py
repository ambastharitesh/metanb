from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.config import settings
from app.core.database import Base, app_engine

# Import models so create_all sees them.
import app.models  # noqa: F401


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

    @app.get("/")
    def root():
        return {"name": settings.APP_NAME, "version": settings.APP_VERSION}

    return app


app = create_app()
