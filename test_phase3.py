# -*- coding: utf-8 -*-
"""
Phase 3 Integration Test — test_phase3.py

Tests the full HTTP API layer using FastAPI's TestClient (sync ASGI test
transport — no network required).

Strategy
--------
- The AI ExtractionService is mocked so tests run without API keys.
- The database uses an in-memory SQLite instance (no file I/O).
- Real FinancialValidator arithmetic is exercised (Phase 1 code).
- All assertions verify HTTP status, JSON structure, and Decimal safety.

Exit Code
---------
  0  — all assertions passed
  1  — one or more assertions failed

Run
---
  python test_phase3.py
"""

from __future__ import annotations

import asyncio
import io
import json
import sys
import traceback
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

# Force UTF-8 output on Windows terminals
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# ---------------------------------------------------------------------------
# ANSI helpers
# ---------------------------------------------------------------------------

_G = "\033[92m"
_R = "\033[91m"
_Y = "\033[93m"
_C = "\033[96m"
_B = "\033[1m"
_X = "\033[0m"

def _pass(msg: str) -> None:  print(f"  {_G}[PASS]{_X}  {msg}")
def _fail(msg: str) -> None:  print(f"  {_R}[FAIL]{_X}  {_R}{msg}{_X}")
def _warn(msg: str) -> None:  print(f"  {_Y}[WARN]{_X}  {_Y}{msg}{_X}")
def _section(t: str) -> None:
    print(f"\n{_B}{_C}{'=' * 62}{_X}")
    print(f"{_B}{_C}  {t}{_X}")
    print(f"{_B}{_C}{'=' * 62}{_X}")

_PASSED: list[str] = []
_FAILED: list[str] = []

def _assert(cond: bool, name: str, detail: str = "") -> None:
    if cond:
        _pass(name); _PASSED.append(name)
    else:
        _fail(f"{name}{(' -- ' + detail) if detail else ''}"); _FAILED.append(name)


# ---------------------------------------------------------------------------
# Shared synthetic document fixture (same as Phase 2 test)
# ---------------------------------------------------------------------------

SYNTHETIC_DOC_DICT = {
    "document_type":         "invoice",
    "document_number":       "INV-2024-00847",
    "vendor_name":           "Nexus Supply Co. Ltd.",
    "vendor_tax_id":         "GB-VAT-123456789",
    "issue_date":            "2024-07-15",
    "due_date":              "2024-08-15",
    "currency":              "USD",
    "subtotal":              "8249.90",
    "tax_amount":            "742.49",
    "total_amount":          "8992.39",
    "extraction_confidence": "0.97",
    "line_items": [
        {
            "line_number": 1, "description": "Industrial Pump X200",
            "quantity": "3", "unit_price": "1250.00",
            "subtotal": "3750.00", "tax_rate": "0.09",
            "tax_amount": "337.50", "total_amount": "4087.50",
        },
        {
            "line_number": 2, "description": "Pipe Fitting Kit (set)",
            "quantity": "10", "unit_price": "89.99",
            "subtotal": "899.90", "tax_rate": "0.09",
            "tax_amount": "80.99", "total_amount": "980.89",
        },
        {
            "line_number": 3, "description": "Installation Service",
            "quantity": "8", "unit_price": "175.00",
            "subtotal": "1400.00", "tax_rate": "0.09",
            "tax_amount": "126.00", "total_amount": "1526.00",
        },
        {
            "line_number": 4, "description": "Annual Maintenance SLA",
            "quantity": "1", "unit_price": "2200.00",
            "subtotal": "2200.00", "tax_rate": "0.09",
            "tax_amount": "198.00", "total_amount": "2398.00",
            "notes": "Bank: Barclays | IBAN: GB29BARC20304012345678",
        },
    ],
}


# ---------------------------------------------------------------------------
# Test client / app fixture factory
# ---------------------------------------------------------------------------

def _make_test_client():
    """
    Build a FastAPI TestClient that:
      - Uses a FILE-based SQLite database (unique per test run, then deleted)
      - Runs init_db() synchronously before the client is created
      - Overrides the get_session dependency with a test-scoped session
      - Bypasses the AI agent (ExtractionService is mocked)
    """
    import os
    import tempfile
    import asyncio as _asyncio
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker
    from sqlmodel import SQLModel
    from fastapi.testclient import TestClient
    from app.models.schemas import ExtractedDocument

    # Create a temp SQLite file for this test run
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    test_db_url = f"sqlite+aiosqlite:///{tmp.name}"

    # Build a dedicated test engine + session factory
    test_engine = create_async_engine(
        test_db_url, connect_args={"check_same_thread": False}, future=True
    )
    TestSessionLocal = sessionmaker(
        bind=test_engine, class_=AsyncSession,
        expire_on_commit=False, autocommit=False, autoflush=False,
    )

    # Create all tables synchronously before the TestClient is used
    async def _setup():
        from app.models import db_models  # noqa: F401 — populate metadata
        async with test_engine.begin() as conn:
            await conn.run_sync(SQLModel.metadata.create_all)

    _asyncio.run(_setup())

    # Override the get_session dependency to use our test DB
    from app.db.session import get_session
    from app.main import app

    async def _override_get_session():
        async with TestSessionLocal() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()

    app.dependency_overrides[get_session] = _override_get_session

    # Build the expected ExtractedDocument the mock will return
    extracted = ExtractedDocument(**SYNTHETIC_DOC_DICT)

    mock_extractor_patch = patch(
        "app.services.matching_engine.ExtractionService.extract_document",
        new_callable=AsyncMock,
        return_value=extracted,
    )

    client = TestClient(app, raise_server_exceptions=True)

    return client, mock_extractor_patch, extracted


# ===========================================================================
# SUITE 1 — POST /api/v1/reconcile
# ===========================================================================

def suite_reconcile_endpoint() -> None:
    _section("Suite 1 -- POST /api/v1/reconcile")

    client, mock_patch, expected_doc = _make_test_client()

    fake_pdf = io.BytesIO(b"%PDF-1.4 fake invoice content")
    fake_pdf.name = "invoice.pdf"

    with mock_patch:
        response = client.post(
            "/api/v1/reconcile",
            files={
                "invoice_file": ("invoice.pdf", fake_pdf, "application/pdf"),
            },
        )

    # ── HTTP status ───────────────────────────────────────────────────
    _assert(response.status_code == 200,
            "POST /reconcile returns HTTP 200",
            f"got {response.status_code}: {response.text[:200]}")

    if response.status_code != 200:
        return   # can't continue without a valid response

    data: dict[str, Any] = response.json()

    # ── Top-level response keys ───────────────────────────────────────
    _assert("record_id"          in data, "Response has 'record_id'")
    _assert("status"             in data, "Response has 'status'")
    _assert("documents"          in data, "Response has 'documents'")
    _assert("validation_flags"   in data, "Response has 'validation_flags'")
    _assert("discrepancies"      in data, "Response has 'discrepancies'")
    _assert("subtotal_discrepancy" in data, "Response has 'subtotal_discrepancy'")
    _assert("tax_discrepancy"    in data, "Response has 'tax_discrepancy'")

    # ── record_id is a valid UUID string ─────────────────────────────
    import uuid
    try:
        uuid.UUID(data["record_id"])
        _assert(True, "record_id is a valid UUID")
    except ValueError:
        _assert(False, "record_id is a valid UUID", f"got: {data['record_id']!r}")

    # ── Status is a valid enum value ──────────────────────────────────
    valid_statuses = {"matched", "discrepancy", "partial", "pending", "error"}
    _assert(data["status"] in valid_statuses,
            f"status is a valid enum value (got: {data['status']!r})")

    # ── Decimals are serialised as strings (not floats) ───────────────
    # In Pydantic V2 model_dump_json(), Decimal → string in JSON.
    subtotal_disc = data.get("subtotal_discrepancy")
    tax_disc      = data.get("tax_discrepancy")

    _assert(isinstance(subtotal_disc, str),
            "subtotal_discrepancy is a JSON string (Decimal-safe)",
            f"got type {type(subtotal_disc).__name__!r} value={subtotal_disc!r}")
    _assert(isinstance(tax_disc, str),
            "tax_discrepancy is a JSON string (Decimal-safe)",
            f"got type {type(tax_disc).__name__!r} value={tax_disc!r}")

    # Verify the string can reconstruct a Decimal exactly
    try:
        Decimal(subtotal_disc)
        _assert(True, "subtotal_discrepancy reconstructs to Decimal without error")
    except Exception as e:
        _assert(False, "subtotal_discrepancy reconstructs to Decimal", str(e))

    # ── Documents array ───────────────────────────────────────────────
    docs = data.get("documents", [])
    _assert(len(docs) >= 1, f"Response documents array has >= 1 entry (got {len(docs)})")

    if docs:
        doc0 = docs[0]
        _assert(doc0.get("vendor_name") == "Nexus Supply Co. Ltd.",
                "Document vendor_name matches synthetic fixture")
        _assert(doc0.get("currency") == "USD",
                "Document currency is USD")

        # Monetary amounts should be strings in JSON
        total_amount = doc0.get("total_amount")
        _assert(isinstance(total_amount, str),
                "document.total_amount is JSON string (Decimal-safe)",
                f"got type={type(total_amount).__name__!r}")

        line_items = doc0.get("line_items", [])
        _assert(len(line_items) == 4,
                f"Document has 4 line items (got {len(line_items)})")

        if line_items:
            li0 = line_items[0]
            _assert(isinstance(li0.get("unit_price"), str),
                    "line_item[0].unit_price is JSON string (Decimal-safe)",
                    f"got type={type(li0.get('unit_price')).__name__!r}")
            _assert(isinstance(li0.get("total_amount"), str),
                    "line_item[0].total_amount is JSON string (Decimal-safe)")

    # ── Validation flags ──────────────────────────────────────────────
    flags = data.get("validation_flags", {})
    _assert(isinstance(flags.get("line_totals_sum_to_subtotal"), bool),
            "validation_flags.line_totals_sum_to_subtotal is bool")
    _assert(isinstance(flags.get("subtotal_plus_tax_equals_total"), bool),
            "validation_flags.subtotal_plus_tax_equals_total is bool")
    _assert(isinstance(flags.get("all_line_arithmetic_valid"), bool),
            "validation_flags.all_line_arithmetic_valid is bool")


# ===========================================================================
# SUITE 2 — GET /api/v1/reconciliations (audit history)
# ===========================================================================

def suite_list_reconciliations() -> None:
    _section("Suite 2 -- GET /api/v1/reconciliations")

    client, mock_patch, _ = _make_test_client()

    # First, POST a record so the list is non-empty
    fake_pdf = io.BytesIO(b"%PDF-1.4 list test invoice")
    with mock_patch:
        post_resp = client.post(
            "/api/v1/reconcile",
            files={"invoice_file": ("inv.pdf", fake_pdf, "application/pdf")},
        )

    _assert(post_resp.status_code == 200, "Setup: POST /reconcile succeeded")

    # Now GET the list
    list_resp = client.get("/api/v1/reconciliations")
    _assert(list_resp.status_code == 200,
            "GET /reconciliations returns HTTP 200",
            f"got {list_resp.status_code}")

    if list_resp.status_code != 200:
        return

    list_data: dict = list_resp.json()

    _assert("records"    in list_data, "Response has 'records' key")
    _assert("total"      in list_data, "Response has 'total' key")
    _assert("page"       in list_data, "Response has 'page' key")
    _assert("page_size"  in list_data, "Response has 'page_size' key")
    _assert("total_pages" in list_data, "Response has 'total_pages' key")

    records = list_data.get("records", [])
    _assert(len(records) >= 1, f"At least 1 record in audit history (got {len(records)})")

    if records:
        r0 = records[0]
        _assert("id"          in r0, "Record has 'id'")
        _assert("status"      in r0, "Record has 'status'")
        _assert("vendor_name" in r0, "Record has 'vendor_name'")
        _assert("net_payable" in r0, "Record has 'net_payable'")
        _assert("created_at"  in r0, "Record has 'created_at'")
        _assert(isinstance(r0.get("net_payable"), str),
                "net_payable in summary is a string (Decimal-safe)")


# ===========================================================================
# SUITE 3 — GET /api/v1/reconciliations/{id}
# ===========================================================================

def suite_get_reconciliation_by_id() -> None:
    _section("Suite 3 -- GET /api/v1/reconciliations/{id}")

    client, mock_patch, _ = _make_test_client()

    # Create a record
    fake_pdf = io.BytesIO(b"%PDF-1.4 detail test invoice")
    with mock_patch:
        post_resp = client.post(
            "/api/v1/reconcile",
            files={"invoice_file": ("inv.pdf", fake_pdf, "application/pdf")},
        )

    _assert(post_resp.status_code == 200, "Setup: POST /reconcile succeeded")
    if post_resp.status_code != 200:
        return

    record_id = post_resp.json().get("record_id")
    _assert(record_id is not None, "record_id present in POST response")

    # Fetch by ID
    detail_resp = client.get(f"/api/v1/reconciliations/{record_id}")
    _assert(detail_resp.status_code == 200,
            f"GET /reconciliations/{record_id} returns HTTP 200",
            f"got {detail_resp.status_code}")

    if detail_resp.status_code != 200:
        return

    detail: dict = detail_resp.json()
    _assert("id"      in detail, "Detail response has 'id'")
    _assert("report"  in detail, "Detail response has 'report' payload")
    _assert("status"  in detail, "Detail response has 'status'")

    report_payload = detail.get("report", {})
    _assert(isinstance(report_payload, dict),   "report is a dict")
    _assert("documents" in report_payload,       "report.documents present")
    _assert("validation_flags" in report_payload,"report.validation_flags present")

    # 404 for unknown ID
    fake_uuid = "00000000-0000-0000-0000-000000000000"
    missing_resp = client.get(f"/api/v1/reconciliations/{fake_uuid}")
    _assert(missing_resp.status_code == 404,
            f"GET with unknown UUID returns HTTP 404 (got {missing_resp.status_code})")


# ===========================================================================
# SUITE 4 — Health endpoints still work
# ===========================================================================

def suite_health_endpoints() -> None:
    _section("Suite 4 -- Health Endpoints")

    client, _, _ = _make_test_client()

    liveness = client.get("/health")
    _assert(liveness.status_code == 200, "GET /health returns 200")
    body = liveness.json()
    _assert(body.get("status") == "ok", "GET /health body.status == 'ok'")
    _assert("version" in body, "GET /health body has 'version'")
    _assert("uptime_seconds" in body, "GET /health body has 'uptime_seconds'")

    readiness = client.get("/health/ready")
    _assert(readiness.status_code == 200, "GET /health/ready returns 200")
    ready_body = readiness.json()
    _assert("checks" in ready_body, "GET /health/ready body has 'checks'")


# ===========================================================================
# SUITE 5 — Error handling: unsupported file type → HTTP 415
# ===========================================================================

def suite_error_handling() -> None:
    _section("Suite 5 -- Error Handling")

    client, _, _ = _make_test_client()

    # ── Unsupported MIME type → 415 ───────────────────────────────────
    bad_file = io.BytesIO(b"PK\x03\x04 fake zip content")
    resp_415 = client.post(
        "/api/v1/reconcile",
        files={"invoice_file": ("document.zip", bad_file, "application/zip")},
    )
    _assert(resp_415.status_code == 415,
            "Unsupported MIME type returns HTTP 415",
            f"got {resp_415.status_code}")

    if resp_415.status_code == 415:
        err = resp_415.json()
        _assert("detail" in err, "415 response has 'detail'")
        _assert(
            err.get("detail", {}).get("error_code") == "UNSUPPORTED_TYPE",
            "415 error_code is UNSUPPORTED_TYPE",
        )

    # ── Missing invoice_file → 422 (FastAPI validation) ───────────────
    resp_missing = client.post("/api/v1/reconcile")
    _assert(resp_missing.status_code == 422,
            "Missing invoice_file returns HTTP 422",
            f"got {resp_missing.status_code}")

    # ── Oversized file → 413 ──────────────────────────────────────────
    # Patch _validate_file_size to raise the error without 15MB allocation
    from app.services.extractor import ExtractionError, ExtractionErrorCode
    with patch(
        "app.services.extractor.ExtractionService._validate_file_size",
        side_effect=ExtractionError(
            ExtractionErrorCode.FILE_TOO_LARGE,
            "File too large for test."
        )
    ):
        big_pdf = io.BytesIO(b"%PDF-1.4 big")
        resp_413 = client.post(
            "/api/v1/reconcile",
            files={"invoice_file": ("big.pdf", big_pdf, "application/pdf")},
        )
    _assert(resp_413.status_code == 413,
            "Oversized file returns HTTP 413",
            f"got {resp_413.status_code}")


# ===========================================================================
# SUITE 6 — DB Model Decimal property round-trip
# ===========================================================================

def suite_db_model_decimal_properties() -> None:
    _section("Suite 6 -- DB Model Decimal Properties")

    from app.models.db_models import ReconciliationRecord
    import datetime, uuid

    record = ReconciliationRecord(
        id=uuid.uuid4(),
        status="matched",
        vendor_name="Test Corp",
        document_number="INV-001",
        currency="USD",
        net_payable="8992.39",
        subtotal_discrepancy="0",
        tax_discrepancy="0",
        created_at=datetime.datetime.now(datetime.timezone.utc),
        report_payload=json.dumps({"test": True}),
    )

    _assert(isinstance(record.net_payable_decimal, Decimal),
            "net_payable_decimal is Decimal")
    _assert(record.net_payable_decimal == Decimal("8992.39"),
            "net_payable_decimal == 8992.39")
    _assert(isinstance(record.subtotal_discrepancy_decimal, Decimal),
            "subtotal_discrepancy_decimal is Decimal")
    _assert(record.tax_discrepancy_decimal == Decimal("0"),
            "tax_discrepancy_decimal == 0")
    _assert(record.report_dict == {"test": True},
            "report_dict deserialises correctly")

    summary = record.summary()
    _assert("id"          in summary, "summary() has 'id'")
    _assert("net_payable" in summary, "summary() has 'net_payable'")
    _assert(isinstance(summary["net_payable"], str),
            "summary() net_payable is string (Decimal-safe)")
    _assert("created_at"  in summary, "summary() has 'created_at'")


# ===========================================================================
# Main runner
# ===========================================================================

def main() -> int:
    print(f"\n{_B}{'=' * 62}{_X}")
    print(f"{_B}  Phase 3 Integration Test - API Routing & Async Persistence{_X}")
    print(f"{_B}{'=' * 62}{_X}")

    suites = [
        suite_reconcile_endpoint,
        suite_list_reconciliations,
        suite_get_reconciliation_by_id,
        suite_health_endpoints,
        suite_error_handling,
        suite_db_model_decimal_properties,
    ]

    for suite_fn in suites:
        try:
            suite_fn()
        except Exception:
            print(f"\n{_R}FATAL in {suite_fn.__name__}:{_X}")
            traceback.print_exc()
            _FAILED.append(suite_fn.__name__ + " [CRASHED]")

    total  = len(_PASSED) + len(_FAILED)
    passed = len(_PASSED)
    failed = len(_FAILED)

    print(f"\n{_B}{'=' * 62}{_X}")
    print(f"{_B}  RESULTS{_X}")
    print(f"{'-' * 62}")
    print(f"  Total:   {total}")
    print(f"  {_G}Passed:  {passed}{_X}")
    if failed:
        print(f"  {_R}Failed:  {failed}{_X}")
        print(f"\n{_R}Failed tests:{_X}")
        for name in _FAILED:
            print(f"    {_R}[FAIL] {name}{_X}")
    print(f"{_B}{'=' * 62}{_X}\n")

    if failed == 0:
        print(f"{_G}{_B}  [OK] ALL {passed} TESTS PASSED - Phase 3 verification complete.{_X}\n")
        return 0
    print(f"{_R}{_B}  [FAIL] {failed}/{total} TESTS FAILED{_X}\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
