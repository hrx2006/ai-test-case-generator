"""API endpoint tests using FastAPI TestClient."""

from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from tcgen.api import auth
from tcgen.api.main import MAX_UPLOAD_BYTES, app, settings

client = TestClient(app)


@pytest.fixture(autouse=True)
def signed_in_test_client(tmp_path, monkeypatch):
    """Give each API test an isolated account database and authenticated session."""
    client.cookies.clear()
    monkeypatch.setattr(settings, "auth_db_path", str(tmp_path / "api-users.sqlite3"))
    monkeypatch.setattr(auth, "PASSWORD_ITERATIONS", 1_000)
    response = client.post(
        "/auth/register",
        json={
            "email": f"{uuid4().hex}@example.test",
            "display_name": "API Test User",
            "password": "test-password",
        },
    )
    assert response.status_code == 201
    yield
    client.cookies.clear()


def _pdf_bytes() -> bytes:
    memory = BytesIO()
    pdf = canvas.Canvas(memory)
    pdf.drawString(72, 720, "FR-1: The system must accept an email of valid email format.")
    pdf.save()
    return memory.getvalue()


def test_health_and_samples() -> None:
    health = client.get("/health")
    samples = client.get("/samples")

    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert "ai_backend" in health.json()
    assert "sample_login.txt" in samples.json()["files"]


def test_generate_from_txt_includes_cases_and_flagged_requirements(monkeypatch) -> None:
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: None)
    sample = open("data/samples/sample_login.txt", "rb").read()

    response = client.post("/generate", files={"file": ("sample_login.txt", sample, "text/plain")})

    assert response.status_code == 200
    body = response.json()
    assert body["test_cases"]
    assert {item["requirement_id"] for item in body["flagged_requirements"]} == {"FR-3", "FR-4"}
    assert not any(case["requirement_id"] in {"FR-3", "FR-4"} for case in body["test_cases"])


def test_generate_from_pdf(monkeypatch) -> None:
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: None)

    response = client.post("/generate", files={"file": ("requirements.pdf", _pdf_bytes(), "application/pdf")})

    assert response.status_code == 200
    assert response.json()["test_cases"]


def test_extract_preview_returns_requirements_and_page_diagnostics() -> None:
    response = client.post("/extract", files={"file": ("requirements.pdf", _pdf_bytes(), "application/pdf")})

    assert response.status_code == 200
    body = response.json()
    assert body["requirements"][0]["requirement_id"] == "FR-1"
    assert body["extraction"]["page_count"] == 1
    assert body["extraction"]["pages_processed"] == 1
    assert body["extraction"]["ocr_used"] is False


def test_upload_content_validation_rejects_fake_pdf_and_invalid_text() -> None:
    fake_pdf = client.post("/extract", files={"file": ("requirements.pdf", b"not a pdf", "application/pdf")})
    invalid_text = client.post("/extract", files={"file": ("requirements.txt", b"FR-1: \xff", "text/plain")})

    assert fake_pdf.status_code == 400
    assert "valid PDF" in fake_pdf.json()["detail"]
    assert invalid_text.status_code == 400
    assert "UTF-8" in invalid_text.json()["detail"]


def test_generate_use_ai_flag_respects_off_backend(monkeypatch) -> None:
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: None)
    data = b"FR-1: The system must accept an email of valid email format."

    response = client.post("/generate?use_ai=true", files={"file": ("req.txt", data, "text/plain")})

    assert response.status_code == 200
    assert response.json()["ai_stats"]["backend_used"] == "off"
    assert any("AI_BACKEND is off" in warning for warning in response.json()["warnings"])


def test_upload_validation_status_codes(monkeypatch) -> None:
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: None)
    unsupported = client.post("/generate", files={"file": ("requirements.docx", b"x", "application/octet-stream")})
    empty = client.post("/generate", files={"file": ("empty.txt", b"  \n", "text/plain")})
    oversized = client.post("/generate", files={"file": ("large.txt", b"x" * (MAX_UPLOAD_BYTES + 1), "text/plain")})

    assert unsupported.status_code == 415
    assert empty.status_code == 400
    assert oversized.status_code == 413


def test_export_xlsx_download_and_invalid_format(monkeypatch) -> None:
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: None)
    data = b"FR-1: The system must accept an email of valid email format."
    response = client.post("/export/xlsx", files={"file": ("req.txt", data, "text/plain")})
    invalid = client.post("/export/zip", files={"file": ("req.txt", data, "text/plain")})

    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith("attachment;")
    assert "spreadsheetml" in response.headers["content-type"]
    assert response.content[:2] == b"PK"
    assert invalid.status_code in {400, 422}
