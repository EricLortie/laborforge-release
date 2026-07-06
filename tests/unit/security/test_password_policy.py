"""
Unit tests for Password Policy Service

Tests:
- Password complexity requirements
- Common password detection
- Password history checking
- Password strength scoring
"""

import pytest
from unittest.mock import MagicMock, patch

from modules.security.password_policy import (
    PasswordPolicy,
    PasswordPolicyError,
    validate_password,
    check_password_strength,
    COMMON_PASSWORDS,
)


class TestPasswordComplexity:
    """Test password complexity requirements."""

    @pytest.fixture
    def policy(self):
        """Create password policy with default settings."""
        return PasswordPolicy()

    @pytest.fixture
    def lenient_policy(self):
        """Create lenient password policy."""
        return PasswordPolicy(
            min_length=4,
            require_uppercase=False,
            require_lowercase=False,
            require_digit=False,
            require_special=False,
        )

    def test_valid_password(self, policy):
        """Test that valid password passes all checks."""
        is_valid, errors = policy.validate("SecurePass123!")

        assert is_valid is True
        assert errors == []

    def test_too_short(self, policy):
        """Test password too short is rejected."""
        is_valid, errors = policy.validate("Ab1!")

        assert is_valid is False
        assert any("at least" in e for e in errors)

    def test_too_long(self, policy):
        """Test password too long is rejected."""
        long_password = "A" * 129 + "a1!"

        is_valid, errors = policy.validate(long_password)

        assert is_valid is False
        assert any("at most" in e for e in errors)

    def test_missing_uppercase(self, policy):
        """Test password without uppercase is rejected."""
        is_valid, errors = policy.validate("securepass123!")

        assert is_valid is False
        assert any("uppercase" in e for e in errors)

    def test_missing_lowercase(self, policy):
        """Test password without lowercase is rejected."""
        is_valid, errors = policy.validate("SECUREPASS123!")

        assert is_valid is False
        assert any("lowercase" in e for e in errors)

    def test_missing_digit(self, policy):
        """Test password without digit is rejected."""
        is_valid, errors = policy.validate("SecurePassword!")

        assert is_valid is False
        assert any("digit" in e for e in errors)

    def test_missing_special(self, policy):
        """Test password without special character is rejected."""
        is_valid, errors = policy.validate("SecurePass123")

        assert is_valid is False
        assert any("special" in e for e in errors)

    def test_multiple_violations(self, policy):
        """Test multiple violations are reported."""
        is_valid, errors = policy.validate("weak")

        assert is_valid is False
        assert len(errors) >= 3  # At least length, uppercase, digit, special

    def test_lenient_policy(self, lenient_policy):
        """Test lenient policy accepts simple passwords."""
        is_valid, errors = lenient_policy.validate("simple")

        assert is_valid is True
        assert errors == []


class TestCommonPasswords:
    """Test common password detection."""

    @pytest.fixture
    def policy(self):
        return PasswordPolicy()

    def test_common_password_rejected(self, policy):
        """Test common passwords are rejected."""
        common_passwords = ["password", "123456", "qwerty", "admin"]

        for pwd in common_passwords:
            is_valid, errors = policy.validate(pwd)
            assert is_valid is False
            assert any("common" in e.lower() for e in errors), f"Should reject: {pwd}"

    def test_common_password_case_insensitive(self, policy):
        """Test common password check is case-insensitive."""
        is_valid, errors = policy.validate("PASSWORD")

        assert is_valid is False
        assert any("common" in e.lower() for e in errors)

    def test_unique_password_accepted(self, policy):
        """Test unique passwords are accepted."""
        is_valid, _ = policy.validate("UniqueP@ss2024!")

        assert is_valid is True


class TestPersonalInfoCheck:
    """Test password containing personal info check."""

    @pytest.fixture
    def policy(self):
        return PasswordPolicy()

    def test_password_contains_email(self, policy):
        """Test password containing email is rejected."""
        is_valid, errors = policy.validate(
            "johnsmith123!", email="johnsmith@example.com"
        )

        assert is_valid is False
        assert any("email" in e.lower() for e in errors)

    def test_password_contains_username(self, policy):
        """Test password containing username is rejected."""
        is_valid, errors = policy.validate("JohnDoe2024!", username="JohnDoe")

        assert is_valid is False
        assert any("username" in e.lower() for e in errors)

    def test_short_email_ignored(self, policy):
        """Test short email parts are ignored."""
        # Email local part less than 4 chars should be ignored
        is_valid, errors = policy.validate("abc123ABC!", email="ab@example.com")

        # Should not be rejected for email match
        assert not any("email" in e.lower() for e in errors)


class TestPasswordHistory:
    """Test password history checking."""

    @pytest.fixture
    def policy(self):
        return PasswordPolicy(history_count=3)

    def test_same_as_current_rejected(self, policy):
        """Test password same as current is rejected."""
        from modules.security.passwords import hash_password

        current_hash = hash_password("CurrentPass123!")

        is_valid, errors = policy.validate("CurrentPass123!", current_hash=current_hash)

        assert is_valid is False
        assert any("different" in e.lower() for e in errors)

    def test_in_history_rejected(self, policy):
        """Test password in history is rejected."""
        from modules.security.passwords import hash_password

        history = [
            hash_password("OldPass1!"),
            hash_password("OldPass2!"),
            hash_password("OldPass3!"),
        ]

        is_valid, errors = policy.validate("OldPass2!", password_history=history)

        assert is_valid is False
        assert any("recently" in e.lower() for e in errors)

    def test_beyond_history_accepted(self, policy):
        """Test password beyond history limit is accepted."""
        from modules.security.passwords import hash_password

        # With history_count=3, fourth password should be accepted
        history = [
            hash_password("OldPass1!"),
            hash_password("OldPass2!"),
            hash_password("OldPass3!"),
        ]

        # New password not in the history
        is_valid, _ = policy.validate("BrandNewPass123!", password_history=history)

        assert is_valid is True


class TestPasswordStrength:
    """Test password strength calculation."""

    @pytest.fixture
    def policy(self):
        return PasswordPolicy()

    def test_very_weak_password(self, policy):
        """Test very weak password gets score 0."""
        score, label = policy.calculate_strength("password")

        assert score == 0
        assert label == "Very Weak"

    def test_weak_password(self, policy):
        """Test weak password gets low score."""
        score, label = policy.calculate_strength("password1")

        assert score <= 1
        assert label in ["Very Weak", "Weak"]

    def test_fair_password(self, policy):
        """Test fair password gets medium score."""
        score, label = policy.calculate_strength("Password12")

        assert score == 2
        assert label == "Fair"

    def test_strong_password(self, policy):
        """Test strong password gets high score."""
        score, label = policy.calculate_strength("SecurePass123!")

        assert score >= 3
        assert label in ["Strong", "Very Strong"]

    def test_very_strong_password(self, policy):
        """Test very strong password gets score 4."""
        score, label = policy.calculate_strength("V3ryS3cur3P@ssw0rd!!")

        assert score == 4
        assert label == "Very Strong"

    def test_sequential_digits_penalty(self, policy):
        """Test sequential digits reduce score."""
        score_with, _ = policy.calculate_strength("Pass123abc!")
        score_without, _ = policy.calculate_strength("Pass159abc!")

        assert score_with < score_without

    def test_repeated_chars_penalty(self, policy):
        """Test repeated characters reduce score."""
        score_with, _ = policy.calculate_strength("Passsword123!")
        score_without, _ = policy.calculate_strength("Password123!")

        assert score_with <= score_without


class TestConvenienceFunctions:
    """Test module-level convenience functions."""

    def test_validate_password(self):
        """Test validate_password function."""
        is_valid, errors = validate_password("SecurePass123!")

        assert is_valid is True
        assert errors == []

    def test_check_password_strength(self):
        """Test check_password_strength function."""
        score, label = check_password_strength("SecurePass123!")

        assert isinstance(score, int)
        assert 0 <= score <= 4
        assert isinstance(label, str)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
