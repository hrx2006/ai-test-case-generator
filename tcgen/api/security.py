"""Small, framework-level security middleware for browser sessions."""

from __future__ import annotations

import hmac
import secrets
from collections.abc import Callable

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

CSRF_COOKIE = "tcgen_csrf"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}
BOOTSTRAP_PATHS = {
    "/auth/login", "/auth/register", "/auth/forgot-password",
    "/auth/reset-password", "/auth/verify-email",
}


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


class CSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable):
        if request.method not in SAFE_METHODS and request.url.path not in BOOTSTRAP_PATHS:
            origin = request.headers.get("origin") or request.headers.get("referer")
            if origin and request.cookies.get("tcgen_session"):
                cookie_token = request.cookies.get(CSRF_COOKIE, "")
                header_token = request.headers.get(CSRF_HEADER, "")
                if not cookie_token or not header_token or not hmac.compare_digest(cookie_token, header_token):
                    return JSONResponse({"detail": "CSRF validation failed."}, status_code=403)
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
        )
        return response
