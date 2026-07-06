"""
Credential Cache Encryption

Separate Fernet encryption for Redis cache (defense in depth).
Uses different key derivation parameters than database encryption to ensure
that compromising one key doesn't automatically compromise the other.

Security Design:
- Different salt than DB encryption: "laborforge_redis_cache_v1"
- Fewer PBKDF2 iterations (100,000 vs 600,000) for cache speed
- Credentials encrypted before Redis storage, decrypted on retrieval
- Memory-safe: plaintext only exists during active use
"""

import os
import base64
import hashlib
import logging
import threading
from typing import Optional
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

logger = logging.getLogger(__name__)

# Cache-specific salt (different from DB encryption)
CACHE_ENCRYPTION_SALT = b"laborforge_redis_cache_v1"

# Fewer iterations for cache speed (still secure but optimized for frequent access)
# 100,000 iterations is still well above minimum recommendations for cache use
CACHE_KDF_ITERATIONS = 100_000


class CredentialCacheEncryption:
    """
    Encryption handler for Redis-cached credentials.

    This provides a separate encryption layer for cached credentials,
    ensuring defense in depth. Even if Redis is compromised, credentials
    remain encrypted with a key derived from the application secret.

    Usage:
        encryptor = CredentialCacheEncryption()
        encrypted = encryptor.encrypt("sk-api-key-12345")
        plaintext = encryptor.decrypt(encrypted)
    """

    _instance: Optional["CredentialCacheEncryption"] = None
    _encryption_key: Optional[bytes] = None
    _fernet: Optional[Fernet] = None
    _lock = threading.Lock()
    _initialized: bool = False

    def __new__(cls) -> "CredentialCacheEncryption":
        """Thread-safe singleton pattern for key reuse across the application."""
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
            # Ensure initialization happens while holding lock
            if not cls._instance._initialized:
                cls._instance._initialize()
                cls._instance._initialized = True
        return cls._instance

    def _initialize(self) -> None:
        """Initialize encryption key from environment."""
        # First, check for dedicated cache encryption key
        cache_key = os.getenv("CREDENTIAL_CACHE_ENCRYPTION_KEY")
        if cache_key:
            try:
                decoded = base64.urlsafe_b64decode(
                    cache_key + "=" * (-len(cache_key) % 4)
                )
                self._fernet = Fernet(base64.urlsafe_b64encode(decoded))
                logger.info("Credential cache encryption initialized with dedicated key")
                return
            except Exception as e:
                logger.warning(f"Invalid CREDENTIAL_CACHE_ENCRYPTION_KEY: {e}")

        # Fall back to deriving from APP_SECRET with cache-specific parameters
        app_secret = os.getenv("APP_SECRET", "")
        if not app_secret:
            # Check if we're in production - refuse to start with insecure key
            env = os.getenv("ENVIRONMENT", "").lower()
            if env in ("production", "prod", "live"):
                raise ValueError(
                    "APP_SECRET is required for credential cache encryption in production. "
                    "Set APP_SECRET or CREDENTIAL_CACHE_ENCRYPTION_KEY environment variable."
                )
            # Development fallback only
            app_secret = "dev-only-insecure-key-for-credential-cache"
            logger.warning(
                "Using insecure development key for credential cache encryption - "
                "DO NOT USE IN PRODUCTION"
            )

        # Derive key using cache-specific salt and iterations
        self._encryption_key = self._derive_key(app_secret)
        self._fernet = Fernet(self._encryption_key)
        logger.info("Credential cache encryption initialized with derived key")

    def _derive_key(self, secret: str) -> bytes:
        """
        Derive encryption key from secret using PBKDF2.

        Uses different salt and iteration count than DB encryption
        to ensure keys are independent.
        """
        # Combine base salt with a hash of the secret for additional entropy
        salt = CACHE_ENCRYPTION_SALT + hashlib.sha256(
            f"cache_salt_{secret[:8]}".encode()
        ).digest()[:8]

        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=CACHE_KDF_ITERATIONS,
        )
        return base64.urlsafe_b64encode(kdf.derive(secret.encode()))

    def encrypt(self, plaintext: str) -> str:
        """
        Encrypt a credential value for Redis storage.

        Args:
            plaintext: The credential value to encrypt

        Returns:
            Base64-encoded encrypted value safe for Redis storage
        """
        if not plaintext:
            return ""

        try:
            encrypted = self._fernet.encrypt(plaintext.encode("utf-8"))
            return base64.urlsafe_b64encode(encrypted).decode("utf-8")
        except Exception as e:
            logger.error(f"Credential cache encryption failed: {e}")
            raise ValueError("Failed to encrypt credential for cache") from e

    def decrypt(self, ciphertext: str) -> str:
        """
        Decrypt a credential value from Redis storage.

        Args:
            ciphertext: The encrypted value from Redis

        Returns:
            Decrypted credential value

        Raises:
            ValueError: If decryption fails (wrong key, corrupted data)
        """
        if not ciphertext:
            return ""

        try:
            encrypted_bytes = base64.urlsafe_b64decode(
                ciphertext + "=" * (-len(ciphertext) % 4)
            )
            decrypted = self._fernet.decrypt(encrypted_bytes)
            return decrypted.decode("utf-8")
        except InvalidToken:
            logger.error("Credential cache decryption failed - invalid token")
            raise ValueError("Failed to decrypt cached credential - key may have changed")
        except Exception as e:
            logger.error(f"Credential cache decryption failed: {e}")
            raise ValueError("Failed to decrypt cached credential") from e

    def is_encrypted(self, value: str) -> bool:
        """
        Check if a value appears to be encrypted by this module.

        This is a heuristic check based on the encoding pattern.
        """
        if not value:
            return False

        try:
            # Encrypted values are base64-encoded Fernet tokens
            decoded = base64.urlsafe_b64decode(
                value + "=" * (-len(value) % 4)
            )
            # Fernet tokens start with a version byte (0x80) and timestamp
            return len(decoded) > 0 and decoded[0] == 0x80
        except Exception:
            return False

    @classmethod
    def reset(cls) -> None:
        """
        Reset the singleton instance.

        Useful for testing or when encryption keys change.
        """
        with cls._lock:
            cls._instance = None
            cls._encryption_key = None
            cls._fernet = None
            cls._initialized = False


# Convenience functions for module-level usage
def get_cache_encryptor() -> CredentialCacheEncryption:
    """Get the credential cache encryption singleton."""
    return CredentialCacheEncryption()


def encrypt_for_cache(plaintext: str) -> str:
    """Encrypt a credential for Redis cache storage."""
    return get_cache_encryptor().encrypt(plaintext)


def decrypt_from_cache(ciphertext: str) -> str:
    """Decrypt a credential from Redis cache storage."""
    return get_cache_encryptor().decrypt(ciphertext)
