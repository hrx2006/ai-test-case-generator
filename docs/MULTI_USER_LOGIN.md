# Local multi-user login

The application supports separate local accounts. Each person creates an account
from the sign-in screen with their name, email address, and a password of at least
8 characters. Registration signs the user in immediately. Later visits use the
same email and password; **there is no default account or shared password**.

The API stores accounts and sessions in the SQLite file configured by
`AUTH_DB_PATH` (default: `data/tcgen_auth.sqlite3`). Passwords are stored as
PBKDF2-HMAC-SHA256 hashes with unique random salts. The browser receives an
opaque, expiring, HttpOnly session cookie; the database stores only its digest.
The default session lifetime is 12 hours and can be changed with
`AUTH_SESSION_TTL_HOURS` (1–720 hours). Sign out revokes the current session.

To use it, start the API and open its local address (for example,
`http://127.0.0.1:8502`). Choose **Create an account** the first time; choose
**Sign in** on later visits. You can also use the API routes `/auth/register`,
`/auth/login`, `/auth/me`, and `/auth/logout`.

This provides multiple individually authenticated users on one local instance. Phase 4 adds server-side login throttling, password-reset and email-verification tokens, CSRF protection, security headers, and explicit CORS origins.
Each user's saved projects are isolated by `user_id` in the local SQLite
database (`projects` table with foreign-key cascading deletion). It does not
provide shared team project history or a managed production identity service.
Email verification is optional by default for backward compatibility; configure
SMTP before enabling it. Keep the SQLite
database on persistent storage if account and project continuity matters. For an
internet-facing deployment, configure HTTPS (`APP_ENV=production` enables Secure
cookies) and add rate limiting, account recovery, backups, and a managed
database.
