"""
Phase 7: Bank Agent — app/services/bank_agent.py

Pydantic AI agent specifically prompted for analyzing Bank Statements.
"""

import os
from pydantic import BaseModel, Field
from typing import List
from pydantic_ai import Agent

from app.models.bank_schemas import BankTransaction


class BankStatementWrapper(BaseModel):
    """Wrapper to force the LLM to output a JSON object containing a list."""
    transactions: List[BankTransaction] = Field(..., description="List of all transactions extracted from the statement.")


BANK_SYSTEM_PROMPT = """
You are an expert Bank Reconciliation AI. Your task is to extract structured transaction data from photos, scans, or text of Bank Statements.

You MUST extract the following for every single transaction:
1. `date`: The date of the transaction.
2. `description`: The full narrative or description.
3. `reference`: Check number, ID, or reference code if visible.
4. `debit`: Outflow amount. Only numbers and decimals. Default 0.00.
5. `credit`: Inflow amount. Only numbers and decimals. Default 0.00.
6. `balance`: Running balance if visible on that line.

Rules:
- You must always respond with valid JSON matching the schema (a wrapper object with a `transactions` array).
- Numeric fields MUST NOT contain letters, commas, or currency symbols. Use 0.00 if absent.
- Ensure every line on the statement is extracted.
"""


from app.services.agent import validate_gemini_api_key

_bank_agent: Agent | None = None

def get_bank_agent() -> Agent:
    """Lazy-load the pydantic-ai Bank Agent using the configured model provider."""
    global _bank_agent

    if _bank_agent is not None:
        return _bank_agent

    validate_gemini_api_key()
    model_spec = os.getenv("RECONCILIATION_MODEL", "google:gemini-3.6-flash")

    # Build the Agent instance tied to our exact Pydantic schema
    _bank_agent = Agent(
        model=model_spec,
        system_prompt=BANK_SYSTEM_PROMPT,
        output_type=BankStatementWrapper,
        retries=2,
    )

    return _bank_agent


BANK_EMAIL_SYSTEM_PROMPT = """
You are a professional corporate finance assistant. Write a short email draft to the internal accounting department detailing needed ledger adjustments based on a bank reconciliation.

Rules:
- Tone: Professional, internal memo.
- Inputs provided: Opening/Closing balances, Adjusted Ledger balance, and a list of identified discrepancies (e.g., Unrecorded Bank Fees, Unrecorded Deposits, Outstanding Payments).
- Instruct the accounting team exactly which journal entries they need to make to bring the ledger into balance with the bank.
- Return ONLY the email body as plain text. Do not include JSON.
"""


_bank_email_agent: Agent | None = None

def get_bank_email_agent() -> Agent:
    """Lazy-load the pydantic-ai Email Agent."""
    global _bank_email_agent
    
    if _bank_email_agent is not None:
        return _bank_email_agent

    validate_gemini_api_key()
    model_spec = os.getenv("RECONCILIATION_MODEL", "gemini-1.5-flash")

    _bank_email_agent = Agent(
        model=model_spec,
        system_prompt=BANK_EMAIL_SYSTEM_PROMPT,
        output_type=str,
        retries=1,
    )
    
    return _bank_email_agent
