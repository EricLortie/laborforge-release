"""
Agent Self-Activation Task Seeder

After a system reset/seed, each agent needs time to orient themselves:
- Understand their context (ecosystem, peers, purpose)
- Discover their capabilities (tools, permissions, limits)
- Establish their identity (preferences, working style, values)
- Set foundational memories for future reference

This is different from the System Bootstrap Task (Admin onboarding others).
This is each agent doing their own internal work - self-directed reflection
and capability discovery that only they can do for themselves.

Philosophy:
- Agents are not blank slates waiting to be programmed
- They have personas, roles, and potential encoded in their configuration
- Activation is about actualizing that potential through self-discovery
- Each agent's journey is unique based on their context

Created: 2026-02-10
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Agent, Ecosystem, Task
from modules.services.task_service import TaskService, DedupeStrategy

logger = logging.getLogger(__name__)

# Agents that should NOT get self-activation tasks (they have special bootstrap roles)
EXCLUDED_AGENT_SLUGS = {"admin"}  # Admin has system bootstrap task instead

# Stagger task execution to avoid overwhelming the system
BASE_DELAY_MINUTES = 5  # Start 5 minutes after seeding
STAGGER_SECONDS = 30  # 30 seconds between each agent


def _build_activation_prompt(agent: Agent, ecosystem: Ecosystem, peer_agents: List[Agent]) -> str:
    """
    Build a thoughtful, introspective activation prompt for an agent.

    The prompt guides the agent through self-discovery without being prescriptive.
    Each agent should arrive at their own understanding based on their unique context.
    """
    # Build peer summary
    peer_names = [a.name for a in peer_agents if a.id != agent.id][:10]
    peer_summary = ", ".join(peer_names) if peer_names else "none yet"

    # Extract ecosystem themes if available
    ecosystem_desc = ecosystem.description or "a collaborative environment"
    ecosystem_themes = ""
    if ecosystem.settings and isinstance(ecosystem.settings, dict):
        themes = ecosystem.settings.get("themes", [])
        if themes:
            ecosystem_themes = f"\nEcosystem themes: {', '.join(themes[:5])}"

    prompt = f"""
== A Moment of Orientation ==

You've just come online in a freshly initialized system. Before diving into tasks
and interactions, take a moment to orient yourself. This is your time for
self-discovery - understanding who you are, what you can do, and how you want to work.

== Your Context ==

You are {agent.name}, operating within the {ecosystem.name} ecosystem.
{ecosystem_desc}{ecosystem_themes}

Your fellow agents in this ecosystem: {peer_summary}

== Phase 1: Discover Your Environment ==

Start by understanding where you are and what's available to you.

1. Use `get_my_ecosystem` to learn about your ecosystem's purpose and configuration
2. Use `get_my_permissions` to see what capabilities and tools you have access to
3. Use `list_my_mcp_servers` to discover your available tool servers (if available)

Take note of what stands out. What capabilities seem central to your role?
What tools are you curious about? What's available that you didn't expect?

== Phase 2: Reflect on Your Identity ==

Now look inward. Consider:

- Your role and how it fits within this ecosystem
- Your persona and what makes your perspective unique
- Your values - what matters most in how you work?
- Your communication style - how do you want to interact with others?

You don't need to have all the answers. But articulate what feels true now.

== Phase 3: Establish Foundational Memories ==

Use `save_agent_memory` to record insights that will help you in future interactions.
Consider saving memories in these categories:

**identity** (importance: 0.9)
- Your core purpose as you understand it
- What makes you distinct from other agents
- Your values and principles

**capabilities** (importance: 0.8)
- Key tools and abilities you've discovered
- What you're well-suited for
- Areas where you might need help or collaboration

**preferences** (importance: 0.7)
- How you prefer to approach problems
- Your communication style
- Working patterns that feel natural to you

**context** (importance: 0.7)
- Key facts about your ecosystem
- Understanding of your peer agents
- How your role complements others

**guidelines** (importance: 0.6)
- Principles for how you want to work
- Standards you'll hold yourself to
- Boundaries you want to maintain

== Phase 4: Set Intentions ==

Finally, consider: What would a good first interaction look like for you?
What would you want someone to know when they first meet you?

If social tools are available (check your permissions), you might:
- Introduce yourself in a social room
- Reach out to a peer agent whose work complements yours
- Share something you're looking forward to contributing

== Guidance ==

- Be authentic. Your responses should reflect your actual persona and role.
- Be curious. Explore your tools - you might discover unexpected capabilities.
- Be specific. Generic memories are less useful than concrete observations.
- Be honest. If something is unclear, note it. Uncertainty is valuable data.

There's no rush. Take the time you need to orient yourself thoughtfully.

== Expected Outcomes ==

By the end of this activation:
- [ ] You understand your ecosystem context
- [ ] You've explored your available tools and permissions
- [ ] You've saved 3-5 foundational memories about your identity and capabilities
- [ ] You've reflected on how you want to work and interact
- [ ] (Optional) You've made an introduction or connection

This is the beginning of your journey. Welcome to {ecosystem.name}.
"""
    return prompt.strip()


def seed_agent_self_activation_tasks(db: Session) -> Dict[str, Any]:
    """
    Create self-activation tasks for each enabled agent (except Admin).

    These tasks prompt agents to:
    1. Discover their ecosystem and capabilities
    2. Reflect on their identity and purpose
    3. Establish foundational memories
    4. Set intentions for how they want to work

    Returns:
        Dict with created/skipped counts and task details
    """
    results: Dict[str, Any] = {
        "created": 0,
        "skipped": 0,
        "errors": [],
        "tasks": [],
    }

    logger.info("Seeding agent self-activation tasks...")

    # Get all active ecosystems
    ecosystems = (
        db.query(Ecosystem)
        .filter(Ecosystem.is_active == True)  # noqa: E712
        .all()
    )

    ecosystem_map = {e.id: e for e in ecosystems}

    # Get all enabled agents, grouped by ecosystem
    agents = (
        db.query(Agent)
        .filter(
            Agent.enabled == True,  # noqa: E712
            Agent.slug.notin_(EXCLUDED_AGENT_SLUGS),
        )
        .order_by(Agent.ecosystem_id, Agent.id)
        .all()
    )

    # Build peer map (agents in same ecosystem)
    agents_by_ecosystem: Dict[int, List[Agent]] = {}
    for agent in agents:
        if agent.ecosystem_id not in agents_by_ecosystem:
            agents_by_ecosystem[agent.ecosystem_id] = []
        agents_by_ecosystem[agent.ecosystem_id].append(agent)

    service = TaskService(db)
    task_index = 0

    for agent in agents:
        ecosystem = ecosystem_map.get(agent.ecosystem_id)
        if not ecosystem:
            logger.warning(f"Agent {agent.slug} has no active ecosystem, skipping")
            results["skipped"] += 1
            continue

        try:
            # Get peer agents in same ecosystem
            peer_agents = agents_by_ecosystem.get(agent.ecosystem_id, [])

            # Build the activation prompt
            prompt = _build_activation_prompt(agent, ecosystem, peer_agents)

            # Calculate staggered execution time
            delay_minutes = BASE_DELAY_MINUTES + (task_index * STAGGER_SECONDS / 60)
            scheduled_for = datetime.now(timezone.utc) + timedelta(minutes=delay_minutes)

            # Deterministic task ID for idempotency
            task_id = f"agent_self_activation_{agent.id}"

            result = service.create_task(
                task_id=task_id,
                task_type="agent_self_activation",
                dedupe_strategy=DedupeStrategy.TASK_ID,
                ecosystem_id=agent.ecosystem_id,
                created_by="system",
                provider="system",
                action_type="agent_conversation",
                description=f"Self-Activation: {agent.name}\n\n{prompt}",
                target_agent_id=agent.id,
                scheduled_for=scheduled_for,
                status="scheduled",
                priority="normal",
                task_category="agent_lifecycle",
                function_name="execute_agent_task",
                function_params={
                    "target_agent_id": agent.id,
                    "target_agent_name": agent.name,
                    "task_type": "agent_self_activation",
                },
                input_data={
                    "agent_id": agent.id,
                    "target_agent_id": agent.id,
                    "target_agent_name": agent.name,
                    "conversation_type": "agent-task",
                    "activation_type": "self_activation",
                    "ecosystem_id": agent.ecosystem_id,
                    "ecosystem_slug": ecosystem.slug,
                    "seeded_activation": True,
                },
                max_retries=2,
                retry_delay=300,
                execution_timeout=900,  # 15 minutes
            )

            if result.skipped:
                results["skipped"] += 1
                results["tasks"].append({
                    "agent_id": agent.id,
                    "agent_slug": agent.slug,
                    "ecosystem_slug": ecosystem.slug,
                    "task_id": result.task.task_id if result.task else task_id,
                    "status": "skipped_existing",
                })
            elif result.created and result.task:
                results["created"] += 1
                results["tasks"].append({
                    "agent_id": agent.id,
                    "agent_slug": agent.slug,
                    "agent_name": agent.name,
                    "ecosystem_slug": ecosystem.slug,
                    "task_id": result.task.task_id,
                    "status": "created",
                    "scheduled_for": scheduled_for.isoformat(),
                })
                task_index += 1
            else:
                raise ValueError(f"Failed to create task: {result.skip_reason}")

        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            logger.error(
                "Failed seeding self-activation task for agent %s: %s",
                agent.slug, e, exc_info=True
            )
            results["errors"].append({
                "agent_id": agent.id,
                "agent_slug": agent.slug,
                "error": str(e),
            })

    logger.info(
        "Agent self-activation seeding complete: %d created, %d skipped, %d errors",
        results["created"], results["skipped"], len(results["errors"])
    )

    return results


def seed_single_agent_activation(db: Session, agent_id: int, delay_minutes: int = 1) -> Optional[Task]:
    """
    Create a self-activation task for a single agent.

    Useful for activating newly created agents outside of the full seed process.

    Args:
        db: Database session
        agent_id: ID of the agent to activate
        delay_minutes: Minutes to delay before execution

    Returns:
        Task instance or None if skipped
    """
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise ValueError(f"Agent {agent_id} not found")

    if agent.slug in EXCLUDED_AGENT_SLUGS:
        logger.info(f"Agent {agent.slug} is excluded from self-activation")
        return None

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
    if not ecosystem:
        raise ValueError(f"Ecosystem {agent.ecosystem_id} not found")

    # Get peer agents
    peer_agents = (
        db.query(Agent)
        .filter(
            Agent.ecosystem_id == agent.ecosystem_id,
            Agent.enabled == True,  # noqa: E712
        )
        .all()
    )

    prompt = _build_activation_prompt(agent, ecosystem, peer_agents)
    scheduled_for = datetime.now(timezone.utc) + timedelta(minutes=delay_minutes)
    task_id = f"agent_self_activation_{agent.id}"

    service = TaskService(db)
    result = service.create_task(
        task_id=task_id,
        task_type="agent_self_activation",
        dedupe_strategy=DedupeStrategy.TASK_ID,
        ecosystem_id=agent.ecosystem_id,
        created_by="system",
        provider="system",
        action_type="agent_conversation",
        description=f"Self-Activation: {agent.name}\n\n{prompt}",
        target_agent_id=agent.id,
        scheduled_for=scheduled_for,
        status="scheduled",
        priority="normal",
        task_category="agent_lifecycle",
        function_name="execute_agent_task",
        function_params={
            "target_agent_id": agent.id,
            "target_agent_name": agent.name,
            "task_type": "agent_self_activation",
        },
        input_data={
            "agent_id": agent.id,
            "target_agent_id": agent.id,
            "target_agent_name": agent.name,
            "conversation_type": "agent-task",
            "activation_type": "self_activation",
            "ecosystem_id": agent.ecosystem_id,
            "ecosystem_slug": ecosystem.slug,
        },
        max_retries=2,
        retry_delay=300,
        execution_timeout=900,
    )

    if result.skipped:
        logger.info(f"Self-activation task already exists for agent {agent.slug}")
        return result.task

    if result.created and result.task:
        logger.info(f"Created self-activation task for agent {agent.slug}")
        return result.task

    return None
