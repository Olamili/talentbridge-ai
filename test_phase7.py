# -*- coding: utf-8 -*-
"""
Phase 7 Verification Script — test_phase7.py

Tests the Bank Reconciliation logic using FastAPI's TestClient.
"""

from __future__ import annotations

import io
import sys
import traceback
from decimal import Decimal
from unittest.mock import AsyncMock, patch

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

_G = "\033[92m"
_R = "\033[91m"
_Y = "\033[93m"
_C = "\033[96m"
_B = "\033[1m"
_X = "\033[0m"

def _pass(msg: str) -> None:  print(f"  {_G}[PASS]{_X}  {msg}")
def _fail(msg: str) -> None:  print(f"  {_R}[FAIL]{_X}  {_R}{msg}{_X}")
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
# Setup Mock Client
# ---------------------------------------------------------------------------

def _make_test_client():
    from fastapi.testclient import TestClient
    from fastapi import FastAPI
    from app.api.v1.bank_routes import bank_router
    
    test_app = FastAPI()
    test_app.include_router(bank_router)
    
    client = TestClient(test_app, raise_server_exceptions=True)
    return client

# ---------------------------------------------------------------------------
# Suites
# ---------------------------------------------------------------------------

def suite_schemas_and_validator() -> None:
    _section("Suite 1 -- Strict Bank Schemas and Math Engine")
    
    from app.models.bank_schemas import BankTransaction, LedgerEntry, DiscrepancyType
    from app.core.bank_validator import BankValidator
    
    bank_tx_1 = BankTransaction(
        date="2026-08-25",
        description="Wire Transfer IN",
        reference="WT100",
        credit=Decimal("5000.00"),
        debit=Decimal("0.00")
    )
    
    bank_tx_fee = BankTransaction(
        date="2026-08-25",
        description="Monthly Maintenance Fee",
        reference=None,
        credit=Decimal("0.00"),
        debit=Decimal("15.00")
    )

    ledger_entry_1 = LedgerEntry(
        date="2026-08-25",
        description="Customer Payment",
        reference="WT100",
        amount=Decimal("5000.00")
    )
    
    _assert(isinstance(bank_tx_1.credit, Decimal), "BankTransaction credit coerced to Decimal")
    
    report = BankValidator.reconcile(
        bank_transactions=[bank_tx_1, bank_tx_fee],
        ledger_entries=[ledger_entry_1],
        opening_balance=Decimal("10000.00"),
        closing_balance=Decimal("14985.00")
    )
    
    # Validation assertions
    _assert(report.matched_count == 1, "Exactly one transaction matched (Wire Transfer)")
    _assert(len(report.discrepancies) == 1, "One discrepancy identified (Bank Fee)")
    
    disc = report.discrepancies[0]
    _assert(disc.transaction_type == DiscrepancyType.UNMATCHED_BANK_FEE, "Discrepancy is UNMATCHED_BANK_FEE")
    _assert(disc.amount == Decimal("15.00"), "Fee amount is correct")
    
    _assert(report.ledger_closing_balance == Decimal("15000.00"), "Raw ledger balance is correct (10000 + 5000)")
    _assert(report.adjusted_ledger_balance == Decimal("14985.00"), "Adjusted ledger correctly reduced by fee")
    _assert(report.is_balanced is True, "Reconciliation is balanced")


def suite_api_route() -> None:
    _section("Suite 2 -- API Route (POST /reconcile-bank)")
    
    client = _make_test_client()
    
    from app.models.bank_schemas import BankTransaction
    from app.services.bank_agent import BankStatementWrapper
    
    mock_tx1 = BankTransaction(
        date="2026-08-01",
        description="Deposit",
        reference="DEP01",
        credit=Decimal("1000.00")
    )
    
    mock_wrapper = BankStatementWrapper(transactions=[mock_tx1])
    mock_email = "Dear Accounting, please adjust the ledger."
    
    # Simple mocks
    mock_bank_run_result = AsyncMock()
    mock_bank_run_result.output = mock_wrapper
    
    mock_email_run_result = AsyncMock()
    mock_email_run_result.output = mock_email
    
    # Mock CSV data
    fake_csv = (
        "date,description,reference,amount\n"
        "2026-08-01,Deposit,DEP01,1000.00\n"
        "2026-08-02,Uncleared Check,CHK99,-500.00\n"
    ).encode("utf-8")
    
    with patch("app.api.v1.bank_routes.get_bank_agent") as mock_get_bank, \
         patch("app.api.v1.bank_routes.get_bank_email_agent") as mock_get_email, \
         patch("app.api.v1.bank_routes.DocumentParser.parse") as mock_parser:
        
        # Setup parser mock
        mock_parsed_doc = AsyncMock()
        mock_parsed_doc.has_text = True
        mock_parsed_doc.text = "Fake text"
        mock_parser.return_value = mock_parsed_doc
        
        mock_bank_agent_instance = AsyncMock()
        mock_bank_agent_instance.run.return_value = mock_bank_run_result
        mock_get_bank.return_value = mock_bank_agent_instance
        
        mock_email_agent_instance = AsyncMock()
        mock_email_agent_instance.run.return_value = mock_email_run_result
        mock_get_email.return_value = mock_email_agent_instance
        
        fake_statement = io.BytesIO(b"fake statement pdf")
        fake_ledger = io.BytesIO(fake_csv)
        
        response = client.post(
            "/api/v1/reconcile-bank",
            data={
                "opening_balance": "5000.00",
                "closing_balance": "6000.00"
            },
            files=[
                ("statement_file", ("stmt.pdf", fake_statement, "application/pdf")),
                ("ledger_file", ("ledger.csv", fake_ledger, "text/csv"))
            ]
        )
        
        _assert(response.status_code == 200, "API returns 200 OK", f"Got: {response.status_code} {response.text}")
        if response.status_code == 200:
            data = response.json()
            
            _assert(data["matched_count"] == 1, "Matched 1 item")
            _assert(len(data["discrepancies"]) == 1, "1 discrepancy identified (Uncleared check)")
            _assert(data["discrepancies"][0]["transaction_type"] == "OUTSTANDING_PAYMENT", "Discrepancy is OUTSTANDING_PAYMENT")
            
            # Opening: 5000
            # Raw Ledger = 5000 + 1000 - 500 = 5500
            # Adjusted = Raw + unrecorded bank deposits (0) - unrecorded bank fees (0) = 5500
            # Closing = 6000
            # 5500 != 6000 -> not balanced
            
            _assert(data["adjusted_ledger_balance"] == "5500.00", "Adjusted ledger is 5500.00")
            _assert(data["is_balanced"] is False, "Reconciliation is correctly unbalanced")
            _assert(data["resolution_draft"] == mock_email, "Email draft populated")


def main() -> int:
    print(f"\n{_B}{'=' * 62}{_X}")
    print(f"{_B}  Phase 7 Verification - Bank Reconciliation{_X}")
    print(f"{_B}{'=' * 62}{_X}")

    try:
        suite_schemas_and_validator()
        suite_api_route()
    except Exception:
        print(f"\n{_R}FATAL ERROR:{_X}")
        traceback.print_exc()
        return 1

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
        return 1
    else:
        print(f"{_G}{_B}  [OK] ALL TESTS PASSED{_X}\n")
        return 0

if __name__ == "__main__":
    sys.exit(main())
