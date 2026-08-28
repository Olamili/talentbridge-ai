"""
Phase 7: Bank Statement & Cash Reconciliation Schemas — app/models/bank_schemas.py

Pydantic V2 models for strict Bank and Ledger reconciliation.
Ensures all monetary fields strictly use decimal.Decimal.
"""

from enum import Enum
from typing import List, Optional
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DiscrepancyType(str, Enum):
    UNMATCHED_BANK_FEE = "UNMATCHED_BANK_FEE"
    UNRECORDED_DEPOSIT = "UNRECORDED_DEPOSIT"
    AMOUNT_MISMATCH = "AMOUNT_MISMATCH"
    OUTSTANDING_PAYMENT = "OUTSTANDING_PAYMENT"


class DiscrepancySource(str, Enum):
    BANK = "BANK"
    LEDGER = "LEDGER"


class BankTransaction(BaseModel):
    """
    Extracted data from a bank statement.
    """
    model_config = ConfigDict(extra="forbid", strict=True)

    date: str = Field(..., description="Date of the transaction.")
    description: str = Field(..., description="Description or narrative of the transaction.")
    reference: Optional[str] = Field(None, description="Check number or reference code if present.")
    
    debit: Decimal = Field(default=Decimal("0.00"), description="Outflow (money leaving account).")
    credit: Decimal = Field(default=Decimal("0.00"), description="Inflow (money entering account).")
    balance: Optional[Decimal] = Field(None, description="Running balance if available.")

    @field_validator("debit", "credit", "balance", mode="before")
    @classmethod
    def coerce_to_decimal(cls, v: any) -> Optional[Decimal]:
        """Coerce strings/ints to Decimal at the boundary."""
        if v is None:
            return None
        if isinstance(v, Decimal):
            return v
        try:
            return Decimal(str(v).replace(",", ""))
        except Exception as e:
            raise ValueError(f"Cannot convert {v} to Decimal") from e


class LedgerEntry(BaseModel):
    """
    Parsed data from internal accounting ledger (CSV).
    """
    model_config = ConfigDict(extra="forbid", strict=True)

    date: str = Field(..., description="Date of the ledger entry.")
    description: str = Field(..., description="Description in the ledger.")
    reference: Optional[str] = Field(None, description="Reference code.")
    
    amount: Decimal = Field(..., description="Transaction amount (positive=inflow, negative=outflow).")

    @field_validator("amount", mode="before")
    @classmethod
    def coerce_to_decimal(cls, v: any) -> Decimal:
        if isinstance(v, Decimal):
            return v
        try:
            return Decimal(str(v).replace(",", ""))
        except Exception as e:
            raise ValueError(f"Cannot convert {v} to Decimal") from e


class BankDiscrepancy(BaseModel):
    """
    Identified mismatch or outstanding item between Bank and Ledger.
    """
    transaction_type: DiscrepancyType
    amount: Decimal
    description: str
    source: DiscrepancySource


class BankReconciliationReport(BaseModel):
    """
    Final reconciliation report comparing statement against ledger.
    """
    model_config = ConfigDict(extra="forbid", strict=True)

    statement_opening_balance: Decimal
    statement_closing_balance: Decimal
    
    ledger_closing_balance: Decimal
    adjusted_ledger_balance: Decimal
    
    is_balanced: bool
    matched_count: int
    
    discrepancies: List[BankDiscrepancy]
    
    resolution_draft: str = Field(..., description="Draft to internal accounting detailing ledger adjustments.")

    @field_validator(
        "statement_opening_balance", 
        "statement_closing_balance", 
        "ledger_closing_balance", 
        "adjusted_ledger_balance", 
        mode="before"
    )
    @classmethod
    def coerce_to_decimal(cls, v: any) -> Decimal:
        if isinstance(v, Decimal):
            return v
        try:
            return Decimal(str(v).replace(",", ""))
        except Exception as e:
            raise ValueError(f"Cannot convert {v} to Decimal") from e
