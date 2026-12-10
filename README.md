# AI-Based Test Case Generator

An algorithm-first tool that turns TXT and text-based PDF requirements into
structured, traceable test cases. Rule-based generation works without an LLM;
optional AI providers can suggest additional scenarios.

## Features

- TXT/PDF ingestion, text cleanup, and requirement segmentation.
- Rule-based parsing for actors, actions, input fields, conditions, and common
  constraints. Vague requirements are flagged for review instead of guessed.
- Boundary Value Analysis, Equivalence Partitioning, decision tables, and
  reusable positive/negative/edge templates.
- Pydantic validation, exact and optional semantic deduplication, traceability,
  and requirement coverage reporting.
- Optional Gemini, Ollama, or OpenAI-compatible AI enhancement; AI can be off.
- Responsive browser review UI, local account login, per-user saved projects,
  and Excel/CSV/JSON export.

## Requirements

- Python 3.11 or newer.
- The English spaCy model is optional; a blank English tokenizer is used when it
  is unavailable.
- Scanned/image-only PDFs are supported through optional local Tesseract OCR.
  Without Tesseract, extraction continues with a warning and text-only pages.

## Install and run

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt

# Optional linguistic model
python -m spacy download en_core_web_sm

# Start the API and web UI
uvicorn tcgen.api.main:app --reload --host 127.0.0.1 --port 8502
```

Open <http://127.0.0.1:8502>. Create an account on first use; there is no default
login. API docs are at <http://127.0.0.1:8502/docs>.

## AI configuration

Copy `.env.example` to `.env` and configure one backend. The default is
`AI_BACKEND=off`, which keeps the application fully usable without AI. For
hosted providers, add the relevant API key to `.env`; never commit `.env` or
paste secrets into source code. Ollama requires the local service and selected
model to be running.

## Test

```powershell
python -m pytest -v
python -m compileall -q app tcgen tests
node --check tcgen/ui/web/app.js
git diff --check
```

The test suite covers models, parsing, generation, validation, AI fallback,
exports, API behavior, and authentication. Tests use mocked AI responses.

## Samples and command-line tools

Sample requirements are in `data/samples/`, with reference JSON outputs in
`data/samples/expected/`.

```powershell
python -m tcgen.parsing.cli data/samples/sample_login.txt
python -m tcgen.generation.cli data/samples/sample_login.txt
python -m tcgen.validation.cli data/samples/sample_login.txt
python -m tcgen.export.cli data/samples/sample_login.txt --out output/
```

## API summary

- `GET /health` - service and AI backend status.
- `POST /auth/register`, `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`
  - local account and session management.
- `POST /auth/forgot-password`, `POST /auth/reset-password`,
  `POST /auth/verify-email`, `GET /admin/security/status` - recovery,
  verification, and server-enforced administrator access.
- `POST /generate` - authenticated TXT/PDF generation.
- `POST /extract` - authenticated document extraction and requirement preview without generation.
- `GET /evaluation/summary`, `GET /evaluation/datasets`, `GET /evaluation/results`,
  `POST /evaluation/run` - authenticated evaluation dashboard data and reproducible
  runs against the manually verified Phase 3 dataset.
- `POST /export/{json|csv|xlsx}` - authenticated downloadable export.
- `POST /export-reviewed/{json|csv|xlsx}` - authenticated export of reviewed/edited test cases.
- `POST /projects`, `GET /projects`, `GET /projects/{project_id}`,
  `PUT /projects/{project_id}`, `DELETE /projects/{project_id}` - authenticated
  per-user project persistence (save, list with pagination/sorting/search, reopen,
  update title or edited test cases, and delete).
- `GET /projects/summary` - authenticated aggregate counts for the dashboard.
- `GET /samples`, `GET /samples/{filename}` - built-in sample documents.

Generation, export, and project endpoints require a signed-in session. The server
limits document uploads to 10 MB and project JSON payloads to 5 MB. For full API
schemas and interactive docs, use `/docs` or `/redoc`.

## Project persistence and multi-user behavior

Multiple people can sign in concurrently when they can reach the same server.
Passwords are stored as salted PBKDF2 hashes; session cookies are HttpOnly and
expire (12 hours by default). SQLite (`AUTH_DB_PATH`, default
`data/tcgen_auth.sqlite3`) stores `users`, `sessions`, and per-user `projects`
with foreign-key cascading deletion (`ON DELETE CASCADE`) and ownership checks
derived strictly from the authenticated session.

In the browser UI:
- After generating test cases and making any manual edits, click **Save project**
  to store requirements, edited test cases, flagged requirements, AI stats,
  coverage, traceability, and warnings.
- Open **Saved projects** from the navigation menu to view saved projects,
  reopen a project to continue editing or exporting, save updates in place with
  **Save changes**, rename projects, or delete projects after confirmation.

The default `127.0.0.1` address is local-only. Network demos require a trusted
network binding and firewall configuration; public deployment needs HTTPS,
configured SMTP, explicit CORS origins, backups, and a production security
review. Rate limiting is local SQLite state and is not a distributed limiter.

## Document processing and OCR

TXT files are read as UTF-8 with BOM support. PDFs are read page-by-page with
`pdfplumber`; page boundaries, numbered requirements, bullets, table text, and
common repeated headers/footers are preserved for the existing requirement parser.
Pages that contain images or produce no text are selectively sent to local OCR.
Text-bearing pages are not OCRed unnecessarily, and mixed PDFs retain page order.

Install Python dependencies with `python -m pip install -r requirements.txt`.
OCR additionally requires a local Tesseract executable. On Windows, install
Tesseract from the UB Mannheim builds or another trusted package source, then set
`TESSERACT_CMD` to its executable path when it is not on `PATH`. OCR is local and
does not require a paid API; unavailable OCR produces an extraction warning.
For exact Windows setup and the real OCR verification command, see
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

Uploads are limited to 10 MB and PDFs to 100 pages. The API validates PDF
signatures, UTF-8 text, PDF readability, encryption, page count, and meaningful
extracted content. Use `/extract` to review requirement IDs and source text before
generating cases; generation responses include page counts, OCR pages, and warnings.

## AI accuracy evaluation

The Evaluation workspace runs the deterministic generator against the manually
verified `phase3_v1` dataset and reports precision, recall, F1-score, requirement
coverage, duplicate rate, and positive/negative/boundary/edge category coverage.
The matching method uses requirement IDs, deterministic token overlap, category,
and outcome polarity; it is intentionally explainable and does not claim that a
fixture score represents production performance. Evaluation history is stored in
the separate per-user `evaluation_runs` table and never changes saved projects.
See [the evaluation methodology](docs/EVALUATION.md) for dataset composition and
metric definitions.

## Project report and limitations

See [the full project report](docs/AI_Test_Case_Generator_Project_Report.docx),
[multi-user login notes](docs/MULTI_USER_LOGIN.md), and
[current limitations](docs/LIMITATIONS.md). Production hosting, persistent
storage, Render configuration, backup/restore, and deployment verification are
documented in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Troubleshooting and final verification

- If scanned PDF pages report unavailable OCR, install Tesseract and set
  `TESSERACT_CMD`, then restart the API.
- If recovery or verification mail is not delivered, configure the SMTP values
  in `.env`. Development mode may return a password-reset token for local
  testing; production never returns tokens in API responses.
- If a browser request receives a CSRF error, reload the application so the
  CSRF cookie can be issued and use the same origin configured in
  `CORS_ALLOWED_ORIGINS`.
- Run the commands in the Test section from the project root after changes.
# Authentication and security (Phase 4)

Authentication uses PBKDF2 password hashes, opaque HttpOnly sessions, login throttling, single-use password-reset and email-verification tokens, CSRF protection, security headers, and explicit CORS origins. See [docs/SECURITY.md](docs/SECURITY.md) and `.env.example` for SMTP, verification, and deployment settings. Development recovery tokens are available only when `APP_ENV=development`; never use that mode for a public deployment.
