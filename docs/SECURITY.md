# Authentication and security

Accounts use PBKDF2-HMAC-SHA256 password hashes and opaque, expiring session cookies. Session and recovery tokens are stored only as SHA-256 digests. Logout and password reset revoke sessions.

Phase 4 adds login and recovery throttling, single-use expiring password-reset and email-verification tokens, optional email-verification enforcement, server-controlled role metadata, CSRF double-submit protection for browser state changes, restrictive security headers, and an explicit CORS allowlist.

Development mode does not send mail. Password recovery returns a development-only token in the API response so local testing is possible; production never returns it. Production deployments must set `EMAIL_DELIVERY_MODE=smtp`, SMTP credentials, HTTPS, and an explicit `CORS_ALLOWED_ORIGINS` list.

The Render blueprint enables `AUTH_REQUIRE_EMAIL_VERIFICATION=true`. Verify SMTP delivery before inviting employees; existing accounts migrate with `email_verified=1` for backward compatibility.

The session token remains HttpOnly and is never placed in browser storage or API responses. The JavaScript-readable cookie is only the CSRF token.

Recovery endpoints are `POST /auth/forgot-password`, `POST /auth/reset-password`, and `POST /auth/verify-email`. Forgot-password responses are intentionally identical for known and unknown addresses.
