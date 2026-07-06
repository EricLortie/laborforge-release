"""
Password Policy Service

Implements enterprise-grade password policies:
- Complexity requirements (length, character classes)
- Common password blacklist checking
- Password history to prevent reuse
- Strength scoring
"""

import re
import hashlib
from typing import List, Tuple, Optional
from datetime import datetime, timezone

from modules.security.passwords import verify_password


# Password policy configuration (can be overridden via environment)
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
PASSWORD_REQUIRE_UPPERCASE = True
PASSWORD_REQUIRE_LOWERCASE = True
PASSWORD_REQUIRE_DIGIT = True
PASSWORD_REQUIRE_SPECIAL = True
PASSWORD_HISTORY_COUNT = 5  # Number of previous passwords to remember
PASSWORD_MIN_STRENGTH_SCORE = 3  # Minimum zxcvbn-style score (0-4)

# Common passwords to block (top 100 most common)
COMMON_PASSWORDS = {
    "password", "123456", "12345678", "qwerty", "abc123", "monkey", "1234567",
    "letmein", "trustno1", "dragon", "baseball", "iloveyou", "master", "sunshine",
    "ashley", "bailey", "shadow", "123123", "654321", "superman", "qazwsx",
    "michael", "football", "password1", "password123", "batman", "login",
    "passw0rd", "hello", "charlie", "donald", "password1234", "qwerty123",
    "admin", "welcome", "login123", "admin123", "root", "toor", "pass",
    "test", "guest", "changeme", "secret", "default", "administrator",
    "laborforge", "password!", "p@ssword", "p@ssw0rd", "welcome1", "welcome123",
}


class PasswordPolicyError(Exception):
    """Exception raised when password doesn't meet policy requirements."""

    def __init__(self, errors: List[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


class PasswordPolicy:
    """Service for validating password against security policies."""

    def __init__(
        self,
        min_length: int = PASSWORD_MIN_LENGTH,
        max_length: int = PASSWORD_MAX_LENGTH,
        require_uppercase: bool = PASSWORD_REQUIRE_UPPERCASE,
        require_lowercase: bool = PASSWORD_REQUIRE_LOWERCASE,
        require_digit: bool = PASSWORD_REQUIRE_DIGIT,
        require_special: bool = PASSWORD_REQUIRE_SPECIAL,
        history_count: int = PASSWORD_HISTORY_COUNT,
    ):
        self.min_length = min_length
        self.max_length = max_length
        self.require_uppercase = require_uppercase
        self.require_lowercase = require_lowercase
        self.require_digit = require_digit
        self.require_special = require_special
        self.history_count = history_count

    def validate(
        self,
        password: str,
        email: Optional[str] = None,
        username: Optional[str] = None,
        current_hash: Optional[str] = None,
        password_history: Optional[List[str]] = None,
    ) -> Tuple[bool, List[str]]:
        """
        Validate password against all policy requirements.

        Args:
            password: Password to validate
            email: User's email (for personal info check)
            username: User's username (for personal info check)
            current_hash: Current password hash (to prevent same password)
            password_history: List of previous password hashes

        Returns:
            Tuple of (is_valid, errors)
        """
        errors = []

        # Length checks
        if len(password) < self.min_length:
            errors.append(f"Password must be at least {self.min_length} characters")
        if len(password) > self.max_length:
            errors.append(f"Password must be at most {self.max_length} characters")

        # Character class checks
        if self.require_uppercase and not re.search(r"[A-Z]", password):
            errors.append("Password must contain at least one uppercase letter")
        if self.require_lowercase and not re.search(r"[a-z]", password):
            errors.append("Password must contain at least one lowercase letter")
        if self.require_digit and not re.search(r"\d", password):
            errors.append("Password must contain at least one digit")
        if self.require_special and not re.search(r"[!@#$%^&*(),.?\":{}|<>_\-+=\[\]\\;'/`~]", password):
            errors.append("Password must contain at least one special character")

        # Common password check
        if password.lower() in COMMON_PASSWORDS:
            errors.append("Password is too common. Please choose a more unique password")

        # Personal information check
        password_lower = password.lower()
        if email:
            email_local = email.split("@")[0].lower()
            if len(email_local) >= 4 and email_local in password_lower:
                errors.append("Password cannot contain your email address")
        if username:
            if len(username) >= 4 and username.lower() in password_lower:
                errors.append("Password cannot contain your username")

        # Same as current password check
        if current_hash and verify_password(password, current_hash):
            errors.append("New password must be different from current password")

        # Password history check
        if password_history:
            for old_hash in password_history[: self.history_count]:
                if verify_password(password, old_hash):
                    errors.append(
                        f"Password was used recently. "
                        f"Please choose a password you haven't used in your last {self.history_count} passwords"
                    )
                    break

        return len(errors) == 0, errors

    def calculate_strength(self, password: str) -> Tuple[int, str]:
        """
        Calculate password strength score.

        Returns:
            Tuple of (score, label) where score is 0-4 and label is descriptive
        """
        score = 0

        # Length bonus
        if len(password) >= 8:
            score += 1
        if len(password) >= 12:
            score += 1
        if len(password) >= 16:
            score += 1

        # Character class bonus
        has_upper = bool(re.search(r"[A-Z]", password))
        has_lower = bool(re.search(r"[a-z]", password))
        has_digit = bool(re.search(r"\d", password))
        has_special = bool(re.search(r"[!@#$%^&*(),.?\":{}|<>_\-+=\[\]\\;'/`~]", password))

        char_classes = sum([has_upper, has_lower, has_digit, has_special])
        if char_classes >= 3:
            score += 1
        if char_classes == 4:
            score += 1

        # Penalty for common patterns
        if password.lower() in COMMON_PASSWORDS:
            score = 0
        if re.search(r"(.)\1{2,}", password):  # Repeated characters
            score = max(0, score - 1)
        if re.search(r"(012|123|234|345|456|567|678|789|890)", password):  # Sequential digits
            score = max(0, score - 1)
        if re.search(r"(abc|bcd|cde|def|efg|fgh|ghi|hij|ijk|jkl|klm|lmn|mno|nop|opq|pqr|qrs|rst|stu|tuv|uvw|vwx|wxy|xyz)", password.lower()):
            score = max(0, score - 1)

        # Cap at 4
        score = min(4, score)

        # Label mapping
        labels = {
            0: "Very Weak",
            1: "Weak",
            2: "Fair",
            3: "Strong",
            4: "Very Strong",
        }

        return score, labels[score]


def validate_password(
    password: str,
    email: Optional[str] = None,
    username: Optional[str] = None,
    current_hash: Optional[str] = None,
    password_history: Optional[List[str]] = None,
) -> Tuple[bool, List[str]]:
    """
    Convenience function to validate password with default policy.

    Returns:
        Tuple of (is_valid, errors)
    """
    policy = PasswordPolicy()
    return policy.validate(password, email, username, current_hash, password_history)


def check_password_strength(password: str) -> Tuple[int, str]:
    """
    Convenience function to check password strength.

    Returns:
        Tuple of (score, label)
    """
    policy = PasswordPolicy()
    return policy.calculate_strength(password)


def add_to_password_history(user, old_password_hash: str, db) -> None:
    """
    Add a password hash to user's password history.

    Args:
        user: User model instance
        old_password_hash: Hash of password to add to history
        db: Database session
    """
    from modules.models import PasswordHistory

    # Add new entry
    history_entry = PasswordHistory(
        user_id=user.id,
        password_hash=old_password_hash,
        created_at=datetime.now(timezone.utc),
    )
    db.add(history_entry)

    # Clean up old entries beyond history count
    policy = PasswordPolicy()
    old_entries = (
        db.query(PasswordHistory)
        .filter(PasswordHistory.user_id == user.id)
        .order_by(PasswordHistory.created_at.desc())
        .offset(policy.history_count)
        .all()
    )
    for entry in old_entries:
        db.delete(entry)

    db.commit()


def get_password_history_hashes(user, db) -> List[str]:
    """
    Get list of previous password hashes for a user.

    Args:
        user: User model instance
        db: Database session

    Returns:
        List of password hashes (most recent first)
    """
    from modules.models import PasswordHistory

    policy = PasswordPolicy()
    entries = (
        db.query(PasswordHistory)
        .filter(PasswordHistory.user_id == user.id)
        .order_by(PasswordHistory.created_at.desc())
        .limit(policy.history_count)
        .all()
    )
    return [entry.password_hash for entry in entries]
