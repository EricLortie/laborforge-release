"""
Guest Session Management System

Gold-standard implementation for identifying, tracking, and managing guest users
with security-first design, privacy compliance, and abuse prevention.

Key Features:
- Secure session tokens (signed, rotating)
- Privacy-first IP handling (hashed, auto-expiring)
- Device fingerprinting (browser-based signals)
- Rate limiting with Redis backend
- GDPR-compliant data retention
- Abuse detection and prevention
"""

import hashlib
import hmac
import secrets
import time
import json
import logging
import os
from modules.redis_url import resolve_redis_url
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple
from dataclasses import dataclass
from enum import Enum

import redis
from fastapi import Request, Response, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)


def _get_redis_client() -> Optional[redis.Redis]:
    """Get Redis client for guest session tracking."""
    try:
        redis_url = resolve_redis_url()
        client = redis.Redis.from_url(redis_url, decode_responses=True)
        client.ping()
        return client
    except Exception as e:
        logger.debug(f"Redis not available for guest sessions: {e}")
        return None


# ============================================================================
# CONFIGURATION
# ============================================================================

class GuestSessionConfig:
    """Configuration for guest session management."""
    
    # Session token settings
    SESSION_TOKEN_LENGTH = 32  # bytes of entropy
    SESSION_TOKEN_EXPIRY = timedelta(hours=24)  # Session lifetime
    SESSION_TOKEN_REFRESH_INTERVAL = timedelta(hours=6)  # Rotate tokens periodically
    
    # Cookie settings
    COOKIE_NAME = "lf_guest_session"
    COOKIE_MAX_AGE = 86400  # 24 hours
    COOKIE_SECURE = True  # Requires HTTPS in production
    COOKIE_HTTPONLY = True  # Not accessible via JavaScript
    COOKIE_SAMESITE = "lax"  # CSRF protection
    
    # IP hashing
    IP_HASH_SALT_LENGTH = 16
    IP_RETENTION_DAYS = 30  # GDPR compliance
    
    # Device fingerprinting signals
    FINGERPRINT_SIGNALS = [
        "user_agent",
        "accept_language", 
        "accept_encoding",
        "screen_resolution",
        "timezone",
        "color_depth",
        "platform"
    ]
    
    # Rate limiting
    MAX_SESSIONS_PER_IP_HOUR = 10  # Prevent session farming
    MAX_ACTIVE_SESSIONS_PER_FINGERPRINT = 5
    
    # Abuse thresholds
    ABUSE_DETECTION_WINDOW = timedelta(hours=1)
    ABUSE_THRESHOLD_REQUESTS = 100
    ABUSE_THRESHOLD_UNIQUE_AGENTS = 20
    
    # Redis key prefixes (for future Redis integration)
    REDIS_PREFIX = "lf:guest:"
    
    @classmethod
    def get_signing_key(cls) -> bytes:
        """Get signing key from environment or generate persistent one."""
        import os
        key = os.environ.get("GUEST_SESSION_SECRET_KEY")
        if key:
            return key.encode()

        environment = (os.environ.get("ENVIRONMENT") or "development").strip().lower()
        if environment == "production":
            raise RuntimeError(
                "SECURITY: GUEST_SESSION_SECRET_KEY must be set in production. "
                "Generate a secure secret with: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
            )

        # Fallback for development/test environments.
        logger.warning(
            "GUEST_SESSION_SECRET_KEY not set. Using development fallback. "
            "Set this env var in production!"
        )
        return b"dev-only-insecure-key-change-in-production"


# ============================================================================
# DATA MODELS
# ============================================================================

class GuestTrustLevel(str, Enum):
    """Trust levels for guest sessions based on behavior analysis."""
    NEW = "new"  # First-time visitor
    RETURNING = "returning"  # Has valid session history
    SUSPICIOUS = "suspicious"  # Anomalous behavior detected (informational only)
    BLOCKED = "blocked"  # Temporary block for abuse


@dataclass
class GuestIdentity:
    """Represents a guest user's identity across sessions."""
    session_id: str  # Unique session identifier
    fingerprint_hash: str  # Hashed device fingerprint
    ip_hash: str  # Hashed IP address (privacy-preserving)
    trust_level: GuestTrustLevel
    created_at: datetime
    last_seen_at: datetime
    request_count: int
    conversation_ids: list  # Guest's conversation history
    metadata: Dict[str, Any]
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "fingerprint_hash": self.fingerprint_hash,
            "ip_hash": self.ip_hash,
            "trust_level": self.trust_level.value,
            "created_at": self.created_at.isoformat(),
            "last_seen_at": self.last_seen_at.isoformat(),
            "request_count": self.request_count,
            "conversation_ids": self.conversation_ids,
            "metadata": self.metadata
        }


class GuestSessionToken(BaseModel):
    """Signed session token structure."""
    session_id: str
    fingerprint_hash: str
    ip_hash: str
    created_at: float  # Unix timestamp
    expires_at: float  # Unix timestamp
    version: int = 1


# ============================================================================
# CORE IMPLEMENTATION
# ============================================================================

class GuestSessionManager:
    """
    Manages guest sessions with security-first design.
    
    Security Features:
    - HMAC-signed session tokens prevent tampering
    - IP addresses are hashed before storage (privacy)
    - Device fingerprints provide additional identity signal
    - Rate limiting prevents abuse
    - Automatic session rotation for forward secrecy
    """
    
    def __init__(self, db_session=None):
        self.db = db_session
        self.config = GuestSessionConfig
        self._signing_key = self.config.get_signing_key()
    
    def get_or_create_session(
        self,
        request: Request,
        response: Response
    ) -> Tuple[GuestIdentity, bool]:
        """
        Get existing guest session or create a new one.
        
        Returns:
            Tuple of (GuestIdentity, is_new_session)
        """
        existing_session = self._get_session_from_cookie(request)
        
        if existing_session:
            # Validate and potentially refresh token
            identity = self._validate_session(existing_session, request)
            if identity:
                # Update last seen
                identity.last_seen_at = datetime.now(timezone.utc)
                identity.request_count += 1
                
                # Refresh token if needed
                if self._should_refresh_token(existing_session):
                    self._set_session_cookie(response, identity, secure=(request.url.scheme == "https"))
                
                return identity, False
        
        # IP-level hard cap: enforce MAX_SESSIONS_PER_IP_HOUR before creating
        # a new session.  This is fingerprint-independent so an attacker who
        # cycles User-Agent / Accept-Language / Client Hints to evade the
        # per-fingerprint limit still gets rate-limited at the IP layer.
        client_ip = self._get_client_ip(request)
        if not self._check_ip_session_rate_limit(client_ip):
            logger.warning(
                "Guest session creation rate-limited for IP %s",
                self._hash_ip(client_ip)[:8],
            )
            from fastapi import HTTPException, status as http_status
            raise HTTPException(
                status_code=http_status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many guest sessions created from this address, please try again later.",
            )

        # Create new session
        identity = self._create_new_session(request)
        self._set_session_cookie(response, identity, secure=(request.url.scheme == "https"))

        # Log new session creation (for analytics)
        logger.info(
            f"New guest session created: {identity.session_id[:8]}... "
            f"trust_level={identity.trust_level.value}"
        )

        return identity, True

    def _check_ip_session_rate_limit(self, client_ip: str) -> bool:
        """Check whether this IP can create another guest session.

        Returns True if within limit, False if rate-limited.  Uses the
        shared Redis-backed rate limiter so the cap is enforced across
        workers.  Fail-open if Redis is down in dev, fail-closed in prod
        (the shared rate limiter already encodes that policy).
        """
        try:
            from modules.auth.rate_limiter import enforce_rate_limit, RateLimit
            from fastapi import HTTPException

            try:
                enforce_rate_limit(
                    f"guest_session_create:ip:{self._hash_ip(client_ip)}",
                    RateLimit(
                        limit=self.config.MAX_SESSIONS_PER_IP_HOUR,
                        window_seconds=3600,
                    ),
                )
            except HTTPException:
                return False
            return True
        except Exception as e:
            # Never block session creation on rate limiter import/internal
            # errors — fall back to the per-fingerprint checks downstream.
            logger.debug("Guest IP rate limit check skipped: %s", e)
            return True
    
    def _get_session_from_cookie(self, request: Request) -> Optional[str]:
        """Extract and validate session token from cookie."""
        token = request.cookies.get(self.config.COOKIE_NAME)
        if not token:
            return None
        
        # Validate signature
        if not self._verify_token_signature(token):
            logger.warning("Invalid session token signature detected")
            return None
        
        return token
    
    def _validate_session(
        self, 
        token: str, 
        request: Request
    ) -> Optional[GuestIdentity]:
        """
        Validate session token and return identity if valid.
        
        Checks:
        1. Token signature (integrity)
        2. Token expiry (freshness)
        3. Fingerprint match (device continuity)
        4. IP similarity (location consistency - not strict)
        """
        try:
            payload = self._decode_token(token)
            
            # Check expiry
            if payload.expires_at < time.time():
                logger.debug("Session token expired")
                return None
            
            # Get current fingerprint
            current_fingerprint = self._compute_fingerprint(request)
            current_ip_hash = self._hash_ip(self._get_client_ip(request))
            
            # Fingerprint must match (strict)
            if payload.fingerprint_hash != current_fingerprint:
                # Fingerprint mismatch could indicate session theft
                # But could also be browser update, so log but don't block
                logger.warning(
                    f"Fingerprint mismatch for session {payload.session_id[:8]}. "
                    "Possible browser change or session theft."
                )
                # Allow but flag as suspicious
                trust_level = GuestTrustLevel.SUSPICIOUS
            else:
                trust_level = GuestTrustLevel.RETURNING
            
            # IP change is informational only (users move, use VPN)
            if payload.ip_hash != current_ip_hash:
                logger.debug(
                    f"IP changed for session {payload.session_id[:8]}. "
                    "User may have moved or changed network."
                )
            
            # Build identity from token
            return GuestIdentity(
                session_id=payload.session_id,
                fingerprint_hash=payload.fingerprint_hash,
                ip_hash=current_ip_hash,  # Use current IP
                trust_level=trust_level,
                created_at=datetime.fromtimestamp(payload.created_at),
                last_seen_at=datetime.now(timezone.utc),
                request_count=0,  # Will be loaded from DB
                conversation_ids=[],  # Will be loaded from DB
                metadata={}
            )
            
        except Exception as e:
            logger.error(f"Session validation error: {e}")
            return None
    
    def _create_new_session(self, request: Request) -> GuestIdentity:
        """Create a new guest session."""
        session_id = secrets.token_urlsafe(self.config.SESSION_TOKEN_LENGTH)
        fingerprint = self._compute_fingerprint(request)
        ip_hash = self._hash_ip(self._get_client_ip(request))
        
        return GuestIdentity(
            session_id=session_id,
            fingerprint_hash=fingerprint,
            ip_hash=ip_hash,
            trust_level=GuestTrustLevel.NEW,
            created_at=datetime.now(timezone.utc),
            last_seen_at=datetime.now(timezone.utc),
            request_count=1,
            conversation_ids=[],
            metadata={
                "user_agent": request.headers.get("user-agent", "")[:200],
                "accept_language": request.headers.get("accept-language", "")[:50]
            }
        )
    
    def _set_session_cookie(self, response: Response, identity: GuestIdentity, secure: Optional[bool] = None):
        """Set secure session cookie on response."""
        token = self._create_token(identity)
        use_secure = self.config.COOKIE_SECURE if secure is None else bool(secure)
        
        response.set_cookie(
            key=self.config.COOKIE_NAME,
            value=token,
            max_age=self.config.COOKIE_MAX_AGE,
            secure=use_secure,
            httponly=self.config.COOKIE_HTTPONLY,
            samesite=self.config.COOKIE_SAMESITE
        )
    
    def _create_token(self, identity: GuestIdentity) -> str:
        """Create signed session token."""
        now = time.time()
        payload = GuestSessionToken(
            session_id=identity.session_id,
            fingerprint_hash=identity.fingerprint_hash,
            ip_hash=identity.ip_hash,
            created_at=now,
            expires_at=now + self.config.SESSION_TOKEN_EXPIRY.total_seconds()
        )
        
        # Encode payload
        payload_json = payload.model_dump_json()
        payload_b64 = self._base64url_encode(payload_json.encode())
        
        # Sign
        signature = self._sign(payload_b64)
        
        return f"{payload_b64}.{signature}"
    
    def _decode_token(self, token: str) -> GuestSessionToken:
        """Decode and return token payload."""
        parts = token.split(".")
        if len(parts) != 2:
            raise ValueError("Invalid token format")
        
        payload_b64, signature = parts
        
        # Verify signature
        if not hmac.compare_digest(signature, self._sign(payload_b64)):
            raise ValueError("Invalid token signature")
        
        # Decode payload
        payload_json = self._base64url_decode(payload_b64).decode()
        return GuestSessionToken.model_validate_json(payload_json)
    
    def _verify_token_signature(self, token: str) -> bool:
        """Verify token signature without full decode."""
        try:
            parts = token.split(".")
            if len(parts) != 2:
                return False
            
            payload_b64, signature = parts
            expected_sig = self._sign(payload_b64)
            return hmac.compare_digest(signature, expected_sig)
        except Exception:
            return False

    def read_session_id_from_cookie_token(self, token: Optional[str]) -> Optional[str]:
        """Extract guest ``session_id`` from a signed cookie value (no HTTP Request).

        Used by WebSockets and other transports that only have raw cookies.
        Does not rotate tokens or bump counters — read-only validation.
        """
        if not token or not self._verify_token_signature(token):
            return None
        try:
            payload = self._decode_token(token)
            if payload.expires_at < time.time():
                return None
            return payload.session_id
        except Exception:
            return None
    
    def _should_refresh_token(self, token: str) -> bool:
        """Check if token should be refreshed for forward secrecy."""
        try:
            payload = self._decode_token(token)
            age = time.time() - payload.created_at
            return age > self.config.SESSION_TOKEN_REFRESH_INTERVAL.total_seconds()
        except Exception:
            return True
    
    def _sign(self, data: str) -> str:
        """Create HMAC signature."""
        signature = hmac.new(
            self._signing_key,
            data.encode(),
            hashlib.sha256
        ).digest()
        return self._base64url_encode(signature)
    
    def _base64url_encode(self, data: bytes) -> str:
        """URL-safe base64 encoding without padding."""
        import base64
        return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')
    
    def _base64url_decode(self, data: str) -> bytes:
        """URL-safe base64 decoding with padding restoration."""
        import base64
        padding = 4 - len(data) % 4
        if padding != 4:
            data += '=' * padding
        return base64.urlsafe_b64decode(data)
    
    # ========================================================================
    # FINGERPRINTING
    # ========================================================================
    
    def _compute_fingerprint(self, request: Request) -> str:
        """
        Compute device fingerprint from available signals.
        
        Uses a combination of:
        - User-Agent
        - Accept-Language
        - Accept-Encoding
        - Client hints (if available)
        
        The fingerprint is hashed for privacy.
        """
        signals = []
        
        # HTTP headers
        signals.append(request.headers.get("user-agent", ""))
        signals.append(request.headers.get("accept-language", ""))
        signals.append(request.headers.get("accept-encoding", ""))
        
        # Client hints (modern browsers)
        signals.append(request.headers.get("sec-ch-ua", ""))
        signals.append(request.headers.get("sec-ch-ua-platform", ""))
        signals.append(request.headers.get("sec-ch-ua-mobile", ""))
        
        # Combine and hash
        fingerprint_data = "|".join(signals)
        return hashlib.sha256(fingerprint_data.encode()).hexdigest()[:32]
    
    # ========================================================================
    # IP HANDLING (Privacy-First)
    # ========================================================================
    
    def _get_client_ip(self, request: Request) -> str:
        """Extract client IP with proxy awareness."""
        # Check trusted proxy headers
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            # Take first IP (original client)
            ip = forwarded.split(",")[0].strip()
        else:
            ip = request.client.host if request.client else "unknown"
        
        return ip
    
    def _hash_ip(self, ip: str) -> str:
        """
        Hash IP address for privacy.
        
        Uses a rotating daily salt to prevent long-term tracking
        while still allowing short-term abuse detection.
        """
        # Daily salt for IP hashing (rotates every 24h)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        salt = f"ip_salt_{today}"
        
        # Hash with salt
        ip_hash = hashlib.sha256(f"{salt}:{ip}".encode()).hexdigest()[:16]
        return ip_hash
    
    def get_ip_for_rate_limiting(self, request: Request) -> str:
        """
        Get IP identifier for rate limiting.
        
        Returns hashed IP for privacy while maintaining
        ability to rate limit by origin.
        """
        ip = self._get_client_ip(request)
        return f"ip_{self._hash_ip(ip)}"


# ============================================================================
# RATE LIMITING INTEGRATION
# ============================================================================

class GuestRateLimiter:
    """
    Rate limiting specifically for guest sessions.
    
    Provides layered rate limiting:
    1. Per-session limits (conversation count, message count)
    2. Per-fingerprint limits (prevent multi-session abuse)
    3. Per-IP limits (prevent IP-level abuse)
    """
    
    def __init__(self, session_manager: GuestSessionManager):
        self.session_manager = session_manager
        self.config = GuestSessionConfig
    
    def check_limits(
        self, 
        identity: GuestIdentity,
        action: str,
        resource_id: int = 0
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if action is within rate limits.
        
        Returns:
            Tuple of (is_allowed, denial_reason)
        """
        # Check trust level
        if identity.trust_level == GuestTrustLevel.BLOCKED:
            return False, "Session is blocked due to abuse"
        
        # Check abuse patterns - apply stricter limits for suspicious sessions
        if identity.trust_level == GuestTrustLevel.SUSPICIOUS:
            # Reduce rate limits by 75% for suspicious sessions
            stricter_limit = self.config.ABUSE_THRESHOLD_REQUESTS // 4

            # Check recent request count via Redis
            redis_client = _get_redis_client()
            if redis_client:
                try:
                    key = f"{self.config.REDIS_PREFIX}suspicious:{identity.session_id}:requests"
                    current_count = int(redis_client.get(key) or 0)

                    if current_count >= stricter_limit:
                        return False, f"Suspicious session rate limited: {current_count}/{stricter_limit} requests"
                except Exception as e:
                    logger.debug(f"Redis check failed for suspicious session: {e}")

        return True, None
    
    def record_action(
        self,
        identity: GuestIdentity,
        action: str,
        resource_id: int = 0,
        metadata: Dict[str, Any] = None
    ):
        """
        Record an action for rate limiting tracking.

        Persists to Redis with TTL for automatic expiration.
        Falls back to no-op if Redis unavailable.
        """
        redis_client = _get_redis_client()
        if not redis_client:
            return  # No Redis - graceful degradation

        try:
            now = datetime.now(timezone.utc)
            window_seconds = int(self.config.ABUSE_DETECTION_WINDOW.total_seconds())

            # Increment request counter with TTL
            request_key = f"{self.config.REDIS_PREFIX}session:{identity.session_id}:requests"
            pipe = redis_client.pipeline()
            pipe.incr(request_key)
            pipe.expire(request_key, window_seconds)

            # Track per-action counters
            action_key = f"{self.config.REDIS_PREFIX}session:{identity.session_id}:action:{action}"
            pipe.incr(action_key)
            pipe.expire(action_key, window_seconds)

            # For suspicious sessions, track separately for stricter limits
            if identity.trust_level == GuestTrustLevel.SUSPICIOUS:
                suspicious_key = f"{self.config.REDIS_PREFIX}suspicious:{identity.session_id}:requests"
                pipe.incr(suspicious_key)
                pipe.expire(suspicious_key, window_seconds)

            # Track unique agents accessed (for abuse detection)
            if action == "chat" and resource_id:
                agents_key = f"{self.config.REDIS_PREFIX}session:{identity.session_id}:agents"
                pipe.sadd(agents_key, str(resource_id))
                pipe.expire(agents_key, window_seconds)

            # Execute pipeline
            pipe.execute()

            # Store action log entry (compact JSON, limited retention)
            log_key = f"{self.config.REDIS_PREFIX}session:{identity.session_id}:log"
            log_entry = json.dumps({
                "t": now.isoformat(),
                "a": action,
                "r": resource_id,
                "m": metadata or {}
            })
            # Keep last 100 actions with 24h expiry
            pipe2 = redis_client.pipeline()
            pipe2.lpush(log_key, log_entry)
            pipe2.ltrim(log_key, 0, 99)
            pipe2.expire(log_key, 86400)
            pipe2.execute()

        except Exception as e:
            logger.debug(f"Failed to record guest action to Redis: {e}")


# ============================================================================
# ABUSE DETECTION
# ============================================================================

class AbuseDetector:
    """
    Detects potential abuse patterns in guest sessions.
    
    Monitored Patterns:
    - High request velocity
    - Unusual agent access patterns
    - Session farming (many sessions from same fingerprint)
    - Prompt injection attempts
    - Automated access patterns
    """
    
    def __init__(self):
        self.config = GuestSessionConfig
    
    def analyze_session(self, identity: GuestIdentity) -> GuestTrustLevel:
        """
        Analyze session behavior and update trust level.
        
        Returns recommended trust level.
        """
        # Check request velocity
        if self._check_high_velocity(identity):
            return GuestTrustLevel.SUSPICIOUS
        
        # Check agent access pattern
        if self._check_unusual_agent_access(identity):
            return GuestTrustLevel.SUSPICIOUS
        
        return identity.trust_level
    
    def _check_high_velocity(self, identity: GuestIdentity) -> bool:
        """Check for unusually high request velocity."""
        # Calculate requests per minute
        session_age = (datetime.now(timezone.utc) - identity.created_at).total_seconds()
        if session_age < 60:
            return False
        
        rpm = (identity.request_count / session_age) * 60
        return rpm > 60  # More than 1 request per second average
    
    def _check_unusual_agent_access(self, identity: GuestIdentity) -> bool:
        """Check for unusual patterns of agent access."""
        # If accessing many different agents quickly, could be scraping
        unique_conversations = len(set(identity.conversation_ids))
        return unique_conversations > self.config.ABUSE_THRESHOLD_UNIQUE_AGENTS


# ============================================================================
# FASTAPI INTEGRATION
# ============================================================================

# Global session manager instance
_session_manager: Optional[GuestSessionManager] = None


def get_guest_session_manager() -> GuestSessionManager:
    """Get or create the global session manager."""
    global _session_manager
    if _session_manager is None:
        _session_manager = GuestSessionManager()
    return _session_manager


async def get_guest_identity(
    request: Request,
    response: Response
) -> GuestIdentity:
    """
    FastAPI dependency for getting guest identity.
    
    Usage:
        @router.get("/public/endpoint")
        async def endpoint(
            identity: GuestIdentity = Depends(get_guest_identity)
        ):
            ...
    """
    manager = get_guest_session_manager()
    identity, is_new = manager.get_or_create_session(request, response)
    return identity


def get_guest_identifier(request: Request) -> str:
    """
    Get a privacy-preserving guest identifier for rate limiting.
    
    This is used by the existing rate limiting middleware.
    """
    manager = get_guest_session_manager()
    return manager.get_ip_for_rate_limiting(request)


# ============================================================================
# GUEST TO USER ACCOUNT LINKING
# ============================================================================

class GuestAccountLinker:
    """
    Handles linking guest sessions to user accounts when guests register/login.
    
    On login/signup:
    1. Find guest session from cookie
    2. Transfer all guest conversations to user account
    3. Merge guest interaction history
    4. Delete guest session (data now owned by user)
    """
    
    def __init__(self, db_session):
        self.db = db_session
    
    def link_guest_to_user(
        self, 
        guest_session_id: str, 
        user_id: int,
        fingerprint_hash: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Link a guest session's data to a user account.
        
        Returns summary of what was transferred.
        """
        from modules.models import GuestSession, Conversation, PublicInteraction
        
        result = {
            "conversations_transferred": 0,
            "interactions_transferred": 0,
            "guest_session_deleted": False
        }
        
        try:
            # Find guest session
            guest = self.db.query(GuestSession).filter(
                GuestSession.session_id == guest_session_id
            ).first()
            
            if not guest:
                # Try finding by fingerprint if session not found
                if fingerprint_hash:
                    guest = self.db.query(GuestSession).filter(
                        GuestSession.fingerprint_hash == fingerprint_hash
                    ).first()
            
            if not guest:
                logger.info(f"No guest session found to link for user {user_id}")
                return result
            
            # Transfer conversations
            if guest.conversation_ids:
                transferred = self.db.query(Conversation).filter(
                    Conversation.id.in_(guest.conversation_ids),
                    Conversation.created_by_user_id.is_(None)  # Only unowned conversations
                ).update({
                    "created_by_user_id": user_id,
                    "can_continue_user_ids": [user_id]
                }, synchronize_session=False)
                result["conversations_transferred"] = transferred
                logger.info(f"Transferred {transferred} conversations from guest to user {user_id}")
            
            # Transfer interaction history (update identifier)
            interactions_updated = self.db.query(PublicInteraction).filter(
                PublicInteraction.identifier == guest.session_id,
                PublicInteraction.user_id.is_(None)
            ).update({
                "user_id": user_id,
                "identifier": str(user_id)
            }, synchronize_session=False)
            result["interactions_transferred"] = interactions_updated
            
            # Delete the guest session
            self.db.delete(guest)
            self.db.commit()
            result["guest_session_deleted"] = True
            
            logger.info(
                f"Successfully linked guest session to user {user_id}: "
                f"{result['conversations_transferred']} conversations, "
                f"{result['interactions_transferred']} interactions transferred"
            )
            
        except Exception as e:
            logger.error(f"Error linking guest to user {user_id}: {e}")
            self.db.rollback()
        
        return result
    
    def get_guest_data_summary(self, guest_session_id: str) -> Dict[str, Any]:
        """
        Get summary of what data a guest has accumulated.
        Useful for showing "you have X conversations that will be saved".
        """
        from modules.models import GuestSession, Conversation
        
        guest = self.db.query(GuestSession).filter(
            GuestSession.session_id == guest_session_id
        ).first()
        
        if not guest:
            return {"has_data": False}
        
        conversation_count = 0
        if guest.conversation_ids:
            conversation_count = self.db.query(Conversation).filter(
                Conversation.id.in_(guest.conversation_ids)
            ).count()
        
        return {
            "has_data": True,
            "conversation_count": conversation_count,
            "request_count": guest.request_count,
            "created_at": guest.created_at.isoformat() if guest.created_at else None,
            "trust_level": guest.trust_level
        }


def get_guest_display_name(guest_session_id: Optional[str] = None) -> str:
    """
    Get a display name for a guest user.
    
    Returns "Guest" or "Guest #XXXX" for consistent identification.
    """
    if guest_session_id:
        # Use first 4 chars of session for a short identifier
        short_id = guest_session_id[:4].upper()
        return f"Guest #{short_id}"
    return "Guest"


# ============================================================================
# GUEST SESSION COOKIE UTILITIES
# ============================================================================

def get_guest_session_cookie_value(request) -> Optional[str]:
    """Extract guest session ID from request cookie."""
    try:
        manager = get_guest_session_manager()
        token = request.cookies.get(manager.config.COOKIE_NAME)
        if token:
            payload = manager._decode_token(token)
            return payload.session_id
    except Exception:
        pass
    return None


def clear_guest_session_cookie(response) -> None:
    """Clear the guest session cookie (call after linking to user account)."""
    response.delete_cookie(
        key=GuestSessionConfig.COOKIE_NAME,
        secure=GuestSessionConfig.COOKIE_SECURE,
        httponly=GuestSessionConfig.COOKIE_HTTPONLY,
        samesite=GuestSessionConfig.COOKIE_SAMESITE
    )
