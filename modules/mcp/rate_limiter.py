"""
MCP Rate Limiting Service

Implements rate limiting for MCP server access control.
Uses Redis for distributed rate limiting across multiple server instances.

Rate Limit Tiers:
- Internal: 1000 requests/minute (our platform's agents)
- Registered: 100 requests/minute (external authenticated agents)
- Guest: 10 requests/minute (anonymous/public access)

References:
- MCP Authorization Spec (Nov 2025): https://modelcontextprotocol.io/specification/draft/basic/authorization
- Token Bucket Algorithm: https://en.wikipedia.org/wiki/Token_bucket
"""

import logging
import time
from typing import Optional, Tuple
from dataclasses import dataclass

from modules.mcp.constants import RateLimitTier

logger = logging.getLogger(__name__)


@dataclass
class RateLimitResult:
    """Result of rate limit check."""
    allowed: bool
    limit: int  # Maximum requests per window
    remaining: int  # Remaining requests in current window
    reset_at: int  # Unix timestamp when window resets
    retry_after: Optional[int] = None  # Seconds until next allowed request

    def to_headers(self) -> dict:
        """Convert to HTTP headers."""
        headers = {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(max(0, self.remaining)),
            "X-RateLimit-Reset": str(self.reset_at),
        }
        if self.retry_after is not None:
            headers["Retry-After"] = str(self.retry_after)
        return headers


class RateLimiter:
    """
    Token bucket rate limiter with Redis backend.

    Uses a sliding window approach for fair rate limiting.
    Falls back to in-memory limiting if Redis is unavailable.

    Uses the centralized RedisCacheManager for connection management
    to ensure consistent Redis usage across the platform.
    """

    # Default rate limits by tier (requests per minute, requests per day)
    # These can be overridden via cascading config per-ecosystem
    DEFAULT_TIER_LIMITS = {
        RateLimitTier.INTERNAL: {"rpm": 1000, "rpd": 100000},
        RateLimitTier.REGISTERED: {"rpm": 100, "rpd": 10000},
        RateLimitTier.GUEST: {"rpm": 10, "rpd": 100},
    }

    # Keep TIER_LIMITS for backward compatibility
    TIER_LIMITS = DEFAULT_TIER_LIMITS

    def __init__(self, redis_url: Optional[str] = None):
        """
        Initialize the rate limiter.

        Args:
            redis_url: Deprecated - uses centralized RedisCacheManager
        """
        self._fallback_cache: dict = {}  # In-memory fallback
        self._config_cache: dict = {}  # Cache for ecosystem configs
        self._config_cache_ttl = 300  # 5 minute cache

    def _get_tier_limits(self, tier: str, ecosystem_id: Optional[int] = None) -> dict:
        """
        Get rate limits for a tier, with optional ecosystem-specific overrides.

        Checks cascading config for ecosystem-specific MCP rate limits,
        falls back to class-level defaults.
        """
        import time as time_module

        # Use defaults if no ecosystem
        if ecosystem_id is None:
            return self.DEFAULT_TIER_LIMITS.get(tier, self.DEFAULT_TIER_LIMITS[RateLimitTier.GUEST])

        # Check cache first
        cache_key = f"{ecosystem_id}:{tier}"
        if cache_key in self._config_cache:
            cached = self._config_cache[cache_key]
            if time_module.time() - cached["timestamp"] < self._config_cache_ttl:
                return cached["limits"]

        # Try cascading config
        try:
            from modules.database import SessionLocal
            from modules.cascading_config import CascadingConfigManager

            db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(db)
                rate_config = config_manager.get_rate_limit_config(ecosystem_id)
                mcp_config = rate_config.get("mcp", {})

                # Map tier to config key
                tier_key_map = {
                    RateLimitTier.INTERNAL: "internal",
                    RateLimitTier.REGISTERED: "registered",
                    RateLimitTier.GUEST: "guest",
                }
                tier_key = tier_key_map.get(tier, "guest")
                tier_config = mcp_config.get(tier_key, {})

                if tier_config:
                    limits = {
                        "rpm": tier_config.get("rpm", self.DEFAULT_TIER_LIMITS.get(tier, {}).get("rpm", 100)),
                        "rpd": tier_config.get("rpd", self.DEFAULT_TIER_LIMITS.get(tier, {}).get("rpd", 10000)),
                    }
                    # Cache the result
                    self._config_cache[cache_key] = {
                        "limits": limits,
                        "timestamp": time_module.time(),
                    }
                    return limits
            finally:
                db.close()
        except Exception as e:
            logger.debug(f"Failed to get ecosystem MCP rate limits: {e}")

        # Fall back to defaults
        return self.DEFAULT_TIER_LIMITS.get(tier, self.DEFAULT_TIER_LIMITS[RateLimitTier.GUEST])

    def _get_redis(self):
        """Get Redis connection from centralized cache manager."""
        try:
            from modules.cache_manager import get_redis_client
            return get_redis_client()
        except Exception as e:
            logger.warning(f"Redis unavailable for rate limiting: {e}")
            return None

    def check_rate_limit(
        self,
        identifier: str,
        tier: str = RateLimitTier.GUEST,
        endpoint: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> RateLimitResult:
        """
        Check if a request is within rate limits.

        Args:
            identifier: Unique identifier (agent_id, api_key_id, or IP)
            tier: Rate limit tier (internal, registered, guest)
            endpoint: Optional endpoint for per-endpoint limits
            ecosystem_id: Optional ecosystem ID for per-ecosystem config

        Returns:
            RateLimitResult indicating if request is allowed
        """
        limits = self._get_tier_limits(tier, ecosystem_id)
        rpm_limit = limits["rpm"]

        # Build rate limit key
        window_seconds = 60  # 1 minute window
        current_window = int(time.time()) // window_seconds
        key = f"mcp:rate:{tier}:{identifier}:{current_window}"

        if endpoint:
            key = f"{key}:{endpoint}"

        # Try Redis first
        redis = self._get_redis()
        if redis:
            result = self._check_redis(key, rpm_limit, window_seconds, current_window)
        else:
            result = self._check_fallback(key, rpm_limit, window_seconds, current_window)

        # Record metrics
        try:
            from modules.observability.metrics import record_rate_limit_check
            record_rate_limit_check(
                ecosystem_id=ecosystem_id or 0,
                limiter_type="mcp",
                tier=tier,
                allowed=result.allowed,
                current_count=result.limit - result.remaining,
                limit=result.limit,
                blocked_limit_type="minute" if not result.allowed else None,
            )
        except Exception:
            pass  # Don't fail on metrics

        return result

    def _check_redis(
        self,
        key: str,
        limit: int,
        window_seconds: int,
        current_window: int,
    ) -> RateLimitResult:
        """Check rate limit using Redis."""
        try:
            redis = self._get_redis()
            pipe = redis.pipeline()

            # Increment counter and set expiry
            pipe.incr(key)
            pipe.expire(key, window_seconds + 1)  # Extra second for safety
            results = pipe.execute()

            current_count = results[0]
            remaining = limit - current_count
            reset_at = (current_window + 1) * window_seconds

            if current_count > limit:
                retry_after = reset_at - int(time.time())
                return RateLimitResult(
                    allowed=False,
                    limit=limit,
                    remaining=0,
                    reset_at=reset_at,
                    retry_after=max(1, retry_after),
                )

            return RateLimitResult(
                allowed=True,
                limit=limit,
                remaining=max(0, remaining),
                reset_at=reset_at,
            )

        except Exception as e:
            logger.warning(f"Redis rate limit check failed: {e}")
            # Fail open on Redis errors
            return RateLimitResult(
                allowed=True,
                limit=limit,
                remaining=limit,
                reset_at=int(time.time()) + window_seconds,
            )

    def _check_fallback(
        self,
        key: str,
        limit: int,
        window_seconds: int,
        current_window: int,
    ) -> RateLimitResult:
        """Check rate limit using in-memory fallback."""
        now = time.time()
        reset_at = (current_window + 1) * window_seconds

        # Clean expired entries
        expired_keys = [k for k, v in self._fallback_cache.items() if v["expires_at"] < now]
        for k in expired_keys:
            del self._fallback_cache[k]

        # Get or create entry
        if key not in self._fallback_cache:
            self._fallback_cache[key] = {
                "count": 0,
                "expires_at": reset_at,
            }

        entry = self._fallback_cache[key]
        entry["count"] += 1

        remaining = limit - entry["count"]

        if entry["count"] > limit:
            retry_after = int(entry["expires_at"] - now)
            return RateLimitResult(
                allowed=False,
                limit=limit,
                remaining=0,
                reset_at=int(entry["expires_at"]),
                retry_after=max(1, retry_after),
            )

        return RateLimitResult(
            allowed=True,
            limit=limit,
            remaining=max(0, remaining),
            reset_at=int(entry["expires_at"]),
        )

    def get_usage(
        self,
        identifier: str,
        tier: str = RateLimitTier.GUEST,
    ) -> Tuple[int, int]:
        """
        Get current usage for an identifier.

        Args:
            identifier: Unique identifier
            tier: Rate limit tier

        Returns:
            Tuple of (current_count, limit)
        """
        limits = self.TIER_LIMITS.get(tier, self.TIER_LIMITS[RateLimitTier.GUEST])
        rpm_limit = limits["rpm"]

        window_seconds = 60
        current_window = int(time.time()) // window_seconds
        key = f"mcp:rate:{tier}:{identifier}:{current_window}"

        redis = self._get_redis()
        if redis:
            try:
                count = redis.get(key)
                return (int(count) if count else 0, rpm_limit)
            except Exception:
                pass

        # Fallback
        if key in self._fallback_cache:
            return (self._fallback_cache[key]["count"], rpm_limit)

        return (0, rpm_limit)


# Global singleton
_rate_limiter: Optional[RateLimiter] = None


def get_rate_limiter() -> RateLimiter:
    """Get the global rate limiter instance."""
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = RateLimiter()
    return _rate_limiter


def check_rate_limit(
    identifier: str,
    tier: str = RateLimitTier.GUEST,
    endpoint: Optional[str] = None,
    ecosystem_id: Optional[int] = None,
) -> RateLimitResult:
    """
    Convenience function to check rate limit.

    Args:
        identifier: Unique identifier (agent_id, api_key_id, or IP)
        tier: Rate limit tier
        endpoint: Optional endpoint for per-endpoint limits
        ecosystem_id: Optional ecosystem ID for per-ecosystem config

    Returns:
        RateLimitResult
    """
    return get_rate_limiter().check_rate_limit(identifier, tier, endpoint, ecosystem_id)


# Starlette/FastAPI middleware
class RateLimitMiddleware:
    """
    ASGI middleware for rate limiting.

    Extracts identifier from MCPContext and applies rate limits.
    """

    def __init__(self, app):
        self.app = app
        self.limiter = get_rate_limiter()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Get request from scope
        from starlette.requests import Request
        request = Request(scope)

        # Get context if available
        ctx = getattr(request.state, "mcp_context", None) if hasattr(request, "state") else None

        # Determine identifier, tier, and ecosystem_id
        ecosystem_id = None
        if ctx:
            ecosystem_id = getattr(ctx, "ecosystem_id", None)
            if ctx.is_internal:
                identifier = f"agent:{ctx.agent_id or 'unknown'}"
                tier = RateLimitTier.INTERNAL
            elif ctx.api_key_id:
                identifier = f"key:{ctx.api_key_id}"
                tier = ctx.rate_limit_tier
            elif ctx.external_agent_id:
                identifier = f"ext:{ctx.external_agent_id}"
                tier = ctx.rate_limit_tier
            else:
                # Use client IP for anonymous
                client_ip = request.client.host if request.client else "unknown"
                identifier = f"ip:{client_ip}"
                tier = RateLimitTier.GUEST
        else:
            client_ip = request.client.host if request.client else "unknown"
            identifier = f"ip:{client_ip}"
            tier = RateLimitTier.GUEST
            # Try to extract ecosystem_id from header
            eco_header = request.headers.get("X-Ecosystem-ID")
            if eco_header:
                try:
                    ecosystem_id = int(eco_header)
                except ValueError:
                    pass

        # Check rate limit with ecosystem-specific config
        result = self.limiter.check_rate_limit(identifier, tier, ecosystem_id=ecosystem_id)

        if not result.allowed:
            # Send 429 response
            from starlette.responses import JSONResponse
            response = JSONResponse(
                status_code=429,
                content={
                    "error": "rate_limit_exceeded",
                    "error_description": "Too many requests",
                    "retry_after": result.retry_after,
                },
                headers=result.to_headers(),
            )
            await response(scope, receive, send)
            return

        # Add rate limit headers to response
        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = dict(message.get("headers", []))
                for key, value in result.to_headers().items():
                    headers[key.lower().encode()] = value.encode()
                message["headers"] = list(headers.items())
            await send(message)

        await self.app(scope, receive, send_with_headers)


@dataclass
class MCPRateLimitResult:
    """Result of MCP-specific rate limit check."""
    allowed: bool
    reason: Optional[str] = None
    retry_after_seconds: Optional[int] = None
    current_count: int = 0
    limit: int = 0


class MCPRateLimiter:
    """
    MCP-specific rate limiter wrapper.

    Provides a rate limiting interface specifically for MCP tool calls,
    tracking calls per agent per server.
    """

    # Per-agent, per-server limits (calls per minute)
    DEFAULT_LIMIT = 60  # 60 calls per minute per server

    def __init__(self):
        self._base_limiter = get_rate_limiter()
        self._call_counts: dict = {}  # In-memory tracking

    def check_rate_limit(
        self,
        agent_id: int,
        server_id: int,
        tool_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> MCPRateLimitResult:
        """
        Check if an agent can make an MCP call.

        Args:
            agent_id: Agent making the call
            server_id: MCP server being called
            tool_name: Optional tool name for finer-grained limiting
            ecosystem_id: Optional ecosystem ID for per-ecosystem limits

        Returns:
            MCPRateLimitResult with allowed status
        """
        import time

        # Build identifier for this agent-server pair
        identifier = f"mcp:{agent_id}:{server_id}"

        # Use internal tier for now (agents are internal)
        # Pass ecosystem_id for per-ecosystem config
        result = self._base_limiter.check_rate_limit(
            identifier=identifier,
            tier=RateLimitTier.INTERNAL,
            endpoint=tool_name,
            ecosystem_id=ecosystem_id,
        )

        if not result.allowed:
            return MCPRateLimitResult(
                allowed=False,
                reason="rate_limited",
                retry_after_seconds=result.retry_after,
                current_count=result.limit - result.remaining,
                limit=result.limit
            )

        return MCPRateLimitResult(
            allowed=True,
            current_count=result.limit - result.remaining,
            limit=result.limit
        )

    def record_call(self, server_id: int, db) -> None:
        """
        Record an MCP call for tracking.

        Args:
            server_id: Server that was called
            db: Database session (for future persistence)
        """
        # Currently a no-op - tracking happens in check_rate_limit
        # This is a hook for future daily quota tracking
        pass


# Global MCP rate limiter singleton
_mcp_rate_limiter: Optional[MCPRateLimiter] = None


def get_mcp_rate_limiter() -> MCPRateLimiter:
    """Get the global MCP rate limiter instance."""
    global _mcp_rate_limiter
    if _mcp_rate_limiter is None:
        _mcp_rate_limiter = MCPRateLimiter()
    return _mcp_rate_limiter
