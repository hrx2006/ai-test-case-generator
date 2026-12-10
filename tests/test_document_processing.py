"""Phase 2 document extraction, OCR, validation, and requirement identification tests."""

from __future__ import annotations

from io import BytesIO
import os
import shutil
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Table, TableStyle
from reportlab.pdfgen import canvas

from tcgen.ingestion import document as document_module
from tcgen.ingestion.document import extract_document
from tcgen.ingestion.loader import clean_text, split_requirements
from tcgen.pipeline import run_pipeline


def _pdf_with_pages(page_builders) -> bytes:
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=letter)
    for builder in page_builders:
        builder(pdf)
        pdf.showPage()
    pdf.save()
    return output.getvalue()


def _text_page(text: str):
    def builder(pdf):
        pdf.drawString(72, 720, text)
    return builder


def _image_page():
    image = Image.new("RGB", (900, 300), "white")
    ImageDraw.Draw(image).text((30, 100), "FR-2: The system must reject invalid input.", fill="black")
    stream = BytesIO()
    image.save(stream, format="PNG")
    stream.seek(0)
    image_reader = ImageReader(stream)

    def builder(pdf):
        pdf.drawImage(image_reader, 72, 450, width=450, height=150)
    return builder


def _scanned_pdf(path, pages: list[str]) -> None:
    """Create a real image-only PDF fixture for Tesseract verification."""
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=letter)
    font = None
    for candidate in ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(candidate).is_file():
            font = ImageFont.truetype(candidate, 72)
            break
    for text in pages:
        image = Image.new("RGB", (1800, 500), "white")
        draw = ImageDraw.Draw(image)
        draw.text((80, 180), text, fill="black", font=font, stroke_width=0)
        image_stream = BytesIO()
        image.save(image_stream, format="PNG")
        image_stream.seek(0)
        pdf.drawImage(ImageReader(image_stream), 36, 500, width=540, height=150)
        pdf.showPage()
    pdf.save()
    path.write_bytes(output.getvalue())


def _tesseract_available() -> bool:
    configured = os.getenv("TESSERACT_CMD", "").strip().strip('"')
    return bool((Path(configured).is_file() if configured else False) or shutil.which(configured or "tesseract"))


def test_multipage_text_pdf_preserves_order_and_special_characters(tmp_path):
    path = tmp_path / "requirements.pdf"
    path.write_bytes(_pdf_with_pages([
        _text_page("1.1: The café service shall accept naïve input."),
        _text_page("1.2: The system must preserve € and 中文 characters."),
    ]))

    result = extract_document(path)

    assert result.page_count == 2
    assert result.pages_processed == 2
    assert result.ocr_pages == []
    assert result.text.index("café") < result.text.index("€")


def test_mixed_pdf_ocr_is_selective_and_preserves_page_order(tmp_path, monkeypatch):
    path = tmp_path / "mixed.pdf"
    path.write_bytes(_pdf_with_pages([_text_page("FR-1: The system must accept valid input."), _image_page()]))
    calls = []

    def fake_ocr(pdf_path, page_index):
        calls.append(page_index)
        return "FR-2: The system must reject invalid input.", None

    monkeypatch.setattr("tcgen.ingestion.document._ocr_page", fake_ocr)
    result = extract_document(path)

    assert calls == [1]
    assert result.text_pages == [1]
    assert result.ocr_pages == [2]
    assert result.text.index("FR-1") < result.text.index("FR-2")


def test_ocr_failure_and_unreadable_pages_are_reported(tmp_path, monkeypatch):
    path = tmp_path / "unreadable.pdf"
    path.write_bytes(_pdf_with_pages([_text_page("FR-1: The system must accept input."), lambda pdf: None]))
    monkeypatch.setattr("tcgen.ingestion.document._ocr_page", lambda *_: ("", "OCR failed; page skipped."))

    result = extract_document(path)

    assert "OCR failed" in " ".join(result.warnings)
    assert "no readable text" in " ".join(result.warnings)
    assert "FR-1" in result.text


def test_ocr_unavailable_is_reported_clearly(tmp_path, monkeypatch):
    path = tmp_path / "ocr-unavailable.pdf"
    path.write_bytes(_pdf_with_pages([_image_page()]))
    monkeypatch.delenv("TESSERACT_CMD", raising=False)
    monkeypatch.setattr("tcgen.ingestion.document.shutil.which", lambda _: None)

    with pytest.raises(ValueError, match="Tesseract executable is unavailable"):
        extract_document(path)


def test_ocr_timeout_is_reported_and_page_is_not_marked_successful(tmp_path, monkeypatch):
    path = tmp_path / "ocr-timeout.pdf"
    path.write_bytes(_pdf_with_pages([_image_page()]))
    monkeypatch.setattr("tcgen.ingestion.document._resolve_tesseract", lambda: ("tesseract", None))

    import pytesseract

    monkeypatch.setattr(pytesseract, "image_to_string", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("timeout")))
    with pytest.raises(ValueError, match="OCR timed out"):
        extract_document(path)


@pytest.mark.real_ocr
@pytest.mark.skipif(not _tesseract_available(), reason="Local Tesseract executable is unavailable")
def test_real_tesseract_scanned_multipage_pdf_reaches_generation_pipeline(tmp_path):
    path = tmp_path / "real-scanned.pdf"
    _scanned_pdf(path, [
        "FR-1: The system must accept a valid email address.",
        "FR-2: The system must reject an invalid email address.",
    ])

    result = extract_document(path)
    pipeline = run_pipeline(path, use_ai=False)

    assert result.page_count == 2
    assert result.ocr_pages == [1, 2]
    assert "FR-1" in result.text and "FR-2" in result.text
    assert result.text.index("FR-1") < result.text.index("FR-2")
    assert {item.requirement_id for item in pipeline.requirements} >= {"FR-1", "FR-2"}
    assert pipeline.result.valid_cases


def test_table_pdf_and_numbered_requirements_feed_existing_parser(tmp_path):
    path = tmp_path / "table.pdf"
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=letter)
    table = Table([["ID", "Requirement"], ["REQ-1", "The system must validate email."], ["REQ-2", "The system shall reject blanks."]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
    table.wrapOn(pdf, 450, 200)
    table.drawOn(pdf, 72, 550)
    pdf.save()
    path.write_bytes(output.getvalue())

    result = extract_document(path)
    requirements = split_requirements(clean_text(result.text))

    assert {item[0] for item in requirements} >= {"REQ-1", "REQ-2"}


def test_two_column_pdf_keeps_content_from_both_columns(tmp_path):
    path = tmp_path / "columns.pdf"
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=letter)
    pdf.drawString(72, 720, "FR-10: The system must validate usernames.")
    pdf.drawString(330, 720, "FR-11: The system must reject blank usernames.")
    pdf.drawString(72, 700, "- Preserve the source identifier.")
    pdf.drawString(330, 700, "- Show a validation message.")
    pdf.save()
    path.write_bytes(output.getvalue())

    result = extract_document(path)
    requirements = split_requirements(clean_text(result.text))

    assert "FR-10" in result.text and "FR-11" in result.text
    assert {item[0] for item in requirements} >= {"FR-10", "FR-11"}


def test_corrupt_password_protected_and_page_limit_errors(tmp_path):
    corrupt = tmp_path / "corrupt.pdf"
    corrupt.write_bytes(b"%PDF-not-a-real-pdf")
    with pytest.raises(ValueError, match="Could not read PDF"):
        extract_document(corrupt)

    plain = tmp_path / "plain.pdf"
    plain.write_bytes(_pdf_with_pages([_text_page("FR-1: The system must accept input.")]))
    encrypted = tmp_path / "encrypted.pdf"
    reader = PdfReader(str(plain))
    writer = PdfWriter()
    writer.add_page(reader.pages[0])
    writer.encrypt("secret")
    with encrypted.open("wb") as stream:
        writer.write(stream)
    with pytest.raises(ValueError, match="Password-protected"):
        extract_document(encrypted)

    with pytest.raises(ValueError, match="maximum supported"):
        extract_document(plain, max_pages=0)


def test_invalid_encoding_and_unsupported_format_are_rejected(tmp_path):
    bad_text = tmp_path / "bad.txt"
    bad_text.write_bytes(b"FR-1: \xff")
    with pytest.raises(ValueError, match="Could not read text"):
        extract_document(bad_text)

    unsupported = tmp_path / "requirements.docx"
    unsupported.write_bytes(b"PK")
    with pytest.raises(ValueError, match="Unsupported document type"):
        extract_document(unsupported)
