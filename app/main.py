"""
Universal Financial Reconciliation API — Application Entrypoint.

Phase 3: Async database persistence, full API routing, lifespan events.
"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from typing import Any

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.db.session import dispose_db, init_db

# ---------------------------------------------------------------------------
# Lifespan context manager (replaces deprecated on_event decorators)
# ---------------------------------------------------------------------------

_startup_time: float = time.time()


@asynccontextmanager
async def lifespan(app: FastAPI):  # type: ignore[type-arg]
    """
    Manage application startup and shutdown lifecycle.

    Startup:
      - Initialise the async SQLite database (create tables if missing).
      - Record server start time for uptime reporting.

    Shutdown:
      - Dispose the SQLAlchemy async engine connection pool cleanly.
    """
    global _startup_time

    # ── Startup ───────────────────────────────────────────────────────
    _startup_time = time.time()
    await init_db()

    yield  # Application runs here

    # ── Shutdown ──────────────────────────────────────────────────────
    await dispose_db()


# ---------------------------------------------------------------------------
# Application factory
# ---------------------------------------------------------------------------

app = FastAPI(
    title="TalentBridge Consulting API",
    description=(
        "AI-assisted candidate screening for recruiters. "
        "Gemini extracts structured job and CV evidence, "
        "then Python calculates transparent, deterministic candidate scores. "
        "The final score is reproducible from the returned evidence and weights."
    ),
    version="1.0.0",
    contact={
        "name": "TalentBridge Consulting",
        "email": "engineering@talentbridge.consulting",
    },
    license_info={
        "name": "Proprietary",
    },
    openapi_tags=[
        {
            "name": "Health",
            "description": "Liveness and readiness probes for orchestration platforms.",
        },
        {
            "name": "Candidate Screening",
            "description": (
                "CV upload, AI evidence extraction, deterministic matching, "
                "and audit history endpoints."
            ),
        },
    ],
    lifespan=lifespan,
)

# ---------------------------------------------------------------------------
# CORS Middleware
# ---------------------------------------------------------------------------
import os
frontend_url = os.getenv("FRONTEND_URL", "http://localhost:3000").rstrip("/")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[frontend_url, "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Include API routers
# ---------------------------------------------------------------------------

from app.api.v1.routes import router as v1_router  # noqa: E402 — after app creation
from app.api.v1.expense_routes import expense_router  # noqa: E402
from app.api.v1.bank_routes import bank_router  # noqa: E402
from app.api.v1.recruitment_routes import recruitment_router  # noqa: E402
from app.api.v1.sync_routes import sync_router  # noqa: E402

app.include_router(v1_router)
app.include_router(expense_router)
app.include_router(bank_router)
app.include_router(recruitment_router)
app.include_router(sync_router)

# ---------------------------------------------------------------------------
# Health endpoints
# ---------------------------------------------------------------------------


@app.get(
    "/health",
    tags=["Health"],
    summary="Liveness probe",
    response_description="Service is up and responding.",
)
async def health_check() -> dict[str, Any]:
    """
    Simple liveness probe.

    Returns HTTP 200 with a JSON body confirming the service is running.
    Suitable for use as a Kubernetes liveness probe target.
    """
    return {
        "status": "ok",
        "service": "TalentBridge Consulting API",
        "version": app.version,
        "uptime_seconds": round(time.time() - _startup_time, 2),
    }


@app.get(
    "/health/ready",
    tags=["Health"],
    summary="Readiness probe",
    response_description="Service is ready to handle traffic.",
)
async def readiness_check() -> dict[str, Any]:
    """
    Readiness probe for orchestration platforms.

    Checks that the database is accessible and the API layer is wired up.
    """
    from app.db.session import engine  # noqa: PLC0415

    db_ok = False
    try:
        async with engine.connect() as conn:
            await conn.execute(__import__("sqlalchemy").text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    return {
        "status": "ready" if db_ok else "degraded",
        "checks": {
            "api": "ok",
            "validator": "ok",
            "database": "ok" if db_ok else "error",
        },
    }
