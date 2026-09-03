"""
Document Ingestion & Parsing Utility.

Handles three ingestion paths:
  1. Text-based PDF  → direct text extraction via pypdf (no vision needed)
  2. Image-based PDF → each page rendered to base64 PNG data URI (vision)
  3. PNG / JPEG      → optimised base64 data URI (vision)

The output of every parser method is a `ParsedDocument` dataclass that
carries either extracted_text or a list of image_data_uris (or both when
a PDF has mixed text/image pages).  The ExtractionService decides which
channel to send to the AI agent.
"""

from __future__ import annotations

import base64
import io
import logging
from dataclasses import dataclass, field
from enum import Enum

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Supported MIME types
# ---------------------------------------------------------------------------

class ContentType(str, Enum):
    PDF  = "application/pdf"
    PNG  = "image/png"
    JPEG = "image/jpeg"
    JPG  = "image/jpg"   # non-standard alias sometimes sent by browsers
    DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


SUPPORTED_CONTENT_TYPES: frozenset[str] = frozenset(
    ct.value for ct in ContentType
)

# Max dimension (pixels) when down-scaling images before base64 encoding.
# Keeps payload size under control while preserving OCR-relevant detail.
_MAX_IMAGE_DIM = 2048

# JPEG quality used when re-encoding images that need resizing.
_JPEG_QUALITY = 88


# ---------------------------------------------------------------------------
# Output dataclass
# ---------------------------------------------------------------------------

@dataclass
class ParsedDocument:
    """
    Result produced by DocumentParser for a single uploaded file.

    Exactly one of (extracted_text, image_data_uris) will be non-empty
    for a given document, though a mixed PDF may populate both.
    """

    filename: str
    content_type: str
    page_count: int = 0

    #: Raw text extracted from selectable PDF layers.
    extracted_text: str = ""

    #: Base64 data URIs — one per page/image — for multimodal LLM vision.
    image_data_uris: list[str] = field(default_factory=list)

    #: True when the document had no selectable text and relies on vision.
    is_image_based: bool = False

    @property
    def has_text(self) -> bool:
        return bool(self.extracted_text.strip())

    @property
    def has_images(self) -> bool:
        return bool(self.image_data_uris)

    @property
    def primary_content(self) -> str:
        """
        Returns extracted text when available, otherwise a compact
        summary of the data URIs for logging (not for LLM input).
        """
        if self.has_text:
            return self.extracted_text
        return f"[{len(self.image_data_uris)} image page(s) encoded as base64 data URIs]"


# ---------------------------------------------------------------------------
# DocumentParser
# ---------------------------------------------------------------------------

class DocumentParser:
    """
    Stateless utility class for document ingestion and content extraction.

    All public methods are static — instantiate freely or call directly.

    Usage
    -----
    >>> result = DocumentParser.parse(file_bytes, "invoice.pdf", "application/pdf")
    >>> result.extracted_text   # populated for text-based PDFs
    >>> result.image_data_uris  # populated for image-based PDFs / images
    """

    # ------------------------------------------------------------------
    # Primary entry point
    # ------------------------------------------------------------------

    @staticmethod
    def parse(
        file_bytes: bytes,
        filename: str,
        content_type: str,
    ) -> ParsedDocument:
        """
        Detect document type and dispatch to the correct parser.

        Parameters
        ----------
        file_bytes:
            Raw file content as bytes.
        filename:
            Original filename (used for logging and fallback type detection).
        content_type:
            MIME type declared by the HTTP client.

        Returns
        -------
        ParsedDocument with extracted_text and/or image_data_uris populated.

        Raises
        ------
        ValueError
            If the content_type is not in SUPPORTED_CONTENT_TYPES.
        """
        normalised_ct = DocumentParser._normalise_content_type(content_type, filename)

        if normalised_ct == ContentType.PDF.value:
            return DocumentParser._parse_pdf(file_bytes, filename)

        if normalised_ct == ContentType.DOCX.value:
            return DocumentParser._parse_docx(file_bytes, filename)

        if normalised_ct in (ContentType.PNG.value, ContentType.JPEG.value, ContentType.JPG.value):
            return DocumentParser._parse_image(file_bytes, filename, normalised_ct)

        raise ValueError(
            f"Unsupported content type '{content_type}'. "
            f"Supported: {sorted(SUPPORTED_CONTENT_TYPES)}"
        )

    # ------------------------------------------------------------------
    # DOCX parser
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_docx(file_bytes: bytes, filename: str) -> ParsedDocument:
        """Parse a Word document (.docx)."""
        try:
            import docx  # deferred: not available at import time
        except ImportError as exc:
            raise RuntimeError(
                "python-docx is required for DOCX parsing. Run: pip install python-docx"
            ) from exc

        try:
            doc = docx.Document(io.BytesIO(file_bytes))
            full_text = "\n".join(paragraph.text for paragraph in doc.paragraphs).strip()
            
            logger.info("DOCX '%s' → text-based extraction (%d chars).", filename, len(full_text))
            return ParsedDocument(
                filename=filename,
                content_type=ContentType.DOCX.value,
                page_count=1,
                extracted_text=full_text,
                is_image_based=False,
            )
        except Exception as e:
            logger.error("Failed to parse DOCX '%s': %s", filename, e)
            raise ValueError(f"Could not read DOCX file: {e}") from e

    # ------------------------------------------------------------------
    # PDF parser
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_pdf(file_bytes: bytes, filename: str) -> ParsedDocument:
        """
        Parse a PDF file.

        Strategy
        --------
        1. Attempt text extraction with pypdf.
        2. If meaningful text is found (>50 chars after stripping), treat
           the document as text-based and return extracted_text.
        3. Otherwise (scanned / image-only PDF), convert each page to a
           PNG base64 data URI using Pillow + pypdf's page-image rendering.
        """
        try:
            import pypdf  # deferred: not available at import time during tests
        except ImportError as exc:
            raise RuntimeError(
                "pypdf is required for PDF parsing. Run: pip install pypdf"
            ) from exc

        try:
            pdf_stream = io.BytesIO(file_bytes)
            reader = pypdf.PdfReader(pdf_stream)
            if reader.is_encrypted:
                raise ValueError("PDF is encrypted and cannot be parsed.")
            
            page_count = len(reader.pages)

            # ── Step 1: attempt text extraction ──────────────────────────
            text_parts: list[str] = []
            for page in reader.pages:
                page_text = page.extract_text() or ""
                text_parts.append(page_text)
        except Exception as e:
            logger.warning("PDF '%s' could not be parsed: %s", filename, e)
            raise ValueError(f"Could not read PDF: {e}")

        full_text = "\n\n".join(text_parts).strip()
        _TEXT_THRESHOLD = 50  # characters; fewer → treat as image-based

        if len(full_text) >= _TEXT_THRESHOLD:
            logger.info(
                "PDF '%s' → text-based extraction (%d chars, %d pages).",
                filename, len(full_text), page_count,
            )
            return ParsedDocument(
                filename=filename,
                content_type=ContentType.PDF.value,
                page_count=page_count,
                extracted_text=full_text,
                is_image_based=False,
            )

        # ── Step 2: image-based PDF → render pages to base64 ─────────
        logger.info(
            "PDF '%s' → image-based (only %d text chars). Rendering %d page(s) to base64.",
            filename, len(full_text), page_count,
        )
        data_uris = DocumentParser._render_pdf_pages_to_base64(reader, page_count)

        if not data_uris and not full_text:
            raise ValueError("PDF yielded no extractable text or images.")

        return ParsedDocument(
            filename=filename,
            content_type=ContentType.PDF.value,
            page_count=page_count,
            extracted_text=full_text,  # keep whatever sparse text exists
            image_data_uris=data_uris,
            is_image_based=True,
        )

    @staticmethod
    def _render_pdf_pages_to_base64(reader: object, page_count: int) -> list[str]:
        """
        Render each PDF page to a PNG base64 data URI via pypdf + Pillow.

        pypdf ≥ 4.x exposes `page.images` which yields embedded image
        XObjects.  For pages with no embedded images we fall back to a
        blank placeholder so every page index is preserved.
        """
        try:
            from PIL import Image  # noqa: PLC0415
        except ImportError as exc:
            raise RuntimeError(
                "Pillow is required for image-based PDF rendering. "
                "Run: pip install pillow"
            ) from exc

        data_uris: list[str] = []

        for page_idx, page in enumerate(reader.pages):  # type: ignore[attr-defined]
            page_images: list[str] = []

            # Extract embedded image XObjects from the page
            try:
                for img_obj in page.images:
                    try:
                        pil_img: Image.Image = Image.open(io.BytesIO(img_obj.data))
                        pil_img = DocumentParser._downscale_if_needed(pil_img)
                        uri = DocumentParser._pil_to_data_uri(pil_img)
                        page_images.append(uri)
                    except Exception as img_err:
                        logger.warning(
                            "Page %d: failed to decode embedded image — %s",
                            page_idx + 1, img_err,
                        )
            except AttributeError:
                pass  # older pypdf versions — no .images attribute

            if page_images:
                # Use the first (usually largest) image per page
                data_uris.extend(page_images[:1])
            else:
                # Fallback: create a minimal white placeholder so the LLM
                # knows a page existed but had no extractable image data.
                try:
                    from PIL import Image as PILImage  # noqa: PLC0415
                    placeholder = PILImage.new("RGB", (800, 200), color=(255, 255, 255))
                    data_uris.append(DocumentParser._pil_to_data_uri(placeholder))
                    logger.warning(
                        "Page %d: no embedded images found; using white placeholder.",
                        page_idx + 1,
                    )
                except Exception:
                    pass  # skip this page entirely if Pillow fails

        return data_uris

    # ------------------------------------------------------------------
    # Image parser (PNG / JPEG)
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_image(
        file_bytes: bytes,
        filename: str,
        content_type: str,
    ) -> ParsedDocument:
        """
        Convert a PNG or JPEG file into a base64 data URI.

        Down-scales images larger than _MAX_IMAGE_DIM on any axis to
        keep LLM token/payload cost manageable while preserving legibility.
        """
        try:
            from PIL import Image  # noqa: PLC0415
        except ImportError as exc:
            raise RuntimeError(
                "Pillow is required for image parsing. Run: pip install pillow"
            ) from exc

        img = Image.open(io.BytesIO(file_bytes))
        original_size = img.size
        img = DocumentParser._downscale_if_needed(img)

        if img.size != original_size:
            logger.info(
                "Image '%s' down-scaled from %s → %s.",
                filename, original_size, img.size,
            )

        data_uri = DocumentParser._pil_to_data_uri(img)
        logger.info(
            "Image '%s' encoded to base64 data URI (%.1f KB).",
            filename, len(data_uri) / 1024,
        )

        return ParsedDocument(
            filename=filename,
            content_type=content_type,
            page_count=1,
            image_data_uris=[data_uri],
            is_image_based=True,
        )

    # ------------------------------------------------------------------
    # Pillow helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _downscale_if_needed(img: object) -> object:
        """
        Proportionally down-scale a PIL Image if either dimension
        exceeds _MAX_IMAGE_DIM.  Returns the (possibly scaled) image.
        """
        from PIL import Image  # noqa: PLC0415

        assert isinstance(img, Image.Image)
        w, h = img.size
        if max(w, h) <= _MAX_IMAGE_DIM:
            return img

        scale = _MAX_IMAGE_DIM / max(w, h)
        new_size = (int(w * scale), int(h * scale))
        return img.resize(new_size, Image.LANCZOS)

    @staticmethod
    def _pil_to_data_uri(img: object, fmt: str = "JPEG") -> str:
        """
        Encode a PIL Image to a base64 data URI string.

        Parameters
        ----------
        img:
            A PIL.Image.Image instance.
        fmt:
            Output format — 'PNG' (lossless) or 'JPEG'.

        Returns
        -------
        A string like ``data:image/png;base64,<b64data>``.
        """
        from PIL import Image  # noqa: PLC0415

        assert isinstance(img, Image.Image)

        # Ensure RGB for JPEG compatibility (no alpha channel)
        if fmt == "JPEG" and img.mode in ("RGBA", "P", "LA"):
            img = img.convert("RGB")

        buffer = io.BytesIO()
        save_kwargs: dict = {"format": fmt}
        if fmt == "JPEG":
            save_kwargs["quality"] = _JPEG_QUALITY
            save_kwargs["optimize"] = True

        img.save(buffer, **save_kwargs)
        b64 = base64.b64encode(buffer.getvalue()).decode("ascii")
        mime = "image/png" if fmt == "PNG" else "image/jpeg"
        return f"data:{mime};base64,{b64}"

    # ------------------------------------------------------------------
    # Content-type normalisation
    # ------------------------------------------------------------------

    @staticmethod
    def _normalise_content_type(content_type: str, filename: str) -> str:
        """
        Normalise the MIME type string and fall back to filename extension
        if the client sent a generic or missing content type.
        """
        ct = content_type.lower().split(";")[0].strip()

        if ct in SUPPORTED_CONTENT_TYPES:
            return ct

        # Fallback: infer from filename extension
        lower_name = filename.lower()
        if lower_name.endswith(".pdf"):
            return ContentType.PDF.value
        if lower_name.endswith(".docx"):
            return ContentType.DOCX.value
        if lower_name.endswith(".png"):
            return ContentType.PNG.value
        if lower_name.endswith((".jpg", ".jpeg")):
            return ContentType.JPEG.value

        raise ValueError(
            f"Cannot determine document type from content_type='{content_type}' "
            f"and filename='{filename}'. Supported types: {sorted(SUPPORTED_CONTENT_TYPES)}"
        )
