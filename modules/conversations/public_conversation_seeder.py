"""
Public Shareable Conversation Seeder

Promotes real public room conversations into share-link-enabled discovery surfaces.

Important architectural rule:
- Do not author whole transcript/message fixtures during reset.
- Public-facing conversations should be created by agents at runtime through tasks/tools.
- This module only exposes already-real conversations more safely/publicly.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Conversation, Ecosystem, SocialRoom
from modules.conversations.social_rooms import ROOM_METADATA_KEY, get_room_slug, is_public_room
from modules.security.token_security import generate_share_token

logger = logging.getLogger(__name__)


def _ensure_share_link(conversation: Conversation) -> Optional[str]:
    """Ensure a conversation has an active share-link hash.

    Returns the raw share token (plaintext, suitable for a URL) when a fresh
    one is issued, or ``None`` when the conversation already has an active
    share. The seeder is the only legitimate place outside the share endpoint
    that mints these tokens.
    """
    if getattr(conversation, "share_link_token_hash", None):
        return None
    raw_token, token_hash = generate_share_token()
    conversation.share_link_token_hash = token_hash
    return raw_token
def seed_public_shareable_conversations(db: Session) -> Dict[str, Any]:
    """
    Promote only real public conversations into shareable discovery surfaces.

    Runtime-created conversations should come from agent-executed startup/bootstrap
    tasks, not from hardcoded transcript fixtures during seed.
    """
    results: Dict[str, Any] = {
        "created_or_updated": [],
        "rooms_promoted": [],
        "deferred_to_runtime": 0,
        "errors": [],
    }

    ecosystems = (
        db.query(Ecosystem)
        .filter(Ecosystem.is_active == True)  # noqa: E712
        .order_by(Ecosystem.id.asc())
        .all()
    )
    results["deferred_to_runtime"] = sum(
        1 for eco in ecosystems if getattr(eco, "access_level", None) == "public"
    )

    # Promote curated real public room conversations into share links.
    try:
        results["rooms_promoted"] = _promote_public_rooms_to_shareable(db)
    except Exception as e:
        results["errors"].append(f"rooms_promoted: {e}")
        try:
            db.rollback()
        except Exception:
            pass

    return results


def _room_priority(room: SocialRoom, conversation: Conversation) -> tuple[int, int, int]:
    """Prefer lively featured rooms while preserving deterministic seed output."""
    return (
        0 if bool(getattr(room, "featured", False)) else 1,
        -int(getattr(conversation, "message_count", 0) or 0),
        int(getattr(room, "id", 0) or 0),
    )


def _is_public_ecosystem(db: Session, ecosystem_id: Optional[int]) -> bool:
    if ecosystem_id is None:
        return False
    eco = db.query(Ecosystem).filter(Ecosystem.id == int(ecosystem_id)).first()
    return bool(eco and getattr(eco, "access_level", None) == "public")


def _promote_public_rooms_to_shareable(db: Session, *, max_rooms: int = 8) -> List[Dict[str, Any]]:
    """
    Promote a small number of seeded public rooms into shareable conversations.

    Selection:
    - Featured public rooms first, then rooms with real activity.
    - Only if both the owning ecosystem AND the conversation are publicly viewable
    """
    out: List[Dict[str, Any]] = []

    candidate_pairs: List[tuple[SocialRoom, Conversation]] = []
    rooms = db.query(SocialRoom).order_by(SocialRoom.featured.desc(), SocialRoom.id.asc()).all()
    for room in rooms:
        conv = db.query(Conversation).filter(Conversation.id == int(room.conversation_id)).first()
        if not conv:
            continue

        # Only promote rooms that are explicitly public at the conversation layer.
        if getattr(conv, "access_level", None) != "public":
            continue

        # Avoid listing empty rooms as public demos unless they were already intentionally shared.
        if int(getattr(conv, "message_count", 0) or 0) <= 0 and not getattr(conv, "share_link_token_hash", None):
            continue

        owner_ecosystem_id = getattr(room, "owner_ecosystem_id", None) or getattr(conv, "ecosystem_id", None)
        if not _is_public_ecosystem(db, owner_ecosystem_id):
            continue

        meta = conv.conversation_metadata if isinstance(conv.conversation_metadata, dict) else {}
        if not is_public_room(meta):
            continue

        candidate_pairs.append((room, conv))

    candidate_pairs.sort(key=lambda pair: _room_priority(pair[0], pair[1]))

    promoted = 0
    for room, conv in candidate_pairs:
        if promoted >= max_rooms:
            break

        meta = conv.conversation_metadata if isinstance(conv.conversation_metadata, dict) else {}
        if not meta:
            meta = {}

        room_slug = get_room_slug(meta) or getattr(room, "slug", None) or "room"

        changed = False
        issued_share_token = _ensure_share_link(conv)
        if issued_share_token is not None:
            changed = True

        if getattr(conv, "public_directory_listed", False) is not True:
            conv.public_directory_listed = True
            changed = True

        # Ensure public-safe access config for shares
        cfg = conv.access_config if isinstance(conv.access_config, dict) else {}
        merged_cfg = {
            **cfg,
            "show_participants": False,
            "anonymize_participants": True,
            "show_timestamps": True,
        }
        if merged_cfg != cfg:
            conv.access_config = merged_cfg
            changed = True

        # Add seed markers (non-destructive)
        seed_marker = {
            "seeded": True,
            "seed_kind": "public_room_share",
            "room_slug": room_slug,
            "room_scope": getattr(room, "scope", None),
            "room_featured": bool(getattr(room, "featured", False)),
            "room_is_system_room": bool(getattr(room, "is_system_room", False)),
            "listed_in_public_directory": True,
        }
        merged_meta = {**meta, **seed_marker}
        # Preserve canonical room metadata key if present; never overwrite it.
        if ROOM_METADATA_KEY in meta:
            merged_meta[ROOM_METADATA_KEY] = meta.get(ROOM_METADATA_KEY)
        if merged_meta != meta:
            conv.conversation_metadata = merged_meta
            changed = True

        if changed:
            db.commit()

        out.append(
            {
                "conversation_id": conv.id,
                "room_id": room.id,
                "room_slug": room_slug,
                # Raw share token, present only on the seed run that issued it; absent
                # for conversations that already had a hash. Reflects the
                # "raw is returned exactly once" rule we hold across the share API.
                "share_link_token": issued_share_token,
                "has_share_link": bool(getattr(conv, "share_link_token_hash", None)),
                "public_directory_listed": bool(getattr(conv, "public_directory_listed", False)),
                "changed": changed,
            }
        )
        promoted += 1

    return out


