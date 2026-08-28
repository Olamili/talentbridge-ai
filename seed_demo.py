"""
Phase 5: Offline Demo Failsafe — seed_demo.py

Seeds the SQLite database with 3 distinct ReconciliationRecord scenarios
for offline demonstration purposes.

Scenarios:
1. The Perfect Match (matched)
2. The Vendor Overcharge (discrepancy)
3. The Local Proforma (partial)

Usage:
  python seed_demo.py
"""

import asyncio
import json
from datetime import datetime, timezone
from decimal import Decimal
import uuid

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import SQLModel

# Import our backend dependencies
from app.db.session import engine
from app.models.db_models import ReconciliationRecord
from app.models.schemas import (
    DocumentType,
    ExtractedDocument,
    LineItem,
    ReconciliationReport,
    ReconciliationStatus,
    ValidationFlags,
)


def _serialize_report(report: ReconciliationReport) -> str:
    """Helper to cleanly serialize the report using Pydantic's JSON dumper."""
    return report.model_dump_json()


async def seed_database():
    print("Initializing Database Seed Process...")
    
    # 1. Reset tables (Drop and Recreate)
    async with engine.begin() as conn:
        print("Dropping existing tables...")
        await conn.run_sync(SQLModel.metadata.drop_all)
        print("Recreating tables...")
        await conn.run_sync(SQLModel.metadata.create_all)

    # 2. Prepare Mock Scenarios
    now = datetime.now(timezone.utc)
    
    # -------------------------------------------------------------------------
    # Scenario 1: The Perfect Match
    # -------------------------------------------------------------------------
    doc1 = ExtractedDocument(
        document_type=DocumentType.INVOICE,
        document_number="INV-PERFECT-01",
        vendor_name="Acme Enterprise Tech",
        issue_date="2026-08-01",
        currency="USD",
        subtotal=Decimal("10000.00"),
        tax_amount=Decimal("1000.00"),  # 10% tax
        total_amount=Decimal("11000.00"),
        extraction_confidence=Decimal("0.99"),
        line_items=[
            LineItem(
                line_number=1,
                description="Enterprise Cloud Storage - 1PB",
                quantity=Decimal("10"),
                unit_price=Decimal("1000.00"),
                subtotal=Decimal("10000.00"),
                tax_rate=Decimal("0.10"),
                tax_amount=Decimal("1000.00"),
                total_amount=Decimal("11000.00")
            )
        ]
    )
    
    report1 = ReconciliationReport(
        status=ReconciliationStatus.MATCHED,
        documents=[doc1],
        validation_flags=ValidationFlags(
            line_totals_sum_to_subtotal=True,
            subtotal_plus_tax_equals_total=True,
            all_line_arithmetic_valid=True,
            cross_document_totals_match=True
        ),
        discrepancies=[],
        subtotal_discrepancy=Decimal("0"),
        tax_discrepancy=Decimal("0"),
        grand_total_discrepancy=Decimal("0"),
        processing_time_ms=120
    )
    
    rec1 = ReconciliationRecord(
        id=uuid.uuid4(),
        status=report1.status.value,
        vendor_name=doc1.vendor_name,
        document_number=doc1.document_number,
        currency=doc1.currency,
        net_payable=str(doc1.total_amount),
        subtotal_discrepancy=str(report1.subtotal_discrepancy),
        tax_discrepancy=str(report1.tax_discrepancy),
        created_at=now,
        report_payload=_serialize_report(report1)
    )

    # -------------------------------------------------------------------------
    # Scenario 2: The Vendor Overcharge (Unapproved $500 shipping)
    # -------------------------------------------------------------------------
    doc2 = ExtractedDocument(
        document_type=DocumentType.INVOICE,
        document_number="INV-DISPUTE-99",
        vendor_name="Global Logistics Inc",
        issue_date="2026-08-10",
        currency="USD",
        subtotal=Decimal("5500.00"),  # $5000 actual + $500 unapproved shipping
        tax_amount=Decimal("0.00"),
        total_amount=Decimal("5500.00"),
        extraction_confidence=Decimal("0.95"),
        line_items=[
            LineItem(
                line_number=1,
                description="Freight Services Q3",
                quantity=Decimal("1"),
                unit_price=Decimal("5000.00"),
                subtotal=Decimal("5000.00"),
                tax_rate=Decimal("0.00"),
                tax_amount=Decimal("0.00"),
                total_amount=Decimal("5000.00")
            ),
            LineItem(
                line_number=2,
                description="Expedited Shipping Surcharge (Not on PO)",
                quantity=Decimal("1"),
                unit_price=Decimal("500.00"),
                subtotal=Decimal("500.00"),
                tax_rate=Decimal("0.00"),
                tax_amount=Decimal("0.00"),
                total_amount=Decimal("500.00")
            )
        ]
    )
    
    from app.models.schemas import DiscrepancyDetail
    report2 = ReconciliationReport(
        status=ReconciliationStatus.DISCREPANCY,
        documents=[doc2],
        validation_flags=ValidationFlags(
            line_totals_sum_to_subtotal=True,
            subtotal_plus_tax_equals_total=True,
            all_line_arithmetic_valid=True,
            cross_document_totals_match=False # Fails cross check with PO
        ),
        discrepancies=[
            DiscrepancyDetail(
                line_number=2,
                field="subtotal",
                expected="0.00",
                found="500.00",
                message="Line item 2 found on invoice but missing from Purchase Order."
            )
        ],
        subtotal_discrepancy=Decimal("500.00"),
        tax_discrepancy=Decimal("0.00"),
        grand_total_discrepancy=Decimal("500.00"),
        processing_time_ms=185
    )
    
    rec2 = ReconciliationRecord(
        id=uuid.uuid4(),
        status=report2.status.value,
        vendor_name=doc2.vendor_name,
        document_number=doc2.document_number,
        currency=doc2.currency,
        net_payable=str(doc2.total_amount),
        subtotal_discrepancy=str(report2.subtotal_discrepancy),
        tax_discrepancy=str(report2.tax_discrepancy),
        created_at=now,
        report_payload=_serialize_report(report2)
    )

    # -------------------------------------------------------------------------
    # Scenario 3: The Local Proforma (5% Withholding Tax deduction)
    # -------------------------------------------------------------------------
    doc3 = ExtractedDocument(
        document_type=DocumentType.PROFORMA,
        document_number="PROF-LOCAL-42",
        vendor_name="Independent Contractors LLC",
        issue_date="2026-08-20",
        currency="USD",
        subtotal=Decimal("2000.00"),
        tax_amount=Decimal("-100.00"),  # 5% WHT Deduction
        total_amount=Decimal("1900.00"),
        extraction_confidence=Decimal("0.92"),
        line_items=[
            LineItem(
                line_number=1,
                description="Consulting Retainer",
                quantity=Decimal("1"),
                unit_price=Decimal("2000.00"),
                subtotal=Decimal("2000.00"),
                tax_rate=Decimal("0.00"),
                tax_amount=Decimal("0.00"),
                total_amount=Decimal("2000.00")
            ),
            LineItem(
                line_number=2,
                description="Withholding Tax Deduction (5%)",
                quantity=Decimal("1"),
                unit_price=Decimal("-100.00"),
                subtotal=Decimal("-100.00"),
                tax_rate=Decimal("0.00"),
                tax_amount=Decimal("0.00"),
                total_amount=Decimal("-100.00")
            )
        ]
    )
    
    report3 = ReconciliationReport(
        status=ReconciliationStatus.PARTIAL,
        documents=[doc3],
        validation_flags=ValidationFlags(
            line_totals_sum_to_subtotal=True,
            subtotal_plus_tax_equals_total=True,
            all_line_arithmetic_valid=True,
            cross_document_totals_match=True
        ),
        discrepancies=[
            DiscrepancyDetail(
                line_number=2,
                field="tax_amount",
                expected="0.00",
                found="-100.00",
                message="WHT deduction identified. Requires manual accounting approval before payout."
            )
        ],
        subtotal_discrepancy=Decimal("0.00"),
        tax_discrepancy=Decimal("-100.00"),
        grand_total_discrepancy=Decimal("-100.00"),
        processing_time_ms=150
    )
    
    rec3 = ReconciliationRecord(
        id=uuid.uuid4(),
        status=report3.status.value,
        vendor_name=doc3.vendor_name,
        document_number=doc3.document_number,
        currency=doc3.currency,
        net_payable=str(doc3.total_amount),
        subtotal_discrepancy=str(report3.subtotal_discrepancy),
        tax_discrepancy=str(report3.tax_discrepancy),
        created_at=now,
        report_payload=_serialize_report(report3)
    )

    # 3. Commit to database
    async with AsyncSession(engine) as session:
        session.add(rec1)
        session.add(rec2)
        session.add(rec3)
        await session.commit()
        
    print(f"Successfully seeded 3 records into {engine.url}")
    print(" - Scenario 1: The Perfect Match (matched)")
    print(" - Scenario 2: The Vendor Overcharge (discrepancy)")
    print(" - Scenario 3: The Local Proforma (partial)")


if __name__ == "__main__":
    # Workaround for Windows event loop policies when mixing asyncio and threads
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(seed_database())
