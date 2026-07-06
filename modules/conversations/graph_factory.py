"""
Graph Factory

Builds LangGraph instances dynamically based on conversation type.
Supports single-agent and multi-agent conversation patterns.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import Counter
from typing import List, Dict, Any, Optional, Literal, Set
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import create_react_agent, ToolNode
from langchain_core.messages import AIMessage, ToolMessage
from sqlalchemy.orm import Session

from modules.models import Agent, Conversation, User, UserEcosystemMembership
from modules.mcp.capability_inference import capability_matches
from modules.conversations.checkpointer import get_checkpointer
from modules.conversations.execution_hooks import (
    ContextContribution,
    ExecutionHookContext,
    HookStage,
    get_execution_hook_registry,
)
from modules.conversations.extended_state import LaborForgeAgentState, format_scratchpad, format_todos
from modules.conversations.scratchpad import update_scratchpad
from modules.conversations.todos import TODO_TOOLS, update_todos
from modules.providers.factory import get_llm_client
from modules.providers.fusion import maybe_attach_fusion_tool
from modules.providers.prompt_caching import should_use_anthropic_caching
from modules.conversations.response_schemas import AgentResponse
from modules.conversations.prompt_templates import build_structured_system_prompt, get_tool_categories_from_tool_list
from modules.conversations.prompt_budget import PromptBudgetManager
from modules.conversations.prompt_cache import get_prompt_cache
from modules.conversations.conversation_context import build_context_for_prompt
from modules.providers.continuation_metadata import apply_continuation_metadata
from modules.jobs.tool_reference_validation import get_tool_reference_candidates
from modules.conversations.interrupt_config import (
    get_approval_routing,
    tool_requires_approval,
)
from modules.conversations.conversation_types import (
    ConversationType,
    SINGLE_AGENT_TYPE_VALUES,
    MULTI_AGENT_TYPE_VALUES,
)
from modules.constants import ADMIN_ECOSYSTEM_ID

# Injected by the graph/semantic layer, not discoverable as MCP tools — do not warn as "missing".
GRAPH_INJECTED_TOOL_NAMES: frozenset = frozenset(
    {
        "consult_toolbox",
        "list_available_tools",
        "search_available_tools",
        "list_available_workflows",
    }
)

logger = logging.getLogger(__name__)
_EMITTED_REQUIRED_MCP_SURFACE_WARNINGS: set[tuple[str, str, str, str]] = set()


def _conversation_uses_explicit_tool_prompt(conversation: Optional[Conversation]) -> bool:
    """True when prompts name explicit tools — skip discovery injection and semantic filtering.

    Covers scheduled/autonomous task conversations and agent onboarding, where
    discovery meta-tools cause agents to wander instead of using named tools.
    """
    if not conversation:
        return False
    try:
        metadata = (
            conversation.conversation_metadata
            if isinstance(getattr(conversation, "conversation_metadata", None), dict)
            else {}
        )
        if metadata.get("purpose") == "agent_onboarding":
            return True

        conversation_type = str(getattr(conversation, "conversation_type", "") or "").strip().lower()
        if conversation_type == "agent_task":  # legacy underscore alias
            conversation_type = "agent-task"
        journal_type = str(metadata.get("journal_type") or "").strip().lower()
        return bool(
            metadata.get("scheduled_run")
            or metadata.get("scheduled_job_work")
            or metadata.get("task_type")
            in (
                "job_scheduled_work",
                "agent_check_in",
                "agent_autonomy_moment",
                "conversation_analysis",
                "summarization",
                "system_integrity_review",
                "social_activity",
                "maintenance",
            )
            or metadata.get("source")
            in (
                "workflow_agent_call_node",
                "agent_task_executor",
            )
            or (
                conversation_type in {"agent-task", "agent-agent"}
                and (
                    metadata.get("task_id")
                    or metadata.get("source") == "agent_task_executor"
                )
            )
            or (conversation_type == "journal" and journal_type.startswith("task_"))
        )
    except Exception:
        return False


# Prefix the social_room_seeder writes for forum-room subjects that
# haven't been anchored by their facilitator yet. Kept in sync with
# ``modules.conversations.social_room_seeder.FORUM_ROOM_PLACEHOLDER_SUBJECT``.
# Match is by prefix so the placeholder copy can evolve without
# breaking this gate.
_FORUM_ROOM_PLACEHOLDER_SUBJECT_PREFIX = "[awaiting facilitator anchor"


def build_facilitator_anchor_nudge(db: Session, *, agent_id: int) -> str:
    """Build the "anchor your rooms first" instruction block.

    Returns the string to inject into ``base_prompt`` for an agent
    that facilitates one or more forum rooms whose subject is still
    the seed-time placeholder. Returns empty string when nothing
    needs anchoring.

    Why this exists at the prompt-builder level rather than relying
    on agent memory:

      - At seed time the social_room_seeder writes an
        importance-0.9 "YOU ARE THE FACILITATOR OF ROOM X — call
        room_set_subject" memory for each facilitator.
      - But the prompt builder's memory retrieval is semantic-search
        keyed off the latest user message. Unrelated runs (which is
        most of them) don't pull the facilitator memory into the
        prompt.
      - Observed in the $10 OpenRouter reset: clubhaus and
        wormwood-fyffe each ran 7 times between credits flowing and
        credits running out; neither anchored their room.

    This helper bypasses semantic recall and runs a deterministic
    direct query: "does this agent facilitate any forum rooms whose
    subject is still the placeholder?" When yes, we inject a clear
    "anchor first, then resume normal work" block at the top of the
    system prompt — above memory context, where the agent will
    definitely see it.

    Best-effort: callers should wrap this in try/except. A failure
    here must never block the agent's normal execution.
    """
    from modules.models import RoomMembership, SocialRoom

    unanchored_rooms = (
        db.query(SocialRoom)
        .join(RoomMembership, RoomMembership.room_id == SocialRoom.id)
        .filter(
            RoomMembership.agent_id == agent_id,
            RoomMembership.role.ilike("%facilitator%"),
            SocialRoom.room_format == "forum",
            SocialRoom.terminated_at.is_(None),
            SocialRoom.subject.like(f"{_FORUM_ROOM_PLACEHOLDER_SUBJECT_PREFIX}%"),
        )
        .order_by(SocialRoom.id.asc())
        .all()
    )
    if not unanchored_rooms:
        return ""

    rows: List[str] = []
    for room in unanchored_rooms:
        first_line = (room.description or "").strip().split("\n", 1)[0][:200]
        rows.append(
            f"  - room_id={room.id} slug={room.slug!r} "
            f"display_name={room.display_name!r}\n"
            f"    description (first line): {first_line or '(none)'}"
        )

    return (
        "\n\n## YOU FACILITATE UNANCHORED FORUM ROOM(S)\n\n"
        "You are the designated facilitator of the forum room(s) listed "
        "below, but their subject is still the seed-time placeholder. "
        "Before doing anything else this run, call the MCP tool "
        "``room_set_subject`` ONCE PER ROOM and define:\n\n"
        "  - **subject** — what is this room for? what discussion belongs "
        "here, what doesn't?\n"
        "  - **target_artifact_description** — what concrete artifact "
        "should the room produce?\n"
        "  - **open_questions** — 3–5 starter questions that ground the "
        "discussion.\n\n"
        "Use your own judgement and your own domain — this room reflects "
        "YOUR perspective on what it should be. Don't pick a generic "
        "subject; pick the angle only you would.\n\n"
        "Unanchored rooms:\n"
        + "\n".join(rows)
        + "\n\nAfter anchoring, your normal work resumes.\n"
    )


def _render_single_contribution(contrib: "ContextContribution") -> str:
    """Format a single contribution as ``## Ambient context from {source}`` + body.

    Returns an empty string for contributions whose body is empty after stripping
    so callers can skip them uniformly. Used by both the cost-estimation path
    in ``_apply_ambient_budget`` and the final-render path in
    ``_format_ambient_contributions`` so the heading template lives in one
    place.
    """
    body = (contrib.content or "").strip()
    if not body:
        return ""
    return f"## Ambient context from {contrib.source}\n\n{body}"


def _format_ambient_contributions(contributions: List["ContextContribution"]) -> str:
    """Render ``ContextContribution`` blocks into attributed system-prompt text.

    Contributions arrive sorted by priority (descending) and are rendered
    with a heading per source so the LLM can tell which background agent
    surfaced each block.
    """
    blocks: List[str] = []
    for contrib in contributions:
        rendered = _render_single_contribution(contrib)
        if rendered:
            blocks.append(rendered)
    return "\n\n---\n\n".join(blocks)


def _apply_ambient_budget(
    contributions: List["ContextContribution"],
    *,
    cap_tokens: int,
    counter,
) -> tuple[List["ContextContribution"], int]:
    """Drop lowest-priority contributions until the rendered total fits ``cap_tokens``.

    Contributions must arrive sorted by priority descending. Returns
    ``(kept, dropped_count)``. Whole-contribution eviction only — no body
    truncation, so the LLM never sees a mid-paragraph cut. If the
    highest-priority contribution exceeds the cap on its own, it is kept
    anyway with a WARNING log: silently dropping the top-priority signal
    would be worse than going over by one block.

    ``cap_tokens`` is provided by the caller (read from cascading_config in
    practice) and ``counter`` is reused from the existing
    ``budget_manager.token_counter`` — no parallel counter is instantiated.
    """
    if cap_tokens <= 0:
        return [], len(contributions)
    kept: List["ContextContribution"] = []
    running = 0
    dropped = 0
    for contrib in contributions:
        rendered = _render_single_contribution(contrib)
        if not rendered:
            continue
        cost = counter.count_tokens(rendered)
        if not kept and cost > cap_tokens:
            logger.warning(
                "[AGENT_NODE] Single ambient contribution from %s (%d tokens) "
                "exceeds ambient cap (%d); kept anyway",
                contrib.source,
                cost,
                cap_tokens,
            )
            kept.append(contrib)
            running = cost
            continue
        if running + cost <= cap_tokens:
            kept.append(contrib)
            running += cost
        else:
            dropped += 1
    return kept, dropped


# ============================================================================
# CORE FALLBACK TOOLS
# ============================================================================
# When an agent has no job assignments and no explicit tools configured,
# instead of giving ALL tools (294+), we provide this minimal essential set.
# This prevents context bloat and wasted tokens while still giving basic capability.
#
# These tools are sufficient for:
# - Basic conversation (memory for context persistence)
# - Information lookup (web search, RAG)
# - Self-help (tool discovery if they need more capabilities)
#
# Agents needing more tools should be assigned jobs with explicit tool policies.
CORE_FALLBACK_TOOLS = [
    # Memory - essential for context persistence
    "save_agent_memory",
    "recall_agent_memory",
    "list_agent_memories",
    # Search - basic information access
    "web_search",
    "search_web",  # Alternative naming
    "rag_search_content",
    # Context - situational awareness
    "get_current_time",
    "get_current_date",
    # Notification - ability to escalate
    "notify_ecosystem_admin",
]

# Browser tools are significantly more resource-intensive than search/fetch.
# Keep these behind explicit escalation contexts unless a tenant opts in.
BROWSER_TOOL_NAMES = {
    "browse_url",
    "browser_click",
    "browser_execute_task",
    "browser_extract_data",
    "browser_fill",
    "browser_get_content",
    "browser_health",
    "browser_screenshot",
}

# Anonymous/public tool policy defaults: explicit allowlist + required classification.
# Tools not in this allowlist are blocked unless explicitly allowlisted in ecosystem policy.
ANONYMOUS_PUBLIC_DEFAULT_ALLOWLIST = {
    "list_available_tools",
    "web_search",
    "search_web",
    "rag_search_content",
    "get_current_time",
    "get_current_date",
}


def _tool_base_name(tool: Any) -> str:
    return (getattr(tool, "tool_name", None) or getattr(tool, "name", None) or "").strip()


def _tool_capabilities(tool: Any) -> set[str]:
    caps = getattr(tool, "capabilities", None)
    if isinstance(caps, list):
        return {str(c).strip() for c in caps if str(c).strip()}
    metadata = getattr(tool, "metadata", None)
    if isinstance(metadata, dict):
        meta_caps = metadata.get("capabilities")
        if isinstance(meta_caps, list):
            return {str(c).strip() for c in meta_caps if str(c).strip()}
    return set()


# A small set of foundational web/research primitives, kept for reference and
# for callers that want to reason about the "can't reach the internet" failure
# class. These are NOT the filter for re-injection anymore (see
# _reinject_pinned_tools) — they survive narrowing the same way any other
# explicitly-pinned tool does: by being in a job's tool_policy.always_include.
WEB_RESEARCH_TOOL_NAMES = frozenset({
    "web_search",
    "brave_search",
    "tavily_search",
    "fetch_page",
    "fetch_url",
    "wikipedia_search",
})


def _reinject_pinned_tools(
    selected_tools: List[Any],
    full_tools: List[Any],
    pinned_names: set,
) -> List[Any]:
    """Re-add explicitly-pinned tools that per-turn semantic selection dropped.

    Relevance selection narrows an agent's full tool set to a small "selected
    surface" (~14 tools) keyed off the agent's PERSONA, not the current task —
    so a tool the agent genuinely needs can be dropped even though it is
    granted. A tool a job pins via ``tool_policy.always_include`` (or an
    ecosystem via ``dynamic_tools.always_include``) is an explicit operator
    grant, not a relevance suggestion, and must survive narrowing.

    First observed with web/research tools (prod 2026-06-20: "Uncertain Eric"
    reported it "can't reach the internet" after every web tool was narrowed
    out despite holding the baseline-search job + a valid key). The identical
    failure drops content-authoring tools (e.g. ``publish_content``,
    ``author_document_workflow``) for an agent asked to write/publish, so this
    is generalized to honor ALL always_include pins, not just web primitives.

    Bounded: pins are a subset of the agent's already-capped tool list
    (DEFAULT_MAX_TOOLS_PER_AGENT), so re-injection cannot grow the surface
    beyond the operator-configured cap. Mirrors how operating-mode controls are
    injected after selection. Tolerates namespaced tool names
    (e.g. ``mcp__search__web_search``). Idempotent; only appends, never removes.
    """
    wanted = {str(n).strip() for n in (pinned_names or set()) if str(n).strip()}
    if not wanted:
        return selected_tools
    present = {getattr(t, "name", "") for t in selected_tools}
    reinjected = 0
    for tool in full_tools:
        name = getattr(tool, "name", "") or ""
        if name in present:
            continue
        tail = name.split("__")[-1] if "__" in name else name
        if name in wanted or tail in wanted or _tool_base_name(tool) in wanted:
            selected_tools.append(tool)
            present.add(name)
            reinjected += 1
    if reinjected:
        logger.debug(
            "[SEMANTIC_SELECTION] Re-injected %d explicitly-pinned tool(s) "
            "dropped by relevance selection",
            reinjected,
        )
    return selected_tools


def _bug_report_conversation_extra(conversation: Optional[Any]) -> Optional[Dict[str, Any]]:
    """Return conversation_context.extra when this is a bug-report intake chat."""
    if not conversation:
        return None
    meta = getattr(conversation, "conversation_metadata", None)
    if not isinstance(meta, dict):
        return None
    ctx = meta.get("conversation_context")
    if not isinstance(ctx, dict):
        return None
    extra = ctx.get("extra")
    if not isinstance(extra, dict):
        return None
    if extra.get("mode") == "bug_report":
        return extra
    return None


def _filter_bug_intake_create_issue_tool(
    tools: List[Any],
    conversation: Optional[Any],
    db: Session,
) -> List[Any]:
    """Remove create_issue from public bug intake when policy disallows it."""
    if not _bug_report_conversation_extra(conversation):
        return tools
    try:
        from modules.cascading_config import CascadingConfigManager
        from modules.constants import ADMIN_ECOSYSTEM_ID

        mgr = CascadingConfigManager(db)
        cfg, _, _ = mgr.get_bug_intake_config(ADMIN_ECOSYSTEM_ID)
        if cfg.get("allow_create_issue"):
            return tools
    except Exception as e:
        logger.debug("bug_intake create_issue policy check failed: %s", e)

    filtered: List[Any] = []
    for tool in tools:
        base_name = _tool_base_name(tool)
        tool_name = (getattr(tool, "name", None) or "").strip()
        if base_name == "create_issue" or tool_name == "create_issue":
            continue
        filtered.append(tool)
    return filtered


def _apply_public_anonymous_tool_policy(
    *,
    tools: List[Any],
    policy_mode: str,
    allow_list: List[str],
    deny_list: List[str],
) -> List[Any]:
    """Apply anonymous/public tool filtering with classification requirements."""
    allow_set = set(allow_list) | set(ANONYMOUS_PUBLIC_DEFAULT_ALLOWLIST)
    deny_set = set(deny_list)

    filtered: List[Any] = []
    for tool in tools:
        tool_name = (getattr(tool, "name", None) or "").strip()
        base_name = _tool_base_name(tool)
        capabilities = _tool_capabilities(tool)

        # Anonymous contexts must not expose unclassified tools.
        if not capabilities:
            continue

        if policy_mode == "denylist":
            if base_name in deny_set:
                continue
            filtered.append(tool)
            continue

        # Default + recommended mode is allowlist.
        if (tool_name and tool_name in allow_set) or (base_name and base_name in allow_set):
            filtered.append(tool)

    return filtered


def _resolve_job_stack_tool_policy(
    db: Session,
    agent: Agent,
    target_ecosystem_id: int,
    allowed_job_categories: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Resolve job stack tool policy for an agent.

    Jobs App Store - resolves job manifests to tool policy/MCP requirements.
    Priority: job policies are applied AFTER agent overrides so they can
    harden/shape the final tool surface.

    Args:
        db: Database session
        agent: The agent to resolve job stack for
        target_ecosystem_id: The ecosystem ID for tool resolution

    Returns:
        Dict with keys:
        - job_always_include: List of tool names to always include
        - job_always_exclude: List of tool names to always exclude
        - job_max_tools_candidates: List of max_tools limits from jobs
        - job_fallback_to_all_overrides: List of fallback_to_all overrides
        - required_mcp_surfaces_missing: List of required but missing MCP surfaces
    """
    from modules.models import (
        JobInstall,
        JobRelease,
        MCPServerInstance,
        MCPServerDefinition,
    )
    from modules.tools.effective_tool_policy import get_effective_job_assignments

    job_always_include: List[str] = []
    job_always_exclude: List[str] = []
    job_max_tools_candidates: List[int] = []
    job_fallback_to_all_overrides: List[bool] = []
    required_mcp_surfaces_missing: List[Dict[str, Any]] = []

    try:
        assignments = get_effective_job_assignments(db, agent)
        inherited_sources = sorted({
            assignment.assignee_type
            for assignment in assignments
            if assignment.agent_id != agent.id
        })
        if inherited_sources:
            logger.info(
                "Agent %s inherited %s job assignment source(s) for runtime tool policy: %s",
                agent.name,
                len(inherited_sources),
                ", ".join(inherited_sources),
            )

        for assignment in assignments:
            install = db.query(JobInstall).filter_by(id=assignment.job_install_id).first()
            if not install:
                continue
            release = db.query(JobRelease).filter_by(id=install.release_id).first()
            if not release:
                continue

            manifest = release.manifest_json or {}

            # Operating-mode job scoping: a strict mode may narrow which job
            # CATEGORIES contribute to the surface. Skip jobs outside the
            # allowlist (no-op when allowed_job_categories is None).
            if allowed_job_categories is not None:
                from modules.conversations.operating_mode_resolver import job_category_allowed

                _job_category = (
                    manifest.get("category") if isinstance(manifest, dict) else None
                ) or getattr(getattr(release, "template", None), "category", None)
                if not job_category_allowed(_job_category, allowed_job_categories):
                    logger.info(
                        "Operating mode scopes out job (category=%r) for agent %s",
                        _job_category,
                        getattr(agent, "name", "?"),
                    )
                    continue

            job_tool_policy = (manifest.get("tool_policy") or {}) if isinstance(manifest, dict) else {}
            job_mcp_requirements = (manifest.get("mcp_requirements") or {}) if isinstance(manifest, dict) else {}

            # Apply per-install and per-assignment overrides (lightweight, shallow merge)
            install_overrides = install.install_config_overrides or {}
            assignment_overrides = assignment.assignment_overrides or {}

            if isinstance(install_overrides, dict):
                job_tool_policy = {**job_tool_policy, **(install_overrides.get("tool_policy") or {})} if isinstance(install_overrides.get("tool_policy"), dict) else job_tool_policy
                job_mcp_requirements = {**job_mcp_requirements, **(install_overrides.get("mcp_requirements") or {})} if isinstance(install_overrides.get("mcp_requirements"), dict) else job_mcp_requirements
            if isinstance(assignment_overrides, dict):
                job_tool_policy = {**job_tool_policy, **(assignment_overrides.get("tool_policy") or {})} if isinstance(assignment_overrides.get("tool_policy"), dict) else job_tool_policy
                job_mcp_requirements = {**job_mcp_requirements, **(assignment_overrides.get("mcp_requirements") or {})} if isinstance(assignment_overrides.get("mcp_requirements"), dict) else job_mcp_requirements

            # Tool policy merge
            if isinstance(job_tool_policy, dict):
                inc = job_tool_policy.get("always_include") or []
                exc = job_tool_policy.get("always_exclude") or []
                if isinstance(inc, list):
                    job_always_include.extend([t for t in inc if isinstance(t, str)])
                if isinstance(exc, list):
                    job_always_exclude.extend([t for t in exc if isinstance(t, str)])

                # More restrictive merge rules for shared knobs
                if "fallback_to_all" in job_tool_policy:
                    job_fallback_to_all_overrides.append(bool(job_tool_policy.get("fallback_to_all")))
                if job_tool_policy.get("max_tools_per_agent") is not None:
                    try:
                        v = int(job_tool_policy.get("max_tools_per_agent"))
                        if v > 0:
                            job_max_tools_candidates.append(v)
                    except Exception:
                        pass

            # MCP requirements can include allowed/denied tools per surface; merge those into tool allow/deny
            if isinstance(job_mcp_requirements, dict):
                reqs = job_mcp_requirements.get("requirements") or []
                if isinstance(reqs, list):
                    for req in reqs:
                        if not isinstance(req, dict):
                            continue
                        allowed_tools = req.get("allowedTools") or []
                        denied_tools = req.get("deniedTools") or []
                        if isinstance(allowed_tools, list):
                            job_always_include.extend([t for t in allowed_tools if isinstance(t, str)])
                        if isinstance(denied_tools, list):
                            job_always_exclude.extend([t for t in denied_tools if isinstance(t, str)])

                        # Best-effort runtime warning for missing REQUIRED capability surfaces
                        if bool(req.get("required")):
                            selector_type = (req.get("selectorType") or "").strip()
                            definition_name = (req.get("definitionName") or "").strip()
                            scope = (req.get("scope") or "").strip()

                            if selector_type == "mcp_definition" and definition_name:
                                definition = (
                                    db.query(MCPServerDefinition)
                                    .filter(MCPServerDefinition.name == definition_name)
                                    .first()
                                )
                                if not definition:
                                    required_mcp_surfaces_missing.append({
                                        "selectorType": "mcp_definition",
                                        "definitionName": definition_name,
                                        "scope": scope or "ecosystem",
                                        "required": True,
                                    })
                                    warning_key = (
                                        str(agent.id),
                                        "missing_definition",
                                        definition_name,
                                        scope or "ecosystem",
                                    )
                                    if warning_key not in _EMITTED_REQUIRED_MCP_SURFACE_WARNINGS:
                                        _EMITTED_REQUIRED_MCP_SURFACE_WARNINGS.add(warning_key)
                                        logger.warning(
                                            "Agent %s job stack requires MCP surface '%s' (scope=%s) but the definition was not found",
                                            agent.name, definition_name, scope or "ecosystem",
                                        )
                                    continue

                                q = db.query(MCPServerInstance).join(
                                    MCPServerDefinition,
                                    MCPServerInstance.definition_id == MCPServerDefinition.id,
                                ).filter(
                                    MCPServerInstance.enabled == True,
                                    MCPServerDefinition.name == definition_name,
                                )
                                definition_scope = (definition.scope or "").strip().lower()
                                definition_metadata = definition.capability_metadata if isinstance(definition.capability_metadata, dict) else {}
                                definition_tenancy = (
                                    definition_metadata.get("tenancy")
                                    if isinstance(definition_metadata.get("tenancy"), dict)
                                    else {}
                                )
                                if bool(definition_tenancy.get("shared_runtime")):
                                    q = q.filter(MCPServerInstance.ecosystem_id.is_(None))
                                elif definition_scope == "platform":
                                    q = q.filter(MCPServerInstance.ecosystem_id.is_(None))
                                elif definition_scope == "ecosystem":
                                    if agent.is_platform_agent and agent.ecosystem_id != target_ecosystem_id:
                                        q = q.filter(
                                            (MCPServerInstance.ecosystem_id == target_ecosystem_id)
                                            | (MCPServerInstance.ecosystem_id == agent.ecosystem_id)
                                        )
                                    else:
                                        q = q.filter(MCPServerInstance.ecosystem_id == target_ecosystem_id)
                                elif scope == "ecosystem":
                                    if agent.is_platform_agent and agent.ecosystem_id != target_ecosystem_id:
                                        q = q.filter(
                                            (MCPServerInstance.ecosystem_id == target_ecosystem_id)
                                            | (MCPServerInstance.ecosystem_id == agent.ecosystem_id)
                                        )
                                    else:
                                        q = q.filter(MCPServerInstance.ecosystem_id == target_ecosystem_id)
                                elif scope == "any":
                                    if agent.is_platform_agent and agent.ecosystem_id != target_ecosystem_id:
                                        q = q.filter(
                                            (MCPServerInstance.ecosystem_id == target_ecosystem_id)
                                            | (MCPServerInstance.ecosystem_id == agent.ecosystem_id)
                                            | (MCPServerInstance.ecosystem_id.is_(None))
                                        )
                                    else:
                                        q = q.filter(
                                            (MCPServerInstance.ecosystem_id == target_ecosystem_id)
                                            | (MCPServerInstance.ecosystem_id.is_(None))
                                        )

                                exists = q.first()
                                if not exists:
                                    required_mcp_surfaces_missing.append({
                                        "selectorType": "mcp_definition",
                                        "definitionName": definition_name,
                                        "scope": scope or "ecosystem",
                                        "required": True,
                                    })
                                    warning_key = (
                                        str(agent.id),
                                        "missing_instance",
                                        definition_name,
                                        scope or "ecosystem",
                                    )
                                    if warning_key not in _EMITTED_REQUIRED_MCP_SURFACE_WARNINGS:
                                        _EMITTED_REQUIRED_MCP_SURFACE_WARNINGS.add(warning_key)
                                        logger.warning(
                                            "Agent %s job stack requires MCP surface '%s' (scope=%s) but no enabled instance was found",
                                            agent.name, definition_name, scope or "ecosystem",
                                        )

                            elif selector_type == "mcp_instance":
                                instance_id_raw = (
                                    req.get("instanceId") or req.get("instance_id") or
                                    req.get("mcp_instance_id") or req.get("mcpInstanceId")
                                )
                                try:
                                    instance_id = int(instance_id_raw) if instance_id_raw is not None else None
                                except Exception:
                                    instance_id = None

                                instance_name = None
                                if not instance_id:
                                    instance_name_raw = (
                                        req.get("instanceName") or req.get("instance_name") or
                                        req.get("mcpInstanceName")
                                    )
                                    if isinstance(instance_name_raw, str) and instance_name_raw.strip():
                                        instance_name = instance_name_raw.strip()

                                instance = None
                                if instance_id:
                                    instance = (
                                        db.query(MCPServerInstance)
                                        .filter(MCPServerInstance.id == instance_id)
                                        .filter(MCPServerInstance.enabled == True)
                                        .first()
                                    )
                                elif instance_name:
                                    instance = (
                                        db.query(MCPServerInstance)
                                        .filter(MCPServerInstance.instance_name == instance_name)
                                        .filter(MCPServerInstance.enabled == True)
                                        .first()
                                    )
                                    instance_id = instance.id if instance else None

                                if instance_id:
                                    if not instance:
                                        required_mcp_surfaces_missing.append({
                                            "selectorType": "mcp_instance",
                                            "instanceId": int(instance_id),
                                            "instanceName": instance_name or None,
                                            "scope": scope or "ecosystem",
                                            "required": True,
                                        })
                                        logger.warning(
                                            "Agent %s job stack requires MCP instance ID %s (scope=%s) but no enabled instance was found",
                                            agent.name, instance_id, scope or "ecosystem",
                                        )
                                    else:
                                        if scope == "platform" and instance.ecosystem_id is not None:
                                            logger.warning(
                                                "Agent %s job stack requires MCP instance ID %s as platform scope, but instance is ecosystem-scoped (ecosystem_id=%s)",
                                                agent.name, instance_id, instance.ecosystem_id,
                                            )
                                        elif scope == "ecosystem" and instance.ecosystem_id != target_ecosystem_id:
                                            logger.warning(
                                                "Agent %s job stack requires MCP instance ID %s for ecosystem scope, but instance is not in agent ecosystem (instance.ecosystem_id=%s, agent.ecosystem_id=%s)",
                                                agent.name, instance_id, instance.ecosystem_id, target_ecosystem_id,
                                            )
                                elif instance_name:
                                    required_mcp_surfaces_missing.append({
                                        "selectorType": "mcp_instance",
                                        "instanceName": instance_name,
                                        "scope": scope or "ecosystem",
                                        "required": True,
                                    })
                                    logger.warning(
                                        "Agent %s job stack requires MCP instance '%s' but no enabled instance was found",
                                        agent.name, instance_name,
                                    )

    except Exception as e:
        logger.warning(f"Failed to load job stack tool policy for agent {agent.name}: {e}")

    return {
        "job_always_include": job_always_include,
        "job_always_exclude": job_always_exclude,
        "job_max_tools_candidates": job_max_tools_candidates,
        "job_fallback_to_all_overrides": job_fallback_to_all_overrides,
        "required_mcp_surfaces_missing": required_mcp_surfaces_missing,
    }


def _should_apply_public_visitor_tool_policy(
    db: Session,
    conversation: Optional[Any],
) -> bool:
    """Apply public-chat tool hardening to anonymous and non-member visitors."""
    if not conversation:
        return False

    access_level = (getattr(conversation, "access_level", None) or "").strip().lower()
    if access_level != "public":
        return False

    created_by_user_id = getattr(conversation, "created_by_user_id", None)
    if created_by_user_id is None:
        return True

    user = db.query(User).filter(User.id == created_by_user_id).first()
    if not user:
        return True

    if user.is_superuser:
        return False

    ecosystem_id = getattr(conversation, "ecosystem_id", None)
    if not ecosystem_id:
        return True

    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == created_by_user_id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
    ).first()
    return membership is None


def create_safe_tool_node(
    tools: List[Any],
    agent_id: int = None,
    ecosystem_id: int = None,
    db: Optional[Session] = None,
):
    """
    Create a tool node wrapper that handles:
    1. Missing tool_call_ids (generates them if None)
    2. Tool call loop detection (warns when same tools called repeatedly)
    3. Diagnostic metadata injection for analysis

    Args:
        tools: List of tool objects to bind to the node
        agent_id: Agent ID for logging context
        ecosystem_id: Ecosystem ID for logging context
        db: Optional DB session for policy-aware action critic

    Returns:
        A callable that can be used as a graph node
    """
    # Create the underlying ToolNode
    tool_node = ToolNode(tools)

    # Track tool call patterns for loop detection (reset per conversation)
    recent_tool_calls: List[str] = []
    LOOP_DETECTION_WINDOW = 15  # Last N tool calls to check
    LOOP_THRESHOLD = 6  # If same tool called N+ times in window, it's a loop
    DISCOVERY_CIRCUIT_BREAKER_THRESHOLD = 3  # Stop discovery after this many calls
    GENERAL_TOOL_LOOP_BREAK_THRESHOLD = 3  # Stop ANY tool after this many repeats in the window

    # Discovery tools that tend to cause loops
    DISCOVERY_TOOLS = {"list_available_tools", "search_available_tools", "consult_toolbox", "list_available_workflows"}

    # Track discovery calls
    discovery_call_count = 0

    # Diagnostic counters (persisted across calls for this conversation)
    diagnostics = {
        "auto_generated_ids": 0,
        "loop_warnings": 0,
        "discovery_loop_errors": 0,
        "total_tool_calls": 0,
        "discovery_circuit_breaks": 0,
        "general_circuit_breaks": 0,
    }

    def _run_action_critic(
        *,
        tool_calls: List[Any],
    ) -> Optional[Dict[str, Any]]:
        """
        Reuse existing interrupt/risk policy as a pre-execution action critic.
        """
        if not db or not ecosystem_id:
            return None

        critic_findings: List[Dict[str, Any]] = []
        for tc in tool_calls:
            tc_name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", "unknown")
            tc_args = tc.get("args", {}) if isinstance(tc, dict) else getattr(tc, "args", {})
            tc_id = tc.get("id") if isinstance(tc, dict) else getattr(tc, "id", None)

            if not tc_name:
                continue

            needs_approval = tool_requires_approval(tc_name, ecosystem_id, db)
            if not needs_approval:
                continue

            routing = get_approval_routing(
                tool_name=tc_name,
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                db=db,
            )
            critic_findings.append(
                {
                    "tool_name": tc_name,
                    "tool_call_id": tc_id,
                    "tool_args": tc_args,
                    "approval_route": routing.get("route", "human"),
                    "approval_strategy": routing.get("strategy", "first_approval"),
                }
            )

        if not critic_findings:
            return None

        diagnostics["action_critic_blocks"] = diagnostics.get("action_critic_blocks", 0) + 1
        logger.info(
            "[ACTION_CRITIC] Blocking %d tool calls pending approval policy (agent=%s ecosystem=%s)",
            len(critic_findings),
            agent_id,
            ecosystem_id,
        )

        synthetic_messages: List[ToolMessage] = []
        for finding in critic_findings:
            try:
                matched_tool = next(
                    (
                        tool
                        for tool in tools
                        if getattr(tool, "name", None) == finding["tool_name"]
                        or getattr(tool, "tool_name", None) == finding["tool_name"]
                    ),
                    None,
                )
                server_id = getattr(matched_tool, "server_id", None)
                audit_context = getattr(matched_tool, "audit_context", {}) or {}
                if server_id and agent_id and ecosystem_id:
                    from modules.mcp.tool_execution import log_audited_mcp_tool_call

                    log_audited_mcp_tool_call(
                        agent_id=int(agent_id),
                        ecosystem_id=int(ecosystem_id),
                        server_id=int(server_id),
                        tool_name=str(getattr(matched_tool, "tool_name", None) or finding["tool_name"]),
                        arguments=finding.get("tool_args") or {},
                        result={"blocked": True, "approval": finding},
                        success=False,
                        error_message="Action critic blocked tool pending approval",
                        audit_context=audit_context,
                    )
            except Exception:
                logger.debug("Failed to write action critic tool audit row", exc_info=True)
            synthetic_messages.append(
                ToolMessage(
                    content=(
                        f"Action critic blocked tool '{finding['tool_name']}' pending approval "
                        f"(route={finding['approval_route']}, strategy={finding['approval_strategy']}). "
                        "Do not execute this tool until approval is granted."
                    ),
                    tool_call_id=finding["tool_call_id"] or f"critic_{uuid.uuid4().hex[:8]}",
                )
            )

        return {
            "messages": synthetic_messages,
            "_tool_diagnostics": {
                "action_critic_findings": critic_findings,
                "action_critic_blocked": True,
            },
        }

    async def safe_tool_node(state: Dict[str, Any]) -> Dict[str, Any]:
        """Wrapper that sanitizes tool calls before passing to ToolNode.

        Async so that coroutine-only StructuredTools (e.g. ``search_available_tools``,
        ``consult_toolbox``) can be executed via ``ToolNode.ainvoke``. The sync
        ``ToolNode.invoke`` path falls back to ``StructuredTool._run`` which raises
        ``NotImplementedError("StructuredTool does not support sync invocation.")``
        for tools wired with only ``coroutine=``.
        """
        nonlocal recent_tool_calls

        messages = state.get("messages", [])
        if not messages:
            # Nothing to execute. Never hand an empty / tool-call-less state to
            # ToolNode.ainvoke — current LangGraph raises "No message found in
            # input", which would crash the turn. No-op so the graph routes to
            # END cleanly instead.
            return {"messages": []}

        last_message = messages[-1]

        # Check if it's an AI message with tool calls
        if not isinstance(last_message, AIMessage):
            return {"messages": []}

        tool_calls = getattr(last_message, "tool_calls", None)
        if not tool_calls:
            return {"messages": []}

        # Action critic check before any tool execution.
        critic_result = _run_action_critic(tool_calls=tool_calls)
        if critic_result:
            return critic_result

        # Sanitize tool_call_ids - generate if missing
        sanitized_count = 0
        tool_names_this_turn = []
        for tc in tool_calls:
            # Handle both dict and object formats
            tc_id = tc.get("id") if isinstance(tc, dict) else getattr(tc, "id", None)
            tc_name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", "unknown")
            tool_names_this_turn.append(tc_name)

            if tc_id is None:
                # Generate a unique ID
                new_id = f"auto_{uuid.uuid4().hex[:12]}"
                if isinstance(tc, dict):
                    tc["id"] = new_id
                else:
                    tc.id = new_id
                sanitized_count += 1
                diagnostics["auto_generated_ids"] += 1
                logger.warning(
                    f"[SAFE_TOOL_NODE] Generated missing tool_call_id for tool '{tc_name}': {new_id} "
                    f"(agent={agent_id}, ecosystem={ecosystem_id})"
                )

            # Track for loop detection
            recent_tool_calls.append(tc_name)
            diagnostics["total_tool_calls"] += 1

        if sanitized_count > 0:
            logger.info(
                f"[SAFE_TOOL_NODE] Sanitized {sanitized_count} tool_call_ids in message "
                f"(agent={agent_id}, ecosystem={ecosystem_id}, total_auto_ids={diagnostics['auto_generated_ids']})"
            )

        # Tool call loop detection
        if len(recent_tool_calls) > LOOP_DETECTION_WINDOW:
            recent_tool_calls = recent_tool_calls[-LOOP_DETECTION_WINDOW:]

        tool_counts = Counter(recent_tool_calls)
        most_common = tool_counts.most_common(3)

        # Check for potential loops
        loop_detected = False
        for tool_name, count in most_common:
            if count >= LOOP_THRESHOLD:
                loop_detected = True
                # Detect specific problematic patterns
                if tool_name in DISCOVERY_TOOLS:
                    diagnostics["discovery_loop_errors"] += 1
                    logger.error(
                        f"[TOOL_LOOP_DETECTED] Agent appears stuck in tool search loop! "
                        f"Tool '{tool_name}' called {count} times in last {LOOP_DETECTION_WINDOW} calls "
                        f"(agent={agent_id}, ecosystem={ecosystem_id}, loop_errors={diagnostics['discovery_loop_errors']}). "
                        f"Recent tools: {recent_tool_calls[-10:]}"
                    )
                else:
                    diagnostics["loop_warnings"] += 1
                    logger.warning(
                        f"[TOOL_LOOP_WARNING] Tool '{tool_name}' called {count} times in last "
                        f"{LOOP_DETECTION_WINDOW} calls (agent={agent_id}, ecosystem={ecosystem_id})"
                    )

        # CIRCUIT BREAKER: Check if discovery tools are being called excessively
        # If so, return synthetic results to break the loop
        nonlocal discovery_call_count
        discovery_calls_this_turn = [t for t in tool_names_this_turn if t in DISCOVERY_TOOLS]

        if discovery_calls_this_turn:
            discovery_call_count += len(discovery_calls_this_turn)

            if discovery_call_count >= DISCOVERY_CIRCUIT_BREAKER_THRESHOLD:
                diagnostics["discovery_circuit_breaks"] += 1
                logger.warning(
                    f"[DISCOVERY_CIRCUIT_BREAKER] Agent called discovery tools {discovery_call_count} times. "
                    f"Breaking loop with synthetic response (agent={agent_id}, ecosystem={ecosystem_id})"
                )

                # Return synthetic tool messages for each discovery call
                synthetic_messages = []
                for tc in tool_calls:
                    tc_name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", "unknown")
                    tc_id = tc.get("id") if isinstance(tc, dict) else getattr(tc, "id", None)

                    if tc_name in DISCOVERY_TOOLS:
                        # Build list of available tool names from the tools we have
                        tool_names = [getattr(t, "name", str(t)) for t in tools[:20]]
                        synthetic_messages.append(ToolMessage(
                            content=f"Available tools (cached): {', '.join(tool_names)}. "
                                    "Note: Tool discovery has been called multiple times. "
                                    "Please proceed with using the tools rather than listing them again.",
                            tool_call_id=tc_id or f"synthetic_{uuid.uuid4().hex[:8]}"
                        ))
                    else:
                        # Non-discovery tools still get executed normally
                        pass

                # If we have synthetic messages, return them without calling the actual tools
                if synthetic_messages:
                    return {
                        "messages": synthetic_messages,
                        "_tool_diagnostics": {
                            **state.get("_tool_diagnostics", {}),
                            "discovery_circuit_breaker_triggered": True,
                            "discovery_call_count": discovery_call_count,
                        },
                    }

        # GENERAL CIRCUIT BREAKER: any non-discovery tool repeated past threshold
        # in the recent window gets interrupted too. Discovery tools have their
        # own dedicated breaker above (with a cached tool list); before this fix
        # every OTHER tool only got a log warning/error (TOOL_LOOP_WARNING /
        # TOOL_LOOP_DETECTED) with no actual interruption, so an agent that kept
        # re-calling e.g. a diagnostics/status tool without ever emitting a final
        # answer would run until max_iterations — which on a slow local model can
        # take many minutes and looks like a hang.
        #
        # Known limitation (shared with the discovery breaker above): if the same
        # AI turn mixes a looping tool call with a fresh, non-looping one, only the
        # looping call is short-circuited here — the fresh one is not separately
        # executed. In practice a stuck agent re-issues a single repeated call per
        # turn, so this covers the observed failure mode without the complexity of
        # partially re-invoking ToolNode for a subset of tool_calls.
        looping_tool_names = {
            tool_name
            for tool_name, count in tool_counts.items()
            if count >= GENERAL_TOOL_LOOP_BREAK_THRESHOLD and tool_name not in DISCOVERY_TOOLS
        }
        if looping_tool_names:
            general_synthetic_messages = []
            for tc in tool_calls:
                tc_name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", "unknown")
                tc_id = tc.get("id") if isinstance(tc, dict) else getattr(tc, "id", None)

                if tc_name in looping_tool_names:
                    diagnostics["general_circuit_breaks"] += 1
                    logger.warning(
                        f"[TOOL_LOOP_CIRCUIT_BREAKER] Tool '{tc_name}' called "
                        f"{tool_counts[tc_name]}x in last {LOOP_DETECTION_WINDOW} calls. "
                        f"Breaking loop with synthetic response (agent={agent_id}, ecosystem={ecosystem_id})"
                    )
                    general_synthetic_messages.append(ToolMessage(
                        content=(
                            f"Tool '{tc_name}' has already been called {tool_counts[tc_name]} times "
                            "recently. Stop calling this tool and answer the user with the "
                            "information you already have."
                        ),
                        tool_call_id=tc_id or f"loopbreak_{uuid.uuid4().hex[:8]}",
                    ))

            if general_synthetic_messages:
                return {
                    "messages": general_synthetic_messages,
                    "_tool_diagnostics": {
                        **state.get("_tool_diagnostics", {}),
                        "general_circuit_breaker_triggered": True,
                        "general_circuit_breaks_total": diagnostics["general_circuit_breaks"],
                        "looping_tools": sorted(looping_tool_names),
                    },
                }

        # Execute the actual tool node. Use ``ainvoke`` so coroutine-only
        # StructuredTools (``search_available_tools``, ``consult_toolbox``) don't
        # blow up with NotImplementedError on the sync path.
        result = await tool_node.ainvoke(state)

        # Inject diagnostic metadata into state for downstream capture
        # This helps the diagnostic analyzer identify issues even without logs
        if loop_detected or sanitized_count > 0:
            tool_diagnostics = state.get("_tool_diagnostics", {})
            tool_diagnostics.update({
                "auto_generated_ids_total": diagnostics["auto_generated_ids"],
                "loop_warnings_total": diagnostics["loop_warnings"],
                "discovery_loop_errors_total": diagnostics["discovery_loop_errors"],
                "total_tool_calls": diagnostics["total_tool_calls"],
                "recent_tools": recent_tool_calls[-10:],
                "this_turn_tools": tool_names_this_turn,
                "this_turn_sanitized": sanitized_count,
                "loop_detected_this_turn": loop_detected,
            })
            if diagnostics.get("action_critic_blocks", 0) > 0:
                tool_diagnostics["action_critic_blocks_total"] = diagnostics.get("action_critic_blocks", 0)
            # Note: LangGraph state updates are returned, not mutated in place
            if isinstance(result, dict):
                result["_tool_diagnostics"] = tool_diagnostics

        return result

    return safe_tool_node


def prepare_tools_for_provider(tools: List[Any], provider: str, model: str = None) -> List[Any]:
    """
    Prepare tools for a specific provider using capability-driven schema adaptation.

    Uses SchemaAdapterRegistry to determine schema requirements based on
    provider/model capabilities.

    Args:
        tools: List of LangChain tool objects
        provider: Provider name (e.g., "gemini", "openai", "anthropic", "openrouter")
        model: Model name (e.g., "gemini-2.5-flash", "google/gemini-2.5-flash-preview-09-2025")

    Returns:
        List of tools with provider-compatible schemas
    """
    if not tools:
        return tools

    from modules.conversations.schema_adapters import (
        SchemaAdapterRegistry,
        prepare_tools_for_provider_capability_driven
    )

    if SchemaAdapterRegistry.needs_schema_adaptation(provider, model or ""):
        logger.debug(
            "[GRAPH_FACTORY] Applying schema adaptation for %s/%s",
            provider, model
        )
        return prepare_tools_for_provider_capability_driven(tools, provider, model or "")

    return tools

def deduplicate_tools(tools: List[Any]) -> List[Any]:
    """
    Remove duplicate tools based on tool name.
    
    Args:
        tools: List of tool objects (LangChain tools or callables)
    
    Returns:
        List of unique tools (first occurrence kept)
    
    Example:
        >>> tools = [save_memory, recall_memory, save_memory]  # Duplicate save_memory
        >>> unique = deduplicate_tools(tools)
        >>> len(unique)  # 2
    """
    seen_names = set()
    unique_tools = []
    duplicates_found = []
    
    for tool in tools:
        # Get tool name (handles both LangChain Tool objects and decorated functions)
        if hasattr(tool, 'name'):
            tool_name = tool.name
        elif hasattr(tool, '__name__'):
            tool_name = tool.__name__
        else:
            tool_name = str(tool)
        
        if tool_name not in seen_names:
            unique_tools.append(tool)
            seen_names.add(tool_name)
        else:
            duplicates_found.append(tool_name)
    
    if duplicates_found:
        logger.info(
            f"Deduplication: {len(tools)} tools → {len(unique_tools)} unique "
            f"({len(duplicates_found)} duplicates removed: {', '.join(set(duplicates_found))})"
        )
    
    return unique_tools


def get_memory_aware_prompt_instructions(agent_name: str = None, concise: bool = True, ecosystem_id: int | None = None) -> str:
    """
    Get memory-aware instructions to add to agent prompts.
    
    Uses the canonical templates from prompt_templates.py which can be
    customized per ecosystem.
    
    Args:
        agent_name: Optional agent name for personalization
        concise: If True, return brief instructions (~80 tokens). If False, return full version (~400 tokens)
    
    Returns:
        Formatted string with memory instructions
    """
    from modules.conversations.prompt_templates import get_memory_instructions
    return get_memory_instructions(agent_name=agent_name, concise=concise, ecosystem_id=ecosystem_id)


class GraphFactory:
    """
    Factory for creating LangGraph instances for different conversation types.
    
    Supports:
    - user-agent: Simple single-agent conversation
    - supervised-group: Multi-agent with orchestrator coordination
    - network-group: Peer-to-peer multi-agent
    - agent-agent: Private agent-to-agent conversation
    - mixed-group: Users and agents collaborating
    """
    
    def __init__(self, db: Session, *, require_checkpointer: bool = True):
        self.db = db
        self.checkpointer = None
        if require_checkpointer:
            try:
                self.checkpointer = get_checkpointer()
            except Exception:
                # Fail fast: GraphFactory must not allow non-durable execution.
                # The executor is responsible for calling setup_checkpointer() before graph creation.
                raise
    
    def build_graph_for_agent(
        self,
        conversation: Conversation,
        agent: Optional[Agent] = None,
        enable_scratchpad: bool = True,
    ):
        """
        Build appropriate graph type for conversation, optionally with a specific agent.

        This allows routing to mentioned agents without changing the conversation's primary agent_id.

        Args:
            conversation: Conversation database model
            agent: Optional specific agent to use (overrides conversation.agent_id for this graph)
            enable_scratchpad: Enable scratchpad for multi-step reasoning (default: True)

        Returns:
            Compiled LangGraph instance with checkpointing
        """
        # If a specific agent is provided, temporarily override conversation.agent_id
        # This allows us to build a graph for a mentioned agent without modifying the conversation
        original_agent_id = conversation.agent_id
        if agent:
            conversation.agent_id = agent.id
            logger.info(
                f"MENTION ROUTING: Building graph with agent {agent.id} ({agent.name}) "
                f"instead of {original_agent_id}"
            )

        try:
            # Build the graph (will now use the overridden agent_id)
            graph = self.build_graph(conversation, enable_scratchpad)
            return graph
        finally:
            # Restore original agent_id (don't persist the override)
            conversation.agent_id = original_agent_id
    
    def build_graph(
        self,
        conversation: Conversation,
        enable_scratchpad: bool = True,
    ):
        """
        Build appropriate graph type for conversation.

        Routes to the correct graph builder based on conversation type:
        - Single-agent types (user-agent, agent_task, sms, journal):
          Uses unified graph with async streaming, per-message tool refinement,
          namespaced state, and integrated retry policy.
        - Multi-agent types (supervised-group, network-group, mixed-group):
          Uses workflow-based orchestration.
        - Agent-to-agent: Uses multi-agent graph pattern.

        Args:
            conversation: Conversation database model
            enable_scratchpad: Enable scratchpad for multi-step reasoning (default: True)

        Returns:
            Compiled LangGraph instance with checkpointing
        """
        conversation_type = conversation.conversation_type
        # 'agent_task' is a legacy underscore alias for the canonical
        # 'agent-task' type (system-initiated single-agent conversations);
        # normalize so validation + dispatch route it to the single-agent graph.
        if conversation_type == "agent_task":
            conversation_type = ConversationType.AGENT_TASK.value

        logger.info(
            f"Building graph for conversation {conversation.id}, "
            f"type: {conversation_type}, "
            f"thread_id: {conversation.langgraph_thread_id}, "
            f"scratchpad: {enable_scratchpad}"
        )

        # Validate conversation type - fail fast on invalid types
        ConversationType.validate(conversation_type)

        # Single-agent conversation types (unified graph):
        # user-agent, agent-task, sms, journal, workflow, deferred, social-room, a2a-task
        if conversation_type in SINGLE_AGENT_TYPE_VALUES:
            return self._build_unified_single_agent_graph(
                conversation,
                enable_scratchpad=enable_scratchpad,
            )
        # Multi-agent conversation types (orchestrated group):
        # supervised-group, network-group, mixed-group
        elif conversation_type in MULTI_AGENT_TYPE_VALUES:
            return self._build_multi_agent_graph(conversation)
        # Agent-to-agent direct communication
        elif conversation_type == ConversationType.AGENT_AGENT.value:
            return self._build_agent_to_agent_graph(conversation)
        else:
            raise ValueError(
                f"Unknown conversation type: {conversation_type}. "
                f"Valid types: {sorted(ConversationType.values())}"
            )
    
    def _build_unified_single_agent_graph(
        self,
        conversation: Conversation,
        *,
        enable_scratchpad: bool = True,
        enable_structured_output: Optional[bool] = None,
    ):
        """
        Unified single-agent graph with ALL capabilities.

        This is the canonical single-agent graph builder that combines:
        - Budget management (from Path 1)
        - Modality support (from Path 1)
        - Structured output (from Path 1)
        - Scratchpad/todos (from Path 2)
        - Interaction context (from Path 2)
        - Iteration tracking (from Path 2)
        - Alert injection (new)
        - Audience/safety context (new)

        PROMPT ASSEMBLY ORDER (12 sections):
        1.  Modality Context     (PROTECTED)
        2.  System Alerts        (PROTECTED)
        3.  System Prompt
        4.  Ecosystem Prompt
        5.  Audience & Safety    (PROTECTED)
        6.  Interaction Context  (PROTECTED)
        7.  Agent Instructions
        8.  Conversation Context
        9.  Memory Context
        10. Scratchpad & Todos
        11. Tool Descriptions
        12. Structured Output

        Args:
            conversation: Conversation database model
            enable_scratchpad: Enable scratchpad for multi-step reasoning (default: True)
            enable_structured_output: Enable structured output schema (auto-detect if None)

        Returns:
            Compiled LangGraph instance with checkpointing
        """
        from modules.conversations.memory_store import get_memory_store
        from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder
        from langchain_core.messages import SystemMessage

        # === SECTION 1: AGENT & LLM SETUP ===
        agent = self.db.query(Agent).filter(Agent.id == conversation.agent_id).first()
        if not agent:
            raise ValueError(f"Agent {conversation.agent_id} not found")

        logger.info(
            f"Building UNIFIED single-agent graph for: {agent.name} "
            f"(scratchpad={enable_scratchpad})"
        )

        # Per-invocation model tier override (e.g. a job steering this run to a
        # cheaper background tier). Resolved + policy-gated once here, then used
        # for BOTH the LLM and provider-specific tool preparation so they agree.
        req_provider = None
        req_model = None
        tier = None
        if conversation is not None and conversation.conversation_metadata:
            tier = conversation.conversation_metadata.get("model_tier")
        if tier:
            from modules.providers.unified_model_resolver import get_unified_resolver
            override = get_unified_resolver().resolve_tier_override(
                agent.ecosystem_id, agent.id, tier
            )
            if override:
                req_provider, req_model = override

        # Get LLM instance
        llm = self._get_agent_llm(
            agent, requested_provider=req_provider, requested_model=req_model
        )

        # Get agent tools (includes MCP tools automatically)
        base_tools = self._get_agent_tools(agent, conversation)
        deduped_tools = deduplicate_tools(base_tools)

        # Prepare tools for provider (handles Gemini schema requirements).
        # An active tier override takes precedence over the agent's columns.
        resolved_provider = req_provider or agent.provider
        resolved_model = req_model or agent.model
        if not resolved_provider or not resolved_model:
            from modules.providers.unified_model_resolver import get_unified_resolver
            resolver = get_unified_resolver()
            if not resolved_provider:
                resolved_provider = resolver.get_provider_for_capability(
                    ecosystem_id=agent.ecosystem_id,
                    agent_id=agent.id,
                    capability="text_generation"
                )
            if not resolved_model:
                resolved_model = resolver.get_model_for_capability(
                    ecosystem_id=agent.ecosystem_id,
                    agent_id=agent.id,
                    capability="text_generation"
                )

        all_tools = prepare_tools_for_provider(deduped_tools, resolved_provider, resolved_model)

        # Surface-fit: drop frontend-bridge tools (ui_control) when this
        # conversation's surface can't provide the bridge (public discover chat,
        # CLI, API). Those tools return a _ui_command envelope the agent mistakes
        # for data and then hallucinates success. The graph is cached per
        # (conversation_id, agent_id), so the surface is stable here — filtering
        # once at build is correct, and the runtime set + semantic narrow + any
        # search all inherit it. Fail-open.
        try:
            from modules.mcp.tool_surface_policy import filter_tools_for_surface

            _conv_ctx = None
            if conversation is not None:
                _conv_meta = getattr(conversation, "conversation_metadata", None)
                if isinstance(_conv_meta, dict):
                    _conv_ctx = _conv_meta.get("conversation_context")
            all_tools, _dropped_bridge = filter_tools_for_surface(all_tools, _conv_ctx)
            if _dropped_bridge:
                logger.info(
                    "[SURFACE_FIT] Excluded %d frontend-bridge tool(s) for %s on a bridgeless surface: %s",
                    len(_dropped_bridge), getattr(agent, "name", "?"), _dropped_bridge,
                )
        except Exception:
            logger.debug("[SURFACE_FIT] surface filter skipped", exc_info=True)

        # Auto-detect structured output if not specified.
        # Uses `_should_use_structured_output` so response_format='json' and
        # response_format='auto' + settings.use_structured_output=True both
        # opt in. `getattr(agent, 'use_structured_output', False)` was the
        # old path but the Agent model never had that column — only
        # `response_format` — so the fallback was effectively always False.
        if enable_structured_output is None:
            enable_structured_output = self._should_use_structured_output(agent)

        # Native structured output: if the agent wants structured output AND
        # the (provider, model) pair supports native JSON / JSON-schema
        # enforcement at the API layer, we can strip the ~60-line prose
        # schema from the prompt and pass `response_format` on the LLM call
        # instead. Falls back to prose when native mode is not available.
        from modules.providers.structured_output import supports_native_json_mode
        from modules.conversations.response_schemas import get_agent_response_schema

        use_native_structured = bool(
            enable_structured_output
            and supports_native_json_mode(resolved_provider, resolved_model)
        )
        native_response_schema = (
            get_agent_response_schema(agent.slug) if use_native_structured else None
        )
        if use_native_structured:
            logger.info(
                f"[AGENT_NODE] Native structured output active for {agent.name}: "
                f"provider={resolved_provider}, model={resolved_model}, "
                f"schema={native_response_schema.__name__ if native_response_schema else 'AgentResponse'}"
            )

        # === SECTION 2: BUDGET MANAGER & PROMPT BUILDER ===
        budget_manager = PromptBudgetManager(
            provider=resolved_provider,
            model=resolved_model,
            ecosystem_id=agent.ecosystem_id,
            tool_count=len(all_tools)
        )

        prompt_cache = get_prompt_cache()
        toolset_hash = prompt_cache.compute_toolset_hash(all_tools)

        prompt_builder = UnifiedPromptBuilder(
            db=self.db,
            agent=agent,
            conversation=conversation,
            budget_manager=budget_manager,
        )

        # Get memory store for semantic search
        memory_store = get_memory_store(self.db, ecosystem_id=agent.ecosystem_id)

        # Get memory window from cascading config (top-level setting, not a
        # registered group). `resolve_setting` is the shared accessor.
        from modules.runtime_tuning import resolve_setting

        resolved_memory_window = resolve_setting(
            "memory_window", agent.ecosystem_id, self.db, default=20
        ) or 20

        # Get semantic tool selector if available (stored during _get_agent_tools)
        semantic_selector = getattr(agent, '_semantic_tool_selector', None)

        # Local-mode flag, resolved once per graph build (not per turn — avoids a
        # DB hit on the hot path). On a small host-local Ollama window every turn
        # must fit, so in local mode we (a) refine the tool surface even for
        # scheduled/ambient runs (cloud keeps the interactive-only behaviour) and
        # (b) recompute the prompt budget from the REFINED count rather than the
        # full grant — admin is granted ~830 tools but sends ~10, and counting the
        # grant floors the budget and truncates the prompt. No effect on cloud:
        # big context windows absorb the full-grant overhead, so this is gated off.
        try:
            from modules.local_models_overlay import is_local_mode_active
            _local_mode = bool(is_local_mode_active(self.db))
        except Exception:
            _local_mode = False

        # Create retry policy for resilient LLM execution. Values come from
        # cascading_config (`provider_retry` group) so operators can tune
        # without code changes; falls back to documented defaults below.
        from modules.providers.retry import ProviderRetryPolicy, AllProvidersFailedError
        from modules.runtime_tuning import resolve_runtime_config

        _pr_cfg = resolve_runtime_config(
            "provider_retry",
            agent.ecosystem_id,
            self.db,
            {"max_retries": 3, "base_delay_seconds": 1.0, "max_delay_seconds": 30.0, "exponential_base": 2.0},
        )

        def _as_positive_number(value, *, allow_zero: bool = False) -> Optional[float]:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            return float(value) if (allow_zero and value >= 0) or value > 0 else None

        retry_policy = ProviderRetryPolicy(
            max_retries=int(_as_positive_number(_pr_cfg.get("max_retries"), allow_zero=True) or 3),
            base_delay_s=_as_positive_number(_pr_cfg.get("base_delay_seconds")) or 1.0,
            max_delay_s=_as_positive_number(_pr_cfg.get("max_delay_seconds")) or 30.0,
            exponential_base=(
                float(_pr_cfg["exponential_base"])
                if isinstance(_pr_cfg.get("exponential_base"), (int, float))
                and not isinstance(_pr_cfg.get("exponential_base"), bool)
                and _pr_cfg["exponential_base"] > 1.0
                else 2.0
            ),
        )

        # Import metrics collector for observability
        from modules.telemetry.agent_metrics import ExecutionTimer

        # Resolve ambient-context budget cap from cascading_config once per
        # graph build (not per LLM call). Setting key:
        #     ambient_context_budget_tokens
        # When unset or non-positive, no eviction is applied — contributions
        # land as-is and rely on their own self-bounding. There is no shipped
        # default: callers must opt in to a cap based on what they observe.
        ambient_budget_cap: Optional[int] = None
        try:
            from modules.cascading_config import CascadingConfigManager

            _cfg_mgr = CascadingConfigManager(self.db)
            _raw_cap = _cfg_mgr.get_setting(
                agent.ecosystem_id, "ambient_context_budget_tokens", None
            )
            if isinstance(_raw_cap, int) and _raw_cap > 0:
                ambient_budget_cap = _raw_cap
        except Exception as _cap_exc:
            logger.debug(
                "[GRAPH_FACTORY] Could not resolve ambient_context_budget_tokens: %s",
                _cap_exc,
            )

        # === SECTION 3: GRAPH NODES ===
        async def agent_node(state: LaborForgeAgentState) -> Dict[str, Any]:
            """
            Main agent node with unified prompt assembly (async for streaming).

            Uses UnifiedPromptBuilder for canonical prompt ordering.
            Async execution enables token-by-token streaming via astream_events.
            Per-message tool refinement ensures optimal tool selection for each turn.
            Integrated retry policy with exponential backoff for resilience.
            Includes timing metrics for observability.
            """
            # Initialize timing metrics
            prompt_build_ms = 0.0
            tool_refinement_ms = 0.0
            llm_latency_ms = 0.0
            semantic_refinement_used = False
            tools_refined_count = None

            # Get user message for memory search and tool ranking
            user_message = ""
            messages = state.get("messages", [])
            if messages:
                last_msg = messages[-1]
                if hasattr(last_msg, "content"):
                    user_message = last_msg.content if isinstance(last_msg.content, str) else str(last_msg.content)

            # Per-message tool refinement using semantic similarity
            # This dynamically selects the most relevant tools for the current message
            #
            # IMPORTANT: Skip refinement for scheduled/system tasks - they need full tool access
            # The job prompts are designed with specific tools in mind.
            active_tools = all_tools
            # Default cap from cascading_config (`prompt_runtime.semantic_tool_max_default`);
            # the semantic selector's own budget wins when configured.
            from modules.runtime_tuning import resolve_path

            _semantic_default_max_raw = resolve_path(
                "prompt_runtime", "semantic_tool_max_default", agent.ecosystem_id, self.db, 40
            )
            _semantic_default_max = (
                int(_semantic_default_max_raw)
                if isinstance(_semantic_default_max_raw, int)
                and not isinstance(_semantic_default_max_raw, bool)
                and _semantic_default_max_raw > 0
                else 40
            )
            tool_budget_max = getattr(semantic_selector, 'budget', None)
            tool_budget_max = getattr(tool_budget_max, 'max_tools', _semantic_default_max) if tool_budget_max else _semantic_default_max

            # Check if this is a scheduled task (should not refine)
            is_scheduled_context = False
            try:
                if conversation and isinstance(getattr(conversation, 'conversation_metadata', None), dict):
                    metadata = conversation.conversation_metadata
                    is_scheduled_context = bool(
                        metadata.get("scheduled_run") or
                        metadata.get("scheduled_job_work") or
                        metadata.get("task_type") in (
                            "job_scheduled_work",
                            "summarization",
                            "system_integrity_review",
                            "social_activity",
                            "maintenance",
                        )
                    )
            except Exception:
                pass

            # Only apply per-message refinement for interactive conversations with many tools.
            # Skip for scheduled tasks (they need specific tools) and small tool sets —
            # EXCEPT in local mode, where the small Ollama window can't hold a full grant,
            # so scheduled/ambient turns must refine too (the job/system message is the
            # selection query). Cloud behaviour is unchanged.
            if (semantic_selector and user_message and
                len(all_tools) > tool_budget_max and
                (not is_scheduled_context or _local_mode)):
                try:
                    # Enrich the similarity query with agent persona, tags, and
                    # conversation context so selection differentiates agents by
                    # who they are and where they're working — not just the
                    # current message text. Heterogeneous behaviour emerges from
                    # signal, so feed the selector real signal.
                    query_parts = [user_message]
                    try:
                        agent_tags = getattr(agent, "tags", None) or []
                        if agent_tags:
                            query_parts.append("tags: " + ", ".join(str(t) for t in agent_tags[:12]))
                        persona_hint = (getattr(agent, "public_description", None) or
                                        getattr(agent, "persona", None) or "")
                        if persona_hint:
                            query_parts.append("persona: " + persona_hint[:200])
                        if conversation is not None:
                            title = getattr(conversation, "title", None)
                            if title:
                                query_parts.append("room: " + str(title)[:100])
                            meta = getattr(conversation, "conversation_metadata", None)
                            if isinstance(meta, dict):
                                topic = meta.get("topic") or meta.get("theme")
                                if topic:
                                    query_parts.append("topic: " + str(topic)[:100])
                    except Exception:
                        pass
                    enriched_query = "\n".join(query_parts)[:1200]

                    with ExecutionTimer("tool_refinement") as timer:
                        active_tools = await semantic_selector.refine_for_message(
                            message=enriched_query,
                            current_tools=all_tools,
                            max_tools=tool_budget_max,
                        )
                    tool_refinement_ms = timer.elapsed_ms
                    semantic_refinement_used = True
                    tools_refined_count = len(active_tools)
                    logger.debug(
                        f"[AGENT_NODE] Refined tools for message: {len(all_tools)} -> {len(active_tools)} "
                        f"in {tool_refinement_ms:.1f}ms"
                    )
                except Exception as e:
                    logger.warning(f"[AGENT_NODE] Tool refinement failed: {e}. Using all tools.")
                    active_tools = all_tools

            # Local mode: the budget manager was built from the FULL granted tool
            # count (graph-build time); realign it to the tools actually bound this
            # turn so a small Ollama window isn't floored to 4096 and truncated.
            # Cloud is unaffected — its large window already absorbs the full grant.
            if _local_mode and budget_manager is not None:
                budget_manager.recompute_for_tool_count(len(active_tools))

            # Build prompt using unified builder with active (possibly refined) tools.
            #
            # Prose-vs-native structured output:
            # `use_native_structured` means we ALSO bind a provider-native
            # `response_format` kwarg on the LLM call below. When that's
            # active, we suppress the prose JSON-schema section here —
            # the schema is enforced at the API layer. If native binding
            # isn't available (Ollama, Anthropic direct, etc.), the prose
            # stays so the agent still knows the expected shape.
            include_prose_schema = enable_structured_output and not use_native_structured
            # Offload the synchronous prompt build to a worker thread.
            # `build` runs a fully synchronous chain with no awaitable seam:
            # memory/RAG retrieval -> the per-turn query embedding
            # (EmbeddingService.embed -> blocking litellm `embedding`, 3-7s of
            # network latency) -> prompt assembly. Calling it inline blocked
            # the (single-worker, in dev) asyncio event loop for that whole
            # duration, so a few concurrent chat streams serialized every
            # other request on the loop (measured: an unrelated ~50ms endpoint
            # stalled to ~31s while three streams ran). `asyncio.to_thread`
            # snapshots the current contextvars — including the
            # cost-attribution `call_context` set by callers below — into the
            # worker thread, so attribution is preserved. The per-turn session
            # is accessed single-threaded: the coroutine awaits here, so
            # nothing else touches `self.db` while the build runs.
            with ExecutionTimer("prompt_build") as timer:
                full_prompt = await asyncio.to_thread(
                    prompt_builder.build,
                    state,
                    include_scratchpad=enable_scratchpad,
                    include_structured_output=include_prose_schema,
                    user_message=user_message,
                    tools=active_tools,
                )
            prompt_build_ms = timer.elapsed_ms

            # Capture prompt metrics for analytics persistence
            prompt_metrics = None
            try:
                budgeted = prompt_builder._budgeted_sections or {}
                contract_metrics = prompt_builder.get_prompt_contract_metrics() or {}

                # Legacy full-prompt-equality cache: kept for backwards
                # compatibility but no longer a meaningful signal — any change
                # in the turn-dynamic tail (scratchpad, memory_context,
                # user message) invalidates on every turn.
                cached_prompt = prompt_cache.get(
                    ecosystem_id=agent.ecosystem_id,
                    agent_id=agent.id,
                    toolset_hash=toolset_hash,
                )
                cache_hit = bool(cached_prompt and cached_prompt == full_prompt)
                if not cache_hit:
                    prompt_cache.set(
                        ecosystem_id=agent.ecosystem_id,
                        agent_id=agent.id,
                        toolset_hash=toolset_hash,
                        prompt=full_prompt,
                    )

                # Stable-prefix observation — tracks only the cache window the
                # Anthropic prompt cache actually keys on. Stable hash is
                # computed from the 13 stable-prefix sections in PromptContract,
                # so turn-dynamic changes don't invalidate it.
                stable_hash = contract_metrics.get("stable_hash") or ""
                stable_prefix_hit = prompt_cache.observe_stable_prefix(
                    ecosystem_id=agent.ecosystem_id,
                    agent_id=agent.id,
                    toolset_hash=toolset_hash,
                    stable_hash=stable_hash,
                )

                prompt_metrics = {
                    "budget_used_pct": budgeted.get("budget_used_pct"),
                    "total_tokens": budgeted.get("total_tokens"),
                    "total_budget": budgeted.get("total_budget"),
                    "truncated_sections": budgeted.get("truncated_sections", []),
                    "section_token_counts": budgeted.get("section_token_counts", {}),
                    "prompt_build_ms": round(prompt_build_ms, 1),
                    "tool_refinement_ms": round(tool_refinement_ms, 1) if tool_refinement_ms else None,
                    "semantic_refinement_used": semantic_refinement_used,
                    "tools_refined_count": tools_refined_count,
                    "tools_total": len(all_tools),
                    "tools_active": len(active_tools),
                    "prompt_contract": contract_metrics,
                    "prompt_cache": {
                        "toolset_hash": toolset_hash,
                        "hit": cache_hit,
                        # Legacy full-prompt hit is usually False; the meaningful
                        # signal is `stable_prefix_hit`.
                        "stable_prefix_hit": stable_prefix_hit,
                        "stable_hash": stable_hash,
                    },
                }
            except Exception as e:
                logger.debug(f"[AGENT_NODE] Could not capture prompt metrics: {e}")

            # Trim history to memory window
            history_messages = messages or []
            if len(history_messages) > resolved_memory_window:
                history_messages = history_messages[-resolved_memory_window:]

            # Build messages with system prompt
            # Apply LLM-level prompt caching for providers that support it
            # (Anthropic, Gemini, OpenRouter with Claude/Gemini models)
            if should_use_anthropic_caching(resolved_provider, resolved_model):
                # Use content blocks with cache_control for Anthropic-style caching
                # This marks the system prompt for caching, reducing costs on
                # subsequent turns by ~90% for the cached portion
                system_content = [
                    {
                        "type": "text",
                        "text": full_prompt,
                        "cache_control": {"type": "ephemeral"},
                    }
                ]
                llm_messages = [SystemMessage(content=system_content)] + history_messages
                logger.debug(
                    f"[PROMPT_CACHING] Enabled for provider={resolved_provider}, "
                    f"model={resolved_model}, prompt_length={len(full_prompt)}"
                )
            else:
                # Standard string content for providers without explicit caching
                llm_messages = [SystemMessage(content=full_prompt)] + history_messages

            # Calculate context tokens for analytics (2026-02 enhanced tracking)
            # This helps identify conversations with ballooning context costs
            if prompt_metrics:
                try:
                    def _quick_token_estimate(text: str) -> int:
                        """Rough estimate: ~4 chars per token (GPT-style tokenization)."""
                        return max(1, len(text) // 4) if text else 0

                    def _message_tokens(msg) -> int:
                        """Estimate tokens for a message."""
                        content = getattr(msg, 'content', '')
                        if isinstance(content, str):
                            return _quick_token_estimate(content)
                        elif isinstance(content, list):
                            # Content blocks (e.g., Anthropic cache format)
                            return sum(
                                _quick_token_estimate(block.get('text', ''))
                                for block in content if isinstance(block, dict)
                            )
                        return 0

                    history_tokens = sum(_message_tokens(m) for m in history_messages)
                    system_tokens = prompt_metrics.get("total_tokens", 0) or _quick_token_estimate(full_prompt)
                    context_tokens = system_tokens + history_tokens

                    prompt_metrics["history_tokens"] = history_tokens
                    prompt_metrics["context_tokens"] = context_tokens
                    prompt_metrics["history_message_count"] = len(history_messages)
                except Exception as e:
                    logger.debug(f"[AGENT_NODE] Could not estimate context tokens: {e}")

            # Collect ambient context contributions for THIS specific LLM call.
            # Hooks at BEFORE_LLM_CALL may surface curator artifacts, supervisor
            # directives, or other background-agent messages. Re-collected per
            # call so the agent sees fresh context after each tool round, not
            # only at turn boundaries.
            ambient_contributions: List[ContextContribution] = []
            try:
                hook_registry = get_execution_hook_registry()
                if hook_registry is not None:
                    hook_ctx = ExecutionHookContext(
                        stage=HookStage.BEFORE_LLM_CALL,
                        ecosystem_id=getattr(conversation, "ecosystem_id", None) if conversation else None,
                        conversation_id=getattr(conversation, "id", None) if conversation else None,
                        agent_id=getattr(agent, "id", None) if agent else None,
                        payload={
                            "iteration_count": state.get("iteration_count", 0),
                            "active_tool_count": len(active_tools),
                        },
                    )
                    ambient_contributions = await hook_registry.collect_contributions(hook_ctx)
            except Exception as hook_exc:
                logger.debug(
                    f"[AGENT_NODE] BEFORE_LLM_CALL contribution collection failed: {hook_exc}"
                )

            if ambient_contributions:
                # Higher priority renders first; ties keep registration order.
                ambient_contributions.sort(key=lambda c: c.priority, reverse=True)

                # Apply ambient budget if an operator has set
                # ``ambient_context_budget_tokens`` in cascading_config; no
                # default cap is shipped, so unset = no eviction. Reuses
                # ``budget_manager.token_counter`` — no parallel counter.
                if ambient_budget_cap is not None and budget_manager is not None:
                    ambient_contributions, ambient_dropped = _apply_ambient_budget(
                        ambient_contributions,
                        cap_tokens=ambient_budget_cap,
                        counter=budget_manager.token_counter,
                    )
                    if ambient_dropped:
                        logger.info(
                            "[AGENT_NODE] Ambient context budget dropped %d contribution(s) "
                            "(cap=%d tokens, from cascading_config)",
                            ambient_dropped,
                            ambient_budget_cap,
                        )

                ambient_text = _format_ambient_contributions(ambient_contributions)
                if ambient_text:
                    first_msg = llm_messages[0]
                    first_content = getattr(first_msg, "content", None)
                    if isinstance(first_content, list):
                        # Anthropic cache-aware path: append a non-cached
                        # content block so the stable prefix keeps its cache
                        # hit while ambient context varies per call.
                        new_content = list(first_content) + [
                            {"type": "text", "text": ambient_text}
                        ]
                        llm_messages = [SystemMessage(content=new_content)] + llm_messages[1:]
                    else:
                        # Standard string path: insert a second SystemMessage
                        # after the main system prompt. Most providers fold
                        # consecutive system messages; the split preserves
                        # cacheability of the main prompt where the provider
                        # supports it.
                        llm_messages = (
                            llm_messages[:1]
                            + [SystemMessage(content=ambient_text)]
                            + llm_messages[1:]
                        )
                    logger.debug(
                        "[AGENT_NODE] Injected %d ambient contribution(s): %s",
                        len(ambient_contributions),
                        ", ".join(c.source for c in ambient_contributions),
                    )

            # Define LLM call function for retry policy
            async def llm_call():
                from modules.conversations.content_extraction import (
                    normalize_lc_messages_for_litellm,
                )

                # ollama_chat/litellm cannot serialize list-shaped history blocks
                # (reasoning-mode prior turns); normalize before every invoke.
                invoke_messages = (
                    normalize_lc_messages_for_litellm(llm_messages)
                    if resolved_provider == "ollama"
                    else llm_messages
                )

                if active_tools:
                    # Extract tool calling options from conversation rules:
                    #
                    # tool_choice - Controls whether model MUST call tools:
                    #   - "auto" (default): Model decides whether to call tools
                    #   - "required": Model MUST call at least one tool
                    #   - "none": Model won't call any tools
                    #   - {"type": "function", "function": {"name": "X"}}: Force specific tool
                    #
                    # parallel_tool_calls - Controls concurrent tool execution:
                    #   - true (default): Model can call multiple tools in parallel
                    #   - false: Model calls tools sequentially (prevents conflicts)
                    #
                    # Use parallel_tool_calls=false for tools that modify shared state
                    # (e.g., create_summary, update_document) to prevent race conditions.
                    bind_kwargs = {}
                    # Effort ("brain ladder"): big/galaxy ask the model to think
                    # harder this turn via reasoning_effort (the ollama overlay + the
                    # provider then enable thinking). Opt-in + fail-safe — mid/smooth
                    # add nothing, so default turns stay byte-identical. Keeps the
                    # agent's configured model; we only add thinking (design §3.3).
                    try:
                        from modules.conversations.effort import (
                            reasoning_effort_param,
                            resolve_effort,
                        )

                        _re = reasoning_effort_param(resolve_effort(state.get("effort")))
                        if _re:
                            bind_kwargs["reasoning_effort"] = _re
                    except Exception:
                        pass
                    try:
                        if conversation and hasattr(conversation, 'conversation_rules'):
                            rules = conversation.conversation_rules or {}
                            if isinstance(rules, dict):
                                # tool_choice enforcement
                                tool_choice = rules.get("tool_choice")
                                if tool_choice:
                                    bind_kwargs["tool_choice"] = tool_choice
                                    logger.debug(
                                        f"[AGENT_NODE] Using tool_choice={tool_choice} from conversation_rules"
                                    )

                                # parallel_tool_calls control
                                parallel_tool_calls = rules.get("parallel_tool_calls")
                                if parallel_tool_calls is not None:
                                    bind_kwargs["parallel_tool_calls"] = parallel_tool_calls
                                    logger.debug(
                                        f"[AGENT_NODE] Using parallel_tool_calls={parallel_tool_calls} from conversation_rules"
                                    )
                    except Exception as e:
                        logger.debug(f"[AGENT_NODE] Could not extract tool options: {e}")

                    # Defense in depth: For scheduled tasks, explicitly set tool_choice to encourage
                    # function calling. This is a secondary safeguard - the primary fix is ensuring
                    # tools are properly surfaced (not filtered by semantic selection).
                    # Some preview models may still prefer ReAct-style output; this hints at function calling.
                    if "tool_choice" not in bind_kwargs:
                        try:
                            is_scheduled = False
                            if conversation and isinstance(getattr(conversation, 'conversation_metadata', None), dict):
                                metadata = conversation.conversation_metadata
                                is_scheduled = bool(
                                    metadata.get("scheduled_run") or
                                    metadata.get("scheduled_job_work") or
                                    metadata.get("task_type") in (
                                        "job_scheduled_work",
                                        "summarization",
                                        "system_integrity_review",
                                        "social_activity",
                                        "maintenance",
                                    )
                                )
                            if is_scheduled:
                                bind_kwargs["tool_choice"] = "auto"
                                logger.debug(
                                    "[AGENT_NODE] Scheduled task - setting tool_choice=auto as secondary safeguard"
                                )
                        except Exception as e:
                            logger.debug(f"[AGENT_NODE] Could not detect scheduled task: {e}")

                    # Native structured output: bind response_format alongside
                    # tools. OpenAI-compat providers accept both in the same
                    # request — model returns either a tool call or a
                    # schema-enforced JSON response.
                    if use_native_structured and native_response_schema is not None:
                        from modules.providers.structured_output import resolve_native_response_format
                        response_format = resolve_native_response_format(
                            resolved_provider,
                            resolved_model,
                            native_response_schema,
                        )
                        if response_format is not None:
                            if response_format.get("_kind") == "gemini_generation_config":
                                # Gemini's generation_config is passed via a
                                # different kwarg. LangChain's
                                # ChatGoogleGenerativeAI accepts generation_config
                                # on invoke kwargs.
                                cfg = {k: v for k, v in response_format.items() if k != "_kind"}
                                bind_kwargs["generation_config"] = cfg
                            else:
                                bind_kwargs["response_format"] = response_format
                            logger.debug(
                                f"[AGENT_NODE] Bound native response_format for "
                                f"{resolved_provider}/{resolved_model}"
                            )

                    llm_with_tools = llm.bind_tools(active_tools, **bind_kwargs)
                    # OpenRouter Fusion (Phase 2): for granted agents, expose
                    # multi-model deliberation as a server tool alongside the
                    # agent's normal tools — the model decides per turn when to
                    # use it. OpenRouter-only, fail-safe; see modules/providers/fusion.py.
                    llm_with_tools = maybe_attach_fusion_tool(
                        llm_with_tools, provider=resolved_provider, agent=agent
                    )
                    return await llm_with_tools.ainvoke(invoke_messages)

                # No tools — still honour native structured output when requested.
                if use_native_structured and native_response_schema is not None:
                    from modules.providers.structured_output import resolve_native_response_format
                    response_format = resolve_native_response_format(
                        resolved_provider,
                        resolved_model,
                        native_response_schema,
                    )
                    if response_format is not None and response_format.get("_kind") != "gemini_generation_config":
                        bound_llm = llm.bind(response_format=response_format)
                        bound_llm = maybe_attach_fusion_tool(
                            bound_llm, provider=resolved_provider, agent=agent
                        )
                        return await bound_llm.ainvoke(invoke_messages)
                # Toolless turn: a granted OpenRouter agent still gets Fusion.
                return await maybe_attach_fusion_tool(
                    llm, provider=resolved_provider, agent=agent
                ).ainvoke(invoke_messages)

            async def llm_call_with_budget_clamp_retry():
                """Wrap llm_call so an OpenRouter-style "can only afford N
                tokens" budget error gets a single-shot retry with the LLM
                rebound to a clamped max_tokens.

                The retry_policy's classifier treats budget errors as
                non-clamped retries — it just keeps invoking the same
                closure with the same 4096-token request, which fails
                identically. Catching here, parsing the hint, and rebinding
                the LangChain model with smaller max_tokens lets the call
                actually succeed when the provider has real headroom left
                but less than the requested ceiling.

                Single-shot — if the clamped retry also fails, re-raise the
                ORIGINAL exception so the circuit-breaker / retry-policy
                see the initiating error, not the follow-on.
                """
                # Need to mutate the closure's `llm` so the inner `llm_call`
                # uses the clamped version. `nonlocal` MUST come first.
                nonlocal llm
                from modules.providers.credit_exhaustion_signals import (
                    compute_budget_clamp,
                )
                try:
                    return await llm_call()
                except Exception as call_err:
                    # Try to discover the LangChain model's current max_tokens
                    # — different chat classes expose it under different names.
                    current_max = getattr(llm, "max_tokens", None) or getattr(
                        llm, "max_output_tokens", None
                    )
                    clamped = compute_budget_clamp(
                        str(call_err), current_max_tokens=current_max
                    )
                    if clamped is None:
                        raise
                    logger.info(
                        "[BUDGET_CLAMP_RETRY] agent=%s provider=%s model=%s "
                        "requested_max_tokens=%s rebinding to max_tokens=%s",
                        agent.id, resolved_provider, resolved_model,
                        current_max, clamped,
                    )
                    # Patch the closure's `llm` to a clamped version for the
                    # single retry. `llm.bind(max_tokens=...)` returns a new
                    # Runnable but doesn't change the .max_tokens attribute
                    # — many LangChain models honour `max_tokens` only via
                    # the constructor or via per-call kwargs. The .bind()
                    # wrapper carries the value through to invoke kwargs,
                    # which is what the inner `llm_call` ultimately uses.
                    original_llm = llm
                    try:
                        llm = llm.bind(max_tokens=clamped)
                        return await llm_call()
                    except Exception as clamp_err:
                        logger.info(
                            "[BUDGET_CLAMP_RETRY] clamped retry also failed: %s",
                            str(clamp_err)[:200],
                        )
                        # Re-raise the ORIGINAL error so observability and
                        # the circuit-breaker see the initiating budget
                        # failure, not the secondary one.
                        raise call_err from clamp_err
                    finally:
                        llm = original_llm

            # Execute LLM call with retry policy for resilience
            try:
                with ExecutionTimer("llm_call") as timer:
                    result = await retry_policy.execute_async(
                        func=llm_call_with_budget_clamp_retry,
                        provider=resolved_provider,
                        model=resolved_model,
                        ecosystem_id=agent.ecosystem_id,
                    )
                llm_latency_ms = timer.elapsed_ms
                response = apply_continuation_metadata(result.result)

                # Log timing and retry metrics
                retry_count = len(result.attempts) - 1 if result.attempts else 0
                if retry_count > 0:
                    logger.info(
                        f"[AGENT_NODE] LLM call succeeded after {retry_count} retries "
                        f"(provider={resolved_provider}, model={resolved_model}, "
                        f"llm_ms={llm_latency_ms:.1f})"
                    )
                else:
                    logger.debug(
                        f"[AGENT_NODE] LLM call completed: "
                        f"prompt_build_ms={prompt_build_ms:.1f}, "
                        f"llm_ms={llm_latency_ms:.1f}, "
                        f"tools={len(active_tools)}, "
                        f"semantic_refinement={semantic_refinement_used}"
                    )
            except AllProvidersFailedError as e:
                # Log detailed failure info for each attempt to aid diagnosis
                attempt_details = []
                for i, attempt in enumerate(e.attempts):
                    attempt_details.append(
                        f"  [{i+1}] provider={attempt.provider}, model={attempt.model}, "
                        f"error_type={attempt.error_type}, latency={attempt.latency_ms:.0f}ms, "
                        f"msg={attempt.error_message[:200] if attempt.error_message else 'none'}"
                    )
                attempts_str = "\n".join(attempt_details) if attempt_details else "  No attempt details"
                logger.error(
                    f"[AGENT_NODE] All retry attempts failed for agent={agent.id} "
                    f"ecosystem={agent.ecosystem_id} provider={resolved_provider} model={resolved_model}:\n"
                    f"  Total attempts: {len(e.attempts)}\n"
                    f"  Last error: {e.last_error}\n"
                    f"  Attempt details:\n{attempts_str}"
                )
                raise

            # Increment iteration count
            iteration_count = state.get("iteration_count", 0) + 1

            return {
                "messages": [response],
                "iteration_count": iteration_count,
                "prompt_metrics": prompt_metrics,
            }

        def should_continue(state: LaborForgeAgentState) -> Literal["tools", END]:
            """Determine next step based on agent's response."""
            messages = state.get("messages", [])
            if not messages:
                return END

            last_message = messages[-1]

            # Check iteration limit
            max_iterations = state.get("max_iterations", 10)
            if state.get("iteration_count", 0) >= max_iterations:
                logger.warning(f"Reached max iterations ({max_iterations})")
                return END

            # Check if agent wants to use tools
            if hasattr(last_message, "tool_calls") and last_message.tool_calls:
                return "tools"

            return END

        # === SECTION 4: BUILD GRAPH ===
        builder = StateGraph(LaborForgeAgentState)

        # Add nodes
        builder.add_node("agent", agent_node)
        # Use safe tool node wrapper for:
        # 1. Auto-generating missing tool_call_ids (prevents validation errors)
        # 2. Detecting tool call loops (prevents wasted tokens)
        safe_tools = create_safe_tool_node(
            all_tools,
            agent_id=agent.id,
            ecosystem_id=agent.ecosystem_id,
            db=self.db,
        )
        builder.add_node("tools", safe_tools)

        if enable_scratchpad:
            builder.add_node("update_todos", update_todos)
            builder.add_node("update_scratchpad", update_scratchpad)

        # Add edges
        builder.add_edge(START, "agent")
        builder.add_conditional_edges(
            "agent",
            should_continue,
            {
                "tools": "tools",
                END: END,
            }
        )

        if enable_scratchpad:
            builder.add_edge("tools", "update_todos")
            builder.add_edge("update_todos", "update_scratchpad")
            builder.add_edge("update_scratchpad", "agent")
        else:
            builder.add_edge("tools", "agent")

        # Compile graph with checkpointing
        graph = builder.compile(checkpointer=self.checkpointer)

        logger.info(
            f"UNIFIED single-agent graph built successfully: "
            f"{len(all_tools)} tools, {len(builder.nodes)} nodes, "
            f"scratchpad={enable_scratchpad}, structured_output={enable_structured_output}"
        )

        return graph

    def _build_multi_agent_graph(self, conversation: Conversation):
        """
        Build multi-agent graph using workflow-based orchestration.
        
        Dynamically selects workflow based on conversation type:
        - supervised-group → supervised-agent-team
        - network-group → agent-network-conversation
        - mixed-group → mixed-human-agent-collaboration
        - agent-agent → supervised-agent-team (fallback)
        """
        from modules.models import LangGraphWorkflow
        from modules.workflows.compiler import WorkflowCompiler, CompilationError
        from modules.conversations.workflow_factory import CONVERSATION_TYPE_TO_WORKFLOW
        
        # Get workflow slug for this conversation type
        workflow_slug = CONVERSATION_TYPE_TO_WORKFLOW.get(
            conversation.conversation_type,
            "supervised-agent-team"  # Fallback for unknown types
        )
        
        logger.info(
            f"Building workflow-based group conversation graph "
            f"for conversation {conversation.id} (type: {conversation.conversation_type}, "
            f"workflow: {workflow_slug})"
        )
        
        try:
            # Get the workflow for this conversation type
            workflow = self.db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.slug == workflow_slug,
                LangGraphWorkflow.is_system == True,
                LangGraphWorkflow.is_active == True
            ).first()
            
            if not workflow:
                raise ValueError(
                    f"Workflow '{workflow_slug}' not found for conversation type '{conversation.conversation_type}'. "
                    f"Ensure system workflows are seeded from imports/system/workflows.yaml"
                )
            
            # Compile the workflow using the ReactFlow definition.
            # NOTE: WorkflowExecutor is the runtime execution engine (async, DB-backed) and is not used for compilation.
            compiler = WorkflowCompiler(workflow.reactflow_definition or {}, user_role="admin")
            graph = compiler.compile()
            
            # Apply checkpointer
            if self.checkpointer:
                graph.checkpointer = self.checkpointer
            
            logger.info(
                f"Workflow-based multi-agent graph built successfully "
                f"(ecosystem {conversation.ecosystem_id}, workflow: {workflow.name})"
            )
            
            return graph
            
        except (ValueError, CompilationError) as e:
            # Workflow not found or configuration issue
            logger.error(f"Error building multi-agent graph: {e}")
            raise
        except Exception as e:
            # Unexpected error - log and re-raise
            logger.error(f"Unexpected error building multi-agent graph: {e}", exc_info=True)
            raise
    
    def _build_agent_to_agent_graph(self, conversation: Conversation):
        """
        Build private agent-to-agent conversation graph.

        For direct A2A invocations (invoke_agent), uses the unified single-agent
        graph to execute on the TARGET agent's prompt/persona. This ensures the
        target agent responds as itself, not through workflow orchestration.

        The multi-agent workflow pattern is better for group conversations where
        coordination is needed. For 1:1 A2A communication, direct execution is
        more appropriate - the invoking agent already handles context.
        """
        # Use single-agent graph for direct A2A communication
        # This ensures the target agent responds with its own persona
        return self._build_unified_single_agent_graph(
            conversation,
            enable_scratchpad=True,
        )
    
    def _get_agent_llm(
        self,
        agent: Agent,
        requested_provider: Optional[str] = None,
        requested_model: Optional[str] = None,
    ):
        """
        Get LangChain LLM instance for agent.

        Uses existing provider factory to create LLM client,
        then converts to LangChain model.

        If agent.provider or agent.model is None, resolves from ecosystem defaults
        using the fallback chain. Logs the resolution source for observability.

        ``requested_provider`` / ``requested_model`` carry a per-invocation
        override (e.g. a job's model tier) that has ALREADY passed the agent's
        model_override_policy gate (see
        ``UnifiedModelResolver.resolve_tier_override``). When both are set they
        win over the agent's own provider/model columns.
        """
        try:
            # Get ecosystem settings for provider configuration
            from modules.cascading_config import CascadingConfigManager
            from modules.providers.unified_model_resolver import (
                get_unified_resolver,
                ModelResolutionScope,
                CandidateSource,
            )

            config_manager = CascadingConfigManager(self.db)
            cfg = config_manager.get_all_settings_for_ecosystem(agent.ecosystem_id)
            resolver = get_unified_resolver()
            from modules.providers.factory import is_text_generation_provider

            # Track resolution source for fallback logging
            resolution_source = None
            resolved_provider = agent.provider
            resolved_model = agent.model

            # Stored agent rows can be polluted with video/voice/search provider
            # keys (e.g. heygen) after mis-routed failover. Route around them
            # at read time; the heal_misconfigured_agent_providers beat task
            # nulls these out persistently on the next tick.
            if resolved_provider and not is_text_generation_provider(resolved_provider):
                logger.warning(
                    "Agent %s (id=%s) has non-LLM provider %r stored as LLM provider; "
                    "resolving text_generation from cascade instead",
                    agent.name,
                    agent.id,
                    resolved_provider,
                )
                resolved_provider = None
                resolved_model = None

            # Per-invocation override (job model tier / caller recommendation).
            # Already policy-gated in resolve_tier_override, so we trust it here.
            # Wins over the agent's own provider/model columns and short-circuits
            # the normal cascade below.
            if requested_provider and requested_model:
                resolved_provider = requested_provider
                resolved_model = requested_model
                resolution_source = CandidateSource.REQUEST
                logger.info(
                    "Agent %s using per-invocation model override: provider=%s, model=%s",
                    agent.name, resolved_provider, resolved_model,
                )

            # Health-gate the explicit-config fast path. Normally an agent with
            # an explicit provider/model uses it directly. But if that provider's
            # circuit is open (e.g. openrouter out of credits) we must NOT pin
            # the agent to a route that can only fail — fall through to the
            # health-filtered cascade below, which resolves a healthy coordinated
            # {provider, model} (typically the ecosystem's local text_generation
            # default) so the agent keeps replying on the healthy provider.
            # A REQUEST override is a deliberate per-call routing decision and is
            # trusted as-is; only the AGENT explicit path is health-gated.
            explicit_route_healthy = True
            if (
                resolved_provider
                and resolved_model
                and resolution_source != CandidateSource.REQUEST
            ):
                try:
                    from modules.services.provider_health_service import (
                        is_provider_healthy,
                    )

                    explicit_route_healthy = is_provider_healthy(
                        resolved_provider, resolved_model, agent.ecosystem_id
                    )
                except Exception:
                    # Fail-open: never let a health-check error break resolution.
                    explicit_route_healthy = True
                if not explicit_route_healthy:
                    logger.warning(
                        "Agent %s explicit route %s/%s is unhealthy (circuit "
                        "open); resolving a healthy coordinated fallback from the "
                        "cascade instead",
                        agent.name, resolved_provider, resolved_model,
                    )

            # If agent has explicit provider/model AND it is healthy, use those
            # (source = AGENT).
            if resolved_provider and resolved_model and explicit_route_healthy:
                if resolution_source is None:
                    resolution_source = CandidateSource.AGENT
                logger.debug(
                    f"Agent {agent.name} using explicit config: "
                    f"provider={resolved_provider}, model={resolved_model}"
                )
            else:
                # Use resolve_with_fallbacks to get full candidate chain
                scope = ModelResolutionScope(
                    ecosystem_id=agent.ecosystem_id,
                    agent_id=agent.id,
                    capability="text_generation",
                )

                try:
                    candidates = resolver.resolve_with_fallbacks(
                        scope=scope,
                        check_health=True,
                        include_unhealthy=False,
                    )

                    if candidates:
                        # Use the first (highest priority) healthy candidate
                        primary = candidates[0]
                        resolved_provider = primary.provider
                        resolved_model = primary.model
                        resolution_source = primary.source

                        # Log fallback chain for observability
                        if len(candidates) > 1:
                            fallback_chain = [
                                f"{c.provider}/{c.model}({c.source.value})"
                                for c in candidates[1:4]  # Log up to 3 fallbacks
                            ]
                            logger.info(
                                f"Agent {agent.name} model resolved: "
                                f"{resolved_provider}/{resolved_model} (source={resolution_source.value}), "
                                f"fallbacks available: {fallback_chain}"
                            )

                        # Log when using non-agent fallback (important for observability)
                        if resolution_source != CandidateSource.AGENT:
                            logger.info(
                                f"Fallback resolution for agent {agent.name}: "
                                f"using {resolution_source.value} candidate "
                                f"({resolved_provider}/{resolved_model}) - "
                                f"agent has no explicit model config"
                            )
                    else:
                        # No candidates available, fall back to legacy resolution
                        logger.warning(
                            f"No candidates from resolve_with_fallbacks for agent {agent.name}, "
                            f"falling back to legacy resolution"
                        )

                except Exception as e:
                    # If resolve_with_fallbacks fails, use legacy resolution
                    logger.debug(
                        f"resolve_with_fallbacks failed for agent {agent.name}, "
                        f"using legacy resolution: {e}"
                    )

                # Legacy fallback if resolve_with_fallbacks didn't provide results
                if not resolved_provider or not resolved_model:
                    if not resolved_provider:
                        resolved_provider = resolver.get_provider_for_capability(
                            ecosystem_id=agent.ecosystem_id,
                            agent_id=agent.id,
                            capability="text_generation"
                        )
                        logger.info(
                            f"Agent {agent.name} has no provider, "
                            f"resolved to ecosystem default: {resolved_provider}"
                        )

                    if not resolved_model:
                        resolved_model = resolver.get_model_for_capability(
                            ecosystem_id=agent.ecosystem_id,
                            agent_id=agent.id,
                            capability="text_generation"
                        )
                        logger.info(
                            f"Agent {agent.name} has no model, "
                            f"resolved to ecosystem default: {resolved_model}"
                        )

                    resolution_source = CandidateSource.ECOSYSTEM_PRIMARY

            # Use LaborForge provider factory (supports OpenRouter and all providers)
            llm_client = get_llm_client(
                provider=resolved_provider,
                cfg=cfg,
                ecosystem_id=agent.ecosystem_id,
                agent_id=agent.id
            )

            # Convert to LangChain model
            llm = llm_client.to_langchain_model(
                model=resolved_model,
                temperature=agent.confidence or 0.7
            )

            logger.debug(
                f"Initialized LLM for agent {agent.name}: "
                f"provider={resolved_provider}, model={resolved_model}, "
                f"source={resolution_source.value if resolution_source else 'unknown'}"
            )
            return llm

        except Exception as e:
            logger.error(
                f"Failed to initialize LLM for agent {agent.name} "
                f"(provider={agent.provider}, model={agent.model}): {e}"
            )
            raise
    
    def _should_use_structured_output(self, agent: Agent) -> bool:
        """
        Determine if structured output should be used.
        
        Priority order (explicit config overrides auto):
        1. Provider is local (ollama, huggingface) → False (local models can't handle structured output well)
        2. response_format='text' → False (explicit text mode)
        3. response_format='json' → True (explicit JSON mode, but not for local models)
        4. response_format='auto' → Check agent.settings.use_structured_output
        5. No response_format → False (safe default)
        
        Args:
            agent: Agent database model
        
        Returns:
            True if structured output is enabled for this agent
        """
        # LOCAL MODELS: Disable structured output entirely
        # Local models like Ollama/Qwen don't handle structured output well - they output
        # raw JSON or hallucinate schema fields instead of responding naturally
        local_providers = {"ollama", "huggingface", "local", "lmstudio", "llamacpp"}
        
        # Resolve provider if not set on agent
        resolved_provider = agent.provider
        if not resolved_provider:
            try:
                from modules.providers.unified_model_resolver import get_unified_resolver
                resolver = get_unified_resolver()
                resolved_provider = resolver.get_provider_for_capability(
                    ecosystem_id=agent.ecosystem_id,
                    agent_id=agent.id,
                    capability="text_generation"
                )
            except Exception as e:
                logger.warning(f"Failed to resolve provider for agent {agent.name}: {e}")
                resolved_provider = ""
        
        provider_lower = (resolved_provider or "").lower()
        
        if provider_lower in local_providers:
            logger.info(
                f"Agent {agent.name}: provider='{resolved_provider}' is local → "
                f"structured output DISABLED (local models output raw JSON)"
            )
            return False
        
        # Explicit text mode
        if agent.response_format == "text":
            logger.debug(f"Agent {agent.name}: response_format='text' → structured output disabled")
            return False
        
        # Explicit JSON mode (only for cloud providers)
        if agent.response_format == "json":
            logger.debug(f"Agent {agent.name}: response_format='json' → structured output enabled")
            return True
        
        # Auto mode - check settings
        if agent.response_format == "auto":
            if agent.settings is None:
                logger.debug(f"Agent {agent.name}: response_format='auto' + settings=null → structured output disabled")
                return False
            use_structured = agent.settings.get('use_structured_output', False)
            logger.debug(f"Agent {agent.name}: response_format='auto' + settings.use_structured_output={use_structured}")
            return use_structured
        
        # Unknown/NULL response_format - default to text mode (safe default)
        logger.debug(f"Agent {agent.name}: response_format={agent.response_format} (unknown) → structured output disabled")
        return False
    
    def _get_agent_tools(self, agent: Agent, conversation: Optional[Conversation] = None) -> List:
        """
        Load ONLY MCP tools for agent - legacy tools removed.

        This method now exclusively loads tools from MCP servers:
        - Filters MCP tools by effective tool policy (ecosystem defaults + dynamic include/exclude + agent.tools)
        - Falls back to all accessible MCP tools if no specific tools configured
        - Handles multi-tenant context and permissions
        - Preserves A2A tool injection for backward compatibility

        LOGICAL SECTIONS (747 lines):
        1. Conversation Context & Tool Policy Init (lines ~2168-2197)
        2. Agent Tool List Building (lines ~2199-2215)
        3. Job Stack Policy Expansion (lines ~2217-2422)
        4. Tool List Normalization & Exclusion (lines ~2424-2485)
        5. MCP Tool Loading & Filtering (lines ~2487-2625)
        6. Tool Surface Diagnostics (list_available_tools) (lines ~2627-2676)
        7. Public Anonymous Tool Policy (lines ~2677-2779)
        8. Agent Context Injection (lines ~2780-2851)
        9. Native Tools & Lifecycle Restrictions (lines ~2853-2900)

        Args:
            agent: Agent database model
            conversation: Optional conversation for context injection (user_id, conversation_id)
        """
        # =================================================================
        # SECTION 1: CONVERSATION CONTEXT & TOOL POLICY INIT
        # =================================================================
        # Get conversation context for tool loading
        user_id = conversation.created_by_user_id if conversation else None
        conversation_id = conversation.id if conversation else None
        target_ecosystem_id = conversation.ecosystem_id if conversation else agent.ecosystem_id

        # Operating-mode STRUCTURAL scoping (job/capability/workflow policies) is
        # opt-in per ecosystem and applies only to strict modes. When disabled
        # (the default), _structural_mode stays None and every structural filter
        # below is a no-op — zero behavior change and no extra DB work.
        _structural_mode = None
        try:
            from modules.conversations.operating_mode_resolver import (
                resolve_operating_mode,
                structural_scoping_enabled,
            )
            if conversation is not None and structural_scoping_enabled(self.db, target_ecosystem_id):
                _structural_mode = resolve_operating_mode(
                    self.db,
                    agent,
                    getattr(conversation, "conversation_metadata", None),
                    conversation,
                )
        except Exception as _structural_exc:
            logger.debug("Structural mode resolution skipped: %s", _structural_exc)
            _structural_mode = None

        # === Determine effective tool policy ===
        # Sources (low → high priority):
        # - Ecosystem defaults: ecosystem.default_tools (+ system_agent_default_tools for system agents)
        # - Ecosystem dynamic policy: ecosystem.settings.dynamic_tools.always_include/always_exclude
        # - Agent overrides: agent.tools (+ agent.settings.tool_preferences.excluded)
        #
        # Note: This is intentionally *policy*, not per-tool config. MCP servers own tool execution config/credentials.
        tool_list: List[str] = []
        ecosystem_dynamic: Dict[str, Any] = {}
        shared_policy_fallback_to_all: Optional[bool] = None
        shared_policy_loaded = False
        agent_settings = agent.settings if isinstance(agent.settings, dict) else {}
        tool_preferences = agent_settings.get("tool_preferences") if isinstance(agent_settings, dict) else {}
        tool_preferences = tool_preferences if isinstance(tool_preferences, dict) else {}
        skip_ecosystem_default_tools = bool(
            tool_preferences.get("skip_ecosystem_default_tools")
            or tool_preferences.get("include_ecosystem_default_tools") is False
        )
        try:
            from modules.models import Ecosystem
            # Tool policy should be evaluated in the context of the *current conversation ecosystem*,
            # not the system agent's "home" ecosystem (system agents can be reused across ecosystems).
            effective_ecosystem_id = conversation.ecosystem_id if conversation else agent.ecosystem_id
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == effective_ecosystem_id).first()
            if ecosystem:
                if not skip_ecosystem_default_tools:
                    eco_defaults = list(ecosystem.default_tools or [])
                    if agent.is_platform_agent:
                        eco_defaults = eco_defaults + list(ecosystem.system_agent_default_tools or [])
                    tool_list.extend(eco_defaults)
                if isinstance(ecosystem.settings, dict):
                    ecosystem_dynamic = ecosystem.settings.get("dynamic_tools", {}) or {}
        except Exception as e:
            logger.warning(f"Failed to load ecosystem tool defaults/policy for agent {agent.name}: {e}")
            ecosystem_dynamic = {}

        # =============================================================
        # SECTION 2: AGENT TOOL LIST BUILDING
        # =============================================================
        # Add agent-level explicit tools last (agent overrides)
        if agent.tools:
            tool_list.extend(list(agent.tools))

        # Ecosystem dynamic policy: include/exclude
        always_include = ecosystem_dynamic.get("always_include") or []
        always_exclude = ecosystem_dynamic.get("always_exclude") or []
        if isinstance(always_include, list):
            tool_list.extend([t for t in always_include if isinstance(t, str)])

        # =============================================================
        # SECTION 3: JOB STACK POLICY EXPANSION (extracted to helper)
        # =============================================================
        from modules.conversations.operating_mode_resolver import mode_allowed_job_categories
        job_stack_policy = _resolve_job_stack_tool_policy(
            self.db,
            agent,
            target_ecosystem_id,
            allowed_job_categories=mode_allowed_job_categories(_structural_mode),
        )
        job_always_include = job_stack_policy["job_always_include"]
        job_always_exclude = job_stack_policy["job_always_exclude"]
        job_max_tools_candidates = job_stack_policy["job_max_tools_candidates"]
        job_fallback_to_all_overrides = job_stack_policy["job_fallback_to_all_overrides"]
        required_mcp_surfaces_missing = job_stack_policy["required_mcp_surfaces_missing"]

        # Keep the runtime graph aligned with the shared policy used by the
        # UI/API tool listings. This is the source of truth for contextual
        # additions such as social tools, workflow tools, and ecosystem-level
        # dynamic policy. The local variables above are retained for diagnostic
        # details and native-tool exclusion handling below.
        try:
            from modules.tools.effective_tool_policy import compute_effective_tool_policy

            shared_tool_list, shared_policy_fallback_to_all = compute_effective_tool_policy(
                self.db,
                agent=agent,
                conversation=conversation,
            )
            tool_list = list(shared_tool_list or [])
            shared_policy_loaded = True
        except Exception as e:
            logger.warning(
                "Failed to load shared effective tool policy for agent %s; using local fallback policy: %s",
                agent.name,
                e,
            )

        # =============================================================
        # SECTION 4: TOOL LIST NORMALIZATION & EXCLUSION
        # =============================================================
        # Apply job includes
        job_always_include = [t.strip() for t in job_always_include if isinstance(t, str) and t.strip()]
        protected_job_tools = set(job_always_include)
        if job_always_include:
            tool_list.extend(job_always_include)

        # Merge excludes (ecosystem + jobs)
        if job_always_exclude:
            always_exclude = list(always_exclude) + list(job_always_exclude)

        # Normalize + preserve order while deduping
        tool_list = [t.strip() for t in tool_list if isinstance(t, str) and t.strip()]
        tool_list = list(dict.fromkeys(tool_list))
        
        # NOTE (strict-mode safe):
        # Previous iterations injected "A2A tools" into the allowlist unconditionally.
        # In strict mode, any injected-but-nonexistent tool name can force an allowlist that matches 0 tools,
        # effectively removing *all* tools from the agent surface.
        #
        # If these discovery tools are desired, include them via ecosystem defaults or job tool_policy
        # so they are explicit, reviewable, and validated by the diagnostics below.
        
        # Filter out excluded tools from ecosystem policy (always_exclude)
        if isinstance(always_exclude, list) and always_exclude:
            excluded = {t.strip() for t in always_exclude if isinstance(t, str) and t.strip()}
            if excluded:
                before = len(tool_list)
                tool_list = [t for t in tool_list if t not in excluded]
                removed = before - len(tool_list)
                if removed > 0:
                    logger.info(f"Filtered {removed} excluded tools for agent {agent.name}: {sorted(excluded)}")

        # Filter out excluded tools from agent settings
        if tool_preferences:
            excluded_tools = tool_preferences.get('excluded', [])
            if excluded_tools:
                original_count = len(tool_list)
                tool_list = [t for t in tool_list if t not in excluded_tools]
                filtered_count = original_count - len(tool_list)
                if filtered_count > 0:
                    logger.info(f"Filtered {filtered_count} excluded tools for agent {agent.name}: {excluded_tools}")

        # Apply max tools per agent (ecosystem policy) if configured
        max_tools = ecosystem_dynamic.get("max_tools_per_agent")
        try:
            max_tools_int = int(max_tools) if max_tools is not None else 0
        except Exception:
            max_tools_int = 0

        # Jobs can further constrain max_tools_per_agent; choose the most restrictive (smallest >0)
        if job_max_tools_candidates:
            job_max = min(job_max_tools_candidates)
            if max_tools_int and max_tools_int > 0:
                max_tools_int = min(max_tools_int, job_max)
            else:
                max_tools_int = job_max

        # Runtime should not impose a second hidden cap when shared policy was
        # resolved. compute_effective_tool_policy() is the source of truth for
        # max-tool handling; this fallback branch only protects legacy/error
        # paths where shared policy could not be loaded.
        if not shared_policy_loaded:
            DEFAULT_MAX_TOOLS_PER_AGENT = 50
            if max_tools_int == 0 and len(tool_list) > DEFAULT_MAX_TOOLS_PER_AGENT:
                max_tools_int = DEFAULT_MAX_TOOLS_PER_AGENT
                logger.info(
                    f"[TOOL_LIMIT] No max_tools_per_agent configured; applying default limit of "
                    f"{DEFAULT_MAX_TOOLS_PER_AGENT} (agent {agent.name} has {len(tool_list)} tools)"
                )

        if max_tools_int and max_tools_int > 0 and len(tool_list) > max_tools_int and '*' not in tool_list:
            # Preserve job-required tools even when the global/tool-policy cap is tight.
            protected_tools = [t for t in tool_list if t in protected_job_tools]
            unprotected_tools = [t for t in tool_list if t not in protected_job_tools]
            if len(protected_tools) >= max_tools_int:
                tool_list = protected_tools[:max_tools_int]
                logger.warning(
                    "Job-required tool set for agent %s exceeds max_tools_per_agent=%d; truncating within protected tools only",
                    agent.name,
                    max_tools_int,
                )
            else:
                remaining_budget = max_tools_int - len(protected_tools)
                tool_list = protected_tools + unprotected_tools[:remaining_budget]
            logger.info(
                "Applied max_tools_per_agent=%d for agent %s while preserving %d job-required tools",
                max_tools_int,
                agent.name,
                len(protected_tools),
            )

        logger.debug(f"Agent {agent.name} effective MCP tool policy list: {tool_list}")

        # =============================================================
        # SECTION 5: MCP TOOL LOADING & FILTERING
        # =============================================================
        try:
            # Load MCP tools only
            from modules.mcp.tool_execution import get_mcp_tool_factory

            mcp_factory = get_mcp_tool_factory()

            # Determine the ecosystem for tool resolution
            tool_resolution_ecosystem = conversation.ecosystem_id if conversation else agent.ecosystem_id
            reset_tool_audit_context = {}
            try:
                if conversation and isinstance(conversation.conversation_rules, dict):
                    reset_tool_audit_context = conversation.conversation_rules.get("reset_tool_audit_context") or {}
                if not reset_tool_audit_context and conversation and isinstance(conversation.conversation_metadata, dict):
                    reset_tool_audit_context = conversation.conversation_metadata.get("reset_tool_audit_context") or {}
            except Exception:
                reset_tool_audit_context = {}
            logger.info(
                "[GRAPH_FACTORY_TOOL_LOAD] Starting tool load for agent '%s' (id=%d) "
                "agent_ecosystem=%d tool_resolution_ecosystem=%d conversation_id=%s",
                agent.name, agent.id, agent.ecosystem_id, tool_resolution_ecosystem, conversation_id
            )

            # Get all MCP tools accessible to this agent
            all_mcp_tools = mcp_factory.create_tools_for_agent(
                agent_id=agent.id,
                ecosystem_id=tool_resolution_ecosystem,
                user_id=user_id,
                conversation_id=conversation_id,
                audit_context=reset_tool_audit_context,
            )

            # CRITICAL: Log loudly if no tools loaded - this causes workflow failures
            if not all_mcp_tools:
                logger.error(
                    "[GRAPH_FACTORY_NO_TOOLS] Agent '%s' (id=%d) has 0 MCP tools! "
                    "ecosystem=%d conversation=%s. This will cause tool call failures. "
                    "Check tool_discovery and tool_execution logs.",
                    agent.name, agent.id, tool_resolution_ecosystem, conversation_id
                )
            else:
                logger.info(
                    "[GRAPH_FACTORY_TOOLS_LOADED] Loaded %d MCP tools for agent '%s': %s",
                    len(all_mcp_tools), agent.name,
                    sorted(getattr(t, 'tool_name', 'unknown') for t in all_mcp_tools[:10])
                )

            # Per-conversation tool disable switch (internal/system use-cases).
            # Example: resource management self-assessment should never use tools.
            try:
                if conversation and isinstance(conversation.conversation_rules, dict):
                    if bool(conversation.conversation_rules.get("disable_tools", False)) is True:
                        return []
            except Exception:
                # Keep tool loading robust; failures here should not break chat.
                pass

            # Workflow/runtime invocations may need an explicit, per-conversation tool allowlist.
            #
            # Primary use-case: LangGraph workflows that specify a node-level `tools:` list.
            # Those nodes should be able to restrict tool availability without mutating agent/ecosystem config.
            invocation_allowlist_applied = False
            browser_escalation_requested = False
            try:
                if conversation and isinstance(conversation.conversation_rules, dict):
                    if bool(
                        conversation.conversation_rules.get("browser_escalation_allowed")
                        or conversation.conversation_rules.get("allow_browser_tools")
                    ):
                        browser_escalation_requested = True
                    allowlist = (
                        conversation.conversation_rules.get("tool_allowlist")
                        or conversation.conversation_rules.get("allowed_tools")
                    )
                    if isinstance(allowlist, list):
                        allowlist_norm = [str(x).strip() for x in allowlist if str(x).strip()]
                        if allowlist_norm:
                            tool_list = allowlist_norm
                            invocation_allowlist_applied = True
                            if any(t in BROWSER_TOOL_NAMES for t in allowlist_norm):
                                browser_escalation_requested = True
            except Exception:
                # Keep tool loading robust; failures here should not break chat.
                invocation_allowlist_applied = False

            # If policy list is specified, filter to only those tools.
            # Otherwise: optionally fall back to all accessible tools.
            #
            # fallback_to_all is a GRANT flag — see the long-form comment in
            # modules/tools/effective_tool_policy.py for the full rationale.
            # Summary: any job that sets fallback_to_all=true enables the
            # fallback; explicit False in a job is a no-op (scoped jobs
            # emit it alongside their allow-list but should never block
            # a sibling ``system-full-access`` job from granting it).
            # The operator lockdown lever is
            # ``ecosystem.settings.dynamic_tools.fallback_to_all = false``
            # (already the default) plus always_exclude and
            # max_tools_per_agent.
            fallback_to_all = (
                bool(shared_policy_fallback_to_all)
                if shared_policy_fallback_to_all is not None
                else bool(ecosystem_dynamic.get("fallback_to_all", False))
            )
            if job_fallback_to_all_overrides and (True in job_fallback_to_all_overrides):
                fallback_to_all = True
            # Explicit per-conversation allowlists should never fall back to
            # "all tools" — this is a real lockdown (the caller scoped the
            # conversation to a specific toolset, e.g. a workflow runner).
            if invocation_allowlist_applied:
                fallback_to_all = False

            # Top-level gate: if fallback_to_all is granted (e.g. via the
            # platform ``system-full-access`` job), the agent sees every
            # accessible MCP tool — regardless of any sibling jobs that
            # contributed narrow allow-lists to ``tool_list``. This matches
            # the "jobs as primary surfacing; some grant broad view" model:
            # admin has ~20 scoped jobs AND system-full-access, and the
            # grant should win. Without this branch, the sibling jobs'
            # allow-lists end up gating the grant — which was the bug
            # that kept new tools (remote_dom_demo) invisible to admin.
            if fallback_to_all:
                tools = all_mcp_tools
                logger.info(
                    "[GRAPH_FACTORY_FALLBACK_ALL] Agent '%s' using ALL %d tools (fallback_to_all granted)",
                    agent.name, len(all_mcp_tools),
                )
            elif tool_list:
                # Special-case: wildcard means "all tools". Do not treat this as an allowlist
                # that must match specific names.
                if "*" in tool_list:
                    tools = all_mcp_tools
                else:
                    # IMPORTANT:
                    # - MCPToolWrapper.name is namespaced (mcp__<definition>__<tool>) for provider safety/uniqueness.
                    # - Job tool policies / agent tool lists are typically base tool names (<tool>).
                    # - Capability strings (e.g., "content.summarize") resolve to tools providing that capability.
                    # We match in priority order:
                    #   1) exact namespaced matches on tool.name
                    #   2) base-name matches on tool.tool_name (may map to multiple servers)
                    #   3) capability matches on tool.capabilities (supports wildcards like "content.*")
                    tool_map_by_name = {tool.name: tool for tool in all_mcp_tools}
                    tool_map_by_base: Dict[str, List] = {}
                    tool_map_by_capability: Dict[str, List] = {}
                    for tool in all_mcp_tools:
                        base = getattr(tool, "tool_name", None)
                        if base:
                            tool_map_by_base.setdefault(base, []).append(tool)
                        # Index tools by their capabilities for capability-based resolution
                        tool_caps = getattr(tool, "capabilities", None) or []
                        for cap in tool_caps:
                            if cap:
                                tool_map_by_capability.setdefault(cap, []).append(tool)

                    filtered_tools = []
                    seen_base_names: Set[str] = set()  # Track which base names we've already added
                    capability_resolved = []  # Track which requests were resolved via capability
                    alias_resolved: Set[str] = set()  # Track requests resolved through legacy alias mapping
                    for requested in tool_list:
                        requested_candidates = get_tool_reference_candidates(requested) or [requested]
                        matched_via_name_or_base = False
                        for candidate in requested_candidates:
                            # Priority 1: Exact namespaced name match
                            if candidate in tool_map_by_name:
                                tool = tool_map_by_name[candidate]
                                base = getattr(tool, "tool_name", None) or candidate
                                if base not in seen_base_names:
                                    filtered_tools.append(tool)
                                    seen_base_names.add(base)
                                matched_via_name_or_base = True
                                if candidate != requested:
                                    alias_resolved.add(requested)
                                break

                            # Priority 2: Base name match
                            candidates = tool_map_by_base.get(candidate) or []
                            if candidates and candidate not in seen_base_names:
                                # Include ONLY the first matching tool per base name
                                # (previously: all servers, causing 21 names -> 43 tools inflation)
                                # Preference is given to first candidate (typically ordered by server)
                                filtered_tools.append(candidates[0])
                                seen_base_names.add(candidate)
                                matched_via_name_or_base = True
                                if candidate != requested:
                                    alias_resolved.add(requested)
                                break

                        if matched_via_name_or_base:
                            continue

                        # Priority 3: Capability-based resolution
                        # If requested looks like a capability (contains "."), resolve to tools with that capability
                        if "." in requested:
                            matched_via_capability = False
                            # Exact capability match first
                            if requested in tool_map_by_capability:
                                for cap_tool in tool_map_by_capability[requested]:
                                    base = getattr(cap_tool, "tool_name", None) or getattr(cap_tool, "name", "")
                                    if base and base not in seen_base_names:
                                        filtered_tools.append(cap_tool)
                                        seen_base_names.add(base)
                                        matched_via_capability = True
                            else:
                                # Wildcard/category capability matching (e.g., "content.*" or "content")
                                for cap, cap_tools in tool_map_by_capability.items():
                                    if capability_matches(requested, cap):
                                        for cap_tool in cap_tools:
                                            base = getattr(cap_tool, "tool_name", None) or getattr(cap_tool, "name", "")
                                            if base and base not in seen_base_names:
                                                filtered_tools.append(cap_tool)
                                                seen_base_names.add(base)
                                                matched_via_capability = True
                            if matched_via_capability:
                                capability_resolved.append(requested)

                    if capability_resolved:
                        logger.info(
                            f"[CAPABILITY_RESOLUTION] Agent {agent.name} resolved capabilities to tools: {capability_resolved}"
                        )

                    # Log missing tools for debugging (use same alias/candidate resolution as matching)
                    missing_tools: List[str] = []
                    for requested in tool_list:
                        if requested in GRAPH_INJECTED_TOOL_NAMES:
                            continue
                        if requested in alias_resolved:
                            continue
                        if requested in capability_resolved:
                            continue
                        candidates = get_tool_reference_candidates(requested) or [requested]
                        if any(c in tool_map_by_name or c in tool_map_by_base for c in candidates):
                            continue
                        if "." in requested:
                            matched_cap = False
                            for cap, cap_tools in tool_map_by_capability.items():
                                if capability_matches(requested, cap):
                                    matched_cap = True
                                    break
                            if matched_cap:
                                continue
                        missing_tools.append(requested)
                    if missing_tools:
                        logger.warning(
                            f"Agent {agent.name} configured tools not found in MCP: {missing_tools}"
                        )

                    # De-dupe while preserving deterministic order (by base tool name)
                    # Since we now track seen_base_names above, this is a safety dedup
                    if filtered_tools:
                        seen = set()
                        deduped = []
                        for t in sorted(filtered_tools, key=lambda x: getattr(x, "name", "")):
                            base = getattr(t, "tool_name", None) or getattr(t, "name", "")
                            if not base or base in seen:
                                continue
                            seen.add(base)
                            deduped.append(t)
                        filtered_tools = deduped

                    # STRICT BEHAVIOR:
                    # If a tool allowlist is present but matches 0 discovered tools, do NOT fall back.
                    # Emit a DB-backed diagnostic log entry so this doesn't fail silently.
                    if not filtered_tools:
                        try:
                            from modules.tools.tool_surface_diagnostics import emit_tool_surface_mismatch

                            discovered_base_names = sorted(tool_map_by_base.keys())
                            emit_tool_surface_mismatch(
                                agent_id=agent.id,
                                ecosystem_id=target_ecosystem_id,
                                conversation_id=conversation_id,
                                user_id=user_id,
                                reason="allowlist_matched_zero_tools",
                                requested_tools=list(tool_list),
                                discovered_tools=discovered_base_names,
                                missing_requested_tools=missing_tools,
                                fallback_to_all=fallback_to_all,
                                invocation_allowlist_applied=invocation_allowlist_applied,
                                required_mcp_surfaces_missing=required_mcp_surfaces_missing,
                                extra={
                                    "agent_name": agent.name,
                                    "mcp_tools_accessible_count": len(all_mcp_tools),
                                },
                            )
                        except Exception:
                            pass
                        tools = []
                    else:
                        tools = filtered_tools
            else:
                # No specific tools configured
                if fallback_to_all:
                    # Explicit opt-in to all tools (ecosystem.settings.dynamic_tools.fallback_to_all: true)
                    tools = all_mcp_tools
                    logger.info(
                        "[GRAPH_FACTORY_DEFAULT_TOOLS] Agent '%s' using ALL %d tools (fallback_to_all=True)",
                        agent.name, len(all_mcp_tools)
                    )
                else:
                    # =============================================================
                    # CAPABILITY-BASED AUTO-INCLUSION
                    # =============================================================
                    # If the agent has capabilities but no explicit tool list,
                    # automatically include tools that match those capabilities.
                    # This enables agents to declare needs like "content.summarize" rather
                    # than specific tool names, making configs portable across tenants.
                    #
                    # Note: Agent.capabilities is the capability list on the Agent model.
                    # AgentModeConfig.declared_capabilities is for external agents (different model).

                    agent_capabilities = getattr(agent, 'capabilities', None) or []
                    if _structural_mode is not None and agent_capabilities:
                        from modules.conversations.operating_mode_resolver import scope_capabilities_to_mode

                        agent_capabilities, _cap_scoped = scope_capabilities_to_mode(
                            list(agent_capabilities), _structural_mode
                        )
                        if _cap_scoped:
                            logger.info(
                                "Operating mode scoped capability expansion for agent %s",
                                getattr(agent, "name", "?"),
                            )
                    if agent_capabilities:
                        # Build capability map from all available tools
                        tool_map_by_capability: Dict[str, List[Any]] = {}
                        for mcp_tool in all_mcp_tools:
                            tool_caps = getattr(mcp_tool, "capabilities", []) or []
                            for cap in tool_caps:
                                tool_map_by_capability.setdefault(cap, []).append(mcp_tool)

                        # Find tools matching agent's declared capabilities
                        capability_matched_tools = []
                        seen_base_names: Set[str] = set()
                        matched_capabilities = []

                        for required_cap in agent_capabilities:
                            # Exact match first
                            if required_cap in tool_map_by_capability:
                                for cap_tool in tool_map_by_capability[required_cap]:
                                    base = getattr(cap_tool, "tool_name", None) or getattr(cap_tool, "name", "")
                                    if base and base not in seen_base_names:
                                        capability_matched_tools.append(cap_tool)
                                        seen_base_names.add(base)
                                        if required_cap not in matched_capabilities:
                                            matched_capabilities.append(required_cap)
                            else:
                                # Wildcard/category matching
                                for cap, cap_tools in tool_map_by_capability.items():
                                    if capability_matches(required_cap, cap):
                                        for cap_tool in cap_tools:
                                            base = getattr(cap_tool, "tool_name", None) or getattr(cap_tool, "name", "")
                                            if base and base not in seen_base_names:
                                                capability_matched_tools.append(cap_tool)
                                                seen_base_names.add(base)
                                                if required_cap not in matched_capabilities:
                                                    matched_capabilities.append(required_cap)

                        if capability_matched_tools:
                            # Also include core fallback tools alongside capability-matched tools
                            tool_map_by_base = {getattr(t, "tool_name", None): t for t in all_mcp_tools if getattr(t, "tool_name", None)}
                            for core_name in CORE_FALLBACK_TOOLS:
                                if core_name in tool_map_by_base and core_name not in seen_base_names:
                                    capability_matched_tools.append(tool_map_by_base[core_name])
                                    seen_base_names.add(core_name)

                            tools = capability_matched_tools
                            logger.info(
                                "[GRAPH_FACTORY_CAPABILITY_TOOLS] Agent '%s' using %d capability-matched tools "
                                "(capabilities=%s, matched=%s). Tools: %s",
                                agent.name, len(tools), agent_capabilities, matched_capabilities,
                                sorted(seen_base_names)[:20] if len(seen_base_names) > 20 else sorted(seen_base_names)
                            )
                        else:
                            # No capability matches found, fall through to core fallback
                            # Check if this is a format mismatch issue
                            has_taxonomy_caps = any("." in str(cap) for cap in agent_capabilities)
                            if has_taxonomy_caps:
                                # Agent has taxonomy-format caps but no tools matched - unusual
                                logger.warning(
                                    "[GRAPH_FACTORY_CAPABILITY_NO_MATCH] Agent '%s' has taxonomy capabilities %s "
                                    "but no matching tools found. Check if tools have capability tags. "
                                    "Falling back to core tools.",
                                    agent.name, agent_capabilities
                                )
                            else:
                                # Agent has non-taxonomy caps (like 'code_analysis') - expected to not match
                                logger.info(
                                    "[GRAPH_FACTORY_CAPABILITY_FORMAT] Agent '%s' has descriptive capabilities %s "
                                    "(not taxonomy format like 'content.summarize'). "
                                    "To enable capability-based tool matching, use taxonomy format. "
                                    "Falling back to core tools.",
                                    agent.name, agent_capabilities[:5]  # Limit to avoid log spam
                                )
                            tool_map_by_base = {getattr(t, "tool_name", None): t for t in all_mcp_tools if getattr(t, "tool_name", None)}
                            core_tools = []
                            for core_name in CORE_FALLBACK_TOOLS:
                                if core_name in tool_map_by_base:
                                    core_tools.append(tool_map_by_base[core_name])
                            tools = core_tools
                    else:
                        # NEW DEFAULT: Provide core essential tools instead of ALL tools
                        # This prevents 294+ tools being sent for unconfigured agents while
                        # still providing basic functionality (memory, search, notifications).
                        # Agents needing more tools should be assigned jobs with explicit tool policies.
                        tool_map_by_base = {getattr(t, "tool_name", None): t for t in all_mcp_tools if getattr(t, "tool_name", None)}
                        core_tools = []
                        for core_name in CORE_FALLBACK_TOOLS:
                            if core_name in tool_map_by_base:
                                core_tools.append(tool_map_by_base[core_name])
                        tools = core_tools
                        logger.info(
                            "[GRAPH_FACTORY_DEFAULT_TOOLS] Agent '%s' using CORE fallback tools: %d/%d available "
                            "(no tool policy configured, fallback_to_all=False). Core tools: %s",
                            agent.name, len(tools), len(all_mcp_tools),
                            [getattr(t, "tool_name", "?") for t in tools]
                        )

            # =============================================================
            # RESOURCE POLICY: SEARCH-FIRST, BROWSER-ESCALATE
            # =============================================================
            # Default: keep browser automation tools out of the tool surface unless
            # explicitly requested by conversation escalation or job tool policy.
            browser_policy_mode = str(
                ecosystem_dynamic.get("browser_tool_policy", "search_first")
            ).strip().lower()
            allow_browser_by_default = bool(
                ecosystem_dynamic.get("allow_browser_tools_by_default", False)
            )
            job_requests_browser = any(t in BROWSER_TOOL_NAMES for t in job_always_include)
            if (
                browser_policy_mode == "search_first"
                and not allow_browser_by_default
                and not browser_escalation_requested
                and not job_requests_browser
            ):
                before_browser_filter = len(tools)
                tools = [
                    t
                    for t in tools
                    if (getattr(t, "tool_name", None) or getattr(t, "name", "")) not in BROWSER_TOOL_NAMES
                ]
                removed = before_browser_filter - len(tools)
                if removed > 0:
                    logger.info(
                        "[GRAPH_FACTORY_BROWSER_POLICY] Removed %d browser tool(s) for agent '%s' "
                        "(search_first mode, no explicit escalation)",
                        removed,
                        agent.name,
                    )

            # =============================================================
            # PUBLIC-CONVERSATION TOOL ALLOWLIST
            # =============================================================
            # When the conversation has access_level='public' and the tenant
            # has configured ``audit.tool_allowlist_for_public`` (cascading
            # config), narrow the tool surface to that allowlist. Each entry
            # in the allowlist is a name *prefix* — e.g. ``content.``, or a
            # specific tool name like ``content.search``. Empty allowlist
            # means "no public tools at all"; None means "no filter" (the
            # current default, unchanged behavior).
            try:
                conv_access_level = (
                    conversation.access_level if conversation is not None else None
                )
                if conv_access_level == "public":
                    from modules.cascading_config import CascadingConfigManager
                    audit_cfg = CascadingConfigManager(self.db).get_audit_config(
                        target_ecosystem_id
                    )
                    allowlist = audit_cfg.get("tool_allowlist_for_public")
                    if allowlist is not None:
                        prefixes = tuple(
                            str(p) for p in allowlist if isinstance(p, str)
                        )
                        before = len(tools or [])
                        if prefixes:
                            tools = [
                                t for t in (tools or [])
                                if str(
                                    getattr(t, "name", None)
                                    or getattr(t, "tool_name", "")
                                ).startswith(prefixes)
                            ]
                        else:
                            tools = []
                        if before != len(tools):
                            logger.info(
                                "[GRAPH_FACTORY_PUBLIC_ALLOWLIST] Filtered tools "
                                "for public conversation: %d -> %d (agent=%s, "
                                "conversation=%s, prefixes=%s)",
                                before, len(tools), agent.name, conversation_id,
                                list(prefixes) or "[]",
                            )
            except Exception as _pub_filter_err:
                logger.debug(
                    "Public-conversation allowlist skipped (non-fatal): %s",
                    _pub_filter_err,
                )

            # Log final tool selection summary
            final_tool_names = sorted(getattr(t, 'tool_name', getattr(t, 'name', 'unknown')) for t in tools)
            logger.info(
                "[GRAPH_FACTORY_FINAL_TOOLS] Agent '%s' final tool count: %d/%d (all_mcp=%d, "
                "tool_list_configured=%s, fallback_to_all=%s). Tools: %s",
                agent.name, len(tools), len(all_mcp_tools), len(all_mcp_tools),
                bool(tool_list), fallback_to_all,
                final_tool_names[:15] if len(final_tool_names) > 15 else final_tool_names
            )
            if reset_tool_audit_context:
                policy_context = {
                    "resolved_tools": final_tool_names,
                    "resolved_tool_count": len(final_tool_names),
                    "accessible_tool_count": len(all_mcp_tools),
                    "requested_tools": list(tool_list) if tool_list else [],
                    "fallback_to_all": bool(fallback_to_all),
                    "invocation_allowlist_applied": bool(invocation_allowlist_applied),
                    "tool_resolution_ecosystem_id": int(tool_resolution_ecosystem),
                    "agent_home_ecosystem_id": int(agent.ecosystem_id),
                    "agent_is_platform_agent": bool(agent.is_platform_agent),
                }
                for tool in tools or []:
                    if hasattr(tool, "audit_context"):
                        try:
                            merged_context = dict(reset_tool_audit_context)
                            merged_context["runtime_policy"] = policy_context
                            object.__setattr__(tool, "audit_context", merged_context)
                        except Exception:
                            pass

            # =============================================================
            # SECTION 6: TOOL SURFACE DIAGNOSTICS (list_available_tools)
            # =============================================================
            # ------------------------------------------------------------------
            # Diagnostic tool for interactive chats: list the current tool surface
            #
            # This prevents "hallucinated tool-call JSON blocks" by giving agents a canonical
            # way to discover their tool names at runtime (even if the allowlist matched 0 tools).
            #
            # IMPORTANT: Skip for explicit-tool-prompt conversations to prevent
            # "discovery mode" behavior where agents call list_available_tools
            # instead of doing the actual work. Scheduled tasks and onboarding
            # receive explicit tool lists in their prompts.
            # ------------------------------------------------------------------
            explicit_tool_prompt = _conversation_uses_explicit_tool_prompt(conversation)

            if not explicit_tool_prompt:
                try:
                    import json as _json
                    from langchain_core.tools import StructuredTool

                    # Snapshot the tool surface BEFORE adding the tool itself (so the listing isn't self-referential).
                    _tool_snapshot = list(tools or [])

                    def _list_available_tools() -> str:
                        out = {
                            "success": True,
                            "agent_id": int(agent.id),
                            "ecosystem_id": int(target_ecosystem_id),
                            "conversation_id": int(conversation_id) if conversation_id else None,
                            "tool_count": len(_tool_snapshot),
                            "tools": [
                                {
                                    "name": getattr(t, "name", None),
                                    "base_name": getattr(t, "tool_name", None),
                                    "server_id": int(getattr(t, "server_id", 0) or 0) or None,
                                    "description": getattr(t, "description", None),
                                }
                                for t in sorted(_tool_snapshot, key=lambda x: str(getattr(x, "name", "")))
                            ],
                            "policy": {
                                "requested_tools": list(tool_list) if tool_list else [],
                                "fallback_to_all": bool(fallback_to_all),
                                "invocation_allowlist_applied": bool(invocation_allowlist_applied),
                            },
                            "note": "Use tool 'name' exactly when calling a tool. 'base_name' is the underlying MCP tool identifier.",
                        }
                        return _json.dumps(out, indent=2, default=str)

                    tools = list(tools or [])
                    tools.append(
                        StructuredTool.from_function(
                            name="list_available_tools",
                            description="List the tools currently available to the agent in this conversation (names + descriptions).",
                            func=lambda **kwargs: _list_available_tools(),  # Accept kwargs from context injection
                        )
                    )
                except Exception:
                    # Never break chat due to diagnostics
                    pass
            else:
                logger.debug(
                    "[GRAPH_FACTORY] Skipping list_available_tools for explicit tool prompt context | "
                    "conversation_id=%s | agent=%s",
                    conversation_id, agent.name if agent else "unknown"
                )

            # ------------------------------------------------------------------
            # Recovery-context tool (resume-after-bug). Unlike list_available_tools
            # above, this is NOT gated on explicit_tool_prompt — resumes most often
            # happen in scheduled/explicit-tool contexts. Lets an agent pull, on
            # demand, whether it is resuming after an interrupted attempt, what
            # interrupted it, and whether the LLM backbone is healthy, so it can
            # decide to retry / change approach / escalate. The passive prompt
            # surfacing lives in unified_prompt_builder (Resumption Context section);
            # this is the structured pull version. See recovery_context.py.
            # ------------------------------------------------------------------
            try:
                from langchain_core.tools import StructuredTool as _RCStructuredTool
                from modules.conversations.recovery_context import (
                    build_recovery_context as _build_recovery_context,
                )

                def _get_recovery_context() -> str:
                    import json as _rc_json

                    return _rc_json.dumps(
                        _build_recovery_context(conversation, self.db),
                        indent=2,
                        default=str,
                    )

                tools = list(tools or [])
                tools.append(
                    _RCStructuredTool.from_function(
                        name="get_recovery_context",
                        description=(
                            "Check whether this conversation is resuming after an interrupted "
                            "or failed attempt, what interrupted it, and whether the LLM "
                            "backbone is healthy. Use it to decide whether to retry, change "
                            "approach, or escalate."
                        ),
                        func=lambda **kwargs: _get_recovery_context(),  # accept context-injection kwargs
                    )
                )
            except Exception:
                # Never break tool assembly because of the recovery helper.
                pass

            # =============================================================
            # SECTION 7: PUBLIC VISITOR TOOL POLICY
            # =============================================================
            # ------------------------------------------------------------------
            # Public visitor chat hardening (conservative by default)
            #
            # Goal: allow public visitors to explore safely while preventing irreversible writes
            # or high-impact side effects. Applies to anonymous guests and authenticated
            # non-members. This must be config-driven for easy loosening later.
            #
            # Policy source (preferred): ecosystem.settings.public_chat.anonymous.tool_policy
            # - mode: denylist|allowlist
            # - deny_tools: [base_tool_name]
            # - allow_tools: [base_tool_name or namespaced tool.name]
            # ------------------------------------------------------------------
            try:
                should_apply_public_policy = _should_apply_public_visitor_tool_policy(
                    self.db,
                    conversation,
                )

                if should_apply_public_policy and tools:
                    # Load per-ecosystem policy (conservative defaults if missing)
                    policy_mode = "allowlist"
                    allow_list: list[str] = []
                    deny_list: list[str] = []

                    try:
                        effective_ecosystem_id = conversation.ecosystem_id if conversation else agent.ecosystem_id
                        eco = self.db.query(Ecosystem).filter(Ecosystem.id == effective_ecosystem_id).first()
                        settings = eco.settings if eco and isinstance(eco.settings, dict) else {}
                        public_chat = settings.get("public_chat", {}) if isinstance(settings, dict) else {}
                        anon = public_chat.get("anonymous", {}) if isinstance(public_chat, dict) else {}
                        enabled = anon.get("enabled", True)
                        if enabled is False:
                            raise RuntimeError("anonymous_public_tool_policy_disabled")

                        tool_policy = anon.get("tool_policy", {}) if isinstance(anon, dict) else {}
                        if isinstance(tool_policy, dict):
                            policy_mode = (tool_policy.get("mode") or "allowlist").strip().lower()
                            allow_raw = tool_policy.get("allow_tools") or []
                            deny_raw = tool_policy.get("deny_tools") or []
                            if isinstance(allow_raw, list):
                                allow_list = [str(x).strip() for x in allow_raw if str(x).strip()]
                            if isinstance(deny_raw, list):
                                deny_list = [str(x).strip() for x in deny_raw if str(x).strip()]
                    except RuntimeError:
                        # Policy explicitly disabled for this ecosystem; keep full tool surface.
                        allow_list = []
                        deny_list = []
                        policy_mode = "disabled"

                    before_count = len(tools)
                    if policy_mode != "disabled":
                        tools = _apply_public_anonymous_tool_policy(
                            tools=tools,
                            policy_mode=policy_mode,
                            allow_list=allow_list,
                            deny_list=deny_list,
                        )

                    removed = before_count - len(tools)
                    if removed > 0:
                        logger.info(
                            "Public visitor tool policy filtered %s tool(s) for agent %s (conversation_id=%s, mode=%s)",
                            removed,
                            agent.name,
                            conversation_id,
                            policy_mode,
                        )
            except Exception as e:
                # Never break tool loading due to policy parsing/filtering.
                logger.debug("Public visitor tool policy filter failed: %s", e)

            # Bug-report intake: enforce allow_create_issue at tool surface
            try:
                before_bug_filter = len(tools) if tools else 0
                tools = _filter_bug_intake_create_issue_tool(tools, conversation, self.db)
                removed_bug = before_bug_filter - (len(tools) if tools else 0)
                if removed_bug > 0:
                    logger.info(
                        "Bug intake policy removed create_issue for conversation_id=%s",
                        conversation_id,
                    )
            except Exception as e:
                logger.debug("Bug intake tool filter failed: %s", e)

            # =============================================================
            # SECTION 8: AGENT CONTEXT INJECTION
            # =============================================================
            # Auto-inject agent_id into tool calls
            # Wrap tools to automatically inject agent context
            from functools import wraps
            import inspect

            def _func_accepts_agent_id(func) -> bool:
                """Check if a function accepts 'agent_id' as a parameter or **kwargs."""
                try:
                    sig = inspect.signature(func)
                    for param_name, param in sig.parameters.items():
                        if param_name == "agent_id":
                            return True
                        # VAR_KEYWORD means **kwargs - function accepts any keyword arg
                        if param.kind == inspect.Parameter.VAR_KEYWORD:
                            return True
                    return False
                except (ValueError, TypeError):
                    # If we can't inspect, assume it doesn't accept agent_id
                    return False

            def inject_agent_context(tool):
                """
                Wrap a LangChain tool to auto-inject agent_id into kwargs.

                IMPORTANT:
                - Some tools (e.g. MCPToolWrapper) are BaseTool implementations and do NOT have `.func`.
                - Those tools typically implement `_run/_arun` and are already context-aware via their fields.
                - Only inject agent_id if the function signature accepts it (explicit param or **kwargs).
                """
                if not agent:
                    return tool

                # StructuredTool-like tools
                if hasattr(tool, "func") and callable(getattr(tool, "func", None)):
                    original_func = tool.func

                    # Check if function accepts agent_id before wrapping
                    accepts_agent_id = _func_accepts_agent_id(original_func)

                    @wraps(original_func)
                    def wrapper(*args, **kwargs):
                        if accepts_agent_id:
                            # SECURITY: Always override agent_id from context.
                            # LLMs may incorrectly fill in agent_id (e.g., passing agent_id=1).
                            llm_agent_id = kwargs.get("agent_id")
                            if llm_agent_id is not None and llm_agent_id != agent.id:
                                logger.warning(
                                    f"[CONTEXT_OVERRIDE] LLM passed agent_id={llm_agent_id} but "
                                    f"context has {agent.id}. Using context value. tool={tool.name}"
                                )
                            kwargs["agent_id"] = agent.id
                        return original_func(*args, **kwargs)

                    # Pydantic / BaseModel tools may restrict setattr; use object.__setattr__.
                    try:
                        object.__setattr__(tool, "func", wrapper)
                    except Exception:
                        try:
                            tool.func = wrapper  # type: ignore
                        except Exception:
                            # If we can't wrap, leave as-is.
                            return tool
                    return tool

                # BaseTool implementations (e.g. MCPToolWrapper) – wrap _run/_arun if present.
                if hasattr(tool, "_run") and callable(getattr(tool, "_run", None)):
                    original_run = tool._run
                    accepts_agent_id_run = _func_accepts_agent_id(original_run)

                    @wraps(original_run)
                    def run_wrapper(*args, **kwargs):
                        if accepts_agent_id_run:
                            # SECURITY: Always override agent_id from context.
                            llm_agent_id = kwargs.get("agent_id")
                            if llm_agent_id is not None and llm_agent_id != agent.id:
                                logger.warning(
                                    f"[CONTEXT_OVERRIDE] LLM passed agent_id={llm_agent_id} but "
                                    f"context has {agent.id}. Using context value. tool={tool.name} (_run)"
                                )
                            kwargs["agent_id"] = agent.id
                        return original_run(*args, **kwargs)

                    try:
                        object.__setattr__(tool, "_run", run_wrapper)
                    except Exception:
                        pass

                if hasattr(tool, "_arun") and callable(getattr(tool, "_arun", None)):
                    original_arun = tool._arun
                    accepts_agent_id_arun = _func_accepts_agent_id(original_arun)

                    @wraps(original_arun)
                    async def arun_wrapper(*args, **kwargs):
                        if accepts_agent_id_arun:
                            # SECURITY: Always override agent_id from context.
                            llm_agent_id = kwargs.get("agent_id")
                            if llm_agent_id is not None and llm_agent_id != agent.id:
                                logger.warning(
                                    f"[CONTEXT_OVERRIDE] LLM passed agent_id={llm_agent_id} but "
                                    f"context has {agent.id}. Using context value. tool={tool.name} (_arun)"
                                )
                            kwargs["agent_id"] = agent.id
                        return await original_arun(*args, **kwargs)

                    try:
                        object.__setattr__(tool, "_arun", arun_wrapper)
                    except Exception:
                        pass

                return tool
            
            # Wrap all tools with agent context injection
            tools = [inject_agent_context(t) for t in tools]

            # =============================================================
            # SECTION 9: NATIVE TOOLS & LIFECYCLE RESTRICTIONS
            # =============================================================
            # Append native (non-MCP) tools that persist state via LangGraph checkpoints.
            # These enable long-context, multi-step execution patterns (todo lists, etc.).
            native_tools = list(TODO_TOOLS)
            try:
                if (
                    conversation
                    and isinstance(conversation.conversation_rules, dict)
                    and conversation.conversation_rules.get("disable_native_tools")
                ):
                    native_tools = []
            except Exception:
                pass

            # Respect explicit exclusions (best-effort) for native tools too.
            excluded_native = set()
            try:
                if isinstance(always_exclude, list):
                    excluded_native.update([t.strip() for t in always_exclude if isinstance(t, str) and t.strip()])
                if agent.settings and isinstance(agent.settings, dict):
                    tool_preferences = agent.settings.get("tool_preferences", {}) or {}
                    excluded_tools = tool_preferences.get("excluded", []) or []
                    if isinstance(excluded_tools, list):
                        excluded_native.update([t.strip() for t in excluded_tools if isinstance(t, str) and t.strip()])
            except Exception:
                excluded_native = set()

            if excluded_native:
                native_tools = [t for t in native_tools if getattr(t, "name", "") not in excluded_native]

            tools = tools + native_tools

            # === LIFECYCLE RESTRICTIONS ===
            # During archiving, agents are restricted by explicit allowlists (Phase 1 source of truth).
            try:
                if getattr(agent, "lifecycle_status", None) == "archiving" and getattr(agent, "lifecycle_restrictions", None):
                    restrictions = agent.lifecycle_restrictions if isinstance(agent.lifecycle_restrictions, dict) else {}
                    allowed = restrictions.get("allowed_tools") or []
                    if isinstance(allowed, list) and allowed:
                        from modules.agents.lifecycle import is_tool_allowed

                        before = len(tools)
                        tools = [t for t in tools if is_tool_allowed(tool_name=getattr(t, "name", ""), allowed=allowed)]
                        logger.info(
                            "Applied lifecycle tool restrictions: agent_id=%s, before=%s, after=%s",
                            getattr(agent, "id", None),
                            before,
                            len(tools),
                        )
            except Exception as e:
                logger.warning("Lifecycle tool restriction check failed for agent %s: %s", getattr(agent, "id", None), str(e))

            # =============================================================
            # OPERATING MODE TOOL SCOPING (Capability A / A7)
            # =============================================================
            # When the turn declares an operating_mode (in conversation_metadata,
            # set by a job contract or the enter_mode tool) and the agent's
            # mode_policy permits it, a *strict* mode narrows the tool surface to
            # its allowed_tools allowlist. Modes NARROW, never grant. This runs
            # after lifecycle restrictions and BEFORE semantic selection so (a)
            # the selector only ever picks from the already-scoped surface, and
            # (b) an autonomous/system turn that bypasses semantic selection is
            # still scoped. Advisory modes (or modes without an allowed_tools
            # policy) do not filter. Fail-closed + defensive: the resolver returns
            # None on any miss/error, and a scoping failure here leaves the surface
            # unchanged rather than breaking tool assembly.
            try:
                if conversation is not None:
                    from modules.conversations.operating_mode_resolver import (
                        resolve_operating_mode,
                        scope_tools_to_mode,
                    )

                    _mode = resolve_operating_mode(
                        self.db, agent, getattr(conversation, "conversation_metadata", None), conversation
                    )
                    _scoped, _applied = scope_tools_to_mode(tools, _mode)
                    if _applied:
                        before = len(tools)
                        tools = _scoped
                        logger.info(
                            "Applied operating-mode tool scoping: agent_id=%s, mode=%s, before=%s, after=%s",
                            getattr(agent, "id", None),
                            getattr(_mode, "slug", None),
                            before,
                            len(tools),
                        )
            except Exception as e:
                logger.warning(
                    "Operating-mode tool scoping failed for agent %s: %s",
                    getattr(agent, "id", None),
                    str(e),
                )

            # =============================================================
            # SECTION 10: SEMANTIC TOOL SELECTION
            # =============================================================
            # When tool count exceeds threshold, apply semantic selection to prevent
            # context overflow. Uses a two-tier architecture:
            # - Tier 1 (Core): Always-available tools (memory, search, context)
            # - Tier 2 (Dynamic): Selected via semantic similarity to agent persona
            # - Agent can discover additional tools via search_available_tools
            #
            # IMPORTANT: Scheduled/system tasks BYPASS semantic selection entirely.
            # These autonomous tasks need full tool access to perform their jobs.
            # ------------------------------------------------------------------
            SEMANTIC_SELECTION_THRESHOLD = 30

            # Detect if this conversation needs full tool access (scheduled/autonomous)
            explicit_tool_prompt = _conversation_uses_explicit_tool_prompt(conversation)

            # Bypass semantic selection only for scheduled/autonomous conversations
            # where prompts name explicit tools — those jobs need the full granted
            # surface. Interactive chat (including platform admin) uses semantic
            # selection + discovery tools so large grants don't blow the context
            # window; local mode still applies _cap_local_tool_grant afterward.
            if explicit_tool_prompt:
                logger.info(
                    f"[SEMANTIC_SELECTION] Bypassing semantic selection for agent {agent.name}: "
                    f"explicit_tool_prompt=True, tools={len(tools)}"
                )
                # Still store full tool set for potential per-message access
                try:
                    agent._full_tool_set = tools  # type: ignore
                except Exception:
                    pass
            elif len(tools) > SEMANTIC_SELECTION_THRESHOLD:
                try:
                    from modules.conversations.semantic_tool_selector import (
                        SemanticToolSelector,
                        create_consult_toolbox_tool,
                        create_search_available_tools_tool,
                    )

                    # Resolve provider/model for budget calculation
                    provider_name = agent.provider or "anthropic"
                    model_name = agent.model or "default"
                    if not agent.provider or not agent.model:
                        try:
                            from modules.providers.unified_model_resolver import get_unified_resolver
                            resolver = get_unified_resolver()
                            if not agent.provider:
                                provider_name = resolver.get_provider_for_capability(
                                    ecosystem_id=agent.ecosystem_id,
                                    agent_id=agent.id,
                                    capability="text_generation"
                                ) or "anthropic"
                            if not agent.model:
                                model_name = resolver.get_model_for_capability(
                                    ecosystem_id=agent.ecosystem_id,
                                    agent_id=agent.id,
                                    capability="text_generation"
                                ) or "default"
                        except Exception as resolver_err:
                            logger.debug(f"Model resolver unavailable: {resolver_err}")

                    # Create semantic selector with configured tools preserved
                    from modules.mcp.tool_surface_policy import conversation_context_of
                    selector = SemanticToolSelector(
                        db=self.db,
                        agent=agent,
                        all_tools=tools,
                        ecosystem_id=(conversation.ecosystem_id if conversation else agent.ecosystem_id),
                        provider=provider_name,
                        model=model_name,
                        configured_tool_names=tool_list if tool_list else None,
                        conversation_context=conversation_context_of(conversation),
                    )

                    # Store the FULL tool set for potential runtime access
                    # This allows per-message refinement to access all tools
                    try:
                        agent._full_tool_set = tools  # type: ignore
                    except Exception:
                        pass

                    # Get Tier 1 core tools (always available)
                    tier1_tools = selector.get_tier1_tools()

                    # Build a selection query from agent persona for initial Tier 2 selection
                    agent_context = f"{agent.name}: {agent.public_description or ''} {agent.persona or ''}"[:300]

                    # Get initial tool set - handle async context properly
                    import asyncio
                    import concurrent.futures
                    selected_tools = tier1_tools  # Default fallback

                    try:
                        loop = asyncio.get_event_loop()
                        if loop.is_running():
                            # We're in an async context - run selection in thread pool
                            # to avoid blocking the event loop
                            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                                future = executor.submit(
                                    lambda: asyncio.run(selector.select_tools(agent_context))
                                )
                                try:
                                    selection_result = future.result(timeout=5.0)
                                    selected_tools = selection_result.selected_tools
                                    logger.debug(
                                        f"[SEMANTIC_SELECTION] Async selection completed for {agent.name}: "
                                        f"{len(selected_tools)} tools selected"
                                    )
                                except concurrent.futures.TimeoutError:
                                    logger.warning(
                                        f"[SEMANTIC_SELECTION] Selection timeout for {agent.name}, "
                                        f"using Tier 1 only ({len(tier1_tools)} tools)"
                                    )
                                    selected_tools = tier1_tools
                        else:
                            selection_result = loop.run_until_complete(
                                selector.select_tools(agent_context)
                            )
                            selected_tools = selection_result.selected_tools
                    except RuntimeError:
                        # No event loop - create one and run
                        try:
                            selection_result = asyncio.run(selector.select_tools(agent_context))
                            selected_tools = selection_result.selected_tools
                        except Exception as run_err:
                            logger.debug(f"[SEMANTIC_SELECTION] Async run failed: {run_err}")
                            selected_tools = tier1_tools

                    # Add the search_available_tools tool for agent self-discovery
                    search_tool = create_search_available_tools_tool(selector)
                    selected_tools.append(search_tool)
                    selected_tools.append(
                        create_consult_toolbox_tool(
                            db=self.db,
                            agent_id=agent.id,
                            ecosystem_id=(conversation.ecosystem_id if conversation else agent.ecosystem_id),
                            conversation_id=conversation_id,
                        )
                    )

                    # Log selection with dynamic budget info
                    budget_info = selector.budget
                    logger.info(
                        f"[SEMANTIC_SELECTION] Applied semantic selection for agent {agent.name}: "
                        f"{len(tools)} total -> {len(selected_tools)} selected "
                        f"(Tier1={len(tier1_tools)}, budget_max={budget_info.max_tools}, "
                        f"context_window={budget_info.context_window}, "
                        f"provider={provider_name}, model={model_name})"
                    )

                    # Store selector for per-message refinement
                    try:
                        agent._semantic_tool_selector = selector  # type: ignore
                    except Exception:
                        pass

                    # Explicitly-pinned tools must survive relevance selection.
                    # The Tier-2 cut above is keyed off the agent's persona, not
                    # the current task, so it can drop a tool the agent was
                    # explicitly granted for the job at hand — web_search (it then
                    # reports it "can't reach the internet") or, identically,
                    # content-authoring tools when asked to write/publish. Anything
                    # a job pins via tool_policy.always_include (or an ecosystem via
                    # dynamic_tools.always_include) is re-added here. Bounded by the
                    # already-capped tool list; mirrors the post-selection
                    # injection of mode-control tools.
                    pinned_tool_names = (
                        {str(n) for n in (job_always_include or [])}
                        | {str(n) for n in (always_include or []) if isinstance(n, str)}
                    )
                    selected_tools = _reinject_pinned_tools(
                        selected_tools,
                        tools,
                        pinned_tool_names,
                    )

                    tools = selected_tools

                except ImportError as e:
                    logger.debug(f"[SEMANTIC_SELECTION] Module not available: {e}")
                except Exception as e:
                    logger.warning(
                        f"[SEMANTIC_SELECTION] Failed to apply semantic selection for agent {agent.name}: {e}. "
                        f"Continuing with full tool set ({len(tools)} tools)"
                    )

            # Expose consult_toolbox when explicitly configured or enabled by
            # policy. The semantic-selection branch above already injects it for
            # overloaded tool surfaces.
            try:
                existing_tool_names = {getattr(t, 'name', '') for t in tools}
                toolbox_enabled = (
                    "consult_toolbox" in set(tool_list or [])
                    or bool(ecosystem_dynamic.get("enable_consult_toolbox", False))
                    or bool(ecosystem_dynamic.get("enable_toolbox_consult", False))
                )
                if toolbox_enabled and "consult_toolbox" not in existing_tool_names and not explicit_tool_prompt:
                    from modules.conversations.semantic_tool_selector import create_consult_toolbox_tool

                    tools = list(tools) + [
                        create_consult_toolbox_tool(
                            db=self.db,
                            agent_id=agent.id,
                            ecosystem_id=(conversation.ecosystem_id if conversation else agent.ecosystem_id),
                            conversation_id=conversation_id,
                        )
                    ]
                    logger.debug(
                        f"[TOOLBOX] Injected consult_toolbox for {agent.name} "
                        f"(total tools: {len(tools)})"
                    )
            except Exception as toolbox_err:
                logger.debug(f"[TOOLBOX] Could not inject consult_toolbox for {agent.name}: {toolbox_err}")

            # Always expose search_available_tools for non-system, non-scheduled
            # agents. Also expose it for system agents that explicitly request
            # the native discovery tool through policy/seed data (Toolbox).
            search_discovery_enabled = (
                not (explicit_tool_prompt or agent.is_platform_agent)
                or ("search_available_tools" in set(tool_list or []) and not explicit_tool_prompt)
            )
            if search_discovery_enabled:
                existing_tool_names = {getattr(t, 'name', '') for t in tools}
                if 'search_available_tools' not in existing_tool_names:
                    try:
                        from modules.conversations.semantic_tool_selector import (
                            SemanticToolSelector,
                            create_search_available_tools_tool,
                        )
                        from modules.mcp.tool_surface_policy import conversation_context_of
                        discovery_selector = SemanticToolSelector(
                            db=self.db,
                            agent=agent,
                            all_tools=tools,
                            ecosystem_id=(conversation.ecosystem_id if conversation else agent.ecosystem_id),
                            provider=agent.provider or "anthropic",
                            model=agent.model or "default",
                            configured_tool_names=tool_list if tool_list else None,
                            conversation_context=conversation_context_of(conversation),
                        )
                        tools = list(tools) + [create_search_available_tools_tool(discovery_selector)]
                        logger.debug(
                            f"[TOOL_DISCOVERY] Injected search_available_tools for {agent.name} "
                            f"(total tools: {len(tools)})"
                        )
                    except Exception as discovery_err:
                        logger.debug(
                            f"[TOOL_DISCOVERY] Could not inject search_available_tools for {agent.name}: {discovery_err}"
                        )

            # ------------------------------------------------------------------
            # Operating-mode control tools (A6) — enter_mode / exit_mode. Injected
            # LAST so a COOPERATIVE mode's controls survive both the A7 mode
            # narrowing and semantic tool selection: an agent must never be stuck
            # in a mode it chose. enter_mode is gated at call time by mode_policy.
            # EXCEPTION (B-1): a PINNED mode withholds both control tools —
            # _build_operating_mode_tools returns [] so only an external actor can
            # change it (operator endpoint / schedule / supervisor / escalation).
            # ------------------------------------------------------------------
            if conversation is not None:
                try:
                    tools = list(tools or [])
                    existing_names = {getattr(t, "name", "") for t in tools}
                    for mt in self._build_operating_mode_tools(agent, conversation):
                        if getattr(mt, "name", "") not in existing_names:
                            tools.append(mt)
                except Exception as mode_tool_err:
                    logger.debug(
                        f"[MODE_TOOLS] Could not inject mode-control tools for {agent.name}: {mode_tool_err}"
                    )

            # Host-local (Ollama) mode only: cap the granted surface so a tool-heavy
            # agent's schemas don't blow the small context window (admin is granted
            # ~830 tools -> ~249K schema tokens, which floors the prompt budget and
            # forces the model to CPU-offload). Discovery + mode-control tools are
            # preserved, so the lean default is not a cage — the agent pulls any other
            # tool on demand via search_available_tools / consult_toolbox. Cloud is
            # untouched (its large window absorbs the full grant).
            tools = self._cap_local_tool_grant(agent, tools)
            logger.debug(f"Loaded {len(tools)} tools (MCP + native) for agent {agent.name}")
            return tools

        except Exception as e:
            logger.warning(f"Failed to load MCP tools for agent {agent.name}: {e}")
            return []

    # Tools always preserved by the local-mode cap: discovery (so the agent can
    # still REACH any other tool on demand) + operating-mode control.
    _LOCAL_ALWAYS_KEEP_TOOLS = frozenset({
        "search_available_tools", "consult_toolbox",
        "enter_mode", "exit_mode", "request_mode_change",
        "set_operating_mode", "clear_operating_mode",
    })

    def _cap_local_tool_grant(self, agent: Agent, tools: List) -> List:
        """In host-local Ollama mode, cap an agent's granted tool surface to what
        the small context window can hold, derived from the SAME forced num_ctx the
        budget uses (no magic number): ~15% of the window for schemas at ~300
        tokens each. Discovery + mode-control tools are always kept so the cap is a
        lean default, not a hard limit — the agent discovers more on demand. No-op
        on cloud (full grant) and when already under the cap.
        """
        try:
            from modules.local_models_overlay import (
                is_local_mode_active, get_ollama_num_ctx, _strip_ollama_prefix,
            )
            if not tools or not is_local_mode_active(self.db):
                return tools
            ctx = int(get_ollama_num_ctx(_strip_ollama_prefix(str(agent.model or ""))))
            cap = max(6, (ctx * 15 // 100) // 300)  # e.g. 16384 -> 8, 32768 -> 16
            if len(tools) <= cap:
                return tools
            kept = [t for t in tools if getattr(t, "name", "") in self._LOCAL_ALWAYS_KEEP_TOOLS]
            rest = [t for t in tools if getattr(t, "name", "") not in self._LOCAL_ALWAYS_KEEP_TOOLS]

            # Guarantee a discovery tool so the lean grant is never a cage: the
            # agent can search the FULL set and pull any dropped tool on demand.
            # System agents (admin) don't get search_available_tools by default —
            # inject it here, scoped over the full pre-cap `tools`.
            have_names = {getattr(t, "name", "") for t in kept}
            if "search_available_tools" not in have_names and "consult_toolbox" not in have_names:
                try:
                    from modules.conversations.semantic_tool_selector import (
                        SemanticToolSelector, create_search_available_tools_tool,
                    )
                    disc = SemanticToolSelector(
                        db=self.db, agent=agent, all_tools=tools,
                        ecosystem_id=agent.ecosystem_id,
                        provider=agent.provider or "ollama",
                        model=agent.model or "",
                    )
                    kept = kept + [create_search_available_tools_tool(disc)]
                except Exception as disc_err:
                    logger.debug("[LOCAL_TOOLS] could not inject discovery tool: %s", disc_err)

            room = max(0, cap - len(kept))
            capped = rest[:room] + kept
            logger.info(
                "[LOCAL_TOOLS] Capped %s tool grant %d -> %d (cap=%d @ ctx=%d; "
                "discovery/mode preserved, rest reachable via search_available_tools)",
                agent.name, len(tools), len(capped), cap, ctx,
            )
            return capped
        except Exception as e:
            logger.debug("[LOCAL_TOOLS] cap skipped for %s: %s", getattr(agent, "name", "?"), e)
            return tools

    def _build_operating_mode_tools(self, agent: Agent, conversation: Conversation) -> List:
        """Build the enter_mode / exit_mode control tools (A6).

        Closures capture self.db + agent + conversation so they mutate the LIVE
        conversation's metadata; the change takes effect from the next turn (the
        resolver reads operating_mode at the start of each turn). Injected last in
        _get_agent_tools so a COOPERATIVE mode's controls survive mode narrowing +
        semantic selection — an agent must never be stuck in a mode it chose.

        B-1 exception: when the active mode is **pinned**, enter/exit are withheld so
        the agent CANNOT leave it itself — only an external actor (operator endpoint /
        schedule / supervisor) can change a pinned mode. C-2: in their place the agent
        gets a single ``request_mode_change`` tool to REQUEST a wider mode an operator
        then approves. ``is_mode_pinned`` fails safe to *not pinned*.
        """
        from modules.conversations.operating_mode_resolver import (
            is_mode_pinned,
            resolve_operating_mode,
        )
        from langchain_core.tools import StructuredTool

        meta = getattr(conversation, "conversation_metadata", None) or {}
        # Active mode = the FULL resolution (explicit -> agent default -> cascading
        # public/private context default), so a pinned context default (e.g. a public
        # chat's read-only floor) also withholds enter/exit and offers the escalation
        # valve here — exactly like an explicit pin.
        _active_mode = resolve_operating_mode(self.db, agent, meta, conversation)
        active_slug = getattr(_active_mode, "slug", None)
        if active_slug and is_mode_pinned(agent, meta, active_slug, conversation=conversation, db=self.db):
            # B-1: pinned → withhold enter/exit. C-2: offer the escalation VALVE instead, so the
            # agent can REQUEST a wider mode that an operator approves (it cannot self-change).
            from modules.conversations.mode_activation import (
                request_mode_escalation,
                instrument_mode_transition,
            )

            async def _request_mode_change(target_mode: str, reason: str = "", **kwargs) -> str:
                import json as _json

                result = request_mode_escalation(self.db, agent, conversation, target_mode, reason)
                if result.get("success"):
                    try:
                        await instrument_mode_transition(
                            self.db, agent, conversation, result.get("target_mode"), "escalation_requested"
                        )
                    except Exception:
                        pass
                return _json.dumps(result, default=str)

            return [
                StructuredTool.from_function(
                    coroutine=_request_mode_change,
                    name="request_mode_change",
                    description=(
                        "You are in a PINNED operating mode and cannot change it yourself. Use this to "
                        "REQUEST a different mode (e.g. a wider one, to do work your current scope forbids). "
                        "Give the target mode slug and a short reason; an operator reviews it and approves "
                        "or denies. You stay in your current mode until then."
                    ),
                )
            ]

        from modules.conversations.mode_activation import (
            set_operating_mode,
            clear_operating_mode,
            instrument_mode_transition,
        )

        async def _enter_mode(mode_slug: str, **kwargs) -> str:
            import json as _json

            result = set_operating_mode(self.db, agent, conversation, mode_slug)
            if result.get("success"):
                try:
                    await instrument_mode_transition(
                        self.db, agent, conversation, result.get("mode_slug"), "entered"
                    )
                except Exception:
                    pass
            return _json.dumps(result, default=str)

        async def _exit_mode(**kwargs) -> str:
            import json as _json

            result = clear_operating_mode(self.db, conversation)
            if result.get("success") and result.get("previous_mode"):
                try:
                    await instrument_mode_transition(
                        self.db, agent, conversation, result.get("previous_mode"), "exited"
                    )
                except Exception:
                    pass
            return _json.dumps(result, default=str)

        return [
            StructuredTool.from_function(
                coroutine=_enter_mode,
                name="enter_mode",
                description=(
                    "Enter a named operating mode to focus your work (e.g. 'investigate', "
                    "'audit', 'plan', 'content_creation'). A strict mode narrows your tool "
                    "surface to that mode's scope and gives you a focused posture, applied "
                    "from your NEXT turn. Subject to your mode policy. Call exit_mode to return."
                ),
            ),
            StructuredTool.from_function(
                coroutine=_exit_mode,
                name="exit_mode",
                description=(
                    "Exit the current operating mode and restore your full tool surface "
                    "from your next turn."
                ),
            ),
        ]
    
    def _build_quota_aware_react_agent(self, agent: Agent, conversation: Conversation):
        """
        Build ReAct agent with memory and quota pre-check.
        
        This wrapper ensures agents only respond when they have available quota.
        If quota is blocked, the agent defers work to APScheduler for later execution.
        
        Features:
        - Memory tools for cross-conversation context
        - Automatic memory context injection
        - Quota enforcement with deferred execution
        
        Args:
            agent: Agent database model
            conversation: Conversation this agent will participate in
            
        Returns:
            LangGraph-compatible agent node (graph or callable)
        """
        from modules.resource_management import QuotaManager
        from modules.scheduler import get_unified_task_scheduler
        from langchain_core.messages import AIMessage
        from modules.conversations.memory_store import get_memory_store
        from langgraph.store.base import BaseStore
        
        # Get base agent components
        llm = self._get_agent_llm(agent)
        base_tools = self._get_agent_tools(agent, conversation)
        # Note: Memory tools are now available via Memory MCP Server and loaded automatically
        combined_tools = base_tools
        
        # Deduplicate tools (memory tools may overlap)
        deduped_tools = deduplicate_tools(combined_tools)
        
        # Prepare tools for provider (handles Gemini schema requirements)
        resolved_provider = agent.provider
        resolved_model = agent.model
        if not resolved_provider or not resolved_model:
            from modules.providers.unified_model_resolver import get_unified_resolver
            resolver = get_unified_resolver()
            if not resolved_provider:
                resolved_provider = resolver.get_provider_for_capability(
                    ecosystem_id=agent.ecosystem_id,
                    agent_id=agent.id,
                    capability="text_generation"
                )
            if not resolved_model:
                resolved_model = resolver.get_model_for_capability(
                    ecosystem_id=agent.ecosystem_id,
                    agent_id=agent.id,
                    capability="text_generation"
                )
        all_tools = prepare_tools_for_provider(deduped_tools, resolved_provider, resolved_model)

        # Surface-fit: drop frontend-bridge tools (ui_control) when this
        # conversation's surface can't provide the bridge (public discover chat,
        # CLI, API). Those tools return a _ui_command envelope the agent mistakes
        # for data and then hallucinates success. The graph is cached per
        # (conversation_id, agent_id), so the surface is stable here — filtering
        # once at build is correct, and the runtime set + semantic narrow + any
        # search all inherit it. Fail-open.
        try:
            from modules.mcp.tool_surface_policy import filter_tools_for_surface

            _conv_ctx = None
            if conversation is not None:
                _conv_meta = getattr(conversation, "conversation_metadata", None)
                if isinstance(_conv_meta, dict):
                    _conv_ctx = _conv_meta.get("conversation_context")
            all_tools, _dropped_bridge = filter_tools_for_surface(all_tools, _conv_ctx)
            if _dropped_bridge:
                logger.info(
                    "[SURFACE_FIT] Excluded %d frontend-bridge tool(s) for %s on a bridgeless surface: %s",
                    len(_dropped_bridge), getattr(agent, "name", "?"), _dropped_bridge,
                )
        except Exception:
            logger.debug("[SURFACE_FIT] surface filter skipped", exc_info=True)
        
        # Get memory store with ecosystem context
        memory_store = get_memory_store(self.db, ecosystem_id=agent.ecosystem_id)
        
        # Define prompt function with memory injection
        def prepare_agent_prompt_with_memory(state, *, store: BaseStore):
            """Inject memory context and instructions into agent prompt."""
            # Get latest message for memory search
            user_message = state["messages"][-1].content if state["messages"] else ""

            # Base prompt from agent config
            base_prompt = agent.instructions or agent.persona or f"You are {agent.name}."

            # Unanchored forum-room facilitator nudge — see
            # ``build_facilitator_anchor_nudge`` for the rationale.
            # Applied right after the base persona, BEFORE memory
            # context, because the anchor instruction is the highest-
            # priority work for this run.
            try:
                anchor_nudge = build_facilitator_anchor_nudge(self.db, agent_id=agent.id)
            except Exception as _anchor_err:  # noqa: BLE001
                logger.debug(
                    "Facilitator-anchor nudge skipped for agent %s: %s",
                    getattr(agent, "slug", agent.id), _anchor_err,
                )
                anchor_nudge = ""
            base_prompt = base_prompt + anchor_nudge

            # Resolve per-source memory injection limits from cascading_config
            # (memory.injection.{primary,about_me,institutional}_limit). Falls back
            # to the prior 3/2/2 split if the lookup fails. Sourced once per
            # graph build rather than per turn.
            from modules.runtime_tuning import resolve_path

            _injection_cfg = {"primary_limit": 3, "about_me_limit": 2, "institutional_limit": 2}
            _injection = resolve_path(
                "agent_memory", "injection", agent.ecosystem_id, self.db, {}
            )
            if isinstance(_injection, dict):
                for _k in _injection_cfg.keys():
                    _v = _injection.get(_k)
                    if isinstance(_v, int) and not isinstance(_v, bool) and _v >= 0:
                        _injection_cfg[_k] = _v

            # Search and inject memories from multiple sources
            memory_context = ""
            if hasattr(state, 'get'):
                ecosystem_id = state.get("ecosystem_id")
                user_id = state.get("user_id")

                if ecosystem_id:
                    all_memories = []
                    memory_sources = []

                    try:
                        # 1. User memories or agent's own memories (existing behavior)
                        if user_id:
                            namespace = (ecosystem_id, "user", user_id, "general")
                            source_label = "user"
                        else:
                            namespace = (ecosystem_id, "agent", agent.id, "general")
                            source_label = "agent"

                        primary_memories = store.search(
                            namespace,
                            query=user_message,
                            limit=_injection_cfg["primary_limit"],
                            # Identify the recalling agent so its own private
                            # memories survive the fail-closed default
                            # visibility ceiling (audit finding V4).
                            viewer_agent_id=agent.id,
                        )
                        if primary_memories:
                            all_memories.extend(primary_memories)
                            memory_sources.append(f"{len(primary_memories)} from {source_label}")

                        # 2. Memories ABOUT this agent (from any source)
                        # This enables knowledge sharing - Agent A can see what Agent B learned about Agent A
                        if hasattr(store, 'search_about_entity'):
                            about_agent_memories = store.search_about_entity(
                                ecosystem_id=ecosystem_id,
                                about_entity_type="agent",
                                about_entity_id=agent.id,
                                query=user_message,
                                limit=_injection_cfg["about_me_limit"],
                                viewer_agent_id=agent.id,
                            )
                            if about_agent_memories:
                                # Filter out duplicates (same memory_id)
                                existing_ids = {m.get('memory_id') or m.get('id') for m in all_memories}
                                new_about = [m for m in about_agent_memories
                                            if (m.get('memory_id') or m.get('id')) not in existing_ids]
                                if new_about:
                                    all_memories.extend(new_about)
                                    memory_sources.append(f"{len(new_about)} about me")

                        # 3. Institutional/ecosystem-wide knowledge
                        if hasattr(store, 'search_institutional'):
                            institutional_memories = store.search_institutional(
                                ecosystem_id=ecosystem_id,
                                query=user_message,
                                limit=_injection_cfg["institutional_limit"],
                                viewer_agent_id=agent.id,
                            )
                            if institutional_memories:
                                # Filter out duplicates
                                existing_ids = {m.get('memory_id') or m.get('id') for m in all_memories}
                                new_institutional = [m for m in institutional_memories
                                                    if (m.get('memory_id') or m.get('id')) not in existing_ids]
                                if new_institutional:
                                    all_memories.extend(new_institutional)
                                    memory_sources.append(f"{len(new_institutional)} institutional")

                        if all_memories:
                            memory_context = "\n\n## Relevant Context From Memory\n"
                            for mem in all_memories:
                                memory_context += f"- {mem.get('text', mem.get('content', ''))}\n"

                            # Add comprehensive memory instructions
                            memory_context += get_memory_aware_prompt_instructions(
                                agent.name, ecosystem_id=agent.ecosystem_id
                            )

                            logger.debug(
                                f"Agent {agent.name}: Injected {len(all_memories)} memories "
                                f"({', '.join(memory_sources)}) + instructions"
                            )
                    except Exception as e:
                        logger.warning(f"Agent {agent.name}: Error searching memories: {e}")

            return [{"role": "system", "content": base_prompt + memory_context}] + state["messages"]
        
        # Create base ReAct agent with memory
        base_agent = create_react_agent(
            model=llm,
            tools=all_tools,
            prompt=prepare_agent_prompt_with_memory,  # ← Memory injection
            name=agent.slug,
            store=memory_store  # ← Pass store for memory tools
        )
        
        # Wrap with quota-aware logic
        class QuotaAwareAgentNode:
            """
            Wrapper node that checks quota before executing agent.
            
            Compatible with LangGraph's node interface while adding
            quota enforcement and deferred execution.
            """
            def __init__(self, base_agent, agent_model, conversation_model, db):
                self.base_agent = base_agent
                self.agent = agent_model
                self.conversation = conversation_model
                self.db = db
            
            async def __call__(self, state, config=None):
                """
                LangGraph node interface.
                
                Called when supervisor directs work to this agent.
                """
                quota_manager = QuotaManager(self.db)
                
                # Pre-check quota
                check = await quota_manager.check_action_allowed(
                    agent_id=self.agent.id,
                    action_type="message",
                    context={"conversation_id": self.conversation.id},
                    estimated_cost=1
                )
                
                if check.allowed:
                    # IMMEDIATE EXECUTION - Agent has quota
                    logger.info(
                        f"[Quota Check] Agent {self.agent.name} has quota available. "
                        f"Responding immediately."
                    )
                    return await self.base_agent.ainvoke(state, config)
                
                else:
                    # DEFERRED EXECUTION - Agent is blocked
                    logger.info(
                        f"[Quota Check] Agent {self.agent.name} blocked: {check.reason}. "
                        f"Scheduling deferred response in {check.retry_after}s."
                    )
                    
                    # Serialize messages for deferred execution
                    messages = state.get("messages", [])
                    serialized_messages = []
                    for msg in messages:
                        if hasattr(msg, "dict"):
                            serialized_messages.append(msg.dict())
                        elif isinstance(msg, dict):
                            serialized_messages.append(msg)
                    
                    # Schedule work via APScheduler
                    scheduler = get_unified_task_scheduler()
                    task_id = await scheduler.schedule_agent_conversation_response(
                        agent_id=self.agent.id,
                        conversation_id=self.conversation.id,
                        messages=serialized_messages,
                        execute_after=check.retry_after
                    )
                    
                    # Return acknowledgment message (synchronous response)
                    acknowledgment = AIMessage(
                        content=(
                            f"[{self.agent.name} is currently at capacity. "
                            f"Response scheduled and will be delivered in approximately "
                            f"{check.retry_after} seconds.]"
                        ),
                        additional_kwargs={
                            "deferred": True,
                            "scheduled_task_id": task_id,
                            "retry_after": check.retry_after,
                            "agent_id": self.agent.id,
                            "agent_name": self.agent.name,
                            "reason": check.reason
                        }
                    )
                    
                    return {"messages": [acknowledgment]}
            
            # Proxy attributes to base agent for compatibility
            def __getattr__(self, name):
                return getattr(self.base_agent, name)
        
        # Return wrapped agent node
        return QuotaAwareAgentNode(base_agent, agent, conversation, self.db)
    
    def _get_default_orchestrator_prompt(self, participant_agents: List[Agent]) -> str:
        """
        Generate default orchestrator prompt based on participants.
        """
        agent_descriptions = []
        for agent in participant_agents:
            desc = f"- {agent.name}"
            if agent.persona:
                desc += f": {agent.persona}"
            agent_descriptions.append(desc)
        
        agents_text = "\n".join(agent_descriptions)
        
        prompt = f"""You are an orchestrator managing a team of specialized agents.

**Available Agents:**
{agents_text}

**Your Role:**
1. Analyze the user's request and determine which agent(s) should handle it
2. Assign work to agents one at a time based on their expertise
3. Coordinate the conversation flow between agents
4. Synthesize responses when multiple agents have contributed
5. Ensure the user's request is fully addressed

**Guidelines:**
- Choose agents based on their specialization and the task requirements
- Do not perform work yourself - delegate to the appropriate agents
- Allow agents to build on each other's responses when beneficial
- Keep the conversation focused and efficient
"""
        
        return prompt
