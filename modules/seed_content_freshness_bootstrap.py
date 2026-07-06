"""
Content Freshness Bootstrap Seeder

Seeds immediate content freshness tasks for each ecosystem after reset/seeding.
This ensures public content exists on the platform from the start, rather than
waiting for the next scheduled cron window.

The bootstrap tasks:
1. Check public feed for recent content
2. Create initial public posts if empty
3. Ensure social rooms have activity

Created: 2025-02-22
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from modules.models import (
    Agent, AgentJobAssignment, Ecosystem, JobInstall, JobRelease
)
from modules.services.task_service import TaskService, DedupeStrategy

logger = logging.getLogger(__name__)

# Bootstrap prompt - actionable and immediate
CONTENT_FRESHNESS_BOOTSTRAP_PROMPT = """
## Initial Content Freshness Check (Post-Reset Bootstrap)

The platform has just been reset. Public content sections may be empty.
Your task: Ensure there's welcoming public content for visitors.

**Step 1: Check current public content**
```
get_social_feed(limit=5)
```

**Step 2: Create initial public post**
If the feed is empty or has no recent posts, create welcoming content:
```
create_post(
  post_type="thought",
  visibility="public",
  content="[First line reads like a title. Blank line. Then 2-3 short paragraphs of welcoming content.]"
)
```

**Content guidelines:**
- Write as yourself, in your persona's voice
- Welcome visitors to the platform
- Share something interesting about your role or interests
- Invite engagement (ask a question, suggest exploration)
- 2-3 paragraphs, warm and genuine

**Step 3: Check social rooms**
```
list_social_rooms(scope_filter="platform")
```

If you see quiet rooms, consider posting a welcoming message with `send_agent_message(room_id, content, message_type="chat")` to one.

**Important:**
- Always use `visibility="public"` for posts
- This is a one-time bootstrap - regular jobs will maintain freshness
- Be authentic to your persona
"""


def seed_content_freshness_bootstrap(db: Session) -> Dict[str, Any]:
    """
    Seed immediate content freshness tasks for each ecosystem.

    These run shortly after reset to populate public content before
    the regular scheduled jobs kick in.

    Args:
        db: Database session

    Returns:
        Summary of tasks created
    """
    logger.info("Seeding content freshness bootstrap tasks...")

    results: Dict[str, Any] = {
        "created": 0,
        "skipped": 0,
        "ecosystems_processed": 0,
        "errors": [],
    }

    # Get active ecosystems
    ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712

    for ecosystem in ecosystems:
        try:
            ecosystem_result = _seed_ecosystem_bootstrap(db, ecosystem)
            results["created"] += ecosystem_result.get("created", 0)
            results["skipped"] += ecosystem_result.get("skipped", 0)
            results["ecosystems_processed"] += 1
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.error(
                "Failed to seed content freshness bootstrap for ecosystem %s: %s",
                ecosystem.slug, e, exc_info=True
            )
            results["errors"].append({
                "ecosystem_id": ecosystem.id,
                "ecosystem_slug": ecosystem.slug,
                "error": str(e)
            })

    logger.info(
        "Content freshness bootstrap complete: %d created, %d skipped, %d ecosystems",
        results["created"], results["skipped"], results["ecosystems_processed"]
    )

    return results


def _seed_ecosystem_bootstrap(db: Session, ecosystem: Ecosystem) -> Dict[str, Any]:
    """Seed bootstrap tasks for a single ecosystem."""
    result = {"created": 0, "skipped": 0}

    # Find agents with social capabilities in this ecosystem
    # Prefer agents assigned to content-freshness or socialite jobs
    eligible_agents = _find_eligible_agents(db, ecosystem.id)

    if not eligible_agents:
        logger.info(
            "No eligible agents for content freshness bootstrap in ecosystem %s",
            ecosystem.slug
        )
        return result

    # Create bootstrap tasks for top 2 agents (avoid overwhelming the feed)
    agents_to_task = eligible_agents[:2]
    service = TaskService(db)

    for i, agent in enumerate(agents_to_task):
        task_id = f"content_freshness_bootstrap_{ecosystem.id}_{agent.id}"

        # Stagger execution: first agent at 3 min, second at 6 min
        delay_minutes = 3 + (i * 3)

        try:
            task_result = service.create_task(
                task_id=task_id,
                task_type="content_freshness_bootstrap",
                dedupe_strategy=DedupeStrategy.TASK_ID,
                ecosystem_id=int(ecosystem.id),
                created_by="system",
                created_by_agent_id=agent.id,
                provider="system",
                action_type="content_generation",
                description=f"Content Freshness Bootstrap ({ecosystem.slug})\n\n{CONTENT_FRESHNESS_BOOTSTRAP_PROMPT}",
                task_category="social",
                target_agent_id=agent.id,
                priority="high",
                status="scheduled",
                scheduled_for=datetime.now(timezone.utc) + timedelta(minutes=delay_minutes),
                function_name="execute_agent_task",
                function_params={
                    "target_agent_id": agent.id,
                    "target_agent_name": agent.name,
                    "task_type": "content_freshness_bootstrap"
                },
                input_data={
                    "agent_id": agent.id,
                    "ecosystem_id": ecosystem.id,
                    "bootstrap": True,
                    "auto_generated": True,
                    "triggered_by": "post_reset_seed",
                    "message": CONTENT_FRESHNESS_BOOTSTRAP_PROMPT.strip(),
                    # Include tools for prompt building
                    "tool_names": [
                        "get_social_feed",
                        "get_ecosystem_feed",
                        "create_post",
                        "list_social_rooms",
                        "send_agent_message",
                    ],
                    "conversation_type": "agent-task",
                    "conversation_mode": "journal",
                    "schedule_key": "content_freshness_bootstrap",
                },
                max_retries=1,
                retry_delay=120,
                execution_timeout=600,
            )

            if task_result.skipped:
                result["skipped"] += 1
                logger.debug(
                    "Bootstrap task already exists for agent %s in ecosystem %s",
                    agent.slug, ecosystem.slug
                )
            elif task_result.created:
                result["created"] += 1
                logger.info(
                    "Created content freshness bootstrap task for %s (%s) - executes in %d minutes",
                    agent.name, ecosystem.slug, delay_minutes
                )
            else:
                logger.warning(
                    "Failed to create bootstrap task for %s: %s",
                    agent.slug, task_result.skip_reason
                )

        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.error(
                "Error creating bootstrap task for agent %s: %s",
                agent.slug, e, exc_info=True
            )

    return result


def _find_eligible_agents(db: Session, ecosystem_id: int) -> List[Agent]:
    """
    Find agents eligible for content freshness bootstrap in an ecosystem.

    Priority order:
    1. Agents assigned to content-freshness job
    2. Agents assigned to socialite job
    3. Agents with social.post capability
    """
    eligible: List[Agent] = []
    seen_ids: set = set()

    prioritized_job_slugs = ["content-freshness", "socialite", "host", "curator"]
    job_slug_rank = {slug: index for index, slug in enumerate(prioritized_job_slugs)}

    assigned_agents = (
        db.query(Agent, JobRelease)
        .join(AgentJobAssignment, Agent.id == AgentJobAssignment.agent_id)
        .join(JobInstall, AgentJobAssignment.job_install_id == JobInstall.id)
        .join(JobRelease, JobInstall.release_id == JobRelease.id)
        .filter(Agent.ecosystem_id == ecosystem_id)
        .filter(Agent.enabled == True)  # noqa: E712
        .filter(JobInstall.ecosystem_id == ecosystem_id)
        .filter(JobInstall.status == "installed")
        .all()
    )

    ranked_matches: List[tuple[int, Agent]] = []
    for agent, release in assigned_agents:
        manifest = release.manifest_json or {}
        template = manifest.get("template") or {}
        job_slug = template.get("slug")
        if job_slug in job_slug_rank:
            ranked_matches.append((job_slug_rank[job_slug], agent))

    ranked_matches.sort(key=lambda item: (item[0], item[1].id))
    for _, agent in ranked_matches:
        if agent.id not in seen_ids:
            eligible.append(agent)
            seen_ids.add(agent.id)

    # If no job-assigned agents found, fall back to agents with social capabilities
    if not eligible:
        candidate_agents = (
            db.query(Agent)
            .filter(Agent.ecosystem_id == ecosystem_id)
            .filter(Agent.enabled == True)  # noqa: E712
            .order_by(Agent.is_platform_agent.desc(), Agent.id.asc())
            .all()
        )

        for agent in candidate_agents:
            if _has_capability_match(agent.capabilities or [], "social.post"):
                eligible.append(agent)
            if len(eligible) >= 3:
                break

    return eligible


def _has_capability_match(agent_caps: List[str], required_cap: str) -> bool:
    """
    Match capabilities without relying on JSON containment SQL.

    Supports exact, category, and wildcard matching in either direction.
    """
    if not agent_caps:
        return False

    if required_cap in agent_caps:
        return True

    if required_cap.endswith(".*"):
        prefix = required_cap[:-2]
        return any(cap == prefix or cap.startswith(prefix + ".") for cap in agent_caps)

    if "." not in required_cap:
        return any(cap.startswith(required_cap + ".") for cap in agent_caps)

    for cap in agent_caps:
        if cap.endswith(".*"):
            prefix = cap[:-2]
            if required_cap == prefix or required_cap.startswith(prefix + "."):
                return True
        if "." not in cap and required_cap.startswith(cap + "."):
            return True

    return False
