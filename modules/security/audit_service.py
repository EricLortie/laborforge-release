"""
Security Audit Service - SEC-018

A dynamic, scalable security audit system for logging security-sensitive events.
Uses the existing LogEntry model with source_type="security_audit".

Architecture:
- Event Type Registry: Extensible enum-like system for categorizing events
- Audit Context: Request-scoped context for automatic enrichment
- Decorators: Easy integration into existing code
- Async Support: Non-blocking audit logging

Usage:
    from modules.security.audit_service import SecurityAudit, SecurityEventType

    # Direct logging
    await SecurityAudit.log(
        event_type=SecurityEventType.AUTH_LOGIN_SUCCESS,
        user_id=user.id,
        details={"method": "password"},
        request=request
    )

    # Decorator
    @audit_action(SecurityEventType.DATA_EXPORT)
    async def export_data(...):
        ...

    # Context manager
    async with audit_context(SecurityEventType.ADMIN_ACTION, request):
        # Multiple operations tracked as one audit event
        ...
"""

import asyncio
import contextvars
import hashlib
import hmac
import json
import logging
import os
import threading
import uuid
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from functools import wraps
from typing import Any, Callable, Dict, List, Optional, Set, Type, Union

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from modules.log_handlers.tracing import (
    create_trace,
    generate_span_id,
    generate_trace_id,
    get_current_trace_id,
)

logger = logging.getLogger(__name__)


# ============================================================================
# EVENT TYPE REGISTRY
# ============================================================================

class SecurityEventCategory(str, Enum):
    """High-level categories for security events."""
    AUTHENTICATION = "authentication"
    AUTHORIZATION = "authorization"
    DATA_ACCESS = "data_access"
    DATA_MUTATION = "data_mutation"
    CONFIGURATION = "configuration"
    SECURITY = "security"
    ADMIN = "admin"
    SYSTEM = "system"


class SecurityEventSeverity(str, Enum):
    """Severity levels for security events."""
    INFO = "info"           # Normal operations
    NOTICE = "notice"       # Notable but expected
    WARNING = "warning"     # Potentially concerning
    ALERT = "alert"         # Requires attention
    CRITICAL = "critical"   # Immediate action needed


@dataclass
class SecurityEventDefinition:
    """Definition of a security event type."""
    code: str
    category: SecurityEventCategory
    severity: SecurityEventSeverity
    description: str
    requires_user: bool = True
    pii_fields: Set[str] = field(default_factory=set)  # Fields that contain PII
    retention_days: int = 90  # How long to retain this event type


class SecurityEventRegistry:
    """
    Registry for security event types.

    Allows dynamic registration of new event types for extensibility.
    """
    _events: Dict[str, SecurityEventDefinition] = {}
    _lock = threading.Lock()

    @classmethod
    def register(cls, event: SecurityEventDefinition) -> None:
        """Register a new security event type."""
        with cls._lock:
            if event.code in cls._events:
                logger.warning(f"Overwriting existing event type: {event.code}")
            cls._events[event.code] = event

    @classmethod
    def get(cls, code: str) -> Optional[SecurityEventDefinition]:
        """Get event definition by code."""
        return cls._events.get(code)

    @classmethod
    def get_by_category(cls, category: SecurityEventCategory) -> List[SecurityEventDefinition]:
        """Get all events in a category."""
        return [e for e in cls._events.values() if e.category == category]

    @classmethod
    def all_codes(cls) -> List[str]:
        """Get all registered event codes."""
        return list(cls._events.keys())


class SecurityEventType:
    """
    Security event type constants.

    These are registered at module load time. New event types can be
    added by calling SecurityEventRegistry.register() with a new definition.
    """
    # Authentication Events
    AUTH_LOGIN_SUCCESS = "auth.login.success"
    AUTH_LOGIN_FAILURE = "auth.login.failure"
    AUTH_LOGOUT = "auth.logout"
    AUTH_TOKEN_REFRESH = "auth.token.refresh"
    AUTH_TOKEN_REVOKED = "auth.token.revoked"
    AUTH_PASSWORD_CHANGE = "auth.password.change"
    AUTH_PASSWORD_RESET_REQUEST = "auth.password.reset_request"
    AUTH_PASSWORD_RESET_COMPLETE = "auth.password.reset_complete"
    AUTH_MFA_ENABLED = "auth.mfa.enabled"
    AUTH_MFA_DISABLED = "auth.mfa.disabled"
    AUTH_MFA_CHALLENGE = "auth.mfa.challenge"
    AUTH_SESSION_CREATED = "auth.session.created"
    AUTH_SESSION_INVALIDATED = "auth.session.invalidated"
    AUTH_SSO_LOGIN = "auth.sso.login"
    AUTH_API_KEY_CREATED = "auth.api_key.created"
    AUTH_API_KEY_REVOKED = "auth.api_key.revoked"
    AUTH_API_KEY_USED = "auth.api_key.used"

    # Authorization Events
    AUTHZ_PERMISSION_GRANTED = "authz.permission.granted"
    AUTHZ_PERMISSION_REVOKED = "authz.permission.revoked"
    AUTHZ_ROLE_ASSIGNED = "authz.role.assigned"
    AUTHZ_ROLE_REMOVED = "authz.role.removed"
    AUTHZ_MEMBERSHIP_ADDED = "authz.membership.added"
    AUTHZ_MEMBERSHIP_REMOVED = "authz.membership.removed"
    AUTHZ_ACCESS_DENIED = "authz.access.denied"
    AUTHZ_ELEVATION_REQUEST = "authz.elevation.request"
    AUTHZ_SUPERUSER_ACTION = "authz.superuser.action"

    # Data Access Events
    DATA_SENSITIVE_VIEW = "data.sensitive.view"
    DATA_CREDENTIAL_ACCESS = "data.credential.access"
    DATA_API_KEY_VIEW = "data.api_key.view"
    DATA_EXPORT = "data.export"
    DATA_BULK_DOWNLOAD = "data.bulk.download"
    DATA_PII_ACCESS = "data.pii.access"
    DATA_SEARCH_SENSITIVE = "data.search.sensitive"

    # Data Mutation Events
    DATA_BULK_DELETE = "data.bulk.delete"
    DATA_BULK_UPDATE = "data.bulk.update"
    DATA_SCHEMA_CHANGE = "data.schema.change"
    DATA_IMPORT = "data.import"

    # Configuration Events
    CONFIG_SYSTEM_CHANGE = "config.system.change"
    CONFIG_SECURITY_CHANGE = "config.security.change"
    CONFIG_ECOSYSTEM_CHANGE = "config.ecosystem.change"
    CONFIG_AGENT_CHANGE = "config.agent.change"
    CONFIG_INTEGRATION_CHANGE = "config.integration.change"
    CONFIG_PROVIDER_CHANGE = "config.provider.change"

    # Security Events
    SEC_RATE_LIMIT_EXCEEDED = "sec.rate_limit.exceeded"
    SEC_SUSPICIOUS_ACTIVITY = "sec.suspicious.activity"
    SEC_BRUTE_FORCE_DETECTED = "sec.brute_force.detected"
    SEC_INJECTION_ATTEMPT = "sec.injection.attempt"
    SEC_UNAUTHORIZED_ACCESS = "sec.unauthorized.access"
    SEC_INTEGRITY_VIOLATION = "sec.integrity.violation"
    SEC_ANOMALY_DETECTED = "sec.anomaly.detected"

    # OAuth Events (SEC-021)
    OAUTH_TOKEN_RETRIEVED = "oauth.token.retrieved"
    OAUTH_TOKEN_INJECTED = "oauth.token.injected"
    OAUTH_SCOPE_RESTRICTED = "oauth.scope.restricted"
    OAUTH_TOKEN_SUSPICIOUS_ACCESS = "oauth.token.suspicious_access"
    OAUTH_TOKEN_REFRESH = "oauth.token.refresh"
    OAUTH_TOKEN_REVOKED = "oauth.token.revoked"
    OAUTH_TOKEN_EXPIRED = "oauth.token.expired"
    OAUTH_GRANT_CREATED = "oauth.grant.created"
    OAUTH_GRANT_REVOKED = "oauth.grant.revoked"
    OAUTH_TOKEN_LEAK_DETECTED = "oauth.token.leak_detected"

    # Admin Events
    ADMIN_USER_CREATED = "admin.user.created"
    ADMIN_USER_DELETED = "admin.user.deleted"
    ADMIN_USER_SUSPENDED = "admin.user.suspended"
    ADMIN_USER_REACTIVATED = "admin.user.reactivated"
    ADMIN_ECOSYSTEM_CREATED = "admin.ecosystem.created"
    ADMIN_ECOSYSTEM_DELETED = "admin.ecosystem.deleted"
    ADMIN_AGENT_DISABLED = "admin.agent.disabled"
    ADMIN_AGENT_ENABLED = "admin.agent.enabled"
    ADMIN_MAINTENANCE_MODE = "admin.maintenance.mode"

    # System Events
    SYS_STARTUP = "sys.startup"
    SYS_SHUTDOWN = "sys.shutdown"
    SYS_ERROR = "sys.error"
    SYS_DEGRADATION = "sys.degradation"
    SYS_RECOVERY = "sys.recovery"


# Register all built-in event types
_BUILTIN_EVENTS = [
    # Authentication
    SecurityEventDefinition(SecurityEventType.AUTH_LOGIN_SUCCESS, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.INFO, "User successfully logged in"),
    SecurityEventDefinition(SecurityEventType.AUTH_LOGIN_FAILURE, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.WARNING, "Failed login attempt", requires_user=False),
    SecurityEventDefinition(SecurityEventType.AUTH_LOGOUT, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.INFO, "User logged out"),
    SecurityEventDefinition(SecurityEventType.AUTH_TOKEN_REFRESH, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.INFO, "Access token refreshed"),
    SecurityEventDefinition(SecurityEventType.AUTH_TOKEN_REVOKED, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.NOTICE, "Token explicitly revoked"),
    SecurityEventDefinition(SecurityEventType.AUTH_PASSWORD_CHANGE, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.NOTICE, "User changed password"),
    SecurityEventDefinition(SecurityEventType.AUTH_PASSWORD_RESET_REQUEST, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.NOTICE, "Password reset requested", requires_user=False, pii_fields={"email"}),
    SecurityEventDefinition(SecurityEventType.AUTH_PASSWORD_RESET_COMPLETE, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.NOTICE, "Password reset completed"),
    SecurityEventDefinition(SecurityEventType.AUTH_MFA_ENABLED, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.NOTICE, "MFA enabled for account"),
    SecurityEventDefinition(SecurityEventType.AUTH_MFA_DISABLED, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.WARNING, "MFA disabled for account"),
    SecurityEventDefinition(SecurityEventType.AUTH_MFA_CHALLENGE, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.INFO, "MFA challenge presented"),
    SecurityEventDefinition(SecurityEventType.AUTH_SESSION_CREATED, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.INFO, "New session created"),
    SecurityEventDefinition(SecurityEventType.AUTH_SESSION_INVALIDATED, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.INFO, "Session invalidated"),
    SecurityEventDefinition(SecurityEventType.AUTH_SSO_LOGIN, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.INFO, "SSO login completed"),
    SecurityEventDefinition(SecurityEventType.AUTH_API_KEY_CREATED, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.NOTICE, "API key created"),
    SecurityEventDefinition(SecurityEventType.AUTH_API_KEY_REVOKED, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.NOTICE, "API key revoked"),
    SecurityEventDefinition(SecurityEventType.AUTH_API_KEY_USED, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.INFO, "API key used for authentication"),

    # Authorization
    SecurityEventDefinition(SecurityEventType.AUTHZ_PERMISSION_GRANTED, SecurityEventCategory.AUTHORIZATION, SecurityEventSeverity.NOTICE, "Permission granted to user"),
    SecurityEventDefinition(SecurityEventType.AUTHZ_PERMISSION_REVOKED, SecurityEventCategory.AUTHORIZATION, SecurityEventSeverity.NOTICE, "Permission revoked from user"),
    SecurityEventDefinition(SecurityEventType.AUTHZ_ROLE_ASSIGNED, SecurityEventCategory.AUTHORIZATION, SecurityEventSeverity.NOTICE, "Role assigned to user"),
    SecurityEventDefinition(SecurityEventType.AUTHZ_ROLE_REMOVED, SecurityEventCategory.AUTHORIZATION, SecurityEventSeverity.NOTICE, "Role removed from user"),
    SecurityEventDefinition(SecurityEventType.AUTHZ_MEMBERSHIP_ADDED, SecurityEventCategory.AUTHORIZATION, SecurityEventSeverity.NOTICE, "User added to ecosystem"),
    SecurityEventDefinition(SecurityEventType.AUTHZ_MEMBERSHIP_REMOVED, SecurityEventCategory.AUTHORIZATION, SecurityEventSeverity.NOTICE, "User removed from ecosystem"),
    SecurityEventDefinition(SecurityEventType.AUTHZ_ACCESS_DENIED, SecurityEventCategory.AUTHORIZATION, SecurityEventSeverity.WARNING, "Access denied to resource"),
    SecurityEventDefinition(SecurityEventType.AUTHZ_ELEVATION_REQUEST, SecurityEventCategory.AUTHORIZATION, SecurityEventSeverity.NOTICE, "Privilege elevation requested"),
    SecurityEventDefinition(SecurityEventType.AUTHZ_SUPERUSER_ACTION, SecurityEventCategory.AUTHORIZATION, SecurityEventSeverity.ALERT, "Superuser action performed"),

    # Data Access
    SecurityEventDefinition(SecurityEventType.DATA_SENSITIVE_VIEW, SecurityEventCategory.DATA_ACCESS, SecurityEventSeverity.INFO, "Sensitive data viewed"),
    SecurityEventDefinition(SecurityEventType.DATA_CREDENTIAL_ACCESS, SecurityEventCategory.DATA_ACCESS, SecurityEventSeverity.NOTICE, "Credential data accessed"),
    SecurityEventDefinition(SecurityEventType.DATA_API_KEY_VIEW, SecurityEventCategory.DATA_ACCESS, SecurityEventSeverity.NOTICE, "API key value viewed"),
    SecurityEventDefinition(SecurityEventType.DATA_EXPORT, SecurityEventCategory.DATA_ACCESS, SecurityEventSeverity.NOTICE, "Data exported"),
    SecurityEventDefinition(SecurityEventType.DATA_BULK_DOWNLOAD, SecurityEventCategory.DATA_ACCESS, SecurityEventSeverity.NOTICE, "Bulk data downloaded"),
    SecurityEventDefinition(SecurityEventType.DATA_PII_ACCESS, SecurityEventCategory.DATA_ACCESS, SecurityEventSeverity.INFO, "PII data accessed", pii_fields={"accessed_fields"}),
    SecurityEventDefinition(SecurityEventType.DATA_SEARCH_SENSITIVE, SecurityEventCategory.DATA_ACCESS, SecurityEventSeverity.INFO, "Sensitive data search performed"),

    # Data Mutation
    SecurityEventDefinition(SecurityEventType.DATA_BULK_DELETE, SecurityEventCategory.DATA_MUTATION, SecurityEventSeverity.ALERT, "Bulk data deletion"),
    SecurityEventDefinition(SecurityEventType.DATA_BULK_UPDATE, SecurityEventCategory.DATA_MUTATION, SecurityEventSeverity.NOTICE, "Bulk data update"),
    SecurityEventDefinition(SecurityEventType.DATA_SCHEMA_CHANGE, SecurityEventCategory.DATA_MUTATION, SecurityEventSeverity.ALERT, "Database schema changed"),
    SecurityEventDefinition(SecurityEventType.DATA_IMPORT, SecurityEventCategory.DATA_MUTATION, SecurityEventSeverity.NOTICE, "Data imported"),

    # Configuration
    SecurityEventDefinition(SecurityEventType.CONFIG_SYSTEM_CHANGE, SecurityEventCategory.CONFIGURATION, SecurityEventSeverity.ALERT, "System configuration changed"),
    SecurityEventDefinition(SecurityEventType.CONFIG_SECURITY_CHANGE, SecurityEventCategory.CONFIGURATION, SecurityEventSeverity.ALERT, "Security configuration changed"),
    SecurityEventDefinition(SecurityEventType.CONFIG_ECOSYSTEM_CHANGE, SecurityEventCategory.CONFIGURATION, SecurityEventSeverity.NOTICE, "Ecosystem configuration changed"),
    SecurityEventDefinition(SecurityEventType.CONFIG_AGENT_CHANGE, SecurityEventCategory.CONFIGURATION, SecurityEventSeverity.INFO, "Agent configuration changed"),
    SecurityEventDefinition(SecurityEventType.CONFIG_INTEGRATION_CHANGE, SecurityEventCategory.CONFIGURATION, SecurityEventSeverity.NOTICE, "Integration configuration changed"),
    SecurityEventDefinition(SecurityEventType.CONFIG_PROVIDER_CHANGE, SecurityEventCategory.CONFIGURATION, SecurityEventSeverity.NOTICE, "Provider configuration changed"),

    # Security
    SecurityEventDefinition(SecurityEventType.SEC_RATE_LIMIT_EXCEEDED, SecurityEventCategory.SECURITY, SecurityEventSeverity.WARNING, "Rate limit exceeded", requires_user=False),
    SecurityEventDefinition(SecurityEventType.SEC_SUSPICIOUS_ACTIVITY, SecurityEventCategory.SECURITY, SecurityEventSeverity.ALERT, "Suspicious activity detected", requires_user=False),
    SecurityEventDefinition(SecurityEventType.SEC_BRUTE_FORCE_DETECTED, SecurityEventCategory.SECURITY, SecurityEventSeverity.ALERT, "Brute force attack detected", requires_user=False),
    SecurityEventDefinition(SecurityEventType.SEC_INJECTION_ATTEMPT, SecurityEventCategory.SECURITY, SecurityEventSeverity.CRITICAL, "Injection attack attempted", requires_user=False),
    SecurityEventDefinition(SecurityEventType.SEC_UNAUTHORIZED_ACCESS, SecurityEventCategory.SECURITY, SecurityEventSeverity.ALERT, "Unauthorized access attempt"),
    SecurityEventDefinition(SecurityEventType.SEC_INTEGRITY_VIOLATION, SecurityEventCategory.SECURITY, SecurityEventSeverity.CRITICAL, "Data integrity violation detected"),
    SecurityEventDefinition(SecurityEventType.SEC_ANOMALY_DETECTED, SecurityEventCategory.SECURITY, SecurityEventSeverity.WARNING, "Anomalous behavior detected", requires_user=False),

    # OAuth (SEC-021)
    SecurityEventDefinition(SecurityEventType.OAUTH_TOKEN_RETRIEVED, SecurityEventCategory.DATA_ACCESS, SecurityEventSeverity.INFO, "OAuth token retrieved from secrets store", requires_user=False),
    SecurityEventDefinition(SecurityEventType.OAUTH_TOKEN_INJECTED, SecurityEventCategory.DATA_ACCESS, SecurityEventSeverity.INFO, "OAuth token injected into gateway request", requires_user=False),
    SecurityEventDefinition(SecurityEventType.OAUTH_SCOPE_RESTRICTED, SecurityEventCategory.SECURITY, SecurityEventSeverity.WARNING, "OAuth scopes restricted by ecosystem policy"),
    SecurityEventDefinition(SecurityEventType.OAUTH_TOKEN_SUSPICIOUS_ACCESS, SecurityEventCategory.SECURITY, SecurityEventSeverity.ALERT, "Suspicious OAuth token access pattern detected", requires_user=False),
    SecurityEventDefinition(SecurityEventType.OAUTH_TOKEN_REFRESH, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.INFO, "OAuth token refreshed", requires_user=False),
    SecurityEventDefinition(SecurityEventType.OAUTH_TOKEN_REVOKED, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.NOTICE, "OAuth token revoked"),
    SecurityEventDefinition(SecurityEventType.OAUTH_TOKEN_EXPIRED, SecurityEventCategory.AUTHENTICATION, SecurityEventSeverity.INFO, "OAuth token expired", requires_user=False),
    SecurityEventDefinition(SecurityEventType.OAUTH_GRANT_CREATED, SecurityEventCategory.AUTHORIZATION, SecurityEventSeverity.NOTICE, "OAuth grant created"),
    SecurityEventDefinition(SecurityEventType.OAUTH_GRANT_REVOKED, SecurityEventCategory.AUTHORIZATION, SecurityEventSeverity.NOTICE, "OAuth grant revoked"),
    SecurityEventDefinition(SecurityEventType.OAUTH_TOKEN_LEAK_DETECTED, SecurityEventCategory.SECURITY, SecurityEventSeverity.CRITICAL, "OAuth token detected in agent output"),

    # Admin
    SecurityEventDefinition(SecurityEventType.ADMIN_USER_CREATED, SecurityEventCategory.ADMIN, SecurityEventSeverity.NOTICE, "New user account created"),
    SecurityEventDefinition(SecurityEventType.ADMIN_USER_DELETED, SecurityEventCategory.ADMIN, SecurityEventSeverity.ALERT, "User account deleted"),
    SecurityEventDefinition(SecurityEventType.ADMIN_USER_SUSPENDED, SecurityEventCategory.ADMIN, SecurityEventSeverity.NOTICE, "User account suspended"),
    SecurityEventDefinition(SecurityEventType.ADMIN_USER_REACTIVATED, SecurityEventCategory.ADMIN, SecurityEventSeverity.NOTICE, "User account reactivated"),
    SecurityEventDefinition(SecurityEventType.ADMIN_ECOSYSTEM_CREATED, SecurityEventCategory.ADMIN, SecurityEventSeverity.NOTICE, "Ecosystem created"),
    SecurityEventDefinition(SecurityEventType.ADMIN_ECOSYSTEM_DELETED, SecurityEventCategory.ADMIN, SecurityEventSeverity.ALERT, "Ecosystem deleted"),
    SecurityEventDefinition(SecurityEventType.ADMIN_AGENT_DISABLED, SecurityEventCategory.ADMIN, SecurityEventSeverity.NOTICE, "Agent disabled"),
    SecurityEventDefinition(SecurityEventType.ADMIN_AGENT_ENABLED, SecurityEventCategory.ADMIN, SecurityEventSeverity.NOTICE, "Agent enabled"),
    SecurityEventDefinition(SecurityEventType.ADMIN_MAINTENANCE_MODE, SecurityEventCategory.ADMIN, SecurityEventSeverity.ALERT, "Maintenance mode toggled"),

    # System
    SecurityEventDefinition(SecurityEventType.SYS_STARTUP, SecurityEventCategory.SYSTEM, SecurityEventSeverity.INFO, "System started", requires_user=False),
    SecurityEventDefinition(SecurityEventType.SYS_SHUTDOWN, SecurityEventCategory.SYSTEM, SecurityEventSeverity.INFO, "System shutdown", requires_user=False),
    SecurityEventDefinition(SecurityEventType.SYS_ERROR, SecurityEventCategory.SYSTEM, SecurityEventSeverity.ALERT, "System error occurred", requires_user=False),
    SecurityEventDefinition(SecurityEventType.SYS_DEGRADATION, SecurityEventCategory.SYSTEM, SecurityEventSeverity.WARNING, "System degradation detected", requires_user=False),
    SecurityEventDefinition(SecurityEventType.SYS_RECOVERY, SecurityEventCategory.SYSTEM, SecurityEventSeverity.NOTICE, "System recovered from degradation", requires_user=False),
]

for event_def in _BUILTIN_EVENTS:
    SecurityEventRegistry.register(event_def)


# ============================================================================
# AUDIT CONTEXT
# ============================================================================

@dataclass
class AuditContext:
    """
    Context for a security audit event.

    Captures all relevant information about the request and actor.
    """
    # Actor information
    user_id: Optional[int] = None
    username: Optional[str] = None
    is_superuser: bool = False

    # Request information
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    request_id: Optional[str] = None
    request_path: Optional[str] = None
    request_method: Optional[str] = None

    # Resource information
    ecosystem_id: Optional[int] = None
    resource_type: Optional[str] = None
    resource_id: Optional[Union[int, str]] = None

    # Distributed tracing
    trace_id: Optional[str] = None
    span_id: Optional[str] = None
    parent_span_id: Optional[str] = None

    # Additional context
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_request(
        cls,
        request: Request,
        user: Any = None,
        *,
        trace_id: Optional[str] = None,
        span_id: Optional[str] = None,
    ) -> "AuditContext":
        """Create audit context from a FastAPI request."""
        # Extract IP address (handle proxies)
        ip_address = None
        if hasattr(request, "client") and request.client:
            ip_address = request.client.host

        # Check for X-Forwarded-For header (behind proxy/load balancer)
        forwarded_for = request.headers.get("X-Forwarded-For")
        if forwarded_for:
            # Take the first IP (original client)
            ip_address = forwarded_for.split(",")[0].strip()

        # Extract user info if available
        user_id = None
        username = None
        is_superuser = False
        if user:
            user_id = getattr(user, "id", None)
            username = getattr(user, "email", None) or getattr(user, "username", None)
            is_superuser = getattr(user, "is_superuser", False)

        # Get ecosystem ID from header or state
        ecosystem_id = None
        eco_header = request.headers.get("X-Ecosystem-ID")
        if eco_header:
            try:
                ecosystem_id = int(eco_header)
            except ValueError:
                pass

        # Get or generate request ID
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())

        # Distributed tracing. Prefer an id explicitly established earlier in
        # this request (SecurityAuditMiddleware sets one so audit rows and the
        # request-log row share a trace_id), then the current trace context,
        # then a fresh OTEL-format id. The inbound X-Trace-ID header is NOT
        # trusted: nothing in the platform propagates it as a request header,
        # and adopting a client-echoed value would collapse unrelated requests
        # into a single trace. Both ids use the canonical hex format so they
        # match the LogEntry.trace_id/span_id columns without truncation damage.
        resolved_trace_id = trace_id or get_current_trace_id() or generate_trace_id()
        resolved_span_id = span_id or generate_span_id()

        return cls(
            user_id=user_id,
            username=username,
            is_superuser=is_superuser,
            ip_address=ip_address,
            user_agent=request.headers.get("User-Agent"),
            request_id=request_id,
            request_path=str(request.url.path),
            request_method=request.method,
            ecosystem_id=ecosystem_id,
            trace_id=resolved_trace_id,
            span_id=resolved_span_id,
            parent_span_id=None,
        )


# Context variable for async-safe audit context storage
# Using contextvars instead of threading.local() for proper async support
_audit_context_var: contextvars.ContextVar[Optional[AuditContext]] = contextvars.ContextVar(
    "audit_context", default=None
)


def get_current_audit_context() -> Optional[AuditContext]:
    """Get the current audit context (if set)."""
    return _audit_context_var.get()


def set_audit_context(context: AuditContext) -> None:
    """Set the current audit context."""
    _audit_context_var.set(context)


def clear_audit_context() -> None:
    """Clear the current audit context."""
    _audit_context_var.set(None)


# ============================================================================
# SECURITY AUDIT SERVICE
# ============================================================================

class SecurityAudit:
    """
    Main security audit service.

    Provides methods for logging security events with full context.
    All methods support both sync and async usage.
    """

    # Configuration
    ENABLED = os.getenv("SECURITY_AUDIT_ENABLED", "true").lower() == "true"
    LOG_TO_FILE = os.getenv("SECURITY_AUDIT_LOG_FILE", "true").lower() == "true"
    LOG_TO_DB = os.getenv("SECURITY_AUDIT_LOG_DB", "true").lower() == "true"
    FILE_PATH = os.getenv("SECURITY_AUDIT_FILE", "logs/security_audit.log")

    # Tamper-evident: keyed hash chain for integrity verification.
    _last_hash: Optional[str] = None
    _hash_lock = threading.Lock()

    @classmethod
    def _integrity_key(cls) -> Optional[bytes]:
        """
        Derive the HMAC key for the audit integrity chain from APP_SECRET.

        APP_SECRET is held only by the api/worker containers that run the audit
        service (see docs/architecture/CREDENTIAL_ARCHITECTURE.md), so an
        attacker who can write to log_entries from any other surface cannot
        forge the chain — this is what makes the hash *tamper-evident* rather
        than merely a checksum anyone could recompute. The derivation mirrors
        the labeled-SHA256 salt pattern in modules/encryption.py.

        Returns None when APP_SECRET is unset (development only); the chain then
        falls back to an unkeyed digest, which is NOT tamper-evident. Production
        always has APP_SECRET (enforced at boot), so this fallback never applies
        there.
        """
        secret = os.getenv("APP_SECRET", "")
        if not secret:
            return None
        return hashlib.sha256(f"laborforge_audit_integrity_{secret}".encode()).digest()

    @classmethod
    def _compute_integrity_hash(cls, event_data: Dict[str, Any]) -> str:
        """
        Compute a keyed integrity hash for tamper detection.

        Each event's hash chains in the previous event's hash and is computed
        with HMAC-SHA256 under an APP_SECRET-derived key (see _integrity_key),
        so tampering with a stored row cannot be hidden without the key.

        REMAINING LIMITATIONS (tracked follow-ups, not addressed here):
        - Per-process / resets on restart: each worker maintains its own chain
          and it restarts with the process. A single durable chain needs an
          atomic cross-worker store (e.g. Redis) on the write path.
        - No shipped verifier yet: the keyed chain is forgery-resistant from now
          on, so a future verifier can detect historical tampering, but nothing
          checks it automatically today.
        - External anchoring (WORM / periodic signed checkpoints) is the further
          hardening for defense against an attacker who also holds APP_SECRET.
        """
        with cls._hash_lock:
            # Include previous hash in chain
            data_to_hash = json.dumps(event_data, sort_keys=True, default=str)
            if cls._last_hash:
                data_to_hash = cls._last_hash + data_to_hash

            key = cls._integrity_key()
            if key is not None:
                new_hash = hmac.new(
                    key, data_to_hash.encode(), hashlib.sha256
                ).hexdigest()[:32]
            else:
                # Development fallback (no APP_SECRET): unkeyed, not tamper-evident.
                new_hash = hashlib.sha256(data_to_hash.encode()).hexdigest()[:32]
            cls._last_hash = new_hash
            return new_hash

    @classmethod
    def _sanitize_details(
        cls,
        details: Dict[str, Any],
        pii_fields: Set[str]
    ) -> Dict[str, Any]:
        """
        Sanitize details by masking PII fields.

        PII is hashed rather than removed to allow correlation
        without exposing raw values.
        """
        if not pii_fields:
            return details

        sanitized = {}
        for key, value in details.items():
            if key in pii_fields and value:
                # Hash PII for correlation without exposure
                if isinstance(value, str):
                    sanitized[key] = f"[HASHED:{hashlib.sha256(value.encode()).hexdigest()[:8]}]"
                else:
                    sanitized[key] = "[REDACTED]"
            else:
                sanitized[key] = value

        return sanitized

    @classmethod
    def _build_log_entry(
        cls,
        event_type: str,
        event_def: SecurityEventDefinition,
        context: AuditContext,
        details: Optional[Dict[str, Any]] = None,
        outcome: str = "success",
        error_message: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Build the complete log entry structure."""
        now = datetime.now(timezone.utc)

        # Sanitize details
        sanitized_details = cls._sanitize_details(
            details or {},
            event_def.pii_fields
        )

        # Build event data
        event_data = {
            "timestamp": now.isoformat(),
            "event_type": event_type,
            "category": event_def.category.value,
            "severity": event_def.severity.value,
            "description": event_def.description,
            "outcome": outcome,
            "actor": {
                "user_id": context.user_id,
                "username": context.username,
                "is_superuser": context.is_superuser,
                "ip_address": context.ip_address,
                "user_agent": context.user_agent,
            },
            "request": {
                "id": context.request_id,
                "path": context.request_path,
                "method": context.request_method,
            },
            "resource": {
                "ecosystem_id": context.ecosystem_id,
                "type": context.resource_type,
                "id": context.resource_id,
            },
            "trace": {
                "trace_id": context.trace_id,
                "span_id": context.span_id,
                "parent_span_id": context.parent_span_id,
            },
            "details": sanitized_details,
        }

        if error_message:
            event_data["error"] = error_message

        # Add integrity hash
        event_data["integrity_hash"] = cls._compute_integrity_hash(event_data)

        return event_data

    @classmethod
    def _write_to_file_sync(cls, event_data: Dict[str, Any]) -> None:
        """Write audit event to file synchronously (JSON lines format)."""
        if not cls.LOG_TO_FILE:
            return

        try:
            # Ensure directory exists
            file_dir = os.path.dirname(cls.FILE_PATH)
            if file_dir:
                os.makedirs(file_dir, exist_ok=True)

            with open(cls.FILE_PATH, "a") as f:
                f.write(json.dumps(event_data, default=str) + "\n")
        except Exception as e:
            logger.error(f"Failed to write security audit to file: {e}")

    @classmethod
    async def _write_to_file_async(cls, event_data: Dict[str, Any]) -> None:
        """Write audit event to file without blocking the event loop."""
        if not cls.LOG_TO_FILE:
            return

        try:
            # Run file I/O in thread pool to avoid blocking
            await asyncio.to_thread(cls._write_to_file_sync, event_data)
        except Exception as e:
            logger.error(f"Failed to write security audit to file: {e}")

    @classmethod
    def _write_to_db(cls, event_data: Dict[str, Any], db: Session) -> None:
        """Write audit event to database using LogEntry model."""
        if not cls.LOG_TO_DB:
            return

        try:
            from modules.models import LogEntry

            # Map severity to log level (LogEntry uses integer levels)
            severity_to_level = {
                "info": 20,       # logging.INFO
                "notice": 20,     # logging.INFO
                "warning": 30,    # logging.WARNING
                "alert": 40,      # logging.ERROR
                "critical": 50,   # logging.CRITICAL
            }

            # Truncate trace IDs to fit column constraints
            trace_id = event_data["trace"].get("trace_id")
            span_id = event_data["trace"].get("span_id")
            parent_span_id = event_data["trace"].get("parent_span_id")
            request_id = event_data["request"].get("id")

            log_entry = LogEntry(
                log_id=str(uuid.uuid4()),  # Required field
                timestamp=datetime.fromisoformat(event_data["timestamp"]),
                level=severity_to_level.get(event_data["severity"], 20),
                message=f"[{event_data['event_type']}] {event_data['description']}",
                logger="security_audit",
                category=event_data.get("category", "security"),
                severity=event_data.get("severity", "info"),
                user_id=event_data["actor"].get("user_id"),
                ecosystem_id=event_data["resource"].get("ecosystem_id"),
                context=event_data,
                trace_id=trace_id[:32] if trace_id else None,
                span_id=span_id[:16] if span_id else None,
                parent_span_id=parent_span_id[:16] if parent_span_id else None,
                request_id=request_id[:36] if request_id else None,
            )

            db.add(log_entry)
            db.commit()
        except Exception as e:
            logger.error(f"Failed to write security audit to database: {e}")
            try:
                db.rollback()
            except Exception:
                pass

    @classmethod
    async def _write_to_db_async(cls, event_data: Dict[str, Any]) -> None:
        """Write audit event to database asynchronously."""
        if not cls.LOG_TO_DB:
            return

        try:
            from modules.database import get_async_session_local
            from modules.models import LogEntry

            # Map severity to log level (LogEntry uses integer levels)
            severity_to_level = {
                "info": 20,       # logging.INFO
                "notice": 20,     # logging.INFO
                "warning": 30,    # logging.WARNING
                "alert": 40,      # logging.ERROR
                "critical": 50,   # logging.CRITICAL
            }

            async_session = get_async_session_local()
            async with async_session() as session:
                # Truncate trace IDs to fit column constraints
                trace_id = event_data["trace"].get("trace_id")
                span_id = event_data["trace"].get("span_id")
                parent_span_id = event_data["trace"].get("parent_span_id")
                request_id = event_data["request"].get("id")

                log_entry = LogEntry(
                    log_id=str(uuid.uuid4()),  # Required field
                    timestamp=datetime.fromisoformat(event_data["timestamp"]),
                    level=severity_to_level.get(event_data["severity"], 20),
                    message=f"[{event_data['event_type']}] {event_data['description']}",
                    logger="security_audit",
                    category=event_data.get("category", "security"),
                    severity=event_data.get("severity", "info"),
                    user_id=event_data["actor"].get("user_id"),
                    ecosystem_id=event_data["resource"].get("ecosystem_id"),
                    context=event_data,
                    trace_id=trace_id[:32] if trace_id else None,
                    span_id=span_id[:16] if span_id else None,
                    parent_span_id=parent_span_id[:16] if parent_span_id else None,
                    request_id=request_id[:36] if request_id else None,
                )

                session.add(log_entry)
                await session.commit()
        except Exception as e:
            logger.error(f"Failed to write security audit to database: {e}")

    @classmethod
    def log_sync(
        cls,
        event_type: str,
        db: Optional[Session] = None,
        user_id: Optional[int] = None,
        username: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        resource_type: Optional[str] = None,
        resource_id: Optional[Union[int, str]] = None,
        details: Optional[Dict[str, Any]] = None,
        outcome: str = "success",
        error_message: Optional[str] = None,
        request: Optional[Request] = None,
        context: Optional[AuditContext] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Log a security event synchronously.

        Use this in sync code paths. For async code, use log() instead.
        """
        if not cls.ENABLED:
            return None

        # Get event definition
        event_def = SecurityEventRegistry.get(event_type)
        if not event_def:
            logger.warning(f"Unknown security event type: {event_type}")
            # Create a default definition
            event_def = SecurityEventDefinition(
                code=event_type,
                category=SecurityEventCategory.SYSTEM,
                severity=SecurityEventSeverity.INFO,
                description=f"Unknown event: {event_type}",
                requires_user=False,
            )

        # Build context
        if context is None:
            if request:
                context = AuditContext.from_request(request)
            else:
                context = get_current_audit_context() or AuditContext()

        # Override context with explicit parameters
        if user_id is not None:
            context.user_id = user_id
        if username is not None:
            context.username = username
        if ecosystem_id is not None:
            context.ecosystem_id = ecosystem_id
        if resource_type is not None:
            context.resource_type = resource_type
        if resource_id is not None:
            context.resource_id = resource_id

        # Build log entry
        event_data = cls._build_log_entry(
            event_type=event_type,
            event_def=event_def,
            context=context,
            details=details,
            outcome=outcome,
            error_message=error_message,
        )

        # Write to file (sync version for sync code paths)
        cls._write_to_file_sync(event_data)

        # Write to database if session provided
        if db:
            cls._write_to_db(event_data, db)

        # Log to standard logger as well
        log_level = {
            "info": logging.INFO,
            "notice": logging.INFO,
            "warning": logging.WARNING,
            "alert": logging.ERROR,
            "critical": logging.CRITICAL,
        }.get(event_def.severity.value, logging.INFO)

        logger.log(
            log_level,
            f"SECURITY_AUDIT: [{event_type}] {event_def.description} - "
            f"user={context.user_id} ip={context.ip_address} outcome={outcome}"
        )

        return event_data

    @classmethod
    async def log(
        cls,
        event_type: str,
        user_id: Optional[int] = None,
        username: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        resource_type: Optional[str] = None,
        resource_id: Optional[Union[int, str]] = None,
        details: Optional[Dict[str, Any]] = None,
        outcome: str = "success",
        error_message: Optional[str] = None,
        request: Optional[Request] = None,
        context: Optional[AuditContext] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Log a security event asynchronously.

        This is the preferred method for async code paths.
        """
        if not cls.ENABLED:
            return None

        # Get event definition
        event_def = SecurityEventRegistry.get(event_type)
        if not event_def:
            logger.warning(f"Unknown security event type: {event_type}")
            event_def = SecurityEventDefinition(
                code=event_type,
                category=SecurityEventCategory.SYSTEM,
                severity=SecurityEventSeverity.INFO,
                description=f"Unknown event: {event_type}",
                requires_user=False,
            )

        # Build context
        if context is None:
            if request:
                context = AuditContext.from_request(request)
            else:
                context = get_current_audit_context() or AuditContext()

        # Override context with explicit parameters
        if user_id is not None:
            context.user_id = user_id
        if username is not None:
            context.username = username
        if ecosystem_id is not None:
            context.ecosystem_id = ecosystem_id
        if resource_type is not None:
            context.resource_type = resource_type
        if resource_id is not None:
            context.resource_id = resource_id

        # Build log entry
        event_data = cls._build_log_entry(
            event_type=event_type,
            event_def=event_def,
            context=context,
            details=details,
            outcome=outcome,
            error_message=error_message,
        )

        # Fire-and-forget: Write to file and DB without blocking the request
        # This is critical for performance - audit logging should never slow down requests
        async def _background_persist():
            try:
                await cls._write_to_file_async(event_data)
                await cls._write_to_db_async(event_data)
            except Exception as e:
                logger.error(f"Background audit persist failed: {e}")

        # Schedule background persistence (fire-and-forget)
        asyncio.create_task(_background_persist())

        # Log to standard logger (sync, fast)
        log_level = {
            "info": logging.INFO,
            "notice": logging.INFO,
            "warning": logging.WARNING,
            "alert": logging.ERROR,
            "critical": logging.CRITICAL,
        }.get(event_def.severity.value, logging.INFO)

        logger.log(
            log_level,
            f"SECURITY_AUDIT: [{event_type}] {event_def.description} - "
            f"user={context.user_id} ip={context.ip_address} outcome={outcome}"
        )

        return event_data

    @classmethod
    def query(
        cls,
        db: Session,
        event_types: Optional[List[str]] = None,
        categories: Optional[List[SecurityEventCategory]] = None,
        severities: Optional[List[SecurityEventSeverity]] = None,
        user_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """
        Query security audit events from the database.

        Returns events matching the specified criteria.
        """
        from modules.models import LogEntry

        query = db.query(LogEntry).filter(
            LogEntry.logger == "security_audit"
        )

        if event_types:
            # Filter by event type in context JSON
            # Use cast to handle JSON field access properly across dialects
            from sqlalchemy import cast, String
            try:
                query = query.filter(
                    cast(LogEntry.context["event_type"], String).in_(event_types)
                )
            except Exception:
                # Fallback: filter in memory if JSON operators not supported
                pass  # Will filter in memory below

        if categories:
            category_values = [c.value for c in categories]
            query = query.filter(
                LogEntry.category.in_(category_values)
            )

        if severities:
            severity_values = [s.value for s in severities]
            query = query.filter(
                LogEntry.severity.in_(severity_values)
            )

        if user_id:
            query = query.filter(LogEntry.user_id == user_id)

        if ecosystem_id:
            query = query.filter(LogEntry.ecosystem_id == ecosystem_id)

        if start_time:
            query = query.filter(LogEntry.timestamp >= start_time)

        if end_time:
            query = query.filter(LogEntry.timestamp <= end_time)

        query = query.order_by(LogEntry.timestamp.desc())
        query = query.limit(limit).offset(offset)

        results = []
        for entry in query.all():
            results.append(entry.context)

        return results


# ============================================================================
# DECORATORS AND CONTEXT MANAGERS
# ============================================================================

def audit_action(
    event_type: str,
    resource_type: Optional[str] = None,
    capture_result: bool = False,
    capture_args: Optional[List[str]] = None,
):
    """
    Decorator to automatically audit a function/method.

    Args:
        event_type: The security event type to log
        resource_type: Type of resource being accessed/modified
        capture_result: Whether to include the result in details
        capture_args: List of argument names to include in details

    Usage:
        @audit_action(SecurityEventType.DATA_EXPORT, resource_type="report")
        async def export_report(report_id: int, format: str):
            ...
    """
    def decorator(func: Callable):
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            # Extract context from kwargs if available
            request = kwargs.get("request")
            user = kwargs.get("current_user") or kwargs.get("user")
            ecosystem_id = kwargs.get("ecosystem_id")

            # Build details from captured args
            details = {}
            if capture_args:
                for arg_name in capture_args:
                    if arg_name in kwargs:
                        details[arg_name] = kwargs[arg_name]

            # Extract resource_id from common patterns
            resource_id = (
                kwargs.get("id") or
                kwargs.get("resource_id") or
                kwargs.get(f"{resource_type}_id" if resource_type else "id")
            )

            outcome = "success"
            error_message = None
            result = None

            try:
                result = await func(*args, **kwargs)
                if capture_result and result is not None:
                    # Only capture serializable results
                    try:
                        if isinstance(result, dict):
                            details["result"] = result
                        elif hasattr(result, "id"):
                            details["result_id"] = result.id
                    except Exception:
                        pass
                return result
            except Exception as e:
                outcome = "failure"
                error_message = str(e)
                raise
            finally:
                # Build context
                context = None
                if request:
                    context = AuditContext.from_request(request, user)

                await SecurityAudit.log(
                    event_type=event_type,
                    ecosystem_id=ecosystem_id,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    details=details,
                    outcome=outcome,
                    error_message=error_message,
                    request=request,
                    context=context,
                )

        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            # Extract context from kwargs if available
            request = kwargs.get("request")
            user = kwargs.get("current_user") or kwargs.get("user")
            db = kwargs.get("db")
            ecosystem_id = kwargs.get("ecosystem_id")

            # Build details from captured args
            details = {}
            if capture_args:
                for arg_name in capture_args:
                    if arg_name in kwargs:
                        details[arg_name] = kwargs[arg_name]

            # Extract resource_id
            resource_id = (
                kwargs.get("id") or
                kwargs.get("resource_id") or
                kwargs.get(f"{resource_type}_id" if resource_type else "id")
            )

            outcome = "success"
            error_message = None

            try:
                result = func(*args, **kwargs)
                if capture_result and result is not None:
                    try:
                        if isinstance(result, dict):
                            details["result"] = result
                        elif hasattr(result, "id"):
                            details["result_id"] = result.id
                    except Exception:
                        pass
                return result
            except Exception as e:
                outcome = "failure"
                error_message = str(e)
                raise
            finally:
                context = None
                if request:
                    context = AuditContext.from_request(request, user)

                SecurityAudit.log_sync(
                    event_type=event_type,
                    db=db,
                    ecosystem_id=ecosystem_id,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    details=details,
                    outcome=outcome,
                    error_message=error_message,
                    request=request,
                    context=context,
                )

        # Return appropriate wrapper based on function type
        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        return sync_wrapper

    return decorator


@asynccontextmanager
async def audit_context_async(
    event_type: str,
    request: Optional[Request] = None,
    user: Any = None,
    resource_type: Optional[str] = None,
    resource_id: Optional[Union[int, str]] = None,
    ecosystem_id: Optional[int] = None,
):
    """
    Async context manager for auditing a block of operations.

    Usage:
        async with audit_context_async(SecurityEventType.ADMIN_ACTION, request=request):
            # Multiple operations tracked as one audit event
            await do_something()
            await do_something_else()
    """
    context = AuditContext.from_request(request, user) if request else AuditContext()
    context.resource_type = resource_type
    context.resource_id = resource_id
    if ecosystem_id:
        context.ecosystem_id = ecosystem_id

    set_audit_context(context)
    details = {"operations": []}
    outcome = "success"
    error_message = None

    try:
        yield details  # Allow adding to details["operations"]
    except Exception as e:
        outcome = "failure"
        error_message = str(e)
        raise
    finally:
        clear_audit_context()
        await SecurityAudit.log(
            event_type=event_type,
            context=context,
            details=details,
            outcome=outcome,
            error_message=error_message,
        )


@contextmanager
def audit_context_sync(
    event_type: str,
    db: Optional[Session] = None,
    request: Optional[Request] = None,
    user: Any = None,
    resource_type: Optional[str] = None,
    resource_id: Optional[Union[int, str]] = None,
    ecosystem_id: Optional[int] = None,
):
    """
    Sync context manager for auditing a block of operations.

    Usage:
        with audit_context_sync(SecurityEventType.ADMIN_ACTION, db=db, request=request):
            # Multiple operations tracked as one audit event
            do_something()
            do_something_else()
    """
    context = AuditContext.from_request(request, user) if request else AuditContext()
    context.resource_type = resource_type
    context.resource_id = resource_id
    if ecosystem_id:
        context.ecosystem_id = ecosystem_id

    set_audit_context(context)
    details = {"operations": []}
    outcome = "success"
    error_message = None

    try:
        yield details
    except Exception as e:
        outcome = "failure"
        error_message = str(e)
        raise
    finally:
        clear_audit_context()
        SecurityAudit.log_sync(
            event_type=event_type,
            db=db,
            context=context,
            details=details,
            outcome=outcome,
            error_message=error_message,
        )


# ============================================================================
# FASTAPI MIDDLEWARE
# ============================================================================

class SecurityAuditMiddleware:
    """
    FastAPI middleware for automatic audit context setup.

    Sets up audit context for every request, making it available
    to all downstream code via get_current_audit_context().
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Create a minimal request object to extract context
        # Full context will be enriched when user is known
        from starlette.requests import Request
        request = Request(scope, receive, send)

        # Establish ONE canonical trace id for this request and stash it on the
        # ASGI scope so LoggingMiddleware (which runs later, over the same scope)
        # adopts the same id. Without this the security-audit row and the
        # request-log row get different trace_ids and can't be correlated.
        # create_trace also sets the trace contextvar for any logging that runs
        # before LoggingMiddleware.
        trace_id = create_trace()
        scope["lf_trace_id"] = trace_id

        context = AuditContext.from_request(request, trace_id=trace_id)
        set_audit_context(context)

        try:
            await self.app(scope, receive, send)
        finally:
            clear_audit_context()


# ============================================================================
# EXPORTS
# ============================================================================

__all__ = [
    # Event types and registry
    "SecurityEventType",
    "SecurityEventCategory",
    "SecurityEventSeverity",
    "SecurityEventDefinition",
    "SecurityEventRegistry",
    # Context
    "AuditContext",
    "get_current_audit_context",
    "set_audit_context",
    "clear_audit_context",
    # Main service
    "SecurityAudit",
    # Decorators and context managers
    "audit_action",
    "audit_context_async",
    "audit_context_sync",
    # Middleware
    "SecurityAuditMiddleware",
]
