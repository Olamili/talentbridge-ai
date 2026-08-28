"""
Phase 6: Petty Cash Schemas — app/models/expense_schemas.py

Pydantic V2 models for strict Expense and Petty Cash retirement.
Ensures all monetary fields strictly use decimal.Decimal.
"""

from enum import Enum
from typing import List, Optional
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExpenseAction(str, Enum):
    """The required action based on the net variance of the advance."""
    REFUND_TO_COMPANY = "REFUND_TO_COMPANY"
    REIMBURSE_EMPLOYEE = "REIMBURSE_EMPLOYEE"
    EXACT_MATCH = "EXACT_MATCH"


class ExpenseReceipt(BaseModel):
    """
    Extracted data from a single receipt image.
    """
    model_config = ConfigDict(extra="forbid", strict=True)

    merchant_name: str = Field(..., description="Name of the merchant or store.")
    date: str = Field(..., description="Date of the transaction (YYYY-MM-DD or readable format).")
    category: str = Field(default="Uncategorized", description="Category of the expense (e.g. Meals, Travel, Supplies).")
    
    amount: Decimal = Field(..., description="Total amount paid for this receipt.")
    tax_included: Decimal = Field(default=Decimal("0.00"), description="Total tax amount included in the receipt total.")

    @field_validator("amount", "tax_included", mode="before")
    @classmethod
    def coerce_to_decimal(cls, v: any) -> Decimal:
        """Coerce strings/ints to Decimal at the boundary."""
        if isinstance(v, Decimal):
            return v
        try:
            return Decimal(str(v).replace(",", ""))
        except Exception as e:
            raise ValueError(f"Cannot convert {v} to Decimal") from e


class ExpenseReport(BaseModel):
    """
    The final reconciliation report for an employee's petty cash retirement.
    """
    model_config = ConfigDict(extra="forbid", strict=True)

    employee_name: str = Field(..., description="Name of the employee retiring the advance.")
    advance_amount: Decimal = Field(..., description="The original cash advance amount given to the employee.")
    
    total_spent: Decimal = Field(..., description="Sum of all receipt amounts.")
    net_variance: Decimal = Field(..., description="Variance (Advance - Total Spent). Positive means employee owes company.")
    action_required: ExpenseAction = Field(..., description="Action required to settle the variance.")
    
    receipts: List[ExpenseReceipt] = Field(default_factory=list, description="All receipts processed in this retirement.")
    
    resolution_draft: str = Field(
        ..., 
        description="A professional email draft explaining the variance and the required action."
    )

    @field_validator("advance_amount", "total_spent", "net_variance", mode="before")
    @classmethod
    def coerce_to_decimal(cls, v: any) -> Decimal:
        """Coerce strings/ints to Decimal."""
        if isinstance(v, Decimal):
            return v
        try:
            return Decimal(str(v).replace(",", ""))
        except Exception as e:
            raise ValueError(f"Cannot convert {v} to Decimal") from e
