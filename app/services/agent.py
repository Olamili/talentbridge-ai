"""
Pydantic-AI Extraction Agent.

Configures a `pydantic_ai.Agent` that acts as an expert Accounts Payable
Auditor.  It accepts raw document text or base64 image data URIs and
produces a strictly-typed `ExtractedDocument` as its result.

Model Selection
---------------
Set the ``RECONCILIATION_MODEL`` environment variable to switch providers:

    RECONCILIATION_MODEL=openai:gpt-4o            (default)
    RECONCILIATION_MODEL=google-gla:gemini-1.5-pro
    RECONCILIATION_MODEL=anthropic:claude-3-5-sonnet-latest

All three providers are supported natively by pydantic-ai ≥ 2.x.

API Keys
--------
Set the appropriate key for your chosen provider:
    OPENAI_API_KEY
    GEMINI_API_KEY   (or GOOGLE_API_KEY)
    ANTHROPIC_API_KEY
"""

from __future__ import annotations

import os
import logging
import textwrap
from dotenv import load_dotenv

load_dotenv()

from pydantic_ai import Agent

from app.models.schemas import ExtractedDocument

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# API Key and Model validation
# ---------------------------------------------------------------------------

def validate_gemini_api_key() -> str:
    """Validate that GEMINI_API_KEY or GOOGLE_API_KEY exists before initializing agents."""
    key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not key or not key.strip():
        raise RuntimeError("Missing GEMINI_API_KEY / GOOGLE_API_KEY in environment. Please check your .env file.")
    return key.strip()

# ---------------------------------------------------------------------------
# Model selection
# ---------------------------------------------------------------------------

_DEFAULT_MODEL = "google:gemma-4-31b-it"

def _resolve_model() -> str:
    """
    Resolve the model identifier from the environment.
    """
    model = os.getenv("RECONCILIATION_MODEL", _DEFAULT_MODEL).strip()
    logger.info("Reconciliation agent using model: %s", model)
    return model


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = textwrap.dedent("""
    You are an expert Accounts Payable Auditor and financial document analyst
    with 20+ years of experience processing invoices, purchase orders, receipts,
    credit notes, and bank payment advices from every industry.

    ## Your Mission
    Extract ALL structured financial data from the document provided to you
    and return it as a perfectly-formed JSON object matching the required schema.

    ## Fields to Extract — Be Thorough

    ### Document-Level
    - document_type: classify as one of: invoice, purchase_order, receipt,
      credit_note, statement, unknown
    - document_number: the primary reference number (Invoice #, PO #, etc.)
    - vendor_name: full legal or trading name of the issuing party
    - vendor_tax_id: VAT, GST, EIN, TIN or equivalent registration number
    - issue_date: date the document was issued (ISO 8601 YYYY-MM-DD)
    - due_date: payment due date if stated (ISO 8601 YYYY-MM-DD)
    - currency: ISO 4217 code (USD, EUR, GBP, NGN, etc.) — UPPERCASE

    ### Line Items — Extract EVERY line
    For each product or service line, capture:
    - line_number: sequential 1-based integer
    - description: full product/service description
    - quantity: numeric quantity (ALWAYS Decimal, never float)
    - unit_price: price per unit (ALWAYS Decimal, never float)
    - subtotal: quantity × unit_price (ALWAYS Decimal, never float)
    - tax_rate: per-line tax rate as decimal fraction 0–1 (e.g. 0.075 for 7.5%)
    - tax_amount: computed tax amount if stated (ALWAYS Decimal or null)
    - total_amount: gross line total incl. tax (ALWAYS Decimal, never float)
    - sku: product code / SKU if present

    ### Document Totals
    - subtotal: pre-tax sum of all lines (ALWAYS Decimal, never float)
    - tax_amount: total tax charged (ALWAYS Decimal, never float)
    - total_amount: grand total payable = subtotal + tax (ALWAYS Decimal)

    ### Bank Payout Details (if present — store in notes field of last line)
    - Account name, account number, bank name, sort code / routing number,
      IBAN, SWIFT/BIC — capture verbatim.

    ## Confidence Score
    - Set extraction_confidence to a Decimal between 0.0 and 1.0:
      - 0.95–1.0: perfectly legible, all fields clearly present
      - 0.75–0.94: mostly legible, minor ambiguities (e.g., faint print)
      - 0.50–0.74: partially legible, some fields inferred or missing
      - 0.00–0.49: severely degraded, handwritten, or corrupted document

    ## Critical Rules — NEVER Violate
    1. NEVER use Python float for any monetary field. All amounts must be
       representable as exact Decimal strings (e.g., "1250.00", not 1250.0).
    2. If a field is absent from the document, return null — do NOT fabricate.
    3. Dates MUST be in YYYY-MM-DD format or null.
    4. Currency code MUST be exactly 3 uppercase characters.
    5. line_number MUST start at 1 and increment by 1 per line.
    6. subtotal on each line MUST equal quantity × unit_price (within rounding).
    7. Document total_amount MUST equal document subtotal + document tax_amount.
    8. raw_text: leave null (the calling code will populate this field).
""").strip()


# ---------------------------------------------------------------------------
# Agent factory
# ---------------------------------------------------------------------------

def build_extraction_agent() -> Agent[None, ExtractedDocument]:
    """
    Construct and return a configured pydantic-ai extraction Agent.
    """
    validate_gemini_api_key()
    model_id = _resolve_model()

    agent: Agent[None, ExtractedDocument] = Agent(
        model=model_id,
        output_type=ExtractedDocument,
        system_prompt=_SYSTEM_PROMPT,
        retries=2,          # retry up to 2× on validation / transient errors
    )

    logger.info(
        "ExtractionAgent built — model=%s  output_type=ExtractedDocument",
        model_id,
    )
    return agent


# ---------------------------------------------------------------------------
# Module-level singleton (instantiated once per worker process)
# ---------------------------------------------------------------------------

# Use a lazy singleton so the module is safely importable in environments
# without API keys (e.g., unit tests that mock the agent).
_agent_instance: Agent[None, ExtractedDocument] | None = None


def get_extraction_agent() -> Agent[None, ExtractedDocument]:
    """
    Return the module-level singleton Agent, creating it on first call.

    Thread-safe for async (single-threaded event loop); for multi-process
    deployments each worker gets its own instance which is correct.
    """
    global _agent_instance
    if _agent_instance is None:
        _agent_instance = build_extraction_agent()
    return _agent_instance


def reset_extraction_agent() -> None:
    """
    Reset the singleton agent.  Useful in tests to inject a mock agent
    or to force a model switch without restarting the process.
    """
    global _agent_instance
    _agent_instance = None


_email_agent_instance: Agent[None, str] | None = None

def get_vendor_email_agent() -> Agent[None, str]:
    global _email_agent_instance
    if _email_agent_instance is None:
        validate_gemini_api_key()
        model_id = _resolve_model()
        _email_agent_instance = Agent(
            model=model_id,
            output_type=str,
            system_prompt=(
                "You are an AI AP accountant. Write a polite, formal email to the vendor "
                "citing the Invoice # and PO # (if any), and detailing exact line-item "
                "discrepancies and dollar variances. Request a revised invoice or credit note. "
                "Use the provided JSON context for details. Keep it concise and professional."
            ),
        )
    return _email_agent_instance

async def generate_vendor_dispute_email(invoice_data: dict, discrepancies: list) -> str:
    agent = get_vendor_email_agent()
    import json
    # Use json dumps with default=str to handle Decimals safely
    inv_str = json.dumps(invoice_data, default=str)
    disc_str = json.dumps(discrepancies, default=str)
    prompt = f"Invoice Data:\n{inv_str}\n\nDiscrepancies:\n{disc_str}"
    try:
        result = await agent.run(prompt)
        return result.output
    except Exception as e:
        logger.error(f"Email generation failed: {e}")
        return "Automated email drafting failed. Please contact the vendor manually regarding the discrepancies."
