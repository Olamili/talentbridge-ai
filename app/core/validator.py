"""
Deterministic Financial Validator — pure Python, zero AI dependencies.

All arithmetic uses decimal.Decimal with explicit quantization to avoid
any floating-point accumulation errors during large-batch reconciliation.

Usage
-----
>>> from app.core.validator import FinancialValidator
>>> from app.models.schemas import ExtractedDocument
>>> doc = ExtractedDocument(...)
>>> result = FinancialValidator.validate_document(doc)
>>> result["is_valid"]          # True / False
>>> result["subtotal_discrepancy"]  # Exact Decimal delta
"""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from app.models.schemas import (
    DiscrepancyDetail,
    DiscrepancyType,
    ExtractedDocument,
    LineItem,
    ValidationFlags,
)

# ---------------------------------------------------------------------------
# Precision constants
# ---------------------------------------------------------------------------

#: Scale used for all intermediate calculations (6 decimal places).
CALC_SCALE = Decimal("0.000001")

#: Maximum acceptable absolute difference before flagging a discrepancy.
#: Set to 0.01 (one cent) to allow for minor rounding in source documents.
TOLERANCE = Decimal("0.01")


class FinancialValidator:
    """
    Pure-Python, stateless validation engine for financial documents.

    Every method is a static method — no instantiation required.
    All inputs and outputs use decimal.Decimal for monetary values.
    """

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------

    @staticmethod
    def validate_document(document: ExtractedDocument) -> dict[str, Any]:
        """
        Run all deterministic checks against a single ExtractedDocument.

        Checks performed
        ----------------
        1. Per-line arithmetic:  quantity × unit_price ≈ line.subtotal
        2. Line sum check:       Σ(line.total_amount) ≈ document.subtotal
        3. Grand total check:    document.subtotal + document.tax_amount
                                 ≈ document.total_amount

        Returns
        -------
        dict with keys:
            is_valid                    : bool  — True iff ALL checks pass
            flags                       : ValidationFlags
            discrepancies               : list[DiscrepancyDetail]
            line_sum                    : Decimal — computed Σ(line totals)
            subtotal_discrepancy        : Decimal — computed − stated subtotal
            tax_discrepancy             : Decimal — (sub+tax) − total
            all_line_arithmetic_valid   : bool
            line_arithmetic_errors      : list[dict]  — per-line details
        """
        discrepancies: list[DiscrepancyDetail] = []

        # ── Check 1: Per-line arithmetic ──────────────────────────────
        line_arith_result = FinancialValidator.check_all_line_arithmetic(
            document.line_items
        )

        discrepancies.extend(line_arith_result["discrepancy_details"])

        # ── Check 2: Line totals sum to document subtotal ─────────────
        line_sum_result = FinancialValidator.check_line_totals_sum_to_subtotal(
            line_items=document.line_items,
            stated_subtotal=document.subtotal,
        )

        if not line_sum_result["passes"]:
            discrepancies.append(
                DiscrepancyDetail(
                    discrepancy_type=DiscrepancyType.SUBTOTAL_MISMATCH,
                    field_name="subtotal",
                    expected_value=line_sum_result["computed_sum"],
                    actual_value=document.subtotal,
                    delta=line_sum_result["discrepancy"],
                    description=(
                        f"Sum of line item totals ({line_sum_result['computed_sum']}) "
                        f"does not match the stated document subtotal ({document.subtotal}). "
                        f"Delta: {line_sum_result['discrepancy']}"
                    ),
                )
            )

        # ── Check 3: subtotal + tax == total_amount ───────────────────
        total_check_result = FinancialValidator.check_subtotal_plus_tax_equals_total(
            subtotal=document.subtotal,
            tax_amount=document.tax_amount,
            total_amount=document.total_amount,
        )

        if not total_check_result["passes"]:
            discrepancies.append(
                DiscrepancyDetail(
                    discrepancy_type=DiscrepancyType.GRAND_TOTAL_MISMATCH,
                    field_name="total_amount",
                    expected_value=total_check_result["computed_total"],
                    actual_value=document.total_amount,
                    delta=total_check_result["discrepancy"],
                    description=(
                        f"subtotal({document.subtotal}) + tax({document.tax_amount}) = "
                        f"{total_check_result['computed_total']} but stated total is "
                        f"{document.total_amount}. Delta: {total_check_result['discrepancy']}"
                    ),
                )
            )

        # ── Aggregate flags ───────────────────────────────────────────
        flags = ValidationFlags(
            line_totals_sum_to_subtotal=line_sum_result["passes"],
            subtotal_plus_tax_equals_total=total_check_result["passes"],
            all_line_arithmetic_valid=line_arith_result["all_valid"],
            cross_document_totals_match=True,  # Populated by cross-doc check
        )

        return {
            "is_valid": flags.fully_valid,
            "flags": flags,
            "discrepancies": discrepancies,
            "line_sum": line_sum_result["computed_sum"],
            "subtotal_discrepancy": line_sum_result["discrepancy"],
            "tax_discrepancy": total_check_result["discrepancy"],
            "all_line_arithmetic_valid": line_arith_result["all_valid"],
            "line_arithmetic_errors": line_arith_result["errors"],
        }

    @staticmethod
    def validate_cross_document(
        invoice: ExtractedDocument,
        purchase_order: ExtractedDocument,
    ) -> dict[str, Any]:
        """
        Compare two paired documents (e.g., invoice vs. purchase order).

        Checks whether the grand totals match within tolerance and
        returns the signed delta (invoice total − PO total).

        Returns
        -------
        dict with keys:
            passes                  : bool
            invoice_total           : Decimal
            purchase_order_total    : Decimal
            discrepancy             : Decimal  (invoice − PO)
            discrepancy_detail      : DiscrepancyDetail | None
        """
        inv_total = invoice.total_amount.quantize(CALC_SCALE)
        po_total = purchase_order.total_amount.quantize(CALC_SCALE)
        delta = (inv_total - po_total).quantize(CALC_SCALE)
        passes = abs(delta) <= TOLERANCE

        detail: DiscrepancyDetail | None = None
        if not passes:
            detail = DiscrepancyDetail(
                discrepancy_type=DiscrepancyType.DOCUMENT_MISMATCH,
                field_name="total_amount",
                expected_value=po_total,
                actual_value=inv_total,
                delta=delta,
                description=(
                    f"Invoice total ({inv_total}) differs from PO total ({po_total}) "
                    f"by {delta} — exceeds tolerance of {TOLERANCE}."
                ),
            )

        return {
            "passes": passes,
            "invoice_total": inv_total,
            "purchase_order_total": po_total,
            "discrepancy": delta,
            "discrepancy_detail": detail,
        }

    # ------------------------------------------------------------------
    # Core mathematical checks (composable building blocks)
    # ------------------------------------------------------------------

    @staticmethod
    def check_line_totals_sum_to_subtotal(
        line_items: list[LineItem],
        stated_subtotal: Decimal,
    ) -> dict[str, Any]:
        """
        Verify that Σ(line_item.total_amount) equals the stated document subtotal.

        Parameters
        ----------
        line_items:
            All line items from the document.
        stated_subtotal:
            The subtotal as printed / extracted from the document header.

        Returns
        -------
        dict with keys:
            passes          : bool
            computed_sum    : Decimal — exact Σ of line totals
            stated_subtotal : Decimal — original value passed in
            discrepancy     : Decimal — computed_sum − stated_subtotal
        """
        computed_sum = FinancialValidator._sum_line_totals(line_items)
        stated = stated_subtotal.quantize(CALC_SCALE)
        discrepancy = (computed_sum - stated).quantize(CALC_SCALE)
        passes = abs(discrepancy) <= TOLERANCE

        return {
            "passes": passes,
            "computed_sum": computed_sum,
            "stated_subtotal": stated,
            "discrepancy": discrepancy,
        }

    @staticmethod
    def check_subtotal_plus_tax_equals_total(
        subtotal: Decimal,
        tax_amount: Decimal,
        total_amount: Decimal,
    ) -> dict[str, Any]:
        """
        Verify that subtotal + tax_amount equals the stated total_amount.

        This is the most fundamental check in financial reconciliation:
        the grand total MUST equal the pre-tax amount plus all assessed taxes.

        Parameters
        ----------
        subtotal:
            Pre-tax document subtotal.
        tax_amount:
            Total tax charged on the document.
        total_amount:
            Grand total as stated on the document.

        Returns
        -------
        dict with keys:
            passes          : bool
            computed_total  : Decimal — subtotal + tax_amount
            stated_total    : Decimal — total_amount passed in
            discrepancy     : Decimal — computed_total − stated_total
        """
        computed_total = (subtotal + tax_amount).quantize(CALC_SCALE)
        stated_total = total_amount.quantize(CALC_SCALE)
        discrepancy = (computed_total - stated_total).quantize(CALC_SCALE)
        passes = abs(discrepancy) <= TOLERANCE

        return {
            "passes": passes,
            "computed_total": computed_total,
            "stated_total": stated_total,
            "discrepancy": discrepancy,
        }

    @staticmethod
    def check_all_line_arithmetic(
        line_items: list[LineItem],
    ) -> dict[str, Any]:
        """
        For every line item, verify quantity × unit_price ≈ line.subtotal.

        Parameters
        ----------
        line_items:
            All line items to check.

        Returns
        -------
        dict with keys:
            all_valid           : bool — True iff every line passes
            errors              : list[dict] — details for failing lines
            discrepancy_details : list[DiscrepancyDetail]
        """
        errors: list[dict[str, Any]] = []
        discrepancy_details: list[DiscrepancyDetail] = []

        for item in line_items:
            result = FinancialValidator.check_single_line_arithmetic(item)
            if not result["passes"]:
                errors.append({
                    "line_number": item.line_number,
                    "description": item.description,
                    "quantity": item.quantity,
                    "unit_price": item.unit_price,
                    "stated_subtotal": item.subtotal,
                    "computed_subtotal": result["computed_subtotal"],
                    "discrepancy": result["discrepancy"],
                })
                discrepancy_details.append(
                    DiscrepancyDetail(
                        discrepancy_type=DiscrepancyType.LINE_TOTAL_MISMATCH,
                        field_name=f"line_items[{item.line_number}].subtotal",
                        expected_value=result["computed_subtotal"],
                        actual_value=item.subtotal,
                        delta=result["discrepancy"],
                        description=(
                            f"Line {item.line_number} ('{item.description}'): "
                            f"qty({item.quantity}) × price({item.unit_price}) = "
                            f"{result['computed_subtotal']} ≠ stated subtotal {item.subtotal}. "
                            f"Delta: {result['discrepancy']}"
                        ),
                        line_number=item.line_number,
                    )
                )

        return {
            "all_valid": len(errors) == 0,
            "errors": errors,
            "discrepancy_details": discrepancy_details,
        }

    @staticmethod
    def check_single_line_arithmetic(item: LineItem) -> dict[str, Any]:
        """
        Verify quantity × unit_price == item.subtotal for one line item.

        Parameters
        ----------
        item:
            A single LineItem to validate.

        Returns
        -------
        dict with keys:
            passes              : bool
            computed_subtotal   : Decimal
            stated_subtotal     : Decimal
            discrepancy         : Decimal — computed − stated
        """
        computed = (item.quantity * item.unit_price).quantize(
            CALC_SCALE, rounding=ROUND_HALF_EVEN
        )
        stated = item.subtotal.quantize(CALC_SCALE)
        discrepancy = (computed - stated).quantize(CALC_SCALE)
        passes = abs(discrepancy) <= TOLERANCE

        return {
            "passes": passes,
            "computed_subtotal": computed,
            "stated_subtotal": stated,
            "discrepancy": discrepancy,
        }

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _sum_line_totals(line_items: list[LineItem]) -> Decimal:
        """
        Compute an exact running sum of all line item total_amounts.

        Uses a sequential accumulator (not sum()) to guarantee
        deterministic Decimal arithmetic without intermediate float
        coercion that could occur in some sum() implementations.
        """
        accumulator = Decimal("0")
        for item in line_items:
            accumulator += item.total_amount.quantize(CALC_SCALE)
        return accumulator.quantize(CALC_SCALE)
