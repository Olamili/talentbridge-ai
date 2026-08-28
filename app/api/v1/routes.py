"""
API v1 Routes — app/api/v1/routes.py

Endpoints
---------
POST /api/v1/reconcile
    Upload invoice (required) + PO (optional) for AI extraction and
    deterministic reconciliation.  Persists a ReconciliationRecord and
    returns the full ReconciliationReport as JSON.

GET  /api/v1/reconciliations
    Paginated audit history of all past reconciliation records.

GET  /api/v1/reconciliations/{record_id}
    Full detail for a single record including the complete report payload.

Error mapping
-------------
ExtractionErrorCode → HTTP status:
    FILE_TOO_LARGE      → 413
    UNSUPPORTED_TYPE    → 415
    EMPTY_DOCUMENT      → 422
    PARSE_FAILURE       → 422
    VALIDATION_FAILURE  → 422
    AGENT_FAILURE       → 502
"""

from __future__ import annotations

import json
import logging
from decimal import Decimal
from typing import Any, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.db.session import get_session
from app.models.db_models import ReconciliationRecord
from app.models.schemas import ReconciliationReport, ReconciliationStatus
from app.services.extractor import ExtractionError, ExtractionErrorCode
from app.services.matching_engine import MatchingService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["Reconciliation"])

# ---------------------------------------------------------------------------
# Error code → HTTP status mapping
# ---------------------------------------------------------------------------

_ERROR_CODE_TO_HTTP: dict[ExtractionErrorCode, int] = {
    ExtractionErrorCode.FILE_TOO_LARGE:     status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
    ExtractionErrorCode.UNSUPPORTED_TYPE:   status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    ExtractionErrorCode.EMPTY_DOCUMENT:     status.HTTP_422_UNPROCESSABLE_ENTITY,
    ExtractionErrorCode.PARSE_FAILURE:      status.HTTP_422_UNPROCESSABLE_ENTITY,
    ExtractionErrorCode.VALIDATION_FAILURE: status.HTTP_422_UNPROCESSABLE_ENTITY,
    ExtractionErrorCode.AGENT_FAILURE:      status.HTTP_502_BAD_GATEWAY,
}


def _extraction_error_to_http(exc: ExtractionError) -> HTTPException:
    """Map a typed ExtractionError to a FastAPI HTTPException."""
    http_status = _ERROR_CODE_TO_HTTP.get(
        exc.code, status.HTTP_422_UNPROCESSABLE_ENTITY
    )
    return HTTPException(
        status_code=http_status,
        detail={
            "error_code": exc.code.value,
            "message": exc.detail,
        },
    )


# ---------------------------------------------------------------------------
# Decimal-safe JSON serialisation helper
# ---------------------------------------------------------------------------

def _report_to_json_safe(report: ReconciliationReport) -> dict[str, Any]:
    """
    Serialise a ReconciliationReport to a JSON-safe dict.

    Decimal values are converted to strings to preserve precision.
    FastAPI's default JSON encoder converts Decimal to float — we avoid
    that by explicitly using model_dump with mode='json', then patching
    Decimal instances that survive as strings.

    Pydantic V2's model_dump(mode='json') converts Decimals to strings
    when the field type is Decimal, so this is safe end-to-end.
    """
    return json.loads(
        report.model_dump_json()
    )


def _report_to_db_string(report: ReconciliationReport) -> str:
    """Serialise report to a JSON string suitable for TEXT column storage."""
    return report.model_dump_json()


# ---------------------------------------------------------------------------
# POST /api/v1/reconcile
# ---------------------------------------------------------------------------


@router.post(
    "/reconcile",
    summary="Submit documents for reconciliation",
    response_description="Full reconciliation report with validation flags and discrepancies.",
    status_code=status.HTTP_200_OK,
)
async def reconcile(
    invoice_file: UploadFile = File(
        ...,
        description="Primary financial document (PDF, PNG, or JPEG). Required.",
    ),
    po_file: Optional[UploadFile] = File(
        default=None,
        description="Optional counterpart document (purchase order, statement, etc.).",
    ),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """
    Upload one or two financial documents for AI extraction and reconciliation.

    - **invoice_file**: The primary document — invoice, receipt, credit note, etc.
    - **po_file**: Optional purchase order or counterpart document.

    The engine will:
    1. Extract structured data using AI vision/text models.
    2. Run deterministic arithmetic checks (Phase 1 FinancialValidator).
    3. Cross-check invoice vs. PO totals if both documents are provided.
    4. Persist the results to the audit database.
    5. Return the full ReconciliationReport.

    All monetary values in the response are serialised as **strings** to
    preserve exact Decimal precision (no floating-point rounding).
    """
    # Multipart form-data validation
    if not invoice_file or not invoice_file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An invoice file is required.",
        )
    
    valid_exts = (".pdf", ".png", ".jpg", ".jpeg")
    if not any(invoice_file.filename.lower().endswith(ext) for ext in valid_exts):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format for '{invoice_file.filename}'. Supported formats: PDF, PNG, JPG, JPEG.",
        )

    if po_file and po_file.filename:
        if not any(po_file.filename.lower().endswith(ext) for ext in valid_exts):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file format for PO '{po_file.filename}'. Supported formats: PDF, PNG, JPG, JPEG.",
            )

    matching_svc = MatchingService()

    try:
        report: ReconciliationReport = await matching_svc.process_reconciliation(
            invoice_file=invoice_file,
            po_file=po_file if (po_file and po_file.filename) else None,
        )
    except ExtractionError as exc:
        logger.warning("ExtractionError: %s — %s", exc.code, exc.detail)
        raise _extraction_error_to_http(exc) from exc
    except Exception as exc:
        logger.exception("Unexpected error during reconciliation.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error_code": "INTERNAL_ERROR", "message": str(exc)},
        ) from exc

    if report.status.value in ("discrepancy", "partial") and report.documents:
        from app.services.agent import generate_vendor_dispute_email
        primary_doc = report.documents[0]
        try:
            draft = await generate_vendor_dispute_email(
                invoice_data=primary_doc.model_dump(mode="json"),
                discrepancies=[d.model_dump(mode="json") for d in report.discrepancies]
            )
            report.resolution_draft = draft
        except Exception as e:
            logger.error(f"Failed to generate AP email draft: {e}")

    # ── Extract primary document metadata for the DB record ───────────
    primary_doc = report.documents[0] if report.documents else None

    record = ReconciliationRecord(
        status=report.status.value,
        vendor_name=primary_doc.vendor_name if primary_doc else None,
        document_number=primary_doc.document_number if primary_doc else None,
        currency=primary_doc.currency if primary_doc else "USD",
        net_payable=str(primary_doc.total_amount) if primary_doc else "0",
        subtotal_discrepancy=str(report.subtotal_discrepancy),
        tax_discrepancy=str(report.tax_discrepancy),
        report_payload=_report_to_db_string(report),
    )

    session.add(record)
    await session.flush()   # Populate record.id before commit
    await session.refresh(record)

    # Build JSON-safe response (Decimals → strings)
    response_data = _report_to_json_safe(report)
    response_data["record_id"] = str(record.id)

    logger.info(
        "Reconciliation saved — record_id=%s, status=%s, vendor=%s",
        record.id, report.status, primary_doc.vendor_name if primary_doc else "N/A",
    )
    return response_data


# ---------------------------------------------------------------------------
# GET /api/v1/reconciliations
# ---------------------------------------------------------------------------


@router.get(
    "/reconciliations",
    summary="List reconciliation audit history",
    response_description="Paginated list of past reconciliation records.",
    status_code=status.HTTP_200_OK,
)
async def list_reconciliations(
    page: int = Query(default=1, ge=1, description="Page number (1-based)."),
    page_size: int = Query(default=20, ge=1, le=100, description="Records per page."),
    status_filter: Optional[str] = Query(
        default=None,
        alias="status",
        description="Filter by status: matched | discrepancy | partial | error",
    ),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """
    Retrieve the paginated audit history of all reconciliation runs.

    Results are ordered newest-first.  Use `status` query parameter to
    filter by reconciliation outcome.
    """
    stmt = select(ReconciliationRecord)

    if status_filter:
        stmt = stmt.where(ReconciliationRecord.status == status_filter)

    stmt = stmt.order_by(ReconciliationRecord.created_at.desc())  # type: ignore[union-attr]
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)

    result = await session.execute(stmt)
    records = result.scalars().all()

    # Count total for pagination metadata
    count_stmt = select(ReconciliationRecord)
    if status_filter:
        count_stmt = count_stmt.where(ReconciliationRecord.status == status_filter)
    count_result = await session.execute(count_stmt)
    total = len(count_result.scalars().all())

    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": max(1, -(-total // page_size)),  # ceiling division
        "records": [r.summary() for r in records],
    }


# ---------------------------------------------------------------------------
# GET /api/v1/reconciliations/{record_id}
# ---------------------------------------------------------------------------


@router.get(
    "/reconciliations/{record_id}",
    summary="Get full reconciliation report by ID",
    response_description="Complete reconciliation record including report payload.",
    status_code=status.HTTP_200_OK,
)
async def get_reconciliation(
    record_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """
    Retrieve the full reconciliation report for a specific record ID.

    Returns the complete `ReconciliationReport` payload as JSON,
    along with the database record metadata.
    """
    record = await session.get(ReconciliationRecord, record_id)

    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "RECORD_NOT_FOUND",
                "message": f"No reconciliation record found with id={record_id}",
            },
        )

    return {
        **record.summary(),
        "report": record.report_dict,
    }
