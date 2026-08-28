"""
SQLModel persistence models for the Reconciliation Engine.

Design decisions
----------------
- `report_payload` stores the full serialised ReconciliationReport as JSON
  text so we never need a complex normalised schema for the report body.
- `net_payable` is stored as a String column to preserve Decimal precision;
  the property `net_payable_decimal` converts it back on read.
- SQLite does not have a native Decimal type, so all monetary values are
  persisted as VARCHAR strings and reconstructed as Decimal on load.
- `created_at` is an ISO 8601 string (SQLite has no native TIMESTAMP with
  timezone); `aiosqlite` drives it via SQLAlchemy's DateTime column.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional
from uuid import UUID, uuid4

from sqlmodel import Column, DateTime, Field, SQLModel, String, Text


class ReconciliationRecord(SQLModel, table=True):
    """
    Persistent audit record for a single reconciliation run.

    Each row corresponds to one POST /reconcile request and captures:
      - Identification metadata (id, vendor, document number)
      - High-level status and monetary summary
      - The complete ReconciliationReport as a JSON string (report_payload)
    """

    __tablename__ = "reconciliation_records"

    # ── Primary key ───────────────────────────────────────────────────
    id: Optional[UUID] = Field(
        default_factory=uuid4,
        primary_key=True,
        description="System-generated unique identifier for this record.",
        sa_column_kwargs={"name": "id"},
    )

    # ── Status ────────────────────────────────────────────────────────
    status: str = Field(
        ...,
        max_length=32,
        description="Reconciliation outcome: matched | discrepancy | partial | error.",
        sa_column=Column(String(32), nullable=False),
    )

    # ── Vendor / document metadata ────────────────────────────────────
    vendor_name: Optional[str] = Field(
        default=None,
        max_length=256,
        description="Vendor name extracted from the invoice.",
        sa_column=Column(String(256), nullable=True),
    )

    document_number: Optional[str] = Field(
        default=None,
        max_length=128,
        description="Primary document reference (invoice #, PO #, etc.).",
        sa_column=Column(String(128), nullable=True),
    )

    currency: str = Field(
        default="USD",
        max_length=3,
        description="ISO 4217 currency code.",
        sa_column=Column(String(3), nullable=False, default="USD"),
    )

    # ── Monetary summary (stored as VARCHAR to preserve Decimal precision) ──
    net_payable: str = Field(
        ...,
        description="Grand total payable, stored as exact decimal string.",
        sa_column=Column(String(32), nullable=False),
    )

    subtotal_discrepancy: str = Field(
        default="0",
        description="Signed discrepancy between line totals and stated subtotal.",
        sa_column=Column(String(32), nullable=False, default="0"),
    )

    tax_discrepancy: str = Field(
        default="0",
        description="Signed discrepancy between (subtotal+tax) and grand total.",
        sa_column=Column(String(32), nullable=False, default="0"),
    )

    # ── Audit timestamps ──────────────────────────────────────────────
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp when this reconciliation was created.",
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )

    # ── Full report payload (JSON) ────────────────────────────────────
    report_payload: str = Field(
        ...,
        description="Full ReconciliationReport serialised as a JSON string.",
        sa_column=Column(Text, nullable=False),
    )

    # ── Convenience properties ─────────────────────────────────────────

    @property
    def net_payable_decimal(self) -> Decimal:
        """Return net_payable as a Decimal (reconstituted from stored string)."""
        return Decimal(self.net_payable)

    @property
    def subtotal_discrepancy_decimal(self) -> Decimal:
        """Return subtotal_discrepancy as a Decimal."""
        return Decimal(self.subtotal_discrepancy)

    @property
    def tax_discrepancy_decimal(self) -> Decimal:
        """Return tax_discrepancy as a Decimal."""
        return Decimal(self.tax_discrepancy)

    @property
    def report_dict(self) -> dict:
        """Deserialise report_payload JSON back to a dictionary."""
        return json.loads(self.report_payload)

    def summary(self) -> dict:
        """
        Lightweight summary dict for list endpoints.
        Avoids returning the full (potentially large) report_payload.
        """
        return {
            "id": str(self.id),
            "status": self.status,
            "vendor_name": self.vendor_name,
            "document_number": self.document_number,
            "currency": self.currency,
            "net_payable": self.net_payable,
            "subtotal_discrepancy": self.subtotal_discrepancy,
            "tax_discrepancy": self.tax_discrepancy,
            "created_at": self.created_at.isoformat(),
        }
