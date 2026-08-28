"""
Async SQLite Database Session — app/db/session.py

Configures SQLAlchemy's async engine backed by aiosqlite.
Provides:
  - `engine`          — the async SQLAlchemy engine (module-level singleton)
  - `init_db()`       — creates all tables on first run
  - `get_session()`   — FastAPI dependency that yields an AsyncSession

SQLite file location
---------------------
Default: `./reconciliation.db` relative to the working directory.
Override via the DATABASE_URL environment variable, e.g.:
    DATABASE_URL=sqlite+aiosqlite:///./data/prod.db
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel import SQLModel

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Engine configuration
# ---------------------------------------------------------------------------

_DEFAULT_DB_URL = "sqlite+aiosqlite:///./reconciliation.db"

DATABASE_URL: str = os.getenv("DATABASE_URL", _DEFAULT_DB_URL)

engine = create_async_engine(
    DATABASE_URL,
    echo=False,          # Set True for SQL query logging during development
    future=True,
    connect_args={
        "check_same_thread": False,  # Required for SQLite with async
    },
)

# ---------------------------------------------------------------------------
# Session factory
# ---------------------------------------------------------------------------

AsyncSessionLocal = sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,   # Prevent DetachedInstanceError after commits
    autocommit=False,
    autoflush=False,
)

# ---------------------------------------------------------------------------
# Table initialisation
# ---------------------------------------------------------------------------


async def init_db() -> None:
    """
    Create all SQLModel/SQLAlchemy tables that don't already exist.

    Called once during FastAPI startup via the lifespan context manager.
    Safe to call on every startup — existing tables are left untouched.
    """
    # Import all table models so SQLModel's metadata is populated
    from app.models import db_models  # noqa: F401 — side-effect import

    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    logger.info("Database initialised — tables ready at %s", DATABASE_URL)


async def dispose_db() -> None:
    """
    Dispose of the async engine connection pool.

    Called during FastAPI shutdown to release SQLite file locks cleanly.
    """
    await engine.dispose()
    logger.info("Database engine disposed.")


# ---------------------------------------------------------------------------
# FastAPI dependency
# ---------------------------------------------------------------------------


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that yields a database session per request.

    Usage in a route
    ----------------
    >>> from fastapi import Depends
    >>> from app.db.session import get_session
    >>> from sqlalchemy.ext.asyncio import AsyncSession
    >>>
    >>> @router.get("/example")
    >>> async def example(session: AsyncSession = Depends(get_session)):
    ...     ...

    The session is automatically committed on success and rolled back on
    any unhandled exception, then closed in all cases.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
