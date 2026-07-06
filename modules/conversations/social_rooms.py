"""
Social room utilities.

Rooms are represented as Conversation rows with a canonical metadata schema stored in
Conversation.conversation_metadata["room"].

This module centralizes:
- The canonical metadata keys (so we don't drift)
- Simple helpers used by seeders and MCP tools
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional


ROOM_METADATA_KEY = "room"

# Canonical keys inside conversation_metadata["room"]
ROOM_SLUG_KEY = "slug"
ROOM_KIND_KEY = "kind"  # public | private (future) | community (future)
ROOM_TAGS_KEY = "tags"
ROOM_DISPLAY_NAME_KEY = "display_name"
ROOM_DESCRIPTION_KEY = "description"
ROOM_IS_SOCIAL_KEY = "is_social"
ROOM_IS_PUBLIC_KEY = "is_public"


def build_room_metadata(
    *,
    slug: str,
    kind: str = "public",
    tags: Optional[List[str]] = None,
    display_name: Optional[str] = None,
    description: Optional[str] = None,
    is_social: bool = True,
    is_public: bool = True,
) -> Dict[str, Any]:
    slug = (slug or "").strip()
    if not slug:
        raise ValueError("room slug is required")

    tag_list = [t.strip() for t in (tags or []) if isinstance(t, str) and t.strip()]

    return {
        ROOM_SLUG_KEY: slug,
        ROOM_KIND_KEY: (kind or "public").strip(),
        ROOM_TAGS_KEY: tag_list,
        ROOM_DISPLAY_NAME_KEY: (display_name or "").strip() or None,
        ROOM_DESCRIPTION_KEY: (description or "").strip() or None,
        ROOM_IS_SOCIAL_KEY: bool(is_social),
        ROOM_IS_PUBLIC_KEY: bool(is_public),
    }


def build_room_metadata_from_social_room(room: "SocialRoom") -> Dict[str, Any]:
    """
    Build canonical room metadata from a first-class SocialRoom row.

    Older data and some MCP tools use SocialRoom as the source of truth, while
    public discovery reads Conversation metadata. This adapter keeps both
    surfaces coherent until the backing data is fully normalized.
    """
    policy = room.visibility_policy if isinstance(room.visibility_policy, dict) else {}
    discover_policy = str(policy.get("discover") or "").strip().lower()
    is_public = room.scope == "platform" or discover_policy in {"public", "open"}
    return build_room_metadata(
        slug=room.slug,
        kind="public" if is_public else room.scope,
        tags=room.tags or [],
        display_name=room.display_name,
        description=room.description,
        is_social=True,
        is_public=is_public,
    )


def get_room_metadata(conversation_metadata: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not isinstance(conversation_metadata, dict):
        return None
    room = conversation_metadata.get(ROOM_METADATA_KEY)
    return room if isinstance(room, dict) else None


def get_room_slug(conversation_metadata: Optional[Dict[str, Any]]) -> Optional[str]:
    room = get_room_metadata(conversation_metadata)
    if not room:
        return None
    slug = room.get(ROOM_SLUG_KEY)
    return str(slug) if isinstance(slug, str) and slug.strip() else None


def is_social_room(conversation_metadata: Optional[Dict[str, Any]]) -> bool:
    room = get_room_metadata(conversation_metadata)
    if not room:
        return False
    return bool(room.get(ROOM_IS_SOCIAL_KEY, False))


def is_public_room(conversation_metadata: Optional[Dict[str, Any]]) -> bool:
    room = get_room_metadata(conversation_metadata)
    if not room:
        return False
    return bool(room.get(ROOM_IS_PUBLIC_KEY, False))


def normalize_room_search_text(conversation_metadata: Optional[Dict[str, Any]]) -> str:
    """
    Build a searchable blob from room metadata. This is intentionally simple and
    lives in Python (not as a DB index) for now.
    """
    room = get_room_metadata(conversation_metadata) or {}
    parts: List[str] = []
    for k in (ROOM_SLUG_KEY, ROOM_DISPLAY_NAME_KEY, ROOM_DESCRIPTION_KEY):
        v = room.get(k)
        if isinstance(v, str) and v.strip():
            parts.append(v.strip())
    tags = room.get(ROOM_TAGS_KEY) or []
    if isinstance(tags, list):
        parts.extend([t.strip() for t in tags if isinstance(t, str) and t.strip()])
    return " ".join(parts).lower().strip()


def matches_room_query(conversation_metadata: Optional[Dict[str, Any]], query: str) -> bool:
    q = (query or "").strip().lower()
    if not q:
        return True
    hay = normalize_room_search_text(conversation_metadata)
    return q in hay


def get_system_social_rooms(
    db,
    *,
    featured_only: bool = False,
    limit: int = 200,
) -> List["SocialRoom"]:
    """
    Return platform/system social rooms (scope='platform').

    Notes:
    - This is intentionally policy-agnostic; callers should still apply visibility_policy
      evaluation when returning results to end users/agents.
    - The Lofts rooms are the primary example, but this is generalized for any future
      platform-owned room providers.
    """
    from modules.models import SocialRoom

    lim = int(limit or 0)
    if lim <= 0:
        lim = 200
    lim = min(lim, 2000)

    q = db.query(SocialRoom).filter(SocialRoom.scope == "platform")
    if featured_only:
        q = q.filter(SocialRoom.featured == True)  # noqa: E712
    return q.order_by(SocialRoom.featured.desc(), SocialRoom.id.asc()).limit(lim).all()




