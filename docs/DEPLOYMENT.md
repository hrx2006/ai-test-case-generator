# Production deployment

## Recommended architecture

Deploy the existing FastAPI service as one Render web service with one persistent disk. FastAPI serves the Vanilla frontend from `/assets`, so the browser and API remain same-origin. The SQLite database lives at `/var/data/tcgen_auth.sqlite3` on the mounted disk. Uploaded documents are processed in temporary directories and are not retained, so no upload volume is required.

SQLite, the session store, and the SQLite-backed login limiter are single-instance resources. Do not scale this service horizontally without moving sessions, rate limits, and project storage to shared services.

## Render setup

1. Push this repository to a private Git provider repository.
2. In Render, choose **New > Blueprint** and select the repository. Render reads [`render.yaml`](../render.yaml).
3. Attach the persistent disk defined in the blueprint. Do not remove or recreate it during a normal deploy.
4. Set `CORS_ALLOWED_ORIGINS` to the exact HTTPS origin serving this application. Do not use `*` with credentials.
5. Set SMTP secrets in the Render dashboard. Do not commit them or place them in `render.yaml`.
6. Keep `AI_BACKEND=off` and `AI_ENABLED=false` unless a provider is deliberately configured.
7. Deploy and verify `https://<service-host>/health` returns a healthy JSON response.

Start command:

```text
uvicorn tcgen.api.main:app --host 0.0.0.0 --port $PORT --proxy-headers
```

Render builds the Docker image from `Dockerfile`. The container start command is:

```text
uvicorn tcgen.api.main:app --host 0.0.0.0 --port $PORT --proxy-headers
```

Production settings require explicit CORS origins and SMTP configuration. The app fails during settings validation if those values are missing. API documentation is disabled in production.

## Environment variables

Required in production:

- `APP_ENV=production`
- `AUTH_DB_PATH=/var/data/tcgen_auth.sqlite3`
- `CORS_ALLOWED_ORIGINS=https://your-service.example`
- `EMAIL_DELIVERY_MODE=smtp`
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`

Optional:

- `AUTH_REQUIRE_EMAIL_VERIFICATION=true` is enabled by the Render blueprint. Verify SMTP delivery before inviting employees; new accounts must confirm their email before signing in.
- `TESSERACT_CMD=/usr/bin/tesseract` is configured by the Render blueprint.
- AI provider variables only when AI enhancement is intentionally enabled.

No API key, password, token, or production secret belongs in `.env.example`, `render.yaml`, or source control.

## Database backup and restore

Back up the SQLite file from the persistent disk while the service is stopped or using SQLite's online backup mechanism. With SQLite installed:

```bash
sqlite3 /var/data/tcgen_auth.sqlite3 ".backup '/var/data/backups/tcgen_auth-YYYYMMDD-HHMMSS.sqlite3'"
```

Restore only after taking a copy of the current file and stopping the service:

```bash
cp /var/data/backups/tcgen_auth-YYYYMMDD-HHMMSS.sqlite3 /var/data/tcgen_auth.sqlite3
```

Initialization creates missing tables and adds backward-compatible columns without deleting existing users, projects, or evaluation history. Test restoration on a copy before using it for an incident.

## OCR and uploads

The Docker image installs Tesseract at `/usr/bin/tesseract`; PyMuPDF, Pillow, and pytesseract are installed from `requirements.txt`. If OCR cannot start, text-based PDF extraction continues and scanned pages produce an extraction warning. The service accepts TXT/PDF uploads up to 10 MB and PDFs up to 100 pages.

On Windows, install the Tesseract OCR installer from the [UB Mannheim Tesseract builds](https://github.com/UB-Mannheim/tesseract/wiki). The default installation path is usually `C:\Program Files\Tesseract-OCR\tesseract.exe`. In PowerShell, configure the user-level environment variable and verify it with:

```powershell
$tesseract = 'C:\Program Files\Tesseract-OCR\tesseract.exe'
[Environment]::SetEnvironmentVariable('TESSERACT_CMD', $tesseract, 'User')
$env:TESSERACT_CMD = $tesseract
& $env:TESSERACT_CMD --version
python -m pytest tests/test_document_processing.py -m real_ocr -v
```

If Tesseract is installed elsewhere, replace the path. Restart the API after changing environment variables. The real OCR test generates an image-only two-page PDF, runs local Tesseract, verifies extracted page order and requirement identifiers, and runs the normal generation pipeline.

## Pre-deployment verification

```powershell
python -m pytest -v
python -m compileall -q app tcgen tests
node --check tcgen/ui/web/app.js
git diff --check
```

Before enabling traffic, verify the health endpoint, registration/login/logout, a test project save/reopen after restart, project search, evaluation, CSRF behavior, and cross-user isolation using disposable test accounts. No live deployment has been performed by this repository change.
