"""Safe document extraction with selective OCR for PDF pages."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pdfplumber
from pypdf import PdfReader
import os
import shutil

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 100


@dataclass
class ExtractionResult:
    """Extracted source text and diagnostics suitable for API/UI consumers."""

    text: str
    page_count: int = 0
    pages_processed: int = 0
    text_pages: list[int] = field(default_factory=list)
    ocr_pages: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ocr_used(self) -> bool:
        return bool(self.ocr_pages)

    def as_dict(self) -> dict[str, Any]:
        return {
            "page_count": self.page_count,
            "pages_processed": self.pages_processed,
            "text_pages": self.text_pages,
            "ocr_pages": self.ocr_pages,
            "ocr_used": self.ocr_used,
            "warnings": self.warnings,
        }


def extract_document(
    path: str | Path,
    *,
    max_bytes: int = MAX_DOCUMENT_BYTES,
    max_pages: int = MAX_PDF_PAGES,
) -> ExtractionResult:
    """Extract UTF-8 text or PDF text, OCRing only image/empty PDF pages."""
    document_path = Path(path)
    suffix = document_path.suffix.casefold()
    if suffix not in {".txt", ".pdf"}:
        raise ValueError(f"Unsupported document type '{suffix or '(no extension)'}'; use .txt or .pdf.")
    if not document_path.is_file():
        raise FileNotFoundError(f"Requirement document not found: {document_path}")
    if document_path.stat().st_size > max_bytes:
        raise ValueError(f"Document exceeds the {max_bytes // (1024 * 1024)} MB limit.")

    if suffix == ".txt":
        try:
            text = document_path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            raise ValueError(f"Could not read text document '{document_path}': {exc}") from exc
        if not text.strip():
            raise ValueError(f"Document '{document_path}' contains no extractable text or meaningful content.")
        return ExtractionResult(text=text, pages_processed=1, text_pages=[1])

    return _extract_pdf(document_path, max_bytes=max_bytes, max_pages=max_pages)


def _extract_pdf(path: Path, *, max_bytes: int, max_pages: int) -> ExtractionResult:
    try:
        reader = PdfReader(str(path), strict=False)
        if reader.is_encrypted:
            try:
                decrypted = reader.decrypt("")
            except Exception as exc:
                raise ValueError("Password-protected PDF cannot be processed without a password.") from exc
            if not decrypted:
                raise ValueError("Password-protected PDF cannot be processed without a password.")
        page_count = len(reader.pages)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not read PDF '{path}': {exc}") from exc
    if page_count > max_pages:
        raise ValueError(f"PDF contains {page_count} pages; the maximum supported is {max_pages}.")
    if page_count == 0:
        raise ValueError(f"PDF '{path}' contains no extractable text or pages.")

    page_text: list[str] = []
    text_pages: list[int] = []
    ocr_pages: list[int] = []
    warnings: list[str] = []
    try:
        with pdfplumber.open(path) as pdf:
            for index, page in enumerate(pdf.pages, start=1):
                extracted = (page.extract_text(x_tolerance=2, y_tolerance=3) or "").strip()
                if not extracted:
                    extracted = _extract_tables(page)
                has_images = bool(getattr(page, "images", []))
                if extracted:
                    text_pages.append(index)
                    page_text.append(extracted)
                    if has_images:
                        warnings.append(f"Page {index} contains images; OCR was not needed because text was extracted.")
                    continue
                if has_images or not extracted:
                    ocr_text, ocr_warning = _ocr_page(path, index - 1)
                    if ocr_text.strip():
                        ocr_pages.append(index)
                        page_text.append(ocr_text.strip())
                    else:
                        page_text.append("")
                    if ocr_warning:
                        warnings.append(f"Page {index}: {ocr_warning}")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not extract text from PDF '{path}': {exc}") from exc

    meaningful = [text for text in page_text if text.strip()]
    if not meaningful:
        diagnostic = f" Details: {' '.join(warnings)}" if warnings else ""
        raise ValueError(
            f"PDF '{path}' contains no extractable text or meaningful content; OCR may be unavailable or unreadable.{diagnostic}"
        )
    if len(meaningful) < page_count:
        warnings.append(f"{page_count - len(meaningful)} page(s) contained no readable text.")
    return ExtractionResult(
        text="\n\f\n".join(page_text),
        page_count=page_count,
        pages_processed=page_count,
        text_pages=text_pages,
        ocr_pages=ocr_pages,
        warnings=list(dict.fromkeys(warnings)),
    )


def _extract_tables(page: Any) -> str:
    """Preserve table cells when normal PDF text extraction returns nothing."""
    rows: list[str] = []
    try:
        for table in page.extract_tables() or []:
            for row in table:
                cells = [str(cell or "").strip() for cell in row]
                if any(cells):
                    rows.append(" | ".join(cells))
    except Exception:
        return ""
    return "\n".join(rows)


def _ocr_page(path: Path, page_index: int) -> tuple[str, str | None]:
    """OCR one PDF page using local PyMuPDF/pytesseract when installed."""
    try:
        import fitz
        import pytesseract
    except ImportError:
        return "", "OCR dependencies are not installed; install PyMuPDF, pytesseract, and Tesseract OCR."
    try:
        executable, executable_warning = _resolve_tesseract()
        if executable_warning:
            return "", executable_warning
        pytesseract.pytesseract.tesseract_cmd = executable
        try:
            timeout_seconds = max(1, int(os.getenv("OCR_TIMEOUT_SECONDS", "30")))
        except ValueError:
            timeout_seconds = 30
        document = fitz.open(str(path))
        try:
            page = document.load_page(page_index)
            image = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            from PIL import Image
            from io import BytesIO

            pil_image = Image.open(BytesIO(image.tobytes("png")))
            return pytesseract.image_to_string(pil_image, timeout=timeout_seconds), None
        finally:
            document.close()
    except pytesseract.pytesseract.TesseractNotFoundError:
        return "", "Tesseract executable is unavailable; install Tesseract or set TESSERACT_CMD."
    except RuntimeError as exc:
        if "timeout" in str(exc).casefold():
            return "", "OCR timed out; page skipped. Increase OCR_TIMEOUT_SECONDS only when appropriate."
        return "", f"OCR failed ({exc.__class__.__name__}); page skipped."
    except Exception as exc:
        return "", f"OCR failed ({exc.__class__.__name__}); page skipped."


def _resolve_tesseract() -> tuple[str | None, str | None]:
    """Resolve Windows PATH/TESSERACT_CMD and the Docker executable safely."""
    configured = os.getenv("TESSERACT_CMD", "").strip().strip('"')
    if configured:
        configured_path = Path(configured)
        if configured_path.is_file():
            return str(configured_path), None
        discovered = shutil.which(configured)
        if discovered:
            return discovered, None
        return None, f"Configured TESSERACT_CMD was not found: {configured}."
    discovered = shutil.which("tesseract")
    if discovered:
        return discovered, None
    return None, "Tesseract executable is unavailable; install Tesseract or set TESSERACT_CMD."
