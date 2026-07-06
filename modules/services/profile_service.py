"""
Profile Service

Handles profile completeness calculation and profile-related utilities.
"""

import logging
from typing import Dict, Optional
from sqlalchemy.orm import Session

from modules.models import User

logger = logging.getLogger(__name__)


class ProfileService:
    """Service for profile-related operations."""

    # Fields and their weights for completeness calculation
    COMPLETENESS_FIELDS = {
        "avatar_url": 15,
        "bio": 20,
        "first_name": 10,
        "last_name": 10,
        "location": 10,
        "website_url": 10,
        "timezone": 5,
        "is_email_verified": 20,
    }

    @classmethod
    def calculate_profile_completeness(cls, user: User) -> int:
        """
        Calculate profile completeness percentage.

        Args:
            user: User instance

        Returns:
            Profile completeness as percentage (0-100)
        """
        score = 0

        for field, weight in cls.COMPLETENESS_FIELDS.items():
            value = getattr(user, field, None)
            # Handle boolean fields differently
            if isinstance(value, bool):
                if value:
                    score += weight
            elif value:
                score += weight

        return min(score, 100)

    @classmethod
    def update_profile_completeness(cls, user: User, db: Session) -> int:
        """
        Calculate and update the profile completeness on the user record.

        Args:
            user: User instance
            db: Database session

        Returns:
            Updated profile completeness percentage
        """
        completeness = cls.calculate_profile_completeness(user)
        user.profile_completeness = completeness
        db.commit()
        return completeness

    @classmethod
    def get_completion_suggestions(cls, user: User) -> Dict[str, str]:
        """
        Get suggestions for completing the profile.

        Args:
            user: User instance

        Returns:
            Dict of field names to suggestion messages
        """
        suggestions = {}

        if not user.avatar_url:
            suggestions["avatar_url"] = "Add a profile photo to personalize your account"

        if not user.bio:
            suggestions["bio"] = "Write a bio to tell others about yourself"

        if not user.first_name:
            suggestions["first_name"] = "Add your first name"

        if not user.last_name:
            suggestions["last_name"] = "Add your last name"

        if not user.location:
            suggestions["location"] = "Add your location"

        if not user.website_url:
            suggestions["website_url"] = "Add your website or portfolio URL"

        if not user.timezone:
            suggestions["timezone"] = "Set your timezone for accurate time display"

        if not user.is_email_verified:
            suggestions["is_email_verified"] = "Verify your email address"

        return suggestions

    @classmethod
    def build_public_profile(cls, user: User) -> Dict:
        """
        Build a public-facing profile respecting privacy settings.

        Args:
            user: User instance

        Returns:
            Dict with public profile data
        """
        privacy = user.privacy_settings or {}

        profile = {
            "username": user.username,
            "display_name": user.display_name,
            "is_verified": user.is_verified,
            "created_at": user.created_at,
        }

        # Optional fields based on privacy settings
        if privacy.get("show_avatar", True):
            profile["avatar_url"] = user.avatar_url

        if privacy.get("show_bio", True):
            profile["bio"] = user.bio

        if privacy.get("show_location", True):
            profile["location"] = user.location

        if privacy.get("show_website", True):
            profile["website_url"] = user.website_url

        if privacy.get("show_social", True):
            profile["social_links"] = user.social_links

        return profile


def calculate_profile_completeness(user: User) -> int:
    """
    Convenience function for calculating profile completeness.

    Args:
        user: User instance

    Returns:
        Profile completeness as percentage (0-100)
    """
    return ProfileService.calculate_profile_completeness(user)
