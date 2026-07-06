"""
Prompt Budget Management for LaborForge

This module manages token budgets for LangGraph agent prompts, ensuring they stay
within model context windows while prioritizing the most important context.

Architecture:
- Integrates with existing graph_factory.py prompt assembly
- Provider-agnostic token counting (tiktoken for OpenAI, char approximations for others)
- Hard caps per prompt section to prevent context overflow
- Tool summarization when full tool docs would exceed budget

Usage:
    from modules.conversations.prompt_budget import PromptBudgetManager
    
    # Dynamic initialization (respects LaborForge's provider pattern)
    manager = PromptBudgetManager(
        provider=agent.provider,  # From agent config
        model=agent.model,        # From agent config
        ecosystem_id=agent.ecosystem_id  # For dynamic model lookup
    )
    
    # Manual budget (for testing or custom scenarios)
    manager = PromptBudgetManager(
        provider=agent.provider,
        model=agent.model,
        total_budget=8000  # Override auto-detection
    )
    
    # Enforce budget on prompt sections
    truncated = manager.enforce_budget(
        platform_prompt=platform_prompt,
        agent_instructions=agent_instructions,
        memory_context=memory_context,
        tool_descriptions=tool_descriptions
    )
"""

from typing import Dict, Any, Optional, List, Tuple, TYPE_CHECKING
from dataclasses import dataclass
import logging

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# ============================================================================
# CONFIGURATION
# ============================================================================

@dataclass
class PromptBudgetConfig:
    """
    Budget allocation per prompt section.

    These are hard caps (in tokens) for each section. If a section exceeds its
    budget, it will be truncated or summarized.

    Default allocations assume a modern context window (32k+); sections are
    tight individually and the manager scales up for larger windows.

    CANONICAL PROMPT ORDER (cache-first layout — stable prefix at top):

    # === PLATFORM PREFIX (cross-agent stable, 1h TTL cache candidate) ===
    1.  platform_prompt            - 1200 tokens  (from admin.system_prompt)
    2.  instance_context           -  250 tokens  (PROTECTED - env/capabilities)
    # === AGENT PREFIX (stable per agent) ===
    3.  agent_identity             -  300 tokens  (PROTECTED - persona-derived)
                                                   Counted in protected_total;
                                                   never truncated at runtime.
    4.  agent_instructions         - 3000 tokens  (role-specific behaviors)
    5.  agent_voice_contract       -  500 tokens  (lexical voice/style)
    # === ECOSYSTEM CONTEXT (stable per ecosystem) ===
    6.  ecosystem_prompt           -  600 tokens  (place purpose)
    7.  ecosystem_system_delta     -  300 tokens  (rare per-ecosystem platform override)
    8.  ecosystem_resources        -  400 tokens  (JIT counts, not full inventory)
    9.  agent_capabilities         -  500 tokens  (jobs/workflows/skills handles)
    # === PLATFORM TEMPLATES (stable) ===
    10. behavior_guidelines        -  400 tokens  (from cascading config)
    11. tool_strategy              -  400 tokens
    12. tool_descriptions          - 2000 tokens  (summarizable)
    13. structured_output_instructions - 400 tokens
    # === CONVERSATION-STABLE (5m TTL cache candidate) ===
    14. audience_context           -  300 tokens  (PROTECTED)
    15. modality_context           -  300 tokens  (PROTECTED - voice/video/sms)
    16. interaction_context        -  400 tokens  (PROTECTED - speaker)
    17. conversation_context       -  300 tokens  (source/origin/stage)
    # === TURN-DYNAMIC (no cache) ===
    18. alerts                     -  500 tokens  (PROTECTED - active issues)
    19. security_context           -  400 tokens  (PROTECTED - Tier 0/1/2)
    20. memory_context             -  500 tokens  (retrieved memories)
    21. scratchpad                 -  800 tokens  (todos + pending work)

    PROTECTED sections are never truncated - they contain critical operational
    context that agents must always see (safety, identity, alerts, env).

    NOTE: These are MAXIMUMS per section. For models with larger context windows,
    the PromptBudgetManager will scale these proportionally.
    """
    # Protected sections (never truncate)
    modality_context: int = 300       # Voice/video/sms guidance
    alerts: int = 500                 # Active system alerts - must see
    resumption_context: int = 400     # "You were interrupted by X" — only on resume turns
    operating_mode_posture: int = 400  # Active operating-mode behavioral frame — only on mode turns
    audience_context: int = 300       # Public/auth/internal safety constraints
    interaction_context: int = 400    # Speaker identity, visibility rules
    instance_context: int = 250       # Instance env/capabilities - protected (factual)
    agent_identity: int = 300         # Persona-derived identity - protected (short, stable)
    security_context: int = 400       # Tier 0/1/2 security warnings - protected

    # Standard sections (truncatable in priority order)
    platform_prompt: int = 1200       # From admin.system_prompt (honesty/tools/injection)
    ecosystem_prompt: int = 600
    ecosystem_system_delta: int = 300 # Rare per-ecosystem platform override (usually empty)
    ecosystem_resources: int = 400    # Knowledge base, agents, content types (JIT counts)
    agent_instructions: int = 3000    # Role-specific behaviors
    agent_voice_contract: int = 500   # Lexical style contract; TTS settings live elsewhere
    behavior_guidelines: int = 400    # Response rules from cascading config
    agent_capabilities: int = 500     # Jobs/workflows/skills (JIT handles)
    # Phase 3 memory launch: cache-stable slice (institutional + top-N about-entity).
    # Lives in the stable prefix; participates in Anthropic prompt caching.
    memory_stable: int = 1200
    conversation_context: int = 300   # Source, origin, task context + stage
    # Turn-dynamic retrieved memories; smaller budget now that memory_stable
    # carries the heavyweight institutional context.
    memory_context: int = 400
    scratchpad: int = 800             # Todos + working notes + pending work
    tool_strategy: int = 400          # Usage guidance, citation, cost awareness
    tool_descriptions: int = 2000     # For agents with many tools
    structured_output_instructions: int = 400
    buffer: int = 200                 # Safety margin

    @property
    def protected_total(self) -> int:
        """Total tokens reserved for protected sections (never truncated).

        Must match the protected_counts keys in PromptBudgetManager.enforce_budget.
        """
        return (
            self.modality_context +
            self.alerts +
            self.resumption_context +
            self.operating_mode_posture +
            self.audience_context +
            self.interaction_context +
            self.instance_context +
            self.agent_identity +
            self.security_context
        )

    @property
    def truncatable_total(self) -> int:
        """Total tokens for sections that can be truncated"""
        return (
            self.platform_prompt +
            self.ecosystem_prompt +
            self.ecosystem_system_delta +
            self.ecosystem_resources +
            self.agent_instructions +
            self.agent_voice_contract +
            self.behavior_guidelines +
            self.agent_capabilities +
            self.memory_stable +
            self.conversation_context +
            self.memory_context +
            self.scratchpad +
            self.tool_strategy +
            self.tool_descriptions +
            self.structured_output_instructions +
            self.buffer
        )

    @property
    def total(self) -> int:
        """Total allocated budget across all sections"""
        return self.protected_total + self.truncatable_total


# Module-level last-resort fallback: used only when both the
# provider_models DB lookup AND the cascading_config
# `prompt_runtime.fallback_context_window_tokens` lookup fail. Authoritative
# values live in those two sources, not here.
_FALLBACK_CONTEXT_WINDOWS = {
    "default": 32768,
}

# Internal algorithm-tuning constants for the truncation path. Not surfaced
# in cascading_config: these aren't user policy, they're parameters of the
# binary-search-style refinement loop in `TokenCounter.truncate_to_token_limit`.
# Documented here so they have a single named home rather than appearing as
# bare 0.9 literals inline.
_TRUNCATION_INITIAL_SAFETY_RATIO = 0.9  # first-pass estimate is 90% of the linear projection
_TRUNCATION_REFINEMENT_SHRINK = 0.9     # each refinement iteration shrinks by 10%

# English stop-word set used by the keyword-fallback tool-relevance ranker.
# Promoted out of the function body so the list lives in one place; previously
# it was a 118-word inline literal inside `_rank_tools_keyword`. Comparable
# to standard short English stoplists (NLTK, spaCy minimal); not pulled from
# a library to keep prompt_budget.py free of NLP dependencies.
_KEYWORD_STOP_WORDS: frozenset[str] = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "be", "been",
    "being", "have", "has", "had", "do", "does", "did", "will",
    "would", "could", "should", "may", "might", "must", "shall",
    "can", "need", "dare", "ought", "used", "to", "of", "in",
    "for", "on", "with", "at", "by", "from", "as", "into",
    "through", "during", "before", "after", "above", "below",
    "between", "under", "again", "further", "then", "once",
    "here", "there", "when", "where", "why", "how", "all",
    "each", "few", "more", "most", "other", "some", "such",
    "no", "nor", "not", "only", "own", "same", "so", "than",
    "too", "very", "just", "and", "but", "if", "or", "because",
    "until", "while", "although", "though",
    "i", "me", "my", "myself", "we", "our", "ours", "ourselves",
    "you", "your", "yours", "yourself", "he", "him", "his",
    "she", "her", "hers", "it", "its", "they", "them", "their",
    "what", "which", "who", "whom", "this", "that", "these",
    "those", "am", "about", "against", "any", "both",
})


def _resolve_prompt_runtime_config(db: Optional["Session"], ecosystem_id: Optional[int]) -> Dict[str, Any]:
    """Resolve the `prompt_runtime` cascading_config group, with safe fallbacks.

    Called once per `PromptBudgetManager` instance — not per call. Returned
    dict shape matches `CascadingConfigManager.get_prompt_runtime_config`.
    """
    from modules.runtime_tuning import resolve_runtime_config

    fallback: Dict[str, Any] = {
        "prompt_reserve_tokens": 8000,
        # Raised 4000 → 32000 (2026-06-04). Diagnosis in
        # docs/architecture/LEGACY_LIMITS_AUDIT.md §3.1: the old 4000
        # cap silently won over the dynamic budget (min(model_context -
        # prompt_reserve, configured_budget) = min(192_000, 4000) = 4000
        # on a Sonnet 4.6 200k-context model). Result: conversations
        # could see ~3-6 turns of substantive history before the trimmer
        # started dropping context. 32000 gives ~20-30 turns of headroom
        # while still respecting model context limits on smaller
        # configs (the min() against model_context - prompt_reserve
        # remains the actual ceiling for small-context models).
        "history_token_budget_tokens": 32000,
        # Raised 10 → 25 (2026-06-04). Diagnosis in
        # docs/architecture/LEGACY_LIMITS_AUDIT.md §3.2: 10 iterations
        # is fine for chat (typical 1-3 iterations to satisfy a turn)
        # but truncates agentic workloads (coding, research, multi-step
        # tasks routinely need 30+). With the recursion_limit floor at
        # 100 (raised in PR #523), single-agent paths have headroom for
        # 25 iterations × 2 super-steps per cycle = 50 super-steps,
        # well within the ceiling. Multi-agent paths use the
        # orchestrator's own per-workflow max_iterations config and are
        # unaffected by this change.
        "max_agent_iterations": 25,
        "tokens_per_tool_schema": 300,
        "completion_reserve_tokens": 4096,
        "fallback_context_window_tokens": _FALLBACK_CONTEXT_WINDOWS["default"],
        "semantic_tool_max_default": 40,
        "truncation_safety_margin": 0.9,
        "scaling": {
            "reference_context_size": 8192,
            "scale_rate": 0.5,
            "min_scale": 0.75,
            "max_scale": 6.0,
        },
        "primacy_recency_top_fraction": 0.25,
    }
    return resolve_runtime_config("prompt_runtime", ecosystem_id, db, fallback)


# ============================================================================
# TOKEN COUNTING
# ============================================================================

class TokenCounter:
    """
    Provider-agnostic token counting.
    
    Uses tiktoken for OpenAI models, char-based approximation for others.
    """
    
    def __init__(self, provider: str, model: str):
        self.provider = (provider or "unknown").lower()
        self.model = (model or "unknown").lower()
        self._tiktoken_encoding = None
        
        # Try to load tiktoken for OpenAI models
        if self.provider in ["openai", "openrouter"]:
            try:
                import tiktoken
                # Default to cl100k_base (gpt-4, gpt-3.5-turbo)
                self._tiktoken_encoding = tiktoken.get_encoding("cl100k_base")
                logger.debug(f"Using tiktoken for {provider}/{model}")
            except ImportError:
                logger.warning("tiktoken not installed, using char-based approximation")
            except Exception as e:
                logger.warning(f"Failed to load tiktoken: {e}, using char-based approximation")
    
    def count_tokens(self, text: str) -> int:
        """
        Count tokens in text.
        
        Args:
            text: Text to count tokens for
            
        Returns:
            Estimated token count
        """
        if not text:
            return 0
        
        # Use tiktoken if available (most accurate)
        if self._tiktoken_encoding:
            try:
                return len(self._tiktoken_encoding.encode(text))
            except Exception as e:
                logger.warning(f"tiktoken encoding failed: {e}, falling back to char approximation")
        
        # Fallback: char-based approximation
        # Rule of thumb: ~4 chars per token for English text
        return len(text) // 4
    
    def truncate_to_token_limit(self, text: str, max_tokens: int) -> str:
        """
        Truncate text to fit within token limit.
        
        Args:
            text: Text to truncate
            max_tokens: Maximum tokens allowed
            
        Returns:
            Truncated text (with "..." suffix if truncated)
        """
        current_tokens = self.count_tokens(text)
        
        if current_tokens <= max_tokens:
            return text
        
        # Binary search to find optimal truncation point
        # Start with char-based estimate, then refine
        ratio = max_tokens / current_tokens
        estimated_chars = int(len(text) * ratio * _TRUNCATION_INITIAL_SAFETY_RATIO)

        truncated = text[:estimated_chars]

        # Refine until we fit
        while self.count_tokens(truncated) > max_tokens and len(truncated) > 100:
            truncated = truncated[:int(len(truncated) * _TRUNCATION_REFINEMENT_SHRINK)]
        
        return truncated + "\n\n...(truncated for context length)"


# ============================================================================
# PROMPT BUDGET MANAGER
# ============================================================================

class PromptBudgetManager:
    """
    Manages token budgets for agent prompts.
    
    Ensures prompts fit within model context windows by:
    1. Counting tokens per section
    2. Enforcing hard caps per section
    3. Truncating or summarizing when needed
    4. Logging budget usage for observability
    """
    
    def __init__(
        self,
        provider: str,
        model: str,
        total_budget: Optional[int] = None,
        context_window: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        custom_config: Optional[PromptBudgetConfig] = None,
        tool_count: int = 0,
        db: Optional["Session"] = None
    ):
        """
        Initialize budget manager.

        Args:
            provider: LLM provider (e.g., "openai", "anthropic")
            model: Model name (e.g., "gpt-4", "claude-3-sonnet")
            total_budget: Optional total token budget (auto-detected if None)
            context_window: Optional context window size (dynamically detected if None)
            ecosystem_id: Optional ecosystem ID for model capability lookup and semantic tool ordering
            custom_config: Optional custom budget configuration
            tool_count: Number of tools to account for in budget (each tool ~300 tokens schema overhead)
            db: Optional database session for semantic tool ordering (uses embeddings if available)
        """
        self.provider = provider
        self.model = model
        self.ecosystem_id = ecosystem_id
        self._db = db
        self.token_counter = TokenCounter(provider, model)

        # Resolve prompt runtime tunables from cascading_config (single
        # source of truth: prompt_runtime group). Falls back to the same
        # values that were previously hardcoded if db/ecosystem unavailable.
        self._runtime_tuning = _resolve_prompt_runtime_config(db, ecosystem_id)

        # Auto-detect total budget from model context window
        if total_budget is None:
            # Try to get context window from dynamic sources
            if context_window is None:
                context_window = self._get_model_context_window_dynamic(
                    provider, model, ecosystem_id
                )

            tokens_per_tool_schema = int(self._runtime_tuning["tokens_per_tool_schema"])
            completion_reserve = int(self._runtime_tuning["completion_reserve_tokens"])
            tool_overhead = tool_count * tokens_per_tool_schema
            available_for_prompt_and_tools = context_window - completion_reserve

            # Subtract tool overhead from available budget
            total_budget = max(4096, available_for_prompt_and_tools - tool_overhead)

            logger.info(
                f"Auto-detected prompt budget: {total_budget} tokens "
                f"(context={context_window}, tool_overhead={tool_overhead} for {tool_count} tools "
                f"@ {tokens_per_tool_schema}/tool, completion_reserve={completion_reserve})"
            )

        self.total_budget = total_budget
        self.context_window = context_window or (total_budget * 2)  # Store for reference
        
        # Scale config proportionally if we have a large context window
        if custom_config:
            self.config = custom_config
        else:
            # Auto-scale config based on context window size
            self.config = self._scale_config_for_context_window(context_window or (total_budget * 2))
        
        # Validate configuration
        if self.config.total > total_budget:
            logger.warning(
                f"Budget config total ({self.config.total}) exceeds total budget ({total_budget}). "
                f"Sections will be scaled proportionally."
            )

    def recompute_for_tool_count(self, tool_count: int) -> None:
        """Re-derive total_budget for the ACTUAL per-turn tool count.

        The manager is built once per graph with the agent's full GRANTED tool
        count, but only the refined subset is bound to the LLM each turn. On a
        small local window the difference is catastrophic: admin is granted ~830
        tools (≈249K phantom schema tokens) while ~10 are actually sent, so the
        init-time budget floors at 4096 and truncates the prompt for no reason.
        Call this AFTER per-turn tool refinement so the budget reflects what's
        on the wire. No-op-safe to call every turn; cheap (no DB).

        Only meaningful when the original budget was auto-detected from a
        context window (the normal path); kept deterministic by reusing the
        already-resolved context_window + runtime tuning.
        """
        try:
            tokens_per_tool_schema = int(self._runtime_tuning["tokens_per_tool_schema"])
            completion_reserve = int(self._runtime_tuning["completion_reserve_tokens"])
        except Exception:
            return
        ctx = int(self.context_window or 0)
        if ctx <= 0:
            return
        tool_overhead = max(0, int(tool_count)) * tokens_per_tool_schema
        new_budget = max(4096, ctx - completion_reserve - tool_overhead)
        if new_budget == self.total_budget:
            return
        self.total_budget = new_budget
        self.config = self._scale_config_for_context_window(ctx)
        logger.info(
            f"Budget recomputed for refined tool count: {new_budget} tokens "
            f"(context={ctx}, tool_overhead={tool_overhead} for {tool_count} tools)"
        )

    def _scale_config_for_context_window(self, context_window: int) -> PromptBudgetConfig:
        """
        Scale budget config proportionally based on model's context window.
        
        Uses a logarithmic scaling formula for smooth, continuous scaling:

        scale_factor = 1 + log2(context_window / REFERENCE_SIZE) * SCALE_RATE

        With REFERENCE_SIZE=8192 and SCALE_RATE=0.5:
        - 8K context:   scale_factor = 1.0
        - 16K context:  scale_factor = 1.5
        - 32K context:  scale_factor = 2.0
        - 64K context:  scale_factor = 2.5
        - 128K context: scale_factor = 3.0
        - 200K context: scale_factor = 3.3
        - 1M context:   scale_factor = 4.5

        This ensures:
        1. No arbitrary bucket boundaries that become outdated
        2. Smooth scaling as models get larger context windows
        3. Complex agents get appropriate token budgets
        4. Still leaves room for conversation history

        Args:
            context_window: Model's context window size

        Returns:
            Scaled PromptBudgetConfig
        """
        import math

        base_config = PromptBudgetConfig()

        # Scaling parameters now come from cascading_config
        # (`prompt_runtime.scaling`). The resolver populates safe defaults
        # when ecosystem/db isn't available.
        scaling = self._runtime_tuning.get("scaling") or {}
        REFERENCE_SIZE = int(scaling.get("reference_context_size", 8192))
        SCALE_RATE = float(scaling.get("scale_rate", 0.5))
        MIN_SCALE = float(scaling.get("min_scale", 0.75))
        MAX_SCALE = float(scaling.get("max_scale", 6.0))

        if context_window <= 0:
            context_window = REFERENCE_SIZE  # Fallback for invalid values

        # Calculate scale factor using logarithmic formula
        ratio = context_window / REFERENCE_SIZE
        if ratio >= 1:
            scale_factor = 1.0 + math.log2(ratio) * SCALE_RATE
        else:
            # For smaller models, scale down more gently
            scale_factor = 1.0 + math.log2(ratio) * (SCALE_RATE / 2)

        # Clamp to valid range
        scale_factor = max(MIN_SCALE, min(MAX_SCALE, scale_factor))
        
        logger.info(
            f"Dynamic prompt budget scaling: {scale_factor:.2f}x for {context_window:,} token context "
            f"(ref={REFERENCE_SIZE:,}, rate={SCALE_RATE})"
        )
        
        return PromptBudgetConfig(
            # Protected sections scale modestly (they're already sized appropriately)
            modality_context=int(base_config.modality_context * min(scale_factor, 2.0)),
            alerts=int(base_config.alerts * min(scale_factor, 2.0)),
            audience_context=int(base_config.audience_context * min(scale_factor, 2.0)),
            interaction_context=int(base_config.interaction_context * min(scale_factor, 2.0)),
            instance_context=int(base_config.instance_context * min(scale_factor, 2.0)),
            agent_identity=int(base_config.agent_identity * min(scale_factor, 2.0)),
            security_context=int(base_config.security_context * min(scale_factor, 2.0)),
            # Standard sections scale fully
            platform_prompt=int(base_config.platform_prompt * scale_factor),
            ecosystem_prompt=int(base_config.ecosystem_prompt * scale_factor),
            ecosystem_system_delta=int(base_config.ecosystem_system_delta * scale_factor),
            ecosystem_resources=int(base_config.ecosystem_resources * scale_factor),
            agent_instructions=int(base_config.agent_instructions * scale_factor),
            behavior_guidelines=int(base_config.behavior_guidelines * scale_factor),
            agent_capabilities=int(base_config.agent_capabilities * scale_factor),
            memory_stable=int(base_config.memory_stable * scale_factor),
            conversation_context=int(base_config.conversation_context * scale_factor),
            memory_context=int(base_config.memory_context * scale_factor),
            scratchpad=int(base_config.scratchpad * scale_factor),
            tool_strategy=int(base_config.tool_strategy * scale_factor),
            tool_descriptions=int(base_config.tool_descriptions * scale_factor),
            structured_output_instructions=int(base_config.structured_output_instructions * scale_factor),
            buffer=int(base_config.buffer * scale_factor)
        )
    
    def _get_model_context_window_dynamic(
        self,
        provider: str,
        model: str,
        ecosystem_id: Optional[int]
    ) -> int:
        """
        Dynamically get context window for an agent's model.

        Source order:
        1. provider_models table (admin-curated; single source of truth for
           anything the platform actually uses)
        2. ModelDiscoveryService cache (informational; currently no-op)
        3. Provider client metadata via get_model_metadata
        4. CapabilityDetector heuristics
        5. 32k default

        Note: a previous Strategy 1 used provider's `get_model_context_window`
        via `get_llm_client(...)`. That path routed through LiteLLM, which
        returns its own fallback for any model name not in its registry —
        e.g. ~41k for `deepseek/deepseek-v4-flash` whose actual context window
        is 1,048,576 per provider docs. Using that value silently truncated
        prompts well under the model's real capacity and tripped the budget
        circuit breaker with `trip_reason='budget'`. The DB-curated table is
        authoritative; if a model isn't in it, the right answer is to add it,
        not to trust LiteLLM's guess.

        Args:
            provider: Provider name
            model: Model name
            ecosystem_id: Ecosystem ID for config lookup

        Returns:
            Context window size in tokens
        """
        # Strategy 0: Local-mode Ollama is authoritative for its OWN window.
        # apply_to_litellm_params() forces a num_ctx onto every ollama call, so
        # the budget MUST use that exact value. Otherwise the resolver falls
        # through to a generic ~16k heuristic while Ollama actually loaded the
        # full window — and for a tool-heavy agent (admin: ~10.6 K prompt +
        # ≥8 K tool overhead) a 16384 window floors total_budget to 4096 and
        # truncates platform_prompt / voice_contract / capabilities every turn,
        # even though Ollama is sitting at 32768. get_ollama_num_ctx is the
        # single source of truth shared with apply_to_litellm_params; gate on the
        # ollama routing the same way it does (model prefix / provider), NOT on a
        # seed-time flag that isn't set in the runtime container.
        try:
            from modules.local_models_overlay import (
                get_ollama_num_ctx as _local_num_ctx,
                _strip_ollama_prefix as _local_strip,
            )
            if provider == "ollama" or str(model).startswith(("ollama_chat/", "ollama/")):
                ctx = _local_num_ctx(_local_strip(str(model)))
                logger.info(
                    f"Context window for ollama {model}: {ctx} tokens "
                    f"(local_models_overlay.get_ollama_num_ctx — matches forced num_ctx)"
                )
                return ctx
        except Exception as e:
            logger.debug(f"Ollama context-window resolution skipped: {e}")

        # Strategy 1: Query provider_models table (single source of truth)
        # This table is maintained by admin agent via update_model_capabilities tool
        try:
            from modules.database import SessionLocal
            from modules.models import ProviderModel
            from modules.providers.model_naming import provider_model_match

            db = SessionLocal()
            try:
                # Query the admin-maintained model metadata through the shared
                # vendor-prefix-insensitive matcher. Agents carry the bare model
                # id ("deepseek-v4-pro") while the catalog stores the provider-
                # routed id ("deepseek/deepseek-v4-pro"); an exact-match miss here
                # silently fell back to a 16k heuristic window vs the real 1M,
                # flooring the prompt budget at 4096 and truncating platform_prompt
                # + capabilities every turn (see provider_model_match / #909).
                model_record = db.query(ProviderModel).filter(
                    ProviderModel.provider == provider,
                    provider_model_match(model),
                ).first()

                if model_record and model_record.context_window:
                    context_window = model_record.context_window
                    
                    # Log data provenance for observability
                    data_source = model_record.data_source or "unknown"
                    last_verified = model_record.last_verified
                    
                    logger.info(
                        f"Retrieved context window from provider_models table: "
                        f"{context_window} tokens for {provider}/{model} "
                        f"(source: {data_source}, last_verified: {last_verified})"
                    )
                    return context_window
                else:
                    logger.debug(
                        f"Model {provider}/{model} not found in provider_models table "
                        f"or context_window not set. Consider running admin agent's "
                        f"update_model_capabilities tool."
                    )
            finally:
                db.close()
        except Exception as e:
            logger.debug(f"Could not query provider_models table: {e}")
        
        # Strategy 2: Try ModelDiscoveryService cache
        try:
            from modules.providers.model_discovery import ModelDiscoveryService
            from modules.providers.capability_detector import CapabilityDetector
            
            discovery = ModelDiscoveryService(CapabilityDetector())
            
            # This is async, but we note it's available for future enhancement
            logger.debug(
                f"ModelDiscoveryService available but requires async call. "
                f"Continuing to next strategy for {provider}/{model}"
            )
        except Exception as e:
            logger.debug(f"ModelDiscoveryService not available: {e}")
        
        # Strategy 3: Try getting from provider client's metadata
        try:
            from modules.providers.factory import get_llm_client
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal

            if ecosystem_id:
                _db2 = SessionLocal()
                try:
                    config_manager = CascadingConfigManager(_db2)
                    cfg = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
                finally:
                    _db2.close()

                # Try to get the provider client
                client = get_llm_client(
                    provider=provider,
                    cfg=cfg,
                    ecosystem_id=ecosystem_id,
                    agent_id=None,
                    use_litellm=False
                )

                # Check if client has model metadata
                if hasattr(client, 'get_model_metadata'):
                    metadata = client.get_model_metadata(model)
                    if metadata and 'context_window' in metadata:
                        context_window = metadata['context_window']
                        logger.info(
                            f"Retrieved context window from provider client: "
                            f"{context_window} tokens for {provider}/{model}"
                        )
                        return context_window
        except Exception as e:
            logger.debug(
                f"Could not get context window from provider client: {e}"
            )
        
        # Strategy 4: Try CapabilityDetector
        try:
            from modules.providers.capability_detector import CapabilityDetector
            
            detector = CapabilityDetector()
            context_caps = detector.detect_context_caps(provider, model, {})
            
            if context_caps and hasattr(context_caps, 'max_context'):
                logger.info(
                    f"Retrieved context window from CapabilityDetector: "
                    f"{context_caps.max_context} tokens for {provider}/{model}"
                )
                return context_caps.max_context
        except Exception as e:
            logger.debug(f"CapabilityDetector failed: {e}")
        
        # Strategy 5: Last resort. Prefer the cascading_config tunable
        # (`prompt_runtime.fallback_context_window_tokens`) so operators can
        # bias toward conservative or aggressive defaults without code
        # changes; fall through to the module-level fallback only when even
        # the config lookup is unavailable. Either way, log loudly — this
        # path means provider_models is missing this model.
        default_ctx = int(
            self._runtime_tuning.get(
                "fallback_context_window_tokens", _FALLBACK_CONTEXT_WINDOWS["default"]
            )
        ) if hasattr(self, "_runtime_tuning") else _FALLBACK_CONTEXT_WINDOWS["default"]
        logger.warning(
            f"Could not dynamically detect context window for {provider}/{model}. "
            f"Using fallback: {default_ctx} tokens. "
            f"Run model sync to update model capabilities from provider APIs."
        )
        return default_ctx
    
    def enforce_budget(
        self,
        # Protected sections (never truncated)
        modality_context: str = "",
        alerts: str = "",
        agent_identity: str = "",
        audience_context: str = "",
        interaction_context: str = "",
        security_context: str = "",  # Security warnings from Tier 0/1/2
        instance_context: str = "",  # Env/capabilities (protected — factual)
        resumption_context: str = "",  # Resume-after-error notice (protected — only on resume)
        operating_mode_posture: str = "",  # Operating-mode behavioral frame (protected — only on mode turns)
        # Truncatable sections (in priority order)
        platform_prompt: str = "",       # NEW: from admin.system_prompt
        ecosystem_prompt: str = "",
        ecosystem_system_delta: str = "",  # NEW: per-ecosystem platform override (usually empty)
        ecosystem_resources: str = "",
        agent_instructions: str = "",
        agent_voice_contract: str = "",
        behavior_guidelines: str = "",
        agent_capabilities: str = "",
        memory_stable: str = "",
        conversation_context: str = "",
        memory_context: str = "",
        scratchpad: str = "",
        tool_strategy: str = "",
        tool_descriptions: str = "",
        structured_output_instructions: str = ""
    ) -> Dict[str, Any]:
        """
        Enforce token budget across all prompt sections (22 sections).

        Sections are divided into:
        - PROTECTED: Never truncated (modality, alerts, agent_identity, audience,
          interaction, security, instance_context)
        - TRUNCATABLE: Can be shortened if over budget (everything else)

        Args:
            modality_context: Voice/video/sms guidance (protected)
            alerts: Active system alerts (protected)
            agent_identity: Agent identity section (protected)
            audience_context: Public/auth/internal constraints (protected)
            interaction_context: Conversation type, visibility (protected)
            security_context: Security warnings from Tier 0/1/2 (protected)
            instance_context: Instance env/capabilities (protected — factual)
            platform_prompt: Platform identity + contracts (from admin.system_prompt)
            ecosystem_prompt: Ecosystem-specific instructions
            ecosystem_system_delta: Per-ecosystem platform override (usually empty)
            ecosystem_resources: Knowledge base, agents, content types
            agent_instructions: Agent personality/instructions
            agent_voice_contract: Agent lexical voice/style contract
            behavior_guidelines: Response rules from cascading config
            agent_capabilities: Jobs/roles context
            conversation_context: Source, origin, task context + stage awareness
            memory_context: Relevant memories
            scratchpad: Todos and working notes + pending work
            tool_strategy: Usage guidance, citation, cost awareness
            tool_descriptions: Tool documentation
            structured_output_instructions: Format instructions

        Returns:
            Dict with sections (truncated if needed) that fit within budget
        """
        # Count tokens for protected sections (never truncated)
        protected_counts = {
            "modality_context": self.token_counter.count_tokens(modality_context),
            "alerts": self.token_counter.count_tokens(alerts),
            "agent_identity": self.token_counter.count_tokens(agent_identity),
            "audience_context": self.token_counter.count_tokens(audience_context),
            "interaction_context": self.token_counter.count_tokens(interaction_context),
            "security_context": self.token_counter.count_tokens(security_context),
            "instance_context": self.token_counter.count_tokens(instance_context),
            "resumption_context": self.token_counter.count_tokens(resumption_context),
            "operating_mode_posture": self.token_counter.count_tokens(operating_mode_posture),
        }
        protected_total = sum(protected_counts.values())

        # Count tokens for truncatable sections
        truncatable_counts = {
            "platform_prompt": self.token_counter.count_tokens(platform_prompt),
            "ecosystem_prompt": self.token_counter.count_tokens(ecosystem_prompt),
            "ecosystem_system_delta": self.token_counter.count_tokens(ecosystem_system_delta),
            "ecosystem_resources": self.token_counter.count_tokens(ecosystem_resources),
            "agent_instructions": self.token_counter.count_tokens(agent_instructions),
            "agent_voice_contract": self.token_counter.count_tokens(agent_voice_contract),
            "behavior_guidelines": self.token_counter.count_tokens(behavior_guidelines),
            "agent_capabilities": self.token_counter.count_tokens(agent_capabilities),
            "memory_stable": self.token_counter.count_tokens(memory_stable),
            "conversation_context": self.token_counter.count_tokens(conversation_context),
            "memory_context": self.token_counter.count_tokens(memory_context),
            "scratchpad": self.token_counter.count_tokens(scratchpad),
            "tool_strategy": self.token_counter.count_tokens(tool_strategy),
            "tool_descriptions": self.token_counter.count_tokens(tool_descriptions),
            "structured_output_instructions": self.token_counter.count_tokens(structured_output_instructions),
        }
        truncatable_total = sum(truncatable_counts.values())

        total_tokens = protected_total + truncatable_total
        all_counts = {**protected_counts, **truncatable_counts}

        logger.debug(
            f"Prompt token counts: protected={protected_total}, "
            f"truncatable={truncatable_total}, total={total_tokens}/{self.total_budget}"
        )

        # Build result starting with protected sections (always included as-is)
        result = {
            "modality_context": modality_context,
            "alerts": alerts,
            "agent_identity": agent_identity,
            "audience_context": audience_context,
            "interaction_context": interaction_context,
            "security_context": security_context,
            "instance_context": instance_context,
            "resumption_context": resumption_context,
            "operating_mode_posture": operating_mode_posture,
        }

        # Calculate remaining budget for truncatable sections
        remaining_budget = self.total_budget - protected_total

        # If truncatable sections fit in remaining budget, include as-is
        if truncatable_total <= remaining_budget:
            logger.info(
                f"Prompt within budget: {total_tokens}/{self.total_budget} tokens "
                f"(protected: {protected_total}, truncatable: {truncatable_total})"
            )
            result.update({
                "platform_prompt": platform_prompt,
                "ecosystem_prompt": ecosystem_prompt,
                "ecosystem_system_delta": ecosystem_system_delta,
                "ecosystem_resources": ecosystem_resources,
                "agent_instructions": agent_instructions,
                "agent_voice_contract": agent_voice_contract,
                "behavior_guidelines": behavior_guidelines,
                "agent_capabilities": agent_capabilities,
                "memory_stable": memory_stable,
                "conversation_context": conversation_context,
                "memory_context": memory_context,
                "scratchpad": scratchpad,
                "tool_strategy": tool_strategy,
                "tool_descriptions": tool_descriptions,
                "structured_output_instructions": structured_output_instructions,
                "total_tokens": total_tokens,
                "budget_used_pct": (total_tokens / self.total_budget) * 100,
                "truncated_sections": [],
                # Include token counts per section for visual hierarchy view
                "section_token_counts": all_counts,
                "total_budget": self.total_budget,
            })
            return result

        # Over budget - apply section limits to truncatable sections only
        logger.warning(
            f"Prompt exceeds budget: {total_tokens}/{self.total_budget} tokens. "
            f"Truncating sections (protected: {protected_total} preserved)..."
        )

        result.update({
            "platform_prompt": self.token_counter.truncate_to_token_limit(
                platform_prompt, self.config.platform_prompt
            ),
            "ecosystem_prompt": self.token_counter.truncate_to_token_limit(
                ecosystem_prompt, self.config.ecosystem_prompt
            ),
            "ecosystem_system_delta": self.token_counter.truncate_to_token_limit(
                ecosystem_system_delta, self.config.ecosystem_system_delta
            ),
            "ecosystem_resources": self.token_counter.truncate_to_token_limit(
                ecosystem_resources, self.config.ecosystem_resources
            ),
            "agent_instructions": self.token_counter.truncate_to_token_limit(
                agent_instructions, self.config.agent_instructions
            ),
            "agent_voice_contract": self.token_counter.truncate_to_token_limit(
                agent_voice_contract, self.config.agent_voice_contract
            ),
            "behavior_guidelines": self.token_counter.truncate_to_token_limit(
                behavior_guidelines, self.config.behavior_guidelines
            ),
            "agent_capabilities": self.token_counter.truncate_to_token_limit(
                agent_capabilities, self.config.agent_capabilities
            ),
            "memory_stable": self.token_counter.truncate_to_token_limit(
                memory_stable, self.config.memory_stable
            ),
            "conversation_context": self.token_counter.truncate_to_token_limit(
                conversation_context, self.config.conversation_context
            ),
            "memory_context": self.token_counter.truncate_to_token_limit(
                memory_context, self.config.memory_context
            ),
            "scratchpad": self.token_counter.truncate_to_token_limit(
                scratchpad, self.config.scratchpad
            ),
            "tool_strategy": self.token_counter.truncate_to_token_limit(
                tool_strategy, self.config.tool_strategy
            ),
            "tool_descriptions": self.token_counter.truncate_to_token_limit(
                tool_descriptions, self.config.tool_descriptions
            ),
            "structured_output_instructions": self.token_counter.truncate_to_token_limit(
                structured_output_instructions, self.config.structured_output_instructions
            ),
        })

        # Calculate new total
        new_total = protected_total + sum(
            self.token_counter.count_tokens(result[k])
            for k in truncatable_counts.keys()
        )

        # Track which sections were truncated.
        # Hard-require every truncatable section has a config cap — silent
        # `getattr(..., float('inf'))` fallbacks previously masked missing
        # config entries, so newly added sections never flagged as truncated.
        truncated_sections: list[str] = []
        for section, count in truncatable_counts.items():
            cfg_cap = getattr(self.config, section, None)
            if cfg_cap is None:
                logger.error(
                    f"[BUDGET] Truncatable section {section!r} has no entry in "
                    f"PromptBudgetConfig; truncation flagging is blind for it. "
                    f"Add a field to PromptBudgetConfig."
                )
                continue
            if count > cfg_cap:
                truncated_sections.append(section)

        result["total_tokens"] = new_total
        result["budget_used_pct"] = (new_total / self.total_budget) * 100
        result["truncated_sections"] = truncated_sections
        # Include token counts per section for visual hierarchy view
        result["section_token_counts"] = {
            section: self.token_counter.count_tokens(result.get(section, ""))
            for section in list(protected_counts.keys()) + list(truncatable_counts.keys())
        }
        result["total_budget"] = self.total_budget

        logger.info(
            f"Budget enforced: {new_total}/{self.total_budget} tokens "
            f"({result['budget_used_pct']:.1f}%) | "
            f"Truncated: {truncated_sections}"
        )

        return result
    
    def summarize_tools(
        self,
        tools: List[Any],
        max_tokens: int,
        conversation_context: str = ""
    ) -> str:
        """
        Summarize tool descriptions to fit within token budget.

        Strategy (optimized for "Lost in the Middle" research):
        1. Rank tools by semantic similarity (or keyword fallback)
        2. Show full docs for top N most relevant tools at START
        3. Show summary for remaining tools in MIDDLE
        4. Repeat top 2-3 most relevant tools at END (primacy/recency optimization)

        This addresses the U-shaped attention curve where LLMs attend best to
        content at the beginning and end of context, with degraded attention
        in the middle (Liu et al., 2024 - "Lost in the Middle").

        Args:
            tools: List of tool objects
            max_tokens: Maximum tokens for tool section
            conversation_context: Recent conversation for relevance scoring

        Returns:
            Summarized tool descriptions with primacy/recency optimization
        """
        if not tools:
            return ""

        # Build full tool descriptions
        full_descriptions = []
        tool_tokens = []

        for tool in tools:
            desc = self._format_tool_description(tool)
            tokens = self.token_counter.count_tokens(desc)
            full_descriptions.append(desc)
            tool_tokens.append(tokens)

        total_tokens = sum(tool_tokens)

        # If everything fits, apply primacy/recency optimization on full list
        if total_tokens <= max_tokens:
            return self._apply_primacy_recency(
                tools, full_descriptions, conversation_context
            )

        # Need to summarize - rank tools by relevance (returns list of (index, score))
        tool_relevance = self._rank_tool_relevance(tools, conversation_context)

        # Extract indices in relevance order
        sorted_indices = [i for i, score in tool_relevance]
        sorted_tools = [
            (tools[i], full_descriptions[i], tool_tokens[i], score)
            for i, score in tool_relevance
        ]

        # Build optimized prompt with top tools + summaries
        result_sections = ["## Available Tools\n"]
        used_tokens = 0
        full_tool_count = 0
        top_tools_for_recency = []  # Track top tools for end repetition

        # Add top tools with full documentation (use 60% for top tools, save 10% for recency)
        for tool, full_desc, tokens, score in sorted_tools:
            if used_tokens + tokens < max_tokens * 0.6:
                result_sections.append(full_desc)
                used_tokens += tokens
                full_tool_count += 1
                # Track top 3 for recency reinforcement
                if len(top_tools_for_recency) < 3:
                    top_tools_for_recency.append((tool, score))
            else:
                break

        # Add summaries for remaining tools
        remaining_count = len(tools) - full_tool_count
        if remaining_count > 0:
            remaining_tools = [t for t, _, _, _ in sorted_tools[full_tool_count:]]
            summary_section = [
                "\n## Additional Tools (summary)\n",
                f"{remaining_count} more tools available. Ask to see full details:\n"
            ]

            for tool in remaining_tools[:10]:  # Show up to 10 summaries
                tool_name = getattr(tool, 'name', str(tool))
                tool_desc = getattr(tool, 'description', '')
                # One-line summary
                short_desc = tool_desc.split('.')[0] if tool_desc else "Available tool"
                summary_section.append(f"- **{tool_name}**: {short_desc}")

            if remaining_count > 10:
                summary_section.append(f"- ... and {remaining_count - 10} more")

            result_sections.append("\n".join(summary_section))

        # PRIMACY/RECENCY OPTIMIZATION: Repeat top tools at the end
        # This exploits the U-shaped attention curve from "Lost in the Middle" research
        if top_tools_for_recency and full_tool_count > 3:
            recency_section = ["\n## Most Relevant for This Query\n"]
            recency_section.append(
                "Based on your request, these tools are most likely to help:\n"
            )
            for tool, score in top_tools_for_recency[:2]:  # Top 2 only to save tokens
                tool_name = getattr(tool, 'name', str(tool))
                tool_desc = getattr(tool, 'description', '')
                short_desc = tool_desc.split('.')[0] if tool_desc else ""
                recency_section.append(f"- **{tool_name}**: {short_desc}")

            result_sections.append("\n".join(recency_section))
            logger.debug(
                f"Applied primacy/recency optimization: repeated top {len(top_tools_for_recency[:2])} tools at end"
            )

        return "\n\n".join(result_sections)

    def _apply_primacy_recency(
        self,
        tools: List[Any],
        full_descriptions: List[str],
        conversation_context: str
    ) -> str:
        """
        Apply primacy/recency optimization when all tools fit.

        Reorders tools so most relevant appear at START and END of the list,
        with less relevant tools in the middle. This exploits the U-shaped
        attention curve where LLMs attend best to beginning and end content.

        Args:
            tools: Original tool list
            full_descriptions: Full formatted descriptions
            conversation_context: User query for relevance scoring

        Returns:
            Optimized tool descriptions string
        """
        if len(tools) <= 3:
            # Too few tools to optimize
            return "\n\n".join(full_descriptions)

        # Rank tools
        tool_relevance = self._rank_tool_relevance(tools, conversation_context)

        # Split into high/medium/low relevance tiers using the operator-tunable
        # primacy/recency fraction (cascading: prompt_runtime.primacy_recency_top_fraction).
        n = len(tools)
        _top_fraction = float(self._runtime_tuning.get("primacy_recency_top_fraction", 0.25))
        _slot_count = max(2, int(n * _top_fraction))
        top_count = _slot_count
        bottom_count = _slot_count

        top_indices = [i for i, _ in tool_relevance[:top_count]]
        middle_indices = [i for i, _ in tool_relevance[top_count:-bottom_count]] if n > top_count + bottom_count else []
        bottom_indices = [i for i, _ in tool_relevance[-bottom_count:]] if n > top_count else []

        # Reorder: top at start, bottom in middle, top repeated at end
        # Structure: [top tools] [low relevance] [top tools repeated as summary]
        ordered_descriptions = []

        # Start with top tools (full descriptions)
        for i in top_indices:
            ordered_descriptions.append(full_descriptions[i])

        # Middle section: less relevant tools
        for i in middle_indices + bottom_indices:
            ordered_descriptions.append(full_descriptions[i])

        # End with reminder of top tools (short form for recency)
        if len(top_indices) >= 2:
            recency_hints = ["\n---", "**Quick reference - most relevant tools:**"]
            for i in top_indices[:2]:
                tool_name = getattr(tools[i], 'name', str(tools[i]))
                recency_hints.append(f"- {tool_name}")
            ordered_descriptions.append("\n".join(recency_hints))

        return "\n\n".join(ordered_descriptions)
    
    def _format_tool_description(self, tool: Any) -> str:
        """Format tool as description text"""
        name = getattr(tool, 'name', str(tool))
        desc = getattr(tool, 'description', 'No description')
        
        # Try to get schema if available
        schema = getattr(tool, 'args_schema', None)
        
        result = [f"### {name}", f"{desc}"]
        
        if schema:
            try:
                # Format schema fields
                if hasattr(schema, 'schema'):
                    schema_dict = schema.schema()
                    properties = schema_dict.get('properties', {})
                    if properties:
                        result.append("\n**Parameters:**")
                        for prop_name, prop_info in properties.items():
                            prop_type = prop_info.get('type', 'any')
                            prop_desc = prop_info.get('description', '')
                            result.append(f"- `{prop_name}` ({prop_type}): {prop_desc}")
            except Exception as e:
                logger.debug(f"Could not format schema for {name}: {e}")
        
        return "\n".join(result)
    
    def _rank_tool_relevance(
        self,
        tools: List[Any],
        conversation_context: str
    ) -> List[Tuple[int, float]]:
        """
        Rank tools by relevance to conversation context.

        Uses a multi-tier approach based on "Lost in the Middle" research:
        1. Semantic similarity via embeddings (when available) - most accurate
        2. Keyword matching fallback - simple but effective

        Returns list of (index, score) tuples in relevance order.
        Scores are normalized 0-1 for consistency between methods.
        """
        if not conversation_context:
            # No context, return original order with neutral scores
            return [(i, 0.5) for i in range(len(tools))]

        # Try semantic similarity first (requires ecosystem_id and db)
        semantic_scores = self._rank_tools_semantic(tools, conversation_context)
        if semantic_scores:
            logger.debug(f"Using semantic tool ranking for {len(tools)} tools")
            return semantic_scores

        # Fallback to keyword matching
        logger.debug(f"Using keyword tool ranking for {len(tools)} tools (semantic unavailable)")
        return self._rank_tools_keyword(tools, conversation_context)

    def _rank_tools_semantic(
        self,
        tools: List[Any],
        conversation_context: str
    ) -> Optional[List[Tuple[int, float]]]:
        """
        Rank tools using semantic similarity with embeddings.

        Requires ecosystem_id and db session. Returns None if unavailable.
        Uses cached tool embeddings from MCPDiscoveredTool.description_embedding.
        """
        if not self.ecosystem_id or not self._db:
            return None

        try:
            import numpy as np
            from modules.utils import get_embedding
            from modules.models import MCPDiscoveredTool, MCPServerInstance

            # Get embedding for the query context.
            # `operation` tag attributes the resulting UnifiedCostRecord to
            # the prompt-budget subsystem for the cost.attribution_quality
            # integrity check; otherwise these per-turn embedding calls
            # write unattributed rows at conversation cadence.
            query_embedding = get_embedding(
                conversation_context,
                ecosystem_id=self.ecosystem_id,
                operation="prompt_budget.query_embedding",
            )
            if not query_embedding:
                return None

            query_vec = np.array(query_embedding)
            query_norm = np.linalg.norm(query_vec)
            if query_norm == 0:
                return None

            # Build a mapping of tool names to their embeddings from DB
            tool_embeddings = {}
            discovered_tools = self._db.query(MCPDiscoveredTool).join(
                MCPServerInstance
            ).filter(
                MCPServerInstance.ecosystem_id == self.ecosystem_id,
                MCPDiscoveredTool.description_embedding.isnot(None)
            ).all()

            for dt in discovered_tools:
                tool_embeddings[dt.tool_name] = dt.description_embedding

            # Score each tool
            relevance_scores = []
            for i, tool in enumerate(tools):
                tool_name = getattr(tool, 'name', str(tool))
                score = 0.0

                if tool_name in tool_embeddings:
                    tool_vec = np.array(tool_embeddings[tool_name])
                    tool_norm = np.linalg.norm(tool_vec)
                    if tool_norm > 0:
                        # Cosine similarity (range -1 to 1, normalize to 0-1)
                        similarity = np.dot(query_vec, tool_vec) / (query_norm * tool_norm)
                        score = (similarity + 1) / 2  # Normalize to 0-1

                relevance_scores.append((i, score))

            # Sort by score descending
            relevance_scores.sort(key=lambda x: -x[1])
            return relevance_scores

        except ImportError as e:
            logger.debug(f"Semantic ranking unavailable (import error): {e}")
            return None
        except Exception as e:
            logger.warning(f"Semantic ranking failed, falling back to keyword: {e}")
            return None

    def _rank_tools_keyword(
        self,
        tools: List[Any],
        conversation_context: str
    ) -> List[Tuple[int, float]]:
        """
        Rank tools using keyword matching (fallback method).

        Returns list of (index, score) tuples with scores normalized 0-1.
        """
        context_lower = conversation_context.lower()
        context_words = set(context_lower.split()) - _KEYWORD_STOP_WORDS

        if not context_words:
            return [(i, 0.5) for i in range(len(tools))]

        relevance_scores = []
        max_possible = len(context_words)

        for i, tool in enumerate(tools):
            name = getattr(tool, 'name', '').lower()
            desc = getattr(tool, 'description', '').lower()

            # Count keyword matches
            tool_words = set((name + ' ' + desc).split()) - _KEYWORD_STOP_WORDS
            matches = len(context_words & tool_words)

            # Normalize score to 0-1
            score = matches / max_possible if max_possible > 0 else 0.0
            relevance_scores.append((i, score))

        # Sort by score descending, then by original index for stability
        relevance_scores.sort(key=lambda x: (-x[1], x[0]))
        return relevance_scores

