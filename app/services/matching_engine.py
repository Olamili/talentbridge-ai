"""
Matching Engine — app/services/matching_engine.py

`MatchingService` orchestrates the end-to-end reconciliation workflow:

    1. Read raw bytes from FastAPI UploadFile objects.
    2. Run Phase 2 ExtractionService on every uploaded document.
    3. Run Phase 1 FinancialValidator (single-doc or cross-doc mode).
    4. Assemble and return a fully-populated ReconciliationReport.

Single-document flow (invoice only)
-------------------------------------
    validate_document(invoice_doc)
    → ValidationFlags, discrepancies, monetary deltas
    → ReconciliationReport

Cross-document flow (invoice + PO)
-------------------------------------
    validate_document(invoice_doc)   ← per-doc internal arithmetic check
    validate_document(po_doc)
    validate_cross_document(invoice, po)  ← grand-total agreement check
    → merged ValidationFlags + discrepancies
    → ReconciliationReport

Error handling
--------------
ExtractionError from Phase 2 propagates upward untouched — the API
route maps it to the correct HTTP status code.
"""

from __future__ import annotations

import logging
import time
from decimal import Decimal
from typing import Optional

from fastapi import UploadFile

from app.core.validator import FinancialValidator
from app.models.schemas import (
    DocumentType,
    ExtractedDocument,
    ReconciliationReport,
    ReconciliationStatus,
    ValidationFlags,
)
from app.services.extractor import ExtractionService

logger = logging.getLogger(__name__)


class MatchingService:
    """
    Orchestrates multi-document reconciliation.

    Designed to be injected as a FastAPI dependency or instantiated
    directly in tests with a custom ExtractionService (e.g., a mock).

    Parameters
    ----------
    extraction_service:
        Optional ExtractionService instance.  When None, a default
        instance is created (which uses the module-level AI agent).
    """

    def __init__(
        self,
        extraction_service: Optional[ExtractionService] = None,
    ) -> None:
        self._extractor = extraction_service or ExtractionService()

    # ------------------------------------------------------------------
    # Primary entry point
    # ------------------------------------------------------------------

    async def process_reconciliation(
        self,
        invoice_file: UploadFile,
        po_file: Optional[UploadFile] = None,
    ) -> ReconciliationReport:
        """
        Full reconciliation pipeline for one or two uploaded documents.

        Parameters
        ----------
        invoice_file:
            The primary document (invoice, receipt, credit note, etc.).
        po_file:
            Optional counterpart document (purchase order, statement, etc.).
            When provided, a cross-document grand-total check is also run.

        Returns
        -------
        ReconciliationReport
            Fully populated report with validation flags, discrepancies,
            and exact Decimal monetary deltas.

        Raises
        ------
        ExtractionError
            Propagated from ExtractionService on parse / AI failures.
        """
        t_start = time.monotonic()

        # ── Step 1: Extract invoice ───────────────────────────────────
        logger.info("MatchingService: extracting invoice '%s'", invoice_file.filename)
        invoice_bytes = await invoice_file.read()
        invoice_doc: ExtractedDocument = await self._extractor.extract_document(
            file_bytes=invoice_bytes,
            filename=invoice_file.filename or "invoice",
            content_type=invoice_file.content_type or "application/pdf",
        )
        documents: list[ExtractedDocument] = [invoice_doc]

        # ── Step 2: Extract PO (optional) ─────────────────────────────
        po_doc: Optional[ExtractedDocument] = None
        if po_file is not None:
            logger.info("MatchingService: extracting PO '%s'", po_file.filename)
            po_bytes = await po_file.read()
            po_doc = await self._extractor.extract_document(
                file_bytes=po_bytes,
                filename=po_file.filename or "purchase_order",
                content_type=po_file.content_type or "application/pdf",
            )
            documents.append(po_doc)

        # ── Step 3: Run deterministic validation ──────────────────────
        report = self._run_validation(invoice_doc, po_doc, documents)

        elapsed_ms = int((time.monotonic() - t_start) * 1000)
        report = report.model_copy(update={"processing_time_ms": elapsed_ms})

        logger.info(
            "MatchingService: reconciliation complete — status=%s, elapsed=%dms",
            report.status, elapsed_ms,
        )
        return report

    # ------------------------------------------------------------------
    # Validation orchestration
    # ------------------------------------------------------------------

    def _run_validation(
        self,
        invoice_doc: ExtractedDocument,
        po_doc: Optional[ExtractedDocument],
        documents: list[ExtractedDocument],
    ) -> ReconciliationReport:
        """
        Run all FinancialValidator checks and build a ReconciliationReport.
        """
        from app.models.schemas import DiscrepancyDetail  # avoid circular at module level

        all_discrepancies: list[DiscrepancyDetail] = []

        # ── Per-document checks (always run) ──────────────────────────
        invoice_result = FinancialValidator.validate_document(invoice_doc)
        all_discrepancies.extend(invoice_result["discrepancies"])

        po_result = None
        if po_doc is not None:
            po_result = FinancialValidator.validate_document(po_doc)
            all_discrepancies.extend(po_result["discrepancies"])

        # ── Cross-document check (only when both docs present) ────────
        cross_doc_passes = True
        grand_total_discrepancy = Decimal("0")

        if po_doc is not None:
            cross_result = FinancialValidator.validate_cross_document(
                invoice=invoice_doc,
                purchase_order=po_doc,
            )
            cross_doc_passes = cross_result["passes"]
            grand_total_discrepancy = cross_result["discrepancy"]
            if cross_result["discrepancy_detail"] is not None:
                all_discrepancies.append(cross_result["discrepancy_detail"])

        # ── Merge validation flags ────────────────────────────────────
        invoice_flags = invoice_result["flags"]

        # If a PO exists, combine its flags conservatively (AND logic):
        # a single False in any document fails the whole reconciliation.
        if po_result is not None:
            po_flags = po_result["flags"]
            merged_flags = ValidationFlags(
                line_totals_sum_to_subtotal=(
                    invoice_flags.line_totals_sum_to_subtotal
                    and po_flags.line_totals_sum_to_subtotal
                ),
                subtotal_plus_tax_equals_total=(
                    invoice_flags.subtotal_plus_tax_equals_total
                    and po_flags.subtotal_plus_tax_equals_total
                ),
                all_line_arithmetic_valid=(
                    invoice_flags.all_line_arithmetic_valid
                    and po_flags.all_line_arithmetic_valid
                ),
                cross_document_totals_match=cross_doc_passes,
            )
        else:
            merged_flags = ValidationFlags(
                line_totals_sum_to_subtotal=invoice_flags.line_totals_sum_to_subtotal,
                subtotal_plus_tax_equals_total=invoice_flags.subtotal_plus_tax_equals_total,
                all_line_arithmetic_valid=invoice_flags.all_line_arithmetic_valid,
                cross_document_totals_match=True,  # N/A for single-doc
            )

        # ── Determine overall status ──────────────────────────────────
        if merged_flags.fully_valid:
            status = ReconciliationStatus.MATCHED
        elif all_discrepancies:
            # Check if ALL flags failed vs some
            any_pass = any([
                merged_flags.line_totals_sum_to_subtotal,
                merged_flags.subtotal_plus_tax_equals_total,
                merged_flags.all_line_arithmetic_valid,
                merged_flags.cross_document_totals_match,
            ])
            status = ReconciliationStatus.PARTIAL if any_pass else ReconciliationStatus.DISCREPANCY
        else:
            status = ReconciliationStatus.MATCHED

        return ReconciliationReport(
            status=status,
            documents=documents,
            validation_flags=merged_flags,
            discrepancies=all_discrepancies,
            subtotal_discrepancy=invoice_result["subtotal_discrepancy"],
            tax_discrepancy=invoice_result["tax_discrepancy"],
            grand_total_discrepancy=grand_total_discrepancy,
        )

    # ------------------------------------------------------------------
    # Convenience: build a MatchingService with an injected extractor
    # ------------------------------------------------------------------

    @classmethod
    def with_mock_extractor(cls, extracted_doc: ExtractedDocument) -> "MatchingService":
        """
        Factory for testing: creates a MatchingService whose ExtractionService
        always returns `extracted_doc` regardless of the actual file bytes.

        Usage in tests
        --------------
        >>> svc = MatchingService.with_mock_extractor(my_doc)
        >>> report = await svc.process_reconciliation(invoice_file)
        """
        from unittest.mock import AsyncMock  # noqa: PLC0415

        mock_extractor = ExtractionService.__new__(ExtractionService)
        mock_extractor._agent = None
        mock_extractor.extract_document = AsyncMock(return_value=extracted_doc)
        return cls(extraction_service=mock_extractor)
