"""
Unit tests for Account Lockout Service

Tests:
- Failed login attempt tracking
- Account lockout after threshold
- Progressive lockout duration
- Account unlock functionality
"""

import pytest
from unittest.mock import MagicMock
from datetime import datetime, timedelta, timezone

from modules.security.account_lockout import (
    AccountLockoutService,
    check_account_locked,
    record_failed_login,
    record_successful_login,
    unlock_account,
    get_remaining_attempts,
)


class TestAccountLockoutService:
    """Test account lockout service functionality."""

    @pytest.fixture
    def service(self):
        """Create lockout service with test settings."""
        return AccountLockoutService(
            max_attempts=3, lockout_minutes=15, progressive=False
        )

    @pytest.fixture
    def progressive_service(self):
        """Create lockout service with progressive lockout."""
        return AccountLockoutService(
            max_attempts=3, lockout_minutes=15, progressive=True
        )

    @pytest.fixture
    def mock_user(self):
        """Create mock user."""
        user = MagicMock()
        user.id = 1
        user.email = "test@example.com"
        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_failed_login_at = None
        return user

    @pytest.fixture
    def mock_db(self):
        """Create mock database session."""
        db = MagicMock()
        db.commit = MagicMock()
        return db

    def test_is_locked_not_locked(self, service, mock_user):
        """Test is_locked returns False for unlocked account."""
        mock_user.locked_until = None

        is_locked, remaining = service.is_locked(mock_user)

        assert is_locked is False
        assert remaining is None

    def test_is_locked_currently_locked(self, service, mock_user):
        """Test is_locked returns True for locked account."""
        mock_user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=10)

        is_locked, remaining = service.is_locked(mock_user)

        assert is_locked is True
        assert remaining is not None
        assert remaining > 0

    def test_is_locked_expired(self, service, mock_user):
        """Test is_locked returns False for expired lockout."""
        mock_user.locked_until = datetime.now(timezone.utc) - timedelta(minutes=1)

        is_locked, remaining = service.is_locked(mock_user)

        assert is_locked is False

    def test_record_failed_attempt_increments(self, service, mock_user, mock_db):
        """Test failed attempt increments counter."""
        service.record_failed_attempt(mock_user, mock_db)

        assert mock_user.failed_login_attempts == 1
        mock_db.commit.assert_called()

    def test_record_failed_attempt_locks_at_threshold(self, service, mock_user, mock_db):
        """Test account locks after max attempts."""
        # Record failures up to threshold
        for _ in range(3):
            is_locked, lockout_seconds = service.record_failed_attempt(mock_user, mock_db)

        assert is_locked is True
        assert mock_user.locked_until is not None
        assert lockout_seconds == 15 * 60  # 15 minutes in seconds

    def test_record_failed_attempt_no_lock_below_threshold(
        self, service, mock_user, mock_db
    ):
        """Test account not locked below threshold."""
        # Record 2 failures (below threshold of 3)
        for _ in range(2):
            is_locked, _ = service.record_failed_attempt(mock_user, mock_db)

        assert is_locked is False
        assert mock_user.locked_until is None

    def test_progressive_lockout(self, progressive_service, mock_user, mock_db):
        """Test progressive lockout duration."""
        # First lockout: 15 minutes
        for _ in range(3):
            progressive_service.record_failed_attempt(mock_user, mock_db)

        # Clear lockout but keep attempt count
        first_lockout = mock_user.locked_until
        mock_user.locked_until = None

        # Second lockout: 30 minutes (doubled)
        for _ in range(3):
            is_locked, lockout_seconds = progressive_service.record_failed_attempt(
                mock_user, mock_db
            )

        # Should be 30 minutes (15 * 2)
        assert lockout_seconds == 30 * 60

    def test_progressive_lockout_capped_at_24_hours(
        self, progressive_service, mock_user, mock_db
    ):
        """Test progressive lockout caps at 24 hours."""
        # Simulate many lockouts to exceed 24 hours
        mock_user.failed_login_attempts = 30  # Many failed attempts

        is_locked, lockout_seconds = progressive_service.record_failed_attempt(
            mock_user, mock_db
        )

        # Should cap at 24 hours
        assert lockout_seconds <= 24 * 60 * 60

    def test_record_successful_login_resets(self, service, mock_user, mock_db):
        """Test successful login resets failed attempts."""
        mock_user.failed_login_attempts = 2
        mock_user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=10)

        service.record_successful_login(mock_user, mock_db)

        assert mock_user.failed_login_attempts == 0
        assert mock_user.locked_until is None
        mock_db.commit.assert_called()

    def test_record_successful_login_no_op_clean_user(
        self, service, mock_user, mock_db
    ):
        """Test successful login does nothing for clean user."""
        mock_user.failed_login_attempts = 0
        mock_user.locked_until = None

        service.record_successful_login(mock_user, mock_db)

        # commit should not be called for clean user
        mock_db.commit.assert_not_called()

    def test_unlock_account(self, service, mock_user, mock_db):
        """Test manual account unlock."""
        mock_user.failed_login_attempts = 5
        mock_user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=10)

        was_locked = service.unlock_account(mock_user, mock_db)

        assert was_locked is True
        assert mock_user.failed_login_attempts == 0
        assert mock_user.locked_until is None

    def test_unlock_account_not_locked(self, service, mock_user, mock_db):
        """Test unlock on unlocked account returns False."""
        mock_user.locked_until = None

        was_locked = service.unlock_account(mock_user, mock_db)

        assert was_locked is False

    def test_get_remaining_attempts(self, service, mock_user):
        """Test getting remaining attempts."""
        mock_user.failed_login_attempts = 1

        remaining = service.get_remaining_attempts(mock_user)

        assert remaining == 2  # 3 max - 1 used

    def test_get_remaining_attempts_zero(self, service, mock_user):
        """Test remaining attempts doesn't go negative."""
        mock_user.failed_login_attempts = 5

        remaining = service.get_remaining_attempts(mock_user)

        assert remaining == 0

    def test_grace_period_resets_counter(self, service, mock_user, mock_db):
        """Test failed attempts reset after 24 hour grace period."""
        mock_user.failed_login_attempts = 2
        mock_user.last_failed_login_at = datetime.now(timezone.utc) - timedelta(hours=25)

        service.record_failed_attempt(mock_user, mock_db)

        # Counter should reset to 1, not increment to 3
        assert mock_user.failed_login_attempts == 1


class TestConvenienceFunctions:
    """Test module-level convenience functions."""

    @pytest.fixture
    def mock_user(self):
        """Create mock user."""
        user = MagicMock()
        user.id = 1
        user.email = "test@example.com"
        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_failed_login_at = None
        return user

    @pytest.fixture
    def mock_db(self):
        """Create mock database session."""
        return MagicMock()

    def test_check_account_locked(self, mock_user):
        """Test check_account_locked function."""
        mock_user.locked_until = None

        is_locked, remaining = check_account_locked(mock_user)

        assert is_locked is False

    def test_record_failed_login(self, mock_user, mock_db):
        """Test record_failed_login function."""
        is_locked, _ = record_failed_login(mock_user, mock_db)

        assert mock_user.failed_login_attempts == 1

    def test_record_successful_login(self, mock_user, mock_db):
        """Test record_successful_login function."""
        mock_user.failed_login_attempts = 2

        record_successful_login(mock_user, mock_db)

        assert mock_user.failed_login_attempts == 0

    def test_unlock_account(self, mock_user, mock_db):
        """Test unlock_account function."""
        mock_user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=10)

        was_locked = unlock_account(mock_user, mock_db)

        assert was_locked is True

    def test_get_remaining_attempts(self, mock_user):
        """Test get_remaining_attempts function."""
        remaining = get_remaining_attempts(mock_user)

        assert remaining == 5  # Default max


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
