"""
MCP API Key Authentication

Implements API key validation for MCP server access control.
External agents can authenticate via API keys as an alternative to OAuth.

API Key Format:
- Prefix: "lf_mcp_" (identifies as LaborForge MCP key)
- Random: 32 bytes base64url encoded
- Example: "lf_mcp_Abc123XyzDef456GhiJkl789MnoPqr012StUvWx"

Security Notes:
- Keys are stored as SHA-256 hashes in the database
- Original key is shown only once at creation time
- Keys can be revoked instantly
- Rate limits are enforced per key
- Keys are scoped to specific ecosystems and permissions
"""

import logging
import hashlib
import secrets
import base64
from typing import Dict, Any, Optional, List, FrozenSet
from dataclasses import dataclass
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# API key prefix for identification
API_KEY_PREFIX = "lf_mcp_"
API_KEY_LENGTH = 32  # bytes of randomness


@dataclass
class APIKeyValidationResult:
    """Result of API key validation."""

    valid: bool
    error: Optional[str] = None

    # Key metadata (only populated if valid=True)
    api_key_id: Optional[int] = None
    external_agent_id: Optional[int] = None
    name: Optional[str] = None  # Human-readable key name
    scopes: FrozenSet[str] = frozenset()
    ecosystem_id: Optional[int] = None  # Ecosystem scope (if scoped)
    rate_limit_tier: str = "registered"


def generate_api_key() -> tuple[str, str]:
    """
    Generate a new API key.

    Returns:
        Tuple of (plaintext_key, key_hash)
        - plaintext_key: Show to user once, then discard
        - key_hash: Store in database for validation
    """
    # Generate random bytes
    random_bytes = secrets.token_bytes(API_KEY_LENGTH)

    # Encode as base64url (URL-safe, no padding)
    random_part = base64.urlsafe_b64encode(random_bytes).decode().rstrip("=")

    # Build full key with prefix
    plaintext_key = f"{API_KEY_PREFIX}{random_part}"

    # Hash for storage
    key_hash = hash_api_key(plaintext_key)

    return plaintext_key, key_hash


def hash_api_key(plaintext_key: str) -> str:
    """
    Hash an API key for secure storage.

    Uses SHA-256 with the key prefix as salt.
    """
    return hashlib.sha256(plaintext_key.encode()).hexdigest()


def validate_api_key_format(key: str) -> bool:
    """
    Validate that an API key has the correct format.

    Args:
        key: API key string

    Returns:
        True if format is valid
    """
    if not key or not isinstance(key, str):
        return False

    if not key.startswith(API_KEY_PREFIX):
        return False

    # Check length (prefix + ~43 chars of base64)
    random_part = key[len(API_KEY_PREFIX):]
    if len(random_part) < 40 or len(random_part) > 50:
        return False

    return True


class APIKeyAuthenticator:
    """
    API Key authenticator for MCP access control.

    Validates API keys against the ExternalAgentRegistration table.
    """

    def __init__(self):
        """Initialize the API key authenticator."""
        self._cache: Dict[str, tuple[APIKeyValidationResult, float]] = {}
        self._cache_ttl: float = 60  # 1 minute cache

    def validate_key(self, api_key: str) -> APIKeyValidationResult:
        """
        Validate an API key.

        Args:
            api_key: API key string (with prefix)

        Returns:
            APIKeyValidationResult with validation outcome
        """
        if not api_key:
            return APIKeyValidationResult(valid=False, error="Empty API key")

        # Validate format
        if not validate_api_key_format(api_key):
            return APIKeyValidationResult(valid=False, error="Invalid API key format")

        # Check cache
        import time
        now = time.time()
        key_hash = hash_api_key(api_key)

        if key_hash in self._cache:
            cached_result, cache_time = self._cache[key_hash]
            if now - cache_time < self._cache_ttl:
                return cached_result

        # Look up in database
        result = self._lookup_key(key_hash)

        # Cache result
        self._cache[key_hash] = (result, now)

        return result

    def _lookup_key(self, key_hash: str) -> APIKeyValidationResult:
        """Look up API key in database."""
        try:
            from modules.database import SessionLocal
            from modules.models import ExternalAgentRegistration

            db = SessionLocal()
            try:
                # Find registration by key hash
                registration = db.query(ExternalAgentRegistration).filter(
                    ExternalAgentRegistration.api_key_hash == key_hash,
                    ExternalAgentRegistration.is_active == True,
                ).first()

                if not registration:
                    return APIKeyValidationResult(valid=False, error="Invalid API key")

                # Check expiration
                if registration.expires_at and registration.expires_at < datetime.now(timezone.utc):
                    return APIKeyValidationResult(valid=False, error="API key expired")

                # Extract scopes
                scopes = frozenset(registration.scopes or [])

                # Update last used timestamp (best effort)
                try:
                    registration.last_used_at = datetime.now(timezone.utc)
                    db.commit()
                except Exception:
                    db.rollback()

                return APIKeyValidationResult(
                    valid=True,
                    api_key_id=registration.id,
                    external_agent_id=registration.id,  # Same for API key auth
                    name=registration.name,
                    scopes=scopes,
                    ecosystem_id=registration.ecosystem_id,
                    rate_limit_tier="registered",
                )

            finally:
                db.close()

        except ImportError:
            # ExternalAgentRegistration model not yet created
            logger.debug("ExternalAgentRegistration model not available")
            return APIKeyValidationResult(valid=False, error="API key authentication not configured")
        except Exception as e:
            logger.error(f"API key lookup failed: {e}")
            return APIKeyValidationResult(valid=False, error="Authentication error")

    def invalidate_cache(self, key_hash: Optional[str] = None):
        """
        Invalidate cached API key validation results.

        Args:
            key_hash: Specific key hash to invalidate, or None for all
        """
        if key_hash:
            self._cache.pop(key_hash, None)
        else:
            self._cache.clear()


# Global singleton
_api_key_authenticator: Optional[APIKeyAuthenticator] = None


def get_api_key_authenticator() -> APIKeyAuthenticator:
    """Get the global API key authenticator instance."""
    global _api_key_authenticator
    if _api_key_authenticator is None:
        _api_key_authenticator = APIKeyAuthenticator()
    return _api_key_authenticator


def validate_api_key(api_key: str) -> Dict[str, Any]:
    """
    Convenience function to validate an API key.

    Args:
        api_key: API key string

    Returns:
        Dict with 'valid' key and metadata if valid, or 'error' if invalid
    """
    result = get_api_key_authenticator().validate_key(api_key)

    if result.valid:
        return {
            "valid": True,
            "api_key_id": result.api_key_id,
            "external_agent_id": result.external_agent_id,
            "name": result.name,
            "scopes": list(result.scopes),
            "ecosystem_id": result.ecosystem_id,
            "rate_limit_tier": result.rate_limit_tier,
        }
    else:
        return {
            "valid": False,
            "error": result.error,
        }
