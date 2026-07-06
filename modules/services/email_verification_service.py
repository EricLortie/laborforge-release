"""
Email Verification Service

Handles email verification token generation, validation, and email sending.
"""

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional
from sqlalchemy.orm import Session

from modules.models import User, EmailVerification

logger = logging.getLogger(__name__)


class EmailVerificationService:
    """Handle email verification tokens and flow."""

    TOKEN_EXPIRY_HOURS = 24

    @classmethod
    def generate_verification_token(cls, user: User, db: Session) -> str:
        """
        Generate and store a verification token.

        Args:
            user: User to generate token for
            db: Database session

        Returns:
            The raw verification token (URL-safe)
        """
        # Generate a secure token
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode()).hexdigest()

        # Invalidate any existing tokens for this user
        db.query(EmailVerification).filter(
            EmailVerification.user_id == user.id,
            EmailVerification.used_at.is_(None),
        ).update({"used_at": datetime.now(timezone.utc)})

        # Create new verification record
        verification = EmailVerification(
            user_id=user.id,
            token_hash=token_hash,
            email=user.email,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=cls.TOKEN_EXPIRY_HOURS),
        )
        db.add(verification)
        db.commit()

        logger.info(f"Generated email verification token for user {user.id}")
        return token

    @classmethod
    async def send_verification_email(
        cls,
        user: User,
        token: str,
        frontend_url: str = "https://laborforge.io",
    ) -> bool:
        """
        Send verification email to user.

        Args:
            user: User to send email to
            token: Raw verification token
            frontend_url: Base URL for verification link

        Returns:
            True if email was sent successfully
        """
        verify_url = f"{frontend_url}/verify-email?token={token}"

        # Runs as a fire-and-forget task (see resend_verification), so it
        # owns its session rather than borrowing the caller's.
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            # Import email service dynamically to avoid circular imports
            from modules.services.email_service import EmailService

            # Platform auth email goes out through the admin ecosystem's
            # default provider (users are platform-level entities).
            result = await EmailService(db, 1).send_email(
                to=[user.email],
                subject="Verify your email address",
                body=(
                    f"Hi {user.first_name or user.username},\n\n"
                    f"Verify your email address for LaborForge:\n\n{verify_url}\n\n"
                    f"The link expires in {cls.TOKEN_EXPIRY_HOURS} hours."
                ),
                body_html=(
                    f"<p>Hi {user.first_name or user.username},</p>"
                    f'<p><a href="{verify_url}">Click here to verify your email address</a></p>'
                    f"<p>The link expires in {cls.TOKEN_EXPIRY_HOURS} hours.</p>"
                ),
                tags=["auth", "email-verification"],
            )

            if not getattr(result, "success", False):
                logger.error(
                    f"Verification email send failed for user {user.id}: "
                    f"{getattr(result, 'error_message', 'unknown error')}"
                )
                return False

            logger.info(f"Sent verification email to user {user.id}")
            return True

        except Exception as e:
            # Covers no-configured-provider (ValueError) and provider errors.
            logger.error(f"Failed to send verification email to user {user.id}: {e}")
            return False
        finally:
            db.close()

    @classmethod
    def verify_token(cls, token: str, db: Session) -> Optional[User]:
        """
        Verify a token and mark the user's email as verified.

        Args:
            token: Raw verification token from URL
            db: Database session

        Returns:
            User if verification successful, None otherwise
        """
        token_hash = hashlib.sha256(token.encode()).hexdigest()

        # Find valid, unused token
        verification = db.query(EmailVerification).filter(
            EmailVerification.token_hash == token_hash,
            EmailVerification.expires_at > datetime.now(timezone.utc),
            EmailVerification.used_at.is_(None),
        ).first()

        if not verification:
            logger.warning("Invalid or expired verification token")
            return None

        # Get user and verify email matches
        user = db.query(User).filter(User.id == verification.user_id).first()
        if not user:
            logger.error(f"User not found for verification {verification.id}")
            return None

        # Check if email still matches (user might have changed email)
        if user.email != verification.email:
            logger.warning(
                f"Email mismatch for user {user.id}: "
                f"verification was for {verification.email}, current is {user.email}"
            )
            return None

        # Mark as verified
        user.is_email_verified = True
        user.email_verified_at = datetime.now(timezone.utc)
        verification.used_at = datetime.now(timezone.utc)

        db.commit()

        logger.info(f"Email verified for user {user.id}")
        return user

    @classmethod
    def is_email_verified(cls, user: User) -> bool:
        """
        Check if user's email is verified.

        Args:
            user: User to check

        Returns:
            True if email is verified
        """
        return user.is_email_verified or False

    @classmethod
    def get_pending_verification(cls, user: User, db: Session) -> Optional[EmailVerification]:
        """
        Get pending verification for a user.

        Args:
            user: User to check
            db: Database session

        Returns:
            Pending EmailVerification if exists, None otherwise
        """
        return db.query(EmailVerification).filter(
            EmailVerification.user_id == user.id,
            EmailVerification.expires_at > datetime.now(timezone.utc),
            EmailVerification.used_at.is_(None),
        ).first()

    @classmethod
    def resend_verification(cls, user: User, db: Session, frontend_url: str = "https://laborforge.io") -> tuple[bool, str]:
        """
        Resend verification email if allowed.

        Includes rate limiting to prevent abuse.

        Args:
            user: User to resend to
            db: Database session
            frontend_url: Base URL for verification link

        Returns:
            Tuple of (success, message)
        """
        # Check if already verified
        if user.is_email_verified:
            return False, "Email is already verified"

        # Check for recent verification (rate limiting)
        recent = db.query(EmailVerification).filter(
            EmailVerification.user_id == user.id,
            EmailVerification.created_at > datetime.now(timezone.utc) - timedelta(minutes=5),
        ).first()

        if recent:
            return False, "Please wait before requesting another verification email"

        # Generate and send new token
        token = cls.generate_verification_token(user, db)

        import asyncio
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # If we're already in an async context, just schedule it
            asyncio.create_task(cls.send_verification_email(user, token, frontend_url))
            return True, "Verification email sent"
        else:
            # Run synchronously
            asyncio.run(cls.send_verification_email(user, token, frontend_url))
            return True, "Verification email sent"
