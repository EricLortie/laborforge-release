"""
CSRF (Cross-Site Request Forgery) Protection

Implements double-submit cookie pattern:
- CSRF token stored in session and sent as cookie
- Token must be included in request header for state-changing operations
- Automatic token refresh
"""

import os
import secrets
import hmac
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Request, HTTPException
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response
from starlette.types import ASGIApp

from modules.log_handlers_utils import StructuredLogger

logger = StructuredLogger("csrf")


# CSRF configuration
CSRF_TOKEN_LENGTH = 32
CSRF_HEADER_NAME = os.getenv("CSRF_HEADER_NAME", "X-CSRF-Token")
CSRF_COOKIE_NAME = os.getenv("CSRF_COOKIE_NAME", "csrf_token")
CSRF_COOKIE_MAX_AGE = int(os.getenv("CSRF_COOKIE_MAX_AGE", "3600"))  # 1 hour
CSRF_EXEMPT_PATHS = {
    "/health",
    "/api/auth/login",
    "/api/auth/login-cookie",
    "/api/auth/register",
    "/api/auth/refresh",
    "/api/auth/refresh-cookie",
    "/api/auth/forgot-password",
    "/api/public/",  # Public endpoints
    "/api/sso/",  # SSO callbacks
    "/api/oauth/",  # OAuth callbacks
    "/docs",
    "/redoc",
    "/openapi.json",
}
CSRF_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


def generate_csrf_token() -> str:
    """Generate a new CSRF token."""
    return secrets.token_urlsafe(CSRF_TOKEN_LENGTH)


def _is_path_exempt(path: str) -> bool:
    """Check if path is exempt from CSRF protection."""
    for exempt in CSRF_EXEMPT_PATHS:
        if path.startswith(exempt):
            return True
    return False


class CSRFProtectionMiddleware(BaseHTTPMiddleware):
    """
    Middleware for CSRF protection using double-submit cookie pattern.

    For state-changing requests (POST, PUT, DELETE, PATCH):
    1. Checks for CSRF token in header (X-CSRF-Token)
    2. Validates against token in cookie (csrf_token)
    3. Rejects request if tokens don't match
    """

    def __init__(self, app: ASGIApp, enabled: bool = True):
        super().__init__(app)
        self.enabled = enabled
        environment = (os.getenv("ENVIRONMENT") or "development").strip().lower()
        self.is_production = environment not in ("development", "dev", "local")

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Skip if disabled
        if not self.enabled:
            return await call_next(request)

        # Skip safe methods
        if request.method in CSRF_SAFE_METHODS:
            response = await call_next(request)
            return self._ensure_csrf_cookie(request, response)

        # Skip exempt paths
        if _is_path_exempt(request.url.path):
            return await call_next(request)

        # Skip if no auth cookie (not logged in)
        if "auth" not in request.cookies:
            return await call_next(request)

        # Validate CSRF token
        header_token = request.headers.get(CSRF_HEADER_NAME)
        cookie_token = request.cookies.get(CSRF_COOKIE_NAME)

        if not header_token or not cookie_token:
            logger.warning(
                "csrf.missing_token",
                {
                    "path": request.url.path,
                    "method": request.method,
                    "has_header": bool(header_token),
                    "has_cookie": bool(cookie_token),
                },
            )
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "CSRF token missing",
                    "code": "csrf_missing",
                    "message": "CSRF token is required for this request",
                },
            )

        # Compare tokens using timing-safe comparison
        if not hmac.compare_digest(header_token, cookie_token):
            logger.warning(
                "csrf.token_mismatch",
                {
                    "path": request.url.path,
                    "method": request.method,
                },
            )
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "CSRF token invalid",
                    "code": "csrf_invalid",
                    "message": "CSRF token validation failed",
                },
            )

        response = await call_next(request)
        return response

    def _ensure_csrf_cookie(self, request: Request, response: Response) -> Response:
        """Ensure CSRF cookie is set on safe requests."""
        # Only set if authenticated (has auth cookie)
        if "auth" in request.cookies and CSRF_COOKIE_NAME not in request.cookies:
            token = generate_csrf_token()
            response.set_cookie(
                key=CSRF_COOKIE_NAME,
                value=token,
                max_age=CSRF_COOKIE_MAX_AGE,
                httponly=False,  # Must be readable by JavaScript
                secure=self.is_production,
                samesite="strict",
                path="/",
            )
        return response


def get_csrf_token(request: Request) -> Optional[str]:
    """Get current CSRF token from request cookies."""
    return request.cookies.get(CSRF_COOKIE_NAME)


def set_csrf_token_cookie(response: Response, is_production: bool = False) -> str:
    """Set a new CSRF token cookie and return the token value."""
    token = generate_csrf_token()
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=token,
        max_age=CSRF_COOKIE_MAX_AGE,
        httponly=False,
        secure=is_production,
        samesite="strict",
        path="/",
    )
    return token


def clear_csrf_token_cookie(response: Response) -> None:
    """Clear CSRF token cookie on logout."""
    response.delete_cookie(key=CSRF_COOKIE_NAME, path="/")
