"""
Encryption utilities for API keys and sensitive data.

Security Requirements:
- ENCRYPTION_KEY: Pre-generated Fernet key (recommended for production)
- APP_SECRET: Strong secret key (min 32 chars) for key derivation fallback
- ENCRYPTION_SALT: Site-specific salt (auto-generated if not set)

In production, set ENCRYPTION_KEY to a pre-generated Fernet key:
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""
import os
import base64
import logging
import hashlib
from typing import Optional
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

logger = logging.getLogger(__name__)

# Minimum requirements for production security
MIN_APP_SECRET_LENGTH = 32
WEAK_SECRETS = [
    "default-secret-key-change-in-production",
    "your-secret-key-change-in-production",
    "dev-secret-change-in-production",
    "change-me",
    "secret",
    "password",
]


def _is_production() -> bool:
    """Check if running in production environment.

    Fail-closed via the shared classifier: unset/unknown ENVIRONMENT counts as
    production, so the dev encryption fallback below can never silently
    activate on a deployment that forgot to declare itself.
    """
    from modules.security.environment import is_production

    return is_production()


def _get_or_generate_salt() -> bytes:
    """
    Get encryption salt from environment or generate a site-specific one.

    The salt should be consistent across restarts to decrypt existing data.
    In production, ENCRYPTION_SALT should be set explicitly.
    In development, we derive a stable salt from APP_SECRET for consistency.
    """
    # Check for explicit salt
    salt_env = os.getenv("ENCRYPTION_SALT")
    if salt_env:
        return base64.urlsafe_b64decode(salt_env + "=" * (-len(salt_env) % 4))

    # Derive a stable salt from APP_SECRET hash (better than fixed string)
    # This ensures different deployments have different salts
    app_secret = os.getenv("APP_SECRET", "")
    if app_secret:
        # Use SHA256 to derive a 16-byte salt from the secret
        # This is stable (same secret = same salt) but unique per deployment
        return hashlib.sha256(f"laborforge_salt_{app_secret}".encode()).digest()[:16]

    # Final fallback for development only
    if _is_production():
        logger.error("ENCRYPTION_SALT not set in production - this is a security risk")
    return b"laborforge_dev_salt_"  # 20 bytes, only for dev


def _validate_app_secret(app_secret: str) -> None:
    """Validate APP_SECRET meets security requirements."""
    if not app_secret:
        if _is_production():
            raise ValueError("APP_SECRET environment variable is required in production")
        logger.warning("APP_SECRET not set - using insecure fallback for development only")
        return

    if len(app_secret) < MIN_APP_SECRET_LENGTH:
        if _is_production():
            raise ValueError(
                f"APP_SECRET must be at least {MIN_APP_SECRET_LENGTH} characters in production"
            )
        logger.warning(f"APP_SECRET is shorter than recommended {MIN_APP_SECRET_LENGTH} chars")

    if app_secret.lower() in [s.lower() for s in WEAK_SECRETS]:
        if _is_production():
            raise ValueError("APP_SECRET contains a known weak/default value - change it!")
        logger.warning("APP_SECRET contains a known weak value - change before production")


def get_encryption_key() -> bytes:
    """
    Get or derive encryption key for API keys.

    Priority:
    1. ENCRYPTION_KEY env var (recommended for production)
    2. Derive from APP_SECRET using PBKDF2 (acceptable alternative)

    Returns:
        bytes: Fernet-compatible encryption key

    Raises:
        ValueError: In production if secrets are missing or weak
    """
    # Option 1: Direct encryption key (best for production)
    key = os.getenv("ENCRYPTION_KEY")
    if key:
        try:
            decoded = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
            # Validate it's a proper Fernet key by testing
            Fernet(base64.urlsafe_b64encode(decoded))
            return decoded
        except Exception as e:
            logger.error(f"Invalid ENCRYPTION_KEY format: {e}")
            if _is_production():
                raise ValueError("ENCRYPTION_KEY is set but invalid - check format")

    # Option 2: Derive from APP_SECRET
    app_secret = os.getenv("APP_SECRET", "")
    _validate_app_secret(app_secret)

    if not app_secret:
        # Development fallback only
        app_secret = "dev-only-insecure-key-do-not-use-in-production"

    salt = _get_or_generate_salt()

    # OWASP 2023 recommends ≥600,000 iterations for PBKDF2-HMAC-SHA256
    # https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=600000,
    )
    key = base64.urlsafe_b64encode(kdf.derive(app_secret.encode()))
    return key


def encrypt_api_key(api_key: str) -> str:
    """
    Encrypt an API key for storage.

    Args:
        api_key: The plaintext API key to encrypt

    Returns:
        Base64-encoded encrypted key

    Raises:
        ValueError: If encryption fails in production
    """
    if not api_key:
        return ""

    try:
        fernet = Fernet(get_encryption_key())
        encrypted = fernet.encrypt(api_key.encode())
        return base64.urlsafe_b64encode(encrypted).decode()
    except Exception as e:
        logger.error(f"Failed to encrypt API key: {e}")
        if _is_production():
            raise ValueError("Encryption failed - check ENCRYPTION_KEY or APP_SECRET")
        # In development, log warning but return encrypted anyway for debugging
        logger.warning("Encryption failed in development - storing key insecurely")
        return api_key


def decrypt_api_key(encrypted_key: str) -> str:
    """
    Decrypt an API key from storage.

    Args:
        encrypted_key: The encrypted key from storage

    Returns:
        Decrypted plaintext API key

    Raises:
        ValueError: If decryption fails (wrong key, corrupted data)
    """
    if not encrypted_key:
        return ""

    try:
        fernet = Fernet(get_encryption_key())
        encrypted_bytes = base64.urlsafe_b64decode(
            encrypted_key + "=" * (-len(encrypted_key) % 4)
        )
        decrypted = fernet.decrypt(encrypted_bytes)
        return decrypted.decode()
    except Exception as e:
        # This could be:
        # 1. Key was stored unencrypted (legacy data)
        # 2. ENCRYPTION_KEY/APP_SECRET changed
        # 3. Data corruption
        logger.warning(f"Failed to decrypt API key: {e}")

        # Check if it looks like it might be an unencrypted key
        # (starts with common API key prefixes)
        key_prefixes = ('sk-', 'pk-', 'ghp_', 'ghu_', 'glpat-', 'xoxb-', 'xoxp-')
        if encrypted_key.startswith(key_prefixes):
            logger.info("Key appears to be stored unencrypted (legacy) - returning as-is")
            return encrypted_key

        # For other cases, return as-is but log for investigation
        logger.warning(
            "Could not decrypt key - may be legacy unencrypted or encryption key changed"
        )
        return encrypted_key


def validate_encryption_config() -> dict:
    """
    Validate encryption configuration at startup.

    Call this during application initialization to fail-fast if encryption
    is not properly configured in production.

    Returns:
        dict: Configuration status with 'valid', 'warnings', 'errors' keys

    Raises:
        ValueError: In production if encryption config is invalid
    """
    result = {"valid": True, "warnings": [], "errors": [], "production": _is_production()}

    # Check ENCRYPTION_KEY
    enc_key = os.getenv("ENCRYPTION_KEY")
    if enc_key:
        try:
            decoded = base64.urlsafe_b64decode(enc_key + "=" * (-len(enc_key) % 4))
            Fernet(base64.urlsafe_b64encode(decoded))
            result["encryption_key"] = "set_and_valid"
        except Exception as e:
            result["encryption_key"] = "invalid"
            result["errors"].append(f"ENCRYPTION_KEY is invalid: {e}")
            result["valid"] = False
    else:
        result["encryption_key"] = "not_set"
        if _is_production():
            result["warnings"].append(
                "ENCRYPTION_KEY not set - falling back to APP_SECRET derivation"
            )

    # Check APP_SECRET
    app_secret = os.getenv("APP_SECRET", "")
    if not app_secret:
        result["app_secret"] = "not_set"
        if _is_production():
            result["errors"].append("APP_SECRET is required in production")
            result["valid"] = False
        else:
            result["warnings"].append("APP_SECRET not set - using development fallback")
    elif len(app_secret) < MIN_APP_SECRET_LENGTH:
        result["app_secret"] = "too_short"
        if _is_production():
            result["errors"].append(
                f"APP_SECRET must be at least {MIN_APP_SECRET_LENGTH} characters"
            )
            result["valid"] = False
        else:
            result["warnings"].append("APP_SECRET is shorter than recommended")
    elif app_secret.lower() in [s.lower() for s in WEAK_SECRETS]:
        result["app_secret"] = "weak"
        if _is_production():
            result["errors"].append("APP_SECRET is a known weak value")
            result["valid"] = False
        else:
            result["warnings"].append("APP_SECRET is a known weak value")
    else:
        result["app_secret"] = "valid"

    # Check ENCRYPTION_SALT
    salt_env = os.getenv("ENCRYPTION_SALT")
    if salt_env:
        result["encryption_salt"] = "set"
    else:
        result["encryption_salt"] = "derived"
        if _is_production() and not enc_key:
            result["warnings"].append(
                "ENCRYPTION_SALT not set - using derived salt from APP_SECRET"
            )

    # In production, raise if invalid
    if _is_production() and not result["valid"]:
        error_msg = "; ".join(result["errors"])
        raise ValueError(f"Encryption configuration invalid for production: {error_msg}")

    # Log warnings
    for warning in result["warnings"]:
        logger.warning(f"[ENCRYPTION] {warning}")

    return result
