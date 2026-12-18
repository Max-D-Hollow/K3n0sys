"""Database engine and schema bootstrap."""

from __future__ import annotations

import logging
from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .config import Config

log = logging.getLogger("kenosys.db")

_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def get_engine(config: Config | None = None, url: str | None = None) -> Engine:
    global _engine, _SessionLocal
    dsn = url or (config.database_url if config else "")
    if not dsn:
        raise RuntimeError("No database URL configured. Set [database].url or KENOSYS_DATABASE_URL.")
    connect_args = {}
    if dsn.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
    _engine = create_engine(
        dsn,
        pool_pre_ping=True,
        future=True,
        connect_args=connect_args,
        pool_size=10,
        max_overflow=20,
    )
    _SessionLocal = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    if _SessionLocal is None:
        raise RuntimeError("Database not initialised")
    return _SessionLocal


def session_scope() -> Session:
    return get_session_factory()()


def db_dependency() -> Generator[Session, None, None]:
    factory = get_session_factory()
    session = factory()
    try:
        yield session
    finally:
        session.close()


def init_db(config: Config | None = None, url: str | None = None) -> Engine:
    engine = get_engine(config=config, url=url)
    from .models import Base

    Base.metadata.create_all(engine)
    if engine.dialect.name == "postgresql":
        _enable_postgis(engine)
    return engine


def _enable_postgis(engine: Engine) -> None:
    statements = [
        "CREATE EXTENSION IF NOT EXISTS postgis",
        # v0.1 upgrade: geo features became case-scoped. Old rows stay as NULL
        # case_id and are invisible, so no evidence is destroyed.
        "ALTER TABLE geo_features ADD COLUMN IF NOT EXISTS case_id VARCHAR(36) "
        "REFERENCES cases(id) ON DELETE CASCADE",
        "ALTER TABLE geo_features DROP CONSTRAINT IF EXISTS uq_geo_layer_ext",
        """DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'uq_geo_case_layer_ext'
            ) THEN
                ALTER TABLE geo_features
                ADD CONSTRAINT uq_geo_case_layer_ext UNIQUE (case_id, layer, ext_id);
            END IF;
        END $$""",
        "CREATE INDEX IF NOT EXISTS geo_features_case_idx ON geo_features (case_id)",
        # Expression indexes keep geometry available without forcing every
        # deployment to install GeoAlchemy2. They are safe to re-run.
        "CREATE INDEX IF NOT EXISTS assets_geog_gix ON assets "
        "USING gist (ST_SetSRID(ST_MakePoint(lon, lat), 4326))",
        "CREATE INDEX IF NOT EXISTS geo_features_geog_gix ON geo_features "
        "USING gist (ST_SetSRID(ST_MakePoint(lon, lat), 4326))",
    ]
    with engine.begin() as conn:
        for statement in statements:
            try:
                conn.execute(text(statement))
            except Exception as exc:  # pragma: no cover - depends on server extensions
                log.warning("PostGIS bootstrap step skipped: %s (%s)", statement.split("(")[0], exc)


def health() -> dict[str, object]:
    if _engine is None:
        return {"ok": False, "detail": "not initialised"}
    try:
        with _engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            version = conn.execute(text("SHOW server_version")).scalar_one()
            postgis = None
            try:
                postgis = conn.execute(text("SELECT postgis_version()")).scalar_one()
            except Exception:
                postgis = None
        return {"ok": True, "server": version, "postgis": postgis}
    except Exception as exc:
        return {"ok": False, "detail": str(exc)}
