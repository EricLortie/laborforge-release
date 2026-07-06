"""
Image Generation Tasks

Celery tasks for generating AI images for entities (agents, ecosystems, etc.).
Handles batch avatar generation and scheduled image maintenance.
"""

import logging
import time
from typing import Dict, Any, List, Optional

from modules.celery_app import celery_app
from modules.tasks.base import AsyncDatabaseTask
from modules.database import SessionLocal
from modules.models import Agent, Ecosystem, AgentAvatar
from modules.tasks.generation_gate import image_engine_available, single_flight

logger = logging.getLogger(__name__)

# Single-flight resource key: one shared image engine serves one generation at a
# time. All image hopper tasks share this so avatars and branding never hit the
# engine concurrently.
IMAGE_ENGINE_RESOURCE = "image_generation"

# Per-run wall-clock budget margin below the task soft_time_limit, so a run
# finishes cleanly (releasing its lock + re-arming) instead of being killed
# mid-item by Celery.
_RUN_BUDGET_MARGIN_SECONDS = 90


# Soft/hard time limits for the avatar hopper. Generous because a single
# diffusion image on a slow (CPU) engine can take minutes; the per-run budget
# below stops a run before this so it finishes cleanly (lock release + re-arm).
_AVATAR_SOFT_LIMIT = 1500
_AVATAR_HARD_LIMIT = 1800


def _agents_needing_avatars(db, ecosystem_id: Optional[int] = None) -> List[Agent]:
    """Listed, enabled agents with no usable avatar (direct URL or active AgentAvatar)."""
    query = db.query(Agent).filter(Agent.enabled == True, Agent.listed == True)  # noqa: E712
    if ecosystem_id:
        query = query.filter(Agent.ecosystem_id == ecosystem_id)
    out: List[Agent] = []
    for agent in query.all():
        has = bool(agent.avatar_url)
        if not has and agent.avatars:
            has = any(a.is_active and (a.thumbnail_url or a.preview_url) for a in agent.avatars)
        if not has:
            out.append(agent)
    return out


def _ecosystems_needing_branding(db, ecosystem_id: Optional[int] = None, force: bool = False):
    """Active ecosystems missing a logo and/or cover (or all, when force)."""
    query = db.query(Ecosystem).filter(Ecosystem.is_active == True)  # noqa: E712
    if ecosystem_id:
        query = query.filter(Ecosystem.id == ecosystem_id)
    out = []
    for eco in query.all():
        needs_logo = force or not bool(eco.logo_url)
        needs_cover = force or not bool(eco.cover_photo_url)
        if needs_logo or needs_cover:
            out.append((eco, needs_logo, needs_cover))
    return out


def image_hopper_depth(db, ecosystem_id: Optional[int] = None) -> Dict[str, int]:
    """Observability: how much image work is pending right now."""
    branding = _ecosystems_needing_branding(db, ecosystem_id)
    return {
        "avatars_pending": len(_agents_needing_avatars(db, ecosystem_id)),
        "branding_pending": len(branding),
    }


def _interleave_image_work(branding_items, avatar_items):
    """Round-robin merge of branding + avatar work so neither starves.

    With few branding items and many avatars this naturally does branding
    (logos/covers — needed for the landing surface) first/alongside, then drains
    avatars — instead of branding waiting behind every avatar.
    """
    import itertools

    work = []
    for b, a in itertools.zip_longest(branding_items, avatar_items):
        if b is not None:
            work.append(("branding", b))
        if a is not None:
            work.append(("avatar", a))
    return work


@celery_app.task(
    base=AsyncDatabaseTask,
    bind=True,
    name="modules.tasks.image_generation_tasks.generate_missing_agent_avatars",
    queue="low_priority",
    soft_time_limit=_AVATAR_SOFT_LIMIT,
    time_limit=_AVATAR_HARD_LIMIT,
)
async def generate_missing_agent_avatars(
    self,
    ecosystem_id: Optional[int] = None,
    limit: int = 10,
    force: bool = False,
) -> Dict[str, Any]:
    """
    Gated background hopper: generate avatars for agents that lack them.

    Drains the backlog over time WITHOUT blocking any reset/interactive path:
    - skips when no image engine is available (capability gated off);
    - single-flight per engine (never two generations at once on one model);
    - bounded by `limit` AND a per-run wall-clock budget, so a slow item is not
      killed mid-generation by Celery;
    - re-arms itself when it made progress and work remains, so a single enqueue
      drains the whole backlog (no beat schedule needed).

    Idempotent: only agents still missing an avatar are processed.
    """
    from modules.services.entity_image_service import generate_agent_avatar

    # Capability availability: no engine → don't attempt (and don't re-arm).
    if not image_engine_available(ecosystem_id or 1):
        logger.info("Avatar hopper: no image engine available; skipping.")
        return {"status": "engine_unavailable", "processed": 0, "generated": 0}

    with single_flight(IMAGE_ENGINE_RESOURCE) as acquired:
        if not acquired:
            # Another image generation holds the engine; defer this run.
            logger.info("Avatar hopper: engine busy; deferring 30s.")
            self.apply_async(
                kwargs={"ecosystem_id": ecosystem_id, "limit": limit, "force": force},
                countdown=30,
            )
            return {"status": "busy", "processed": 0, "generated": 0}

        deadline = time.monotonic() + max(_AVATAR_SOFT_LIMIT - _RUN_BUDGET_MARGIN_SECONDS, 60)

        db = SessionLocal()
        try:
            results = {"processed": 0, "generated": 0, "skipped": 0, "failed": 0, "errors": []}

            query = db.query(Agent).filter(
                Agent.enabled == True,
                Agent.listed == True,  # Only generate for public-facing agents
            )
            if ecosystem_id:
                query = query.filter(Agent.ecosystem_id == ecosystem_id)

            agents_needing_avatars = []
            for agent in query.all():
                has_direct_avatar = bool(agent.avatar_url)
                has_avatar_record = False
                if agent.avatars:
                    active_avatar = next(
                        (a for a in agent.avatars if a.is_active and (a.thumbnail_url or a.preview_url)),
                        None,
                    )
                    has_avatar_record = active_avatar is not None
                if not has_direct_avatar and not has_avatar_record:
                    agents_needing_avatars.append(agent)

            logger.info(
                f"Found {len(agents_needing_avatars)} agents needing avatars"
                f"{f' in ecosystem {ecosystem_id}' if ecosystem_id else ''}"
            )

            remaining = 0
            for idx, agent in enumerate(agents_needing_avatars):
                # Stop on the count limit OR the wall-clock budget; the rest are
                # picked up by the re-arm below.
                if results["processed"] >= limit or time.monotonic() >= deadline:
                    remaining = len(agents_needing_avatars) - idx
                    break

                results["processed"] += 1
                try:
                    eco_id = agent.ecosystem_id or 1  # Fall back to admin ecosystem
                    result = await generate_agent_avatar(
                        db=db, ecosystem_id=eco_id, agent_id=agent.id, force=force,
                    )
                    if result.get("success") and not result.get("skipped"):
                        results["generated"] += 1
                        logger.info(f"Generated avatar for agent {agent.slug}: {result.get('image_url')}")
                    elif result.get("skipped"):
                        results["skipped"] += 1
                    else:
                        results["failed"] += 1
                        results["errors"].append({
                            "agent_id": agent.id, "agent_slug": agent.slug,
                            "error": result.get("error", "Unknown error"),
                        })
                except Exception as e:
                    results["failed"] += 1
                    results["errors"].append({
                        "agent_id": agent.id, "agent_slug": agent.slug, "error": str(e),
                    })
                    logger.error(f"Failed to generate avatar for agent {agent.slug}: {e}")

            results["remaining"] = remaining
            logger.info(
                f"Avatar hopper run: {results['generated']} generated, "
                f"{results['skipped']} skipped, {results['failed']} failed, {remaining} remaining"
            )

            # Re-arm ONLY when we made progress and work remains. If a whole run
            # generated nothing (engine configured but unreachable), stop rather
            # than hammer a dead engine.
            if results["generated"] > 0 and remaining > 0:
                logger.info("Avatar hopper: re-arming to drain %d remaining.", remaining)
                self.apply_async(
                    kwargs={"ecosystem_id": ecosystem_id, "limit": limit, "force": force},
                    countdown=5,
                )

            return results
        finally:
            db.close()


@celery_app.task(
    base=AsyncDatabaseTask,
    bind=True,
    name="modules.tasks.image_generation_tasks.generate_agent_avatar_task",
    queue="default",
    soft_time_limit=120,
    time_limit=180,
)
async def generate_agent_avatar_task(
    self,
    agent_id: int,
    ecosystem_id: int,
    force: bool = False,
) -> Dict[str, Any]:
    """
    Generate avatar for a single agent.

    Args:
        agent_id: Agent to generate avatar for
        ecosystem_id: Ecosystem context
        force: Regenerate even if exists

    Returns:
        Generation result
    """
    from modules.services.entity_image_service import generate_agent_avatar

    db = SessionLocal()
    try:
        result = await generate_agent_avatar(
            db=db,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            force=force,
        )

        if result.get("success"):
            logger.info(f"Generated avatar for agent {agent_id}: {result.get('image_url')}")
        else:
            logger.warning(f"Failed to generate avatar for agent {agent_id}: {result}")

        return result

    finally:
        db.close()


@celery_app.task(
    base=AsyncDatabaseTask,
    bind=True,
    name="modules.tasks.image_generation_tasks.ensure_primary_agents_have_avatars",
    queue="low_priority",
    soft_time_limit=600,
    time_limit=900,
)
async def ensure_primary_agents_have_avatars(self) -> Dict[str, Any]:
    """
    Ensure all primary agents (featured on landing page) have avatars.

    This task specifically targets primary agents of public ecosystems
    to ensure the landing page displays properly.

    Returns:
        Summary of generation results
    """
    from modules.services.entity_image_service import generate_agent_avatar

    db = SessionLocal()
    try:
        results = {
            "processed": 0,
            "generated": 0,
            "skipped": 0,
            "failed": 0,
            "agents": [],
        }

        # Get all ecosystems with primary agents that are publicly listed
        ecosystems = db.query(Ecosystem).filter(
            Ecosystem.is_active == True,
            Ecosystem.listed == True,
            Ecosystem.primary_agent_id.isnot(None),
        ).all()

        for eco in ecosystems:
            agent = db.query(Agent).filter(Agent.id == eco.primary_agent_id).first()
            if not agent:
                continue

            # Check if avatar exists
            has_avatar = bool(agent.avatar_url)
            if not has_avatar and agent.avatars:
                active = next(
                    (a for a in agent.avatars if a.is_active and (a.thumbnail_url or a.preview_url)),
                    None
                )
                has_avatar = active is not None

            if has_avatar:
                results["skipped"] += 1
                continue

            results["processed"] += 1

            try:
                result = await generate_agent_avatar(
                    db=db,
                    ecosystem_id=eco.id,
                    agent_id=agent.id,
                    force=False,
                )

                if result.get("success"):
                    results["generated"] += 1
                    results["agents"].append({
                        "agent_slug": agent.slug,
                        "ecosystem_slug": eco.slug,
                        "avatar_url": result.get("image_url"),
                    })
                    logger.info(f"Generated avatar for primary agent {agent.slug} in {eco.slug}")
                else:
                    results["failed"] += 1
                    logger.warning(f"Failed to generate avatar for {agent.slug}: {result}")

            except Exception as e:
                results["failed"] += 1
                logger.error(f"Error generating avatar for {agent.slug}: {e}")

        logger.info(
            f"Primary agent avatar generation: {results['generated']} generated, "
            f"{results['skipped']} skipped, {results['failed']} failed"
        )

        return results

    finally:
        db.close()


@celery_app.task(
    base=AsyncDatabaseTask,
    bind=True,
    name="modules.tasks.image_generation_tasks.generate_missing_ecosystem_branding",
    queue="low_priority",
    soft_time_limit=_AVATAR_SOFT_LIMIT,
    time_limit=_AVATAR_HARD_LIMIT,
)
async def generate_missing_ecosystem_branding(
    self,
    ecosystem_id: Optional[int] = None,
    limit: int = 5,
    force: bool = False,
) -> Dict[str, Any]:
    """
    Gated background hopper: generate logo + cover for ecosystems missing them.

    Same contract as `generate_missing_agent_avatars` — engine-availability gate,
    single-flight per engine (shared with avatars), per-run wall-clock budget,
    and self-re-arm on progress — so branding drains over time without blocking
    the reset. Idempotent: only missing images are generated.
    """
    from modules.services.entity_image_service import EntityImageService

    if not image_engine_available(ecosystem_id or 1):
        logger.info("Branding hopper: no image engine available; skipping.")
        return {"status": "engine_unavailable", "processed": 0, "generated": 0}

    with single_flight(IMAGE_ENGINE_RESOURCE) as acquired:
        if not acquired:
            logger.info("Branding hopper: engine busy; deferring 30s.")
            self.apply_async(
                kwargs={"ecosystem_id": ecosystem_id, "limit": limit, "force": force},
                countdown=30,
            )
            return {"status": "busy", "processed": 0, "generated": 0}

        deadline = time.monotonic() + max(_AVATAR_SOFT_LIMIT - _RUN_BUDGET_MARGIN_SECONDS, 60)

        db = SessionLocal()
        try:
            results = {
                "processed": 0, "generated": 0, "logos_generated": 0,
                "covers_generated": 0, "failed": 0, "errors": [],
            }

            query = db.query(Ecosystem).filter(Ecosystem.is_active == True)
            if ecosystem_id:
                query = query.filter(Ecosystem.id == ecosystem_id)

            pending = []
            for eco in query.all():
                needs_logo = force or not bool(eco.logo_url)
                needs_cover = force or not bool(eco.cover_photo_url)
                if needs_logo or needs_cover:
                    pending.append((eco, needs_logo, needs_cover))

            logger.info(f"Found {len(pending)} ecosystem(s) needing branding")

            remaining = 0
            for idx, (eco, do_logo, do_cover) in enumerate(pending):
                if results["processed"] >= limit or time.monotonic() >= deadline:
                    remaining = len(pending) - idx
                    break
                results["processed"] += 1
                service = EntityImageService(db, eco.id)
                for image_type, counter in (("logo", "logos_generated"), ("cover_photo", "covers_generated")):
                    if (image_type == "logo" and not do_logo) or (image_type == "cover_photo" and not do_cover):
                        continue
                    try:
                        r = await service.generate_image(
                            entity_type="ecosystem", entity_id=eco.id,
                            image_type=image_type, force=force,
                        )
                        if r.get("success") and not r.get("skipped"):
                            results[counter] += 1
                            results["generated"] += 1
                            logger.info(f"Generated {image_type} for ecosystem {eco.slug}")
                        elif not r.get("skipped"):
                            results["failed"] += 1
                            results["errors"].append({
                                "ecosystem_slug": eco.slug, "image_type": image_type,
                                "error": r.get("error", "Unknown error"),
                            })
                    except Exception as e:
                        results["failed"] += 1
                        results["errors"].append({
                            "ecosystem_slug": eco.slug, "image_type": image_type, "error": str(e),
                        })
                        logger.error(f"Failed {image_type} for ecosystem {eco.slug}: {e}")

            results["remaining"] = remaining
            logger.info(
                f"Branding hopper run: {results['logos_generated']} logos, "
                f"{results['covers_generated']} covers, {results['failed']} failed, {remaining} remaining"
            )

            if results["generated"] > 0 and remaining > 0:
                logger.info("Branding hopper: re-arming to drain %d remaining.", remaining)
                self.apply_async(
                    kwargs={"ecosystem_id": ecosystem_id, "limit": limit, "force": force},
                    countdown=5,
                )

            return results
        finally:
            db.close()


@celery_app.task(
    base=AsyncDatabaseTask,
    bind=True,
    name="modules.tasks.image_generation_tasks.drain_image_hopper",
    queue="low_priority",
    soft_time_limit=_AVATAR_SOFT_LIMIT,
    time_limit=_AVATAR_HARD_LIMIT,
)
async def drain_image_hopper(
    self,
    ecosystem_id: Optional[int] = None,
    limit: int = 10,
    force: bool = False,
    do_avatars: bool = True,
    do_branding: bool = True,
) -> Dict[str, Any]:
    """Unified, FAIR image hopper: drains ecosystem branding + agent avatars
    interleaved under a single lock, so neither starves the other.

    This is the seed's entry point (one enqueue covers both). Same gates as the
    per-type hoppers — engine-availability, single-flight, per-run wall-clock
    budget, self-re-arm on progress — plus observable depth logging.
    """
    from modules.services.entity_image_service import EntityImageService, generate_agent_avatar

    if not image_engine_available(ecosystem_id or 1):
        logger.info("Image hopper: no image engine available; skipping.")
        return {"status": "engine_unavailable", "processed": 0, "generated": 0}

    with single_flight(IMAGE_ENGINE_RESOURCE) as acquired:
        if not acquired:
            logger.info("Image hopper: engine busy; deferring 30s.")
            self.apply_async(
                kwargs={
                    "ecosystem_id": ecosystem_id, "limit": limit, "force": force,
                    "do_avatars": do_avatars, "do_branding": do_branding,
                },
                countdown=30,
            )
            return {"status": "busy", "processed": 0, "generated": 0}

        deadline = time.monotonic() + max(_AVATAR_SOFT_LIMIT - _RUN_BUDGET_MARGIN_SECONDS, 60)
        db = SessionLocal()
        try:
            branding = _ecosystems_needing_branding(db, ecosystem_id, force) if do_branding else []
            avatars = _agents_needing_avatars(db, ecosystem_id) if do_avatars else []
            work = _interleave_image_work(branding, avatars)

            logger.info(
                "Image hopper: draining %d item(s) (%d branding, %d avatars)",
                len(work), len(branding), len(avatars),
            )

            results = {
                "processed": 0, "generated": 0, "failed": 0,
                "avatars": 0, "logos": 0, "covers": 0,
            }
            remaining = 0
            for idx, (kind, item) in enumerate(work):
                if results["processed"] >= limit or time.monotonic() >= deadline:
                    remaining = len(work) - idx
                    break
                results["processed"] += 1
                try:
                    if kind == "avatar":
                        r = await generate_agent_avatar(
                            db=db, ecosystem_id=item.ecosystem_id or 1, agent_id=item.id, force=force,
                        )
                        if r.get("success") and not r.get("skipped"):
                            results["generated"] += 1
                            results["avatars"] += 1
                        elif not r.get("skipped"):
                            results["failed"] += 1
                    else:
                        eco, do_logo, do_cover = item
                        service = EntityImageService(db, eco.id)
                        for image_type, counter in (("logo", "logos"), ("cover_photo", "covers")):
                            if (image_type == "logo" and not do_logo) or (image_type == "cover_photo" and not do_cover):
                                continue
                            r = await service.generate_image(
                                entity_type="ecosystem", entity_id=eco.id, image_type=image_type, force=force,
                            )
                            if r.get("success") and not r.get("skipped"):
                                results["generated"] += 1
                                results[counter] += 1
                            elif not r.get("skipped"):
                                results["failed"] += 1
                except Exception as e:
                    results["failed"] += 1
                    logger.error("Image hopper item failed (%s): %s", kind, e)

            results["remaining"] = remaining
            logger.info(
                "Image hopper run: %d generated (%d avatars, %d logos, %d covers), "
                "%d failed, %d remaining",
                results["generated"], results["avatars"], results["logos"], results["covers"],
                results["failed"], remaining,
            )

            if results["generated"] > 0 and remaining > 0:
                logger.info("Image hopper: re-arming to drain %d remaining.", remaining)
                self.apply_async(
                    kwargs={
                        "ecosystem_id": ecosystem_id, "limit": limit, "force": force,
                        "do_avatars": do_avatars, "do_branding": do_branding,
                    },
                    countdown=5,
                )

            return results
        finally:
            db.close()
