"""
Token Security — generic token generation, hashing, and verification.

Provides cryptographically secure handling for any one-way token whose
plaintext should never live in the database. Use cases:

- External-agent registration tokens
- External-agent access tokens (Bearer auth)
- User-issued API keys
- Conversation share-link URLs
- Ecosystem-membership invite emails

Design:
- Tokens are hashed with SHA-256 before storage. Verification recomputes the
  hash and uses :func:`hmac.compare_digest` so a timing attack cannot recover
  the secret.
- The known-prefix (e.g. ``reg_``, ``lf_ext_``) is preserved in cleartext
  inside the stored hash (``{prefix}${digest}``). That lets ops eyeball the
  database and tell what kind of credential a row holds without leaking the
  secret itself.
- Every token kind shares one core generator/hasher; type-specific
  generators are thin wrappers that hard-code the prefix. Adding a new kind
  is a one-liner.
"""

import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Canonical prefixes. Ordered most-specific first (``lf_ext_`` must be checked
# before ``lf_``) — the matcher returns the first prefix the raw token starts
# with.
# ---------------------------------------------------------------------------
PREFIX_REGISTRATION = "reg_"
PREFIX_ACCESS = "lf_ext_"
PREFIX_USER_API_KEY = "lf_"
PREFIX_SHARE = "share_"
PREFIX_INVITE = "inv_"
# ``int_`` is the one-shot token that authorises an existing agent to
# install an integration on its tenant's behalf — issued by an admin
# (or another agent) via ``POST /api/integration-invites/issue`` and
# consumed by ``integration_self.accept_invite``. Distinct from
# ``inv_`` (ecosystem-membership) and ``reg_`` (external-agent
# registration) — see Phase 1 of
# ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``.
PREFIX_INTEGRATION = "int_"

_KNOWN_PREFIXES: Tuple[str, ...] = (
    PREFIX_ACCESS,         # must precede PREFIX_USER_API_KEY (both start with "lf_")
    PREFIX_REGISTRATION,
    PREFIX_USER_API_KEY,
    PREFIX_SHARE,
    PREFIX_INVITE,
    PREFIX_INTEGRATION,
)

# Security knobs
_ENTROPY_BYTES = 32  # 256 bits — token_urlsafe yields ~43 base64url chars
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_DURATION_MINUTES = 15


# ---------------------------------------------------------------------------
# Core: generate, hash, verify
# ---------------------------------------------------------------------------

def _generate(prefix: str) -> Tuple[str, str]:
    """Return ``(raw_token, stored_hash)`` for a given prefix.

    Internal — call one of the public ``generate_*_token`` helpers below.
    """
    raw_token = f"{prefix}{secrets.token_urlsafe(_ENTROPY_BYTES)}"
    return raw_token, hash_token(raw_token)


def hash_token(raw_token: str) -> str:
    """Hash a raw token for storage.

    Format: ``{prefix}${sha256_hex}`` if the token starts with a known prefix,
    otherwise ``${sha256_hex}``. The leading ``$`` is the unambiguous marker
    that separates 'this is hashed' from 'this is plaintext'.
    """
    if not raw_token:
        raise ValueError("Token cannot be empty")

    digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    for prefix in _KNOWN_PREFIXES:
        if raw_token.startswith(prefix):
            return f"{prefix}${digest}"
    return f"${digest}"


def verify_token(raw_token: str, stored_hash: str) -> bool:
    """Timing-safe verification of a presented raw token."""
    if not raw_token or not stored_hash:
        return False
    try:
        return hmac.compare_digest(hash_token(raw_token), stored_hash)
    except Exception as exc:  # pragma: no cover — defensive
        logger.warning("Token verification error: %s", exc)
        return False


# ---------------------------------------------------------------------------
# Public, type-specific generators. All return ``(raw, stored_hash)``.
# ---------------------------------------------------------------------------

def generate_registration_token() -> Tuple[str, str]:
    """One-shot token sent to a pending agent so they can complete registration."""
    return _generate(PREFIX_REGISTRATION)


def generate_access_token() -> Tuple[str, str]:
    """Long-lived bearer presented by external agents on every request."""
    return _generate(PREFIX_ACCESS)


def generate_user_api_key() -> Tuple[str, str]:
    """User-issued key for programmatic access via the user's own identity."""
    return _generate(PREFIX_USER_API_KEY)


def generate_share_token() -> Tuple[str, str]:
    """Conversation share-link token embedded in public URLs."""
    return _generate(PREFIX_SHARE)


def generate_invite_token() -> Tuple[str, str]:
    """One-shot ecosystem-membership invite token sent by email."""
    return _generate(PREFIX_INVITE)


def generate_integration_invite_token() -> Tuple[str, str]:
    """One-shot ``int_*`` token issued by an admin (or another agent)
    authorising an existing agent to install an integration on its
    tenant's behalf. Consumed by ``integration_self.accept_invite``.
    See Phase 1 of ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``."""
    return _generate(PREFIX_INTEGRATION)


# ---------------------------------------------------------------------------
# Identification helpers
# ---------------------------------------------------------------------------

def extract_token_prefix(stored_hash: str) -> Optional[str]:
    """Return the prefix from a stored hash, or ``None`` if unprefixed."""
    if not stored_hash:
        return None
    for prefix in _KNOWN_PREFIXES:
        if stored_hash.startswith(f"{prefix}$"):
            return prefix
    return None


def is_registration_token(value: str) -> bool:
    """True if ``value`` is a registration token (raw or hashed)."""
    return bool(value) and value.startswith(PREFIX_REGISTRATION)


def is_access_token(value: str) -> bool:
    """True if ``value`` is an access token (raw or hashed)."""
    return bool(value) and value.startswith(PREFIX_ACCESS)


def is_hashed(stored_value: str) -> bool:
    """True if ``stored_value`` already looks like our stored-hash format.

    Hashed format always contains ``$`` as the prefix/digest separator;
    raw tokens (``token_urlsafe`` output) never contain ``$``.
    """
    return bool(stored_value) and "$" in stored_value


def needs_migration(stored_value: str) -> bool:
    """True if ``stored_value`` looks like plaintext that should be hashed."""
    if not stored_value:
        return False
    return not is_hashed(stored_value)


# ---------------------------------------------------------------------------
# Brute-force protection (in-memory; promote to Redis for multi-process)
# ---------------------------------------------------------------------------

class TokenAttemptTracker:
    """Track failed token attempts per identifier (IP, agent slug, etc.)."""

    def __init__(self) -> None:
        self._attempts: dict[str, list[datetime]] = {}
        self._lockouts: dict[str, datetime] = {}

    def record_failed_attempt(self, identifier: str) -> None:
        now = datetime.now(timezone.utc)
        self._attempts.setdefault(identifier, []).append(now)

        cutoff = now - timedelta(minutes=LOCKOUT_DURATION_MINUTES)
        self._attempts[identifier] = [t for t in self._attempts[identifier] if t > cutoff]

        if len(self._attempts[identifier]) >= MAX_FAILED_ATTEMPTS:
            self._lockouts[identifier] = now + timedelta(minutes=LOCKOUT_DURATION_MINUTES)
            logger.warning("Token brute-force protection: locked out %s", identifier)

    def is_locked_out(self, identifier: str) -> bool:
        lockout_until = self._lockouts.get(identifier)
        if lockout_until is None:
            return False
        if datetime.now(timezone.utc) >= lockout_until:
            self._lockouts.pop(identifier, None)
            self._attempts.pop(identifier, None)
            return False
        return True

    def get_lockout_remaining(self, identifier: str) -> Optional[int]:
        lockout_until = self._lockouts.get(identifier)
        if lockout_until is None:
            return None
        remaining = (lockout_until - datetime.now(timezone.utc)).total_seconds()
        return int(remaining) if remaining > 0 else None

    def clear_attempts(self, identifier: str) -> None:
        self._attempts.pop(identifier, None)
        self._lockouts.pop(identifier, None)


_attempt_tracker = TokenAttemptTracker()


def get_attempt_tracker() -> TokenAttemptTracker:
    """Return the process-global attempt tracker."""
    return _attempt_tracker


# ---------------------------------------------------------------------------
# Back-compat aliases (kept for older import sites)
# ---------------------------------------------------------------------------

REGISTRATION_TOKEN_PREFIX = PREFIX_REGISTRATION
ACCESS_TOKEN_PREFIX = PREFIX_ACCESS
TOKEN_BYTES = _ENTROPY_BYTES
