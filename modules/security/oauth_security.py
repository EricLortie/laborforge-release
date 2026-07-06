"""
OAuth Security Utilities

Provides security controls for OAuth endpoints:
- Rate limiting for OAuth endpoints
- Redirect URL validation
- PKCE enforcement

Security patterns implemented:
- Rate limiting via Redis with sliding window
- Whitelist-based redirect validation
- S256 PKCE enforcement (OAuth 2.1 compliant)

References:
- OAuth 2.1: https://datatracker.ietf.org/doc/html/draft-ietf-oauth-v2-1-10
- OWASP OAuth Security: https://cheatsheetseries.owasp.org/cheatsheets/OAuth_Cheat_Sheet.html
"""

import fnmatch
import hashlib
import logging
import time
from functools import wraps
from typing import Callable, List, Optional, Tuple
from urllib.parse import urlparse

import redis
from modules.redis_url import resolve_redis_url
from fastapi import HTTPException, Request, status

logger = logging.getLogger(__name__)

# =============================================================================
# Configuration
# =============================================================================

# Allowed redirect domains (wildcards supported)
# Only relative paths and these domains are allowed for final_redirect
ALLOWED_REDIRECT_HOSTS = [
    "",  # Empty = relative path (allowed)
    "localhost",
    "127.0.0.1",
    "laborforge.io",
    "*.laborforge.io",
    "laborforge.localhost",
    "*.laborforge.localhost",
]

# Rate limit configurations per endpoint type
RATE_LIMITS = {
    "oauth_authorize": {"requests": 10, "window_seconds": 60},  # 10 per minute
    "oauth_callback": {"requests": 5, "window_seconds": 60},    # 5 per minute (per state)
    "oauth_token": {"requests": 20, "window_seconds": 60},      # 20 per minute
    "oauth_refresh": {"requests": 10, "window_seconds": 60},    # 10 per minute
    "oauth_register": {"requests": 3, "window_seconds": 300},   # 3 per 5 minutes
}


# =============================================================================
# Redis Rate Limiter
# =============================================================================

class OAuthRateLimiter:
    """
    Redis-based rate limiter for OAuth endpoints.

    Uses sliding window algorithm for accurate rate limiting.
    Falls back to allowing requests if Redis is unavailable (fail-open for availability).
    """

    def __init__(self, redis_url: Optional[str] = None):
        """
        Initialize rate limiter.

        Args:
            redis_url: Redis connection URL. If None, reads from REDIS_URL env var.
        """
        import os
        self.redis_url = redis_url or resolve_redis_url()
        self._client: Optional[redis.Redis] = None

    @property
    def client(self) -> Optional[redis.Redis]:
        """Lazy Redis client initialization."""
        if self._client is None:
            try:
                self._client = redis.from_url(
                    self.redis_url,
                    decode_responses=True,
                    socket_timeout=1.0,
                    socket_connect_timeout=1.0
                )
                # Test connection
                self._client.ping()
            except redis.RedisError as e:
                logger.warning(f"Redis unavailable for rate limiting: {e}")
                self._client = None
        return self._client

    def check_rate_limit(
        self,
        key: str,
        limit_type: str,
        identifier: str
    ) -> Tuple[bool, int, int]:
        """
        Check if a request should be rate limited.

        Args:
            key: Base key for the rate limit (e.g., "oauth:authorize")
            limit_type: Type of limit from RATE_LIMITS config
            identifier: Unique identifier (IP, user_id, etc.)

        Returns:
            Tuple of (allowed, remaining, reset_time)
        """
        if self.client is None:
            # Fail open if Redis unavailable
            logger.debug("Rate limiting unavailable - allowing request")
            return True, 999, 0

        config = RATE_LIMITS.get(limit_type)
        if not config:
            return True, 999, 0

        max_requests = config["requests"]
        window_seconds = config["window_seconds"]

        # Build Redis key
        redis_key = f"ratelimit:{key}:{identifier}"
        now = time.time()
        window_start = now - window_seconds

        try:
            pipe = self.client.pipeline()

            # Remove old entries outside window
            pipe.zremrangebyscore(redis_key, 0, window_start)

            # Count current requests in window
            pipe.zcard(redis_key)

            # Add current request
            pipe.zadd(redis_key, {str(now): now})

            # Set expiry on key
            pipe.expire(redis_key, window_seconds + 1)

            results = pipe.execute()
            current_count = results[1]

            if current_count >= max_requests:
                # Get oldest entry to calculate reset time
                oldest = self.client.zrange(redis_key, 0, 0, withscores=True)
                reset_time = int(oldest[0][1] + window_seconds - now) if oldest else window_seconds
                return False, 0, reset_time

            remaining = max_requests - current_count - 1
            return True, remaining, window_seconds

        except redis.RedisError as e:
            logger.warning(f"Rate limit check failed: {e}")
            return True, 999, 0

    def increment_failure(self, key: str, identifier: str) -> int:
        """
        Track failed attempts for security monitoring.

        Returns the current failure count.
        """
        if self.client is None:
            return 0

        failure_key = f"oauth:failures:{key}:{identifier}"
        try:
            count = self.client.incr(failure_key)
            self.client.expire(failure_key, 3600)  # Track for 1 hour
            return count
        except redis.RedisError:
            return 0


# Global rate limiter instance
_rate_limiter: Optional[OAuthRateLimiter] = None


def get_rate_limiter() -> OAuthRateLimiter:
    """Get or create the global rate limiter."""
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = OAuthRateLimiter()
    return _rate_limiter


def rate_limit(limit_type: str, key_func: Optional[Callable] = None):
    """
    Rate limiting decorator for OAuth endpoints.

    Args:
        limit_type: Key from RATE_LIMITS config
        key_func: Optional function to extract identifier from request.
                  Defaults to client IP address.

    Usage:
        @router.get("/oauth/authorize")
        @rate_limit("oauth_authorize")
        async def authorize(request: Request):
            ...
    """
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            # Find request in args/kwargs
            request = kwargs.get("request")
            if request is None:
                for arg in args:
                    if isinstance(arg, Request):
                        request = arg
                        break

            if request is None:
                # No request found, skip rate limiting
                return await func(*args, **kwargs)

            # Get identifier
            if key_func:
                identifier = key_func(request, kwargs)
            else:
                # Default to IP address
                identifier = _get_client_ip(request)

            # Check rate limit
            limiter = get_rate_limiter()
            allowed, remaining, reset_time = limiter.check_rate_limit(
                limit_type, limit_type, identifier
            )

            if not allowed:
                logger.warning(
                    f"Rate limit exceeded for {limit_type}: {identifier}"
                )
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail={
                        "error": "rate_limit_exceeded",
                        "error_description": f"Too many requests. Try again in {reset_time} seconds.",
                        "retry_after": reset_time
                    },
                    headers={"Retry-After": str(reset_time)}
                )

            # Add rate limit headers to response
            response = await func(*args, **kwargs)

            # Note: Headers can be added if response is a Response object
            # For RedirectResponse or JSON, this is handled differently

            return response

        return wrapper
    return decorator


def _get_client_ip(request: Request) -> str:
    """Extract client IP from request, handling proxies."""
    # Check X-Forwarded-For header (set by reverse proxies)
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        # Take first IP (client IP)
        return forwarded.split(",")[0].strip()

    # Check X-Real-IP (nginx)
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip

    # Fall back to direct client
    if request.client:
        return request.client.host

    return "unknown"


# =============================================================================
# Redirect URL Validation
# =============================================================================

def validate_redirect_url(url: Optional[str]) -> bool:
    """
    Validate that a redirect URL is safe.

    Only allows:
    - Relative paths (starting with /)
    - URLs to whitelisted domains
    - HTTPS only for external URLs

    Args:
        url: The redirect URL to validate

    Returns:
        True if URL is safe, False otherwise
    """
    if not url:
        return True  # No redirect = safe

    # Relative paths are always safe
    if url.startswith("/") and not url.startswith("//"):
        return True

    try:
        parsed = urlparse(url)
    except Exception:
        return False

    # Reject data: and javascript: URLs
    if parsed.scheme in ("data", "javascript", "vbscript"):
        return False

    # If there's a netloc (domain), validate it
    if parsed.netloc:
        # Require HTTPS for external URLs
        if parsed.scheme and parsed.scheme != "https":
            # Allow http only for localhost
            if parsed.scheme == "http" and parsed.netloc not in ("localhost", "127.0.0.1"):
                return False

        # Check against whitelist
        for pattern in ALLOWED_REDIRECT_HOSTS:
            if not pattern:
                continue
            if fnmatch.fnmatch(parsed.netloc.lower(), pattern.lower()):
                return True

        # No match found
        logger.warning(f"Redirect URL blocked - unknown host: {parsed.netloc}")
        return False

    return True


def sanitize_redirect_url(url: Optional[str], default: str = "/") -> str:
    """
    Sanitize and return a safe redirect URL.

    If the URL is invalid, returns the default.

    Args:
        url: The redirect URL to sanitize
        default: Default URL if validation fails

    Returns:
        Safe redirect URL
    """
    if validate_redirect_url(url):
        return url or default

    logger.warning(f"Sanitized unsafe redirect URL: {url}")
    return default


# =============================================================================
# PKCE Validation
# =============================================================================

def validate_pkce_method(method: str, enforce_s256: bool = True) -> bool:
    """
    Validate PKCE code_challenge_method.

    OAuth 2.1 requires S256. Plain method is deprecated.

    Args:
        method: The code_challenge_method value
        enforce_s256: If True, only allow S256 (OAuth 2.1 compliant)

    Returns:
        True if method is allowed
    """
    if method == "S256":
        return True

    if method == "plain":
        if enforce_s256:
            logger.warning("PKCE plain method rejected - S256 required")
            return False
        else:
            logger.warning("PKCE plain method used - S256 recommended")
            return True

    return False


def verify_pkce_challenge(
    verifier: str,
    challenge: str,
    method: str = "S256"
) -> bool:
    """
    Verify PKCE code_verifier against code_challenge.

    Uses timing-safe comparison to prevent timing attacks.

    Args:
        verifier: The code_verifier from token request
        challenge: The code_challenge from authorization
        method: The code_challenge_method (S256 or plain)

    Returns:
        True if verification passes
    """
    import base64
    import hmac

    if method == "S256":
        # SHA256 hash the verifier
        verifier_hash = hashlib.sha256(verifier.encode('ascii')).digest()
        # Base64url encode without padding
        computed = base64.urlsafe_b64encode(verifier_hash).rstrip(b'=').decode('ascii')
        # Timing-safe comparison
        return hmac.compare_digest(computed, challenge)

    elif method == "plain":
        # Direct comparison (timing-safe)
        return hmac.compare_digest(verifier, challenge)

    return False


# =============================================================================
# Security Headers
# =============================================================================

def get_oauth_security_headers() -> dict:
    """
    Get security headers for OAuth responses.

    Returns headers that should be added to OAuth-related responses.
    """
    return {
        "Cache-Control": "no-store",
        "Pragma": "no-cache",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
    }


# =============================================================================
# Audit Logging
# =============================================================================

def log_oauth_security_event(
    event_type: str,
    request: Request,
    details: Optional[dict] = None,
    success: bool = True
) -> None:
    """
    Log OAuth security events for audit trail.

    Args:
        event_type: Type of event (rate_limit, redirect_blocked, pkce_failure, etc.)
        request: The FastAPI request
        details: Additional event details
        success: Whether the security check passed
    """
    client_ip = _get_client_ip(request)
    user_agent = request.headers.get("User-Agent", "unknown")

    log_data = {
        "event_type": f"oauth_security.{event_type}",
        "client_ip": client_ip,
        "user_agent": user_agent[:200],  # Truncate
        "path": request.url.path,
        "success": success,
        **(details or {})
    }

    if success:
        logger.info(f"OAuth security event: {event_type}", extra=log_data)
    else:
        logger.warning(f"OAuth security event: {event_type}", extra=log_data)
