"""
Link machine-generated Content rows to ContentCategory when seeds define a match.

Report pipelines historically set only the legacy string column Content.category (e.g. "report")
without category_id. Public/discover UIs prefer ContentCategory.slug via category_id.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from modules.models import ContentCategory

# Admin ecosystem owns the system categories that cascade to every tenant.
# Kept as a local literal to match the convention elsewhere in the codebase
# (api/provider_webhooks.py, providers/unified_model_resolver.py); there is no
# shared module-level constant for it.
_ADMIN_ECOSYSTEM_ID = 1


def resolve_category_id_by_slug(
    db: Session,
    ecosystem_id: int,
    slug: Optional[str],
) -> Optional[int]:
    """Resolve a ContentCategory ``slug`` to its id for an ecosystem.

    Mirrors the REST upload resolution: prefer the ecosystem's own category,
    then fall back to a system category cascaded from the admin ecosystem.
    Returns ``None`` when nothing matches — the caller keeps the legacy
    string ``Content.category`` and leaves ``category_id`` null, which is a
    valid state (the column is nullable).
    """
    if not slug:
        return None
    slug = slug.strip()
    if not slug:
        return None

    row = (
        db.query(ContentCategory.id)
        .filter(
            ContentCategory.ecosystem_id == ecosystem_id,
            ContentCategory.slug == slug,
        )
        .first()
    )
    if row:
        return int(row[0])

    # Fallback: a system category cascaded from the admin ecosystem.
    system_row = (
        db.query(ContentCategory.id)
        .filter(
            ContentCategory.ecosystem_id == _ADMIN_ECOSYSTEM_ID,
            ContentCategory.is_system == True,  # noqa: E712
            ContentCategory.slug == slug,
        )
        .first()
    )
    return int(system_row[0]) if system_row else None


def resolve_reports_category_id(db: Session, ecosystem_id: int) -> Optional[int]:
    """
    Return the ecosystem's public "reports" ContentCategory id when present.

    Seeded via imports (e.g. admin content_categories.yaml slug: reports).
    """
    row = (
        db.query(ContentCategory.id)
        .filter(
            ContentCategory.ecosystem_id == ecosystem_id,
            ContentCategory.slug == "reports",
            ContentCategory.is_public == True,  # noqa: E712
        )
        .first()
    )
    return int(row[0]) if row else None
