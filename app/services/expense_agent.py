"""
Phase 6: Expense AI Extractor — app/services/expense_agent.py

Pydantic AI agent specifically prompted for analyzing photos of messy receipts.
"""

import os
from pydantic_ai import Agent

from app.models.expense_schemas import ExpenseReceipt

# ---------------------------------------------------------------------------
# System Prompt
# ---------------------------------------------------------------------------

EXPENSE_SYSTEM_PROMPT = """
You are an expert Expense Auditor AI. Your task is to extract structured data from photos or scans of messy receipts.

You MUST extract the following fields for each receipt:
1. `merchant_name`: The name of the store, restaurant, or vendor.
2. `date`: The date of the transaction.
3. `category`: A logical category for the expense (e.g., Meals, Travel, Supplies, Software).
4. `amount`: The GRAND TOTAL amount paid. Return ONLY numbers and a decimal point (e.g. 45.99). Never include currency symbols.
5. `tax_included`: The total tax amount on the receipt. If none is shown or it's illegible, return "0.00".

Rules:
- You must always respond with valid JSON matching the schema.
- Numeric fields MUST NOT contain letters, commas, or currency symbols. Use "0.00" if unknown.
- You are extracting data from messy OCR text or vision-parsed image data, so apply logical deduction if text is cut off (e.g., 'Starb' -> 'Starbucks').
"""

# ---------------------------------------------------------------------------
# Lazy-loaded Agent Singleton
# ---------------------------------------------------------------------------

from app.services.agent import validate_gemini_api_key

_expense_agent: Agent | None = None


def get_expense_agent() -> Agent:
    """
    Lazy-load the pydantic-ai Expense Agent using the configured model provider.
    """
    global _expense_agent

    if _expense_agent is not None:
        return _expense_agent

    validate_gemini_api_key()
    model_spec = os.getenv("RECONCILIATION_MODEL", "google:gemini-3.6-flash")

    # Build the Agent instance tied to our exact Pydantic schema
    _expense_agent = Agent(
        model=model_spec,
        system_prompt=EXPENSE_SYSTEM_PROMPT,
        output_type=ExpenseReceipt,
        retries=2,
    )

    return _expense_agent


def reset_expense_agent() -> None:
    """Force the agent singleton to be recreated on next access."""
    global _expense_agent
    _expense_agent = None


# ---------------------------------------------------------------------------
# Email Drafter Agent
# ---------------------------------------------------------------------------

EMAIL_SYSTEM_PROMPT = """
You are a polite, professional corporate finance assistant. Write a short email draft to an employee regarding their petty cash retirement.

Rules:
- The tone should be professional and helpful.
- Explain the original advance amount, the total spent based on receipts, and the net variance.
- Clearly state the action required (Refund to Company, Reimburse Employee, or Exact Match).
- Keep it concise (3-4 paragraphs max).
- Return ONLY the email body as plain text. Do not include JSON.
"""

_email_agent: Agent | None = None

def get_email_agent() -> Agent:
    """Lazy-load the pydantic-ai Email Agent."""
    global _email_agent
    if _email_agent is not None:
        return _email_agent

    validate_gemini_api_key()
    model_spec = os.getenv("RECONCILIATION_MODEL", "gemini-1.5-flash")

    _email_agent = Agent(
        model=model_spec,
        system_prompt=EMAIL_SYSTEM_PROMPT,
        output_type=str,
        retries=1,
    )
    return _email_agent
