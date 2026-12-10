"""Tests for text/PDF loading, cleanup, and requirement splitting."""

from pathlib import Path

import pytest
from reportlab.pdfgen import canvas

from tcgen.ingestion import clean_text, load_document, split_requirements


def test_load_txt_document(tmp_path: Path) -> None:
    path = tmp_path / "requirements.txt"
    path.write_text("FR-1: The system must accept email.", encoding="utf-8")

    assert "FR-1" in load_document(path)


def test_load_pdf_document(tmp_path: Path) -> None:
    path = tmp_path / "requirements.pdf"
    pdf = canvas.Canvas(str(path))
    pdf.drawString(72, 720, "REQ-001: The system shall accept valid email.")
    pdf.save()

    assert "REQ-001" in load_document(path)


def test_pdf_page_headers_footers_and_preamble_do_not_become_requirements(tmp_path: Path) -> None:
    path = tmp_path / "multi-page.pdf"
    pdf = canvas.Canvas(str(path))
    pdf.drawString(72, 760, "Payment Processing Requirements")
    pdf.drawString(72, 720, "Payment flow")
    pdf.drawString(72, 680, "3.2.1 An authenticated customer shall submit a payment amount from 1 to 10000.")
    pdf.drawString(72, 40, "AI Test Case Generator | Sample payment requirements Page 1")
    pdf.showPage()
    pdf.drawString(72, 760, "Payment Processing Requirements")
    pdf.drawString(72, 740, "Continued")
    pdf.drawString(72, 720, "Payment limits")
    pdf.drawString(72, 680, "3.2.2 The system must reject a payment greater than 5000.")
    pdf.drawString(72, 40, "AI Test Case Generator | Sample payment requirements Page 2")
    pdf.save()

    requirements = split_requirements(load_document(path))

    assert requirements == [
        ("3.2.1", "An authenticated customer shall submit a payment amount from 1 to 10000."),
        ("3.2.2", "The system must reject a payment greater than 5000."),
    ]


def test_reject_unsupported_file(tmp_path: Path) -> None:
    path = tmp_path / "requirements.docx"
    path.write_text("text", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported document type"):
        load_document(path)


def test_reject_empty_txt_and_empty_pdf(tmp_path: Path) -> None:
    path = tmp_path / "empty.txt"
    path.write_text("  \n", encoding="utf-8")
    with pytest.raises(ValueError, match="no extractable text"):
        load_document(path)
    empty_pdf = tmp_path / "empty.pdf"
    canvas.Canvas(str(empty_pdf)).save()
    with pytest.raises(ValueError, match="no extractable text"):
        load_document(empty_pdf)


def test_split_explicit_ids_and_keep_wrapped_lines() -> None:
    items = split_requirements(
        "REQ-001: The system shall verify an email.\n  It shall then create a session.\n"
        "FR-1 The system must reject invalid input.\n1.1 The user must provide age.\n3.2.1 Store result."
    )

    assert [item[0] for item in items] == ["REQ-001", "FR-1", "1.1", "3.2.1"]
    assert "create a session" in items[0][1]


def test_split_unmarked_sentences_generates_ids() -> None:
    items = split_requirements("The system shall validate email. The system must reject duplicates.")

    assert items == [
        ("REQ_001", "The system shall validate email."),
        ("REQ_002", "The system must reject duplicates."),
    ]


def test_split_bullets_mixed_with_numbered_items() -> None:
    items = split_requirements("- The user must provide a name.\n2) The system must store it.\nFR-8: Reject blanks.")

    assert [item[0] for item in items] == ["REQ_001", "REQ_002", "FR-8"]
    assert len(items) == 3


def test_clean_text_removes_repeated_headers_and_page_numbers() -> None:
    cleaned = clean_text("SPECIFICATION\n1\nFR-1: First line\ncontinued detail\nSPECIFICATION\n2\nFR-2: Second line")

    assert "SPECIFICATION" not in cleaned
    assert "continued detail" in cleaned
    assert "\n1\n" not in f"\n{cleaned}\n"


def test_clean_text_removes_single_document_title() -> None:
    assert clean_text("AUTHENTICATION REQUIREMENTS\nFR-1: Validate login") == "FR-1: Validate login"


def test_empty_split_returns_no_requirements() -> None:
    assert split_requirements(" \n ") == []
