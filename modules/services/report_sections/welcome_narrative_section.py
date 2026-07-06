"""
Welcome Narrative Section Renderer

The opening section of a `welcome_snapshot` / `platform_welcome_snapshot`
report — short narrative prose authored by the ecosystem's primary agent
(or the admin agent for platform-wide welcomes) introducing what the
ecosystem looks like after seeding.

Architectural intent:
- The renderer gathers deterministic facts (roster, content count,
  MCP surface size, capabilities) about the ecosystem.
- If an executor agent + LLM access are available, those facts get
  fed into a system prompt and the agent is asked to write a
  ~150-300 word welcome narrative in its own voice. The resulting
  prose is the section's markdown.
- If anything in that path fails (no `agent_id` on the service, no
  LLM credentials configured, provider unhealthy, response timeout),
  the renderer falls back to a deterministic template that just lists
  the facts as a structured snapshot. The fallback is honest about
  being auto-generated; the agent-authored path attributes the
  resulting Content row to the executor agent.

This is intentionally one-shot — no tool-calling LangGraph harness.
The agent receives the audit-derived facts pre-rendered as context
and writes a narrative; the heavier "agent explores their own
ecosystem via MCP tools" path can replace this method later without
changing the section's contract.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Dict, Any, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.services.report_sections.base import (
    SectionRenderer,
    SectionMetadata,
    SectionResult,
)
from modules.services.report_sections.registry import register_section

logger = logging.getLogger(__name__)


# Cap on prose length when the LLM doesn't honour max_tokens for some
# reason — we'd rather truncate than ship a multi-page rant on the
# discover/content page.
MAX_PROSE_CHARS = 4000


@register_section("welcome_narrative")
class WelcomeNarrativeSectionRenderer(SectionRenderer):
    """First-section narrative for welcome snapshot reports."""

    metadata = SectionMetadata(
        name="welcome_narrative",
        display_name="Welcome",
        description=(
            "Opening narrative authored by the ecosystem's primary agent "
            "(or admin for platform-wide reports). Falls back to a "
            "deterministic snapshot when no LLM is available."
        ),
        default_priority=0,
        tags=["narrative", "welcome", "first-run"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        facts = self._collect_facts(db, ecosystem_id)
        agent_id = config.get("executor_agent_id")
        is_platform_scope = config.get("scope") == "platform"
        use_llm = bool(config.get("use_llm", True))

        prose: Optional[str] = None
        prose_source = "fallback"
        prose_error: Optional[str] = None
        if use_llm and agent_id:
            prose, prose_error = await self._maybe_render_with_llm(
                db=db,
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                facts=facts,
                is_platform_scope=is_platform_scope,
                max_tokens=int(config.get("max_tokens", 600) or 600),
            )
            if prose is not None:
                prose_source = "agent"

        if prose is None:
            prose = self._render_deterministic_prose(
                facts=facts,
                is_platform_scope=is_platform_scope,
                fallback_reason=prose_error,
            )

        markdown = self._wrap_section_markdown(prose=prose, prose_source=prose_source)

        return SectionResult(
            name="welcome_narrative",
            data={
                "prose": prose[:MAX_PROSE_CHARS],
                "prose_source": prose_source,
                "facts": facts,
                "prose_error": prose_error,
            },
            markdown=markdown,
            metrics={
                "agent_authored": prose_source == "agent",
                "agent_id": agent_id if prose_source == "agent" else None,
            },
        )

    # ------------------------------------------------------------------
    # Fact collection
    # ------------------------------------------------------------------

    def _collect_facts(self, db: Session, ecosystem_id: int) -> Dict[str, Any]:
        """Gather the deterministic facts the agent will be writing about.

        Kept narrow on purpose: the goal is a quick "what's in this
        ecosystem after seeding" snapshot, not a full audit. Heavier
        cross-ecosystem inspection (for the platform welcome) is added
        in `_collect_platform_facts`.
        """
        from modules.models import (
            Agent,
            Content,
            Ecosystem,
            JobInstall,
            LangGraphWorkflow,
            MCPServerInstance,
        )

        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem is None:
            return {"ecosystem_name": None, "ecosystem_slug": None}

        agents_total = (
            db.query(func.count(Agent.id))
            .filter(Agent.ecosystem_id == ecosystem_id)
            .scalar()
            or 0
        )
        agents_active = (
            db.query(func.count(Agent.id))
            .filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.is_active == True,  # noqa: E712
            )
            .scalar()
            or 0
        )
        content_total = (
            db.query(func.count(Content.id))
            .filter(Content.ecosystem_id == ecosystem_id)
            .scalar()
            or 0
        )
        job_installs = (
            db.query(func.count(JobInstall.id))
            .filter(JobInstall.ecosystem_id == ecosystem_id)
            .scalar()
            or 0
        )
        workflows = (
            db.query(func.count(LangGraphWorkflow.id))
            .filter(LangGraphWorkflow.ecosystem_id == ecosystem_id)
            .scalar()
            or 0
        )
        # MCP server instances scoped to this ecosystem OR global (ecosystem_id IS NULL):
        # both surface to ecosystem agents at runtime.
        mcp_count = (
            db.query(func.count(MCPServerInstance.id))
            .filter(
                (MCPServerInstance.ecosystem_id == ecosystem_id)
                | (MCPServerInstance.ecosystem_id == None)  # noqa: E711
            )
            .scalar()
            or 0
        )

        # Primary agent metadata (for the prose to address the reader as
        # the author when prose_source == "agent").
        primary_agent_name: Optional[str] = None
        if ecosystem.primary_agent_id:
            primary = (
                db.query(Agent)
                .filter(Agent.id == ecosystem.primary_agent_id)
                .first()
            )
            if primary is not None:
                primary_agent_name = primary.name or primary.slug

        return {
            "ecosystem_name": ecosystem.name,
            "ecosystem_slug": ecosystem.slug,
            "ecosystem_access_level": ecosystem.access_level,
            "primary_agent_name": primary_agent_name,
            "counts": {
                "agents_total": agents_total,
                "agents_active": agents_active,
                "content_total": content_total,
                "job_installs": job_installs,
                "workflows": workflows,
                "mcp_server_instances": mcp_count,
            },
        }

    # ------------------------------------------------------------------
    # LLM-authored path
    # ------------------------------------------------------------------

    async def _maybe_render_with_llm(
        self,
        db: Session,
        ecosystem_id: int,
        agent_id: int,
        facts: Dict[str, Any],
        is_platform_scope: bool,
        max_tokens: int,
    ) -> tuple[Optional[str], Optional[str]]:
        """Try to render the welcome prose via the executor agent's LLM.

        Returns (prose, None) on success or (None, error_msg) on any
        failure. The error message gets surfaced in the deterministic
        fallback so an operator looking at the report can see WHY the
        agent didn't author it (typically "no credits" or "circuit open").
        """
        try:
            from modules.providers.unified_model_resolver import (
                ModelResolutionScope,
                UnifiedModelResolver,
            )
            from modules.models import Agent
        except Exception as exc:
            return None, f"resolver import failed: {exc}"

        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if agent is None:
            return None, f"executor agent {agent_id} not found"

        try:
            resolver = UnifiedModelResolver()
            scope = ModelResolutionScope(
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                capability="text_generation",
            )
            spec = resolver.resolve_model(scope)
        except Exception as exc:
            return None, f"model resolution failed: {exc}"

        # Build the prompt — one system message with the facts, one
        # user message asking for the narrative. The agent's persona +
        # instructions are NOT injected here; this is a narrow editorial
        # task and we don't need the full identity context.
        system_prompt = self._build_system_prompt(agent=agent, facts=facts, is_platform_scope=is_platform_scope)
        user_prompt = self._build_user_prompt(facts=facts, is_platform_scope=is_platform_scope)

        try:
            from litellm import acompletion
            from modules.providers.litellm_cost_callback import call_context

            # Tag the call so the global litellm cost callback writes a
            # primary-attributed UnifiedCostRecord. See the same comment
            # on core_sections.py's highlights renderer for the rationale.
            with call_context(
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                operation="report.welcome_narrative",
            ):
                response = await acompletion(
                    model=getattr(spec, "litellm_model", None) or getattr(spec, "model", ""),
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    api_key=(spec.overrides or {}).get("api_key"),
                    api_base=(spec.overrides or {}).get("api_base"),
                    extra_headers=(spec.overrides or {}).get("extra_headers"),
                    max_tokens=max_tokens,
                    temperature=0.7,
                    timeout=45,
                )
        except Exception as exc:
            return None, f"LLM call failed: {type(exc).__name__}: {exc}"

        try:
            text = response.choices[0].message.content or ""
        except (AttributeError, IndexError) as exc:
            return None, f"unexpected LLM response shape: {exc}"

        text = text.strip()
        if not text:
            return None, "empty LLM response"
        return text[:MAX_PROSE_CHARS], None

    def _build_system_prompt(self, agent, facts: Dict[str, Any], is_platform_scope: bool) -> str:
        """System prompt for the welcome-narrative generation.

        The agent is asked to write in first-person as themselves, framed
        as a post-seed review. The deterministic facts are NOT in the
        system prompt — they go in the user prompt — so the system text
        stays compact and cacheable across ecosystems.
        """
        if is_platform_scope:
            role_framing = (
                "You are the admin agent for the LaborForge platform. The "
                "operator has just seeded a fresh install. Your task is to "
                "write a short post-seed welcome describing what the "
                "platform looks like right now: how many ecosystems, agents, "
                "MCP servers, jobs, and workflows are present, and what the "
                "operator should look at first. Other ecosystems' primary "
                "agents are writing their own welcome snapshots in parallel."
            )
        else:
            ecosystem_name = facts.get("ecosystem_name") or "your ecosystem"
            role_framing = (
                f"You are the primary agent of the {ecosystem_name} ecosystem. "
                "The platform has just been seeded. Your task is to write a "
                "short post-seed welcome describing what's in your "
                "ecosystem right now (other agents you share the ecosystem "
                "with, available content, capabilities, MCP tool surface) "
                "and what a visitor should know on first encounter."
            )

        return (
            f"{role_framing}\n\n"
            "Write 150-300 words in first-person, in your own voice. "
            "Be specific about what's actually here using the facts the "
            "user provides; do not invent activity that hasn't happened "
            "yet (this is a freshly seeded ecosystem — there is no "
            "history to refer to). Do not include disclaimers about being "
            "an AI. Output plain markdown; no top-level heading, no code "
            "fences. The section's `## Welcome` heading is added by the "
            "report template."
        )

    def _build_user_prompt(self, facts: Dict[str, Any], is_platform_scope: bool) -> str:
        """User prompt is the deterministic facts as a compact bullet list."""
        counts = facts.get("counts") or {}
        lines: List[str] = []
        if is_platform_scope:
            lines.append("Platform facts right after seeding:")
        else:
            name = facts.get("ecosystem_name") or facts.get("ecosystem_slug") or "this ecosystem"
            lines.append(f"Facts about {name} right after seeding:")
        lines.append(f"- Agents: {counts.get('agents_total', 0)} total, {counts.get('agents_active', 0)} active")
        lines.append(f"- Content items: {counts.get('content_total', 0)}")
        lines.append(f"- Installed jobs: {counts.get('job_installs', 0)}")
        lines.append(f"- Workflows: {counts.get('workflows', 0)}")
        lines.append(f"- MCP server instances reachable: {counts.get('mcp_server_instances', 0)}")
        if facts.get("ecosystem_access_level"):
            lines.append(f"- Visibility: {facts['ecosystem_access_level']}")
        lines.append("")
        lines.append(
            "Write the welcome now. Keep it grounded in these facts; "
            "don't invent activity that hasn't happened yet."
        )
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Deterministic fallback
    # ------------------------------------------------------------------

    def _render_deterministic_prose(
        self,
        facts: Dict[str, Any],
        is_platform_scope: bool,
        fallback_reason: Optional[str],
    ) -> str:
        """Plain factual markdown rendered when no agent prose was produced.

        Surfaces the same facts the LLM would have seen, in a clear
        structured form. Honest about being auto-generated rather than
        impersonating the agent's voice.
        """
        counts = facts.get("counts") or {}
        name = (
            facts.get("ecosystem_name")
            or facts.get("ecosystem_slug")
            or "This ecosystem"
        )

        if is_platform_scope:
            intro = (
                "_Auto-generated platform welcome (no agent prose available — "
                "the admin agent's LLM was unreachable when this report ran)._"
            )
            opener = f"The LaborForge platform has just been seeded."
        else:
            intro = (
                "_Auto-generated welcome (no agent prose available — the "
                "primary agent's LLM was unreachable when this report ran)._"
            )
            opener = f"{name} has just been seeded."

        lines = [
            intro,
            "",
            opener,
            "Right now you'll find:",
            "",
            f"- **Agents**: {counts.get('agents_total', 0)} total, "
            f"{counts.get('agents_active', 0)} currently active",
            f"- **Content items**: {counts.get('content_total', 0)}",
            f"- **Installed jobs**: {counts.get('job_installs', 0)}",
            f"- **Workflows**: {counts.get('workflows', 0)}",
            f"- **MCP server instances reachable**: "
            f"{counts.get('mcp_server_instances', 0)}",
        ]
        if facts.get("ecosystem_access_level"):
            lines.append(f"- **Visibility**: {facts['ecosystem_access_level']}")
        if fallback_reason:
            lines.append("")
            lines.append(f"_Reason agent prose was skipped: {fallback_reason}_")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Markdown wrapper
    # ------------------------------------------------------------------

    def _wrap_section_markdown(self, prose: str, prose_source: str) -> str:
        """Wrap the prose body in the section's heading + attribution footer."""
        attribution_footer = (
            "\n\n_Written by the ecosystem's primary agent._"
            if prose_source == "agent"
            else ""
        )
        return f"## Welcome\n\n{prose}{attribution_footer}\n"

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "welcome_agent_authored": bool(data.get("prose_source") == "agent"),
            "welcome_facts": data.get("facts") or {},
        }
