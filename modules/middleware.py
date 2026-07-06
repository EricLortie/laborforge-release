"""
FastAPI Middleware for Enhanced Error Handling and Logging

This module provides middleware components for:
- Request/response logging
- Error handling and categorization
- Performance tracking
- Request ID generation
- CORS handling with logging
"""

import time
import uuid
import os
import threading
from typing import Callable, Dict, Any, Optional, Tuple, Mapping
from fastapi import Request, Response, HTTPException
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.types import ASGIApp

from modules.log_handlers_utils import StructuredLogger, PerformanceMetrics, ErrorCategory
from modules.log_handlers.tracing import create_trace, create_span, inject_trace_context
from modules.database import SessionLocal
from modules.models import Ecosystem
from modules.security.content_security_policy import (
    development_api_content_security_policy,
    production_api_content_security_policy,
)

SAFE_REQUEST_HEADER_KEYS = {
    "host",
    "origin",
    "referer",
    "content-type",
    "content-length",
    "user-agent",
    "x-ecosystem-id",
    "x-request-id",
}

SAFE_RESPONSE_HEADER_KEYS = {
    "content-type",
    "content-length",
    "cache-control",
    "x-request-id",
    "x-trace-id",
    "x-span-id",
}


def _safe_headers(
    headers: Mapping[str, str],
    *,
    allow_keys: set[str],
) -> Dict[str, str]:
    """Allowlist header logging to avoid secret leakage."""
    safe: Dict[str, str] = {}
    for key, value in headers.items():
        lowered = key.lower()
        if lowered in allow_keys:
            # Keep header values bounded to avoid giant log payloads.
            safe[lowered] = str(value)[:256]
    return safe


def _safe_query_params(query_params: Mapping[str, str]) -> Dict[str, str]:
    """
    Log query parameter keys and value lengths only.
    Never log raw query values (PII/tokens commonly appear here).
    """
    safe: Dict[str, str] = {}
    for key, value in query_params.items():
        safe[str(key)] = f"<redacted len={len(str(value))}>"
    return safe


def _resolve_actor_user_id(request: Request) -> Optional[str]:
    """
    The authenticated actor id for request/traffic logging.

    Sourced from the *validated* principal that the auth dependency stamps onto
    ``request.state`` (``modules/api/auth.py:current_active_user``), never the
    inbound ``X-User-ID`` header. That header is unauthenticated at the
    middleware layer — it is set only by internal service-to-service callers and
    is forgeable by any external client — so trusting it would let a caller
    attribute their traffic to an arbitrary user in the audit trail. Returns
    None until auth has run (e.g. for the request-start log); an absent actor is
    preferable to a spoofable one.
    """
    uid = getattr(request.state, "auth_user_id", None)
    return str(uid) if uid is not None else None


def _coerce_int(value: Optional[str]) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


async def _emit_access_denied_audit(
    request: Request,
    status_code: int,
    actor_user_id: Optional[str],
    ecosystem_id: Optional[str],
) -> None:
    """
    Emit a structured authorization-denied audit row at the single point that
    sees the final status of every request.

    Previously a 403 produced only a generic "Client error" warning with no
    who-was-denied-what-on-which semantics, and the AUTHZ_ACCESS_DENIED event
    type — though defined — was never emitted anywhere. The authorization-audit
    lineage therefore depended on each call site remembering to log. This makes
    denial capture a chokepoint, not opt-in. Fire-and-forget (SecurityAudit
    schedules a background task) and best-effort — auditing must never affect
    the response. The row inherits the request's canonical trace_id, so a
    reviewer can pull the full denied-request chain by trace.
    """
    try:
        from modules.security.audit_service import SecurityAudit, SecurityEventType

        await SecurityAudit.log(
            event_type=SecurityEventType.AUTHZ_ACCESS_DENIED,
            user_id=_coerce_int(actor_user_id),
            ecosystem_id=_coerce_int(ecosystem_id),
            resource_type="http_endpoint",
            resource_id=request.url.path,
            outcome="failure",
            details={"method": request.method, "status_code": status_code},
            request=request,
        )
    except Exception:
        import logging
        logging.getLogger("middleware").debug(
            "access-denied audit emission failed", exc_info=True
        )


# ---------------------------------------------------------------------------
# Cached ecosystem-id resolution (event-loop hygiene)
#
# The logging, error-handling, and RLS middlewares resolve the request's
# ecosystem from a path slug or custom domain. Each previously issued a
# synchronous Ecosystem lookup via SessionLocal() — inside an async def, that
# blocks the event loop on *every* slug/domain-routed request and compounds the
# documented ~worker-count concurrency ceiling
# (docs/architecture/API_CONCURRENCY_EVENT_LOOP_BLOCKING.md). slug→id and
# domain→id are effectively static, so a short TTL cache turns "one blocking
# query per request" into "one per key per TTL". Header-routed (X-Ecosystem-ID)
# requests never reach here. A miss still does one sync lookup; moving that to
# the async engine is the further step.
# ---------------------------------------------------------------------------
_ECO_ID_CACHE: Dict[str, Tuple[Optional[int], float]] = {}
_ECO_ID_CACHE_TTL = 60.0
_ECO_ID_CACHE_LOCK = threading.Lock()


def _eco_cache_lookup(key: str) -> Optional[Tuple[Optional[int], float]]:
    entry = _ECO_ID_CACHE.get(key)
    if entry and (time.time() - entry[1]) < _ECO_ID_CACHE_TTL:
        return entry
    return None


def _eco_cache_store(key: str, value: Optional[int]) -> None:
    with _ECO_ID_CACHE_LOCK:
        _ECO_ID_CACHE[key] = (value, time.time())


def _ecosystem_id_by_slug(slug: Optional[str]) -> Optional[int]:
    """Resolve an active ecosystem's id from its slug, cached with a short TTL."""
    if not slug:
        return None
    key = f"slug:{slug.lower()}"
    hit = _eco_cache_lookup(key)
    if hit is not None:
        return hit[0]
    db = SessionLocal()
    try:
        row = db.query(Ecosystem.id).filter_by(slug=slug.lower(), is_active=True).first()
        eco_id = int(row[0]) if row else None
    finally:
        db.close()
    _eco_cache_store(key, eco_id)
    return eco_id


def _ecosystem_id_by_custom_domain(domain: Optional[str]) -> Optional[int]:
    """Resolve an active ecosystem's id from a verified custom domain, cached."""
    if not domain:
        return None
    key = f"domain:{domain.lower()}"
    hit = _eco_cache_lookup(key)
    if hit is not None:
        return hit[0]
    db = SessionLocal()
    try:
        row = (
            db.query(Ecosystem.id)
            .filter_by(custom_domain=domain.lower(), custom_domain_verified=True, is_active=True)
            .first()
        )
        eco_id = int(row[0]) if row else None
    finally:
        db.close()
    _eco_cache_store(key, eco_id)
    return eco_id


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """
    Middleware to add security headers to all responses.

    Implements OWASP recommended security headers:
    - Strict-Transport-Security (HSTS)
    - X-Content-Type-Options
    - X-Frame-Options
    - X-XSS-Protection
    - Content-Security-Policy
    - Referrer-Policy
    - Permissions-Policy
    """

    def __init__(self, app: ASGIApp):
        super().__init__(app)
        self.environment = (os.getenv("ENVIRONMENT") or "development").strip().lower()
        self.is_production = self.environment not in ("development", "dev", "local")

        # CSP configuration - can be customized via environment
        self.csp_policy = os.getenv("CSP_POLICY") or self._default_csp()

    def _default_csp(self) -> str:
        """Build default Content-Security-Policy."""
        if not self.is_production:
            return development_api_content_security_policy()
        return production_api_content_security_policy()

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)

        # Always add these headers
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

        # Clickjacking protection
        response.headers["X-Frame-Options"] = "DENY"

        # Content Security Policy
        response.headers["Content-Security-Policy"] = self.csp_policy

        # Permissions Policy (formerly Feature-Policy)
        response.headers["Permissions-Policy"] = (
            "accelerometer=(), "
            "camera=(), "
            "geolocation=(), "
            "gyroscope=(), "
            "magnetometer=(), "
            "microphone=(), "
            "payment=(), "
            "usb=()"
        )

        # HSTS - only in production with HTTPS
        if self.is_production:
            # max-age=1 year, include subdomains, allow preload list submission
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains; preload"
            )

        return response


class LoggingMiddleware(BaseHTTPMiddleware):
    """Middleware for comprehensive request/response logging"""
    
    def __init__(self, app: ASGIApp):
        super().__init__(app)
        self.logger = StructuredLogger("middleware")
    
    async def _extract_ecosystem_id(self, request: Request) -> Optional[str]:
        """
        Extract ecosystem_id from request path or header.

        Priority:
        1. URL path: /ecosystem/{slug}/...
        2. X-Ecosystem-ID header

        The slug lookup is cached (see _ecosystem_id_by_slug) so it doesn't
        issue a blocking DB query on the event loop for every request.
        """
        path_parts = [p for p in request.url.path.split('/') if p]
        if len(path_parts) >= 2 and path_parts[0] == 'ecosystem':
            eco_id = _ecosystem_id_by_slug(path_parts[1])
            if eco_id is not None:
                return str(eco_id)
        # Fall back to header
        return request.headers.get("X-Ecosystem-ID")
    
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Skip verbose logging for health checks to reduce noise
        if request.url.path == "/health":
            response = await call_next(request)
            return response
        
        # Generate request ID
        request_id = str(uuid.uuid4())
        self.logger.set_request_id(request_id)

        # Make correlation IDs available to downstream middleware/handlers.
        # This is critical so error responses can still include correlation headers.
        request.state.request_id = request_id
        
        # Extract ecosystem_id from URL path or header
        ecosystem_id = await self._extract_ecosystem_id(request)
        
        # The authenticated actor is resolved from the validated principal on
        # request.state (stamped by the auth dependency during call_next), not
        # the spoofable X-User-ID header. None at request start — re-resolved
        # after the route runs, below.
        user_id = _resolve_actor_user_id(request)

        # Set context for logging
        self.logger.set_user_context(user_id, ecosystem_id)
        
        # Adopt the canonical trace established by SecurityAuditMiddleware
        # (stashed on the ASGI scope) so this request-log row and the
        # security-audit row share a trace_id. Falls back to a fresh id if that
        # middleware is absent.
        trace_id = create_trace(request.scope.get("lf_trace_id"))
        request.state.trace_id = trace_id
        
        # Create span for the HTTP request
        operation_name = f"{request.method} {request.url.path}"
        with create_span(operation_name, trace_id=trace_id) as span:
            # Add request attributes to span
            span.set_attributes({
                "http.method": request.method,
                "http.url": str(request.url),
                "http.path": request.url.path,
                "http.client_ip": request.client.host if request.client else None,
                "http.user_agent": request.headers.get("user-agent"),
                "request_id": request_id,
                "user_id": user_id,
                "ecosystem_id": ecosystem_id,
            })
            
            # Start performance tracking
            metrics = PerformanceMetrics().start(operation_name)
            
            # Log request details
            request_info = {
                "method": request.method,
                "url": str(request.url),
                "path": request.url.path,
                "query_params": _safe_query_params(request.query_params),
                "headers": _safe_headers(request.headers, allow_keys=SAFE_REQUEST_HEADER_KEYS),
                "client_ip": request.client.host if request.client else None,
                "user_agent": request.headers.get("user-agent"),
                "trace_id": trace_id,
                "span_id": span.span_id,
            }
            
            self.logger.info("Request started", {
                "request_id": request_id,
                "request_info": request_info
            }, user_id, ecosystem_id)
            
            try:
                # Process request
                response = await call_next(request)

                # Auth runs during call_next; prefer the now-validated principal
                # for the completion log/span over the None captured at start.
                actor_user_id = _resolve_actor_user_id(request) or user_id
                if actor_user_id != user_id:
                    self.logger.set_user_context(actor_user_id, ecosystem_id)
                    span.set_attribute("user_id", actor_user_id)

                # Authorization-denial audit chokepoint: every 403 surfaces here
                # as the final status (whether raised and converted by
                # ErrorHandlingMiddleware or returned directly), so denials are
                # captured as structured audit rows without each call site
                # opting in.
                if response.status_code == 403:
                    await _emit_access_denied_audit(
                        request, response.status_code, actor_user_id, ecosystem_id
                    )

                # Log response details
                response_info = {
                    "status_code": response.status_code,
                    "headers": _safe_headers(response.headers, allow_keys=SAFE_RESPONSE_HEADER_KEYS),
                    "is_success": 200 <= response.status_code < 300,
                    "is_client_error": 400 <= response.status_code < 500,
                    "is_server_error": 500 <= response.status_code < 600
                }
                
                # Add response attributes to span
                span.set_attributes({
                    "http.status_code": response.status_code,
                    "http.success": response_info["is_success"],
                })
                
                metrics.end(success=response_info["is_success"])
                self.logger.log_performance(metrics)
                
                self.logger.info("Request completed", {
                    "request_id": request_id,
                    "response_info": response_info,
                    "duration_ms": metrics.duration_ms,
                    # Hoisted to dedicated LogEntry columns so platform traffic is
                    # queryable by endpoint (operation_name is indexed) and status
                    # without parsing the JSON context blob. The structured logger
                    # promotes scalar extra keys to top-level columns; status_code
                    # is a String column, hence str().
                    "status_code": str(response.status_code),
                    "operation_name": operation_name,
                }, actor_user_id, ecosystem_id)
                
                # Inject trace context into response headers for propagation
                response.headers["X-Trace-ID"] = trace_id
                response.headers["X-Span-ID"] = span.span_id
                response.headers["X-Request-ID"] = request_id
                
                return response
                
            except Exception as e:
                # Mark span as failed
                span.mark_error(type(e).__name__, str(e))
                
                # Add error attributes to span
                span.set_attributes({
                    "error": True,
                    "error.type": type(e).__name__,
                    "error.message": str(e),
                })
                
                # Log error details
                metrics.end(success=False, error_type=e.__class__.__name__)
                self.logger.log_performance(metrics)
                actor_user_id = _resolve_actor_user_id(request) or user_id
                self.logger.log_error(e, {
                    "request_id": request_id,
                    "request_info": request_info
                }, actor_user_id, ecosystem_id)
                raise

class ErrorHandlingMiddleware(BaseHTTPMiddleware):
    """Middleware for centralized error handling and categorization"""
    
    def __init__(self, app: ASGIApp):
        super().__init__(app)
        self.logger = StructuredLogger("error_handler")
    
    async def _extract_ecosystem_id(self, request: Request) -> Optional[str]:
        """Extract ecosystem_id from request path or header (same as LoggingMiddleware)"""
        path_parts = [p for p in request.url.path.split('/') if p]
        if len(path_parts) >= 2 and path_parts[0] == 'ecosystem':
            eco_id = _ecosystem_id_by_slug(path_parts[1])
            if eco_id is not None:
                return str(eco_id)
        return request.headers.get("X-Ecosystem-ID")
    
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Extract ecosystem context
        ecosystem_id = await self._extract_ecosystem_id(request)
        # Validated principal (stamped by auth during call_next), not the
        # spoofable X-User-ID header. See _resolve_actor_user_id.
        user_id = _resolve_actor_user_id(request)
        self.logger.set_user_context(user_id, ecosystem_id)
        try:
            response = await call_next(request)
            return response
            
        except HTTPException as e:
            # Handle FastAPI HTTP exceptions
            # Important: many 4xx (especially 404) are expected in normal UX flows (stale tabs, resets, etc.)
            # and should not spam ERROR logs.
            detail_str = ""
            try:
                detail_str = str(e.detail or "")
            except Exception:
                detail_str = ""

            conversation_id = None
            try:
                parts = [p for p in request.url.path.split("/") if p]
                # /api/conversations/{id}/...
                if len(parts) >= 3 and parts[0] == "api" and parts[1] == "conversations":
                    conversation_id = int(parts[2])
            except Exception:
                conversation_id = None

            extra = {
                "endpoint": request.url.path,
                "method": request.method,
                "status_code": e.status_code,
                "detail": e.detail,
            }
            if conversation_id is not None:
                extra["conversation_id"] = conversation_id

            is_conversation_not_found = (
                e.status_code == 404
                and (conversation_id is not None or "conversation not found" in detail_str.lower())
            )

            if is_conversation_not_found:
                # Downgrade expected stale-conversation 404s to INFO (still useful for debugging, not alarming)
                self.logger.info("Conversation not found", extra, user_id, ecosystem_id, EventCategory.CONVERSATION)
            elif 400 <= e.status_code < 500:
                # Other client errors are usually actionable but not server faults
                self.logger.warning("Client error", extra, user_id, ecosystem_id, EventCategory.API)
            else:
                # 5xx should remain ERROR
                self.logger.log_error(e, extra, user_id, ecosystem_id, EventCategory.API)
            
            return JSONResponse(
                status_code=e.status_code,
                content={
                    "error": e.detail,
                    "error_type": self._categorize_http_error(e.status_code),
                    "status_code": e.status_code,
                    "path": request.url.path
                },
                headers={
                    # Ensure correlation IDs exist even on error responses.
                    "X-Request-ID": getattr(request.state, "request_id", "") or "",
                    "X-Trace-ID": getattr(request.state, "trace_id", "") or "",
                },
            )
            
        except Exception as e:
            # Handle unexpected exceptions
            self.logger.log_error(e, {
                "endpoint": request.url.path,
                "method": request.method,
                "unexpected": True
            }, user_id, ecosystem_id)
            
            return JSONResponse(
                status_code=500,
                content={
                    "error": "Internal server error",
                    "error_type": "server_error",
                    "status_code": 500,
                    "path": request.url.path
                },
                headers={
                    "X-Request-ID": getattr(request.state, "request_id", "") or "",
                    "X-Trace-ID": getattr(request.state, "trace_id", "") or "",
                },
            )
    
    def _categorize_http_error(self, status_code: int) -> str:
        """Categorize HTTP error codes"""
        if 400 <= status_code < 500:
            if status_code == 401:
                return "auth_error"
            elif status_code == 403:
                return "permission_error"
            elif status_code == 404:
                return "resource_error"
            elif status_code == 422:
                return "validation_error"
            else:
                return "client_error"
        elif 500 <= status_code < 600:
            return "server_error"
        else:
            return "unknown_error"

class CORSMiddlewareWithLogging(BaseHTTPMiddleware):
    """
    CORS middleware with logging for debugging cross-origin issues.

    Supports subdomain-based multi-tenancy:
    - Production: Allows *.laborforge.io via regex pattern matching
    - Development: Static list of localhost/local origins
    - Custom domains: Verified custom domains from the database
    """
    import re

    # Pattern to match laborforge.io subdomains in production
    # Matches: https://admin.laborforge.io, https://acme.laborforge.io, https://laborforge.io
    LABORFORGE_PATTERN = re.compile(r'^https?://([a-z0-9-]+\.)?laborforge\.io$')

    def __init__(self, app: ASGIApp, allow_origins: list = None):
        super().__init__(app)
        import re

        self.logger = StructuredLogger("cors")

        # Allow explicit CORS config via env to avoid hardcoded hostnames.
        # Format: CORS_ALLOW_ORIGINS="https://example.com,https://admin.example.com"
        env_raw = (os.getenv("CORS_ALLOW_ORIGINS") or "").strip()
        env_list = []
        if env_raw:
            env_list = [o.strip() for o in env_raw.split(",") if o.strip()]

        # Static allow list (development + explicit overrides)
        self.allow_origins = allow_origins or env_list or [
            # Standard dev ports
            "http://localhost:3000",
            "http://localhost:8080",
            "http://laborforge.localhost:8080",
            "http://laborforge.localhost:3000",
            # Clean local dev URL (standard ports)
            "https://laborforge.localhost",
            "http://laborforge.localhost",
            # Isolated dev ports (17xxx range to avoid conflicts)
            "http://localhost:17003",
            "http://localhost:17080",
            "http://laborforge.localhost:17080",
            "http://laborforge.localhost:17003",
            "https://laborforge.localhost:17081",
        ]

        # Production subdomain pattern for laborforge.io
        self.subdomain_pattern = re.compile(r'^https?://([a-z0-9-]+\.)?laborforge\.io$')

        # Cache for verified custom domains (refreshed periodically)
        self._custom_domain_cache: set[str] = set()
        self._cache_refresh_time: float = 0
        self._cache_ttl_seconds: float = 300  # 5 minutes

    def _is_allowed_origin(self, origin: str) -> bool:
        """
        Check if an origin is allowed for CORS.

        Priority:
        1. Static allow list (development origins)
        2. Production subdomain pattern (*.laborforge.io)
        3. Verified custom domains from database

        Args:
            origin: The request Origin header value

        Returns:
            True if the origin is allowed, False otherwise
        """
        if not origin:
            return False

        # 1. Check static allow list
        if origin in self.allow_origins:
            return True

        # 2. Check production subdomain pattern
        if self.subdomain_pattern.match(origin):
            return True

        # 3. Check custom domains (with caching)
        return self._check_custom_domain(origin)

    def _check_custom_domain(self, origin: str) -> bool:
        """Check if origin is a verified custom domain."""
        import time
        from urllib.parse import urlparse

        # Refresh cache if expired
        now = time.time()
        if now - self._cache_refresh_time > self._cache_ttl_seconds:
            self._refresh_custom_domain_cache()
            self._cache_refresh_time = now

        # Extract hostname from origin
        try:
            parsed = urlparse(origin)
            hostname = parsed.netloc.lower()
            # Remove port if present
            if ':' in hostname:
                hostname = hostname.split(':')[0]
            return hostname in self._custom_domain_cache
        except Exception:
            return False

    def _refresh_custom_domain_cache(self) -> None:
        """Refresh the cache of verified custom domains from the database."""
        try:
            db = SessionLocal()
            try:
                verified_domains = db.query(Ecosystem.custom_domain).filter(
                    Ecosystem.custom_domain.isnot(None),
                    Ecosystem.custom_domain_verified == True,
                    Ecosystem.is_active == True
                ).all()
                self._custom_domain_cache = {d[0].lower() for d in verified_domains if d[0]}
            finally:
                db.close()
        except Exception as e:
            self.logger.warning(f"Failed to refresh custom domain cache: {e}")

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Validated principal only (None pre-auth); never the spoofable
        # X-User-ID header. See _resolve_actor_user_id.
        user_id = _resolve_actor_user_id(request)
        ecosystem_id = request.headers.get("X-Ecosystem-ID")
        self.logger.set_user_context(user_id, ecosystem_id)

        origin = request.headers.get("origin")
        is_allowed = self._is_allowed_origin(origin) if origin else False

        # Log CORS preflight requests
        if request.method == "OPTIONS":
            self.logger.info("CORS preflight request", {
                "origin": origin,
                "allowed": is_allowed,
                "method": request.method,
                "path": request.url.path
            }, user_id, ecosystem_id)

        response = await call_next(request)

        # Add CORS headers if origin is allowed
        if is_allowed:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS, PATCH"
            response.headers["Access-Control-Allow-Headers"] = (
                "Content-Type, Authorization, X-Ecosystem-ID, X-Ecosystem-Slug, X-Request-ID"
            )
            # Allow browser JS to read correlation headers (needed for in-app diagnostics).
            response.headers["Access-Control-Expose-Headers"] = (
                "X-Trace-ID, X-Span-ID, X-Request-ID, X-Provider-Health, X-Provider-Degraded"
            )

        return response

class RLSMiddleware(BaseHTTPMiddleware):
    """
    Row-Level Security binding. Resolves the ecosystem for each request and binds
    it to a ContextVar that a SQLAlchemy `after_begin` listener reads when issuing
    `SET LOCAL app.ecosystem_id` at transaction start.

    This is defense-in-depth for multi-tenancy: the app already filters on
    ecosystem_id in every ORM query, but a single forgotten filter would be a
    cross-tenant data breach. With this middleware + the Phase 1 migration's RLS
    policies, the database itself enforces the boundary.

    Resolution is lightweight — it reuses the same logic as `get_request_ecosystem_id`
    (X-Ecosystem-Slug → X-Custom-Domain → X-Ecosystem-ID → path) but avoids FastAPI
    dependency injection to keep middleware overhead minimal. Unresolved requests
    get no tenant context, which the RLS policies interpret as "no rows visible"
    for protected tables — fail-closed.
    """

    # Paths that don't require tenant context (healthchecks, login, public discovery).
    # RLS policies will hide tenant-protected tables from these requests anyway;
    # this set just skips the DB lookup for slug resolution.
    _PATH_PREFIXES_NO_TENANT = (
        "/health",
        "/healthz",
        "/metrics",
        "/auth/login",
        "/auth/register",
        "/auth/jwt",
        "/docs",
        "/redoc",
        "/openapi.json",
        "/favicon",
    )

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        from modules.database_rls import set_current_ecosystem_id, reset_current_ecosystem_id

        # Skip resolution for paths that never need tenant context.
        path = request.url.path or ""
        if any(path.startswith(p) for p in self._PATH_PREFIXES_NO_TENANT):
            token = set_current_ecosystem_id(None)
            try:
                return await call_next(request)
            finally:
                reset_current_ecosystem_id(token)

        ecosystem_id = await self._resolve_ecosystem_id(request)
        token = set_current_ecosystem_id(ecosystem_id)
        try:
            return await call_next(request)
        finally:
            reset_current_ecosystem_id(token)

    async def _resolve_ecosystem_id(self, request: Request) -> Optional[int]:
        """
        Inline version of get_request_ecosystem_id, without FastAPI dependency
        injection — middleware runs before DI. Opens a short-lived DB session
        for slug/custom-domain lookups; header-only paths skip DB entirely.
        """
        # 3. X-Ecosystem-ID header (fastest path — no DB)
        ecosystem_id_header = request.headers.get("X-Ecosystem-ID")
        if ecosystem_id_header:
            try:
                return int(ecosystem_id_header)
            except (ValueError, TypeError):
                pass

        slug = request.headers.get("X-Ecosystem-Slug")
        custom_domain = request.headers.get("X-Custom-Domain")

        # Path fallback (dev only) — avoid DB hit unless we have to look up a slug.
        path_slug: Optional[str] = None
        if not slug and not custom_domain:
            env = (os.getenv("ENVIRONMENT") or "development").lower()
            if env in ("development", "dev", "local"):
                parts = [p for p in (request.url.path or "").split("/") if p]
                if len(parts) >= 2 and parts[0] == "ecosystem":
                    path_slug = parts[1]

        if not (slug or custom_domain or path_slug):
            return None

        # Cached resolution (see _ecosystem_id_by_slug / _by_custom_domain) so a
        # slug/domain-routed request doesn't block the event loop on a DB lookup.
        if slug:
            eco_id = _ecosystem_id_by_slug(slug)
            if eco_id is not None:
                return eco_id
        if custom_domain:
            eco_id = _ecosystem_id_by_custom_domain(custom_domain)
            if eco_id is not None:
                return eco_id
        if path_slug:
            eco_id = _ecosystem_id_by_slug(path_slug)
            if eco_id is not None:
                return eco_id

        return None


def setup_middleware(app: ASGIApp) -> None:
    """Setup all middleware components"""
    # Install the SQLAlchemy after_begin event listener. Idempotent.
    # Must happen before any request-scoped session is created, so we do it here
    # at app setup rather than inside the middleware dispatch path.
    from modules.database_rls import install_rls_listener
    install_rls_listener()

    # Add middleware in order (last added is first executed)
    # Security headers should be added last (executed first) to ensure all responses have them
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(ErrorHandlingMiddleware)
    app.add_middleware(LoggingMiddleware)
    app.add_middleware(CORSMiddlewareWithLogging)

    # RLS context binding — must run EARLY in the request so that by the time
    # routes acquire a DB session, the ContextVar is already set. We add it here
    # (after CORS so OPTIONS preflights still succeed) and before auth so even
    # auth-related DB lookups carry tenant context when available.
    app.add_middleware(RLSMiddleware)

    # SEC-018: Security audit context - sets up audit context for all requests
    # This enables automatic capture of IP, user agent, trace IDs for security events
    from modules.security.audit_service import SecurityAuditMiddleware
    app.add_middleware(SecurityAuditMiddleware)

    # Global rate limiting - can be disabled via env var for testing
    if os.getenv("DISABLE_GLOBAL_RATE_LIMIT", "").lower() != "true":
        app.add_middleware(GlobalRateLimitMiddleware)

    # CSRF protection - only enable in production by default
    # Can be overridden with CSRF_PROTECTION_ENABLED=true/false
    csrf_enabled_env = os.getenv("CSRF_PROTECTION_ENABLED")
    if csrf_enabled_env is not None:
        csrf_enabled = csrf_enabled_env.strip().lower() == "true"
    else:
        # Enabled in production by default
        environment = (os.getenv("ENVIRONMENT") or "development").strip().lower()
        csrf_enabled = environment not in ("development", "dev", "local")

    if csrf_enabled:
        from modules.security.csrf_protection import CSRFProtectionMiddleware
        app.add_middleware(CSRFProtectionMiddleware, enabled=True)


# ============================================================================
# RATE LIMITING FOR PUBLIC API ENDPOINTS
# ============================================================================

class RateLimitConfig:
    """Rate limit configurations for different resource types."""
    
    # Views (browsing, viewing details)
    VIEW_LIMITS = {
        "anonymous": {"per_hour": 100, "per_day": 500},
        "authenticated": {"per_hour": 500, "per_day": 2000}
    }
    
    # Interactions (chat, fork, rate)
    INTERACTION_LIMITS = {
        "anonymous": {"per_hour": 10, "per_day": 50},
        "authenticated": {"per_hour": 50, "per_day": 200}
    }
    
    # Search queries
    SEARCH_LIMITS = {
        "anonymous": {"per_hour": 50, "per_day": 200},
        "authenticated": {"per_hour": 200, "per_day": 1000}
    }


def get_client_identifier(request: Request, user = None):
    """
    Get identifier for rate limiting.
    
    Returns:
        tuple: (identifier, identifier_type) where type is 'user' or 'ip'
    """
    if user:
        return f"user_{user.id}", "user"
    
    # Extract IP address
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        ip = forwarded.split(",")[0].strip()
    else:
        ip = request.client.host if request.client else "unknown"
    
    return f"ip_{ip}", "ip"


def get_or_create_rate_limit_window(db, identifier: str, identifier_type: str, resource_type: str, resource_id: int, window_duration):
    """
    Get existing rate limit window or create new one.
    
    Args:
        db: Database session
        identifier: Unique identifier (user ID or IP)
        identifier_type: 'user' or 'ip'
        resource_type: Type of resource being accessed
        resource_id: ID of the resource
        window_duration: Duration of the rate limit window
    
    Returns:
        PublicInteractionLimit record
    """
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import and_
    from modules.models import PublicInteractionLimit
    
    # Use timezone-aware UTC timestamps to match TIMESTAMP(timezone=True) columns
    now = datetime.now(timezone.utc)
    
    # Try to find active window
    limit_record = db.query(PublicInteractionLimit).filter(
        and_(
            PublicInteractionLimit.identifier == identifier,
            PublicInteractionLimit.resource_type == resource_type,
            PublicInteractionLimit.resource_id == resource_id,
            PublicInteractionLimit.window_end > now
        )
    ).first()
    
    if limit_record:
        return limit_record
    
    # Create new window
    window_start = now
    window_end = now + window_duration
    
    limit_record = PublicInteractionLimit(
        identifier=identifier,
        identifier_type=identifier_type,
        resource_type=resource_type,
        resource_id=resource_id,
        interaction_count=0,
        window_start=window_start,
        window_end=window_end
    )
    db.add(limit_record)
    db.commit()
    db.refresh(limit_record)
    
    return limit_record


def check_rate_limit(db, identifier: str, identifier_type: str, resource_type: str, resource_id: int, limit_config: Dict[str, int], window_type: str = "hour"):
    """
    Check if request is within rate limits.
    
    Args:
        db: Database session
        identifier: Unique identifier
        identifier_type: 'user' or 'ip'
        resource_type: Type of resource
        resource_id: Resource ID
        limit_config: Dict with 'per_hour' and 'per_day' limits
        window_type: 'hour' or 'day'
    
    Returns:
        tuple: (is_allowed, retry_after_datetime)
    """
    from datetime import timedelta
    
    window_duration = timedelta(hours=1) if window_type == "hour" else timedelta(days=1)
    limit = limit_config.get(f"per_{window_type}", float('inf'))
    
    limit_record = get_or_create_rate_limit_window(
        db, identifier, identifier_type, resource_type, resource_id, window_duration
    )
    
    if limit_record.interaction_count >= limit:
        return False, limit_record.window_end
    
    return True, None


def increment_rate_limit(db, identifier: str, identifier_type: str, resource_type: str, resource_id: int):
    """Increment interaction count for rate limiting."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import and_
    from modules.models import PublicInteractionLimit
    
    # Use timezone-aware UTC timestamps to match TIMESTAMP(timezone=True) columns
    now = datetime.now(timezone.utc)
    
    # Update hourly window
    hourly_record = db.query(PublicInteractionLimit).filter(
        and_(
            PublicInteractionLimit.identifier == identifier,
            PublicInteractionLimit.resource_type == resource_type,
            PublicInteractionLimit.resource_id == resource_id,
            PublicInteractionLimit.window_end > now,
            PublicInteractionLimit.window_end <= now + timedelta(hours=1, minutes=5)
        )
    ).first()
    
    if hourly_record:
        hourly_record.interaction_count += 1
        db.commit()


# Interaction/resource markers for LLM-dependent (agent-turn-running) public
# interactions — both chat *initiation* (agent_chat / chat) and message *send*
# (conversation_message / chat_message). Used to gate metering on backbone
# readiness so a chat the backbone can't serve doesn't burn the user's quota.
# Reads / browse / catalog and bug-report intake are intentionally excluded —
# they don't run an LLM turn. Keep this in sync with the chat consume call sites
# (modules/api/public/chat.py).
_LLM_CHAT_INTERACTION_TYPES = frozenset({"chat", "chat_message"})
_LLM_CHAT_RESOURCE_TYPES = frozenset({"agent_chat", "conversation_message"})


def _is_llm_chat_interaction(interaction_type: str, resource_type: str) -> bool:
    """True for public interactions that actually run an agent/LLM turn."""
    return (
        interaction_type in _LLM_CHAT_INTERACTION_TYPES
        or resource_type in _LLM_CHAT_RESOURCE_TYPES
    )


async def rate_limit_public_endpoint(request: Request, resource_type: str, resource_id: int, interaction_type: str = "view", user = None):
    """
    Rate limiting dependency for public endpoints.

    Uses resource-specific rate limits from access policies when available,
    falling back to ecosystem-level cascading config, then global defaults.

    Superusers are exempt from rate limits when interacting with system agents.

    Args:
        request: FastAPI request
        resource_type: 'ecosystem', 'agent', 'agent_chat', 'search', etc.
        resource_id: ID of resource (0 for search)
        interaction_type: 'view', 'interact', 'chat', 'search'
        user: Current user if authenticated

    Raises:
        HTTPException: 429 if rate limit exceeded
    """
    from datetime import datetime, timezone
    from modules.database import get_db
    from modules.models import Agent, Ecosystem
    from modules.cascading_config import CascadingConfigManager
    import logging

    logger = logging.getLogger(__name__)
    db = next(get_db())

    try:
        # Superusers bypass public discover agent rate limits entirely.
        # (Previously: only `is_platform_agent` — that left superusers throttled on normal
        # public agents, which breaks platform testing and is incoherent with "operator"
        # expectations while still using the same IP/client bucket as everyone else.)
        if user and getattr(user, "is_superuser", False):
            if resource_type in ("agent", "agent_chat"):
                logger.debug(
                    "Superuser %s bypassing public rate limit for %s/%s",
                    user.id,
                    resource_type,
                    resource_id,
                )
                return

        # Don't charge LLM-dependent quota for a request the platform can't
        # serve. When the shared LLM backbone is account-down a chat send fails
        # regardless; metering it would penalize the user for our outage (the
        # "failed message still counts against quota" bug). Skip the meter only —
        # the chat still attempts and surfaces the real error; non-LLM
        # interactions (views, search, bug-report intake) are unaffected.
        # Fail-open + 15s-cached, so a flaky check can't wedge chat. Covers BOTH
        # chat initiation (agent_chat/chat) and message send
        # (conversation_message/chat_message) — the send path is the one the
        # user actually hits when "the message fails to transmit".
        if _is_llm_chat_interaction(interaction_type, resource_type):
            try:
                from modules.tasks._llm_gate import llm_backbone_blocked

                blocked, _reason = llm_backbone_blocked(db=db)
                if blocked:
                    logger.info(
                        "[RateLimit] chat meter skipped for %s/%s — LLM backbone down",
                        resource_type,
                        resource_id,
                    )
                    return
            except Exception:
                logger.debug("[RateLimit] backbone meter gate failed (fail-open)", exc_info=True)

        identifier, identifier_type = get_client_identifier(request, user)

        # Select appropriate limits - try resource-specific first
        user_type = "authenticated" if user else "anonymous"
        limits = None
        ecosystem_id = None

        # Determine ecosystem_id for cascading config lookup
        if resource_type in ("ecosystem", "ecosystem_content"):
            ecosystem_id = resource_id
        elif resource_type in ("agent", "agent_chat"):
            agent = db.query(Agent).filter(Agent.id == resource_id).first()
            ecosystem_id = agent.ecosystem_id if agent else None
        else:
            # Try to get from header for search and other operations
            eco_header = request.headers.get("X-Ecosystem-ID")
            if eco_header:
                try:
                    ecosystem_id = int(eco_header)
                except ValueError:
                    pass

        # Get resource-specific rate limits from access policy
        if resource_type == "agent" or resource_type == "agent_chat":
            agent = db.query(Agent).filter(Agent.id == resource_id).first()
            if agent and agent.chat_rate_limits:
                chat_limits = agent.chat_rate_limits
                if interaction_type == "chat" or resource_type == "agent_chat":
                    # Use chat-specific limits from agent's access policy
                    per_hour = chat_limits.get("per_hour", 20)
                    per_day = chat_limits.get("per_day", 200)
                    # Authenticated users get higher limits
                    if user_type == "authenticated":
                        per_hour = int(per_hour * 2.5)
                        per_day = int(per_day * 2.5)
                    limits = {"per_hour": per_hour, "per_day": per_day}
                    logger.debug(f"Using agent-specific chat limits for agent {resource_id}: {limits}")
        
        elif resource_type == "bug_report_intake":
            # Dedicated bucket for public bug-report chat initiations.
            # Pulls per-hour limit from ecosystem.settings.bug_intake so
            # abuse of the dedicated endpoint can't exhaust general chat quota.
            try:
                cfg_mgr = CascadingConfigManager(db)
                target_eco = ecosystem_id
                if target_eco is None:
                    from modules.constants import ADMIN_ECOSYSTEM_ID
                    target_eco = ADMIN_ECOSYSTEM_ID
                bug_cfg, _src, _inh = cfg_mgr.get_bug_intake_config(target_eco)
                per_hour = int(bug_cfg.get("rate_limit_per_hour") or 10)
                per_day = per_hour * 5
                if user_type == "authenticated":
                    per_hour = int(per_hour * 2)
                    per_day = int(per_day * 2)
                limits = {"per_hour": per_hour, "per_day": per_day}
                logger.debug(f"Using bug_intake limits: {limits}")
            except Exception as e:
                logger.debug(f"Failed to load bug_intake rate limits: {e}")

        elif resource_type == "ecosystem" or resource_type == "ecosystem_content":
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == resource_id).first()
            if ecosystem and ecosystem.rate_limits:
                eco_limits = ecosystem.rate_limits
                if interaction_type == "view":
                    per_hour = eco_limits.get("views_per_hour", 100)
                elif interaction_type == "chat":
                    per_hour = eco_limits.get("chats_per_hour", 10)
                else:
                    per_hour = eco_limits.get("views_per_hour", 100)
                per_day = per_hour * 10  # Default day limit is 10x hourly
                if user_type == "authenticated":
                    per_hour = int(per_hour * 2.5)
                    per_day = int(per_day * 2.5)
                limits = {"per_hour": per_hour, "per_day": per_day}
                logger.debug(f"Using ecosystem-specific limits for ecosystem {resource_id}: {limits}")
        
        # Fall back to cascading config, then hardcoded defaults
        if not limits:
            # Try to get limits from cascading config
            cascading_limits = None
            if ecosystem_id:
                try:
                    config_manager = CascadingConfigManager(db)
                    rate_config = config_manager.get_rate_limit_config(ecosystem_id)
                    public_api_config = rate_config.get("public_api", {})

                    # Map interaction type to config section
                    config_section = public_api_config.get(interaction_type, {})
                    if config_section:
                        per_hour_key = f"{user_type}_per_hour"
                        per_day_key = f"{user_type}_per_day"
                        if per_hour_key in config_section:
                            cascading_limits = {
                                "per_hour": config_section[per_hour_key],
                                "per_day": config_section.get(per_day_key, config_section[per_hour_key] * 10)
                            }
                            logger.debug(f"Using cascading config rate limits for {interaction_type}: {cascading_limits}")
                except Exception as e:
                    logger.debug(f"Failed to get cascading rate limits: {e}")

            if cascading_limits:
                limits = cascading_limits
            else:
                # Ultimate fallback to hardcoded RateLimitConfig
                if interaction_type == "search":
                    limits = RateLimitConfig.SEARCH_LIMITS[user_type]
                elif interaction_type in ("interact", "chat"):
                    limits = RateLimitConfig.INTERACTION_LIMITS[user_type]
                else:  # view
                    limits = RateLimitConfig.VIEW_LIMITS[user_type]
        
        # Check hourly + daily limits and consume with forensic trigger
        from modules.services.public_rate_limit_service import (
            PublicRateLimitService,
            derive_rate_limit_trigger,
        )

        trigger = derive_rate_limit_trigger(
            request.url.path,
            resource_type=resource_type,
            interaction_type=interaction_type,
            method=request.method,
        )
        svc = PublicRateLimitService(db)
        limit_day = limits.get("per_day") if isinstance(limits, dict) else None
        status = svc.consume_limit(
            identifier=identifier,
            identifier_type=identifier_type,
            resource_type=resource_type,
            resource_id=resource_id,
            limit_hour=int(limits.get("per_hour", 100)) if isinstance(limits, dict) else 100,
            limit_day=int(limit_day) if limit_day is not None else None,
            trigger=trigger,
            request_path=request.url.path,
            user_id=getattr(user, "id", None) if user else None,
            metadata={"interaction_type": interaction_type},
        )
        if not status.within_limit:
            retry_after = status.window_end_hour or status.window_end_day
            logger.warning(
                "Rate limit exceeded for %s %s: %s/%s (%s) trigger=%s",
                identifier_type,
                identifier,
                resource_type,
                resource_id,
                interaction_type,
                trigger,
            )
            now = datetime.now(timezone.utc)
            if retry_after and retry_after.tzinfo is None:
                retry_after = retry_after.replace(tzinfo=timezone.utc)
            limit_type = "daily" if status.interaction_count_hour < status.limit_hour else "hourly"
            raise HTTPException(
                status_code=429,
                detail={
                    "error": "Rate limit exceeded",
                    "message": f"Too many {interaction_type} requests. Please try again later.",
                    "retry_after": retry_after.isoformat() if retry_after else None,
                    "limit_type": limit_type,
                    "user_type": user_type,
                },
                headers={"Retry-After": str(max(1, int((retry_after - now).total_seconds())))}
                if retry_after
                else {},
            )
        
    finally:
        db.close()


def get_rate_limit_status(db, identifier: str, identifier_type: str, resource_type: str, resource_id: int) -> Dict[str, Any]:
    """
    Get current rate limit status for debugging/display.
    """
    from modules.services.public_rate_limit_service import (
        PublicRateLimitService,
        canonicalize_legacy_identifier,
    )

    canonical, id_type = canonicalize_legacy_identifier(identifier, identifier_type)
    svc = PublicRateLimitService(db)
    status = svc.peek_limit(
        identifier=canonical,
        identifier_type=id_type,
        resource_type=resource_type,
        resource_id=resource_id,
        limit_hour=10_000,
        limit_day=10_000,
    )
    return {
        "hourly": {
            "count": status.interaction_count_hour,
            "window_end": status.window_end_hour.isoformat() if status.window_end_hour else None,
        },
        "daily": {
            "count": status.interaction_count_day,
            "window_end": status.window_end_day.isoformat() if status.window_end_day else None,
        },
    }


class ProviderHealthHeadersMiddleware(BaseHTTPMiddleware):
    """
    Middleware to add provider health status headers to API responses.

    Adds headers for conversations/chat endpoints to inform clients about
    provider circuit breaker state. This enables frontend to show degradation
    banners and adjust behavior.

    Headers added:
    - X-Provider-Health: "healthy" | "degraded" | "unhealthy"
    - X-Provider-Circuit: "closed" | "open" | "half_open"
    - X-Provider-Degraded: Comma-separated list of degraded providers
    """

    # Only add headers for these path prefixes (performance optimization)
    RELEVANT_PATHS = ["/api/chat", "/api/conversations", "/api/agents"]

    def __init__(self, app: ASGIApp):
        super().__init__(app)
        import logging
        self.logger = logging.getLogger(__name__)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Skip if not a relevant endpoint
        path = request.url.path
        if not any(path.startswith(prefix) for prefix in self.RELEVANT_PATHS):
            return await call_next(request)

        # Process the request
        response = await call_next(request)

        # Add provider health headers
        try:
            await self._add_health_headers(request, response)
        except Exception as e:
            # Best-effort: don't fail request if header injection fails
            self.logger.debug(f"Failed to add provider health headers: {e}")

        return response

    async def _add_health_headers(self, request: Request, response: Response) -> None:
        """Add provider health status headers to response."""
        try:
            from modules.services.provider_health_service import ProviderHealthService
            from modules.database import SessionLocal

            db = SessionLocal()
            try:
                health_service = ProviderHealthService(db)

                # Get list of degraded providers (circuits not closed)
                degraded_providers = []
                overall_health = "healthy"

                # Check major LLM providers
                for provider in ["openai", "anthropic", "openrouter", "google"]:
                    try:
                        circuit_state = health_service.get_circuit_state(provider)
                        if circuit_state.state.value == "open":
                            degraded_providers.append(provider)
                            overall_health = "unhealthy"
                        elif circuit_state.state.value == "half_open":
                            degraded_providers.append(f"{provider}:recovering")
                            if overall_health == "healthy":
                                overall_health = "degraded"
                    except Exception:
                        pass  # Provider not configured or no data

                # Set headers
                response.headers["X-Provider-Health"] = overall_health
                if degraded_providers:
                    response.headers["X-Provider-Degraded"] = ",".join(degraded_providers)

            finally:
                db.close()

        except ImportError:
            # Provider health service not available
            pass


class GlobalRateLimitMiddleware(BaseHTTPMiddleware):
    """
    Global rate limiting middleware for all API endpoints.

    Applies per-IP rate limits to prevent abuse. Uses Redis when available,
    falls back to in-memory counters per-process.

    Rate limits:
    - Anonymous: 100 requests/minute, 1000 requests/hour
    - Authenticated: 300 requests/minute, 5000 requests/hour

    Exempt paths:
    - /health, /ready (health checks)
    - /docs, /redoc, /openapi.json (API documentation)
    - /api/public/* (has its own rate limiting)
    - Static files
    """

    # Paths exempt from global rate limiting
    EXEMPT_PATHS = [
        "/health",
        "/ready",
        "/docs",
        "/redoc",
        "/openapi.json",
        "/.well-known",
        "/favicon.ico",
    ]

    # Paths with their own rate limiting (skip global)
    SELF_LIMITED_PREFIXES = [
        "/api/public/",  # Has resource-specific limits
        "/api/vm/control/",  # VM heartbeats and command polling
        "/api/vm/bootstrap/",  # VM bootstrap connect
    ]

    def __init__(self, app: ASGIApp):
        super().__init__(app)
        import logging
        self.logger = logging.getLogger("rate_limit")

        # Rate limit configuration (can be overridden via env)
        self.anon_per_minute = int(os.getenv("RATE_LIMIT_ANON_PER_MINUTE", "100"))
        self.anon_per_hour = int(os.getenv("RATE_LIMIT_ANON_PER_HOUR", "1000"))
        self.auth_per_minute = int(os.getenv("RATE_LIMIT_AUTH_PER_MINUTE", "300"))
        self.auth_per_hour = int(os.getenv("RATE_LIMIT_AUTH_PER_HOUR", "5000"))

        # In-memory counters (fallback when Redis unavailable)
        self._minute_counters: Dict[str, Dict[int, int]] = {}
        self._hour_counters: Dict[str, Dict[int, int]] = {}

    def _get_client_ip(self, request: Request) -> str:
        """Extract client IP, respecting X-Forwarded-For from reverse proxy."""
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    def _is_authenticated(self, request: Request) -> bool:
        """Check if request has authentication (cookie or header)."""
        # Check for session cookie
        if request.cookies.get("session") or request.cookies.get("access_token"):
            return True
        # Check for Authorization header
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            return True
        return False

    def _should_skip(self, path: str) -> bool:
        """Check if path should skip rate limiting."""
        # Exact matches
        if path in self.EXEMPT_PATHS:
            return True
        # Prefix matches for exempt paths
        for exempt in self.EXEMPT_PATHS:
            if path.startswith(exempt):
                return True
        # Self-limited prefixes
        for prefix in self.SELF_LIMITED_PREFIXES:
            if path.startswith(prefix):
                return True
        return False

    def _get_minute_bucket(self) -> int:
        """Get current minute bucket."""
        return int(time.time()) // 60

    def _get_hour_bucket(self) -> int:
        """Get current hour bucket."""
        return int(time.time()) // 3600

    def _try_redis_check(self, key: str, limit: int, ttl: int) -> Optional[Tuple[bool, int]]:
        """
        Try to check/increment rate limit in Redis.
        Returns (is_allowed, current_count) or None if Redis unavailable.

        Uses the centralized rate_limit_incr function for consistent
        Redis connection management across the platform.
        """
        try:
            from modules.cache_manager import rate_limit_incr
            count = rate_limit_incr(key, ttl)
            if count is None:
                return None
            return (count <= limit, count)
        except Exception:
            return None

    def _check_memory_limit(self, identifier: str, bucket: int, limit: int, counters: Dict[str, Dict[int, int]]) -> Tuple[bool, int]:
        """Check rate limit using in-memory counters."""
        if identifier not in counters:
            counters[identifier] = {}

        # Clean old buckets
        current_buckets = counters[identifier]
        old_buckets = [b for b in current_buckets if b < bucket - 1]
        for old in old_buckets:
            del current_buckets[old]

        # Get/increment current bucket
        current_count = current_buckets.get(bucket, 0) + 1
        current_buckets[bucket] = current_count

        return (current_count <= limit, current_count)

    def _extract_ecosystem_id(self, request: Request) -> Optional[int]:
        """Extract ecosystem_id from request header or URL path."""
        # Try header first
        eco_header = request.headers.get("X-Ecosystem-ID")
        if eco_header:
            try:
                return int(eco_header)
            except ValueError:
                pass

        # Try URL path: /ecosystem/{slug}/... or /api/ecosystems/{id}/...
        path_parts = request.url.path.split("/")
        for i, part in enumerate(path_parts):
            if part == "ecosystem" and i + 1 < len(path_parts):
                # It's a slug, we'd need DB lookup - skip for performance
                pass
            elif part == "ecosystems" and i + 1 < len(path_parts):
                try:
                    return int(path_parts[i + 1])
                except ValueError:
                    pass

        return None

    def _get_ecosystem_rate_limits(self, ecosystem_id: int, is_auth: bool) -> Tuple[int, int]:
        """
        Get rate limits from cascading config for an ecosystem.
        Returns (minute_limit, hour_limit).
        """
        try:
            from modules.database import SessionLocal
            from modules.cascading_config import CascadingConfigManager

            db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(db)
                rate_config = config_manager.get_rate_limit_config(ecosystem_id)
                global_config = rate_config.get("global", {})

                if not global_config.get("enabled", True):
                    # Return very high limits if disabled for this ecosystem
                    return (100000, 1000000)

                prefix = "authenticated" if is_auth else "anonymous"
                minute_limit = global_config.get(f"{prefix}_per_minute", self.auth_per_minute if is_auth else self.anon_per_minute)
                hour_limit = global_config.get(f"{prefix}_per_hour", self.auth_per_hour if is_auth else self.anon_per_hour)

                return (minute_limit, hour_limit)
            finally:
                db.close()
        except Exception as e:
            self.logger.debug(f"Failed to get ecosystem rate limits: {e}")
            # Fall back to defaults
            if is_auth:
                return (self.auth_per_minute, self.auth_per_hour)
            return (self.anon_per_minute, self.anon_per_hour)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path

        # Skip rate limiting for exempt paths
        if self._should_skip(path):
            return await call_next(request)

        client_ip = self._get_client_ip(request)
        is_auth = self._is_authenticated(request)

        # Try to get ecosystem-specific limits from cascading config
        ecosystem_id = self._extract_ecosystem_id(request)
        if ecosystem_id:
            minute_limit, hour_limit = self._get_ecosystem_rate_limits(ecosystem_id, is_auth)
        else:
            # Use default limits from env vars
            minute_limit = self.auth_per_minute if is_auth else self.anon_per_minute
            hour_limit = self.auth_per_hour if is_auth else self.anon_per_hour

        minute_bucket = self._get_minute_bucket()
        hour_bucket = self._get_hour_bucket()

        # Check minute limit
        minute_key = f"global_rl:minute:{client_ip}:{minute_bucket}"
        result = self._try_redis_check(minute_key, minute_limit, 120)  # 2 min TTL
        if result is None:
            allowed, count = self._check_memory_limit(client_ip, minute_bucket, minute_limit, self._minute_counters)
        else:
            allowed, count = result

        if not allowed:
            self.logger.warning(f"Minute rate limit exceeded for {client_ip}: {count}/{minute_limit}")
            # Record metrics
            try:
                from modules.observability.metrics import record_rate_limit_check
                tier = "authenticated" if is_auth else "anonymous"
                record_rate_limit_check(
                    ecosystem_id=ecosystem_id or 0,
                    limiter_type="global",
                    tier=tier,
                    allowed=False,
                    current_count=count,
                    limit=minute_limit,
                    blocked_limit_type="minute",
                )
            except Exception:
                pass
            return JSONResponse(
                status_code=429,
                content={
                    "error": "Rate limit exceeded",
                    "message": "Too many requests. Please slow down.",
                    "retry_after_seconds": 60 - (int(time.time()) % 60),
                    "limit_type": "per_minute",
                },
                headers={"Retry-After": str(60 - (int(time.time()) % 60))}
            )

        # Check hour limit
        hour_key = f"global_rl:hour:{client_ip}:{hour_bucket}"
        result = self._try_redis_check(hour_key, hour_limit, 7200)  # 2 hour TTL
        if result is None:
            allowed, count = self._check_memory_limit(client_ip, hour_bucket, hour_limit, self._hour_counters)
        else:
            allowed, count = result

        if not allowed:
            self.logger.warning(f"Hourly rate limit exceeded for {client_ip}: {count}/{hour_limit}")
            # Record metrics
            try:
                from modules.observability.metrics import record_rate_limit_check
                tier = "authenticated" if is_auth else "anonymous"
                record_rate_limit_check(
                    ecosystem_id=ecosystem_id or 0,
                    limiter_type="global",
                    tier=tier,
                    allowed=False,
                    current_count=count,
                    limit=hour_limit,
                    blocked_limit_type="hour",
                )
            except Exception:
                pass
            return JSONResponse(
                status_code=429,
                content={
                    "error": "Rate limit exceeded",
                    "message": "Hourly request limit exceeded. Please try again later.",
                    "retry_after_seconds": 3600 - (int(time.time()) % 3600),
                    "limit_type": "per_hour",
                },
                headers={"Retry-After": str(3600 - (int(time.time()) % 3600))}
            )

        # Record successful check metrics
        try:
            from modules.observability.metrics import record_rate_limit_check
            tier = "authenticated" if is_auth else "anonymous"
            record_rate_limit_check(
                ecosystem_id=ecosystem_id or 0,
                limiter_type="global",
                tier=tier,
                allowed=True,
                current_count=count,
                limit=minute_limit,
            )
        except Exception:
            pass

        # Add rate limit headers to response
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(minute_limit)
        response.headers["X-RateLimit-Remaining"] = str(max(0, minute_limit - count))
        response.headers["X-RateLimit-Reset"] = str((minute_bucket + 1) * 60)

        return response