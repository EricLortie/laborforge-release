"""
Password Gate Service

Business logic for site-wide and ecosystem password protection.
Handles password verification, session management, and unlock state checking.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, TypedDict, Literal

from sqlalchemy.orm import Session

from modules.models import (
    SitePasswordProtection,
    PasswordUnlockSession,
    Ecosystem,
    User,
)
from modules.security.passwords import hash_password, verify_password


class PasswordGateStatus(TypedDict):
    """Status of password protection for a request."""
    site_protected: bool
    site_unlocked: bool
    ecosystem_protected: bool
    ecosystem_unlocked: bool
    protection_mode: str
    message: Optional[str]
    expected_launch_date: Optional[str]


class UnlockResult(TypedDict):
    """Result of a password verification attempt."""
    success: bool
    token: Optional[str]
    expires_at: Optional[str]
    error: Optional[str]


class PasswordGateService:
    """Service for managing password protection."""

    COOKIE_NAME_SITE = "lf_site_unlock"
    COOKIE_NAME_ECOSYSTEM = "lf_eco_unlock"
    TOKEN_LENGTH = 32

    def __init__(self, db: Session):
        self.db = db

    # -------------------------------------------------------------------------
    # Site Protection
    # -------------------------------------------------------------------------

    def get_site_protection(self) -> Optional[SitePasswordProtection]:
        """Get the current site protection configuration."""
        return self.db.query(SitePasswordProtection).first()

    def is_site_protected(self) -> bool:
        """Check if site-wide protection is enabled."""
        config = self.get_site_protection()
        return config is not None and config.enabled

    def configure_site_protection(
        self,
        enabled: bool,
        password: Optional[str] = None,
        protection_mode: str = "view_only",
        bypass_authenticated: bool = True,
        bypass_superuser: bool = True,
        allowed_paths: Optional[list[str]] = None,
        message: Optional[str] = None,
        expected_launch_date: Optional[datetime] = None,
        unlock_duration_hours: int = 24,
    ) -> SitePasswordProtection:
        """Configure site-wide password protection."""
        config = self.get_site_protection()

        if config is None:
            config = SitePasswordProtection()
            self.db.add(config)

        config.enabled = enabled
        config.protection_mode = protection_mode
        config.bypass_authenticated = bypass_authenticated
        config.bypass_superuser = bypass_superuser
        config.allowed_paths = allowed_paths or []
        config.message = message
        config.expected_launch_date = expected_launch_date
        config.unlock_duration_hours = unlock_duration_hours

        # Only update password if a new one is provided
        if password is not None:
            config.password_hash = hash_password(password)

        self.db.commit()
        self.db.refresh(config)
        return config

    def verify_site_password(
        self,
        password: str,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> UnlockResult:
        """Verify the site password and create an unlock session."""
        config = self.get_site_protection()

        if not config or not config.enabled:
            return {"success": False, "token": None, "expires_at": None, "error": "Site protection is not enabled"}

        if not config.password_hash:
            return {"success": False, "token": None, "expires_at": None, "error": "No password configured"}

        if not verify_password(password, config.password_hash):
            return {"success": False, "token": None, "expires_at": None, "error": "Invalid password"}

        # Create unlock session
        token = secrets.token_urlsafe(self.TOKEN_LENGTH)
        token_hash = self._hash_token(token)
        expires_at = datetime.now(timezone.utc) + timedelta(hours=config.unlock_duration_hours)

        session = PasswordUnlockSession(
            token_hash=token_hash,
            scope="site",
            ecosystem_id=None,
            ip_address=ip_address,
            user_agent=user_agent,
            expires_at=expires_at,
            is_active=True,
        )
        self.db.add(session)
        self.db.commit()

        return {
            "success": True,
            "token": token,
            "expires_at": expires_at.isoformat(),
            "error": None,
        }

    def check_site_unlock(self, token: Optional[str]) -> bool:
        """Check if a token represents a valid site unlock."""
        if not token:
            return False

        token_hash = self._hash_token(token)
        session = self.db.query(PasswordUnlockSession).filter(
            PasswordUnlockSession.token_hash == token_hash,
            PasswordUnlockSession.scope == "site",
            PasswordUnlockSession.is_active == True,
            PasswordUnlockSession.expires_at > datetime.now(timezone.utc),
        ).first()

        return session is not None

    # -------------------------------------------------------------------------
    # Ecosystem Protection
    # -------------------------------------------------------------------------

    def is_ecosystem_protected(self, ecosystem: Ecosystem) -> bool:
        """Check if an ecosystem has password protection enabled."""
        settings = ecosystem.settings or {}
        protection = settings.get("password_protection", {})
        return protection.get("enabled", False) and ecosystem.password_protection_hash is not None

    def get_ecosystem_protection_settings(self, ecosystem: Ecosystem) -> dict:
        """Get password protection settings for an ecosystem."""
        settings = ecosystem.settings or {}
        return settings.get("password_protection", {
            "enabled": False,
            "mode": "view_only",
            "bypass_authenticated": True,
            "bypass_members": True,
            "message": None,
        })

    def configure_ecosystem_protection(
        self,
        ecosystem: Ecosystem,
        enabled: bool,
        password: Optional[str] = None,
        mode: str = "view_only",
        bypass_authenticated: bool = True,
        bypass_members: bool = True,
        message: Optional[str] = None,
    ) -> Ecosystem:
        """Configure password protection for an ecosystem."""
        settings = ecosystem.settings or {}
        settings["password_protection"] = {
            "enabled": enabled,
            "mode": mode,
            "bypass_authenticated": bypass_authenticated,
            "bypass_members": bypass_members,
            "message": message,
        }
        ecosystem.settings = settings

        # Only update password if a new one is provided
        if password is not None:
            ecosystem.password_protection_hash = hash_password(password)

        self.db.commit()
        self.db.refresh(ecosystem)
        return ecosystem

    def verify_ecosystem_password(
        self,
        ecosystem: Ecosystem,
        password: str,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> UnlockResult:
        """Verify an ecosystem password and create an unlock session."""
        if not self.is_ecosystem_protected(ecosystem):
            return {"success": False, "token": None, "expires_at": None, "error": "Ecosystem protection is not enabled"}

        if not ecosystem.password_protection_hash:
            return {"success": False, "token": None, "expires_at": None, "error": "No password configured"}

        if not verify_password(password, ecosystem.password_protection_hash):
            return {"success": False, "token": None, "expires_at": None, "error": "Invalid password"}

        # Create unlock session - default 24 hours
        token = secrets.token_urlsafe(self.TOKEN_LENGTH)
        token_hash = self._hash_token(token)
        expires_at = datetime.now(timezone.utc) + timedelta(hours=24)

        session = PasswordUnlockSession(
            token_hash=token_hash,
            scope="ecosystem",
            ecosystem_id=ecosystem.id,
            ip_address=ip_address,
            user_agent=user_agent,
            expires_at=expires_at,
            is_active=True,
        )
        self.db.add(session)
        self.db.commit()

        return {
            "success": True,
            "token": token,
            "expires_at": expires_at.isoformat(),
            "error": None,
        }

    def check_ecosystem_unlock(self, ecosystem_id: int, token: Optional[str]) -> bool:
        """Check if a token represents a valid ecosystem unlock."""
        if not token:
            return False

        token_hash = self._hash_token(token)
        session = self.db.query(PasswordUnlockSession).filter(
            PasswordUnlockSession.token_hash == token_hash,
            PasswordUnlockSession.scope == "ecosystem",
            PasswordUnlockSession.ecosystem_id == ecosystem_id,
            PasswordUnlockSession.is_active == True,
            PasswordUnlockSession.expires_at > datetime.now(timezone.utc),
        ).first()

        return session is not None

    # -------------------------------------------------------------------------
    # Bypass Checks
    # -------------------------------------------------------------------------

    def should_bypass_site_protection(
        self,
        user: Optional[User],
        path: str,
    ) -> bool:
        """Check if the request should bypass site protection."""
        config = self.get_site_protection()
        if not config or not config.enabled:
            return True

        # Check allowed paths
        allowed_paths = config.allowed_paths or []
        for allowed in allowed_paths:
            if path.startswith(allowed):
                return True

        # Check superuser bypass
        if config.bypass_superuser and user and user.is_superuser:
            return True

        # Check authenticated user bypass
        if config.bypass_authenticated and user and user.is_active:
            return True

        return False

    def should_bypass_ecosystem_protection(
        self,
        ecosystem: Ecosystem,
        user: Optional[User],
    ) -> bool:
        """Check if the request should bypass ecosystem protection."""
        if not self.is_ecosystem_protected(ecosystem):
            return True

        settings = self.get_ecosystem_protection_settings(ecosystem)

        # Check superuser
        if user and user.is_superuser:
            return True

        # Check authenticated user bypass
        if settings.get("bypass_authenticated", True) and user and user.is_active:
            # Also check membership if bypass_members is set
            if settings.get("bypass_members", True):
                # Check if user is a member of this ecosystem
                for membership in user.memberships:
                    if membership.ecosystem_id == ecosystem.id:
                        return True
            else:
                return True

        return False

    # -------------------------------------------------------------------------
    # Status
    # -------------------------------------------------------------------------

    def get_status(
        self,
        site_unlock_token: Optional[str] = None,
        ecosystem: Optional[Ecosystem] = None,
        ecosystem_unlock_token: Optional[str] = None,
    ) -> PasswordGateStatus:
        """Get the current password protection status."""
        config = self.get_site_protection()

        site_protected = config is not None and config.enabled
        site_unlocked = self.check_site_unlock(site_unlock_token) if site_protected else True

        ecosystem_protected = False
        ecosystem_unlocked = True
        protection_mode = "view_only"
        message = None
        expected_launch_date = None

        if config:
            protection_mode = config.protection_mode
            message = config.message
            expected_launch_date = config.expected_launch_date.isoformat() if config.expected_launch_date else None

        if ecosystem:
            ecosystem_protected = self.is_ecosystem_protected(ecosystem)
            if ecosystem_protected:
                ecosystem_unlocked = self.check_ecosystem_unlock(ecosystem.id, ecosystem_unlock_token)
                settings = self.get_ecosystem_protection_settings(ecosystem)
                if settings.get("message"):
                    message = settings.get("message")

        return {
            "site_protected": site_protected,
            "site_unlocked": site_unlocked,
            "ecosystem_protected": ecosystem_protected,
            "ecosystem_unlocked": ecosystem_unlocked,
            "protection_mode": protection_mode,
            "message": message,
            "expected_launch_date": expected_launch_date,
        }

    # -------------------------------------------------------------------------
    # Session Management
    # -------------------------------------------------------------------------

    def invalidate_session(self, token: str) -> bool:
        """Invalidate an unlock session."""
        token_hash = self._hash_token(token)
        session = self.db.query(PasswordUnlockSession).filter(
            PasswordUnlockSession.token_hash == token_hash,
            PasswordUnlockSession.is_active == True,
        ).first()

        if session:
            session.is_active = False
            self.db.commit()
            return True
        return False

    def cleanup_expired_sessions(self) -> int:
        """Remove expired unlock sessions. Returns count of removed sessions."""
        now = datetime.now(timezone.utc)
        result = self.db.query(PasswordUnlockSession).filter(
            PasswordUnlockSession.expires_at < now,
        ).delete()
        self.db.commit()
        return result

    # -------------------------------------------------------------------------
    # Utilities
    # -------------------------------------------------------------------------

    @staticmethod
    def _hash_token(token: str) -> str:
        """Hash a token for storage."""
        return hashlib.sha256(token.encode()).hexdigest()
