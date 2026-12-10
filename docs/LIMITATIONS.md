# Project limitations

This project generates a reviewable starting point for software testing. It does
not replace a tester, a product owner, or a requirements review.

## Current limitations

- **PDF text extraction and OCR:** Text is extracted page-by-page with `pdfplumber`.
  Pages containing images or no text use optional local Tesseract OCR through
  PyMuPDF and `pytesseract`; mixed PDFs OCR only pages that need it. Install the
  Tesseract executable and set `TESSERACT_CMD` when it is not on `PATH`. Complex
  layouts, tables, columns, handwriting, low-resolution scans, and unusual headers
  can still produce imperfect reading order or OCR warnings.
- **Requirement segmentation:** IDs and bullets are detected with patterns.
  Documents with inconsistent numbering, unmarked requirements mixed with
  headings, or requirements split across pages can need manual cleanup.
- **Constraint interpretation:** Rules cover common numeric ranges, string
  lengths, required fields, formats, enums, and attempt counts. Natural language
  can be ambiguous, contradictory, or domain-specific. The parser must not be
  treated as a formal specification engine.
- **Expected behavior:** The generator can derive outcomes from explicit
  constraints. It cannot know unmentioned messages, retry schedules, account
  states, integrations, or business rules. Those details need acceptance
  criteria from the project team.
- **Coverage meaning:** Coverage reports requirement-to-test links and counts.
  A high percentage does not prove that the generated cases are complete,
  executable, or sufficient for release.
- **Generated test data:** Faker and fixed examples are synthetic. They do not
  represent production data, and card/payment values are not real transactions.
- **Semantic deduplication:** Sentence-transformer deduplication is best-effort.
  If its model is unavailable offline, the project falls back to exact duplicate
  removal. Similarity scores are not a correctness guarantee.
- **Accuracy evaluation:** Phase 3 scores are bounded by the size, domain mix, and
  manual completeness of `phase3_v1`. Matching uses a deterministic lexical intent
  heuristic and should not be interpreted as production accuracy or a substitute
  for independent test review.
- **Optional AI:** AI output can be incomplete or incorrect even when it passes
  schema validation. It should be reviewed, and enabling a hosted backend sends
  requirement text to that provider.
- **Accounts:** The app has local registration and login with salted PBKDF2
  password hashes, expiring HTTP-only session cookies, login throttling,
  single-use recovery tokens, optional email verification, CSRF protection,
  security headers, and explicit CORS origins. Development recovery tokens are
  returned only in development; production requires SMTP configuration. This
  remains a local SQLite deployment rather than a managed identity service.
- **Workspace storage and project persistence:** Generated results and edits
  can be saved per user in the local SQLite `projects` table (with
  `ON DELETE CASCADE` tied to `users.id`), and reopened across sessions or
  server restarts. Projects are strictly isolated to the owning user account;
  team sharing, collaborative multi-user editing, version history/diffing, and
  cloud-synced storage are not yet included. SQLite stores accounts, sessions,
  and projects on this machine; multiple server machines do not share the
  database or session state.
- **Uploads and project payloads:** The API limits individual uploaded documents
  to 10 MB and PDFs to 100 pages (processed in temporary files). It validates PDF
  signatures, UTF-8 text, encryption, and meaningful extracted content. Project
  persistence JSON remains limited to 5 MB (up to 2,000 requirements and 10,000
  test cases per project).

## Recommended review before execution

Check each requirement's parsed text, input fields, and constraints. Confirm
every boundary value and expected result against the approved specification.
Resolve items marked for review, then run the cases in the target application
and record actual outcomes separately.
