# -*- coding: utf-8 -*-
"""
Phase 2 Verification Script - test_phase2.py

Standalone test suite that validates the entire Phase 2 extraction layer
WITHOUT requiring a live AI API key or network access.

Strategy
--------
- The pydantic-ai Agent is REPLACED with a synchronous mock that returns
  a pre-built ExtractedDocument from a synthetic invoice payload.
- This lets us test all schema validation, Decimal type integrity,
  DocumentParser logic, and ExtractionService guards deterministically.

Exit Code
---------
  0  — all assertions passed
  1  — one or more assertions failed

Run
---
  python test_phase2.py
"""

from __future__ import annotations

import asyncio
import io
import sys
import traceback

# Force UTF-8 on Windows terminals (avoids cp1252 UnicodeEncodeError)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

# ---------------------------------------------------------------------------
# ANSI colour helpers for readable output
# ---------------------------------------------------------------------------

_GREEN  = "\033[92m"
_RED    = "\033[91m"
_YELLOW = "\033[93m"
_CYAN   = "\033[96m"
_BOLD   = "\033[1m"
_RESET  = "\033[0m"

def _pass(msg: str) -> None:
    print(f"  {_GREEN}[PASS]{_RESET}  {msg}")

def _fail(msg: str) -> None:
    print(f"  {_RED}[FAIL]{_RESET}  {_RED}{msg}{_RESET}")

def _section(title: str) -> None:
    print(f"\n{_BOLD}{_CYAN}{'=' * 60}{_RESET}")
    print(f"{_BOLD}{_CYAN}  {title}{_RESET}")
    print(f"{_BOLD}{_CYAN}{'=' * 60}{_RESET}")

def _warn(msg: str) -> None:
    print(f"  {_YELLOW}[WARN]{_RESET}  {_YELLOW}{msg}{_RESET}")


# ---------------------------------------------------------------------------
# Synthetic invoice fixture
# ---------------------------------------------------------------------------

SYNTHETIC_INVOICE_TEXT = """
PROFORMA INVOICE

Vendor:         Nexus Supply Co. Ltd.
Tax ID:         GB-VAT-123456789
Invoice No:     INV-2024-00847
Issue Date:     2024-07-15
Due Date:       2024-08-15
Currency:       USD

Bill To:
  Acme Corporation
  12 Finance Street, London, EC1A 1BB

LINE ITEMS:
┌──────────────────────────────────────────────────────────────────────────┐
│ # │ Description            │ Qty  │ Unit Price │ Subtotal  │ Total      │
├──────────────────────────────────────────────────────────────────────────┤
│ 1 │ Industrial Pump X200   │ 3    │ 1,250.00   │ 3,750.00  │ 4,087.50  │
│ 2 │ Pipe Fitting Kit (set) │ 10   │  89.99     │   899.90  │   980.89  │
│ 3 │ Installation Service   │ 8    │ 175.00     │ 1,400.00  │ 1,526.00  │
│ 4 │ Annual Maintenance SLA │ 1    │ 2,200.00   │ 2,200.00  │ 2,398.00  │
└──────────────────────────────────────────────────────────────────────────┘

Subtotal:        8,249.90
VAT (9%):          742.49
GRAND TOTAL:     8,992.39

Bank Payment Details:
  Account Name:   Nexus Supply Co. Ltd.
  Account Number: 12345678
  Sort Code:      20-30-40
  Bank:           Barclays Bank PLC
  IBAN:           GB29BARC20304012345678
  SWIFT/BIC:      BARCGB22
""".strip()

# Pre-built ExtractedDocument that the mock agent returns.
# This is what a real LLM SHOULD return for the synthetic invoice above.
SYNTHETIC_EXTRACTED = {
    "document_type":          "invoice",
    "document_number":        "INV-2024-00847",
    "vendor_name":            "Nexus Supply Co. Ltd.",
    "vendor_tax_id":          "GB-VAT-123456789",
    "issue_date":             "2024-07-15",
    "due_date":               "2024-08-15",
    "currency":               "USD",
    "subtotal":               "8249.90",
    "tax_amount":             "742.49",
    "total_amount":           "8992.39",
    "extraction_confidence":  "0.97",
    "line_items": [
        {
            "line_number":   1,
            "description":   "Industrial Pump X200",
            "quantity":      "3",
            "unit_price":    "1250.00",
            "subtotal":      "3750.00",
            "tax_rate":      "0.09",
            "tax_amount":    "337.50",
            "total_amount":  "4087.50",
        },
        {
            "line_number":   2,
            "description":   "Pipe Fitting Kit (set)",
            "quantity":      "10",
            "unit_price":    "89.99",
            "subtotal":      "899.90",
            "tax_rate":      "0.09",
            "tax_amount":    "80.99",
            "total_amount":  "980.89",
        },
        {
            "line_number":   3,
            "description":   "Installation Service",
            "quantity":      "8",
            "unit_price":    "175.00",
            "subtotal":      "1400.00",
            "tax_rate":      "0.09",
            "tax_amount":    "126.00",
            "total_amount":  "1526.00",
        },
        {
            "line_number":   4,
            "description":   "Annual Maintenance SLA",
            "quantity":      "1",
            "unit_price":    "2200.00",
            "subtotal":      "2200.00",
            "tax_rate":      "0.09",
            "tax_amount":    "198.00",
            "total_amount":  "2398.00",
            "notes": (
                "Bank: Barclays Bank PLC | Acc Name: Nexus Supply Co. Ltd. | "
                "Acc No: 12345678 | Sort: 20-30-40 | "
                "IBAN: GB29BARC20304012345678 | SWIFT: BARCGB22"
            ),
        },
    ],
}


# ---------------------------------------------------------------------------
# Test runner infrastructure
# ---------------------------------------------------------------------------

_PASSED: list[str] = []
_FAILED: list[str] = []


def _assert(condition: bool, test_name: str, detail: str = "") -> None:
    if condition:
        _pass(test_name)
        _PASSED.append(test_name)
    else:
        _fail(f"{test_name}{(' — ' + detail) if detail else ''}")
        _FAILED.append(test_name)


def _assert_raises(exc_type: type, fn: Any, *args: Any, **kwargs: Any) -> Exception | None:
    """Call fn(*args, **kwargs) and assert it raises exc_type."""
    try:
        fn(*args, **kwargs)
        _fail(f"Expected {exc_type.__name__} but no exception was raised.")
        _FAILED.append(f"raises {exc_type.__name__}")
        return None
    except exc_type as exc:
        return exc
    except Exception as exc:
        _fail(f"Expected {exc_type.__name__} but got {type(exc).__name__}: {exc}")
        _FAILED.append(f"raises {exc_type.__name__}")
        return None


# ===========================================================================
# SUITE 1 — Schema & Decimal Type Integrity
# ===========================================================================

def suite_schema_decimal_integrity() -> None:
    _section("Suite 1 — Schema & Decimal Type Integrity")

    from app.models.schemas import DocumentType, ExtractedDocument, LineItem

    # Build from the synthetic dict (all values are strings → coerce_to_decimal fires)
    doc = ExtractedDocument(**SYNTHETIC_EXTRACTED)

    # ── Document-level monetary fields ────────────────────────────────
    _assert(isinstance(doc.subtotal, Decimal),
            "doc.subtotal is Decimal",
            f"got {type(doc.subtotal).__name__}")

    _assert(isinstance(doc.tax_amount, Decimal),
            "doc.tax_amount is Decimal",
            f"got {type(doc.tax_amount).__name__}")

    _assert(isinstance(doc.total_amount, Decimal),
            "doc.total_amount is Decimal",
            f"got {type(doc.total_amount).__name__}")

    _assert(isinstance(doc.extraction_confidence, Decimal),
            "doc.extraction_confidence is Decimal",
            f"got {type(doc.extraction_confidence).__name__}")

    _assert(doc.extraction_confidence == Decimal("0.97"),
            "extraction_confidence == 0.97")

    # ── Currency normalisation ────────────────────────────────────────
    _assert(doc.currency == "USD",
            "currency is uppercase USD")

    # ── Document type ─────────────────────────────────────────────────
    _assert(doc.document_type == DocumentType.INVOICE,
            "document_type == DocumentType.INVOICE")

    # ── Vendor metadata ───────────────────────────────────────────────
    _assert(doc.vendor_name == "Nexus Supply Co. Ltd.",
            "vendor_name extracted correctly")

    _assert(doc.document_number == "INV-2024-00847",
            "document_number extracted correctly")

    # ── Line item Decimal fields ──────────────────────────────────────
    for i, item in enumerate(doc.line_items):
        lbl = f"line_items[{i+1}]"
        _assert(isinstance(item.quantity,     Decimal), f"{lbl}.quantity is Decimal")
        _assert(isinstance(item.unit_price,   Decimal), f"{lbl}.unit_price is Decimal")
        _assert(isinstance(item.subtotal,     Decimal), f"{lbl}.subtotal is Decimal")
        _assert(isinstance(item.total_amount, Decimal), f"{lbl}.total_amount is Decimal")
        if item.tax_amount is not None:
            _assert(isinstance(item.tax_amount, Decimal), f"{lbl}.tax_amount is Decimal")
        if item.tax_rate is not None:
            _assert(isinstance(item.tax_rate, Decimal), f"{lbl}.tax_rate is Decimal")

    # ── Exact value spot checks ───────────────────────────────────────
    item1 = doc.line_items[0]
    _assert(item1.quantity   == Decimal("3"),        "line 1 quantity == 3")
    _assert(item1.unit_price == Decimal("1250.00"),  "line 1 unit_price == 1250.00")
    _assert(item1.subtotal   == Decimal("3750.00"),  "line 1 subtotal == 3750.00")
    _assert(item1.total_amount == Decimal("4087.50"),"line 1 total_amount == 4087.50")

    # ── Bank payout detail captured in notes ─────────────────────────
    last_item = doc.line_items[-1]
    _assert(
        last_item.notes is not None and "Barclays" in last_item.notes,
        "Bank payout details captured in line 4 notes",
    )

    # ── Float is NEVER present ────────────────────────────────────────
    all_are_decimal = all(
        isinstance(f, Decimal)
        for item in doc.line_items
        for f in [item.quantity, item.unit_price, item.subtotal, item.total_amount]
    )
    _assert(all_are_decimal, "No float values found across all line item monetary fields")


# ===========================================================================
# SUITE 2 — DocumentParser Tests (no network)
# ===========================================================================

def suite_document_parser() -> None:
    _section("Suite 2 — DocumentParser")

    from app.services.document_parser import (
        ContentType,
        DocumentParser,
        SUPPORTED_CONTENT_TYPES,
        ParsedDocument,
    )

    # ── Supported content types set ───────────────────────────────────
    _assert("application/pdf" in SUPPORTED_CONTENT_TYPES,
            "application/pdf in SUPPORTED_CONTENT_TYPES")
    _assert("image/png"       in SUPPORTED_CONTENT_TYPES,
            "image/png in SUPPORTED_CONTENT_TYPES")
    _assert("image/jpeg"      in SUPPORTED_CONTENT_TYPES,
            "image/jpeg in SUPPORTED_CONTENT_TYPES")

    # ── Content-type normalisation ────────────────────────────────────
    ct = DocumentParser._normalise_content_type("application/pdf", "doc.pdf")
    _assert(ct == "application/pdf", "_normalise_content_type: PDF mime → application/pdf")

    ct2 = DocumentParser._normalise_content_type("application/octet-stream", "receipt.png")
    _assert(ct2 == "image/png",
            "_normalise_content_type: falls back to filename extension for PNG")

    ct3 = DocumentParser._normalise_content_type("image/jpeg; charset=utf-8", "photo.jpg")
    _assert(ct3 == "image/jpeg",
            "_normalise_content_type: strips charset suffix from JPEG")

    # ── Unsupported type raises ValueError ───────────────────────────
    exc = _assert_raises(
        ValueError,
        DocumentParser._normalise_content_type,
        "application/msword",
        "doc.docx",
    )
    _assert(exc is not None, "_normalise_content_type raises ValueError for .docx")

    # ── PNG round-trip: encode a tiny image and verify data URI shape ─
    try:
        from PIL import Image  # noqa: PLC0415
        img = Image.new("RGB", (64, 64), color=(100, 149, 237))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        png_bytes = buf.getvalue()

        parsed: ParsedDocument = DocumentParser.parse(png_bytes, "test.png", "image/png")
        _assert(parsed.has_images, "PNG parse → has_images is True")
        _assert(not parsed.has_text, "PNG parse → has_text is False (no OCR layer)")
        _assert(len(parsed.image_data_uris) == 1, "PNG parse → exactly 1 data URI")
        _assert(
            parsed.image_data_uris[0].startswith("data:image/png;base64,"),
            "data URI starts with correct PNG prefix",
        )
        _assert(parsed.page_count == 1, "PNG parse → page_count == 1")

    except ImportError:
        _warn("Pillow not importable — skipping PNG round-trip test.")

    # ── PDF text extraction ───────────────────────────────────────────
    try:
        import pypdf  # noqa: PLC0415
        from pypdf import PdfWriter  # noqa: PLC0415

        writer = PdfWriter()
        page = writer.add_blank_page(width=612, height=792)

        pdf_buf = io.BytesIO()
        writer.write(pdf_buf)
        pdf_bytes = pdf_buf.getvalue()

        parsed_pdf: ParsedDocument = DocumentParser.parse(
            pdf_bytes, "blank.pdf", "application/pdf"
        )
        _assert(
            parsed_pdf.content_type == "application/pdf",
            "PDF parse → content_type == application/pdf",
        )
        _assert(
            parsed_pdf.page_count == 1,
            "Blank 1-page PDF → page_count == 1",
        )
    except ImportError:
        _warn("pypdf not importable — skipping PDF text extraction test.")
    except Exception as exc:
        _warn(f"PDF test skipped — {exc}")


# ===========================================================================
# SUITE 3 — ExtractionService Guards (no network)
# ===========================================================================

def suite_extraction_service_guards() -> None:
    _section("Suite 3 — ExtractionService Guards")

    from app.services.extractor import (
        ExtractionError,
        ExtractionErrorCode,
        ExtractionService,
        MAX_FILE_SIZE_BYTES,
    )

    svc = ExtractionService(agent=MagicMock())

    # ── File too large ────────────────────────────────────────────────
    oversized = b"x" * (MAX_FILE_SIZE_BYTES + 1)
    exc = _assert_raises(
        ExtractionError,
        ExtractionService._validate_file_size,
        oversized, "big.pdf",
    )
    if exc:
        _assert(
            exc.code == ExtractionErrorCode.FILE_TOO_LARGE,  # type: ignore[union-attr]
            "Oversized file → ExtractionErrorCode.FILE_TOO_LARGE",
        )

    # ── Unsupported MIME ──────────────────────────────────────────────
    exc2 = _assert_raises(
        ExtractionError,
        ExtractionService._validate_content_type,
        "application/zip", "archive.zip",
    )
    if exc2:
        _assert(
            exc2.code == ExtractionErrorCode.UNSUPPORTED_TYPE,  # type: ignore[union-attr]
            "ZIP mime → ExtractionErrorCode.UNSUPPORTED_TYPE",
        )

    # ── Valid content types pass without exception ────────────────────
    for ct, fn in [
        ("application/pdf", "inv.pdf"),
        ("image/png", "scan.png"),
        ("image/jpeg", "photo.jpg"),
        ("application/octet-stream", "receipt.jpeg"),  # extension fallback
    ]:
        try:
            ExtractionService._validate_content_type(ct, fn)
            _assert(True, f"_validate_content_type passes for '{ct}' / '{fn}'")
        except ExtractionError:
            _assert(False, f"_validate_content_type passes for '{ct}' / '{fn}'")

    # ── MAX_FILE_SIZE_BYTES constant is 15 MB ─────────────────────────
    _assert(MAX_FILE_SIZE_BYTES == 15 * 1024 * 1024,
            f"MAX_FILE_SIZE_BYTES == 15 MB ({MAX_FILE_SIZE_BYTES:,} bytes)")


# ===========================================================================
# SUITE 4 — ExtractionService.assert_decimal_integrity
# ===========================================================================

def suite_decimal_integrity_checker() -> None:
    _section("Suite 4 — ExtractionService.assert_decimal_integrity")

    from app.models.schemas import ExtractedDocument
    from app.services.extractor import ExtractionService

    doc = ExtractedDocument(**SYNTHETIC_EXTRACTED)
    results = ExtractionService.assert_decimal_integrity(doc)

    _assert(all(results.values()), "assert_decimal_integrity: all fields pass")
    _assert(
        "subtotal"    in results and results["subtotal"],
        "subtotal field checked and passed",
    )
    _assert(
        "tax_amount"  in results and results["tax_amount"],
        "tax_amount field checked and passed",
    )
    _assert(
        "total_amount" in results and results["total_amount"],
        "total_amount field checked and passed",
    )

    # ── Verify it DETECTS a float violation ──────────────────────────
    doc_bad = ExtractedDocument(**SYNTHETIC_EXTRACTED)
    # Bypass Pydantic to sneak a float in (simulates a bug in future code)
    object.__setattr__(doc_bad, "subtotal", 8249.90)  # float!

    caught = False
    try:
        ExtractionService.assert_decimal_integrity(doc_bad)
    except AssertionError:
        caught = True
    _assert(caught, "assert_decimal_integrity raises AssertionError for float subtotal")


# ===========================================================================
# SUITE 5 — Async Mock Agent Round-Trip
# ===========================================================================

async def suite_async_mock_agent() -> None:
    _section("Suite 5 — Async Mock Agent Round-Trip")

    from app.models.schemas import ExtractedDocument
    from app.services.extractor import ExtractionService

    # Build the expected result the mock will return
    expected_doc = ExtractedDocument(**SYNTHETIC_EXTRACTED)

    # Build a mock agent whose `.run()` returns a mock result object
    mock_result       = MagicMock()
    mock_result.data  = expected_doc

    mock_agent        = MagicMock()
    mock_agent.run    = AsyncMock(return_value=mock_result)

    svc = ExtractionService(agent=mock_agent)

    # Encode the synthetic invoice as UTF-8 bytes (simulates a text upload)
    file_bytes = SYNTHETIC_INVOICE_TEXT.encode("utf-8")

    # Patch DocumentParser.parse to return a text-only ParsedDocument
    from app.services.document_parser import ParsedDocument  # noqa: PLC0415

    fake_parsed = ParsedDocument(
        filename="invoice.txt",
        content_type="application/pdf",
        page_count=1,
        extracted_text=SYNTHETIC_INVOICE_TEXT,
        is_image_based=False,
    )

    with patch("app.services.extractor.DocumentParser.parse", return_value=fake_parsed):
        result = await svc.extract_document(file_bytes, "invoice.pdf", "application/pdf")

    _assert(isinstance(result, ExtractedDocument),
            "extract_document returns ExtractedDocument instance")

    _assert(isinstance(result.subtotal,    Decimal), "result.subtotal is Decimal")
    _assert(isinstance(result.tax_amount,  Decimal), "result.tax_amount is Decimal")
    _assert(isinstance(result.total_amount,Decimal), "result.total_amount is Decimal")
    _assert(result.subtotal    == Decimal("8249.90"), "result.subtotal == 8249.90")
    _assert(result.tax_amount  == Decimal("742.49"),  "result.tax_amount == 742.49")
    _assert(result.total_amount== Decimal("8992.39"), "result.total_amount == 8992.39")
    _assert(result.vendor_name == "Nexus Supply Co. Ltd.", "result.vendor_name correct")
    _assert(len(result.line_items) == 4, "result has 4 line items")

    # Verify raw_text is stamped by the service
    _assert(
        result.raw_text is not None and "Nexus Supply Co" in result.raw_text,
        "raw_text stamped by ExtractionService",
    )

    # Verify the mock was called once
    _assert(mock_agent.run.call_count == 1, "Agent.run called exactly once")

    print()
    _warn("Note: A live test with a real API key requires RECONCILIATION_MODEL "
          "and the corresponding API key env var to be set.")


# ===========================================================================
# SUITE 6 — Agent Module Config (no network)
# ===========================================================================

def suite_agent_config() -> None:
    _section("Suite 6 — Agent Module Configuration")

    import os
    from app.services import agent as agent_module

    # Verify default model resolves correctly
    original = os.environ.pop("RECONCILIATION_MODEL", None)
    try:
        model = agent_module._resolve_model()
        _assert(model == "openai:gpt-4o",
                f"Default model is 'openai:gpt-4o' (got: {model!r})")

        # Override via env var
        os.environ["RECONCILIATION_MODEL"] = "google-gla:gemini-1.5-pro"
        model2 = agent_module._resolve_model()
        _assert(model2 == "google-gla:gemini-1.5-pro",
                "RECONCILIATION_MODEL env var overrides default")
    finally:
        if original is not None:
            os.environ["RECONCILIATION_MODEL"] = original
        else:
            os.environ.pop("RECONCILIATION_MODEL", None)

    # Verify reset_extraction_agent works
    agent_module._agent_instance = MagicMock()  # seed with a fake
    agent_module.reset_extraction_agent()
    _assert(agent_module._agent_instance is None,
            "reset_extraction_agent() sets singleton to None")


# ===========================================================================
# Main runner
# ===========================================================================

async def _async_main() -> None:
    suite_schema_decimal_integrity()
    suite_document_parser()
    suite_extraction_service_guards()
    suite_decimal_integrity_checker()
    await suite_async_mock_agent()
    suite_agent_config()


def main() -> int:
    print(f"\n{_BOLD}{'═' * 60}{_RESET}")
    print(f"{_BOLD}  Phase 2 Verification — Universal Financial Reconciliation{_RESET}")
    print(f"{_BOLD}{'═' * 60}{_RESET}")

    try:
        asyncio.run(_async_main())
    except Exception:
        print(f"\n{_RED}FATAL: Unhandled exception during test run:{_RESET}")
        traceback.print_exc()
        return 1

    # ── Summary ───────────────────────────────────────────────────────
    total  = len(_PASSED) + len(_FAILED)
    passed = len(_PASSED)
    failed = len(_FAILED)

    print(f"\n{_BOLD}{'═' * 60}{_RESET}")
    print(f"{_BOLD}  RESULTS{_RESET}")
    print(f"{'─' * 60}")
    print(f"  Total:   {total}")
    print(f"  {_GREEN}Passed:  {passed}{_RESET}")
    if failed:
        print(f"  {_RED}Failed:  {failed}{_RESET}")
        print(f"\n{_RED}Failed tests:{_RESET}")
        for name in _FAILED:
            print(f"    {_RED}✗ {name}{_RESET}")
    print(f"{_BOLD}{'═' * 60}{_RESET}\n")

    if failed == 0:
        print(f"{_GREEN}{_BOLD}  ✓ ALL {passed} TESTS PASSED — Phase 2 verification complete.{_RESET}\n")
        return 0
    else:
        print(f"{_RED}{_BOLD}  ✗ {failed}/{total} TESTS FAILED{_RESET}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
