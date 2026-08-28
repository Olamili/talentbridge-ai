"""
Strict Pydantic V2 financial data models.

CRITICAL: All monetary fields use Python's decimal.Decimal to guarantee
deterministic arithmetic with no floating-point rounding errors.
"""

from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Annotated, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class DocumentType(str, Enum):
    """Supported document types that can be submitted for reconciliation."""

    INVOICE = "invoice"
    PURCHASE_ORDER = "purchase_order"
    RECEIPT = "receipt"
    CREDIT_NOTE = "credit_note"
    STATEMENT = "statement"
    UNKNOWN = "unknown"


class ReconciliationStatus(str, Enum):
    """Overall outcome of a reconciliation run."""

    MATCHED = "matched"           # All checks passed, documents agree
    DISCREPANCY = "discrepancy"   # Arithmetic or cross-document mismatch
    PARTIAL = "partial"           # Some checks passed, others did not
    PENDING = "pending"           # Processing not yet complete
    ERROR = "error"               # Extraction or validation failed


class DiscrepancyType(str, Enum):
    """Fine-grained classification of a detected discrepancy."""

    LINE_TOTAL_MISMATCH = "line_total_mismatch"
    SUBTOTAL_MISMATCH = "subtotal_mismatch"
    TAX_CALCULATION_ERROR = "tax_calculation_error"
    GRAND_TOTAL_MISMATCH = "grand_total_mismatch"
    DOCUMENT_MISMATCH = "document_mismatch"
    MISSING_FIELD = "missing_field"
    DUPLICATE_LINE = "duplicate_line"


# ---------------------------------------------------------------------------
# Monetary type alias (Decimal with scale constraint)
# ---------------------------------------------------------------------------

# Enforce non-negative monetary amounts with 6 decimal place precision.
# Using Decimal ensures exact arithmetic — never float.
MonetaryAmount = Annotated[
    Decimal,
    Field(ge=Decimal("0"), decimal_places=6),
]


# ---------------------------------------------------------------------------
# Core Data Models
# ---------------------------------------------------------------------------


class LineItem(BaseModel):
    """
    A single line on a financial document (invoice, PO, receipt, etc.).

    All monetary fields are Decimal to prevent floating-point drift
    during batch reconciliation across thousands of lines.
    """

    model_config = {"arbitrary_types_allowed": True}

    line_number: int = Field(
        ...,
        ge=1,
        description="1-based position on the source document.",
    )
    description: str = Field(
        ...,
        min_length=1,
        max_length=512,
        description="Human-readable description of the product or service.",
    )
    quantity: Decimal = Field(
        ...,
        gt=Decimal("0"),
        description="Number of units. Must be strictly positive.",
    )
    unit_price: Decimal = Field(
        ...,
        ge=Decimal("0"),
        description="Price per single unit in the document currency. Never float.",
    )
    subtotal: Decimal = Field(
        ...,
        ge=Decimal("0"),
        description="quantity × unit_price for this line. Never float.",
    )
    tax_rate: Optional[Decimal] = Field(
        default=None,
        ge=Decimal("0"),
        le=Decimal("1"),
        description="Optional per-line tax rate as a decimal fraction (e.g., 0.075 = 7.5%).",
    )
    tax_amount: Optional[Decimal] = Field(
        default=None,
        ge=Decimal("0"),
        description="Computed or extracted tax amount for this line. Never float.",
    )
    total_amount: Decimal = Field(
        ...,
        ge=Decimal("0"),
        description="Gross line total inclusive of any tax. Never float.",
    )
    sku: Optional[str] = Field(
        default=None,
        max_length=128,
        description="Stock-keeping unit or product code.",
    )
    notes: Optional[str] = Field(
        default=None,
        max_length=1024,
        description="Freeform annotations from the source document.",
    )

    @field_validator("quantity", "unit_price", "subtotal", "tax_amount", "total_amount", mode="before")
    @classmethod
    def coerce_to_decimal(cls, v: object) -> Decimal:
        """Accept int/float/str inputs and normalise to Decimal."""
        if v is None:
            return v  # type: ignore[return-value]
        try:
            return Decimal(str(v))
        except Exception as exc:
            raise ValueError(f"Cannot convert {v!r} to Decimal: {exc}") from exc

    @model_validator(mode="after")
    def validate_line_arithmetic(self) -> "LineItem":
        """
        Soft arithmetic check: warn if subtotal ≠ quantity × unit_price.
        Hard enforcement is deferred to FinancialValidator so the model
        itself can still hold 'raw extracted' data for audit purposes.
        """
        expected_subtotal = (self.quantity * self.unit_price).quantize(Decimal("0.000001"))
        if abs(expected_subtotal - self.subtotal) > Decimal("0.01"):
            raise ValueError(
                f"Line {self.line_number}: subtotal {self.subtotal} deviates from "
                f"quantity({self.quantity}) × unit_price({self.unit_price}) = {expected_subtotal} "
                f"by more than the allowed tolerance of 0.01."
            )
        return self


class ExtractedDocument(BaseModel):
    """
    Structured representation of a parsed financial document.

    This schema is produced by the AI extraction layer (Phase 2) and
    consumed by FinancialValidator for deterministic cross-checking.
    """

    model_config = {"arbitrary_types_allowed": True}

    document_id: UUID = Field(
        default_factory=uuid4,
        description="System-assigned unique identifier for this extraction.",
    )
    document_type: DocumentType = Field(
        ...,
        description="Classified type of the source document.",
    )
    document_number: Optional[str] = Field(
        default=None,
        max_length=128,
        description="Vendor-issued document reference number (invoice #, PO #, etc.).",
    )
    vendor_name: Optional[str] = Field(
        default=None,
        max_length=256,
        description="Name of the issuing party.",
    )
    vendor_tax_id: Optional[str] = Field(
        default=None,
        max_length=64,
        description="VAT/GST/EIN registration number of the vendor.",
    )
    issue_date: Optional[str] = Field(
        default=None,
        description="Document issue date in ISO 8601 format (YYYY-MM-DD).",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    due_date: Optional[str] = Field(
        default=None,
        description="Payment due date in ISO 8601 format (YYYY-MM-DD).",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    currency: str = Field(
        default="USD",
        min_length=3,
        max_length=3,
        description="ISO 4217 currency code (e.g., USD, EUR, GBP).",
    )
    line_items: list[LineItem] = Field(
        default_factory=list,
        description="Ordered list of line items extracted from the document.",
    )
    subtotal: Decimal = Field(
        ...,
        ge=Decimal("0"),
        description="Pre-tax sum of all line items as stated on the document. Never float.",
    )
    tax_amount: Decimal = Field(
        ...,
        ge=Decimal("0"),
        description="Total tax charged on the document. Never float.",
    )
    total_amount: Decimal = Field(
        ...,
        ge=Decimal("0"),
        description="Grand total payable (subtotal + tax). Never float.",
    )
    raw_text: Optional[str] = Field(
        default=None,
        description="Full raw OCR/extracted text for audit trail.",
    )
    extraction_confidence: Optional[Decimal] = Field(
        default=None,
        ge=Decimal("0"),
        le=Decimal("1"),
        description="AI model confidence score [0, 1] for the extraction.",
    )

    @field_validator("subtotal", "tax_amount", "total_amount", "extraction_confidence", mode="before")
    @classmethod
    def coerce_to_decimal(cls, v: object) -> Optional[Decimal]:
        if v is None:
            return None
        try:
            return Decimal(str(v))
        except Exception as exc:
            raise ValueError(f"Cannot convert {v!r} to Decimal: {exc}") from exc

    @field_validator("currency")
    @classmethod
    def upper_currency(cls, v: str) -> str:
        return v.upper()


# ---------------------------------------------------------------------------
# Discrepancy Detail Model
# ---------------------------------------------------------------------------


class DiscrepancyDetail(BaseModel):
    """Structured record of a single detected discrepancy."""

    model_config = {"arbitrary_types_allowed": True}

    discrepancy_type: DiscrepancyType
    field_name: str = Field(description="Dot-path of the field where the mismatch was found.")
    expected_value: Optional[Decimal] = None
    actual_value: Optional[Decimal] = None
    delta: Optional[Decimal] = Field(
        default=None,
        description="Signed difference: actual − expected. Negative means under-reported.",
    )
    description: str = Field(description="Human-readable explanation of the discrepancy.")
    line_number: Optional[int] = Field(
        default=None,
        description="If line-level, the 1-based line number from the source document.",
    )


# ---------------------------------------------------------------------------
# Reconciliation Report
# ---------------------------------------------------------------------------


class ValidationFlags(BaseModel):
    """
    Boolean outcome flags produced by FinancialValidator.

    Each flag corresponds to one deterministic mathematical check.
    """

    model_config = {"arbitrary_types_allowed": True}

    line_totals_sum_to_subtotal: bool = Field(
        description="True iff Σ(line_item.total_amount) == document.subtotal within tolerance.",
    )
    subtotal_plus_tax_equals_total: bool = Field(
        description="True iff document.subtotal + document.tax_amount == document.total_amount.",
    )
    all_line_arithmetic_valid: bool = Field(
        description="True iff every line's quantity × unit_price == line.subtotal.",
    )
    cross_document_totals_match: bool = Field(
        default=True,
        description="True iff paired documents (e.g., invoice vs PO) agree on grand total.",
    )

    @property
    def fully_valid(self) -> bool:
        """Convenience: returns True only if every flag is True."""
        return all([
            self.line_totals_sum_to_subtotal,
            self.subtotal_plus_tax_equals_total,
            self.all_line_arithmetic_valid,
            self.cross_document_totals_match,
        ])


class ReconciliationReport(BaseModel):
    """
    Top-level output schema of a full reconciliation run.

    Contains the parsed documents, deterministic validation flags,
    exact discrepancy amounts, and a human-readable summary.
    """

    model_config = {"arbitrary_types_allowed": True}

    report_id: UUID = Field(
        default_factory=uuid4,
        description="Unique identifier for this reconciliation report.",
    )
    status: ReconciliationStatus = Field(
        description="Overall outcome of the reconciliation.",
    )
    documents: list[ExtractedDocument] = Field(
        description="All documents included in this reconciliation run.",
    )
    validation_flags: ValidationFlags = Field(
        description="Deterministic boolean outcomes from FinancialValidator.",
    )
    discrepancies: list[DiscrepancyDetail] = Field(
        default_factory=list,
        description="Detailed list of every detected discrepancy.",
    )

    # Exact monetary discrepancies (Decimal — never float)
    subtotal_discrepancy: Decimal = Field(
        default=Decimal("0"),
        description="Σ(line totals) − document subtotal. Zero means perfect match.",
    )
    tax_discrepancy: Decimal = Field(
        default=Decimal("0"),
        description="(subtotal + tax) − total_amount. Zero means perfect match.",
    )
    grand_total_discrepancy: Decimal = Field(
        default=Decimal("0"),
        description="Cross-document grand total delta (invoice total − PO total, etc.).",
    )

    ai_summary: Optional[str] = Field(
        default=None,
        description="Natural-language explanation generated by the AI layer (Phase 2).",
    )
    ai_recommendations: Optional[list[str]] = Field(
        default=None,
        description="Actionable resolution steps suggested by the AI layer (Phase 2).",
    )
    resolution_draft: Optional[str] = Field(
        default=None,
        description="AI-generated draft email for resolving discrepancies.",
    )
    processing_time_ms: Optional[int] = Field(
        default=None,
        ge=0,
        description="End-to-end processing time in milliseconds.",
    )

    @field_validator(
        "subtotal_discrepancy", "tax_discrepancy", "grand_total_discrepancy", mode="before"
    )
    @classmethod
    def coerce_to_decimal(cls, v: object) -> Decimal:
        try:
            return Decimal(str(v))
        except Exception as exc:
            raise ValueError(f"Cannot convert {v!r} to Decimal: {exc}") from exc

    @model_validator(mode="after")
    def derive_status(self) -> "ReconciliationReport":
        """Auto-derive status from validation flags if not explicitly set."""
        if self.status == ReconciliationStatus.PENDING:
            return self
        flags = self.validation_flags
        if flags.fully_valid:
            object.__setattr__(self, "status", ReconciliationStatus.MATCHED)
        elif any([
            not flags.line_totals_sum_to_subtotal,
            not flags.subtotal_plus_tax_equals_total,
            not flags.all_line_arithmetic_valid,
            not flags.cross_document_totals_match,
        ]):
            # Any False flag → at least a discrepancy
            all_false = not any([
                flags.line_totals_sum_to_subtotal,
                flags.subtotal_plus_tax_equals_total,
                flags.all_line_arithmetic_valid,
                flags.cross_document_totals_match,
            ])
            if all_false:
                object.__setattr__(self, "status", ReconciliationStatus.DISCREPANCY)
            else:
                object.__setattr__(self, "status", ReconciliationStatus.PARTIAL)
        return self
