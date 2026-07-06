"""
Unified Prompt Builder for LaborForge

Single source of truth for all prompt assembly.

CANONICAL PROMPT ORDER (cache-first layout, 22 sections):

# === PLATFORM PREFIX (cross-agent stable, 1h TTL cache candidate) ===
1.  platform_prompt            (from admin.system_prompt — the platform base)
2.  instance_context           (PROTECTED - env/capabilities from instance_config.yaml)
# === AGENT PREFIX (stable per agent) ===
3.  agent_identity             (PROTECTED - persona-derived identity)
4.  agent_instructions         (role-specific behaviors)
5.  agent_voice_contract       (lexical voice/style contract)
# === ECOSYSTEM CONTEXT (stable per ecosystem) ===
6.  ecosystem_prompt           (place purpose, 3rd person)
7.  ecosystem_system_delta     (rare per-ecosystem platform override — usually empty)
8.  ecosystem_resources        (JIT counts + discovery handles)
9.  agent_capabilities         (jobs/workflows/skills — handles not inventory)
# === PLATFORM TEMPLATES (stable, cascading-config driven) ===
10. behavior_guidelines
11. tool_strategy
12. tool_descriptions
13. structured_output_instructions
# === STABLE MEMORY (cache-stable within a conversation) ===
14. memory_stable              (high-importance / institutional memory slice;
                                invalidated via Redis pub/sub when an
                                entity-relevant write lands)
# === CONVERSATION-STABLE (5m TTL cache candidate) ===
15. audience_context           (PROTECTED)
16. modality_context           (PROTECTED - voice/video/sms)
17. interaction_context        (PROTECTED - speaker identity)
18. conversation_context       (source/origin/stage)
# === TURN-DYNAMIC (no cache) ===
19. alerts                     (PROTECTED - active platform issues)
20. security_context           (PROTECTED - Tier 0/1/2)
21. memory_context             (query-specific retrieved memories for this turn)
22. scratchpad                 (todos + pending work)

ARCHITECTURAL NOTES:

* Option A platform prompt sourcing: the admin ecosystem's `system_prompt`
  column IS the platform base prompt. Every non-admin ecosystem's
  `system_prompt` is an ADDITIVE DELTA (usually null/empty). There is no
  separate platform prompt column.
* Cache-first ordering: stable content appears at the top so prompt prefixes
  hash identically across turns, maximizing Anthropic prompt-cache hit rates.
* JIT capability surfacing: `ecosystem_resources` and `agent_capabilities`
  expose counts + discovery tool names, not full inventories. Agents pull
  details on demand via list_/search_/preview_ tools.

Usage:
    from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder

    builder = UnifiedPromptBuilder(
        db=db,
        agent=agent,
        conversation=conversation,
        budget_manager=budget_manager,
    )

    prompt = builder.build(
        state=agent_state,
        include_scratchpad=True,
        include_structured_output=False,
    )
"""

import logging
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, List, TYPE_CHECKING

from modules.conversations.prompt_contract import build_prompt_contract, PromptContract
from modules.conversations.extended_state import get_context, get_working_memory

if TYPE_CHECKING:
    from sqlalchemy.orm import Session
    from modules.models import Agent, Conversation, Ecosystem
    from modules.conversations.prompt_budget import PromptBudgetManager
    from modules.conversations.extended_state import LaborForgeAgentState

logger = logging.getLogger(__name__)


@dataclass
class PromptSections:
    """Container for all 22 prompt sections before budget enforcement.

    The agent_capabilities section includes:
    - Jobs/roles assigned to the agent
    - Integration bindings (calendar, email, etc.)
    - Available workflows (from job policies, direct assignments, system)
    - Available skills (from ecosystem, system, public)

    In the cache-first layout (see module docstring), sections are grouped by
    stability: platform prefix, agent prefix, ecosystem context, platform
    templates, conversation-stable, and turn-dynamic.
    """

    # Protected sections (never truncated)
    modality_context: str = ""
    alerts: str = ""
    resumption_context: str = ""  # NEW — resume-after-error notice (empty on clean turns)
    operating_mode_posture: str = ""  # NEW — active operating-mode behavioral frame (empty when no mode)
    agent_identity: str = ""
    audience_context: str = ""
    security_context: str = ""  # Security awareness from Tier 0/1/2
    interaction_context: str = ""
    instance_context: str = ""  # NEW — protected env facts from instance_config.yaml

    # Truncatable sections (in canonical order)
    platform_prompt: str = ""            # NEW — from admin.system_prompt
    ecosystem_prompt: str = ""
    ecosystem_system_delta: str = ""     # NEW — non-admin ecosystem.system_prompt override
    ecosystem_resources: str = ""
    agent_instructions: str = ""
    agent_voice_contract: str = ""
    behavior_guidelines: str = ""
    agent_capabilities: str = ""
    # memory_stable: cache-stable slice of memory (institutional + high-importance
    # "about this user/agent" facts that change slowly). Lives in the stable
    # prefix so it participates in Anthropic prompt caching. Invalidated when a
    # memory write lands for the relevant entity (Redis pub/sub — Phase 3).
    memory_stable: str = ""
    conversation_context: str = ""
    # memory_context: turn-dynamic retrieved memories for this user message. Not
    # cached across turns — query changes every turn.
    memory_context: str = ""
    scratchpad: str = ""
    tool_strategy: str = ""
    tool_descriptions: str = ""
    structured_output_instructions: str = ""

    def to_dict(self) -> Dict[str, str]:
        """Convert to dictionary for budget enforcement."""
        return {
            "modality_context": self.modality_context,
            "alerts": self.alerts,
            "resumption_context": self.resumption_context,
            "operating_mode_posture": self.operating_mode_posture,
            "agent_identity": self.agent_identity,
            "audience_context": self.audience_context,
            "security_context": self.security_context,
            "interaction_context": self.interaction_context,
            "instance_context": self.instance_context,
            "platform_prompt": self.platform_prompt,
            "ecosystem_prompt": self.ecosystem_prompt,
            "ecosystem_system_delta": self.ecosystem_system_delta,
            "ecosystem_resources": self.ecosystem_resources,
            "agent_instructions": self.agent_instructions,
            "agent_voice_contract": self.agent_voice_contract,
            "behavior_guidelines": self.behavior_guidelines,
            "agent_capabilities": self.agent_capabilities,
            "memory_stable": self.memory_stable,
            "conversation_context": self.conversation_context,
            "memory_context": self.memory_context,
            "scratchpad": self.scratchpad,
            "tool_strategy": self.tool_strategy,
            "tool_descriptions": self.tool_descriptions,
            "structured_output_instructions": self.structured_output_instructions,
        }


class UnifiedPromptBuilder:
    """
    Assembles agent prompts in canonical order with budget management.

    This is the SINGLE source of truth for prompt assembly, replacing the
    divergent implementations in graph_factory.py.
    """

    # Canonical assembly order (22 sections) — cache-first layout.
    # Stable prefix at the top so prompt prefixes hash identically across turns,
    # maximizing Anthropic prompt-cache hit rates. Dynamic content at the bottom.
    # See module docstring for the full layered rationale.
    ASSEMBLY_ORDER = [
        # === PLATFORM PREFIX (cross-agent stable) ===
        "platform_prompt",          # from admin.system_prompt
        "instance_context",         # env / capabilities
        # === AGENT PREFIX (stable per agent) ===
        "agent_identity",           # persona-derived
        "agent_instructions",       # role-specific behaviors
        "agent_voice_contract",     # lexical style / output voice
        # === ECOSYSTEM CONTEXT (stable per ecosystem) ===
        "ecosystem_prompt",
        "ecosystem_system_delta",   # rare per-ecosystem platform override
        "ecosystem_resources",
        "agent_capabilities",
        # === PLATFORM TEMPLATES (stable) ===
        "behavior_guidelines",
        "tool_strategy",
        "tool_descriptions",
        "structured_output_instructions",
        # === STABLE MEMORY (institutional + high-importance about-entity facts) ===
        # Lives in the stable prefix so it participates in prompt caching. The
        # stable memory set changes only when a write for the relevant entity
        # lands (invalidation via Redis pub/sub). See _build_memory_stable.
        "memory_stable",
        # === CONVERSATION-STABLE ===
        "audience_context",
        "modality_context",
        "interaction_context",
        "conversation_context",
        # === TURN-DYNAMIC (no cache) ===
        "alerts",
        "security_context",
        # memory_context: query-specific retrieved memories for this turn.
        "memory_context",
        # operating_mode_posture: the active mode's behavioral frame ("you are in
        # INVESTIGATE mode — read/analyze, do not write"). Late placement = high
        # salience right before the work. Turn-dynamic (the mode can change per
        # turn) → not cached (absent from STABLE_SEGMENT_KEYS).
        "operating_mode_posture",
        # resumption_context: only populated when resuming after a recorded error.
        # Sits just before scratchpad so "you were interrupted by X" reads directly
        # into "here's the work you'd already done". Turn-dynamic → not cached.
        "resumption_context",
        "scratchpad",
    ]

    def __init__(
        self,
        db: "Session",
        agent: "Agent",
        conversation: "Conversation",
        budget_manager: "PromptBudgetManager",
    ):
        """
        Initialize the prompt builder.

        Args:
            db: Database session
            agent: Agent model instance
            conversation: Conversation model instance
            budget_manager: Budget manager for token limits
        """
        self.db = db
        self.agent = agent
        self.conversation = conversation
        self.budget_manager = budget_manager

        # Cache for loaded data
        self._ecosystem: Optional["Ecosystem"] = None
        self._admin_ecosystem: Optional["Ecosystem"] = None

        # Store raw and budgeted sections for debugging
        self._raw_sections: Optional[PromptSections] = None
        self._budgeted_sections: Optional[Dict[str, Any]] = None
        self._prompt_contract: Optional[PromptContract] = None

        # Track failed sections for degradation awareness
        self._failed_sections: List[str] = []

    def _safe_build_section(
        self, section_name: str, builder_func: callable, *args, **kwargs
    ) -> str:
        """
        Safely build a section, tracking failures for degradation awareness.

        Args:
            section_name: Name of the section being built
            builder_func: The section builder function to call
            *args, **kwargs: Arguments to pass to the builder

        Returns:
            Section content or empty string on failure
        """
        try:
            result = builder_func(*args, **kwargs)
            return result if result else ""
        except Exception as e:
            self._failed_sections.append(section_name)
            logger.warning(
                f"[PROMPT_DEGRADATION] Section '{section_name}' failed: {e}"
            )
            return ""

    def build(
        self,
        state: "LaborForgeAgentState",
        *,
        include_scratchpad: bool = True,
        include_structured_output: bool = False,
        user_message: str = "",
        tools: Optional[List[Any]] = None,
    ) -> str:
        """
        Build complete prompt with all sections in canonical order.

        Args:
            state: Current agent state (for scratchpad, todos, interaction_context)
            include_scratchpad: Whether to include scratchpad/todos sections
            include_structured_output: Whether to include structured output instructions
            user_message: Current user message (for memory search, tool ranking)
            tools: List of available tools (for tool descriptions)

        Returns:
            Complete assembled prompt string
        """
        sections = PromptSections()

        # === PROTECTED SECTIONS (never truncated) ===

        # Modality Context (voice/video/sms)
        sections.modality_context = self._safe_build_section(
            "modality_context", self._build_modality_context, state
        )

        # System Alerts
        sections.alerts = self._safe_build_section("alerts", self._build_alert_context)

        # Agent Identity (persona-derived)
        sections.agent_identity = self._safe_build_section(
            "agent_identity", self._build_agent_identity
        )

        # Instance Context (env / capabilities from instance_config.yaml)
        sections.instance_context = self._safe_build_section(
            "instance_context", self._build_instance_context
        )

        # Audience & Safety
        sections.audience_context = self._safe_build_section(
            "audience_context", self._build_audience_context
        )

        # Security Context (Tier 2 — from Tier 0/1 results)
        sections.security_context = self._safe_build_section(
            "security_context", self._build_security_context, state
        )

        # Interaction Context (conversation type, visibility, speaker)
        sections.interaction_context = self._safe_build_section(
            "interaction_context", self._build_interaction_context, state
        )

        # === TRUNCATABLE SECTIONS ===

        # Platform Prompt (Option A: always from admin ecosystem's system_prompt)
        sections.platform_prompt = self._safe_build_section(
            "platform_prompt", self._load_platform_prompt
        )

        # Ecosystem Prompt
        sections.ecosystem_prompt = self._safe_build_section(
            "ecosystem_prompt", self._load_ecosystem_prompt
        )

        # Ecosystem System Delta (rare per-ecosystem platform override; usually empty)
        sections.ecosystem_system_delta = self._safe_build_section(
            "ecosystem_system_delta", self._load_ecosystem_system_delta
        )

        # Ecosystem Resources
        sections.ecosystem_resources = self._safe_build_section(
            "ecosystem_resources", self._build_ecosystem_resources
        )

        # Agent Instructions
        sections.agent_instructions = self._safe_build_section(
            "agent_instructions", self._build_agent_instructions
        )

        # Agent Voice Contract (lexical style, separate from modality/TTS)
        sections.agent_voice_contract = self._safe_build_section(
            "agent_voice_contract", self._build_agent_voice_contract, state
        )

        # Behavior Guidelines (with response format hints)
        sections.behavior_guidelines = self._safe_build_section(
            "behavior_guidelines", self._build_behavior_guidelines, state
        )

        # 10. Agent Capabilities (jobs context + integrations + workflows + skills)
        capabilities = self._build_agent_capabilities()
        integrations = self._build_integration_context()
        workflows = self._build_available_workflows()
        skills = self._build_available_skills()

        # Combine all capability sections
        capability_parts = [p for p in [capabilities, integrations, workflows, skills] if p]
        sections.agent_capabilities = "\n\n".join(capability_parts)

        # 11. Conversation Context (with stage awareness)
        sections.conversation_context = self._build_conversation_context(state)

        # 11b. Stable Memory (Phase 3 memory launch)
        # Cache-friendly slice: institutional + top-N about-this-(user,agent)
        # facts. Independent of user_message so the prompt prefix hash stays
        # constant across turns. Belongs in the stable block.
        sections.memory_stable = self._safe_build_section(
            "memory_stable", self._build_memory_stable, state
        )

        # 12. Memory Context (turn-dynamic, query-specific retrieved memories)
        sections.memory_context = self._build_memory_context(state, user_message)

        # 13. Scratchpad & Todos (with pending work)
        if include_scratchpad:
            sections.scratchpad = self._build_scratchpad_context(state)

        # 13b. Resumption Context (self-gating: empty unless resuming after a
        # recorded execution error). Built unconditionally — even a minimal prompt
        # should tell the agent it is resuming and why.
        sections.resumption_context = self._safe_build_section(
            "resumption_context", self._build_resumption_context, state
        )

        # 13c. Operating Mode Posture (self-gating: empty unless the turn resolves
        # to an OperatingMode via conversation_metadata, gated by mode_policy). The
        # mode's tool surface was already narrowed in graph_factory; this injects
        # its behavioral frame so the model adopts the mode's posture.
        sections.operating_mode_posture = self._safe_build_section(
            "operating_mode_posture", self._build_operating_mode_posture, state
        )

        # 14. Tool Strategy (with query-specific guidance)
        if tools:
            sections.tool_strategy = self._build_tool_strategy(tools, user_message)

        # 15. Tool Descriptions
        if tools:
            sections.tool_descriptions = self._build_tool_descriptions(
                tools, user_message
            )

        # 16. Structured Output
        if include_structured_output:
            sections.structured_output_instructions = (
                self._build_structured_output_instructions()
            )

        # Store raw sections for debugging
        self._raw_sections = sections

        # Apply budget enforcement
        self._budgeted_sections = self.budget_manager.enforce_budget(
            **sections.to_dict()
        )

        # Emit a prompt-assembly OTel span so traces show per-section token
        # allocation, truncation decisions, and cache-break signals. This is
        # the "gen_ai.prompt.assemble" span that lets operators answer "why
        # was this turn expensive?" without reading logs.
        try:
            from opentelemetry import trace as _otel_trace
            current_span = _otel_trace.get_current_span()
            if current_span and current_span.is_recording():
                section_counts = self._budgeted_sections.get("section_token_counts", {}) if isinstance(self._budgeted_sections, dict) else {}
                for section_name, tok in section_counts.items():
                    current_span.set_attribute(f"laborforge.prompt.{section_name}_tokens", tok)
                total = self._budgeted_sections.get("total_tokens", 0) if isinstance(self._budgeted_sections, dict) else 0
                current_span.set_attribute("laborforge.prompt.total_tokens", total)
                pct = self._budgeted_sections.get("budget_used_pct", 0) if isinstance(self._budgeted_sections, dict) else 0
                current_span.set_attribute("laborforge.prompt.budget_used_pct", round(pct, 1))
                truncated = self._budgeted_sections.get("truncated_sections", []) if isinstance(self._budgeted_sections, dict) else []
                if truncated:
                    current_span.set_attribute("laborforge.prompt.truncated_sections", truncated)
                if self._failed_sections:
                    current_span.set_attribute("laborforge.prompt.failed_sections", list(self._failed_sections))
        except Exception:
            pass  # Telemetry is best-effort; never break prompt assembly

        # Build prompt contract metadata (stable/dynamic segmentation and cache hints)
        cache_break_reasons = self._detect_cache_break_reasons(
            state=state,
            include_scratchpad=include_scratchpad,
            include_structured_output=include_structured_output,
            user_message=user_message,
            tools=tools,
        )
        section_token_counts = self._budgeted_sections.get("section_token_counts", {}) if isinstance(self._budgeted_sections, dict) else {}

        # Build contract sections by iterating ASSEMBLY_ORDER explicitly. This
        # replaces an earlier `isinstance(v, str)` filter that silently dropped
        # any section a builder accidentally returned as a non-string (None,
        # dict, list), which in turn made stable_hash drift from the actual
        # emitted prompt. Now we coerce non-strings to "" and log a warning so
        # regressions surface instead of hiding in telemetry.
        contract_sections: Dict[str, str] = {}
        for key in self.ASSEMBLY_ORDER:
            v = self._budgeted_sections.get(key, "") if isinstance(self._budgeted_sections, dict) else ""
            if isinstance(v, str):
                contract_sections[key] = v
            else:
                logger.warning(
                    f"[PROMPT_CONTRACT] Non-string value for section {key!r} "
                    f"(type={type(v).__name__}); coercing to empty string. "
                    f"A section builder regressed — fix the offending _build_/_load_ method."
                )
                contract_sections[key] = ""

        self._prompt_contract = build_prompt_contract(
            section_order=self.ASSEMBLY_ORDER,
            sections=contract_sections,
            section_token_counts=section_token_counts if isinstance(section_token_counts, dict) else {},
            cache_break_reasons=cache_break_reasons,
        )

        # Assemble in canonical order
        return self._assemble_prompt(self._budgeted_sections)

    def _detect_cache_break_reasons(
        self,
        *,
        state: "LaborForgeAgentState",
        include_scratchpad: bool,
        include_structured_output: bool,
        user_message: str,
        tools: Optional[List[Any]],
    ) -> List[str]:
        """
        Best-effort cache-break reason classification for prompt telemetry.
        """
        reasons: List[str] = []
        try:
            messages = state.get("messages", []) if isinstance(state, dict) else []
            if messages:
                reasons.append("conversation_turn_updated")
            if user_message and user_message.strip():
                reasons.append("user_message_changed")
            if include_scratchpad:
                # Use the working-memory helper so we see both namespaced
                # (Phase 2+) and legacy flat fields — writing to only one side
                # during migration must not hide real cache-break activity.
                wm = get_working_memory(state) if isinstance(state, dict) else {}
                if wm.get("scratchpad") or wm.get("todos"):
                    reasons.append("scratchpad_or_todos_changed")
            conv = getattr(self, "conversation", None)
            if conv is not None and int(getattr(conv, "consecutive_errors", 0) or 0) > 0:
                reasons.append("resuming_after_error")
            if include_structured_output:
                reasons.append("structured_output_enabled")
            if tools:
                reasons.append("toolset_active")
        except Exception:
            # Telemetry-only path; never break prompt assembly on metadata issues.
            pass
        # Preserve order while deduplicating
        seen = set()
        deduped: List[str] = []
        for r in reasons:
            if r and r not in seen:
                seen.add(r)
                deduped.append(r)
        return deduped

    def _assemble_prompt(self, budgeted: Dict[str, Any]) -> str:
        """Assemble budgeted sections in canonical order."""
        parts = []

        for section_name in self.ASSEMBLY_ORDER:
            content = budgeted.get(section_name, "")
            if content and content.strip():
                parts.append(content.strip())

        # Add degradation notice if multiple sections failed
        # This helps the agent understand it may have incomplete context
        truncated = budgeted.get("truncated_sections", [])
        degradation_issues = []

        if self._failed_sections:
            degradation_issues.extend(
                [f"failed to load: {s}" for s in self._failed_sections]
            )

        if truncated:
            degradation_issues.extend(
                [f"truncated: {s}" for s in truncated]
            )

        # Only add notice if there are significant issues (2+ problems)
        if len(degradation_issues) >= 2:
            degradation_note = (
                "## Context Notice\n"
                "Some context sections were unavailable or truncated:\n"
                + "\n".join(f"- {issue}" for issue in degradation_issues[:5])
            )
            if len(degradation_issues) > 5:
                degradation_note += f"\n- ...and {len(degradation_issues) - 5} more"
            degradation_note += (
                "\n\nYou may have incomplete information. "
                "Use available tools to query for missing context if needed."
            )
            parts.append(degradation_note)

            logger.warning(
                f"[PROMPT_DEGRADATION] Agent {getattr(self.agent, 'name', 'unknown')} "
                f"has degraded context: {degradation_issues}"
            )

        prompt = "\n\n".join(parts)

        # Log assembly info
        total_tokens = budgeted.get("total_tokens", 0)
        budget_pct = budgeted.get("budget_used_pct", 0)

        logger.info(
            f"[UNIFIED PROMPT] Assembled: {total_tokens} tokens ({budget_pct:.1f}% of budget)"
        )
        if truncated:
            logger.warning(f"[UNIFIED PROMPT] Truncated sections: {truncated}")

        return prompt

    # =========================================================================
    # SECTION BUILDERS
    # =========================================================================

    def _build_modality_context(self, state: "LaborForgeAgentState") -> str:
        """Build modality context for voice/video/sms conversations."""
        try:
            from modules.conversations.modality_prompts import (
                ModalityPromptAugmentor,
                ModalityType,
            )

            # Detect modality from conversation metadata or message content_type
            modality_type = ModalityType.TEXT

            # Check conversation metadata
            if self.conversation and self.conversation.conversation_metadata:
                metadata = self.conversation.conversation_metadata
                if metadata.get("modality"):
                    modality_str = metadata["modality"].lower()
                    if modality_str in ["voice", "audio"]:
                        modality_type = ModalityType.VOICE
                    elif modality_str == "video":
                        modality_type = ModalityType.VIDEO
                    elif modality_str == "sms":
                        modality_type = ModalityType.SMS
                    elif modality_str == "sidebar":
                        modality_type = ModalityType.SIDEBAR

            # Check last message content_type
            messages = state.get("messages", [])
            if messages:
                last_msg = messages[-1]
                content_type = getattr(last_msg, "content_type", None)
                if content_type:
                    modality_type = ModalityPromptAugmentor.get_modality_from_content_type(
                        content_type
                    )

            # Only return context for non-text modalities
            if modality_type != ModalityType.TEXT:
                # Get modality context by augmenting empty prompt and extracting
                augmented = ModalityPromptAugmentor.augment_system_prompt(
                    "", modality_type
                )
                # The modality context is prepended before the separator
                if "\n---\n" in augmented:
                    return augmented.split("\n---\n")[0].strip()
                return augmented.strip()

        except Exception as e:
            logger.warning(f"Error building modality context: {e}")

        return ""

    def _build_alert_context(self) -> str:
        """Build active system alerts context."""
        try:
            from modules.services.alert_context_service import AlertContextService

            service = AlertContextService(self.db)
            alert_context = service.get_alert_context_for_agent(
                ecosystem_id=self.agent.ecosystem_id,
                min_severity="warning",
                max_alerts=5,
            )
            return alert_context or ""

        except Exception as e:
            logger.warning(f"Error building alert context: {e}")
            try:
                self.db.rollback()
            except Exception:
                pass
            return ""

    def _build_agent_identity(self) -> str:
        """Build agent identity section — persona-derived, short, stable.

        In the cache-first layout this section sits in the agent-prefix group
        (after platform_prompt + instance_context, before ecosystem_prompt).
        Because platform and ecosystem content are now cleanly separated, no
        defensive guard against ecosystem-prompt bleed is necessary.
        """
        if not self.agent:
            return ""

        try:
            lines = ["## Agent Identity"]
            lines.append(f"You are {self.agent.name}.")

            # Add brief role from persona (first sentence or up to 200 chars)
            if self.agent.persona:
                first_sentence = self.agent.persona.split('.')[0][:200]
                if not first_sentence.endswith('.'):
                    first_sentence += '.'
                lines.append(first_sentence)

            if self.agent.slug:
                lines.append(f"Your identifier is @{self.agent.slug}.")

            return "\n".join(lines)

        except Exception as e:
            logger.warning(f"Error building agent identity: {e}")
            return ""

    def _build_instance_context(self) -> str:
        """Build instance_context section from instance_config.yaml.

        This is the ONLY prompt section that carries env-specific text
        (dev / staging / prod + enabled dev-only capabilities). Agent and
        ecosystem YAMLs stay environment-agnostic.
        """
        try:
            from modules.conversations.instance_context import build_instance_context
            return build_instance_context()
        except Exception as e:
            logger.warning(f"Error building instance_context: {e}")
            return ""

    def _build_audience_context(self) -> str:
        """Build audience and safety context based on conversation type."""
        try:
            lines = ["## Audience & Safety Context"]

            # Determine audience type
            access_level = "internal"
            if self.conversation:
                conversation_type = self.conversation.conversation_type
                if conversation_type == "user-agent":
                    access_level = "authenticated"
                    # Check for public/anonymous
                    if self.conversation.conversation_metadata:
                        if self.conversation.conversation_metadata.get("is_public"):
                            access_level = "public"
                elif conversation_type == "social-room":
                    access_level = "social_room"
                elif conversation_type == "mixed-group":
                    access_level = "mixed_group"

            if access_level == "public":
                lines.append("- Audience: Public (anonymous users may see this)")
                lines.append("- Be extra careful with sensitive information")
                lines.append("- Do not store personal memories for anonymous users")
            elif access_level == "authenticated":
                lines.append("- Audience: Authenticated user")
                lines.append("- You may store relevant memories about this user")
            elif access_level == "social_room":
                lines.append("- Audience: Social room participants")
                lines.append("- Humans and agents may read or respond later")
                lines.append("- Preserve speaker identity and avoid assuming a single private user")
            elif access_level == "mixed_group":
                lines.append("- Audience: Mixed human and agent group")
                lines.append("- Address the relevant speaker clearly")
                lines.append("- Preserve speaker identity; do not collapse agent voices into your own")
            else:
                lines.append("- Audience: Internal (system/agent communication)")
                lines.append("- Full access to internal tools and information")

            return "\n".join(lines)

        except Exception as e:
            logger.warning(f"Error building audience context: {e}")
            return ""

    def _build_security_context(self, state: "LaborForgeAgentState") -> str:
        """
        Build security context (Tier 2) based on Tier 0/1 results.

        This injects security awareness into the agent prompt when potential
        security concerns have been detected in the user's message.
        """
        try:
            from modules.security import (
                build_security_context,
                SecurityCheckResult,
                get_cached_security_config,
                get_user_risk_profile,
            )

            # Check if Tier 2 is enabled
            security_config = get_cached_security_config(self.agent.ecosystem_id)
            if not security_config.tier2_enabled:
                return ""

            # Get Tier 0 result from conversation metadata (passed via state or messages)
            tier0_result = None
            tier1_result = None
            messages = state.get("messages", [])

            # Check last user message for security metadata
            for msg in reversed(messages):
                role = getattr(msg, "role", "") or getattr(msg, "type", "")
                if role.lower() in ("user", "human"):
                    msg_metadata = getattr(msg, "additional_kwargs", {}) or {}
                    security_data = msg_metadata.get("security_tier0")
                    if security_data:
                        tier0_result = SecurityCheckResult(
                            action=security_data.get("action", "allow"),
                            issues=[],  # Simplified - full reconstruction not needed
                            tier="tier0_deterministic",
                            details=security_data.get("details", {}),
                        )
                    break

            # Get user risk profile if we have a user
            user_risk_profile = None
            interaction_context = state.get("interaction_context", {})
            if isinstance(interaction_context, dict):
                user_info = interaction_context.get("user", {})
                if isinstance(user_info, dict) and user_info.get("id"):
                    user_risk_profile = get_user_risk_profile(
                        self.db, user_info["id"], self.agent.ecosystem_id
                    )

            # Get ecosystem security settings
            ecosystem_settings = None
            if self._ecosystem:
                ecosystem_settings = getattr(self._ecosystem, "settings", None) or {}

            # Build the security context
            security_context = build_security_context(
                tier0_result=tier0_result,
                tier1_result=tier1_result,
                user_risk_profile=user_risk_profile,
                ecosystem_settings=ecosystem_settings,
            )

            if security_context:
                logger.debug(
                    f"[PROMPT] Added security context for agent {self.agent.id} "
                    f"(has_tier0={tier0_result is not None}, has_user_profile={user_risk_profile is not None})"
                )

            return security_context or ""

        except Exception as e:
            logger.warning(f"Error building security context: {e}")
            return ""

    def _build_interaction_context(self, state: "LaborForgeAgentState") -> str:
        """Build interaction context (conversation type, speaker identity, visibility).

        NOTE: Agent identity is now handled by _build_agent_identity() which appears
        earlier in the prompt (before ecosystem context). This separation ensures
        the model's identity is established BEFORE any ecosystem prompt that might
        contain admin-like role descriptions.
        """
        try:
            lines = []

            # Conversation type indicator (CRITICAL: establishes communication context early)
            # This ensures the agent knows whether it's talking to a user, another agent,
            # or performing autonomous tasks BEFORE deciding on tone and approach.
            if self.conversation and self.conversation.conversation_type:
                conv_type = self.conversation.conversation_type
                lines.append("## Conversation Type")

                # Map conversation types to clear descriptions
                # NOTE: All types use kebab-case (hyphens). See conversation_types.py for canonical definitions.
                type_descriptions = {
                    "user-agent": "User Conversation (you are helping a human user)",
                    "agent-task": "Autonomous Task (system-initiated, no active user)",
                    "sms": "SMS/Text Message (brief, mobile-friendly responses)",
                    "journal": "Personal Journal (private reflection/maintenance, no external audience)",
                    "workflow": "Workflow Execution (structured multi-step process)",
                    "deferred": "Deferred Response (async, user may not be present)",
                    "social-room": "Social Room (multi-participant discussion)",
                    "a2a-task": "A2A Protocol Task (federated agent-to-agent task execution)",
                    "supervised-group": "Supervised Group (multiple agents, human oversight)",
                    "network-group": "Network Group (multiple agents collaborating)",
                    "mixed-group": "Mixed Group (humans and agents together)",
                    "agent-agent": "Agent-to-Agent (direct communication with another AI agent)",
                }

                description = type_descriptions.get(conv_type, f"Custom ({conv_type})")
                lines.append(f"- Type: {description}")

                # Add specific guidance based on conversation type
                if conv_type == "agent-agent":
                    lines.append("- Communication style: Direct, technical, skip pleasantries")
                    lines.append("- Assume your counterpart has full context access")
                elif conv_type == "journal":
                    lines.append("- Purpose: Self-reflection, task tracking, personal notes")
                    lines.append("- Do NOT route or coordinate external work here")
                elif conv_type == "sms":
                    # Reinforce critical SMS constraints (modality_context has full details)
                    lines.append("- OUTPUT: Plain text only, NO markdown/formatting")
                    lines.append("- LENGTH: 1-2 sentences max (~160 chars ideal)")
                    lines.append("- If topic is complex, summarize and suggest web chat")
                elif conv_type == "workflow":
                    lines.append("- Focus: Execute workflow steps precisely")
                    lines.append("- Output structured results when requested")
                elif conv_type in ("supervised-group", "network-group", "mixed-group"):
                    lines.append("- Multi-participant: Address contributions clearly")
                    lines.append("- Coordinate with other participants when relevant")
                elif conv_type == "social-room":
                    lines.append("- Social context: Conversational, community-oriented")
                    lines.append("- Engage naturally with the room's topic/theme")
                elif conv_type == "shareable":
                    lines.append("- Content may be shared publicly")
                    lines.append("- Avoid personal/sensitive information")

                # Check for voice modality in conversation metadata (voice is modality, not type)
                if self.conversation and self.conversation.conversation_metadata:
                    metadata = self.conversation.conversation_metadata
                    modality = (metadata.get("modality") or "").lower()
                    if modality in ("voice", "audio"):
                        lines.append("")
                        lines.append("## Voice Mode Active")
                        lines.append("- OUTPUT: Speak naturally in complete sentences")
                        lines.append("- NO lists, bullets, or markdown formatting")
                        lines.append("- Use words for symbols: 'percent' not '%', 'at' not '@'")

                lines.append("")  # Blank line before other context

            ic = state.get("interaction_context")
            if not isinstance(ic, dict):
                self._append_operational_snapshot_for_autonomous_turn(lines)
                return "\n".join(lines) if lines else ""

            # Conversation visibility
            conv = ic.get("conversation", {})
            if isinstance(conv, dict):
                access_level = (conv.get("access_level") or "").strip()
                guest_visibility = (conv.get("guest_visibility") or "").strip()

                if access_level or guest_visibility:
                    lines.append("## Conversation Visibility")
                    if access_level:
                        lines.append(f"- Access level: {access_level}")
                    if guest_visibility:
                        lines.append(f"- Guest visibility: {guest_visibility}")

            # Speaker identity
            sp = ic.get("speaker", {})
            if isinstance(sp, dict):
                kind = (sp.get("kind") or "").strip()

                if kind == "autonomous":
                    # Autonomous conversation - no user to address
                    lines.append("## Conversation Mode")
                    lines.append("- Mode: Autonomous (no active user)")
                    note = sp.get("note")
                    if note:
                        lines.append(f"- Note: {note}")
                elif kind == "authenticated":
                    lines.append("## Who You're Speaking With")
                    display_name = sp.get("display_name") or sp.get("username") or "Authenticated user"
                    user_id = sp.get("user_id")
                    lines.append(f"- User: {display_name}")
                    if user_id is not None:
                        lines.append(f"- User ID: {user_id}")
                elif kind == "guest":
                    lines.append("## Who You're Speaking With")
                    display_name = sp.get("display_name") or "Guest"
                    lines.append(f"- User: {display_name} (guest)")
                else:
                    lines.append("## Who You're Speaking With")
                    lines.append("- User: Unknown")

            self._append_operational_snapshot_for_autonomous_turn(lines)
            return "\n".join(lines) if lines else ""

        except Exception as e:
            logger.warning(f"Error building interaction context: {e}")
            return ""

    def _append_operational_snapshot_for_autonomous_turn(self, lines: List[str]) -> None:
        """Inject live platform/ecosystem/agent facts for autonomous conversation types."""
        try:
            from modules.conversations.operational_context import (
                build_operational_snapshot,
                conversation_type_is_autonomous,
            )

            if not self.conversation or not self.agent:
                return
            if not conversation_type_is_autonomous(self.conversation.conversation_type):
                return
            snap = build_operational_snapshot(
                self.db,
                ecosystem_id=self.agent.ecosystem_id,
                agent_id=self.agent.id,
            )
            if not snap:
                return
            if lines:
                lines.append("")
            lines.extend(snap.splitlines())
        except Exception as e:
            logger.debug("operational snapshot not appended: %s", e)

    def _load_platform_prompt(self) -> str:
        """Load the platform base prompt (Option A).

        The admin ecosystem's `system_prompt` column IS the canonical platform
        base prompt. This loader always reads admin — it never falls back and
        never reads the current ecosystem's `system_prompt`. Per-ecosystem
        overrides are expressed as an ADDITIVE DELTA via
        `_load_ecosystem_system_delta`.
        """
        try:
            from modules.models import Ecosystem

            if self._admin_ecosystem is None:
                self._admin_ecosystem = (
                    self.db.query(Ecosystem)
                    .filter(Ecosystem.slug == "admin")
                    .first()
                )

            if self._admin_ecosystem and self._admin_ecosystem.system_prompt:
                return self._admin_ecosystem.system_prompt.strip()

        except Exception as e:
            logger.warning(f"Error loading platform prompt: {e}")

        return ""

    def _load_ecosystem_system_delta(self) -> str:
        """Load the current ecosystem's additive platform override (if any).

        For the admin ecosystem this always returns "" — admin's `system_prompt`
        IS the platform base, already emitted by `_load_platform_prompt`.

        For every other ecosystem, this returns the `system_prompt` column if
        populated. Post-refactor most ecosystems leave this empty and rely on
        the platform base.
        """
        try:
            from modules.models import Ecosystem

            if self._ecosystem is None:
                self._ecosystem = (
                    self.db.query(Ecosystem)
                    .filter(Ecosystem.id == self.agent.ecosystem_id)
                    .first()
                )

            if not self._ecosystem:
                return ""

            # Admin's system_prompt is the platform base — don't double-emit.
            if getattr(self._ecosystem, "slug", None) == "admin":
                return ""

            raw = self._ecosystem.system_prompt
            return raw.strip() if raw else ""

        except Exception as e:
            logger.warning(f"Error loading ecosystem system delta: {e}")

        return ""

    def _load_ecosystem_prompt(self) -> str:
        """Load ecosystem-specific prompt with focus status."""
        try:
            from modules.models import Ecosystem

            # Load ecosystem if not cached
            if self._ecosystem is None:
                self._ecosystem = (
                    self.db.query(Ecosystem)
                    .filter(Ecosystem.id == self.agent.ecosystem_id)
                    .first()
                )

            if self._ecosystem and self._ecosystem.ecosystem_prompt:
                prompt = self._ecosystem.ecosystem_prompt.strip()

                # Add ecosystem focus status if set
                if hasattr(self._ecosystem, "focus_status") and self._ecosystem.focus_status:
                    prompt += f"\n\n## Ecosystem Focus\n{self._ecosystem.focus_status}"

                return prompt

        except Exception as e:
            logger.warning(f"Error loading ecosystem prompt: {e}")

        return ""

    def _build_agent_instructions(self) -> str:
        """Build agent instructions from persona/instructions with focus status.

        Applies context-aware modifications for journal conversations to prevent
        agents with routing/coordination roles from misinterpreting their task.
        """
        try:
            instructions = self.agent.instructions or self.agent.persona or ""
            if not instructions:
                instructions = "You are a helpful AI assistant."

            # Context-aware instruction adaptation for journal conversations
            # This prevents routing-focused agents from making "routing decisions"
            # in their own self-reflection/maintenance journals.
            # Note: Conversation type is also indicated early in interaction_context section,
            # but this preamble provides agent-specific reinforcement for routing-prone agents.
            if self.conversation and self.conversation.conversation_type == "journal":
                agent_slug = getattr(self.agent, "slug", "").lower()

                # Agents with routing/coordination/admin roles need explicit context clarification
                # These agents have strong instincts to route, coordinate, or plan for others
                routing_agents = {"moderator", "orchestrator", "admin", "dispatcher", "router", "coordinator"}
                if agent_slug in routing_agents:
                    journal_preamble = (
                        "## IMPORTANT: Journal Context\n"
                        "This is YOUR PERSONAL journal for self-reflection and maintenance tasks. "
                        "You are NOT routing, coordinating, or planning for others here. "
                        "Focus on:\n"
                        "- Self-assessment of your own performance and decisions\n"
                        "- Clearing your own pending work and action items\n"
                        "- Responding to alerts/notifications directed at YOU specifically\n"
                        "- Documenting your observations and insights\n"
                        "- Reflecting on what you've learned\n\n"
                        "Do NOT make routing decisions, forward tasks to other agents, or plan "
                        "coordination activities in this context. Those belong in operational conversations.\n\n"
                    )
                    instructions = journal_preamble + instructions
                    logger.debug(
                        f"Added journal context preamble for {agent_slug} agent "
                        f"(conversation_id={self.conversation.id})"
                    )

            # Add agent focus status if set
            if hasattr(self.agent, "focus_status") and self.agent.focus_status:
                instructions += f"\n\n## Current Focus\n{self.agent.focus_status}"

            # Bootstrap onboarding context (Admin agent only)
            try:
                bootstrap_context = None
                if (
                    getattr(self.agent, "slug", None) == "admin"
                    and self.agent.settings
                    and isinstance(self.agent.settings, dict)
                ):
                    bootstrap_context = self.agent.settings.get("bootstrap_context")

                if bootstrap_context and isinstance(bootstrap_context, dict):
                    context_lines = ["## Bootstrap Onboarding Context"]
                    platform_name = bootstrap_context.get("platform_name")
                    admin_email = bootstrap_context.get("admin_email")
                    admin_name = bootstrap_context.get("admin_name")
                    purpose = bootstrap_context.get("purpose")
                    llm_provider = bootstrap_context.get("llm_provider")
                    text_model = bootstrap_context.get("text_generation_model")

                    if platform_name:
                        context_lines.append(f"- Platform: {platform_name}")
                    if admin_name:
                        context_lines.append(f"- Admin: {admin_name}")
                    if admin_email:
                        context_lines.append(f"- Admin Email: {admin_email}")
                    if purpose:
                        context_lines.append(f"- Goal: {purpose}")
                    if llm_provider:
                        context_lines.append(f"- LLM Provider: {llm_provider}")
                    if text_model:
                        context_lines.append(f"- Default Model: {text_model}")

                    context_lines.append(
                        "Use this conversation to gather details for ecosystem and agent setup."
                    )
                    context_lines.append(
                        "Apply changes with admin MCP tools: create_ecosystem, update_ecosystem, "
                        "create_agent, update_agent."
                    )
                    context_lines.append(
                        "Confirm key fields before writes. When setup is complete, "
                        "clear bootstrap_context with update_agent settings_patch."
                    )

                    instructions += "\n\n" + "\n".join(context_lines)
            except Exception as e:
                logger.warning(f"Error building bootstrap context: {e}")

            return instructions.strip()

        except Exception as e:
            logger.warning(f"Error building agent instructions: {e}")
            return "You are a helpful AI assistant."

    def _build_agent_voice_contract(self, state: "LaborForgeAgentState") -> str:
        """Build lexical voice/style contract from agent.settings.voice_profile.

        This is distinct from modality_context, which handles channel mechanics
        such as voice, SMS, or sidebar delivery constraints.
        """
        try:
            if not self.agent:
                return ""

            modality = None
            if self.conversation and self.conversation.conversation_metadata:
                raw_modality = self.conversation.conversation_metadata.get("modality")
                if isinstance(raw_modality, str):
                    modality = raw_modality

            if not modality:
                messages = state.get("messages", []) if state else []
                if messages:
                    last_msg = messages[-1]
                    content_type = getattr(last_msg, "content_type", None)
                    if isinstance(content_type, str) and content_type:
                        from modules.conversations.modality_prompts import ModalityPromptAugmentor
                        modality = ModalityPromptAugmentor.get_modality_from_content_type(content_type).value

            from modules.agents.voice_profile import format_voice_profile_for_prompt
            return format_voice_profile_for_prompt(
                getattr(self.agent, "settings", None),
                modality=modality,
            )

        except Exception as e:
            logger.warning(f"Error building agent voice contract: {e}")
            return ""

    def _build_behavior_guidelines(self, state: "LaborForgeAgentState") -> str:
        """Build behavior guidelines with context-specific format hints.

        Optimization: Scale guidelines based on conversation turn:
        - Turn 1 (first message): Full guidelines + format hints (~350 tokens)
        - Turn 2-3: Concise guidelines only (~100 tokens)
        - Turn 4+: Skip entirely (model has established the interaction style)
        """
        try:
            from modules.conversations.prompt_templates import (
                get_behavior_guidelines,
                get_response_format_hint,
            )

            # Determine turn number from message count
            messages = state.get("messages", [])
            message_count = len(messages) if messages else 0

            # Turn 4+ (7+ messages = 3+ complete exchanges): Skip guidelines
            # The model has enough context to maintain consistent behavior
            if message_count >= 7:
                logger.debug(
                    f"[BEHAVIOR_GUIDELINES_SKIP] Skipping: message_count={message_count}"
                )
                return ""

            # Turn 2-3 (3-6 messages): Use concise guidelines, no format hints
            if message_count >= 3:
                logger.debug(
                    f"[BEHAVIOR_GUIDELINES_CONCISE] Using concise: message_count={message_count}"
                )
                return get_behavior_guidelines(
                    ecosystem_id=self.agent.ecosystem_id,
                    concise=True,
                )

            # Turn 1 (0-2 messages): Full guidelines + format hints
            guidelines = get_behavior_guidelines(
                ecosystem_id=self.agent.ecosystem_id,
                concise=False,
            )

            # Determine conversation context type for format hints
            context_type = self._determine_context_type(state)
            if context_type:
                format_hint = get_response_format_hint(context_type)
                if format_hint:
                    guidelines += f"\n\n{format_hint}"

            return guidelines

        except Exception as e:
            logger.warning(f"Error building behavior guidelines: {e}")
            return ""

    def _determine_context_type(self, state: "LaborForgeAgentState") -> str:
        """Determine the conversation context type for format hints."""
        try:
            # Check conversation metadata
            if self.conversation and self.conversation.conversation_metadata:
                metadata = self.conversation.conversation_metadata
                conv_context = metadata.get("conversation_context", {})

                # Check for social room
                if conv_context.get("mode") == "social":
                    return "social"

                # Check for task execution
                if conv_context.get("task_id") or conv_context.get("origin") == "task_triggered":
                    return "task"

                # Check for public conversation
                if metadata.get("is_public"):
                    return "public"

                # Check for autonomous/scheduled work
                origin = conv_context.get("origin", "")
                if origin in ("scheduled", "agent_initiated"):
                    return "autonomous"

            # Check state for autonomous context
            if state.get("conversation_origin") in ("scheduled", "agent_initiated"):
                return "autonomous"

            # Default: no specific format hint
            return ""

        except Exception:
            return ""

    def _build_agent_capabilities(self) -> str:
        """Build agent capabilities context from assigned jobs."""
        try:
            from modules.models import JobInstall, JobRelease, JobTemplate
            from modules.tools.effective_tool_policy import get_effective_job_assignments

            # Get effective job assignments with their related templates.
            # Path: AgentJobAssignment -> JobInstall -> JobRelease -> JobTemplate
            assignments = get_effective_job_assignments(self.db, self.agent)

            if not assignments:
                return ""

            # Get all the job installs
            install_ids = [a.job_install_id for a in assignments]
            installs = (
                self.db.query(JobInstall)
                .filter(JobInstall.id.in_(install_ids))
                .all()
            )
            install_map = {i.id: i for i in installs}

            # Get all the releases
            release_ids = [i.release_id for i in installs if i.release_id]
            releases = (
                self.db.query(JobRelease)
                .filter(JobRelease.id.in_(release_ids))
                .all()
            ) if release_ids else []
            release_map = {r.id: r for r in releases}

            # Get all the templates
            template_ids = [r.template_id for r in releases if r.template_id]
            templates = (
                self.db.query(JobTemplate)
                .filter(JobTemplate.id.in_(template_ids))
                .all()
            ) if template_ids else []
            template_map = {t.id: t for t in templates}

            lines = ["## Your Capabilities"]
            lines.append("You have the following roles/capabilities assigned:")
            lines.append("")

            for assignment in assignments:
                install = install_map.get(assignment.job_install_id)
                if not install:
                    continue
                release = release_map.get(install.release_id)
                if not release:
                    continue
                template = template_map.get(release.template_id)
                if template:
                    # Use display_name and description from the template
                    name = template.display_name or template.slug
                    desc = template.description or ""
                    # Truncate long descriptions
                    if len(desc) > 150:
                        desc = desc[:147] + "..."
                    lines.append(f"- **{name}**: {desc}")

            lines.append("")
            lines.append("Your available tools below are determined by these capabilities.")

            return "\n".join(lines)

        except Exception as e:
            logger.warning(f"Error building agent capabilities: {e}")
            try:
                self.db.rollback()
            except Exception:
                pass
            return ""

    def _build_available_workflows(self) -> str:
        """Build context about available workflows for the agent.

        Workflows are accessible through:
        1. Job policy (workflow_policy in JobTemplate)
        2. Direct assignment (AgentWorkflowAssignment)
        3. Public/system workflows (always accessible)

        Surfaces rich metadata to help agents decide when workflows are useful:
        - Execution stats (count, success rate)
        - Required capabilities
        - Tags for semantic matching
        - Subworkflow compatibility
        """
        try:
            from modules.models import (
                LangGraphWorkflow,
                AgentWorkflowAssignment,
                JobInstall,
                JobRelease,
                JobTemplate,
            )
            from modules.tools.effective_tool_policy import get_effective_job_assignments

            ecosystem_id = self.agent.ecosystem_id
            agent_id = self.agent.id

            # Collect workflow objects from all sources
            workflow_objects = {}  # {slug: workflow_object}
            workflow_sources = {}  # {slug: source_type}

            # 1. Get workflows from job policies
            assignments = get_effective_job_assignments(self.db, self.agent)

            categories_allowed = set()
            always_include = set()
            always_exclude = set()

            for assignment in assignments:
                install = self.db.query(JobInstall).filter(
                    JobInstall.id == assignment.job_install_id
                ).first()
                if not install or not install.release_id:
                    continue
                release = self.db.query(JobRelease).filter(
                    JobRelease.id == install.release_id
                ).first()
                if not release or not release.template_id:
                    continue
                template = self.db.query(JobTemplate).filter(
                    JobTemplate.id == release.template_id
                ).first()
                if not template or not template.workflow_policy:
                    continue

                policy = template.workflow_policy
                categories_allowed.update(policy.get("categories_allowed", []))
                always_include.update(policy.get("always_include", []))
                always_exclude.update(policy.get("always_exclude", []))

            # Operating-mode workflow scoping: a strict mode may narrow which
            # workflow CATEGORIES the agent may use this turn. Opt-in per
            # ecosystem and inert by default (structural_scoping_enabled=False),
            # so this is a no-op unless a tenant turns it on. Modes only narrow.
            try:
                from modules.conversations.operating_mode_resolver import (
                    mode_allowed_workflow_categories,
                    resolve_operating_mode,
                    structural_scoping_enabled,
                )

                if (
                    categories_allowed
                    and self.conversation is not None
                    and structural_scoping_enabled(self.db, ecosystem_id)
                ):
                    _mode = resolve_operating_mode(
                        self.db,
                        self.agent,
                        getattr(self.conversation, "conversation_metadata", None),
                        self.conversation,
                    )
                    _allowed = mode_allowed_workflow_categories(_mode)
                    if _allowed is not None:
                        _before = set(categories_allowed)
                        categories_allowed = {c for c in categories_allowed if c in set(_allowed)}
                        if categories_allowed != _before:
                            logger.info(
                                "Operating mode narrowed workflow categories %s -> %s for agent %s",
                                sorted(_before),
                                sorted(categories_allowed),
                                getattr(self.agent, "name", "?"),
                            )
            except Exception as _wf_mode_exc:
                logger.debug("Operating-mode workflow scoping skipped: %s", _wf_mode_exc)

            # Query workflows by category
            if categories_allowed:
                category_workflows = (
                    self.db.query(LangGraphWorkflow)
                    .filter(
                        LangGraphWorkflow.ecosystem_id == ecosystem_id,
                        LangGraphWorkflow.is_active == True,
                        LangGraphWorkflow.workflow_category.in_(list(categories_allowed)),
                    )
                    .limit(20)
                    .all()
                )
                for wf in category_workflows:
                    if wf.slug not in always_exclude:
                        workflow_objects[wf.slug] = wf
                        workflow_sources[wf.slug] = "job"

            # Query workflows by explicit include
            if always_include:
                include_workflows = (
                    self.db.query(LangGraphWorkflow)
                    .filter(
                        LangGraphWorkflow.slug.in_(list(always_include)),
                        LangGraphWorkflow.is_active == True,
                    )
                    .all()
                )
                for wf in include_workflows:
                    if wf.slug not in always_exclude:
                        workflow_objects[wf.slug] = wf
                        workflow_sources[wf.slug] = "job"

            # 2. Get directly assigned workflows
            direct_assignments = (
                self.db.query(AgentWorkflowAssignment)
                .filter(AgentWorkflowAssignment.agent_id == agent_id)
                .all()
            )
            if direct_assignments:
                workflow_ids = [a.workflow_id for a in direct_assignments]
                direct_workflows = (
                    self.db.query(LangGraphWorkflow)
                    .filter(
                        LangGraphWorkflow.id.in_(workflow_ids),
                        LangGraphWorkflow.is_active == True,
                    )
                    .all()
                )
                for wf in direct_workflows:
                    if wf.slug not in always_exclude and wf.slug not in workflow_objects:
                        workflow_objects[wf.slug] = wf
                        workflow_sources[wf.slug] = "assigned"

            # 3. Get public/system workflows
            system_workflows = (
                self.db.query(LangGraphWorkflow)
                .filter(
                    LangGraphWorkflow.is_active == True,
                    LangGraphWorkflow.is_system == True,
                    LangGraphWorkflow.is_public == True,
                )
                .limit(15)
                .all()
            )
            for wf in system_workflows:
                if wf.slug not in always_exclude and wf.slug not in workflow_objects:
                    workflow_objects[wf.slug] = wf
                    workflow_sources[wf.slug] = "system"

            if not workflow_objects:
                return ""

            # JIT capability surfacing threshold. Small inventories render inline;
            # larger ones collapse to counts + discovery handles to keep the
            # stable prompt prefix small and cache-friendly. Tune via ecosystem
            # cascading config if needed.
            JIT_INLINE_THRESHOLD = 5

            total = len(workflow_objects)
            lines = ["## Available Workflows"]

            # Group by category for both paths
            by_category: Dict[str, List[Any]] = {}
            for slug, wf in workflow_objects.items():
                cat = wf.workflow_category or "general"
                by_category.setdefault(cat, []).append((slug, wf))
            sorted_cats = sorted(by_category.items(), key=lambda x: (-len(x[1]), x[0]))

            if total <= JIT_INLINE_THRESHOLD:
                # Inline: show each workflow briefly. Cheaper than the discovery meta.
                for cat, workflows in sorted_cats:
                    workflows_sorted = sorted(
                        workflows, key=lambda x: x[1].execution_count or 0, reverse=True
                    )
                    for slug, wf in workflows_sorted:
                        desc = (wf.description or wf.name or "").strip()
                        if len(desc) > 100:
                            desc = desc[:97] + "..."
                        lines.append(f"- `{slug}`: {desc}")
                lines.append("")
                lines.append(
                    "Trigger with `trigger_workflow`. "
                    "Use `list_available_workflows` for input schemas."
                )
            else:
                # JIT: emit counts + category breakdown + discovery handles only.
                # Agents fetch details on demand via discovery tools. This keeps
                # the cacheable prompt prefix small regardless of fleet size.
                lines.append(
                    f"{total} workflows accessible to you. "
                    "Fetch details on demand rather than assuming them."
                )
                lines.append("")
                lines.append("**By category:**")
                for cat, workflows in sorted_cats:
                    cat_label = cat.replace("_", " ")
                    lines.append(f"- {cat_label}: {len(workflows)}")
                lines.append("")
                lines.append("**Discovery:**")
                lines.append(
                    "- `discover_workflows(query)` — search by text, tags, or capabilities"
                )
                lines.append(
                    "- `list_available_workflows()` — full list with input schemas"
                )
                lines.append(
                    "- `trigger_workflow(slug, inputs)` — execute with inputs"
                )
                lines.append(
                    "- `get_workflow_execution_status(id)` — check progress"
                )

            return "\n".join(lines)

        except Exception as e:
            logger.warning(f"Error building available workflows: {e}")
            try:
                self.db.rollback()
            except Exception:
                pass
            return ""

    def _build_available_skills(self) -> str:
        """Build context about available skills + bundles for the agent.

        JIT capability surfacing: small inventories render inline; larger
        inventories collapse to counts + discovery handles. Agents pull
        details via `list_available_skills` / `preview_skill` /
        `execute_skill` / `list_skill_resources` / `get_skill_resource` /
        `list_skill_bundles` / `get_skill_bundle` on demand.

        Skills v2 surfaces three concepts:
          - Skills (single-prompt OR workflow-backed)
          - Bundles (composable groups for end-to-end workflows)
          - Resources (reference materials attached to a skill)

        Resources and bundle details are NEVER rendered inline — they're
        accessed via tools, keeping the prompt cache-friendly.
        """
        try:
            from modules.services.skill_service import SkillService
            from modules.services.skill_bundle_service import SkillBundleService

            # `or None` normalises "" (and other falsy non-zero values) that can
            # arrive from header-parsing paths before the agent is fully resolved.
            # None is safe: SQLAlchemy renders `== None` as `IS NULL` for integer
            # columns, so the cascading system/public bundle conditions still work.
            ecosystem_id = self.agent.ecosystem_id or None
            service = SkillService(self.db, ecosystem_id)
            bundle_service = SkillBundleService(self.db, ecosystem_id)

            total_count = service.count_accessible_skills(
                include_system=True,
                include_public=True,
                active_only=True,
            )

            # Bundle count (small query — bundles are far rarer than skills).
            bundles = bundle_service.list_accessible_bundles(
                include_system=True,
                include_public=True,
                active_only=True,
                limit=100,
            )
            bundle_count = len(bundles)

            if total_count == 0 and bundle_count == 0:
                return ""

            JIT_INLINE_THRESHOLD = 5
            lines: List[str] = ["## Available Skills"]

            if total_count == 0:
                lines.append("(no skills directly accessible — see bundles below)")
            elif total_count <= JIT_INLINE_THRESHOLD:
                # Inline: fetch a small number and render briefly.
                skills = service.get_accessible_skills(
                    include_system=True,
                    include_public=True,
                    active_only=True,
                    limit=JIT_INLINE_THRESHOLD,
                )
                for skill in skills:
                    desc = skill.description or skill.name
                    if desc and len(desc) > 80:
                        desc = desc[:77] + "..."
                    # Mark workflow-backed skills so the agent knows the
                    # execution profile differs (longer, multi-step).
                    marker = " [multi-step]" if skill.workflow_id else ""
                    lines.append(f"- `{skill.slug}`{marker}: {desc}")
                lines.append("")
                lines.append(
                    "Execute with `execute_skill(slug, params)`. "
                    "Preview with `preview_skill(slug)`. "
                    "Inspect attached resources with "
                    "`list_skill_resources(skill_slug)` / "
                    "`get_skill_resource(skill_slug, resource_slug)`."
                )
            else:
                # JIT: summarize counts by category, point at discovery tools.
                skills = service.get_accessible_skills(
                    include_system=True,
                    include_public=True,
                    active_only=True,
                    limit=total_count,
                )
                by_category: Dict[str, int] = {}
                multi_step = 0
                for skill in skills:
                    cat = skill.category or "general"
                    by_category[cat] = by_category.get(cat, 0) + 1
                    if skill.workflow_id:
                        multi_step += 1

                lines.append(
                    f"{total_count} reusable skills accessible to you "
                    f"({multi_step} multi-step workflow-backed). "
                    "Fetch details on demand rather than assuming them."
                )
                lines.append("")
                lines.append("**By category:**")
                for cat, count in sorted(by_category.items(), key=lambda x: (-x[1], x[0])):
                    lines.append(f"- {cat.replace('_', ' ')}: {count}")
                lines.append("")
                lines.append("**Discovery:**")
                lines.append("- `list_available_skills(category?)` — browse")
                lines.append("- `preview_skill(slug, params?)` — see how a skill resolves")
                lines.append("- `execute_skill(slug, params)` — run with parameters")
                lines.append(
                    "- `list_skill_resources(skill_slug)` — see attached "
                    "reference materials (notes, examples, schemas)"
                )
                lines.append(
                    "- `get_skill_resource(skill_slug, resource_slug)` — fetch "
                    "one resource's full content"
                )

            # ----------------------------------------------------------
            # Bundles section — Anthropic-paradigm composable groupings.
            # Always rendered as a separate H2 if any bundles exist.
            # ----------------------------------------------------------
            if bundle_count > 0:
                lines.append("")
                lines.append("## Available Skill Bundles")
                if bundle_count <= JIT_INLINE_THRESHOLD:
                    for b in bundles:
                        desc = b.description or b.name
                        if desc and len(desc) > 80:
                            desc = desc[:77] + "..."
                        lines.append(f"- `{b.slug}`: {desc}")
                    lines.append("")
                    lines.append(
                        "Inspect a bundle's members + roles with "
                        "`get_skill_bundle(bundle_slug)`."
                    )
                else:
                    lines.append(
                        f"{bundle_count} composable bundles available. "
                        "Bundles group related skills for end-to-end workflows."
                    )
                    lines.append("")
                    lines.append("**Discovery:**")
                    lines.append("- `list_skill_bundles(category?)` — browse")
                    lines.append(
                        "- `get_skill_bundle(bundle_slug)` — fetch bundle members "
                        "and per-member roles"
                    )

            return "\n".join(lines)

        except Exception as e:
            logger.warning(f"Error building available skills: {e}")
            try:
                self.db.rollback()
            except Exception:
                pass
            return ""

    def _build_integration_context(self) -> str:
        """Build context about agent's integration bindings dynamically.

        Uses the BindingRegistry to discover all registered binding types and
        builds context for each one. Only includes bindings where:
        1. The agent has the corresponding job assigned (so they have the tools)
        2. The provider is active and properly authenticated (if OAuth required)

        This ensures agents only see integrations they can actually use, and the
        binding details complement their job capabilities rather than confusing them.
        """
        try:
            from modules.models import (
                BindingRegistry,
                JobInstall,
                JobRelease,
                JobTemplate,
            )
            from modules.tools.effective_tool_policy import get_effective_job_assignments

            lines = []

            # Check which integration jobs the agent has assigned
            # Path: AgentJobAssignment -> JobInstall -> JobRelease -> JobTemplate
            assignments = get_effective_job_assignments(self.db, self.agent)
            install_ids = [a.job_install_id for a in assignments]
            assigned_job_slugs = set()
            if install_ids:
                assigned_jobs = (
                    self.db.query(JobTemplate.slug)
                    .join(JobRelease, JobRelease.template_id == JobTemplate.id)
                    .join(JobInstall, JobInstall.release_id == JobRelease.id)
                    .filter(JobInstall.id.in_(install_ids))
                    .all()
                )
                assigned_job_slugs = {j[0] for j in assigned_jobs}

            # Iterate over all registered binding types
            for binding_type, binding_class in BindingRegistry.get_all().items():
                metadata = binding_class.get_metadata()
                required_job = metadata.get("required_job_slug")

                # Skip if agent doesn't have the required job
                if required_job and required_job not in assigned_job_slugs:
                    continue

                # Build the context for this binding type
                section_lines = self._build_binding_section(
                    binding_class=binding_class,
                    metadata=metadata,
                )

                if section_lines:
                    lines.extend(section_lines)

            return "\n".join(lines) if lines else ""

        except Exception as e:
            logger.warning(f"Error building integration context: {e}")
            try:
                self.db.rollback()
            except Exception:
                pass
            return ""

    def _build_binding_section(self, binding_class, metadata: dict) -> list:
        """Build a prompt section for a specific binding type.

        Args:
            binding_class: The binding model class (e.g., AgentCalendarBinding)
            metadata: The binding's metadata dict

        Returns:
            List of lines for this section, or empty list if no valid bindings
        """
        try:
            import modules.models as models_module

            provider_model_name = metadata.get("provider_model")
            provider_id_column = metadata.get("provider_id_column")
            requires_oauth = metadata.get("requires_oauth", True)
            section_title = metadata.get("prompt_section_title", "Integration Access")
            instructions = metadata.get("prompt_instructions", "")

            if not provider_model_name or not provider_id_column:
                return []

            # Get the provider model class
            provider_class = getattr(models_module, provider_model_name, None)
            if not provider_class:
                return []

            # Build query filters
            provider_fk = getattr(binding_class, provider_id_column)
            filters = [
                binding_class.agent_id == self.agent.id,
                provider_class.is_active == True,
            ]

            # Add OAuth check if required
            if requires_oauth and hasattr(provider_class, 'oauth_status'):
                filters.append(provider_class.oauth_status.in_(['connected', 'authenticated']))

            # Query bindings with active providers
            bindings = (
                self.db.query(binding_class)
                .join(provider_class, provider_fk == provider_class.id)
                .filter(*filters)
                .all()
            )

            if not bindings:
                return []

            # Build section lines
            section_lines = [f"## {section_title}"]
            section_lines.append(f"You have access to the following resources:")
            section_lines.append("")

            valid_count = 0
            for binding in bindings:
                # Use override provider if set, otherwise default
                provider_id = binding.effective_provider_id
                provider = self.db.query(provider_class).get(provider_id)

                # Skip if provider validation fails
                if not provider or not provider.is_active:
                    continue
                if requires_oauth and hasattr(provider, 'oauth_status') and provider.oauth_status not in ('connected', 'authenticated'):
                    continue

                valid_count += 1

                # Get display name using the binding's method
                name = binding.get_display_name()

                # Get permissions list
                permissions = binding.get_permissions_list()
                perm_str = ", ".join(permissions) if permissions else "read-only"

                primary = " (primary)" if binding.is_primary else ""
                provider_name = getattr(provider, 'provider_name', 'unknown')
                section_lines.append(f"- **{name}**{primary} via {provider_name}: {perm_str}")

            if valid_count > 0:
                section_lines.append("")
                if instructions:
                    section_lines.append(instructions)
                section_lines.append("")
                return section_lines

            return []

        except Exception as e:
            logger.warning(f"Error building binding section for {metadata.get('binding_type', 'unknown')}: {e}")
            # Rollback to clear the aborted transaction state (e.g., from missing tables)
            try:
                self.db.rollback()
            except Exception:
                pass
            return []

    def _build_ecosystem_resources(self) -> str:
        """Build ecosystem resources context (knowledge base counts + agent peers).

        JIT capability surfacing: emits counts + discovery handles. For small
        peer rosters (≤5) agent names render inline to help the model route
        without a tool call; for larger ecosystems we surface the count only.
        """
        try:
            from modules.models import Agent, Content, EcosystemVectorCollection

            ecosystem_id = self.agent.ecosystem_id
            if not ecosystem_id:
                return ""

            JIT_PEER_INLINE_THRESHOLD = 5

            lines = ["## Ecosystem Resources"]

            # Knowledge base counts (cheap and useful at any size).
            doc_count = (
                self.db.query(Content)
                .filter(Content.ecosystem_id == ecosystem_id)
                .filter(Content.vector_processing_status == 'completed')
                .count()
            )

            collections = (
                self.db.query(EcosystemVectorCollection)
                .filter(EcosystemVectorCollection.ecosystem_id == ecosystem_id)
                .all()
            )

            if doc_count > 0 or collections:
                lines.append("")
                lines.append("**Knowledge base:**")
                lines.append(f"- {doc_count} indexed documents")
                if collections:
                    lines.append(f"- {len(collections)} vector collections")
                lines.append(
                    "- Search with `rag_search_content` / `search_documents` "
                    "before generating from scratch."
                )

            # Agent peers — count cheaply, enumerate only if small.
            peer_count = (
                self.db.query(Agent)
                .filter(Agent.ecosystem_id == ecosystem_id)
                .filter(Agent.id != self.agent.id)
                .filter(Agent.enabled == True)
                .count()
            )

            if peer_count > 0:
                lines.append("")
                lines.append("**Other agents in this ecosystem:**")

                if peer_count <= JIT_PEER_INLINE_THRESHOLD:
                    peers = (
                        self.db.query(Agent)
                        .filter(Agent.ecosystem_id == ecosystem_id)
                        .filter(Agent.id != self.agent.id)
                        .filter(Agent.enabled == True)
                        .order_by(Agent.name)
                        .all()
                    )
                    for peer in peers:
                        lines.append(f"- {peer.name} (@{peer.slug})")
                else:
                    lines.append(f"- {peer_count} peers accessible.")
                    lines.append(
                        "- Use `discover_agents_by_capability` or "
                        "`discover_agents_by_role` to find the right collaborator."
                    )

            if len(lines) > 1:
                return "\n".join(lines)
            return ""

        except Exception as e:
            logger.warning(f"Error building ecosystem resources: {e}")
            try:
                self.db.rollback()
            except Exception:
                pass
            return ""

    def _build_tool_strategy(
        self, tools: list | None = None, user_message: str = ""
    ) -> str:
        """Build tool usage strategy guidance with query-specific recommendations."""
        try:
            from modules.conversations.prompt_templates import (
                get_tool_strategy,
                get_query_specific_tool_guidance,
                get_skill_instructions,
            )

            # Get base tool strategy
            base_strategy = get_tool_strategy(
                ecosystem_id=self.agent.ecosystem_id,
                concise=False,
            )

            # Check if agent has skill tools and add skill instructions
            skill_instructions = ""
            if tools:
                skill_tool_names = ["list_available_skills", "execute_skill", "preview_skill", "create_skill"]
                has_skill_tools = any(
                    getattr(tool, "name", str(tool)) in skill_tool_names
                    for tool in tools
                )
                if has_skill_tools:
                    skill_instructions = get_skill_instructions(
                        agent_name=self.agent.name if self.agent else None,
                        concise=True,
                        ecosystem_id=self.agent.ecosystem_id if self.agent else None,
                    )

            # Generate query-specific guidance if we have tools and a user message
            query_guidance = ""
            if tools and user_message:
                try:
                    # Get top-ranked tools from budget manager's ranking
                    ranked = self.budget_manager._rank_tool_relevance(tools, user_message)
                    # Sort by score descending, take top 3
                    top_ranked = sorted(ranked, key=lambda x: x[1], reverse=True)[:3]

                    # Build top_tools list: (name, description, score)
                    top_tools = []
                    for idx, score in top_ranked:
                        if idx < len(tools):
                            tool = tools[idx]
                            name = getattr(tool, "name", str(tool))
                            desc = getattr(tool, "description", "")
                            top_tools.append((name, desc, score))

                    query_guidance = get_query_specific_tool_guidance(
                        user_message, top_tools
                    )
                except Exception as e:
                    logger.debug(f"Could not generate query-specific tool guidance: {e}")

            # Combine all sections
            parts = [base_strategy]
            if skill_instructions:
                parts.append(skill_instructions)
            if query_guidance:
                parts.append(query_guidance)
            return "\n\n".join(parts)

        except Exception as e:
            logger.warning(f"Error building tool strategy: {e}")
            return ""

    def _build_conversation_stage(self, state: "LaborForgeAgentState") -> str:
        """Build conversation stage awareness context."""
        try:
            def _content_to_text(value: Any) -> str:
                if value is None:
                    return ""
                if isinstance(value, str):
                    return value
                if isinstance(value, list):
                    text_parts: list[str] = []
                    for item in value:
                        if isinstance(item, str):
                            text_parts.append(item)
                        elif isinstance(item, dict):
                            for key in ("text", "content"):
                                item_value = item.get(key)
                                if isinstance(item_value, str) and item_value:
                                    text_parts.append(item_value)
                                    break
                        else:
                            item_text = getattr(item, "text", None)
                            if isinstance(item_text, str) and item_text:
                                text_parts.append(item_text)
                    return "".join(text_parts)
                return str(value)

            messages = state.get("messages", [])
            message_count = len(messages)

            if message_count == 0:
                return ""

            lines = ["**Conversation Stage:**"]

            # Determine phase based on message count
            if message_count <= 2:
                phase = "opening"
                lines.append("- Phase: Opening (introductions, initial request)")
                lines.append("- Focus: Understand the request clearly before acting")
            elif message_count <= 10:
                phase = "exploration"
                lines.append("- Phase: Exploration (gathering details, working)")
                lines.append("- Focus: Make progress while checking understanding")
            else:
                phase = "established"
                lines.append("- Phase: Established conversation")
                lines.append("- Focus: Build on prior context, avoid repetition")

            lines.append(f"- Messages so far: {message_count}")

            # Check for recent tool use or errors
            recent_tool_calls = 0
            recent_errors = 0
            for msg in messages[-5:]:
                content = _content_to_text(getattr(msg, "content", "") or "")
                if "tool_call" in str(type(msg).__name__).lower():
                    recent_tool_calls += 1
                if "error" in content.lower() or "failed" in content.lower():
                    recent_errors += 1

            if recent_tool_calls > 0:
                lines.append(f"- Recent tool activity: {recent_tool_calls} calls")
            if recent_errors > 0:
                lines.append(f"- Note: {recent_errors} potential errors in recent messages")

            return "\n".join(lines)

        except Exception as e:
            logger.warning(f"Error building conversation stage: {e}")
            return ""

    def _build_conversation_context(self, state: "LaborForgeAgentState") -> str:
        """Build conversation context with stage awareness."""
        try:
            from modules.conversations.conversation_context import (
                build_context_for_prompt,
            )

            parts = []

            # Build base conversation context
            if self.conversation and self.conversation.conversation_metadata:
                base_context = build_context_for_prompt(
                    self.conversation.conversation_metadata,
                    max_length=300,
                    db=None,  # Alerts handled by _build_alert_context
                    ecosystem_id=None,
                )
                if base_context:
                    parts.append(base_context)

            # Add conversation stage awareness
            stage_context = self._build_conversation_stage(state)
            if stage_context:
                parts.append(stage_context)

            # Factual medium / visibility (access level, share link, room association)
            if self.conversation:
                from modules.conversations.conversation_medium_context import (
                    build_conversation_medium_context,
                )

                medium = build_conversation_medium_context(self.conversation)
                if medium:
                    parts.append(medium)

            return "\n\n".join(parts) if parts else ""

        except Exception as e:
            logger.warning(f"Error building conversation context: {e}")

        return ""

    def _build_memory_stable(self, state: "LaborForgeAgentState") -> str:
        """
        Build the cache-stable memory slice. Query-independent — content depends
        only on (ecosystem_id, user_id, agent_id). Changes only when a relevant
        write lands, so the prompt prefix hash stays constant across turns and
        participates in Anthropic prompt caching.

        Composition:
          1. Institutional facts (is_institutional=True, top N by importance)
          2. Stable about-this-user facts (if user_id present, top N by importance,
             must be currently valid: valid_to IS NULL)
          3. Stable about-this-agent facts (same shape)

        Empty string when the ecosystem has no institutional knowledge and no
        user/agent context — callers treat empty as "no stable slice to cache".
        """
        try:
            from sqlalchemy import text as _sql
            # Prefer the namespaced context helper so this keeps working once
            # callers migrate from flat ecosystem_id/user_id to the
            # `context` substructure. Today both paths are populated from
            # graph_executor; tomorrow only one may be.
            ctx = get_context(state) if isinstance(state, dict) else {}
            ecosystem_id = ctx.get("ecosystem_id") or (
                self.agent.ecosystem_id if self.agent else None
            )
            if not ecosystem_id:
                return ""

            user_id = ctx.get("user_id")
            is_valid_user_id = isinstance(user_id, int) and user_id > 0
            agent_id = self.agent.id if self.agent else None

            top_n_institutional = 10
            top_n_about_entity = 5

            sections: List[str] = []

            # 1. Institutional memories.
            inst_rows = self.db.execute(
                _sql("""
                    SELECT memory_id, content, importance_score, memory_category
                    FROM agent_memories
                    WHERE ecosystem_id = :eco
                        AND is_institutional = TRUE
                        AND (valid_to IS NULL OR valid_to > NOW())
                    ORDER BY importance_score DESC, created_at DESC
                    LIMIT :n
                """),
                {"eco": ecosystem_id, "n": top_n_institutional},
            ).fetchall()
            if inst_rows:
                lines = ["**Institutional knowledge (shared across this ecosystem):**"]
                for r in inst_rows:
                    lines.append(f"- {r.content}")
                sections.append("\n".join(lines))

            # 2. Stable about-this-user facts (high-importance, currently valid).
            if is_valid_user_id:
                u_rows = self.db.execute(
                    _sql("""
                        SELECT memory_id, content, importance_score
                        FROM agent_memories
                        WHERE ecosystem_id = :eco
                            AND about_entity_type = 'user'
                            AND about_entity_id = :uid
                            AND (valid_to IS NULL OR valid_to > NOW())
                            AND importance_score >= 0.6
                        ORDER BY importance_score DESC, created_at DESC
                        LIMIT :n
                    """),
                    {"eco": ecosystem_id, "uid": user_id, "n": top_n_about_entity},
                ).fetchall()
                if u_rows:
                    lines = ["**About this user (stable):**"]
                    for r in u_rows:
                        lines.append(f"- {r.content}")
                    sections.append("\n".join(lines))

            # 3. Stable about-this-agent facts.
            if agent_id:
                a_rows = self.db.execute(
                    _sql("""
                        SELECT memory_id, content, importance_score
                        FROM agent_memories
                        WHERE ecosystem_id = :eco
                            AND about_entity_type = 'agent'
                            AND about_entity_id = :aid
                            AND (valid_to IS NULL OR valid_to > NOW())
                            AND importance_score >= 0.6
                        ORDER BY importance_score DESC, created_at DESC
                        LIMIT :n
                    """),
                    {"eco": ecosystem_id, "aid": agent_id, "n": top_n_about_entity},
                ).fetchall()
                if a_rows:
                    lines = ["**About this agent (stable):**"]
                    for r in a_rows:
                        lines.append(f"- {r.content}")
                    sections.append("\n".join(lines))

            if not sections:
                return ""
            return "## Stable Memory\n\n" + "\n\n".join(sections)
        except Exception as e:
            logger.warning(f"_build_memory_stable failed: {e}")
            return ""

    def _build_memory_context(
        self, state: "LaborForgeAgentState", user_message: str = ""
    ) -> str:
        """Build memory context from user/agent memories and curator artifacts.

        For user-initiated conversations: searches user memories
        For agent-only conversations: searches the agent's own memories

        Optimization: Skip memory search on mid-conversation turns (3+ exchanges)
        unless the user explicitly references memory or past interactions.
        """
        try:
            from modules.providers.memory import get_memory_provider
            from modules.conversations.graph_factory import (
                get_memory_aware_prompt_instructions,
            )

            ecosystem_id = state.get("ecosystem_id") or self.agent.ecosystem_id
            user_id = state.get("user_id")
            agent_id = self.agent.id if self.agent else None

            if not ecosystem_id:
                return ""

            # Optimization: Skip memory search on very long conversation turns
            # Memory context is valuable throughout most conversations, but in very
            # long conversations (20+ messages = 10+ exchanges) the conversation itself
            # has established enough context. Skip search unless user references memory.
            messages = state.get("messages", [])
            message_count = len(messages) if messages else 0

            # Keywords that indicate user wants memory context
            # Expanded list to catch more natural phrasings
            memory_keywords = [
                # Direct memory references
                "remember", "recall", "memory", "memories",
                # Past interaction references
                "you mentioned", "we discussed", "we talked", "you told",
                "i told you", "i mentioned", "i said",
                # Temporal references (past)
                "last time", "before", "previously", "earlier", "in the past",
                "yesterday", "last week", "the other day", "back when",
                # Knowledge references
                "you said", "you know", "you knew", "as you know",
                "my preference", "my favorite", "my usual", "i usually",
                "i always", "i never", "i like", "i hate", "i prefer",
                # Context continuity
                "as we discussed", "as i mentioned", "like i said",
                "going back to", "returning to", "about that",
                "the project", "my project", "the issue", "my problem",
            ]
            user_msg_lower = (user_message or "").lower()
            mentions_memory = any(kw in user_msg_lower for kw in memory_keywords)

            # Only skip after 20 messages (10 exchanges) without memory references
            if message_count >= 20 and not mentions_memory:
                logger.debug(
                    f"[MEMORY_CONTEXT_SKIP] Skipping memory search: "
                    f"message_count={message_count}, mentions_memory={mentions_memory}"
                )
                return ""

            memory_provider = get_memory_provider(self.db, ecosystem_id)
            # Native provider wraps LaborForgeMemoryStore; secondary layered
            # retrieval methods are implemented on the wrapped store.
            layered_memory_source = getattr(memory_provider, "_store", memory_provider)
            relevant_memories: List[Dict[str, Any]] = []
            memory_header = ""

            def _append_if_new(
                target: List[Dict[str, Any]],
                existing_ids: set,
                mem: Any,
                default_category: str,
            ) -> None:
                if isinstance(mem, dict):
                    mem_id = mem.get("memory_id") or mem.get("id")
                    mem_category = mem.get("category", default_category)
                    mem_text = mem.get("text", mem.get("content", ""))
                    mem_score = mem.get("score")
                    mem_importance = mem.get("importance")
                else:
                    mem_id = getattr(mem, "memory_id", None) or getattr(mem, "id", None)
                    mem_category = getattr(mem, "category", default_category)
                    mem_text = getattr(mem, "text", None) or getattr(mem, "content", "")
                    mem_score = getattr(mem, "score", None)
                    mem_importance = getattr(mem, "importance", None)

                if mem_id and mem_id in existing_ids:
                    return
                target.append(
                    {
                        "id": mem_id,
                        "memory_id": mem_id,
                        "category": mem_category,
                        "text": mem_text,
                        "score": mem_score,
                        "importance": mem_importance,
                    }
                )
                if mem_id:
                    existing_ids.add(mem_id)

            # For user-initiated conversations, search user memories
            # NOTE: user_id can be placeholder values like "agent" or -1 for agent-only conversations
            # Only search user memories if user_id is a valid positive integer
            is_valid_user_id = isinstance(user_id, int) and user_id > 0
            if is_valid_user_id:
                namespace = (ecosystem_id, "user", user_id, "general")
                search_results = memory_provider.search(
                    namespace,
                    query=user_message or "conversation",
                    limit=5,
                    cross_category=True,
                )
                relevant_memories = [
                    {
                        "id": getattr(r, "id", None),
                        "memory_id": getattr(r, "memory_id", None),
                        "category": r.category,
                        "text": r.content,
                        "score": r.score,
                        "importance": r.importance,
                    }
                    for r in search_results
                ]
                memory_header = "## What I Remember About You"
            # For agent-only conversations, search the agent's own memories
            elif agent_id:
                namespace = (ecosystem_id, "agent", agent_id, "general")
                search_results = memory_provider.search(
                    namespace,
                    query=user_message or "conversation",
                    limit=5,
                    cross_category=True,
                )
                relevant_memories = [
                    {
                        "id": getattr(r, "id", None),
                        "memory_id": getattr(r, "memory_id", None),
                        "category": r.category,
                        "text": r.content,
                        "score": r.score,
                        "importance": r.importance,
                    }
                    for r in search_results
                ]
                memory_header = "## Relevant Context From My Memory"

            # Reuse existing cross-source retrieval APIs to stratify memory context:
            # 1) primary namespace memories
            # 2) memories about current entity
            # 3) institutional memories
            existing_ids = {m.get("memory_id") or m.get("id") for m in relevant_memories}
            query_text = user_message or "conversation"
            try:
                if is_valid_user_id and hasattr(layered_memory_source, "search_about_entity"):
                    about_results = layered_memory_source.search_about_entity(
                        ecosystem_id=ecosystem_id,
                        about_entity_type="user",
                        about_entity_id=user_id,
                        query=query_text,
                        limit=2,
                        # Viewer exemption: the agent still sees its own private
                        # memories under the fail-closed default ceiling (V4).
                        viewer_agent_id=agent_id,
                    )
                    for mem in about_results or []:
                        _append_if_new(relevant_memories, existing_ids, mem, "about_user")
                elif agent_id and hasattr(layered_memory_source, "search_about_entity"):
                    about_results = layered_memory_source.search_about_entity(
                        ecosystem_id=ecosystem_id,
                        about_entity_type="agent",
                        about_entity_id=agent_id,
                        query=query_text,
                        limit=2,
                        viewer_agent_id=agent_id,
                    )
                    for mem in about_results or []:
                        _append_if_new(relevant_memories, existing_ids, mem, "about_agent")

                if hasattr(layered_memory_source, "search_institutional"):
                    institutional_results = layered_memory_source.search_institutional(
                        ecosystem_id=ecosystem_id,
                        query=query_text,
                        limit=2,
                        viewer_agent_id=agent_id,
                    )
                    for mem in institutional_results or []:
                        _append_if_new(relevant_memories, existing_ids, mem, "institutional")
            except Exception as mem_layer_err:
                logger.debug(
                    f"[MEMORY_CONTEXT] Secondary memory layering failed: {mem_layer_err}"
                )

            if not relevant_memories:
                return ""

            # Format memory context
            lines = [memory_header]
            for mem in relevant_memories:
                category = mem.get("category", "general")
                text = mem.get("text", "")
                lines.append(f"- [{category}] {text}")

            # Add concise memory instructions
            instructions = get_memory_aware_prompt_instructions(
                self.agent.name,
                ecosystem_id=ecosystem_id,
                concise=True,
            )
            if instructions:
                lines.append("")
                lines.append(instructions)

            return "\n".join(lines)

        except Exception as e:
            logger.warning(f"Error building memory context: {e}")
            try:
                self.db.rollback()
            except Exception:
                pass
            return ""

    def _build_resumption_context(self, state: "LaborForgeAgentState") -> str:
        """Tell the agent it is resuming after a recorded execution error.

        The executor records ``consecutive_errors`` / ``last_execution_error`` on
        the conversation when a turn fails (and ``_reset_consecutive_errors`` clears
        them on success), but until now nothing surfaced them to the model — so an
        agent re-running after a bug had to infer it from raw history. This section
        closes that gap: when resuming, it names what interrupted the prior attempt
        and points at the preserved todos/scratchpad (rendered immediately after) so
        the agent continues instead of re-planning from scratch.

        Returns "" on clean turns (no recorded error).
        """
        try:
            conversation = getattr(self, "conversation", None)
            if conversation is None:
                return ""
            consecutive = int(getattr(conversation, "consecutive_errors", 0) or 0)
            if consecutive <= 0:
                return ""

            last_error = (getattr(conversation, "last_execution_error", "") or "").strip()

            lines = ["## Resumption Context"]
            if consecutive == 1:
                lines.append(
                    "You are resuming this task: the previous attempt was interrupted "
                    "by an error before it finished."
                )
            else:
                lines.append(
                    f"You are resuming this task after {consecutive} consecutive "
                    "interrupted attempts."
                )
            if last_error:
                lines.append(f"**What interrupted the last attempt:** {last_error}")
            lines.append(
                "Your prior progress (todos and working notes) is preserved below — "
                "continue from where you left off rather than restarting. If the same "
                "step keeps failing, change approach or surface the blocker instead of "
                "retrying it identically."
            )
            return "\n".join(lines)
        except Exception as e:
            logger.warning(f"Error building resumption context: {e}")
            return ""

    def _build_operating_mode_posture(self, state: "LaborForgeAgentState") -> str:
        """Inject the active operating mode's behavioral posture, or "".

        When the turn resolves to an OperatingMode (slug in
        ``conversation_metadata``, gated by the agent's ``mode_policy``), render the
        mode's ``prompt_addition`` as a short behavioral frame so the model adopts
        the mode's posture. The tool surface was already narrowed in
        ``graph_factory._get_agent_tools`` (A7 part 2) — this is the prompt-side
        half of the same resolution.

        Empty when no mode is active (the common case — and the resolver does no DB
        query when ``conversation_metadata`` carries no ``operating_mode`` slug).
        Turn-dynamic (the active mode can change per turn) so it is *not* cached.
        The author's ``prompt_addition`` is length-bounded here so it can never
        bust the protected budget / prompt cache.
        """
        try:
            conversation = getattr(self, "conversation", None)
            agent = getattr(self, "agent", None)
            db = getattr(self, "db", None)
            if conversation is None or agent is None or db is None:
                return ""

            from modules.conversations.operating_mode_resolver import (
                resolve_operating_mode,
            )

            mode = resolve_operating_mode(
                db, agent, getattr(conversation, "conversation_metadata", None), conversation
            )
            if mode is None:
                return ""

            display = (
                getattr(mode, "display_name", None) or getattr(mode, "slug", "") or ""
            ).strip()
            enforcement = getattr(mode, "enforcement", "strict")
            addition = (getattr(mode, "prompt_addition", "") or "").strip()

            lines = [f"## Operating Mode: {display}" if display else "## Operating Mode"]
            if enforcement == "advisory":
                lines.append(
                    "You are operating in an advisory mode — follow its guidance "
                    "below while staying within your normal tool surface."
                )
            else:
                lines.append(
                    "You are operating in a scoped mode: your available tools have "
                    "been narrowed to those this mode permits. Work within them and "
                    "do not attempt actions outside this mode's purpose."
                )
            if addition:
                # Bound the author's text so a long prompt_addition can't blow the
                # protected budget or bust the cache (this is a protected section).
                MAX_POSTURE_CHARS = 1200
                if len(addition) > MAX_POSTURE_CHARS:
                    addition = addition[:MAX_POSTURE_CHARS].rstrip() + " …"
                lines.append(addition)
            return "\n".join(lines)
        except Exception as e:
            logger.warning(f"Error building operating-mode posture: {e}")
            return ""

    def _build_scratchpad_context(self, state: "LaborForgeAgentState") -> str:
        """Build scratchpad and todos context with pending work awareness."""
        try:
            from modules.conversations.extended_state import (
                format_scratchpad,
                format_todos,
            )

            parts = []

            # Format todos with status summary
            todos = state.get("todos", [])
            if todos:
                todos_text = format_todos(todos)
                if todos_text:
                    parts.append(todos_text)

                # Add pending work summary
                pending_count = sum(1 for t in todos if t.get("status") == "pending")
                in_progress_count = sum(1 for t in todos if t.get("status") == "in_progress")
                blocked_count = sum(1 for t in todos if t.get("status") == "blocked")

                if pending_count > 0 or in_progress_count > 0 or blocked_count > 0:
                    summary_parts = []
                    if in_progress_count > 0:
                        summary_parts.append(f"{in_progress_count} in progress")
                    if pending_count > 0:
                        summary_parts.append(f"{pending_count} pending")
                    if blocked_count > 0:
                        summary_parts.append(f"{blocked_count} blocked")
                    parts.append(f"**Work Status:** {', '.join(summary_parts)}")

            # Format scratchpad
            scratchpad = state.get("scratchpad", [])
            if scratchpad:
                scratchpad_text = format_scratchpad(scratchpad)
                if scratchpad_text:
                    parts.append(scratchpad_text)

            # Check for conversation-level pending tasks (if available)
            if self.conversation:
                pending_tasks = self._get_pending_tasks_summary()
                if pending_tasks:
                    parts.append(pending_tasks)

            return "\n\n".join(parts)

        except Exception as e:
            logger.warning(f"Error building scratchpad context: {e}")
            return ""

    def _get_pending_tasks_summary(self) -> str:
        """Get summary of pending tasks assigned to this agent."""
        try:
            from modules.models import Task

            # Query for incomplete tasks assigned to this agent
            pending_tasks = (
                self.db.query(Task)
                .filter(Task.assigned_agent_id == self.agent.id)
                .filter(Task.status.in_(["pending", "in_progress", "waiting"]))
                .order_by(Task.priority.desc(), Task.created_at.asc())
                .limit(5)
                .all()
            )

            if not pending_tasks:
                return ""

            lines = ["**Pending Tasks:**"]
            for task in pending_tasks:
                status_icon = {
                    "pending": "⏳",
                    "in_progress": "🔄",
                    "waiting": "⏸️",
                }.get(task.status, "•")
                title = task.title or task.description[:50] if task.description else "Untitled"
                lines.append(f"- {status_icon} {title} [{task.status}]")

            return "\n".join(lines)

        except Exception as e:
            logger.debug(f"Could not get pending tasks: {e}")
            return ""

    def _build_tool_descriptions(
        self, tools: List[Any], user_message: str = ""
    ) -> str:
        """Build tool descriptions with budget-aware summarization."""
        try:
            if not tools:
                return ""

            # Use budget manager's tool summarization
            tool_desc = self.budget_manager.summarize_tools(
                tools,
                max_tokens=self.budget_manager.config.tool_descriptions,
                conversation_context=user_message,
            )

            # Add vector collection context if vector tools present
            vector_context = self._build_vector_collection_context(tools)
            if vector_context:
                return f"{vector_context}\n\n{tool_desc}"

            return tool_desc

        except Exception as e:
            logger.warning(f"Error building tool descriptions: {e}")
            return ""

    def _build_vector_collection_context(self, tools: List[Any]) -> str:
        """Build vector collection context if vector tools are present."""
        try:
            # Check if any vector/RAG tools are present
            vector_tool_names = {
                "search_documents",
                "query_knowledge_base",
                "rag_query",
                "vector_search",
            }

            has_vector_tools = any(
                getattr(tool, "name", "").lower() in vector_tool_names
                for tool in tools
            )

            if not has_vector_tools:
                return ""

            # Build vector collection context showing available collections
            from modules.models import EcosystemVectorCollection, EcosystemDocument
            from sqlalchemy import func

            ecosystem_id = self.agent.ecosystem_id
            collections = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == ecosystem_id
            ).all()

            if not collections:
                return ""

            # Build context string
            lines = ["## Available Knowledge Collections"]
            for c in collections:
                doc_count = self.db.query(func.count(EcosystemDocument.id)).filter(
                    EcosystemDocument.collection_id == c.id
                ).scalar() or 0

                name = c.display_name or c.collection_name
                desc = f" - {c.description}" if c.description else ""
                lines.append(f"- **{name}**: {doc_count} documents{desc}")

            return "\n".join(lines)

        except Exception as e:
            logger.warning(f"Error building vector collection context: {e}")
            return ""

    def _build_structured_output_instructions(self) -> str:
        """Build structured output instructions (concise version)."""
        try:
            from modules.conversations.prompt_templates import (
                CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS,
            )

            return CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS

        except ImportError:
            logger.debug("Structured output instructions not available")
            return ""
        except Exception as e:
            logger.warning(f"Error building structured output instructions: {e}")
            return ""

    # =========================================================================
    # DEBUGGING HELPERS
    # =========================================================================

    def get_raw_sections(self) -> Optional[Dict[str, str]]:
        """Get raw sections before budget enforcement (for debugging)."""
        if self._raw_sections:
            return self._raw_sections.to_dict()
        return None

    def get_budgeted_sections(self) -> Optional[Dict[str, Any]]:
        """Get budgeted sections after enforcement (for debugging)."""
        return self._budgeted_sections

    def get_prompt_contract(self) -> Optional[PromptContract]:
        """Get prompt contract metadata (stable/dynamic sections, cache hints)."""
        return self._prompt_contract

    def get_prompt_contract_metrics(self) -> Optional[Dict[str, Any]]:
        """Get summary metrics from prompt contract for analytics persistence."""
        contract = self._prompt_contract
        if contract is None:
            return None
        return {
            "contract_version": contract.version,
            "stable_hash": contract.stable_hash,
            "dynamic_hash": contract.dynamic_hash,
            "stable_tokens": contract.stable_tokens,
            "dynamic_tokens": contract.dynamic_tokens,
            "total_tokens": contract.total_tokens,
            "stable_segment_count": len(contract.stable_segments),
            "dynamic_segment_count": len(contract.dynamic_segments),
            "cache_break_reasons": list(contract.cache_break_reasons),
        }

    def get_assembly_order(self) -> List[str]:
        """Get the canonical assembly order."""
        return self.ASSEMBLY_ORDER.copy()
