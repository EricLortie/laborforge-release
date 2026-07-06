"""
Constants and lookup helpers for the platform chat rooms.

Both rooms live in the admin ecosystem (id=1) and are identified by
deterministic slugs that survive resets — references in tools, bridges,
beats, and frontend nav can therefore use the slug directly without
needing to chase the conversation id.
"""

from __future__ import annotations

from enum import Enum
from typing import List, Optional

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Conversation


# Stable URL-safe identifiers. Matched by the seeder; must never change
# without a migration that reslugs existing rows. Both <= 24 chars
# (Conversation.slug is String(24)).
PLATFORM_PUBLIC_SLUG = "platform-public"
PLATFORM_PRIVATE_SLUG = "platform-private"
PLATFORM_ROOM_SLUGS = (PLATFORM_PUBLIC_SLUG, PLATFORM_PRIVATE_SLUG)


class PlatformRoomKind(str, Enum):
    """Discriminator stored in ``conversation_metadata.platform_chat_kind``."""

    PUBLIC = "public"
    PRIVATE = "private"


_SLUG_TO_KIND = {
    PLATFORM_PUBLIC_SLUG: PlatformRoomKind.PUBLIC,
    PLATFORM_PRIVATE_SLUG: PlatformRoomKind.PRIVATE,
}


def platform_room_kind_for(slug_or_kind: str) -> PlatformRoomKind:
    """Coerce 'public'/'private' or a full slug into a PlatformRoomKind.

    Raises ValueError if the input doesn't map to a known platform room.
    Used by tools that accept either ``room='public'`` or
    ``room='platform-public'`` as ergonomic shorthand.
    """
    if not slug_or_kind:
        raise ValueError("Room kind/slug is required")
    s = slug_or_kind.strip().lower()
    if s in _SLUG_TO_KIND:
        return _SLUG_TO_KIND[s]
    try:
        return PlatformRoomKind(s)
    except ValueError as exc:
        raise ValueError(
            f"Unknown platform chat room: {slug_or_kind!r}. "
            f"Use 'public'/'private' or one of {list(PLATFORM_ROOM_SLUGS)}."
        ) from exc


def slug_for_kind(kind: PlatformRoomKind) -> str:
    """Inverse of platform_room_kind_for — kind to canonical slug."""
    if kind == PlatformRoomKind.PUBLIC:
        return PLATFORM_PUBLIC_SLUG
    if kind == PlatformRoomKind.PRIVATE:
        return PLATFORM_PRIVATE_SLUG
    raise ValueError(f"Unknown platform room kind: {kind!r}")


def get_platform_room(db: Session, slug_or_kind: str) -> Optional[Conversation]:
    """Look up a platform room by 'public'/'private'/full-slug.

    Returns None if the room hasn't been seeded yet — callers should treat
    that as a fail-soft signal (the bridge no-ops, tools return a clear
    error). Filters by both slug AND admin ecosystem to defend against any
    accidental slug collision in another ecosystem.
    """
    kind = platform_room_kind_for(slug_or_kind)
    slug = slug_for_kind(kind)
    return (
        db.query(Conversation)
        .filter(
            Conversation.slug == slug,
            Conversation.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        )
        .first()
    )


def list_platform_rooms(db: Session) -> List[Conversation]:
    """All seeded platform rooms in the admin ecosystem, ordered public, private."""
    rows = (
        db.query(Conversation)
        .filter(
            Conversation.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            Conversation.slug.in_(PLATFORM_ROOM_SLUGS),
        )
        .all()
    )
    by_slug = {row.slug: row for row in rows}
    return [by_slug[slug] for slug in PLATFORM_ROOM_SLUGS if slug in by_slug]


def is_platform_room(conv: Optional[Conversation]) -> bool:
    """True iff this conversation is one of the seeded platform rooms."""
    if conv is None:
        return False
    return (
        conv.ecosystem_id == ADMIN_ECOSYSTEM_ID
        and conv.slug in PLATFORM_ROOM_SLUGS
    )
