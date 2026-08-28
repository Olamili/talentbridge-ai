"""
Phase 6: Petty Cash API Routes — app/api/v1/expense_routes.py

POST /api/v1/reconcile-expense
Accepts advance amount, employee name, and multiple receipt files.
Returns the computed ExpenseReport.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import List

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic_ai.messages import BinaryImage, ModelRequest, UserPromptPart
import base64

from app.core.expense_validator import ExpenseValidator
from app.models.expense_schemas import ExpenseReceipt, ExpenseReport
from app.services.document_parser import DocumentParser
from app.services.expense_agent import get_expense_agent, get_email_agent

logger = logging.getLogger(__name__)

expense_router = APIRouter(prefix="/api/v1", tags=["Expenses"])


@expense_router.post(
    "/reconcile-expense",
    response_model=ExpenseReport,
    summary="Reconcile a petty cash advance against receipts",
    status_code=status.HTTP_200_OK,
)
async def reconcile_expense(
    employee_name: str = Form(..., description="Name of the employee retiring the advance."),
    advance_amount: str = Form(..., description="The original cash advance amount (e.g. 500.00)."),
    files: List[UploadFile] = File(..., description="List of receipt images or PDFs."),
) -> ExpenseReport:
    """
    Process petty cash retirement.
    
    1. Extracts text/images from all uploaded receipts.
    2. Runs the specialized ExpenseAgent to parse merchants and exact amounts.
    3. Runs the deterministic ExpenseValidator to calculate net variance.
    4. Drafts a resolution email via the EmailAgent.
    """
    if not employee_name or not employee_name.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Employee name is required.",
        )

    if not files or len(files) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one receipt file is required.",
        )

    valid_exts = (".pdf", ".png", ".jpg", ".jpeg")
    for f in files:
        if not f.filename or not any(f.filename.lower().endswith(ext) for ext in valid_exts):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file format for receipt '{f.filename or 'unknown'}'. Supported formats: PDF, PNG, JPG, JPEG.",
            )

    try:
        advance_decimal = Decimal(advance_amount.replace(",", "").strip())
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid advance_amount format. Must be a decimal number. Error: {e}"
        ) from e

    receipts: List[ExpenseReceipt] = []
    
    # Process each uploaded receipt
    for file in files:
        # 1. Read file bytes with explicit error trapping
        try:
            file_bytes = await file.read()
        except Exception as e:
            logger.exception(f"Failed to read file stream for '{file.filename}'")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to read upload stream for receipt '{file.filename}': {str(e)}"
            ) from e

        # 2. Document parsing
        try:
            parsed_doc = DocumentParser.parse(
                file_bytes, 
                file.filename or "receipt", 
                file.content_type or "application/octet-stream"
            )
        except Exception as e:
            logger.exception(f"Document parser error on '{file.filename}'")
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Failed to parse document '{file.filename}': {str(e)}"
            ) from e

        # 3. Agent execution with explicit 500 trapping
        try:
            agent = get_expense_agent()

            if parsed_doc.has_text:
                prompt_content = (
                    f"Please extract the receipt data for file: {file.filename}\n\n"
                    f"Extracted Text:\n{parsed_doc.extracted_text}"
                )
                result = await agent.run(prompt_content)
            elif parsed_doc.has_images or parsed_doc.is_image_based:
                prompt_parts = [
                    f"Please extract the receipt data from this image (file: {file.filename})."
                ]
                for data_uri in parsed_doc.image_data_uris:
                    header, encoded = data_uri.split(',', 1)
                    mime = header.split(';')[0].split(':')[1]
                    img_bytes = base64.b64decode(encoded)
                    prompt_parts.append(BinaryImage(data=img_bytes, media_type=mime))

                result = await agent.run(prompt_parts)
            else:
                raise ValueError(f"Could not extract any content from '{file.filename}'.")
            
            # Enforce exact decimal coercion
            validated_receipt = ExpenseReceipt.model_validate(result.output)
            receipts.append(validated_receipt)
            
        except Exception as e:
            logger.exception(f"Failed AI extraction on receipt '{file.filename}'")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"AI Agent failed while processing receipt '{file.filename}': {str(e)}"
            ) from e

    # Calculate deterministic variance
    try:
        total_spent, net_variance, action = ExpenseValidator.calculate_retirement(
            receipts=receipts,
            advance_amount=advance_decimal
        )
    except Exception as e:
        logger.exception("Validation engine failure")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Arithmetic validation failed: {str(e)}"
        ) from e

    # Draft resolution email
    email_prompt = (
        f"Employee: {employee_name}\n"
        f"Advance Amount: ${advance_decimal}\n"
        f"Total Spent: ${total_spent}\n"
        f"Net Variance: ${net_variance}\n"
        f"Action Required: {action.value}\n\n"
        f"Draft a professional email explaining this to the employee."
    )
    
    try:
        email_agent = get_email_agent()
        email_result = await email_agent.run(email_prompt)
        resolution_draft = email_result.output
    except Exception as e:
        logger.warning(f"Email drafting failed, falling back to static text: {e}")
        resolution_draft = (
            f"Dear {employee_name},\n\n"
            f"Your petty cash retirement has been processed. You received an advance of ${advance_decimal}. "
            f"Based on your receipts, you spent ${total_spent}, resulting in a variance of ${net_variance}. "
            f"Required action: {action.value}.\n\nRegards,\nFinance Team"
        )

    return ExpenseReport(
        employee_name=employee_name,
        advance_amount=advance_decimal,
        total_spent=total_spent,
        net_variance=net_variance,
        action_required=action,
        receipts=receipts,
        resolution_draft=resolution_draft
    )
