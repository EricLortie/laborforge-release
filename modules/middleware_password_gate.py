"""
Password Gate Middleware

Middleware that enforces password protection before other middleware.
Intercepts requests and checks if password protection is enabled.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Optional

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.types import ASGIApp

from modules.database import SessionLocal
from modules.models import SitePasswordProtection, Ecosystem, User
from modules.services.password_gate_service import PasswordGateService

logger = logging.getLogger(__name__)


class PasswordGateMiddleware(BaseHTTPMiddleware):
    """
    Middleware that enforces password protection.

    This middleware runs early in the request lifecycle to check if:
    1. Site-wide protection is enabled and requires a password
    2. Ecosystem-specific protection is enabled

    If protection is required and the request doesn't have a valid unlock token,
    a 401 response is returned with information about the protection.
    """

    # Paths that are always allowed (no password required)
    ALWAYS_ALLOWED = [
        "/health",
        "/ready",
        "/docs",
        "/openapi.json",
        "/redoc",
        "/api/auth/login",
        "/api/auth/login-cookie",
        "/api/auth/refresh",
        "/api/password-gate/",
        "/static/",
        "/_next/",
        "/favicon.ico",
        "/api/public/",  # Public discovery surfaces (status, activity, feed, stats, …)
        "/.well-known/",  # OAuth/federation discovery
        "/metrics",  # Prometheus metrics
    ]

    # Regex patterns for paths that need ecosystem extraction
    ECOSYSTEM_PATH_PATTERNS = [
        r"^/ecosystem/([^/]+)",  # /ecosystem/{slug}/...
        r"^/api/ecosystems/(\d+)",  # /api/ecosystems/{id}/...
    ]

    def __init__(self, app: ASGIApp):
        super().__init__(app)
        self._compiled_patterns = [re.compile(p) for p in self.ECOSYSTEM_PATH_PATTERNS]

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint):
        """Process request and check password protection."""
        path = request.url.path

        # Skip always-allowed paths
        if self._is_always_allowed(path):
            return await call_next(request)

        # Check if password protection is globally disabled via env var
        if os.getenv("DISABLE_PASSWORD_GATE", "").lower() == "true":
            return await call_next(request)

        db = SessionLocal()
        try:
            # Check site-wide protection
            site_config = db.query(SitePasswordProtection).first()
            if site_config and site_config.enabled:
                # Get user if authenticated (from auth middleware)
                user = self._get_current_user(request, db)

                # Check bypass rules
                service = PasswordGateService(db)
                if not service.should_bypass_site_protection(user, path):
                    # Check for unlock token
                    site_token = request.cookies.get(PasswordGateService.COOKIE_NAME_SITE)
                    if not service.check_site_unlock(site_token):
                        return self._password_required_response(
                            scope="site",
                            message=site_config.message,
                            expected_launch_date=site_config.expected_launch_date.isoformat() if site_config.expected_launch_date else None,
                        )

            # Check ecosystem protection
            ecosystem = self._extract_ecosystem(request, db)
            if ecosystem:
                service = PasswordGateService(db)
                if service.is_ecosystem_protected(ecosystem):
                    user = self._get_current_user(request, db)

                    if not service.should_bypass_ecosystem_protection(ecosystem, user):
                        # Check for unlock token
                        eco_token = request.cookies.get(
                            f"{PasswordGateService.COOKIE_NAME_ECOSYSTEM}_{ecosystem.id}"
                        )
                        if not service.check_ecosystem_unlock(ecosystem.id, eco_token):
                            settings = service.get_ecosystem_protection_settings(ecosystem)
                            return self._password_required_response(
                                scope="ecosystem",
                                message=settings.get("message"),
                                ecosystem_id=ecosystem.id,
                                ecosystem_name=ecosystem.name,
                            )

            return await call_next(request)

        except Exception as e:
            logger.error(f"Password gate middleware error: {e}", exc_info=True)
            # Rollback the session explicitly before letting the request
            # through. Without this, a Python exception raised inside the
            # gate's DB-using code (most famously the NameError from
            # modules/api/public/catalogs.py referencing Summary /
            # SocialRoom without importing them) leaves the SQLAlchemy
            # session in "transaction is aborted" state. The session
            # object gets closed in finally, but any SHARED session the
            # request subsequently touches — or connection pool entries
            # in dirty state — can keep surfacing
            # `psycopg2.InFailedSqlTransaction: current transaction is
            # aborted` on downstream queries. That was the root of the
            # 876-error cascade in the pre-reset audit.
            try:
                db.rollback()
            except Exception:
                pass  # Rollback on its own should never fail; be defensive.
            # On error, let the request through to avoid blocking the entire site
            return await call_next(request)

        finally:
            db.close()

    def _is_always_allowed(self, path: str) -> bool:
        """Check if a path is always allowed without password."""
        for allowed in self.ALWAYS_ALLOWED:
            if path.startswith(allowed):
                return True
        return False

    def _extract_ecosystem(self, request: Request, db) -> Optional[Ecosystem]:
        """Extract ecosystem from request path or header."""
        path = request.url.path

        # Try to extract from path patterns
        for pattern in self._compiled_patterns:
            match = pattern.match(path)
            if match:
                identifier = match.group(1)
                # Check if it's a numeric ID or slug
                if identifier.isdigit():
                    return db.query(Ecosystem).filter(
                        Ecosystem.id == int(identifier),
                        Ecosystem.is_active == True,
                    ).first()
                else:
                    return db.query(Ecosystem).filter(
                        Ecosystem.slug == identifier,
                        Ecosystem.is_active == True,
                    ).first()

        # Try to get from header
        ecosystem_id = request.headers.get("X-Ecosystem-ID")
        if ecosystem_id and ecosystem_id.isdigit():
            return db.query(Ecosystem).filter(
                Ecosystem.id == int(ecosystem_id),
                Ecosystem.is_active == True,
            ).first()

        return None

    def _get_current_user(self, request: Request, db) -> Optional[User]:
        """
        Try to get the current user from the request.

        This looks for the user ID in request state (set by auth middleware)
        or from the Authorization header.
        """
        # Check if user was already set by auth middleware
        if hasattr(request.state, "user") and request.state.user:
            return request.state.user

        # Try to get user ID from state
        user_id = getattr(request.state, "user_id", None)
        if user_id:
            return db.query(User).filter(User.id == user_id).first()

        # Try to decode JWT from Authorization header (lightweight check)
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            try:
                import jwt
                token = auth_header[7:]
                # Just decode without full verification for efficiency
                # The actual auth middleware will do full verification
                payload = jwt.decode(token, options={"verify_signature": False})
                user_id = payload.get("sub")
                if user_id:
                    return db.query(User).filter(User.id == int(user_id)).first()
            except Exception:
                pass

        return None

    def _password_required_response(
        self,
        scope: str,
        message: Optional[str] = None,
        expected_launch_date: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        ecosystem_name: Optional[str] = None,
    ) -> JSONResponse:
        """Return a 401 response indicating password is required."""
        content = {
            "detail": "password_required",
            "scope": scope,
            "message": message or "This content is password protected.",
        }

        if expected_launch_date:
            content["expected_launch_date"] = expected_launch_date

        if ecosystem_id:
            content["ecosystem_id"] = ecosystem_id
            content["ecosystem_name"] = ecosystem_name

        return JSONResponse(
            status_code=401,
            content=content,
            headers={
                "X-Password-Required": scope,
                "WWW-Authenticate": f'PasswordGate scope="{scope}"',
            },
        )
