"""Read + serialize polymorphic EntityLink rows for public surfaces.

`EntityLink` is keyed by ``(subject_type, subject_id)`` — the same table backs
user, agent, and ecosystem links. This module is the single place that turns
those rows (joined to the `link_platforms` registry, plus any unfurl metadata
stashed on ``metadata_extra``) into the `PublicEntityLink` response shape, so
every public surface (profiles, agents, ecosystems, donate) serializes links
identically.

Writes still flow through the YAML seeder (`_seed_entity_links`); unfurl
enrichment is owned by `modules.tasks.entity_link_tasks`. This service is
read-only.
"""

from typing import Iterable, List, Optional

from sqlalchemy.orm import Session

from modules.models import EntityLink, LinkPlatform
from modules.schemas.user import (
    EntityLinkPlatformInfo,
    LinkMetadata,
    PublicEntityLink,
)

# Subject types EntityLink supports. Enforced here + by the seeder validators
# (the table has no FK because the target table varies).
VALID_SUBJECT_TYPES = frozenset({"user", "agent", "ecosystem"})

# Platform categories that represent "ways to financially support" — used by the
# donate page to pull an ecosystem's crowdfunding / tip links out of entity_links
# (Ko-fi, Patreon, Open Collective, Liberapay, Kickstarter, itch.io, …).
SUPPORT_LINK_CATEGORIES = frozenset({"support", "crowdfunding"})


def unfurl_to_metadata(metadata_extra: Optional[dict]) -> Optional[LinkMetadata]:
    """Pull the unfurl preview out of ``metadata_extra['unfurl']``.

    Returns ``None`` unless there's at least one field worth rendering, so a
    failed/empty fetch doesn't produce an empty preview card.
    """
    if not isinstance(metadata_extra, dict):
        return None
    unfurl = metadata_extra.get("unfurl")
    if not isinstance(unfurl, dict):
        return None
    if not any(unfurl.get(k) for k in ("title", "description", "image_url", "favicon_url", "site_name")):
        return None
    return LinkMetadata(
        title=unfurl.get("title"),
        description=unfurl.get("description"),
        image_url=unfurl.get("image_url"),
        site_name=unfurl.get("site_name"),
        favicon_url=unfurl.get("favicon_url"),
    )


def serialize_entity_link(link: EntityLink, platform: Optional[LinkPlatform]) -> PublicEntityLink:
    """Turn an ``(EntityLink, LinkPlatform)`` row pair into the public shape."""
    platform_info = None
    if platform is not None:
        platform_info = EntityLinkPlatformInfo(
            slug=platform.slug,
            display_name=platform.display_name,
            category=platform.category,
            icon_slug=platform.icon_slug,
        )
    return PublicEntityLink(
        id=link.id,
        url=link.url,
        display_label=link.display_label,
        display_order=link.display_order,
        pinned=link.pinned,
        platform=platform_info,
        metadata=unfurl_to_metadata(link.metadata_extra),
    )


def get_public_links_for_subject(
    db: Session,
    subject_type: str,
    subject_id: int,
    *,
    categories: Optional[Iterable[str]] = None,
) -> List[PublicEntityLink]:
    """Visible links for a subject, joined to platform metadata + unfurl preview.

    Ordered by ``display_order`` then ``id`` (the frontend re-sorts pinned-first
    for display, so this only needs a stable base order). When ``categories`` is
    given, only links whose platform falls in those categories are returned (e.g.
    ``SUPPORT_LINK_CATEGORIES`` for the donate page); links with no platform are
    excluded in that case.
    """
    if subject_type not in VALID_SUBJECT_TYPES:
        raise ValueError(f"Unknown EntityLink subject_type: {subject_type!r}")

    query = (
        db.query(EntityLink, LinkPlatform)
        .outerjoin(LinkPlatform, LinkPlatform.slug == EntityLink.platform_slug)
        .filter(
            EntityLink.subject_type == subject_type,
            EntityLink.subject_id == subject_id,
            EntityLink.visible == True,  # noqa: E712
        )
    )
    if categories:
        query = query.filter(LinkPlatform.category.in_(tuple(categories)))
    rows = query.order_by(EntityLink.display_order.asc(), EntityLink.id.asc()).all()
    return [serialize_entity_link(link, platform) for link, platform in rows]
