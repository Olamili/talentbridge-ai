"""
Extraction Service Orchestrator.

`ExtractionService` is the single public interface between the API layer
(Phase 3) and the AI extraction pipeline.  It:

  1. Validates the file size and MIME type.
  2. Delegates parsing to DocumentParser (text extraction or image encoding).
  3. Builds the prompt payload (text and/or image messages).
  4. Calls the pydantic-ai Agent and returns a validated ExtractedDocument.
  5. Catches and classifies all errors into structured ExtractionError
     exceptions so the API layer never receives an unhandled exception.

Design principles
-----------------
- Pure async — safe to use inside FastAPI's event loop.
- Stateless — ExtractionService holds no instance data; all state is
  local to each `extract_document` call.
- Never crashes the process — every foreseeable failure mode is caught
  and re-raised as a typed ExtractionError with a machine-readable code.
"""

from __future__ import annotations

import logging
import time
from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelRequest,
    UserPromptPart,
    BinaryImage,
)
import base64

from app.models.schemas import DocumentType, ExtractedDocument
from app.services.document_parser import (
    SUPPORTED_CONTENT_TYPES,
    DocumentParser,
    ParsedDocument,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration constants
# ---------------------------------------------------------------------------

MAX_FILE_SIZE_BYTES: int = 15 * 1024 * 1024   # 15 MB hard limit
MAX_TEXT_CHARS: int      = 60_000              # truncate extremely long PDFs


# ---------------------------------------------------------------------------
# Typed error hierarchy
# ---------------------------------------------------------------------------

class ExtractionErrorCode(str, Enum):
    FILE_TOO_LARGE      = "FILE_TOO_LARGE"
    UNSUPPORTED_TYPE    = "UNSUPPORTED_TYPE"
    PARSE_FAILURE       = "PARSE_FAILURE"
    AGENT_FAILURE       = "AGENT_FAILURE"
    VALIDATION_FAILURE  = "VALIDATION_FAILURE"
    EMPTY_DOCUMENT      = "EMPTY_DOCUMENT"


class ExtractionError(Exception):
    """
    Structured exception raised by ExtractionService.

    Attributes
    ----------
    code:
        Machine-readable error code from ExtractionErrorCode.
    detail:
        Human-readable explanation safe to surface in API responses.
    """

    def __init__(self, code: ExtractionErrorCode, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail

    def __repr__(self) -> str:
        return f"ExtractionError(code={self.code!r}, detail={self.detail!r})"


# ---------------------------------------------------------------------------
# Extraction Service
# ---------------------------------------------------------------------------

class ExtractionService:
    """
    Orchestrates the full document extraction pipeline.

    Usage
    -----
    >>> from app.services.extractor import ExtractionService
    >>> svc = ExtractionService()
    >>> doc = await svc.extract_document(file_bytes, "invoice.pdf", "application/pdf")
    >>> doc.total_amount   # Decimal — guaranteed
    """

    def __init__(self, agent: Optional[Agent] = None) -> None:
        """
        Parameters
        ----------
        agent:
            Optional pre-built pydantic-ai Agent.  When None, the module-
            level singleton from app.services.agent is used.  Pass an
            explicit agent in tests to inject mocks.
        """
        self._agent = agent

    def _get_agent(self) -> Agent:
        if self._agent is not None:
            return self._agent
        # Lazy import to avoid circular deps and to keep tests fast.
        from app.services.agent import get_extraction_agent  # noqa: PLC0415
        return get_extraction_agent()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def extract_document(
        self,
        file_bytes: bytes,
        filename: str,
        content_type: str,
    ) -> ExtractedDocument:
        """
        Full extraction pipeline: validate → parse → extract → return.

        Parameters
        ----------
        file_bytes:
            Raw bytes of the uploaded document.
        filename:
            Original filename for logging and extension-based type detection.
        content_type:
            HTTP Content-Type declared by the client.

        Returns
        -------
        ExtractedDocument
            Fully validated Pydantic model.  All monetary fields are Decimal.

        Raises
        ------
        ExtractionError
            On any validation, parsing, or AI inference failure.
        """
        t_start = time.monotonic()
        logger.info(
            "ExtractionService: start — file='%s', type='%s', size=%d bytes",
            filename, content_type, len(file_bytes),
        )

        # ── Guard 1: file size ────────────────────────────────────────
        self._validate_file_size(file_bytes, filename)

        # ── Guard 2: MIME type ────────────────────────────────────────
        self._validate_content_type(content_type, filename)

        # ── Step 1: Parse / decode the document ───────────────────────
        parsed = self._parse(file_bytes, filename, content_type)

        # ── Guard 3: empty document ───────────────────────────────────
        if not parsed.has_text and not parsed.has_images:
            raise ExtractionError(
                ExtractionErrorCode.EMPTY_DOCUMENT,
                f"Document '{filename}' yielded no extractable text or images.",
            )

        # ── Step 2: Build prompt and call the agent ───────────────────
        extracted = await self._run_agent(parsed)

        # ── Step 3: Stamp audit fields ────────────────────────────────
        extracted = extracted.model_copy(
            update={
                "raw_text": (
                    parsed.extracted_text[:MAX_TEXT_CHARS]
                    if parsed.has_text
                    else None
                ),
            }
        )

        elapsed_ms = int((time.monotonic() - t_start) * 1000)
        logger.info(
            "ExtractionService: done — doc_type=%s, confidence=%s, elapsed=%dms",
            extracted.document_type,
            extracted.extraction_confidence,
            elapsed_ms,
        )
        return extracted

    # ------------------------------------------------------------------
    # Validation guards
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_file_size(file_bytes: bytes, filename: str) -> None:
        size = len(file_bytes)
        if size > MAX_FILE_SIZE_BYTES:
            raise ExtractionError(
                ExtractionErrorCode.FILE_TOO_LARGE,
                f"File '{filename}' is {size:,} bytes "
                f"({size / 1_048_576:.1f} MB), which exceeds the "
                f"{MAX_FILE_SIZE_BYTES // 1_048_576} MB limit.",
            )

    @staticmethod
    def _validate_content_type(content_type: str, filename: str) -> None:
        normalised = content_type.lower().split(";")[0].strip()
        lower_name = filename.lower()

        is_valid_ct = normalised in SUPPORTED_CONTENT_TYPES
        is_valid_ext = any(
            lower_name.endswith(ext)
            for ext in (".pdf", ".png", ".jpg", ".jpeg")
        )

        if not is_valid_ct and not is_valid_ext:
            raise ExtractionError(
                ExtractionErrorCode.UNSUPPORTED_TYPE,
                f"Content type '{content_type}' is not supported. "
                f"Accepted: PDF, PNG, JPEG.",
            )

    # ------------------------------------------------------------------
    # Parsing step
    # ------------------------------------------------------------------

    @staticmethod
    def _parse(
        file_bytes: bytes,
        filename: str,
        content_type: str,
    ) -> ParsedDocument:
        try:
            return DocumentParser.parse(file_bytes, filename, content_type)
        except ValueError as exc:
            raise ExtractionError(
                ExtractionErrorCode.UNSUPPORTED_TYPE, str(exc)
            ) from exc
        except Exception as exc:
            logger.exception("DocumentParser raised an unexpected error.")
            raise ExtractionError(
                ExtractionErrorCode.PARSE_FAILURE,
                f"Failed to parse '{filename}': {exc}",
            ) from exc

    # ------------------------------------------------------------------
    # Agent invocation
    # ------------------------------------------------------------------

    async def _run_agent(self, parsed: ParsedDocument) -> ExtractedDocument:
        """
        Build the agent prompt from parsed content and invoke the LLM.

        Text documents → plain string prompt.
        Image documents → structured message with image data URIs.
        Mixed           → text prompt followed by image data URIs.
        """
        agent = self._get_agent()

        try:
            if parsed.has_text and not parsed.is_image_based:
                # ── Text-only path ────────────────────────────────────
                prompt = self._build_text_prompt(parsed)
                result = await agent.run(prompt)

            elif parsed.has_images:
                # ── Vision path (images or image-based PDFs) ──────────
                prompt = self._build_text_prompt(parsed)
                result = await agent.run(
                    prompt,
                    message_history=self._build_image_messages(parsed),
                )

            else:
                # Fallback: send whatever text we have
                result = await agent.run(parsed.extracted_text or "(empty document)")

            return result.output  # type: ignore[return-value]

        except Exception as exc:
            error_str = str(exc)
            # Distinguish pydantic validation failures from LLM failures
            if "ValidationError" in type(exc).__name__ or "validation" in error_str.lower():
                logger.exception("Agent returned data that failed schema validation.")
                raise ExtractionError(
                    ExtractionErrorCode.VALIDATION_FAILURE,
                    f"AI output did not match ExtractedDocument schema: {exc}",
                ) from exc

            logger.exception("Agent call failed.")
            raise ExtractionError(
                ExtractionErrorCode.AGENT_FAILURE,
                f"AI model inference failed: {exc}",
            ) from exc

    # ------------------------------------------------------------------
    # Prompt builders
    # ------------------------------------------------------------------

    @staticmethod
    def _build_text_prompt(parsed: ParsedDocument) -> str:
        """Construct the user-turn text prompt from parsed content."""
        lines = [
            f"Document: {parsed.filename}",
            f"Pages: {parsed.page_count}",
            "",
            "Please extract all financial data from the following document",
            "and return it as a structured ExtractedDocument.",
            "",
        ]

        if parsed.has_text:
            text = parsed.extracted_text[:MAX_TEXT_CHARS]
            if len(parsed.extracted_text) > MAX_TEXT_CHARS:
                text += "\n\n[... document truncated at 60,000 chars ...]"
            lines += ["--- DOCUMENT TEXT ---", text, "--- END ---"]
        elif parsed.has_images:
            lines.append(
                f"The document is image-based ({len(parsed.image_data_uris)} page image(s) "
                f"are provided as data URIs in the attached images)."
            )

        return "\n".join(lines)

    @staticmethod
    def _build_image_messages(parsed: ParsedDocument) -> list[ModelRequest]:
        """
        Build pydantic-ai ModelRequest objects carrying binary image data.
        """
        messages: list[ModelRequest] = []
        for idx, data_uri in enumerate(parsed.image_data_uris):
            try:
                # data_uri format: "data:image/png;base64,iVBORw0KGgo..."
                header, encoded = data_uri.split(',', 1)
                media_type = header.split(';')[0].split(':')[1]
                image_bytes = base64.b64decode(encoded)
            except Exception as e:
                logger.error(f"Failed to decode image data URI: {e}")
                continue

            messages.append(
                ModelRequest(
                    parts=[
                        UserPromptPart(
                            content=f"Document page {idx + 1} of {len(parsed.image_data_uris)}:"
                        ),
                        BinaryImage(data=image_bytes, media_type=media_type),
                    ]
                )
            )
        return messages

    # ------------------------------------------------------------------
    # Decimal integrity assertion (called by tests / health checks)
    # ------------------------------------------------------------------

    @staticmethod
    def assert_decimal_integrity(doc: ExtractedDocument) -> dict[str, bool]:
        """
        Verify that every monetary field in the document is a Decimal instance.

        Returns a dict mapping field paths to True/False.
        Raises AssertionError if any field is not a Decimal.
        """
        results: dict[str, bool] = {}

        def check(path: str, value: object) -> None:
            ok = isinstance(value, Decimal)
            results[path] = ok
            if not ok:
                raise AssertionError(
                    f"Field '{path}' is {type(value).__name__!r} "
                    f"(value={value!r}), expected Decimal."
                )

        check("subtotal", doc.subtotal)
        check("tax_amount", doc.tax_amount)
        check("total_amount", doc.total_amount)

        if doc.extraction_confidence is not None:
            check("extraction_confidence", doc.extraction_confidence)

        for i, item in enumerate(doc.line_items):
            prefix = f"line_items[{i}]"
            check(f"{prefix}.quantity", item.quantity)
            check(f"{prefix}.unit_price", item.unit_price)
            check(f"{prefix}.subtotal", item.subtotal)
            check(f"{prefix}.total_amount", item.total_amount)
            if item.tax_amount is not None:
                check(f"{prefix}.tax_amount", item.tax_amount)
            if item.tax_rate is not None:
                check(f"{prefix}.tax_rate", item.tax_rate)

        return results
