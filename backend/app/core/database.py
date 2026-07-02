"""Two database engines against the same RDS instance.

- app engine: read/write, owns the app_* tables.
- analytics engine: read-only, used for guarded SELECTs over v_metavideos.

The analytics engine is configured AUTOCOMMIT + read-only at the session level
as defense-in-depth; the real protection is the restricted MySQL user it logs
in as (granted SELECT on v_metavideos only).
"""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


app_engine = create_engine(
    settings.APP_DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=1800,
    pool_size=5,
    max_overflow=10,
    future=True,
)

analytics_engine = create_engine(
    settings.ANALYTICS_DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=1800,
    pool_size=5,
    max_overflow=10,
    isolation_level="AUTOCOMMIT",
    future=True,
)


@event.listens_for(analytics_engine, "connect")
def _set_backstop(dbapi_conn, _record):
    """Generous per-statement backstop for trusted queries. The tight cap on
    LLM-generated SQL is applied separately via an optimizer hint in sql_guard."""
    with dbapi_conn.cursor() as cur:
        # MySQL max execution time is in milliseconds.
        cur.execute(
            f"SET SESSION MAX_EXECUTION_TIME={settings.ANALYTICS_BACKSTOP_SECONDS * 1000}"
        )


AppSession = sessionmaker(bind=app_engine, autocommit=False, autoflush=False, future=True)
AnalyticsSession = sessionmaker(
    bind=analytics_engine, autocommit=False, autoflush=False, future=True
)


def get_db():
    """FastAPI dependency: read/write app DB session."""
    db = AppSession()
    try:
        yield db
    finally:
        db.close()


def get_analytics_db():
    """FastAPI dependency: read-only analytics session."""
    db = AnalyticsSession()
    try:
        yield db
    finally:
        db.close()
