"""
Phase 6: Petty Cash Validator — app/core/expense_validator.py

Deterministic math engine for calculating petty cash variances.
"""

from decimal import Decimal
from typing import List, Tuple

from app.models.expense_schemas import ExpenseAction, ExpenseReceipt


class ExpenseValidator:
    """
    Deterministic math engine for calculating petty cash and expense variances.
    """

    @staticmethod
    def calculate_retirement(
        receipts: List[ExpenseReceipt], 
        advance_amount: Decimal
    ) -> Tuple[Decimal, Decimal, ExpenseAction]:
        """
        Calculate total spent, net variance, and the required settlement action.

        Returns
        -------
        Tuple[Decimal, Decimal, ExpenseAction]
            (total_spent, net_variance, action_required)
            - net_variance > 0: Employee owes money to the company (REFUND_TO_COMPANY)
            - net_variance < 0: Company owes money to the employee (REIMBURSE_EMPLOYEE)
            - net_variance == 0: Exactly settled (EXACT_MATCH)
        """
        total_spent = Decimal("0.00")
        
        for receipt in receipts:
            # Enforce strict type checking during runtime calculation
            if not isinstance(receipt.amount, Decimal):
                raise TypeError(f"Receipt amount must be Decimal, got {type(receipt.amount)}")
            total_spent += receipt.amount

        # Calculate variance (Advance - Spent)
        net_variance = advance_amount - total_spent

        # Determine the action
        if net_variance > Decimal("0.00"):
            action_required = ExpenseAction.REFUND_TO_COMPANY
        elif net_variance < Decimal("0.00"):
            action_required = ExpenseAction.REIMBURSE_EMPLOYEE
        else:
            action_required = ExpenseAction.EXACT_MATCH

        return total_spent, net_variance, action_required
