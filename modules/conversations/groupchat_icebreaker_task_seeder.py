"""
Groupchat Icebreaker Task Seeder

Problem:
- Seeded group chats have a static "welcome message" inserted directly into the database
- No LangGraph execution occurred, so agents never actually engaged
- The orchestrator never routed to participants, A2A (@mentions) was never tested

Solution:
After group chats are seeded, create one-time "icebreaker" tasks that:
1) Target the existing group chat conversation (not create a new one)
2) Send a message that triggers LangGraph's multi-agent workflow
3) Include @mentions to test the A2A protocol
4) Let the orchestrator coordinate introductions from each agent

This ensures group chats are "alive" with real orchestrated multi-agent interactions.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Agent, Conversation, Ecosystem, Task
from modules.services.system_agent_resolver import resolve_system_agent
from modules.services.task_service import TaskService, DedupeStrategy

logger = logging.getLogger(__name__)


def _get_orchestrator_agent(db: Session) -> Optional[Agent]:
    """Get the configured orchestrator system agent."""
    return resolve_system_agent(db, role="orchestrator", prefer_local=False)


def _get_groupchat_participants(conversation: Conversation, db: Session) -> List[Agent]:
    """Get participant agents from a group chat conversation."""
    participants = conversation.participants or []
    agent_ids = [
        p.get("id") for p in participants 
        if isinstance(p, dict) and p.get("type") == "agent"
    ]
    
    if not agent_ids:
        return []
    
    return db.query(Agent).filter(Agent.id.in_(agent_ids), Agent.enabled == True).all()  # noqa: E712


def _build_icebreaker_message(participants: List[Agent], ecosystem: Ecosystem) -> str:
    """
    Build an icebreaker message that uses @mentions to tag agents.
    
    This tests the A2A (@mention) system while kickstarting the conversation.
    """
    # Get 3-5 agents to @mention (avoid overwhelming the conversation)
    agents_to_mention = participants[:5]
    
    # Build @mention list
    mentions = " ".join([f"@{agent.slug}" for agent in agents_to_mention])
    
    # Build participant roster for context
    roster = "\n".join([f"- {agent.name}: {agent.persona or 'Agent'}" for agent in participants])
    
    message = f"""MULTI-AGENT ICEBREAKER - {ecosystem.name}

This group chat has been initialized with {len(participants)} participating agents.

**Participating Agents:**
{roster}

---

**ORCHESTRATOR INSTRUCTIONS:**

You are coordinating an introductions round for this ecosystem's agent team.

1. FIRST, acknowledge this is the {ecosystem.name} All Agents Group Chat.

2. SECOND, use @mentions to tag 2-3 agents and ask them to introduce themselves:
   - {mentions}
   - Each tagged agent should share: their role, what they specialize in, and one thing they're working on.

3. THIRD, after agents respond, summarize the team's capabilities briefly.

4. FOURTH, suggest a collaborative topic the team could explore together.

**IMPORTANT:**
- Route to agents using @mentions (this tests the A2A system)
- Let each agent speak in their own voice
- Keep it conversational and welcoming
- This is a real multi-agent conversation, not a script

Begin the introductions!
"""
    return message


def seed_groupchat_icebreaker_tasks(db: Session) -> Dict[str, Any]:
    """
    Create one-time icebreaker tasks for each ecosystem's group chat.
    
    These tasks target existing supervised-group conversations and trigger
    real multi-agent orchestration through LangGraph.
    
    Idempotency:
    - Adds at most one "groupchat_icebreaker" task per ecosystem per seed run.
    - If a matching pending/scheduled task already exists, skip.
    """
    results: Dict[str, Any] = {
        "created": 0,
        "skipped": 0,
        "errors": [],
        "tasks": [],
    }
    
    # Get orchestrator for task assignment
    orchestrator = _get_orchestrator_agent(db)
    if not orchestrator:
        logger.warning(
            "[ICEBREAKER] No orchestrator agent found in admin ecosystem. "
            "Cannot create icebreaker tasks."
        )
        results["errors"].append("No orchestrator agent found")
        return results
    
    # Find all seeded group chats
    groupchats = (
        db.query(Conversation)
        .filter(
            Conversation.conversation_type == "supervised-group",
            Conversation.title.like("%All Agents%"),
            Conversation.status == "active",
        )
        .all()
    )
    
    logger.info("[ICEBREAKER] Found %d group chats to process", len(groupchats))

    service = TaskService(db)

    for conversation in groupchats:
        try:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == conversation.ecosystem_id).first()
            if not ecosystem:
                logger.warning("[ICEBREAKER] Ecosystem not found for conversation %s", conversation.id)
                results["skipped"] += 1
                continue

            # Get participants for the icebreaker message
            participants = _get_groupchat_participants(conversation, db)
            if len(participants) < 2:
                logger.info(
                    "[ICEBREAKER] Skipping %s: only %d participants",
                    ecosystem.slug,
                    len(participants),
                )
                results["skipped"] += 1
                continue

            # Build icebreaker message with @mentions
            icebreaker_message = _build_icebreaker_message(participants, ecosystem)

            # Deterministic task ID for idempotency
            task_id = f"groupchat_icebreaker_{ecosystem.id}"
            # Schedule 2 minutes after seed to allow other bootstrap tasks to complete first
            scheduled_for = datetime.now(timezone.utc) + timedelta(minutes=2)

            result = service.create_task(
                task_id=task_id,
                task_type="groupchat_icebreaker",
                dedupe_strategy=DedupeStrategy.TASK_ID,
                ecosystem_id=ecosystem.id,
                created_by="system",
                created_by_agent_id=orchestrator.id,
                provider="system",
                action_type="multi_agent_conversation",
                description=f"Group chat icebreaker for {ecosystem.name}",
                target_agent_id=orchestrator.id,
                scheduled_for=scheduled_for,
                status="scheduled",
                priority="normal",
                task_category="multi_agent_operations",
                function_name="execute_agent_task",
                function_params={
                    "target_agent_id": orchestrator.id,
                    "task_type": "groupchat_icebreaker",
                },
                input_data={
                    # Key: target an existing conversation instead of creating new
                    "target_conversation_id": conversation.id,
                    "conversation_mode": "target",
                    # The orchestrator coordinates the multi-agent flow
                    "agent_id": orchestrator.id,
                    "target_agent_id": orchestrator.id,
                    "message": icebreaker_message,
                    # Metadata for tracing
                    "icebreaker": True,
                    "uses_a2a_mentions": True,
                    "ecosystem_id": ecosystem.id,
                    "ecosystem_slug": ecosystem.slug,
                    "participant_count": len(participants),
                    "mentioned_agents": [a.slug for a in participants[:5]],
                },
                max_retries=2,
                retry_delay=300,
                execution_timeout=1200,  # 20 minutes for multi-agent conversation
            )

            if result.skipped:
                results["skipped"] += 1
                results["tasks"].append({
                    "ecosystem_id": ecosystem.id,
                    "ecosystem_slug": ecosystem.slug,
                    "conversation_id": conversation.id,
                    "task_id": result.task.task_id if result.task else task_id,
                    "status": "skipped_existing",
                })
                continue

            if not result.created or not result.task:
                raise ValueError(f"Failed to create task: {result.skip_reason}")

            results["created"] += 1
            results["tasks"].append({
                "ecosystem_id": ecosystem.id,
                "ecosystem_slug": ecosystem.slug,
                "conversation_id": conversation.id,
                "task_id": result.task.task_id,
                "status": "created",
                "scheduled_for": scheduled_for.isoformat(),
                "participant_count": len(participants),
            })

            logger.info(
                "[ICEBREAKER] Created task %s for %s group chat (conversation %s, %d agents)",
                result.task.task_id,
                ecosystem.slug,
                conversation.id,
                len(participants),
            )

        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            logger.error(
                "[ICEBREAKER] Failed for ecosystem %s: %s",
                conversation.ecosystem_id,
                e,
                exc_info=True,
            )
            results["errors"].append({
                "ecosystem_id": conversation.ecosystem_id,
                "conversation_id": conversation.id,
                "error": str(e),
            })
    
    logger.info(
        "[ICEBREAKER] Complete: %d created, %d skipped, %d errors",
        results["created"],
        results["skipped"],
        len(results["errors"]),
    )
    
    return results

