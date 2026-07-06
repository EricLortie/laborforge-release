"""
Magic Link Service

Passwordless login: generate short-lived single-use login tokens, email them
to the user, and verify them at login time. Sits alongside
EmailVerificationService and follows the same token-hash storage pattern.
"""

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional
from sqlalchemy.orm import Session

from modules.models import User, MagicLinkToken

logger = logging.getLogger(__name__)

# Platform-level auth email (login links) goes out through the admin
# ecosystem's default email provider — users are platform entities and have
# no tenant email provider of their own.
ADMIN_ECOSYSTEM_ID = 1


class MagicLinkService:
    """Handle magic-link login tokens and flow."""

    TOKEN_EXPIRY_MINUTES = 15
    REQUEST_COOLDOWN_SECONDS = 60

    @classmethod
    def generate_token(cls, user: User, db: Session, requested_ip: Optional[str] = None) -> str:
        """
        Generate and store a magic-link token, invalidating any outstanding ones.

        Returns:
            The raw token (URL-safe); only its SHA-256 hash is stored.
        """
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode()).hexdigest()

        # Single outstanding link per user: invalidate unused tokens
        db.query(MagicLinkToken).filter(
            MagicLinkToken.user_id == user.id,
            MagicLinkToken.used_at.is_(None),
        ).update({"used_at": datetime.now(timezone.utc)})

        record = MagicLinkToken(
            user_id=user.id,
            token_hash=token_hash,
            email=user.email,
            requested_ip=requested_ip,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=cls.TOKEN_EXPIRY_MINUTES),
        )
        db.add(record)
        db.commit()

        logger.info(f"Generated magic-link token for user {user.id}")
        return token

    @classmethod
    def in_cooldown(cls, user: User, db: Session) -> bool:
        """True if the user requested a link too recently to send another."""
        recent = db.query(MagicLinkToken).filter(
            MagicLinkToken.user_id == user.id,
            MagicLinkToken.created_at > datetime.now(timezone.utc) - timedelta(seconds=cls.REQUEST_COOLDOWN_SECONDS),
        ).first()
        return recent is not None

    @classmethod
    async def send_magic_link_email(
        cls,
        to_email: str,
        display_name: str,
        token: str,
        frontend_url: str = "https://laborforge.io",
    ) -> bool:
        """
        Email the login link via the admin ecosystem's default email provider.

        Takes plain strings (not ORM objects) and owns its DB session so it
        can run as a fire-and-forget task after the request session closes.
        """
        login_url = f"{frontend_url}/login/magic?token={token}"

        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from modules.services.email_service import EmailService

            result = await EmailService(db, ADMIN_ECOSYSTEM_ID).send_email(
                to=[to_email],
                subject="Your sign-in link",
                body=(
                    f"Hi {display_name},\n\n"
                    f"Use this link to sign in to LaborForge:\n\n{login_url}\n\n"
                    f"The link expires in {cls.TOKEN_EXPIRY_MINUTES} minutes and can be used once. "
                    "If you didn't request it, you can ignore this email."
                ),
                body_html=(
                    f"<p>Hi {display_name},</p>"
                    f'<p><a href="{login_url}">Click here to sign in to LaborForge</a></p>'
                    f"<p>The link expires in {cls.TOKEN_EXPIRY_MINUTES} minutes and can be used once. "
                    "If you didn't request it, you can ignore this email.</p>"
                ),
                tags=["auth", "magic-link"],
            )

            if not getattr(result, "success", False):
                logger.error(
                    f"Magic-link email send failed for {to_email!r}: "
                    f"{getattr(result, 'error_message', 'unknown error')}"
                )
                return False

            logger.info(f"Sent magic-link email to {to_email!r}")
            return True

        except Exception as e:
            # Covers no-configured-provider (ValueError) and provider errors.
            # The login URL itself is never logged — it is a live credential.
            logger.error(f"Failed to send magic-link email to {to_email!r}: {e}")
            return False
        finally:
            db.close()

    @classmethod
    def verify_token(cls, token: str, db: Session) -> Optional[User]:
        """
        Consume a magic-link token.

        Returns the User when the token is valid, unexpired, unused, and the
        account is still active with an unchanged email. Marks it used.
        """
        token_hash = hashlib.sha256(token.encode()).hexdigest()

        record = db.query(MagicLinkToken).filter(
            MagicLinkToken.token_hash == token_hash,
            MagicLinkToken.expires_at > datetime.now(timezone.utc),
            MagicLinkToken.used_at.is_(None),
        ).first()

        if not record:
            logger.warning("Invalid or expired magic-link token")
            return None

        user = db.query(User).filter(User.id == record.user_id).first()
        if not user:
            logger.error(f"User not found for magic-link token {record.id}")
            return None

        if user.email != record.email:
            logger.warning(
                f"Email mismatch for user {user.id}: magic link was for "
                f"{record.email}, current is {user.email}"
            )
            return None

        if not user.is_active:
            logger.warning(f"Magic-link login refused for inactive user {user.id}")
            return None

        record.used_at = datetime.now(timezone.utc)
        db.commit()

        logger.info(f"Magic-link token verified for user {user.id}")
        return user
