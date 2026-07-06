"""
Account Lockout Service

Implements account-level lockout protection:
- Track failed login attempts per user
- Lock accounts after threshold exceeded
- Automatic unlock after lockout period
- Notification of lockout events
"""

import os
from datetime import datetime, timedelta, timezone
from typing import Tuple, Optional

from modules.log_handlers_utils import StructuredLogger

logger = StructuredLogger("account_lockout")


# Lockout configuration (can be overridden via environment)
MAX_FAILED_ATTEMPTS = int(os.getenv("ACCOUNT_LOCKOUT_MAX_ATTEMPTS", "5"))
LOCKOUT_DURATION_MINUTES = int(os.getenv("ACCOUNT_LOCKOUT_DURATION_MINUTES", "15"))
PROGRESSIVE_LOCKOUT = os.getenv("ACCOUNT_LOCKOUT_PROGRESSIVE", "true").lower() == "true"


class AccountLockoutService:
    """Service for managing account lockout state."""

    def __init__(
        self,
        max_attempts: int = MAX_FAILED_ATTEMPTS,
        lockout_minutes: int = LOCKOUT_DURATION_MINUTES,
        progressive: bool = PROGRESSIVE_LOCKOUT,
    ):
        """
        Initialize lockout service.

        Args:
            max_attempts: Number of failed attempts before lockout
            lockout_minutes: Base lockout duration in minutes
            progressive: If True, lockout duration doubles with each lockout
        """
        self.max_attempts = max_attempts
        self.lockout_minutes = lockout_minutes
        self.progressive = progressive

    def is_locked(self, user) -> Tuple[bool, Optional[int]]:
        """
        Check if user account is currently locked.

        Args:
            user: User model instance

        Returns:
            Tuple of (is_locked, seconds_remaining)
        """
        if not user.locked_until:
            return False, None

        now = datetime.now(timezone.utc)
        if user.locked_until > now:
            remaining = int((user.locked_until - now).total_seconds())
            return True, remaining

        return False, None

    def record_failed_attempt(self, user, db, ip_address: Optional[str] = None) -> Tuple[bool, Optional[int]]:
        """
        Record a failed login attempt.

        Args:
            user: User model instance
            db: Database session
            ip_address: Optional IP address for logging

        Returns:
            Tuple of (is_now_locked, lockout_seconds)
        """
        now = datetime.now(timezone.utc)

        # Reset counter if last failure was too long ago (grace period)
        if user.last_failed_login_at:
            time_since_last = now - user.last_failed_login_at
            if time_since_last > timedelta(hours=24):
                user.failed_login_attempts = 0

        # Increment failed attempts
        user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
        user.last_failed_login_at = now

        # Check if should lock
        if user.failed_login_attempts >= self.max_attempts:
            # Calculate lockout duration
            lockout_duration = self.lockout_minutes

            if self.progressive:
                # Double the lockout for each consecutive lockout
                # Count how many times user hit max attempts
                lockout_count = user.failed_login_attempts // self.max_attempts
                lockout_duration = self.lockout_minutes * (2 ** (lockout_count - 1))
                # Cap at 24 hours
                lockout_duration = min(lockout_duration, 24 * 60)

            user.locked_until = now + timedelta(minutes=lockout_duration)

            logger.warning(
                "account.locked",
                {
                    "user_id": user.id,
                    "email_hash": self._hash_email(user.email),
                    "failed_attempts": user.failed_login_attempts,
                    "lockout_minutes": lockout_duration,
                    "ip_address": ip_address,
                },
                str(user.id),
                None,
            )

            db.commit()
            return True, lockout_duration * 60

        db.commit()
        return False, None

    def record_successful_login(self, user, db) -> None:
        """
        Record successful login - resets failed attempt counter.

        Args:
            user: User model instance
            db: Database session
        """
        if user.failed_login_attempts > 0 or user.locked_until:
            user.failed_login_attempts = 0
            user.locked_until = None
            user.last_failed_login_at = None
            db.commit()

    def unlock_account(self, user, db, admin_user=None) -> bool:
        """
        Manually unlock a user account (admin action).

        Args:
            user: User model instance to unlock
            db: Database session
            admin_user: Admin performing the unlock (for audit)

        Returns:
            True if account was locked and is now unlocked
        """
        was_locked = user.locked_until is not None

        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_failed_login_at = None
        db.commit()

        if was_locked:
            logger.info(
                "account.unlocked",
                {
                    "user_id": user.id,
                    "admin_id": admin_user.id if admin_user else None,
                    "reason": "manual_unlock",
                },
                str(admin_user.id) if admin_user else None,
                None,
            )

        return was_locked

    def get_remaining_attempts(self, user) -> int:
        """
        Get number of login attempts remaining before lockout.

        Args:
            user: User model instance

        Returns:
            Number of attempts remaining
        """
        attempts = user.failed_login_attempts or 0
        return max(0, self.max_attempts - attempts)

    def _hash_email(self, email: str) -> str:
        """Hash email for privacy in logs."""
        import hashlib

        return hashlib.sha256(email.lower().strip().encode()).hexdigest()[:16]


# Convenience functions
_service = AccountLockoutService()


def check_account_locked(user) -> Tuple[bool, Optional[int]]:
    """Check if account is locked."""
    return _service.is_locked(user)


def record_failed_login(user, db, ip_address: Optional[str] = None) -> Tuple[bool, Optional[int]]:
    """Record failed login attempt."""
    return _service.record_failed_attempt(user, db, ip_address)


def record_successful_login(user, db) -> None:
    """Record successful login."""
    _service.record_successful_login(user, db)


def unlock_account(user, db, admin_user=None) -> bool:
    """Manually unlock account."""
    return _service.unlock_account(user, db, admin_user)


def get_remaining_attempts(user) -> int:
    """Get remaining login attempts."""
    return _service.get_remaining_attempts(user)
