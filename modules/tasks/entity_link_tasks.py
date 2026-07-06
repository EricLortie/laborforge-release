"""Entity-link unfurl enrichment (background).

Walks visible `EntityLink` rows that lack an unfurl preview and fetches Open
Graph metadata (title / description / image / site_name / favicon) via
`URLMetadataService`, stashing the result on ``metadata_extra['unfurl']``. The
public serializer (`entity_link_service`) folds that into the
`PublicEntityLink` response, and the frontend `LinkCard` renders it.

Decoupled from the write path: links are seeded/edited without blocking on a
network fetch; this task fills previews within a beat cycle. HTTP-only (no
LLM), so it needs no backbone-health gate. Bounded per tick by ``batch_size``.

Retry note: a failed fetch still records an ``unfurl`` payload (with
``fetch_status`` != "success"), so a permanently-broken URL isn't re-fetched
every tick. Periodic re-enrichment of stale/failed links is a fast-follow.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

DEFAULT_BATCH_SIZE = 25


def _find_links_needing_unfurl(db, batch_size: int) -> List[Any]:
    """Visible links with no unfurl payload yet (missing key or NULL metadata).

    ``metadata_extra ->> 'unfurl' IS NULL`` matches both a missing ``unfurl``
    key and a NULL ``metadata_extra`` column, so one filter covers both.
    """
    from modules.models import EntityLink

    return (
        db.query(EntityLink)
        .filter(EntityLink.visible == True)  # noqa: E712
        .filter(EntityLink.metadata_extra["unfurl"].astext.is_(None))
        .order_by(EntityLink.id.asc())
        .limit(batch_size)
        .all()
    )


def enrich_entity_links_sync(db, batch_size: int = DEFAULT_BATCH_SIZE) -> Dict[str, Any]:
    """Fetch + store unfurl metadata for a batch of links. Returns a summary."""
    import asyncio

    links = _find_links_needing_unfurl(db, batch_size)
    if not links:
        return {"enriched": 0, "successes": 0, "failures": 0}

    async def _run_all():
        from modules.services.url_metadata_service import URLMetadataService

        # Fresh per-run service (NOT the module singleton): its httpx client is
        # bound to THIS event loop. The singleton would carry a client from a
        # prior asyncio.run() loop and fail on reuse. Skip Redis — the task
        # persists to metadata_extra, which is the durable cache.
        service = URLMetadataService(redis_client=None)
        out = []
        try:
            for link in links:
                md = await service.fetch_metadata(link.url, use_cache=False)
                out.append((link, md))
        finally:
            await service.close()
        return out

    results = asyncio.run(_run_all())

    successes = 0
    for link, md in results:
        unfurl = {
            "title": md.title,
            "description": md.description,
            "image_url": md.image_url,
            "site_name": md.site_name,
            "favicon_url": md.favicon_url,
            "fetch_status": md.fetch_status,
            "fetched_at": md.fetched_at,
        }
        # Reassign a NEW dict so SQLAlchemy detects the JSONB change (in-place
        # mutation on a JSONB column isn't tracked without MutableDict).
        extra = dict(link.metadata_extra or {})
        extra["unfurl"] = unfurl
        link.metadata_extra = extra
        if md.fetch_status == "success":
            successes += 1

    db.commit()
    return {
        "enriched": len(results),
        "successes": successes,
        "failures": len(results) - successes,
    }


# ---------------------------------------------------------------------------
# Celery task wrapper
# ---------------------------------------------------------------------------

try:
    from modules.celery_app import celery_app
except Exception:
    celery_app = None  # type: ignore[assignment]


if celery_app is not None:

    @celery_app.task(
        name="modules.tasks.entity_link_tasks.enrich_entity_links",
        bind=True,
        max_retries=0,
    )
    def enrich_entity_links(self, batch_size: int = DEFAULT_BATCH_SIZE) -> Dict[str, Any]:  # noqa: D401
        """Periodic unfurl-enrichment of entity links.

        Never raises — an enrichment miss is signal, not a bug.
        """
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            summary = enrich_entity_links_sync(db, batch_size=batch_size)
            logger.info(
                "enrich_entity_links: enriched=%s successes=%s failures=%s",
                summary.get("enriched", 0),
                summary.get("successes", 0),
                summary.get("failures", 0),
            )
            return summary
        except Exception as e:
            logger.exception("enrich_entity_links error: %s", e)
            return {"error": str(e), "enriched": 0}
        finally:
            db.close()
