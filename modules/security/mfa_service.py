"""
MFA (Multi-Factor Authentication) Service

Implements TOTP-based two-factor authentication with:
- TOTP secret generation and validation
- Backup codes generation and validation
- QR code generation for authenticator apps
"""

import secrets
import hashlib
import base64
import hmac
import struct
import time
from typing import Optional, Tuple, List
from datetime import datetime, timezone

import pyotp
from cryptography.fernet import Fernet
import os


# Encryption key for MFA secrets - must be set in production
MFA_ENCRYPTION_KEY = os.getenv("MFA_ENCRYPTION_KEY")


def _get_cipher():
    """Get Fernet cipher for encrypting/decrypting MFA secrets."""
    if not MFA_ENCRYPTION_KEY:
        # Generate a deterministic key from AUTH_SECRET for backwards compatibility
        auth_secret = os.getenv("AUTH_SECRET", "CHANGE_ME")
        key = hashlib.sha256(auth_secret.encode()).digest()
        return Fernet(base64.urlsafe_b64encode(key))
    return Fernet(MFA_ENCRYPTION_KEY.encode() if len(MFA_ENCRYPTION_KEY) == 44 else
                  base64.urlsafe_b64encode(hashlib.sha256(MFA_ENCRYPTION_KEY.encode()).digest()))


class MFAService:
    """Service for managing TOTP-based MFA."""

    # TOTP configuration
    TOTP_ISSUER = os.getenv("MFA_ISSUER", "LaborForge")
    TOTP_DIGITS = 6
    TOTP_INTERVAL = 30  # seconds
    TOTP_VALID_WINDOW = 1  # Allow 1 interval before/after for clock skew

    # Backup codes configuration
    BACKUP_CODE_COUNT = 10
    BACKUP_CODE_LENGTH = 8

    # Lockout configuration
    MAX_FAILED_ATTEMPTS = 5
    LOCKOUT_DURATION_MINUTES = 15

    def __init__(self):
        self.cipher = _get_cipher()

    def generate_secret(self) -> str:
        """
        Generate a new TOTP secret.

        Returns:
            Base32-encoded secret string
        """
        return pyotp.random_base32()

    def encrypt_secret(self, secret: str) -> str:
        """
        Encrypt a TOTP secret for storage.

        Args:
            secret: Plain base32 secret

        Returns:
            Encrypted secret string
        """
        return self.cipher.encrypt(secret.encode()).decode()

    def decrypt_secret(self, encrypted_secret: str) -> str:
        """
        Decrypt a stored TOTP secret.

        Args:
            encrypted_secret: Encrypted secret string

        Returns:
            Plain base32 secret
        """
        return self.cipher.decrypt(encrypted_secret.encode()).decode()

    def get_totp_uri(self, secret: str, email: str) -> str:
        """
        Generate TOTP provisioning URI for QR code.

        Args:
            secret: Base32-encoded TOTP secret
            email: User's email address

        Returns:
            otpauth:// URI for authenticator apps
        """
        totp = pyotp.TOTP(secret)
        return totp.provisioning_uri(name=email, issuer_name=self.TOTP_ISSUER)

    def verify_totp(self, secret: str, code: str) -> bool:
        """
        Verify a TOTP code.

        Args:
            secret: Base32-encoded TOTP secret
            code: 6-digit code from authenticator

        Returns:
            True if code is valid
        """
        if not code or len(code) != self.TOTP_DIGITS:
            return False

        try:
            totp = pyotp.TOTP(secret)
            return totp.verify(code, valid_window=self.TOTP_VALID_WINDOW)
        except Exception:
            return False

    def generate_backup_codes(self) -> Tuple[List[str], List[dict]]:
        """
        Generate backup codes for MFA recovery.

        Returns:
            Tuple of (plain_codes, hashed_codes)
            - plain_codes: List of plaintext codes to show user once
            - hashed_codes: List of {hash: str, used: bool} for storage
        """
        plain_codes = []
        hashed_codes = []

        for _ in range(self.BACKUP_CODE_COUNT):
            # Generate random code (e.g., "a1b2-c3d4")
            code = secrets.token_hex(self.BACKUP_CODE_LENGTH // 2)
            code = f"{code[:4]}-{code[4:]}"
            plain_codes.append(code)

            # Hash for storage
            code_hash = hashlib.sha256(code.lower().replace("-", "").encode()).hexdigest()
            hashed_codes.append({"hash": code_hash, "used": False})

        return plain_codes, hashed_codes

    def verify_backup_code(self, code: str, hashed_codes: List[dict]) -> Tuple[bool, List[dict]]:
        """
        Verify and consume a backup code.

        Args:
            code: Backup code entered by user
            hashed_codes: List of {hash: str, used: bool} from database

        Returns:
            Tuple of (is_valid, updated_codes)
            - is_valid: True if code is valid and unused
            - updated_codes: Updated list with code marked as used
        """
        if not code or not hashed_codes:
            return False, hashed_codes

        # Normalize code
        code_normalized = code.lower().replace("-", "").replace(" ", "")
        code_hash = hashlib.sha256(code_normalized.encode()).hexdigest()

        # Find matching unused code
        for entry in hashed_codes:
            if entry["hash"] == code_hash and not entry["used"]:
                entry["used"] = True
                return True, hashed_codes

        return False, hashed_codes

    def count_remaining_backup_codes(self, hashed_codes: List[dict]) -> int:
        """Count remaining unused backup codes."""
        if not hashed_codes:
            return 0
        return sum(1 for entry in hashed_codes if not entry.get("used", True))


def setup_mfa(user, db) -> Tuple[str, str, List[str]]:
    """
    Initialize MFA setup for a user.

    Args:
        user: User model instance
        db: Database session

    Returns:
        Tuple of (secret, qr_uri, backup_codes)
    """
    service = MFAService()

    # Generate new secret
    secret = service.generate_secret()
    encrypted_secret = service.encrypt_secret(secret)

    # Generate backup codes
    plain_codes, hashed_codes = service.generate_backup_codes()

    # Store encrypted secret and hashed backup codes (not enabled yet)
    user.mfa_secret = encrypted_secret
    user.mfa_backup_codes = hashed_codes
    db.commit()

    # Generate QR code URI
    qr_uri = service.get_totp_uri(secret, user.email)

    return secret, qr_uri, plain_codes


def enable_mfa(user, code: str, db) -> bool:
    """
    Enable MFA after verifying initial TOTP code.

    Args:
        user: User model instance
        code: TOTP code from authenticator
        db: Database session

    Returns:
        True if MFA was enabled successfully
    """
    if not user.mfa_secret:
        return False

    service = MFAService()

    # Decrypt and verify
    try:
        secret = service.decrypt_secret(user.mfa_secret)
        if not service.verify_totp(secret, code):
            return False
    except Exception:
        return False

    # Enable MFA
    user.mfa_enabled = True
    user.mfa_enabled_at = datetime.now(timezone.utc)
    db.commit()

    return True


def verify_mfa(user, code: str, db) -> Tuple[bool, str]:
    """
    Verify MFA code (TOTP or backup code).

    Args:
        user: User model instance
        code: TOTP code or backup code
        db: Database session

    Returns:
        Tuple of (success, code_type) where code_type is "totp" or "backup"
    """
    if not user.mfa_enabled or not user.mfa_secret:
        return False, ""

    service = MFAService()

    # Try TOTP first
    try:
        secret = service.decrypt_secret(user.mfa_secret)
        if service.verify_totp(secret, code):
            user.mfa_last_used_at = datetime.now(timezone.utc)
            db.commit()
            return True, "totp"
    except Exception:
        pass

    # Try backup code
    if user.mfa_backup_codes:
        valid, updated_codes = service.verify_backup_code(code, user.mfa_backup_codes)
        if valid:
            user.mfa_backup_codes = updated_codes
            user.mfa_last_used_at = datetime.now(timezone.utc)
            db.commit()
            return True, "backup"

    return False, ""


def disable_mfa(user, db) -> bool:
    """
    Disable MFA for a user.

    Args:
        user: User model instance
        db: Database session

    Returns:
        True if MFA was disabled
    """
    user.mfa_enabled = False
    user.mfa_secret = None
    user.mfa_backup_codes = None
    user.mfa_enabled_at = None
    user.mfa_last_used_at = None
    db.commit()
    return True


def regenerate_backup_codes(user, db) -> List[str]:
    """
    Regenerate backup codes for a user.

    Args:
        user: User model instance
        db: Database session

    Returns:
        List of new plaintext backup codes
    """
    service = MFAService()
    plain_codes, hashed_codes = service.generate_backup_codes()
    user.mfa_backup_codes = hashed_codes
    db.commit()
    return plain_codes
