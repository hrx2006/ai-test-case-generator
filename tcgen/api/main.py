"""FastAPI service for generating and downloading requirements-based test cases."""

from __future__ import annotations

import json
import logging
import re
import smtplib
import shutil
import time
import tempfile
from pathlib import Path
from typing import Any, Literal

from fastapi import Cookie, Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from starlette.background import BackgroundTask

from app.config import get_settings
from app.models import Requirement, TestCase
from tcgen.api.auth import (
    authenticate_user, clear_rate_limit, consume_auth_token, create_auth_token, create_session,
    create_user, delete_session, get_session_user, get_user_by_email, mark_email_verified,
    record_rate_limit_failure, revoke_user_sessions, set_email_verified, set_user_password, rate_limit_status,
)
from tcgen.api.security import CSRF_COOKIE, CSRFMiddleware, SecurityHeadersMiddleware, new_csrf_token
from tcgen.api.projects import (
    MAX_PROJECT_PAYLOAD_BYTES,
    ProjectCreateRequest,
    ProjectUpdateRequest,
    create_project,
    delete_project,
    get_project,
    list_projects,
    project_statistics,
    update_project,
)
from tcgen.api.evaluation import get_results, get_summary, list_datasets, run_dataset
from tcgen.export.csv_export import export_csv
from tcgen.export.excel_export import export_excel
from tcgen.export.json_export import export_json
from tcgen.ingestion import clean_text, extract_document, split_requirements
from tcgen.ingestion.document import MAX_DOCUMENT_BYTES
from tcgen.parsing import parse_requirement
from tcgen.pipeline import run_pipeline
from tcgen.validation.pipeline import run_validation

logger = logging.getLogger(__name__)
settings = get_settings()
MAX_UPLOAD_BYTES = MAX_DOCUMENT_BYTES
PROJECT_ROOT = Path(__file__).resolve().parents[2]
SAMPLES_DIR = PROJECT_ROOT / "data" / "samples"
UI_DIR = Path(__file__).resolve().parents[1] / "ui" / "web"
SESSION_COOKIE = "tcgen_session"


class ReviewedExportRequest(BaseModel):
    """Current editable cases and requirement context submitted by the browser UI."""

    test_cases: list[TestCase]
    requirements: list[Requirement]
    ai_stats: dict[str, int | str] = Field(default_factory=dict)


class RegisterRequest(BaseModel):
    """New local account request."""

    email: str = Field(min_length=3, max_length=254)
    display_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        normalized = value.strip().casefold()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", normalized):
            raise ValueError("Enter a valid email address.")
        return normalized

    @field_validator("display_name")
    @classmethod
    def validate_display_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Name cannot be blank.")
        return normalized


class LoginRequest(BaseModel):
    """Existing account sign-in request."""

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=256)
    password: str = Field(min_length=8, max_length=128)


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=20, max_length=256)


class EvaluationRunRequest(BaseModel):
    dataset: str = Field(default="phase3_v1", min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_]+$")


def _auth_database() -> Path:
    configured_path = Path(settings.auth_db_path)
    return configured_path if configured_path.is_absolute() else PROJECT_ROOT / configured_path


def _current_user(session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE)) -> dict:
    user = get_session_user(_auth_database(), session_token)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    return user


def _set_session_cookie(response: Response, token: str) -> None:
    ttl_seconds = settings.auth_session_ttl_hours * 60 * 60
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=ttl_seconds,
        httponly=True,
        secure=settings.app_env == "production",
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE,
        value=new_csrf_token(),
        max_age=ttl_seconds,
        httponly=False,
        secure=settings.app_env == "production",
        samesite="lax",
        path="/",
    )


def _clear_csrf_cookie(response: Response) -> None:
    response.delete_cookie(key=CSRF_COOKIE, path="/", secure=settings.app_env == "production", samesite="lax")


def _auth_key(request: Request, email: str) -> str:
    host = request.client.host if request.client else "unknown"
    return f"{host}:{email.strip().casefold()}"


def _send_auth_email(recipient: str, subject: str, body: str) -> None:
    if settings.email_delivery_mode != "smtp":
        return
    if not settings.smtp_host or not settings.smtp_username or not settings.smtp_password:
        raise RuntimeError("SMTP is not configured.")
    message = f"From: {settings.smtp_from}\nTo: {recipient}\nSubject: {subject}\n\n{body}"
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
        server.starttls()
        server.login(settings.smtp_username, settings.smtp_password)
        server.sendmail(settings.smtp_from, [recipient], message)

class _ProjectPayloadLimitMiddleware:
    """Reject oversized JSON bodies on project write routes before buffering fully."""

    def __init__(self, asgi_app: Any, max_bytes: int = MAX_PROJECT_PAYLOAD_BYTES) -> None:
        self.app = asgi_app
        self.max_bytes = max_bytes

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if (
            scope.get("type") == "http"
            and scope.get("path", "").startswith("/projects")
            and scope.get("method") in {"POST", "PUT"}
        ):
            headers = {key.lower(): value for key, value in scope.get("headers", [])}
            raw_length = headers.get(b"content-length")
            if raw_length is not None:
                try:
                    if int(raw_length) > self.max_bytes:
                        await self._send_413(send)
                        return
                except ValueError:
                    pass

            buffered = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                if message["type"] != "http.request":
                    continue
                chunk = message.get("body", b"")
                buffered.extend(chunk)
                if len(buffered) > self.max_bytes:
                    await self._send_413(send)
                    return
                if not message.get("more_body", False):
                    break

            body_bytes = bytes(buffered)
            sent = False

            async def replay_receive() -> dict[str, Any]:
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": body_bytes, "more_body": False}
                return await receive()

            await self.app(scope, replay_receive, send)
            return
        await self.app(scope, receive, send)

    async def _send_413(self, send: Any) -> None:
        limit_mb = self.max_bytes // (1024 * 1024)
        payload = json.dumps(
            {"detail": f"Project payload is too large. Maximum size is {limit_mb} MB."}
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(payload)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": payload})


app = FastAPI(
    title="AI-Based Test Case Generator API",
    description="Algorithm-first generation of traceable software test cases from requirements.",
    version="0.1.0",
    docs_url="/docs" if settings.app_env != "production" else None,
    redoc_url="/redoc" if settings.app_env != "production" else None,
    openapi_url="/openapi.json" if settings.app_env != "production" else None,
)
app.add_middleware(_ProjectPayloadLimitMiddleware, max_bytes=MAX_PROJECT_PAYLOAD_BYTES)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(CSRFMiddleware)
allowed_origins = [origin.strip() for origin in settings.cors_allowed_origins.split(",") if origin.strip()]
if not allowed_origins:
    allowed_origins = [
        "http://localhost:8501", "http://127.0.0.1:8501",
        "http://localhost:3000", "http://127.0.0.1:3000",
    ]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)
app.mount("/assets", StaticFiles(directory=UI_DIR), name="ui-assets")


@app.get("/", include_in_schema=False)
def frontend() -> FileResponse:
    return FileResponse(UI_DIR / "index.html", media_type="text/html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "ai_backend": settings.ai_provider}


@app.post("/auth/register", status_code=201)
def register(payload: RegisterRequest, response: Response) -> dict:
    """Create a local user account and sign it in."""
    try:
        user = create_user(_auth_database(), payload.email, payload.display_name, payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if settings.auth_require_email_verification:
        set_email_verified(_auth_database(), user["id"], False)
        user["email_verified"] = False
    verification_token = create_auth_token(
        _auth_database(), user["id"], "email_verification", settings.auth_verification_ttl_hours * 60 * 60
    )
    if settings.email_delivery_mode == "smtp":
        try:
            _send_auth_email(user["email"], "Verify your email", f"Use this verification token: {verification_token}")
        except (OSError, RuntimeError):
            logger.warning("Email verification delivery failed; token was not exposed.")
    token = create_session(_auth_database(), user["id"], settings.auth_session_ttl_hours * 60 * 60)
    _set_session_cookie(response, token)
    return user


@app.post("/auth/login")
def login(payload: LoginRequest, request: Request, response: Response) -> dict:
    """Authenticate an account and issue a secure, expiring session cookie."""
    key = _auth_key(request, payload.email)
    if rate_limit_status(_auth_database(), key, settings.auth_login_max_attempts, settings.auth_login_window_seconds):
        raise HTTPException(status_code=429, detail="Too many authentication attempts. Try again later.", headers={"Retry-After": str(settings.auth_login_window_seconds)})
    user = authenticate_user(_auth_database(), payload.email, payload.password)
    if user is None:
        record_rate_limit_failure(_auth_database(), key, settings.auth_login_window_seconds)
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    if settings.auth_require_email_verification and not user["email_verified"]:
        raise HTTPException(status_code=403, detail="Please verify your email before signing in.")
    clear_rate_limit(_auth_database(), key)
    token = create_session(_auth_database(), user["id"], settings.auth_session_ttl_hours * 60 * 60)
    _set_session_cookie(response, token)
    return user


@app.post("/auth/logout")
def logout(
    response: Response,
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE),
) -> dict[str, str]:
    """Revoke the current session and clear the browser cookie."""
    delete_session(_auth_database(), session_token)
    response.delete_cookie(
        key=SESSION_COOKIE,
        path="/",
        httponly=True,
        secure=settings.app_env == "production",
        samesite="lax",
    )
    _clear_csrf_cookie(response)
    return {"status": "signed_out"}


@app.post("/auth/forgot-password", status_code=202)
def forgot_password(payload: ForgotPasswordRequest, request: Request) -> dict[str, str]:
    """Start recovery without revealing whether the address is registered."""
    key = _auth_key(request, payload.email)
    if rate_limit_status(_auth_database(), key, settings.auth_reset_max_attempts, settings.auth_reset_window_seconds):
        return {"message": "If an account exists, reset instructions will be sent."}
    record_rate_limit_failure(_auth_database(), key, settings.auth_reset_window_seconds)
    user = get_user_by_email(_auth_database(), payload.email)
    development_token = None
    if user:
        token = create_auth_token(_auth_database(), user["id"], "password_reset", settings.auth_reset_ttl_minutes * 60)
        if settings.email_delivery_mode == "smtp":
            _send_auth_email(user["email"], "Password reset", f"Use this reset token: {token}")
        elif settings.app_env == "development":
            development_token = token
    result = {"message": "If an account exists, reset instructions will be sent."}
    if development_token:
        result["development_token"] = development_token
    return result


@app.post("/auth/reset-password")
def reset_password(payload: ResetPasswordRequest, response: Response) -> dict[str, str]:
    user_id = consume_auth_token(_auth_database(), payload.token, "password_reset")
    if user_id is None:
        raise HTTPException(status_code=400, detail="Reset token is invalid or expired.")
    set_user_password(_auth_database(), user_id, payload.password)
    revoke_user_sessions(_auth_database(), user_id)
    _clear_csrf_cookie(response)
    return {"message": "Password reset successfully."}


@app.post("/auth/verify-email")
def verify_email(payload: VerifyEmailRequest) -> dict[str, str]:
    user_id = consume_auth_token(_auth_database(), payload.token, "email_verification")
    if user_id is None:
        raise HTTPException(status_code=400, detail="Verification token is invalid or expired.")
    mark_email_verified(_auth_database(), user_id)
    return {"message": "Email verified successfully."}


@app.get("/auth/me")
def current_user(user: dict = Depends(_current_user)) -> dict:
    """Return the signed-in user's public account profile."""
    return user


@app.get("/admin/security/status")
def admin_security_status(user: dict = Depends(_current_user)) -> dict[str, str]:
    """Example backend-enforced privileged route; roles are never accepted from clients."""
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Administrator access is required.")
    return {"status": "ok"}


@app.get("/samples")
def samples() -> dict[str, list[str]]:
    if not SAMPLES_DIR.is_dir():
        return {"files": []}
    files = sorted(path.name for path in SAMPLES_DIR.iterdir() if path.is_file())
    return {"files": files}


@app.get("/samples/{filename}")
def sample_file(filename: str) -> FileResponse:
    """Serve one safe sample document for the browser frontend."""
    candidate = (SAMPLES_DIR / filename).resolve()
    if candidate.parent != SAMPLES_DIR.resolve() or candidate.suffix.casefold() not in {".txt", ".pdf"} or not candidate.is_file():
        raise HTTPException(status_code=404, detail="Sample document was not found.")
    return FileResponse(candidate, filename=candidate.name)


@app.post("/generate")
async def generate(
    file: UploadFile = File(...),
    use_ai: bool | None = Query(default=None),
    _user: dict = Depends(_current_user),
) -> dict:
    data, suffix = await _read_upload(file)
    with tempfile.TemporaryDirectory(prefix="tcgen_upload_") as temporary_dir:
        input_path = Path(temporary_dir) / f"requirements{suffix}"
        input_path.write_bytes(data)
        try:
            output = run_pipeline(input_path, use_ai=use_ai)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:
            logger.exception("Generation pipeline failed")
            raise HTTPException(status_code=500, detail="The requirements pipeline failed. Please check the document and try again.") from exc

    result = output.result
    flagged = output.flagged_requirements
    return {
        "requirements": [requirement.model_dump(mode="json") for requirement in output.requirements],
        "test_cases": [case.model_dump(mode="json") for case in result.valid_cases],
        "coverage_report": result.coverage_report.model_dump(mode="json"),
        "traceability": result.traceability_rows,
        "flagged_requirements": [requirement.model_dump(mode="json") for requirement in flagged],
        "warnings": result.warnings,
        "ai_stats": output.ai_stats,
        "removed_duplicates": result.removed_duplicates,
        "rejected_cases": result.rejected_cases,
        "extraction": output.extraction,
    }


@app.post("/extract")
async def extract_requirements(
    file: UploadFile = File(...),
    _user: dict = Depends(_current_user),
) -> dict[str, Any]:
    """Extract and parse requirements without generating test cases."""
    data, suffix = await _read_upload(file)
    with tempfile.TemporaryDirectory(prefix="tcgen_extract_") as temporary_dir:
        input_path = Path(temporary_dir) / f"requirements{suffix}"
        input_path.write_bytes(data)
        try:
            extraction = extract_document(input_path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    source = clean_text(extraction.text)
    requirements = [parse_requirement(req_id, body).model_dump(mode="json") for req_id, body in split_requirements(source)]
    warnings = list(extraction.warnings)
    if not requirements:
        warnings.append("No requirements were identified in the extracted document.")
    return {"requirements": requirements, "extraction": {**extraction.as_dict(), "warnings": list(dict.fromkeys(warnings))}}


@app.post("/export/{format}")
async def export_document(
    format: str,
    file: UploadFile = File(...),
    use_ai: bool | None = Query(default=None),
    _user: dict = Depends(_current_user),
) -> FileResponse:
    normalized_format = format.casefold()
    if normalized_format not in {"json", "csv", "xlsx"}:
        raise HTTPException(status_code=422, detail="Unsupported export format. Choose json, csv, or xlsx.")
    data, suffix = await _read_upload(file)
    export_dir = Path(tempfile.mkdtemp(prefix="tcgen_export_"))
    input_path = export_dir / f"requirements{suffix}"
    input_path.write_bytes(data)
    try:
        output = run_pipeline(input_path, use_ai=use_ai)
        result = output.result
        flagged = output.flagged_requirements
        output_path = export_dir / f"test-cases.{normalized_format}"
        if normalized_format == "json":
            export_json(result, output_path, flagged, output.ai_stats)
            media_type = "application/json"
        elif normalized_format == "csv":
            export_csv(result.valid_cases, output_path)
            media_type = "text/csv; charset=utf-8"
        else:
            export_excel(result, output_path, flagged)
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return FileResponse(
            output_path,
            media_type=media_type,
            filename=output_path.name,
            background=BackgroundTask(shutil.rmtree, export_dir, ignore_errors=True),
        )
    except ValueError as exc:
        shutil.rmtree(export_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        shutil.rmtree(export_dir, ignore_errors=True)
        raise
    except Exception as exc:
        shutil.rmtree(export_dir, ignore_errors=True)
        logger.exception("Export pipeline failed")
        raise HTTPException(status_code=500, detail="The requirements export failed. Please check the document and try again.") from exc


@app.post("/export-reviewed/{format}")
def export_reviewed(
    format: str,
    payload: ReviewedExportRequest,
    _user: dict = Depends(_current_user),
) -> FileResponse:
    """Export the current browser-edited cases using the existing export functions."""
    normalized_format = format.casefold()
    if normalized_format not in {"json", "csv", "xlsx"}:
        raise HTTPException(status_code=422, detail="Unsupported export format. Choose json, csv, or xlsx.")
    result = run_validation(payload.requirements, payload.test_cases)
    if result.rejected_cases:
        raise HTTPException(status_code=422, detail={"message": "Some edited cases failed validation.", "rejected_cases": result.rejected_cases})

    export_dir = Path(tempfile.mkdtemp(prefix="tcgen_review_export_"))
    output_path = export_dir / f"test-cases.{normalized_format}"
    flagged = [requirement for requirement in payload.requirements if requirement.needs_review]
    try:
        if normalized_format == "json":
            export_json(result, output_path, flagged, payload.ai_stats)
            media_type = "application/json"
        elif normalized_format == "csv":
            export_csv(result.valid_cases, output_path)
            media_type = "text/csv; charset=utf-8"
        else:
            export_excel(result, output_path, flagged)
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return FileResponse(
            output_path,
            media_type=media_type,
            filename=output_path.name,
            background=BackgroundTask(shutil.rmtree, export_dir, ignore_errors=True),
        )
    except Exception as exc:
        shutil.rmtree(export_dir, ignore_errors=True)
        logger.exception("Reviewed export failed")
        raise HTTPException(status_code=500, detail="Could not export the reviewed test cases.") from exc


@app.post("/projects", status_code=201)
def create_project_endpoint(
    payload: ProjectCreateRequest,
    user: dict = Depends(_current_user),
) -> dict[str, Any]:
    """Save a generated and optionally edited test case project for the current user."""
    return create_project(_auth_database(), int(user["id"]), payload)


@app.get("/projects")
def list_projects_endpoint(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    sort_by: Literal["updated_at", "created_at", "title"] = Query(default="updated_at"),
    order: Literal["asc", "desc"] = Query(default="desc"),
    search: str | None = Query(default=None, max_length=200),
    user: dict = Depends(_current_user),
) -> dict[str, Any]:
    """List saved projects belonging only to the authenticated user."""
    return list_projects(
        _auth_database(),
        int(user["id"]),
        limit=limit,
        offset=offset,
        sort_by=sort_by,
        order=order,
        search=search,
    )


@app.get("/evaluation/datasets")
def evaluation_datasets(_user: dict = Depends(_current_user)) -> dict[str, Any]:
    return {"datasets": list_datasets()}


@app.get("/projects/summary")
def projects_summary(user: dict = Depends(_current_user)) -> dict[str, int]:
    return project_statistics(_auth_database(), int(user["id"]))


@app.get("/evaluation/summary")
def evaluation_summary(user: dict = Depends(_current_user)) -> dict[str, Any]:
    return get_summary(str(_auth_database()), int(user["id"]))


@app.get("/evaluation/results")
def evaluation_results(
    limit: int = Query(default=20, ge=1, le=100),
    user: dict = Depends(_current_user),
) -> dict[str, Any]:
    return {"results": get_results(str(_auth_database()), int(user["id"]), limit)}


@app.post("/evaluation/run")
def evaluation_run(payload: EvaluationRunRequest, user: dict = Depends(_current_user)) -> dict[str, Any]:
    try:
        return run_dataset(str(_auth_database()), int(user["id"]), payload.dataset)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/projects/{project_id}")
def get_project_endpoint(
    project_id: int,
    user: dict = Depends(_current_user),
) -> dict[str, Any]:
    """Return one saved project belonging to the authenticated user."""
    project = get_project(_auth_database(), int(user["id"]), project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project was not found.")
    return project


@app.put("/projects/{project_id}")
def update_project_endpoint(
    project_id: int,
    payload: ProjectUpdateRequest,
    user: dict = Depends(_current_user),
) -> dict[str, Any]:
    """Update an existing saved project belonging to the authenticated user."""
    project = update_project(_auth_database(), int(user["id"]), project_id, payload)
    if project is None:
        raise HTTPException(status_code=404, detail="Project was not found.")
    return project


@app.delete("/projects/{project_id}")
def delete_project_endpoint(
    project_id: int,
    user: dict = Depends(_current_user),
) -> dict[str, Any]:
    """Delete an existing saved project belonging to the authenticated user."""
    deleted = delete_project(_auth_database(), int(user["id"]), project_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Project was not found.")
    return {"status": "deleted", "id": project_id}


async def _read_upload(upload: UploadFile) -> tuple[bytes, str]:
    suffix = Path(upload.filename or "").suffix.casefold()
    if suffix not in {".txt", ".pdf"}:
        raise HTTPException(status_code=415, detail="Unsupported file type. Upload a .txt or .pdf file.")
    data = await upload.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File is too large. Maximum upload size is 10 MB.")
    if not data.strip():
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if suffix == ".pdf" and not data.lstrip().startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="The uploaded file is not a valid PDF document.")
    if suffix == ".txt":
        if b"\x00" in data:
            raise HTTPException(status_code=400, detail="The text document contains invalid binary data.")
        try:
            data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="The text document is not valid UTF-8.") from exc
    return data, suffix
