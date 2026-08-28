"""
Phase 7: Bank Reconciliation API Routes — app/api/v1/bank_routes.py

POST /api/v1/reconcile-bank
Accepts a bank statement (PDF/Image) and a ledger CSV, plus opening/closing balances.
Returns the computed BankReconciliationReport.
"""

from __future__ import annotations

import csv
import logging
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic_ai.messages import BinaryImage, ModelRequest, UserPromptPart
import base64

from app.core.bank_validator import BankValidator
from app.models.bank_schemas import BankReconciliationReport, LedgerEntry
from app.services.document_parser import DocumentParser
from app.services.bank_agent import get_bank_agent, get_bank_email_agent, BankStatementWrapper

logger = logging.getLogger(__name__)

bank_router = APIRouter(prefix="/api/v1", tags=["Bank Reconciliation"])


@bank_router.post(
    "/reconcile-bank",
    response_model=BankReconciliationReport,
    summary="Reconcile a bank statement against an internal ledger",
    status_code=status.HTTP_200_OK,
)
async def reconcile_bank(
    statement_file: UploadFile = File(..., description="Bank statement PDF or image."),
    ledger_file: UploadFile = File(..., description="Internal ledger in CSV format."),
    opening_balance: str = Form(..., description="Opening bank balance."),
    closing_balance: str = Form(..., description="Closing bank balance."),
) -> BankReconciliationReport:
    """
    Process bank reconciliation.
    
    1. AI parsing of the bank statement into transactions.
    2. CSV parsing of the internal ledger.
    3. Deterministic matching and variance calculation.
    4. Draft an accounting email for the discrepancies.
    """
    if not statement_file or not statement_file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A bank statement file is required.",
        )

    valid_stmt_exts = (".pdf", ".png", ".jpg", ".jpeg")
    if not any(statement_file.filename.lower().endswith(ext) for ext in valid_stmt_exts):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format for bank statement '{statement_file.filename}'. Supported formats: PDF, PNG, JPG, JPEG.",
        )

    if not ledger_file or not ledger_file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An internal ledger CSV file is required.",
        )

    if not ledger_file.filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format for ledger '{ledger_file.filename}'. Internal ledger must be a .csv file.",
        )

    try:
        opening_decimal = Decimal(opening_balance.replace(",", "").strip())
        closing_decimal = Decimal(closing_balance.replace(",", "").strip())
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid balance format. Must be a valid decimal number. Error: {e}"
        ) from e

    # 1. AI Parsing of Bank Statement
    # Read statement stream
    try:
        statement_bytes = await statement_file.read()
    except Exception as e:
        logger.exception(f"Failed to read bank statement file stream for '{statement_file.filename}'")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to read bank statement stream: {str(e)}"
        ) from e

    # Parse document
    try:
        parser = DocumentParser.parse(statement_bytes, statement_file.filename or "statement", statement_file.content_type or "application/octet-stream")
    except Exception as e:
        logger.exception(f"Document parser failure on bank statement '{statement_file.filename}'")
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Failed to parse document structure for '{statement_file.filename}': {str(e)}"
        ) from e

    # AI agent inference
    try:
        agent = get_bank_agent()

        if parser.has_text:
            prompt_content = (
                f"Please extract the bank statement data for file: {statement_file.filename}\n\n"
                f"Extracted Text:\n{parser.extracted_text}"
            )
            result = await agent.run(prompt_content)
        elif parser.has_images or parser.is_image_based:
            prompt_parts = [
                f"Please extract the bank statement data from this image (file: {statement_file.filename})."
            ]
            for data_uri in parser.image_data_uris:
                header, encoded = data_uri.split(',', 1)
                mime = header.split(';')[0].split(':')[1]
                img_bytes = base64.b64decode(encoded)
                prompt_parts.append(BinaryImage(data=img_bytes, media_type=mime))

            result = await agent.run(prompt_parts)
        else:
            raise ValueError(f"Could not extract any content from '{statement_file.filename}'.")
        
        validated_wrapper = BankStatementWrapper.model_validate(result.output)
        bank_transactions = validated_wrapper.transactions
        
    except Exception as e:
        logger.exception(f"AI Agent failed on bank statement '{statement_file.filename}'")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"AI Agent failed while processing bank statement: {str(e)}"
        ) from e

    # 2. CSV Parsing of Internal Ledger
    ledger_entries: List[LedgerEntry] = []
    try:
        ledger_bytes = await ledger_file.read()
        ledger_text = ledger_bytes.decode("utf-8")
        reader = csv.DictReader(ledger_text.splitlines())
        
        for row in reader:
            # Expected CSV headers: date, description, reference, amount
            # Case insensitive fallback
            row_lower = {k.lower().strip(): v for k, v in row.items()}
            
            ledger_entries.append(LedgerEntry(
                date=row_lower.get("date", ""),
                description=row_lower.get("description", ""),
                reference=row_lower.get("reference", "") or None,
                amount=row_lower.get("amount", "0")
            ))
            
    except Exception as e:
        logger.exception(f"Failed to parse CSV ledger {ledger_file.filename}")
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Failed to parse ledger CSV: {str(e)}"
        ) from e

    # 3. Deterministic Validation
    try:
        report = BankValidator.reconcile(
            bank_transactions=bank_transactions,
            ledger_entries=ledger_entries,
            opening_balance=opening_decimal,
            closing_balance=closing_decimal
        )
    except Exception as e:
        logger.exception("Validation engine failure")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Arithmetic validation failed: {str(e)}"
        ) from e

    # 4. Draft accounting email
    email_prompt = (
        f"Bank Reconciliation Results:\n"
        f"Opening Balance: ${report.statement_opening_balance}\n"
        f"Closing Balance: ${report.statement_closing_balance}\n"
        f"Adjusted Ledger Balance: ${report.adjusted_ledger_balance}\n"
        f"Is Balanced: {report.is_balanced}\n"
        f"Discrepancies identified: {len(report.discrepancies)}\n\n"
    )
    for d in report.discrepancies:
        email_prompt += f"- {d.transaction_type.value}: ${d.amount} ({d.description}) [Source: {d.source.value}]\n"
        
    email_prompt += "\nPlease draft the journal adjustment request for accounting."
    
    try:
        email_agent = get_bank_email_agent()
        email_result = await email_agent.run(email_prompt)
        report.resolution_draft = email_result.output
    except Exception as e:
        logger.warning(f"Email drafting failed, falling back to static text: {e}")
        report.resolution_draft = f"Static Fallback: {len(report.discrepancies)} adjustments required."

    return report
