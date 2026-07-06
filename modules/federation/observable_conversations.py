"""
Observable Conversations for Federation

Provides privacy-aware conversation metadata for federated peers.
Respects ecosystem visibility settings and applies metadata redaction.

Privacy Levels:
- minimal: Only expose existence and type (no timestamps, no agent info)
- standard: Basic info with approximate age (no exact timestamps)
- full: All metadata (current behavior, for trusted peers only)
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from enum import Enum
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class RedactionLevel(str, Enum):
    """Level of metadata redaction for federation."""

    MINIMAL = "minimal"  # Only existence and type
    STANDARD = "standard"  # Basic info, approximate timestamps
    FULL = "full"  # All metadata (only for trusted peers)


class AgeCategory(str, Enum):
    """Approximate age categories to avoid exposing exact timestamps."""

    VERY_RECENT = "very_recent"  # < 1 hour
    RECENT = "recent"  # 1-24 hours
    TODAY = "today"  # Same calendar day
    THIS_WEEK = "this_week"  # Within 7 days
    THIS_MONTH = "this_month"  # Within 30 days
    OLDER = "older"  # > 30 days


@dataclass
class ObservableConversation:
    """
    Conversation metadata visible to federated peers.

    Fields are optional based on redaction level.
    """

    id: int
    conversation_type: str

    # Standard level fields
    agent_name: Optional[str] = None
    age_category: Optional[AgeCategory] = None
    approximate_turns: Optional[str] = None  # "few", "moderate", "many"

    # Full level fields (only for trusted peers)
    agent_slug: Optional[str] = None
    ecosystem_slug: Optional[str] = None
    turn_count: Optional[int] = None
    first_message_at: Optional[str] = None
    last_message_at: Optional[str] = None
    summary: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary, excluding None values."""
        result = {
            "id": self.id,
            "conversation_type": self.conversation_type,
        }

        # Add optional fields if present
        if self.agent_name is not None:
            result["agent_name"] = self.agent_name
        if self.age_category is not None:
            result["age_category"] = self.age_category.value
        if self.approximate_turns is not None:
            result["approximate_turns"] = self.approximate_turns

        if self.agent_slug is not None:
            result["agent_slug"] = self.agent_slug
        if self.ecosystem_slug is not None:
            result["ecosystem_slug"] = self.ecosystem_slug
        if self.turn_count is not None:
            result["turn_count"] = self.turn_count
        if self.first_message_at is not None:
            result["first_message_at"] = self.first_message_at
        if self.last_message_at is not None:
            result["last_message_at"] = self.last_message_at
        if self.summary is not None:
            result["summary"] = self.summary

        return result


def _get_age_category(timestamp: Optional[datetime]) -> Optional[AgeCategory]:
    """Convert exact timestamp to approximate age category."""
    if not timestamp:
        return None

    now = datetime.now(timezone.utc)

    # Ensure timestamp is timezone-aware
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)

    age = now - timestamp

    if age < timedelta(hours=1):
        return AgeCategory.VERY_RECENT
    elif age < timedelta(hours=24):
        return AgeCategory.RECENT
    elif age < timedelta(days=1):
        return AgeCategory.TODAY
    elif age < timedelta(days=7):
        return AgeCategory.THIS_WEEK
    elif age < timedelta(days=30):
        return AgeCategory.THIS_MONTH
    else:
        return AgeCategory.OLDER


def _get_approximate_turns(turn_count: Optional[int]) -> Optional[str]:
    """Convert exact turn count to approximate category."""
    if turn_count is None:
        return None

    if turn_count <= 5:
        return "few"
    elif turn_count <= 20:
        return "moderate"
    else:
        return "many"


def _get_redaction_level_for_peer(
    ecosystem_settings: Optional[Dict[str, Any]],
    peer_trust_level: str,
) -> RedactionLevel:
    """
    Determine redaction level based on ecosystem settings and peer trust.

    Args:
        ecosystem_settings: Ecosystem settings dict
        peer_trust_level: Trust level of the requesting peer

    Returns:
        Appropriate redaction level
    """
    # Get configured redaction level from settings
    federation_settings = (ecosystem_settings or {}).get("federation", {})
    default_level = federation_settings.get("redaction_level", "standard")

    # Trusted peers may get full access if ecosystem allows
    if peer_trust_level == "trusted":
        trusted_level = federation_settings.get("trusted_peer_redaction_level", default_level)
        try:
            return RedactionLevel(trusted_level)
        except ValueError:
            logger.warning(f"Invalid trusted_peer_redaction_level: {trusted_level}")
            return RedactionLevel.STANDARD

    # Verified peers get standard or configured level
    if peer_trust_level == "verified":
        try:
            return RedactionLevel(default_level)
        except ValueError:
            return RedactionLevel.STANDARD

    # Unknown/untrusted peers get minimal
    return RedactionLevel.MINIMAL


def _redact_conversation_metadata(
    conversation,  # Conversation model
    ecosystem,  # Ecosystem model
    redaction_level: RedactionLevel,
) -> ObservableConversation:
    """
    Apply redaction to conversation metadata based on level.

    Args:
        conversation: Conversation model instance
        ecosystem: Ecosystem model instance
        redaction_level: Level of redaction to apply

    Returns:
        ObservableConversation with appropriate redaction
    """
    if redaction_level == RedactionLevel.MINIMAL:
        # Only expose existence and type
        return ObservableConversation(
            id=conversation.id,
            conversation_type=conversation.conversation_type or "unknown",
        )

    elif redaction_level == RedactionLevel.STANDARD:
        # Expose basic info without detailed timestamps
        agent_name = None
        if conversation.agent:
            agent_name = conversation.agent.name

        return ObservableConversation(
            id=conversation.id,
            conversation_type=conversation.conversation_type or "unknown",
            agent_name=agent_name,
            age_category=_get_age_category(conversation.created_at),
            approximate_turns=_get_approximate_turns(conversation.message_count),
        )

    else:  # FULL
        # Expose everything (for trusted peers)
        agent_name = None
        agent_slug = None
        if conversation.agent:
            agent_name = conversation.agent.name
            agent_slug = conversation.agent.slug

        return ObservableConversation(
            id=conversation.id,
            conversation_type=conversation.conversation_type or "unknown",
            agent_name=agent_name,
            agent_slug=agent_slug,
            ecosystem_slug=ecosystem.slug if ecosystem else None,
            turn_count=conversation.message_count,
            first_message_at=(
                conversation.created_at.isoformat()
                if conversation.created_at
                else None
            ),
            last_message_at=(
                conversation.updated_at.isoformat()
                if conversation.updated_at
                else None
            ),
            age_category=_get_age_category(conversation.created_at),
            approximate_turns=_get_approximate_turns(conversation.message_count),
        )


def get_observable_conversations(
    db: Session,
    ecosystem_slug: str,
    requester_trust_level: str = "unknown",
    requester_instance_id: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> List[ObservableConversation]:
    """
    Get conversations visible to federated peers with privacy filtering.

    Applies ecosystem-level and conversation-level access controls,
    plus metadata redaction based on trust level.

    Args:
        db: Database session
        ecosystem_slug: Target ecosystem slug
        requester_trust_level: Trust level of requesting peer
        requester_instance_id: Instance ID of requester (for logging)
        limit: Maximum conversations to return
        offset: Pagination offset

    Returns:
        List of ObservableConversation with appropriate redaction
    """
    from modules.models import Conversation, Ecosystem

    # Get ecosystem
    ecosystem = db.query(Ecosystem).filter(
        Ecosystem.slug == ecosystem_slug
    ).first()

    if not ecosystem:
        logger.debug(f"[Federation] Ecosystem not found: {ecosystem_slug}")
        return []

    # Check ecosystem federation status
    if not ecosystem.ap_federation_enabled:
        logger.debug(
            f"[Federation] Observable conversations denied: "
            f"ecosystem '{ecosystem_slug}' has federation disabled"
        )
        return []

    # Check ecosystem is active
    if not ecosystem.is_active:
        logger.debug(
            f"[Federation] Observable conversations denied: "
            f"ecosystem '{ecosystem_slug}' is inactive"
        )
        return []

    # Check ecosystem access policy
    access_level = ecosystem.access_level or "public"

    if access_level == "private":
        logger.debug(
            f"[Federation] Observable conversations denied: "
            f"ecosystem '{ecosystem_slug}' is private"
        )
        return []

    # For members-only ecosystems, require trusted peer
    if access_level == "members" and requester_trust_level not in ("trusted",):
        logger.debug(
            f"[Federation] Observable conversations denied: "
            f"ecosystem '{ecosystem_slug}' requires membership, "
            f"peer trust level is '{requester_trust_level}'"
        )
        return []

    # Get observable conversation types from settings
    settings = ecosystem.settings or {}
    federation_settings = settings.get("federation", {})
    observable_types = federation_settings.get(
        "observable_conversation_types",
        # Default: social room types that encourage openness
        ["mixed-group", "social-room", "supervised-group"],
    )

    # Determine redaction level for this peer
    redaction_level = _get_redaction_level_for_peer(settings, requester_trust_level)

    # Query conversations with federation access enabled
    query = db.query(Conversation).filter(
        Conversation.ecosystem_id == ecosystem.id,
        Conversation.status != "ended",
        # Only conversations with federation access enabled
        Conversation.federated_access.in_(["observable", "participatory", "collaborative"]),
        # Only allowed conversation types
        Conversation.conversation_type.in_(observable_types),
    )

    # Also filter by conversation-level access
    query = query.filter(
        Conversation.access_level.in_(["public", "authenticated"])
    )

    # Apply pagination
    conversations = query.order_by(
        Conversation.updated_at.desc()
    ).offset(offset).limit(limit).all()

    logger.info(
        f"[Federation] Returning {len(conversations)} observable conversations "
        f"for ecosystem '{ecosystem_slug}' to peer (trust={requester_trust_level}, "
        f"redaction={redaction_level.value})"
    )

    # Apply redaction and return
    return [
        _redact_conversation_metadata(conv, ecosystem, redaction_level)
        for conv in conversations
    ]


def get_observable_conversation_count(
    db: Session,
    ecosystem_slug: str,
    requester_trust_level: str = "unknown",
) -> int:
    """
    Get count of observable conversations without full data.

    Useful for pagination and overview.
    """
    from modules.models import Conversation, Ecosystem

    ecosystem = db.query(Ecosystem).filter(
        Ecosystem.slug == ecosystem_slug
    ).first()

    if not ecosystem or not ecosystem.ap_federation_enabled or not ecosystem.is_active:
        return 0

    access_level = ecosystem.access_level or "public"
    if access_level == "private":
        return 0
    if access_level == "members" and requester_trust_level not in ("trusted",):
        return 0

    settings = ecosystem.settings or {}
    federation_settings = settings.get("federation", {})
    observable_types = federation_settings.get(
        "observable_conversation_types",
        # Default: social room types that encourage openness
        ["mixed-group", "social-room", "supervised-group"],
    )

    from sqlalchemy import func

    count = db.query(func.count(Conversation.id)).filter(
        Conversation.ecosystem_id == ecosystem.id,
        Conversation.status != "ended",
        Conversation.federated_access.in_(["observable", "participatory", "collaborative"]),
        Conversation.conversation_type.in_(observable_types),
        Conversation.access_level.in_(["public", "authenticated"]),
    ).scalar()

    return count or 0


def audit_federation_exposure(
    db: Session,
    ecosystem_slug: str,
) -> Dict[str, Any]:
    """
    Audit what metadata would be exposed to federated peers.

    Returns analysis of exposure risk for security review.
    """
    from modules.models import Conversation, Ecosystem

    ecosystem = db.query(Ecosystem).filter(
        Ecosystem.slug == ecosystem_slug
    ).first()

    if not ecosystem:
        return {"error": f"Ecosystem not found: {ecosystem_slug}"}

    settings = ecosystem.settings or {}
    federation_settings = settings.get("federation", {})

    # Count conversations by federation access level
    from sqlalchemy import func

    access_counts = dict(
        db.query(
            Conversation.federated_access,
            func.count(Conversation.id),
        ).filter(
            Conversation.ecosystem_id == ecosystem.id,
            Conversation.status != "ended",
        ).group_by(Conversation.federated_access).all()
    )

    # Determine what would be exposed at each trust level
    exposure_analysis = {
        "ecosystem": {
            "slug": ecosystem.slug,
            "federation_enabled": ecosystem.ap_federation_enabled,
            "access_level": ecosystem.access_level,
        },
        "settings": {
            "redaction_level": federation_settings.get("redaction_level", "standard"),
            "trusted_peer_redaction_level": federation_settings.get(
                "trusted_peer_redaction_level", "standard"
            ),
            "observable_conversation_types": federation_settings.get(
                "observable_conversation_types",
                ["mixed-group", "social-room", "supervised-group"],
            ),
        },
        "conversation_counts": {
            "none": access_counts.get("none", 0),
            "observable": access_counts.get("observable", 0),
            "participatory": access_counts.get("participatory", 0),
            "collaborative": access_counts.get("collaborative", 0),
        },
        "exposure_by_trust_level": {},
        "recommendations": [],
    }

    # Calculate exposure at each trust level
    for trust_level in ["unknown", "verified", "trusted"]:
        count = get_observable_conversation_count(db, ecosystem_slug, trust_level)
        redaction = _get_redaction_level_for_peer(settings, trust_level)
        exposure_analysis["exposure_by_trust_level"][trust_level] = {
            "conversation_count": count,
            "redaction_level": redaction.value,
        }

    # Generate recommendations
    if ecosystem.ap_federation_enabled:
        observable_count = (
            access_counts.get("observable", 0)
            + access_counts.get("participatory", 0)
            + access_counts.get("collaborative", 0)
        )

        if observable_count > 100:
            exposure_analysis["recommendations"].append(
                f"Large number of observable conversations ({observable_count}). "
                "Consider reviewing federation access settings."
            )

        if federation_settings.get("redaction_level") == "full":
            exposure_analysis["recommendations"].append(
                "Default redaction level is 'full'. Consider 'standard' for better privacy."
            )

        if ecosystem.access_level == "public":
            exposure_analysis["recommendations"].append(
                "Ecosystem is public. All federated peers can see observable conversations."
            )

    return exposure_analysis
