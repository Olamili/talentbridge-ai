# -*- coding: utf-8 -*-
"""
Phase 6 Verification Script — test_phase6.py

Tests the Petty Cash / Expense Reconciliation logic using FastAPI's TestClient.
"""

from __future__ import annotations

import asyncio
import io
import sys
import traceback
from decimal import Decimal
from typing import Any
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
    from app.main import app
    
    # We need to include the router if it's not already in main.py
    # For testing, we can just instantiate a fresh app and include the router
    from fastapi import FastAPI
    from app.api.v1.expense_routes import expense_router
    
    test_app = FastAPI()
    test_app.include_router(expense_router)
    
    client = TestClient(test_app, raise_server_exceptions=True)
    return client

# ---------------------------------------------------------------------------
# Suites
# ---------------------------------------------------------------------------

def suite_schemas_and_validator() -> None:
    _section("Suite 1 -- Strict Decimal Schemas and Math Engine")
    
    from app.models.expense_schemas import ExpenseReceipt
    from app.core.expense_validator import ExpenseValidator, ExpenseAction
    
    receipt1 = ExpenseReceipt(
        merchant_name="Starbucks",
        date="2026-08-20",
        amount="15.50",
        tax_included="1.50"
    )
    
    receipt2 = ExpenseReceipt(
        merchant_name="Delta Airlines",
        date="2026-08-21",
        amount=Decimal("450.00"),
        tax_included=Decimal("45.00")
    )
    
    _assert(isinstance(receipt1.amount, Decimal), "Receipt 1 string coerced to Decimal")
    _assert(receipt1.amount == Decimal("15.50"), "Receipt 1 amount is correct")
    
    # Test EXACT_MATCH
    total, var, action = ExpenseValidator.calculate_retirement([receipt1, receipt2], Decimal("465.50"))
    _assert(total == Decimal("465.50"), "Total spent calculated correctly")
    _assert(var == Decimal("0.00"), "Net variance is zero")
    _assert(action == ExpenseAction.EXACT_MATCH, "Action is EXACT_MATCH")

    # Test REFUND_TO_COMPANY
    total, var, action = ExpenseValidator.calculate_retirement([receipt1], Decimal("50.00"))
    _assert(var == Decimal("34.50"), "Variance is positive 34.50 (Advance > Spent)")
    _assert(action == ExpenseAction.REFUND_TO_COMPANY, "Action is REFUND_TO_COMPANY")

    # Test REIMBURSE_EMPLOYEE
    total, var, action = ExpenseValidator.calculate_retirement([receipt2], Decimal("200.00"))
    _assert(var == Decimal("-250.00"), "Variance is negative -250.00 (Advance < Spent)")
    _assert(action == ExpenseAction.REIMBURSE_EMPLOYEE, "Action is REIMBURSE_EMPLOYEE")


def suite_api_route() -> None:
    _section("Suite 2 -- API Route (POST /reconcile-expense)")
    
    client = _make_test_client()
    
    from app.models.expense_schemas import ExpenseReceipt
    from pydantic_ai.messages import ModelMessage
    
    # Create mock results for the agents
    mock_receipt = ExpenseReceipt(
        merchant_name="Office Depot",
        date="2026-08-22",
        category="Supplies",
        amount=Decimal("125.75"),
        tax_included=Decimal("10.75")
    )
    
    mock_email = "Dear Employee, your expense is processed."
    
    # Create simple mocks instead of strict RunResult
    mock_expense_run_result = AsyncMock()
    mock_expense_run_result.data = mock_receipt
    
    mock_email_run_result = AsyncMock()
    mock_email_run_result.data = mock_email
    
    # Patch the agents using AsyncMock that returns the RunResult object
    with patch("app.api.v1.expense_routes.get_expense_agent") as mock_get_expense, \
         patch("app.api.v1.expense_routes.get_email_agent") as mock_get_email, \
         patch("app.api.v1.expense_routes.DocumentParser.parse") as mock_parser:
        
        # Setup parser mock
        mock_parsed_doc = AsyncMock()
        mock_parsed_doc.has_text = True
        mock_parsed_doc.text = "Fake parsed text"
        mock_parser.return_value = mock_parsed_doc
        
        mock_expense_agent_instance = AsyncMock()
        mock_expense_agent_instance.run.return_value = mock_expense_run_result
        mock_get_expense.return_value = mock_expense_agent_instance
        
        mock_email_agent_instance = AsyncMock()
        mock_email_agent_instance.run.return_value = mock_email_run_result
        mock_get_email.return_value = mock_email_agent_instance
        
        fake_img1 = io.BytesIO(b"fake image 1")
        fake_img2 = io.BytesIO(b"fake image 2")
        
        response = client.post(
            "/api/v1/reconcile-expense",
            data={
                "employee_name": "Alice Smith",
                "advance_amount": "200.00"
            },
            files=[
                ("files", ("receipt1.jpg", fake_img1, "image/jpeg")),
                ("files", ("receipt2.jpg", fake_img2, "image/jpeg"))
            ]
        )
        
        _assert(response.status_code == 200, "API returns 200 OK", f"Got: {response.status_code} {response.text}")
        if response.status_code == 200:
            data = response.json()
            _assert(data["employee_name"] == "Alice Smith", "Employee name mapped")
            
            # The agent is called twice (once for each file), returning 125.75 each time
            # Total spent = 251.50
            # Advance = 200.00
            # Variance = 200.00 - 251.50 = -51.50
            
            _assert(data["total_spent"] == "251.50", f"Total spent is 251.50 (got {data['total_spent']})")
            _assert(data["net_variance"] == "-51.50", f"Net variance is -51.50 (got {data['net_variance']})")
            _assert(data["action_required"] == "REIMBURSE_EMPLOYEE", "Action is REIMBURSE_EMPLOYEE")
            _assert(len(data["receipts"]) == 2, "2 receipts returned")
            _assert(data["resolution_draft"] == mock_email, "Email draft is populated")
            
            # Check Decimals are correctly serialized as strings by Pydantic V2
            _assert(isinstance(data["advance_amount"], str), "Advance amount is a JSON string")
            _assert(isinstance(data["net_variance"], str), "Net variance is a JSON string")

def main() -> int:
    print(f"\n{_B}{'=' * 62}{_X}")
    print(f"{_B}  Phase 6 Verification - Petty Cash & Expenses{_X}")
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
