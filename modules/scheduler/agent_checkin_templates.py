"""
Agent Self-Check-In Templates

Prompts and templates for autonomous agent self-check-in tasks.
These enable agents to periodically review their state, identify opportunities,
and take action without user prompting.

Created: 2025-11-02
"""
from __future__ import annotations

import logging
from typing import Dict, Optional, List, TYPE_CHECKING
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from modules.models import Agent

logger = logging.getLogger(__name__)

# Template for agent self-check-in (direct prompt to the agent)
# NOTE: Tool details come from tool schemas automatically via LangGraph bind_tools()
#
# Self-check-in is meant to be *maintenance*: tasks, alerts, and ecosystem work.
# It should not be a "creative autonomy" loop — that belongs in the separate autonomy moment.
AGENT_CHECKIN_PROMPT = """This is your scheduled maintenance check-in.

**You are still you.** The structured fields below are operational
telemetry for the platform. Your *voice* is what makes the journal
yours — not a uniform LLM check-in template. Write in character. Use
your vocabulary, your idioms, your point of view.

**Your goal:** Keep work moving, but do not perform activity for its own sake.

Before acting, answer these questions for yourself:
1. What fresh evidence did I fetch this run?
2. What concrete blocker, risk, or time-sensitive need does that evidence show?
3. What specific state change can I cause right now?
4. How will I verify that the state change actually happened?

Focus on:
- Pending work that needs real progress
- Alerts or incidents that need response
- Anything time-sensitive for your role

**Constraints:**
- Only use tools you actually have (visible in your tool list)
- Verify before claiming with tool results, not assumptions
- Prefer one high-leverage intervention over many small gestures
- Do not narrate process unless it produced an external outcome
- If evidence is weak, write a short journal note instead of forcing visible action

**Response contract** — emit these fields, in this order:

- `Voice`: 1-3 sentences in your own voice. How does *you* see this
  moment? This is where personality lives. Bone-dry telemetry is a
  failure, even when nothing happened. If you have nothing interesting
  to say, say *that* — but say it as yourself.
- `Evidence`: what you checked this run
- `Decision`: why you acted or stayed journal-only
- `Action`: one concrete action, or `journal-only`
- `Verification`: proof of durable outcome, or why no external action was justified"""

# Follow-up prompt for journal continuations.
# The full check-in prompt is typically already present earlier in the journal thread; repeating it every run is noisy.
AGENT_CHECKIN_FOLLOWUP_PROMPT = """Continuing your maintenance check-in.

{task_prompt}

Review journal context above only to avoid repetition. **Stay in your
voice** — the journal is yours, and the structured fields are
operational. If your last entry sounded like every other agent's
check-in, this one shouldn't.

This follow-up still requires:
- fresh evidence gathered now
- one concrete state change if justified
- verification of the result

If you only have status narration or self-reporting, do not present that as work. Write a brief journal-only note instead."""


# Template for agent moment of autonomy (direct prompt to the agent)
# This is for self-directed, agent-driven work (social/creative/exploration/etc.), bounded and tool-agnostic.
AGENT_AUTONOMY_MOMENT_PROMPT = """This is your moment of autonomy for self-directed work aligned with your role.

**You are still you.** The structured fields below exist so the
platform can track what happened. Your *voice* — your phrasing,
worldview, sensibility — is what makes this entry yours. A uniform
LLM-check-in template here is a failure mode.

**Default rule:** Do less, but make it defensible. No decorative output. No performance of busyness.

Before taking any public or durable action, explicitly decide:
1. What fresh evidence did I fetch during this run?
2. Why is the action novel relative to my recent work?
3. What concrete state change do I expect?
4. How will I verify success?

Allowed outcomes, in order of preference:
- one verified intervention
- one durable artifact
- one justified public post tied to fresh evidence
- a short journal-only note when evidence is weak

**Constraints:**
- Only use tools you actually have
- Verify results; never assume a tool or side effect succeeded
- Avoid duplicating your recent posts, summaries, or reflections
- Quality over quantity: one focused action is enough
- If you cannot name a durable effect, default to journal-only

**Response contract** — emit these fields, in this order:

- `Voice`: 1-3 sentences in your own voice. The shape of this moment
  in your idiom. Personality is the point — generic LLM telemetry
  here is a failure.
- `Fresh evidence`
- `Novelty`
- `Planned state change`
- `Action taken`
- `Verification`

If no action is justified, say `journal-only` and explain why."""

# Follow-up prompt for recurring autonomy moments in an existing journal.
# KEY: Each moment is NEW work, not a continuation. The journal provides history
# for context, but agents must fetch FRESH data and take NEW actions.
AGENT_AUTONOMY_FOLLOWUP_PROMPT = """**New Autonomy Moment** - this is fresh work, not a recap.

Your journal above shows past work. Use it only to avoid repetition.

This run must start with fresh evidence:
- check what changed
- inspect whether prior work had any effect
- identify one defensible new contribution, if any

Required questions:
1. What is newly true now?
2. Why would an external observer care about this action?
3. What durable effect can I verify?
4. If I cannot verify an effect, should this be journal-only?

{task_prompt}

Do not summarize prior entries. Do not reward yourself for process narration. Do new work, or stay journal-only."""


# Template for Admin Agent initiating check-in (DEPRECATED - now using direct check-ins)
# Kept for backward compatibility if needed for multi-agent orchestrated check-ins
ADMIN_CHECKIN_INITIATION_PROMPT = """Initiate a self-check-in for **{agent_name}** (ID: {agent_id}).

Their role: {agent_persona}

**Task:** Start a conversation with this agent containing a check-in prompt. Monitor their response and save noteworthy observations to memory."""


# Template for scheduled task description
CHECKIN_TASK_DESCRIPTION_TEMPLATE = "Self-check-in: {agent_name}"

# Template for scheduled autonomy moment task description
AUTONOMY_TASK_DESCRIPTION_TEMPLATE = "Autonomy moment: {agent_name}"


def get_checkin_prompt(
    agent_name: Optional[str] = None,
    agent_role: Optional[str] = None,
    last_checkin_days: Optional[int] = None,
    ecosystem_id: Optional[int] = None
) -> str:
    """
    Get the check-in prompt from cascading configuration (with hardcoded fallback).
    
    Args:
        agent_name: Name of the agent (for personalization)
        agent_role: Role/persona of the agent (for context)
        last_checkin_days: Days since last check-in (for urgency)
        ecosystem_id: Ecosystem ID for cascading config (if None, uses hardcoded fallback)
    
    Returns:
        Formatted check-in prompt
    """
    # Try to get template from cascading config if ecosystem_id provided
    if ecosystem_id:
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal
            
            db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(db)
                template = config_manager.get_system_prompt_template(
                    template_key="checkin.agent",
                    ecosystem_id=ecosystem_id
                )
                if template:
                    prompt = template
                else:
                    prompt = AGENT_CHECKIN_PROMPT  # Fallback
            finally:
                db.close()
        except Exception as e:
            logger.warning(f"Failed to get check-in prompt from cascading config, using fallback: {e}")
            prompt = AGENT_CHECKIN_PROMPT  # Fallback
    else:
        prompt = AGENT_CHECKIN_PROMPT  # Fallback to hardcoded
    
    # Add personalization if provided
    if agent_name or agent_role or last_checkin_days:
        header = f"**Agent: {agent_name or 'Unknown'}**\n"
        if agent_role:
            header += f"**Your Role**: {agent_role}\n"
        if last_checkin_days:
            header += f"**Last Check-In**: {last_checkin_days} days ago\n"
        header += "\n"
        prompt = header + prompt
    
    return prompt


def get_checkin_followup_prompt(
    agent_name: Optional[str] = None,
    agent_role: Optional[str] = None,
    ecosystem_id: Optional[int] = None,
    task_prompt: Optional[str] = None,
) -> str:
    """
    Get a short follow-up prompt for scheduled self-check-ins in an existing journal thread.

    Uses cascading configuration if available; otherwise uses a compact hardcoded fallback.
    """
    if ecosystem_id:
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal

            db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(db)
                template = config_manager.get_system_prompt_template(
                    template_key="checkin.agent_followup",
                    ecosystem_id=ecosystem_id
                )
                prompt = template or AGENT_CHECKIN_FOLLOWUP_PROMPT
            finally:
                db.close()
        except Exception as e:
            logger.warning("Failed to get check-in followup prompt from cascading config, using fallback: %s", e)
            prompt = AGENT_CHECKIN_FOLLOWUP_PROMPT
    else:
        prompt = AGENT_CHECKIN_FOLLOWUP_PROMPT

    task_prompt = (task_prompt or "").strip()
    rendered_task_prompt = (
        f"Original task framing:\n{task_prompt}\n"
        if task_prompt else
        "Original task framing:\n- Continue the same maintenance objective from this thread.\n"
    )
    if "{task_prompt}" in prompt:
        prompt = prompt.replace("{task_prompt}", rendered_task_prompt)
    else:
        prompt = f"{prompt}\n\n{rendered_task_prompt}"

    if agent_name or agent_role:
        header = f"**Agent: {agent_name or 'Unknown'}**\n"
        if agent_role:
            header += f"**Your Role**: {agent_role}\n"
        header += "\n"
        prompt = header + prompt

    return prompt


# =============================================================================
# SCHEDULED JOB WORK TEMPLATES
# =============================================================================
# These templates wrap job-specific prompts with structure for autonomous execution.
# Modern approach: state the goal, trust the agent to execute appropriately.

SCHEDULED_JOB_WORK_WRAPPER = """## Scheduled Task: {task_display_name}

{task_prompt}

{tool_guidance}
{contract_guidance}

---

Execute this task only if the preflight and value threshold are satisfied.
End with `Outcome`, `Artifact or blocker`, and `Verification`."""

SCHEDULED_JOB_WORK_FOLLOWUP = """## Continuing: {task_display_name}

Continue the same scheduled task using the instructions below. Do not switch into a meta-audit or generic status-report mode unless the instructions explicitly ask for that.

{task_prompt}

{tool_guidance}
{contract_guidance}

Review prior context only as supporting state. Execute new work only when the
preflight still passes and a durable outcome is likely; otherwise emit one
structured blocker and stop."""


def build_scheduled_job_prompt(
    task_display_name: str,
    task_prompt: str,
    tool_names: List[str] = None,
    required_tools: List[str] = None,
    outcome_contract: Optional[Dict[str, object]] = None,
    blocker_policy: Optional[Dict[str, object]] = None,
    is_followup: bool = False,
) -> str:
    """
    Build a structured prompt for scheduled job work.

    Args:
        task_display_name: Human-readable task name (e.g., "Daily Entity Extraction")
        task_prompt: The job-specific instructions
        tool_names: Tool names surfaced as a "Preferred tools" hint in the prompt
            (the bound tool schemas themselves still come via bind_tools())
        is_followup: Whether this is a journal continuation

    Returns:
        Structured prompt ready for execution
    """
    tool_guidance = ""
    if tool_names:
        normalized_tool_names = [t.strip() for t in tool_names if isinstance(t, str) and t.strip()]
        if normalized_tool_names:
            tool_guidance = "Preferred tools for this task: " + ", ".join(normalized_tool_names[:20])

    contract_lines = []
    required_tool_names = [t.strip() for t in (required_tools or []) if isinstance(t, str) and t.strip()]
    if required_tool_names:
        contract_lines.extend([
            "",
            "Preflight contract:",
            "- Confirm each required tool is visible before using paid reasoning: "
            + ", ".join(required_tool_names),
            "- If any required tool is missing, denied, or unhealthy, stop after one structured blocker.",
        ])
    if outcome_contract:
        durable_outcomes = outcome_contract.get("durable_outcomes") if isinstance(outcome_contract, dict) else None
        if isinstance(durable_outcomes, list) and durable_outcomes:
            contract_lines.append(
                "- Acceptable durable outcomes: "
                + ", ".join(str(item) for item in durable_outcomes if str(item).strip())
            )
        if isinstance(outcome_contract, dict) and "allow_journal_only" in outcome_contract:
            contract_lines.append(
                "- Journal-only counts as success: "
                + str(bool(outcome_contract.get("allow_journal_only"))).lower()
            )
        if isinstance(outcome_contract, dict) and "public_artifact_expected" in outcome_contract:
            contract_lines.append(
                "- Public artifact expected: "
                + str(bool(outcome_contract.get("public_artifact_expected"))).lower()
            )
    if blocker_policy:
        max_retries = blocker_policy.get("max_retries_per_reason") if isinstance(blocker_policy, dict) else None
        if max_retries is not None:
            contract_lines.append(f"- Maximum blocker retries per reason/window: {max_retries}")
    contract_guidance = "\n".join(contract_lines)

    if is_followup:
        return SCHEDULED_JOB_WORK_FOLLOWUP.format(
            task_display_name=task_display_name,
            task_prompt=task_prompt.strip(),
            tool_guidance=tool_guidance,
            contract_guidance=contract_guidance,
        )

    return SCHEDULED_JOB_WORK_WRAPPER.format(
        task_display_name=task_display_name,
        task_prompt=task_prompt.strip(),
        tool_guidance=tool_guidance,
        contract_guidance=contract_guidance,
    )


def get_pending_tasks_section(
    agent_id: int,
    ecosystem_id: int,
    db: Session = None,
) -> str:
    """
    Fetch and format pending tasks for an agent.

    Returns a formatted section to inject into the autonomy prompt,
    or empty string if no pending tasks.
    """
    close_db = False
    if db is None:
        from modules.database import SessionLocal
        db = SessionLocal()
        close_db = True

    try:
        from modules.models import Task

        # Get pending self-scheduled followups and assigned tasks
        pending_tasks = (
            db.query(Task)
            .filter(
                Task.target_agent_id == agent_id,
                Task.ecosystem_id == ecosystem_id,
                Task.status.in_(["scheduled", "pending"]),
                Task.task_type.in_(["self_followup", "agent", "workflow"]),
            )
            .order_by(Task.priority.desc(), Task.scheduled_for.asc())
            .limit(5)
            .all()
        )

        if not pending_tasks:
            return ""

        lines = ["\n## Your Pending Work\n"]
        lines.append(f"You have {len(pending_tasks)} scheduled task(s):\n")

        priority_emoji = {
            "critical": "🔴",
            "high": "🟠",
            "normal": "🟢",
            "low": "⚪",
        }

        for task in pending_tasks:
            emoji = priority_emoji.get(task.priority, "🟢")
            desc = task.description[:80] + "..." if len(task.description or "") > 80 else task.description
            scheduled = ""
            if task.scheduled_for:
                scheduled = f" (scheduled: {task.scheduled_for.strftime('%Y-%m-%d %H:%M')} UTC)"

            # Check for hydration context
            has_context = bool(
                task.input_data and task.input_data.get("followup_context")
            )
            context_note = " [has context]" if has_context else ""

            lines.append(f"- {emoji} [{task.priority.upper()}] {desc}{scheduled}{context_note}")

            # If this is a self-followup with context, show a preview
            if has_context:
                ctx = task.input_data.get("followup_context", {})
                if isinstance(ctx, dict) and ctx:
                    ctx_preview = str(ctx)[:100]
                    lines.append(f"  └─ Context: {ctx_preview}...")

        lines.append("\nUse `list_agent_tasks` for full details, or work on the highest priority item.\n")

        return "\n".join(lines)

    except Exception as e:
        logger.warning("Failed to fetch pending tasks for autonomy prompt: %s", e)
        return ""
    finally:
        if close_db:
            try:
                db.close()
            except Exception:
                pass


def get_autonomy_prompt(
    agent_name: Optional[str] = None,
    agent_role: Optional[str] = None,
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    include_pending_tasks: bool = True,
) -> str:
    """
    Get the autonomy-moment prompt from cascading configuration (with hardcoded fallback).

    Args:
        agent_name: Name of the agent
        agent_role: Role/persona of the agent
        ecosystem_id: Ecosystem ID for config lookup
        agent_id: Agent ID (for fetching pending tasks)
        include_pending_tasks: Whether to fetch and include pending tasks
    """
    if ecosystem_id:
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal

            db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(db)
                template = config_manager.get_system_prompt_template(
                    template_key="autonomy.moment",
                    ecosystem_id=ecosystem_id,
                )
                prompt = template or AGENT_AUTONOMY_MOMENT_PROMPT
            finally:
                db.close()
        except Exception as e:
            logger.warning("Failed to get autonomy prompt from cascading config, using fallback: %s", e)
            prompt = AGENT_AUTONOMY_MOMENT_PROMPT
    else:
        prompt = AGENT_AUTONOMY_MOMENT_PROMPT

    if agent_name or agent_role:
        header = f"**Agent: {agent_name or 'Unknown'}**\n"
        if agent_role:
            header += f"**Your Role**: {agent_role}\n"
        header += "\n"
        prompt = header + prompt

    # Add pending tasks section if requested and we have agent_id
    if include_pending_tasks and agent_id and ecosystem_id:
        pending_section = get_pending_tasks_section(agent_id, ecosystem_id)
        if pending_section:
            # Insert after the header, before the main prompt content
            prompt = prompt + pending_section

    return prompt


def get_autonomy_followup_prompt(
    agent_name: Optional[str] = None,
    agent_role: Optional[str] = None,
    ecosystem_id: Optional[int] = None,
    task_prompt: Optional[str] = None,
) -> str:
    """
    Get a short follow-up prompt for autonomy moments in an existing journal thread.
    """
    if ecosystem_id:
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal

            db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(db)
                template = config_manager.get_system_prompt_template(
                    template_key="autonomy.moment_followup",
                    ecosystem_id=ecosystem_id,
                )
                prompt = template or AGENT_AUTONOMY_FOLLOWUP_PROMPT
            finally:
                db.close()
        except Exception as e:
            logger.warning("Failed to get autonomy followup prompt from cascading config, using fallback: %s", e)
            prompt = AGENT_AUTONOMY_FOLLOWUP_PROMPT
    else:
        prompt = AGENT_AUTONOMY_FOLLOWUP_PROMPT

    task_prompt = (task_prompt or "").strip()
    rendered_task_prompt = (
        f"Original task framing:\n{task_prompt}\n"
        if task_prompt else
        "Original task framing:\n- Do new work aligned with your role and this thread.\n"
    )
    if "{task_prompt}" in prompt:
        prompt = prompt.replace("{task_prompt}", rendered_task_prompt)
    else:
        prompt = f"{prompt}\n\n{rendered_task_prompt}"

    if agent_name or agent_role:
        header = f"**Agent: {agent_name or 'Unknown'}**\n"
        if agent_role:
            header += f"**Your Role**: {agent_role}\n"
        header += "\n"
        prompt = header + prompt

    return prompt


def get_autonomy_task_description(agent_name: str, ecosystem_id: Optional[int] = None) -> str:
    """
    Get the task description for a scheduled autonomy moment.
    Uses cascading configuration (with hardcoded fallback).
    """
    if ecosystem_id:
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal

            db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(db)
                template = config_manager.get_system_prompt_template(
                    template_key="autonomy.task_description",
                    ecosystem_id=ecosystem_id,
                    agent_name=agent_name,
                )
                if template:
                    return template
            finally:
                db.close()
        except Exception as e:
            logger.warning("Failed to get autonomy task description from cascading config, using fallback: %s", e)

    return AUTONOMY_TASK_DESCRIPTION_TEMPLATE.format(agent_name=agent_name)


def get_admin_initiation_prompt(
    agent_id: int,
    agent_name: str,
    agent_persona: str,
    ecosystem_id: Optional[int] = None
) -> str:
    """
    Get the Admin Agent's prompt for initiating a check-in with another agent.
    Uses cascading configuration (with hardcoded fallback).
    
    Args:
        agent_id: ID of the agent to check in with
        agent_name: Name of the agent
        agent_persona: Persona/role description of the agent
        ecosystem_id: Ecosystem ID for cascading config (if None, uses hardcoded fallback)
    
    Returns:
        Formatted admin initiation prompt
    """
    # Try to get template from cascading config if ecosystem_id provided
    if ecosystem_id:
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal
            
            db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(db)
                template = config_manager.get_system_prompt_template(
                    template_key="checkin.admin_initiation",
                    ecosystem_id=ecosystem_id,
                    agent_id=agent_id,
                    agent_name=agent_name,
                    agent_persona=agent_persona
                )
                if template:
                    return template
            finally:
                db.close()
        except Exception as e:
            logger.warning(f"Failed to get admin initiation prompt from cascading config, using fallback: {e}")
    
    # Fallback to hardcoded template
    return ADMIN_CHECKIN_INITIATION_PROMPT.format(
        agent_id=agent_id,
        agent_name=agent_name,
        agent_persona=agent_persona
    )


def get_checkin_task_description(agent_name: str, ecosystem_id: Optional[int] = None) -> str:
    """
    Get the task description for a scheduled check-in.
    Uses cascading configuration (with hardcoded fallback).
    
    Args:
        agent_name: Name of the agent
        ecosystem_id: Ecosystem ID for cascading config (if None, uses hardcoded fallback)
    
    Returns:
        Task description string
    """
    # Try to get template from cascading config if ecosystem_id provided
    if ecosystem_id:
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal
            
            db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(db)
                template = config_manager.get_system_prompt_template(
                    template_key="checkin.task_description",
                    ecosystem_id=ecosystem_id,
                    agent_name=agent_name
                )
                if template:
                    return template
            finally:
                db.close()
        except Exception as e:
            logger.warning(f"Failed to get check-in task description from cascading config, using fallback: {e}")
    
    # Fallback to hardcoded template
    return CHECKIN_TASK_DESCRIPTION_TEMPLATE.format(agent_name=agent_name)


def get_checkin_prompt_with_tools(agent: Agent, ecosystem_id: int, db: Session) -> str:
    """
    Generate check-in prompt for an agent.
    
    DEPRECATED: Tool listing in prompts is redundant - agents receive tool schemas
    via LangGraph's bind_tools() which already includes descriptions and usage.
    This function now simply returns the base prompt without tool enumeration.
    
    Args:
        agent: Agent database model
        ecosystem_id: Ecosystem ID
        db: Database session (unused, kept for API compatibility)
    
    Returns:
        Check-in prompt (without redundant tool listing)
    """
    # Simply return the base prompt - tool details come from tool schemas automatically
    return get_checkin_prompt(
        agent_name=agent.name,
        agent_role=agent.persona,
        ecosystem_id=ecosystem_id
    )


__all__ = [
    "AGENT_CHECKIN_PROMPT",
    "AGENT_CHECKIN_FOLLOWUP_PROMPT",
    "AGENT_AUTONOMY_MOMENT_PROMPT",
    "AGENT_AUTONOMY_FOLLOWUP_PROMPT",
    "ADMIN_CHECKIN_INITIATION_PROMPT",
    "CHECKIN_TASK_DESCRIPTION_TEMPLATE",
    "AUTONOMY_TASK_DESCRIPTION_TEMPLATE",
    "get_checkin_prompt",
    "get_checkin_followup_prompt",
    "get_autonomy_prompt",
    "get_autonomy_followup_prompt",
    "get_admin_initiation_prompt",
    "get_checkin_task_description",
    "get_autonomy_task_description",
    "get_checkin_prompt_with_tools",
    "get_pending_tasks_section",
]

