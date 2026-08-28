"""
Phase 7: Bank Validator — app/core/bank_validator.py

Deterministic math engine matching Bank statement transactions to Ledger entries.
"""

from decimal import Decimal
from typing import List

from app.models.bank_schemas import (
    BankTransaction,
    LedgerEntry,
    BankDiscrepancy,
    DiscrepancyType,
    DiscrepancySource,
    BankReconciliationReport,
)


class BankValidator:
    """
    Deterministic reconciliation engine for Bank vs Ledger matching.
    """

    @staticmethod
    def reconcile(
        bank_transactions: List[BankTransaction],
        ledger_entries: List[LedgerEntry],
        opening_balance: Decimal,
        closing_balance: Decimal,
    ) -> BankReconciliationReport:
        """
        Reconcile Bank statements vs Ledger entries exactly.
        
        Matching Logic:
        - Match by exact reference if provided, or exact date & amount.
        - Unmatched bank debit -> UNMATCHED_BANK_FEE or OUTSTANDING_PAYMENT.
        - Unmatched bank credit -> UNRECORDED_DEPOSIT.
        - Unmatched ledger entry -> Missing item in bank.
        """
        discrepancies: List[BankDiscrepancy] = []
        matched_count = 0
        
        # We need mutable copies to track what hasn't been matched
        unmatched_bank = list(bank_transactions)
        unmatched_ledger = list(ledger_entries)

        # Pre-compute effective amounts for bank transactions to match with ledger
        # debit (outflow) -> negative amount, credit (inflow) -> positive amount
        bank_effective_amounts = {
            id(bt): bt.credit - bt.debit
            for bt in bank_transactions
        }

        # Match loop
        for ledger in list(unmatched_ledger):
            matched = False
            for bank in list(unmatched_bank):
                bank_amount = bank_effective_amounts[id(bank)]
                
                # Condition 1: Reference match and amount match
                if ledger.reference and bank.reference and ledger.reference == bank.reference and ledger.amount == bank_amount:
                    matched = True
                
                # Condition 2: Date and Exact Amount match (no reference)
                elif ledger.date == bank.date and ledger.amount == bank_amount:
                    matched = True
                    
                if matched:
                    unmatched_bank.remove(bank)
                    unmatched_ledger.remove(ledger)
                    matched_count += 1
                    break

        # Process unmatched Bank items
        adjusted_ledger_balance = Decimal("0.00") # Calculate adjustment from the ledger baseline
        
        # Assuming we just calculate what the ledger SHOULD be to match the bank.
        # Adjusted Ledger = Current Ledger + Unrecorded Bank Deposits - Unrecorded Bank Fees
        ledger_adjustment = Decimal("0.00")

        for bank in unmatched_bank:
            amount = bank_effective_amounts[id(bank)]
            
            if amount < Decimal("0.00"):
                # Bank debit not in ledger
                if "fee" in bank.description.lower() or "charge" in bank.description.lower():
                    dtype = DiscrepancyType.UNMATCHED_BANK_FEE
                else:
                    dtype = DiscrepancyType.OUTSTANDING_PAYMENT
                
                ledger_adjustment += amount  # decrease ledger
                discrepancies.append(BankDiscrepancy(
                    transaction_type=dtype,
                    amount=abs(amount),
                    description=f"Bank debit not in ledger: {bank.description}",
                    source=DiscrepancySource.BANK
                ))
            elif amount > Decimal("0.00"):
                # Bank credit not in ledger
                dtype = DiscrepancyType.UNRECORDED_DEPOSIT
                ledger_adjustment += amount  # increase ledger
                discrepancies.append(BankDiscrepancy(
                    transaction_type=dtype,
                    amount=amount,
                    description=f"Bank credit not in ledger: {bank.description}",
                    source=DiscrepancySource.BANK
                ))

        # Process unmatched Ledger items
        for ledger in unmatched_ledger:
            # Ledger entry not reflected in bank statement (e.g. uncleared check)
            dtype = DiscrepancyType.OUTSTANDING_PAYMENT if ledger.amount < 0 else DiscrepancyType.UNRECORDED_DEPOSIT
            discrepancies.append(BankDiscrepancy(
                transaction_type=dtype,
                amount=abs(ledger.amount),
                description=f"Ledger entry not cleared by bank: {ledger.description}",
                source=DiscrepancySource.LEDGER
            ))

        # Calculate a mock current ledger balance just for the report based on bank + adjustments
        # In a real app, ledger_closing_balance would be provided separately. We assume the raw entries determine it,
        # plus the opening balance.
        calculated_raw_ledger = opening_balance + sum(e.amount for e in ledger_entries)
        
        # Adjusted = Raw + Bank adjustments (unrecorded fees, unrecorded deposits)
        adjusted_balance = calculated_raw_ledger + ledger_adjustment

        is_balanced = adjusted_balance == closing_balance

        return BankReconciliationReport(
            statement_opening_balance=opening_balance,
            statement_closing_balance=closing_balance,
            ledger_closing_balance=calculated_raw_ledger,
            adjusted_ledger_balance=adjusted_balance,
            is_balanced=is_balanced,
            matched_count=matched_count,
            discrepancies=discrepancies,
            resolution_draft=""  # Populated by AI later
        )
