"""
Unit tests for MFA (Multi-Factor Authentication) Service

Tests:
- TOTP secret generation
- TOTP code verification
- Backup codes generation and usage
- QR URI generation
"""

import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime, timezone

from modules.security.mfa_service import (
    MFAService,
    setup_mfa,
    enable_mfa,
    verify_mfa,
    disable_mfa,
    regenerate_backup_codes,
)


class TestMFAService:
    """Test MFA service functionality."""

    @pytest.fixture
    def mfa_service(self):
        """Create MFA service instance."""
        return MFAService()

    @pytest.fixture
    def mock_user(self):
        """Create mock user for testing."""
        user = MagicMock()
        user.id = 1
        user.email = "test@example.com"
        user.mfa_enabled = False
        user.mfa_secret = None
        user.mfa_backup_codes = []
        user.mfa_enabled_at = None
        user.mfa_last_used_at = None
        return user

    @pytest.fixture
    def mock_db(self):
        """Create mock database session."""
        db = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock()
        return db

    def test_generate_secret(self, mfa_service):
        """Test TOTP secret generation."""
        secret = mfa_service.generate_secret()

        assert secret is not None
        assert len(secret) == 32  # Base32 encoded, 32 chars
        assert secret.isalnum()  # Base32 is alphanumeric

    def test_get_totp_uri(self, mfa_service):
        """Test TOTP URI generation for QR code."""
        import urllib.parse

        secret = mfa_service.generate_secret()
        email = "user@example.com"

        qr_uri = mfa_service.get_totp_uri(secret, email)

        assert qr_uri.startswith("otpauth://totp/")
        assert "LaborForge" in qr_uri
        # Email is URL-encoded in the URI
        assert urllib.parse.quote(email, safe='') in qr_uri or email.replace("@", "%40") in qr_uri
        assert secret in qr_uri

    def test_encrypt_decrypt_secret(self, mfa_service):
        """Test secret encryption and decryption."""
        original_secret = mfa_service.generate_secret()

        encrypted = mfa_service.encrypt_secret(original_secret)
        decrypted = mfa_service.decrypt_secret(encrypted)

        assert encrypted != original_secret
        assert decrypted == original_secret

    def test_verify_totp_valid_code(self, mfa_service):
        """Test TOTP verification with valid code."""
        import pyotp

        secret = mfa_service.generate_secret()
        totp = pyotp.TOTP(secret)
        valid_code = totp.now()

        is_valid = mfa_service.verify_totp(secret, valid_code)

        assert is_valid is True

    def test_verify_totp_invalid_code(self, mfa_service):
        """Test TOTP verification with invalid code."""
        secret = mfa_service.generate_secret()

        is_valid = mfa_service.verify_totp(secret, "000000")

        assert is_valid is False

    def test_verify_totp_wrong_format(self, mfa_service):
        """Test TOTP verification with wrong format."""
        secret = mfa_service.generate_secret()

        # Too short
        assert mfa_service.verify_totp(secret, "123") is False
        # Too long
        assert mfa_service.verify_totp(secret, "1234567") is False
        # Empty
        assert mfa_service.verify_totp(secret, "") is False

    def test_generate_backup_codes(self, mfa_service):
        """Test backup codes generation."""
        plain_codes, hashed_codes = mfa_service.generate_backup_codes()

        # Check plain codes
        assert len(plain_codes) == 10  # Default 10 codes
        for code in plain_codes:
            # Format: xxxx-xxxx (8 chars + hyphen)
            assert len(code) == 9
            assert code[4] == "-"

        # Check hashed codes
        assert len(hashed_codes) == 10
        for entry in hashed_codes:
            assert "hash" in entry
            assert "used" in entry
            assert entry["used"] is False

    def test_backup_codes_unique(self, mfa_service):
        """Test that backup codes are unique."""
        plain_codes, _ = mfa_service.generate_backup_codes()

        assert len(plain_codes) == len(set(plain_codes))  # All unique

    def test_verify_backup_code_valid(self, mfa_service):
        """Test backup code verification with valid code."""
        plain_codes, hashed_codes = mfa_service.generate_backup_codes()
        code_to_use = plain_codes[0]

        is_valid, updated_codes = mfa_service.verify_backup_code(code_to_use, hashed_codes)

        assert is_valid is True
        # Code should be marked as used
        used_count = sum(1 for c in updated_codes if c["used"])
        assert used_count == 1

    def test_verify_backup_code_invalid(self, mfa_service):
        """Test backup code verification with invalid code."""
        _, hashed_codes = mfa_service.generate_backup_codes()

        is_valid, updated_codes = mfa_service.verify_backup_code("wrong-code", hashed_codes)

        assert is_valid is False
        # No codes should be marked as used
        used_count = sum(1 for c in updated_codes if c["used"])
        assert used_count == 0

    def test_verify_backup_code_already_used(self, mfa_service):
        """Test backup code verification with already-used code."""
        plain_codes, hashed_codes = mfa_service.generate_backup_codes()
        code_to_use = plain_codes[0]

        # Use the code first time
        is_valid1, updated_codes = mfa_service.verify_backup_code(code_to_use, hashed_codes)
        assert is_valid1 is True

        # Try to use same code again
        is_valid2, _ = mfa_service.verify_backup_code(code_to_use, updated_codes)
        assert is_valid2 is False

    def test_verify_backup_code_case_insensitive(self, mfa_service):
        """Test backup codes are case-insensitive."""
        plain_codes, hashed_codes = mfa_service.generate_backup_codes()
        code = plain_codes[0].upper()  # Use uppercase

        is_valid, _ = mfa_service.verify_backup_code(code, hashed_codes)

        assert is_valid is True

    def test_verify_backup_code_without_hyphen(self, mfa_service):
        """Test backup codes work without hyphen."""
        plain_codes, hashed_codes = mfa_service.generate_backup_codes()
        code = plain_codes[0].replace("-", "")  # Remove hyphen

        is_valid, _ = mfa_service.verify_backup_code(code, hashed_codes)

        assert is_valid is True

    def test_count_remaining_backup_codes(self, mfa_service):
        """Test counting remaining backup codes."""
        plain_codes, hashed_codes = mfa_service.generate_backup_codes()

        count = mfa_service.count_remaining_backup_codes(hashed_codes)
        assert count == 10

        # Use one code
        mfa_service.verify_backup_code(plain_codes[0], hashed_codes)
        count = mfa_service.count_remaining_backup_codes(hashed_codes)
        assert count == 9

    def test_count_remaining_backup_codes_empty(self, mfa_service):
        """Test counting with empty/None codes."""
        assert mfa_service.count_remaining_backup_codes([]) == 0
        assert mfa_service.count_remaining_backup_codes(None) == 0


class TestMFAWorkflow:
    """Test complete MFA workflow functions."""

    @pytest.fixture
    def mock_user(self):
        """Create mock user."""
        user = MagicMock()
        user.id = 1
        user.email = "test@example.com"
        user.mfa_enabled = False
        user.mfa_secret = None
        user.mfa_backup_codes = []
        return user

    @pytest.fixture
    def mock_db(self):
        """Create mock database session."""
        db = MagicMock()
        return db

    def test_setup_mfa(self, mock_user, mock_db):
        """Test MFA setup workflow."""
        secret, qr_uri, backup_codes = setup_mfa(mock_user, mock_db)

        assert secret is not None
        assert len(secret) == 32
        assert qr_uri.startswith("otpauth://totp/")
        assert len(backup_codes) == 10
        assert mock_user.mfa_secret is not None  # Encrypted secret stored
        assert mock_user.mfa_backup_codes is not None
        mock_db.commit.assert_called()

    def test_enable_mfa_valid_code(self, mock_user, mock_db):
        """Test enabling MFA with valid code."""
        import pyotp

        # Setup MFA first
        secret, _, _ = setup_mfa(mock_user, mock_db)

        # Generate valid code
        totp = pyotp.TOTP(secret)
        valid_code = totp.now()

        result = enable_mfa(mock_user, valid_code, mock_db)

        assert result is True
        assert mock_user.mfa_enabled is True
        assert mock_user.mfa_enabled_at is not None

    def test_enable_mfa_invalid_code(self, mock_user, mock_db):
        """Test enabling MFA with invalid code fails."""
        # Setup MFA first
        setup_mfa(mock_user, mock_db)

        result = enable_mfa(mock_user, "000000", mock_db)

        assert result is False
        assert mock_user.mfa_enabled is False

    def test_enable_mfa_no_secret(self, mock_user, mock_db):
        """Test enabling MFA without secret fails."""
        mock_user.mfa_secret = None

        result = enable_mfa(mock_user, "123456", mock_db)

        assert result is False

    def test_verify_mfa_with_totp(self, mock_user, mock_db):
        """Test MFA verification with TOTP code."""
        import pyotp

        # Setup and enable MFA
        secret, _, _ = setup_mfa(mock_user, mock_db)
        totp = pyotp.TOTP(secret)
        enable_mfa(mock_user, totp.now(), mock_db)

        # Verify with new code
        valid_code = totp.now()
        success, code_type = verify_mfa(mock_user, valid_code, mock_db)

        assert success is True
        assert code_type == "totp"
        assert mock_user.mfa_last_used_at is not None

    def test_verify_mfa_with_backup_code(self, mock_user, mock_db):
        """Test MFA verification with backup code."""
        import pyotp

        # Setup MFA and get backup codes
        secret, _, backup_codes = setup_mfa(mock_user, mock_db)

        # Enable MFA (need valid TOTP)
        totp = pyotp.TOTP(secret)
        enable_mfa(mock_user, totp.now(), mock_db)

        # Verify with backup code
        success, code_type = verify_mfa(mock_user, backup_codes[0], mock_db)

        assert success is True
        assert code_type == "backup"

    def test_verify_mfa_invalid_code(self, mock_user, mock_db):
        """Test MFA verification with invalid code."""
        import pyotp

        # Setup and enable MFA
        secret, _, _ = setup_mfa(mock_user, mock_db)
        totp = pyotp.TOTP(secret)
        enable_mfa(mock_user, totp.now(), mock_db)

        # Verify with invalid code
        success, code_type = verify_mfa(mock_user, "000000", mock_db)

        assert success is False
        assert code_type == ""

    def test_verify_mfa_not_enabled(self, mock_user, mock_db):
        """Test MFA verification when not enabled."""
        mock_user.mfa_enabled = False

        success, code_type = verify_mfa(mock_user, "123456", mock_db)

        assert success is False
        assert code_type == ""

    def test_disable_mfa(self, mock_user, mock_db):
        """Test disabling MFA."""
        import pyotp

        # Setup and enable MFA
        secret, _, _ = setup_mfa(mock_user, mock_db)
        totp = pyotp.TOTP(secret)
        enable_mfa(mock_user, totp.now(), mock_db)

        assert mock_user.mfa_enabled is True

        # Disable MFA
        disable_mfa(mock_user, mock_db)

        assert mock_user.mfa_enabled is False
        assert mock_user.mfa_secret is None
        assert mock_user.mfa_backup_codes is None

    def test_regenerate_backup_codes(self, mock_user, mock_db):
        """Test regenerating backup codes."""
        import pyotp

        # Setup MFA
        secret, _, original_codes = setup_mfa(mock_user, mock_db)

        # Enable MFA
        totp = pyotp.TOTP(secret)
        enable_mfa(mock_user, totp.now(), mock_db)

        # Regenerate codes
        new_codes = regenerate_backup_codes(mock_user, mock_db)

        assert len(new_codes) == 10
        # New codes should be different from original
        assert set(new_codes) != set(original_codes)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
