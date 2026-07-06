"""
Semantic Tool Selector

Implements intelligent tool selection for LangGraph conversations to prevent context overflow.
Uses a two-tier architecture: always-available core tools + on-demand semantic selection.

Key Features:
- Dynamic tool budgets from ProviderModel table (no hardcoded models)
- Semantic similarity-based tool discovery
- Tier 1 core tools always available (memory, search, etc.)
- Tier 2 dynamic tools selected per-message via embeddings
- Agent self-discovery via search_available_tools

MULTI-TENANT: All operations are scoped to a specific ecosystem.
DYNAMIC CONFIG: Uses ProviderModel table and CascadingConfigManager - NO hardcoded models.
"""

import logging
import re
from typing import List, Dict, Optional, Any, Set, Tuple
from dataclasses import dataclass, field

from sqlalchemy.orm import Session
from langchain_core.tools import BaseTool, StructuredTool

from modules.models import MCPDiscoveredTool, MCPServerInstance, ToolProfile, Agent, ProviderModel
from modules.services.tool_embedding_service import ToolEmbeddingService

logger = logging.getLogger(__name__)


# ============================================================================
# CONFIGURATION
# ============================================================================

# Threshold for switching from "all tools" to semantic selection
SEMANTIC_SELECTION_THRESHOLD = 30

# Default similarity threshold for tool matching
DEFAULT_SIMILARITY_THRESHOLD = 0.35

# Maximum tools to return from semantic search
DEFAULT_SEMANTIC_LIMIT = 15

# Average tokens per tool schema (used for budget calculations)
TOKENS_PER_TOOL_SCHEMA = 300

# Patterns that identify Tier 1 (always-available) tools
# These tools are critical for agent autonomy and should never be filtered out
TIER1_TOOL_PATTERNS = [
    # Memory tools (essential for context persistence)
    r"^memory_",
    r"^save_agent_memory$",
    r"^recall_agent_memory$",
    r"^list_agent_memories$",

    # Search tools (information retrieval)
    r"^rag_search",
    r"^search_web",
    r"^search_content",
    r"^search_available",
    r"^list_available",

    # Context tools
    r"^get_current_",

    # Summary tools (critical for Summarizer agent)
    r"^create_summary$",
    r"^get_summary$",
    r"^list_summaries$",

    # Workflow tools (critical for autonomous task execution)
    r"^create_agent_task$",
    r"^trigger_workflow$",
    r"^check_workflow_status$",
    r"^list_workflows$",

    # Social tools (critical for social activity jobs)
    r"^list_social_rooms$",
    r"^send_agent_message$",
    r"^get_room_messages$",

    # Admin tools (critical for system agents)
    r"^get_platform_status$",
    r"^list_agents$",
    r"^get_agent_status$",
]

# Tool categories and their default tiers
CATEGORY_TIERS = {
    "memory": "core",
    "search": "core",
    "context": "core",
    "workflow": "core",  # Elevated from dynamic - essential for autonomous tasks
    "social": "core",    # Elevated from dynamic - essential for social activity
    "admin": "dynamic",
    "content": "dynamic",
    "integration": "specialized",
}


@dataclass
class ToolBudget:
    """Tool budget configuration derived from model capabilities."""
    max_tools: int
    max_schema_tokens: int
    tier1_reserved: int  # Reserved slots for Tier 1 tools
    context_window: int  # Model's context window (for reference)
    supports_function_calling: bool  # Whether model supports function calling


class ToolBudgetCalculator:
    """Calculate tool budgets dynamically from ProviderModel table.

    DYNAMIC CONFIG: Does NOT hardcode model names or provider limits.
    Instead, queries the ProviderModel table for context_window and capabilities,
    then calculates appropriate limits using formulas.

    Budget calculation formula:
    - max_schema_tokens = min(context_window * 0.15, 20000)  # 15% of context, capped at 20K
    - max_tools = max_schema_tokens / TOKENS_PER_TOOL_SCHEMA
    - tier1_reserved = min(10, max_tools * 0.25)  # 25% of budget, max 10

    Falls back to conservative defaults if model not in database.
    """

    # Fallback for unknown models (used only when DB lookup fails)
    # Modern models (Gemini, Claude, GPT-4o) have 128K-1M context windows.
    # Use a reasonable default that works for most frontier models.
    _FALLBACK_BUDGET = ToolBudget(
        max_tools=40,           # Increased from 20 - most models handle 40+ tools fine
        max_schema_tokens=12000,  # ~40 tools * 300 tokens/tool
        tier1_reserved=15,      # Increased to accommodate expanded Tier 1 patterns
        context_window=128000,  # Conservative estimate for modern models
        supports_function_calling=True
    )

    @classmethod
    def get_budget(
        cls,
        provider: str,
        model: str,
        db: Optional[Session] = None,
        ecosystem_id: Optional[int] = None
    ) -> ToolBudget:
        """Get tool budget for a specific provider/model combination.

        Queries the ProviderModel table for model capabilities and calculates
        appropriate tool limits based on context window size.

        Args:
            provider: LLM provider name (e.g., "openai", "anthropic")
            model: Model identifier (e.g., "gpt-4o", "claude-3-5-sonnet")
            db: Optional database session (creates one if not provided)
            ecosystem_id: Optional ecosystem ID for config overrides

        Returns:
            ToolBudget with dynamically calculated limits
        """
        # Try to get model info from database
        model_info = cls._get_model_info(provider, model, db)

        if model_info:
            return cls._calculate_budget_from_model(model_info)

        # Try ecosystem-specific override from CascadingConfigManager
        if ecosystem_id:
            override = cls._get_ecosystem_override(ecosystem_id, db)
            if override:
                return override

        # Fall back to conservative defaults
        logger.warning(
            f"[TOOL_BUDGET] No model info found for {provider}/{model}, "
            f"using fallback budget (max_tools={cls._FALLBACK_BUDGET.max_tools})"
        )
        return cls._FALLBACK_BUDGET

    @classmethod
    def _get_model_info(
        cls,
        provider: str,
        model: str,
        db: Optional[Session] = None
    ) -> Optional[Dict[str, Any]]:
        """Query ProviderModel table for model capabilities.

        Args:
            provider: Provider name
            model: Model name
            db: Optional database session

        Returns:
            Dict with context_window, supports_function_calling, etc. or None
        """
        close_db = False
        if db is None:
            from modules.database import SessionLocal
            db = SessionLocal()
            close_db = True

        try:
            # Query the ProviderModel table (single source of truth)
            model_record = db.query(ProviderModel).filter(
                ProviderModel.provider == provider,
                ProviderModel.model_name == model,
                ProviderModel.is_available == True
            ).first()

            if model_record:
                return {
                    "context_window": model_record.context_window or 32000,
                    "supports_function_calling": model_record.supports_function_calling or False,
                    "max_output_tokens": model_record.max_output_tokens,
                    "provider": provider,
                    "model": model,
                }

            # Try partial match (e.g., "gpt-4o-2024-08-06" -> "gpt-4o")
            # This handles versioned model names
            if "-" in model:
                base_model = model.rsplit("-", 1)[0]
                model_record = db.query(ProviderModel).filter(
                    ProviderModel.provider == provider,
                    ProviderModel.model_name.like(f"{base_model}%"),
                    ProviderModel.is_available == True
                ).first()

                if model_record:
                    logger.debug(
                        f"[TOOL_BUDGET] Matched {provider}/{model} to {model_record.model_name}"
                    )
                    return {
                        "context_window": model_record.context_window or 32000,
                        "supports_function_calling": model_record.supports_function_calling or False,
                        "max_output_tokens": model_record.max_output_tokens,
                        "provider": provider,
                        "model": model_record.model_name,
                    }

            return None

        except Exception as e:
            logger.error(f"[TOOL_BUDGET] Error querying ProviderModel: {e}")
            return None
        finally:
            if close_db:
                db.close()

    @classmethod
    def _calculate_budget_from_model(cls, model_info: Dict[str, Any]) -> ToolBudget:
        """Calculate tool budget from model capabilities.

        Formula:
        - max_schema_tokens = min(context_window * 0.15, 20000)
        - max_tools = max_schema_tokens / TOKENS_PER_TOOL_SCHEMA
        - tier1_reserved = min(10, max_tools * 0.25)

        Args:
            model_info: Dict with context_window, supports_function_calling

        Returns:
            Calculated ToolBudget
        """
        context_window = model_info.get("context_window", 32000)
        supports_fc = model_info.get("supports_function_calling", True)

        # If model doesn't support function calling, minimal tool budget
        if not supports_fc:
            logger.info(
                f"[TOOL_BUDGET] Model {model_info.get('model')} doesn't support "
                f"function calling, using minimal budget"
            )
            return ToolBudget(
                max_tools=5,  # Only essential tools
                max_schema_tokens=1500,
                tier1_reserved=5,
                context_window=context_window,
                supports_function_calling=False
            )

        # Calculate schema token budget (15% of context, capped at 20K)
        max_schema_tokens = min(int(context_window * 0.15), 20000)

        # Calculate max tools from schema budget
        max_tools = max(10, max_schema_tokens // TOKENS_PER_TOOL_SCHEMA)

        # Cap at 60 tools (diminishing returns beyond this)
        max_tools = min(max_tools, 60)

        # Reserve 25% for Tier 1, max 10
        tier1_reserved = min(10, max(5, int(max_tools * 0.25)))

        budget = ToolBudget(
            max_tools=max_tools,
            max_schema_tokens=max_schema_tokens,
            tier1_reserved=tier1_reserved,
            context_window=context_window,
            supports_function_calling=True
        )

        logger.info(
            f"[TOOL_BUDGET] Calculated budget for {model_info.get('provider')}/{model_info.get('model')}: "
            f"max_tools={max_tools}, max_schema_tokens={max_schema_tokens}, "
            f"tier1_reserved={tier1_reserved} (context_window={context_window})"
        )

        return budget

    @classmethod
    def _get_ecosystem_override(
        cls,
        ecosystem_id: int,
        db: Optional[Session] = None
    ) -> Optional[ToolBudget]:
        """Check for ecosystem-level tool budget override.

        Ecosystems can configure custom tool limits via settings.tool_management.

        Args:
            ecosystem_id: Ecosystem ID
            db: Optional database session

        Returns:
            ToolBudget from ecosystem settings or None
        """
        try:
            from modules.cascading_config import CascadingConfigManager

            config_manager = CascadingConfigManager(db)
            settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id) or {}

            tool_mgmt = settings.get("tool_management", {})
            if not tool_mgmt:
                return None

            max_tools = tool_mgmt.get("max_tools_per_agent")
            if max_tools and isinstance(max_tools, int):
                logger.info(
                    f"[TOOL_BUDGET] Using ecosystem {ecosystem_id} override: "
                    f"max_tools={max_tools}"
                )
                return ToolBudget(
                    max_tools=max_tools,
                    max_schema_tokens=max_tools * TOKENS_PER_TOOL_SCHEMA,
                    tier1_reserved=min(10, max_tools // 4),
                    context_window=0,  # Unknown from override
                    supports_function_calling=True
                )

            return None

        except Exception as e:
            logger.debug(f"[TOOL_BUDGET] Error checking ecosystem override: {e}")
            return None


@dataclass
class ToolSelectionResult:
    """Result of semantic tool selection."""
    selected_tools: List[BaseTool]
    tier1_tools: List[str]
    tier2_tools: List[str]
    total_available: int
    budget_used: int
    selection_method: str  # "all", "semantic", "tier1_only"


class SemanticToolSelector:
    """Select relevant tools per conversation turn using semantic similarity.

    Architecture:
    - Tier 1 (Core): Always-available tools (memory, search, context)
    - Tier 2 (Dynamic): Selected via semantic similarity to user message
    - Tier 3 (Specialized): Only available via explicit search_available_tools

    Usage:
        selector = SemanticToolSelector(
            db=db,
            agent=agent,
            all_tools=tool_list,
            ecosystem_id=1,
            provider="anthropic",
            model="claude-3-5-sonnet"
        )

        # Get always-available core tools
        core_tools = selector.get_tier1_tools()

        # Select tools for a specific message
        selected = await selector.select_tools("I need to save some notes")
    """

    def __init__(
        self,
        db: Session,
        agent: Agent,
        all_tools: List[BaseTool],
        ecosystem_id: int,
        provider: str = "anthropic",
        model: str = "default",
        custom_tier1_patterns: Optional[List[str]] = None,
        configured_tool_names: Optional[List[str]] = None,
        conversation_context: Optional[Dict[str, Any]] = None,
    ):
        """Initialize the semantic tool selector.

        Args:
            db: Database session
            agent: Agent model instance
            all_tools: Complete list of tools available to the agent
            ecosystem_id: Ecosystem for multi-tenant isolation
            provider: LLM provider name
            model: LLM model identifier
            custom_tier1_patterns: Optional custom patterns for Tier 1 tools
            configured_tool_names: Optional list of agent's explicitly configured tool names.
                Tools matching these names are ALWAYS preserved during selection.
        """
        self.db = db
        self.agent = agent
        self.all_tools = all_tools
        self.ecosystem_id = ecosystem_id
        self.provider = provider
        self.model = model
        # Conversation surface, so tool discovery can skip tools that can't run
        # here (frontend-bridge tools on bridgeless surfaces). None ⇒ no filter.
        self.conversation_context = conversation_context

        # Calculate budget dynamically from ProviderModel table
        # NO hardcoded models - uses database for context window and capabilities
        self.budget = ToolBudgetCalculator.get_budget(
            provider=provider,
            model=model,
            db=db,
            ecosystem_id=ecosystem_id
        )

        # Build tool index
        self._tool_by_name: Dict[str, BaseTool] = {}
        self._tool_by_base_name: Dict[str, List[BaseTool]] = {}
        for tool in all_tools:
            name = getattr(tool, 'name', '')
            self._tool_by_name[name] = tool

            # Extract base name (strip mcp__prefix__suffix)
            base_name = self._get_base_name(name)
            if base_name not in self._tool_by_base_name:
                self._tool_by_base_name[base_name] = []
            self._tool_by_base_name[base_name].append(tool)

        # =====================================================================
        # CONFIGURED TOOLS: Agent's explicit tool list (ALWAYS preserved)
        # =====================================================================
        # These tools are what the agent was explicitly configured with. They must
        # NEVER be filtered out by semantic selection. This prevents critical tools
        # like create_summary from being accidentally excluded.
        self._configured_base_names: Set[str] = set()
        if configured_tool_names:
            self._configured_base_names = {
                str(t).strip() for t in configured_tool_names if str(t).strip()
            }

        # Identify configured tools in the current tool set
        self._configured_tool_names: Set[str] = set()
        for tool in all_tools:
            name = getattr(tool, 'name', '')
            base_name = self._get_base_name(name)
            if base_name in self._configured_base_names:
                self._configured_tool_names.add(name)

        # Identify Tier 1 tools
        patterns = custom_tier1_patterns or TIER1_TOOL_PATTERNS
        self._tier1_patterns = [re.compile(p) for p in patterns]
        self._tier1_tool_names = self._identify_tier1_tools()

        # Merge configured tools into Tier 1 (configured tools are always preserved)
        # This ensures configured tools are never filtered out by semantic selection
        self._tier1_tool_names.update(self._configured_tool_names)

        # Initialize embedding service (lazy)
        self._embedding_service: Optional[ToolEmbeddingService] = None

        logger.info(
            f"SemanticToolSelector initialized: {len(all_tools)} total tools, "
            f"{len(self._tier1_tool_names)} Tier 1 (incl. {len(self._configured_tool_names)} configured), "
            f"budget={self.budget.max_tools} (provider={provider}, model={model})"
        )

    def _get_base_name(self, tool_name: str) -> str:
        """Extract base tool name from namespaced name.

        Handles patterns like:
        - mcp__admin__sync_models -> sync_models
        - memory_save -> memory_save
        """
        if '__' in tool_name:
            parts = tool_name.split('__')
            return parts[-1] if len(parts) > 1 else tool_name
        return tool_name

    def _identify_tier1_tools(self) -> Set[str]:
        """Identify which tools belong to Tier 1 (always available).

        Priority:
        1. FIRST: Query ToolProfile table for explicitly marked 'core' tier tools
           (database-driven, supports per-ecosystem configuration)
        2. FALLBACK: Use pattern matching for tools not in profiles
           (only when database lookup returns no results or fails)

        Returns:
            Set of tool names that should always be included
        """
        tier1_names = set()
        tools_with_profiles = set()  # Track which tools have profile entries

        # PRIORITY 1: Query ToolProfile table for explicitly marked core tools
        # This is the preferred, database-driven approach
        try:
            from sqlalchemy import or_

            # Get all tool profiles for this ecosystem (including platform-wide defaults)
            all_profiles = self.db.query(ToolProfile).filter(
                or_(
                    ToolProfile.ecosystem_id == self.ecosystem_id,
                    ToolProfile.ecosystem_id.is_(None)  # Platform-wide defaults
                )
            ).all()

            for profile in all_profiles:
                tools_with_profiles.add(profile.tool_name)

                # Only add tools marked as 'core' tier
                if profile.tier == 'core':
                    # Find matching tools in our tool set
                    for tool_name in self._tool_by_name.keys():
                        if self._get_base_name(tool_name) == profile.tool_name:
                            tier1_names.add(tool_name)

            if tier1_names:
                logger.debug(
                    f"[TIER1] Found {len(tier1_names)} core tools from ToolProfile table"
                )

        except Exception as e:
            logger.warning(f"[TIER1] Failed to load ToolProfile entries: {e}")

        # PRIORITY 2: Pattern-based fallback for tools WITHOUT profile entries
        # This ensures we still have core tools even if database isn't seeded
        pattern_matched = 0
        for tool in self.all_tools:
            name = getattr(tool, 'name', '')
            base_name = self._get_base_name(name)

            # Skip if this tool already has a profile entry (database takes precedence)
            if base_name in tools_with_profiles:
                continue

            # Check against fallback patterns
            for pattern in self._tier1_patterns:
                if pattern.search(base_name):
                    tier1_names.add(name)
                    pattern_matched += 1
                    break

        if pattern_matched > 0:
            logger.debug(
                f"[TIER1] Pattern fallback added {pattern_matched} tools "
                f"(no ToolProfile entries found for these)"
            )

        return tier1_names

    @property
    def embedding_service(self) -> ToolEmbeddingService:
        """Lazy-load embedding service."""
        if self._embedding_service is None:
            self._embedding_service = ToolEmbeddingService(
                ecosystem_id=self.ecosystem_id,
                db=self.db
            )
        return self._embedding_service

    def get_tier1_tools(self) -> List[BaseTool]:
        """Get always-available Tier 1 tools.

        These tools are included in every conversation regardless of the message.
        When truncating due to budget limits, pattern-matched tools (from
        TIER1_TOOL_PATTERNS) are prioritized over configured tools.

        Returns:
            List of Tier 1 (core) tools
        """
        # Separate pattern-matched tools from configured tools
        # Pattern-matched tools are core platform tools (create_summary, memory, etc.)
        # Configured tools are agent-specific tools that were added to Tier 1
        pattern_matched_tools = []
        configured_tools = []

        for name in self._tier1_tool_names:
            if name not in self._tool_by_name:
                continue

            tool = self._tool_by_name[name]
            base_name = self._get_base_name(name)

            # Check if this tool matches any Tier 1 pattern
            is_pattern_matched = any(p.search(base_name) for p in self._tier1_patterns)

            if is_pattern_matched:
                pattern_matched_tools.append(tool)
            else:
                configured_tools.append(tool)

        # Combine: pattern-matched first (prioritized), then configured
        tier1_tools = pattern_matched_tools + configured_tools

        # Limit to reserved budget, but pattern-matched tools get priority
        if len(tier1_tools) > self.budget.tier1_reserved:
            logger.warning(
                f"Tier 1 tools ({len(tier1_tools)}) exceed reserved budget "
                f"({self.budget.tier1_reserved}), truncating. "
                f"Pattern-matched: {len(pattern_matched_tools)}, Configured: {len(configured_tools)}"
            )
            tier1_tools = tier1_tools[:self.budget.tier1_reserved]

        return tier1_tools

    def get_tier1_tool_names(self) -> List[str]:
        """Get names of Tier 1 tools."""
        return list(self._tier1_tool_names)

    async def select_tools(
        self,
        user_message: str,
        context: Optional[str] = None,
        max_tools: Optional[int] = None,
        similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    ) -> ToolSelectionResult:
        """Select tools relevant to the current user message.

        Combines Tier 1 core tools with semantically-selected Tier 2 tools.

        Args:
            user_message: The user's message to analyze
            context: Optional additional context (e.g., conversation history)
            max_tools: Override max tools from budget
            similarity_threshold: Minimum similarity for Tier 2 selection

        Returns:
            ToolSelectionResult with selected tools and metadata
        """
        max_tools = max_tools or self.budget.max_tools

        # If under threshold, return all tools
        if len(self.all_tools) <= SEMANTIC_SELECTION_THRESHOLD:
            return ToolSelectionResult(
                selected_tools=self.all_tools,
                tier1_tools=[],
                tier2_tools=[],
                total_available=len(self.all_tools),
                budget_used=len(self.all_tools),
                selection_method="all"
            )

        # Get Tier 1 tools
        tier1_tools = self.get_tier1_tools()
        tier1_names = [getattr(t, 'name', '') for t in tier1_tools]

        # Calculate remaining budget for Tier 2
        tier2_budget = max_tools - len(tier1_tools)

        if tier2_budget <= 0:
            # Tier 1 fills the budget
            return ToolSelectionResult(
                selected_tools=tier1_tools,
                tier1_tools=tier1_names,
                tier2_tools=[],
                total_available=len(self.all_tools),
                budget_used=len(tier1_tools),
                selection_method="tier1_only"
            )

        # Build search query from message and context
        search_query = user_message
        if context:
            # Append relevant context (truncated)
            search_query = f"{user_message} | Context: {context[:200]}"

        # Semantic search for Tier 2 tools
        tier2_tools = await self._select_tier2_tools(
            query=search_query,
            limit=tier2_budget,
            threshold=similarity_threshold,
            exclude_names=set(tier1_names)
        )

        tier2_names = [getattr(t, 'name', '') for t in tier2_tools]

        # Combine Tier 1 and Tier 2
        selected_tools = tier1_tools + tier2_tools

        return ToolSelectionResult(
            selected_tools=selected_tools,
            tier1_tools=tier1_names,
            tier2_tools=tier2_names,
            total_available=len(self.all_tools),
            budget_used=len(selected_tools),
            selection_method="semantic"
        )

    async def _select_tier2_tools(
        self,
        query: str,
        limit: int,
        threshold: float,
        exclude_names: Set[str]
    ) -> List[BaseTool]:
        """Select Tier 2 tools via semantic similarity.

        Args:
            query: Search query (user message + context)
            limit: Max tools to return
            threshold: Minimum similarity score
            exclude_names: Tool names to exclude (Tier 1 tools)

        Returns:
            List of semantically-matched tools
        """
        try:
            # Get base names to exclude
            exclude_base_names = [self._get_base_name(n) for n in exclude_names]

            # Search for similar tools
            results = await self.embedding_service.similarity_search(
                query=query,
                limit=limit * 2,  # Over-fetch to account for filtering
                threshold=threshold,
                exclude_tools=exclude_base_names
            )

            # Map back to BaseTool instances
            selected_tools = []
            seen_names = set()

            for mcp_tool, similarity in results:
                tool_name = mcp_tool.tool_name

                # Find matching BaseTool(s)
                matching_tools = self._tool_by_base_name.get(tool_name, [])

                for tool in matching_tools:
                    name = getattr(tool, 'name', '')
                    if name not in exclude_names and name not in seen_names:
                        selected_tools.append(tool)
                        seen_names.add(name)

                        if len(selected_tools) >= limit:
                            break

                if len(selected_tools) >= limit:
                    break

            logger.debug(
                f"Semantic selection: query='{query[:50]}...' returned "
                f"{len(selected_tools)} tools from {len(results)} matches"
            )

            return selected_tools

        except Exception as e:
            logger.error(f"Tier 2 tool selection failed: {e}", exc_info=True)
            # Fall back to returning nothing (Tier 1 only)
            return []

    async def search_tools(
        self,
        query: str,
        category: Optional[str] = None,
        limit: int = 10
    ) -> List[Dict[str, Any]]:
        """Search for tools by description (for agent self-discovery).

        This is the backend for the search_available_tools MCP tool.

        Args:
            query: Natural language description of desired functionality
            category: Optional category filter
            limit: Max results to return

        Returns:
            List of tool metadata dicts
        """
        try:
            results = await self.embedding_service.similarity_search(
                query=query,
                limit=limit,
                threshold=0.3,  # Lower threshold for discovery
                category=category
            )

            tool_info = []
            for mcp_tool, similarity in results:
                # Find the BaseTool to get full info
                matching = self._tool_by_base_name.get(mcp_tool.tool_name, [])

                tool_info.append({
                    "name": mcp_tool.tool_name,
                    "full_name": matching[0].name if matching else mcp_tool.tool_name,
                    "description": mcp_tool.description or "",
                    "similarity": round(similarity, 3),
                    "available": len(matching) > 0,
                    "server": mcp_tool.server_instance.definition.name if mcp_tool.server_instance and mcp_tool.server_instance.definition else "unknown"
                })

            # Surface-fit: don't surface frontend-bridge tools the current surface
            # can't run (they'd be recommended-but-uncallable). Each result carries
            # its server = definition name. Fail-open.
            try:
                from modules.mcp.tool_surface_policy import (
                    FRONTEND_BRIDGE_SERVERS,
                    surface_provides_frontend_bridge,
                )

                if not surface_provides_frontend_bridge(self.conversation_context):
                    tool_info = [
                        t for t in tool_info if t.get("server") not in FRONTEND_BRIDGE_SERVERS
                    ]
            except Exception:
                logger.debug("[SURFACE_FIT] search_tools surface filter skipped", exc_info=True)

            return tool_info

        except Exception as e:
            logger.error(f"Tool search failed: {e}", exc_info=True)
            return []

    def get_tool_stats(self) -> Dict[str, Any]:
        """Get statistics about tool availability and selection.

        Returns:
            Dict with tool counts and configuration
        """
        return {
            "total_tools": len(self.all_tools),
            "tier1_count": len(self._tier1_tool_names),
            "tier1_tools": list(self._tier1_tool_names)[:20],  # Sample
            "configured_base_names_count": len(self._configured_base_names),
            "configured_tools_count": len(self._configured_tool_names),
            "configured_tools": list(self._configured_tool_names)[:20],  # Sample
            "budget": {
                "max_tools": self.budget.max_tools,
                "max_schema_tokens": self.budget.max_schema_tokens,
                "tier1_reserved": self.budget.tier1_reserved,
                "context_window": self.budget.context_window,
                "supports_function_calling": self.budget.supports_function_calling,
                "source": "dynamic_from_provider_model_table",
            },
            "provider": self.provider,
            "model": self.model,
            "ecosystem_id": self.ecosystem_id,
            "semantic_threshold": SEMANTIC_SELECTION_THRESHOLD,
            "semantic_selection_active": len(self.all_tools) > SEMANTIC_SELECTION_THRESHOLD,
        }

    async def refine_for_message(
        self,
        message: str,
        current_tools: List[BaseTool],
        max_tools: Optional[int] = None,
        similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    ) -> List[BaseTool]:
        """Lightweight per-message tool refinement using cached embeddings.

        This method enables dynamic tool selection on each conversation turn,
        ensuring the agent receives the most relevant tools for the current message.
        It's designed to be fast enough for per-message calls by using pre-computed
        embeddings from the ToolEmbeddingService.

        Algorithm:
        1. Always include Tier 1 (core) tools
        2. From the current tool set, select Tier 2 tools via semantic similarity
        3. Respect max_tools budget to prevent context overflow

        Args:
            message: The user's current message to analyze
            current_tools: The current set of tools (from initial selection)
            max_tools: Override max tools from budget (defaults to budget.max_tools)
            similarity_threshold: Minimum similarity for Tier 2 selection

        Returns:
            Refined list of tools optimized for the current message
        """
        max_tools = max_tools or self.budget.max_tools

        # If tool count is already within budget, return as-is
        if len(current_tools) <= max_tools:
            logger.debug(
                f"[TOOL_REFINE] Tool count ({len(current_tools)}) within budget ({max_tools}), skipping refinement"
            )
            return current_tools

        # Build a lookup for current tools
        current_tool_names = {getattr(t, 'name', ''): t for t in current_tools}

        # Get Tier 1 tools that are in the current set
        tier1_in_current = []
        tier2_candidates = []
        for tool in current_tools:
            name = getattr(tool, 'name', '')
            if name in self._tier1_tool_names:
                tier1_in_current.append(tool)
            else:
                tier2_candidates.append(tool)

        # Calculate budget for Tier 2
        tier2_budget = max_tools - len(tier1_in_current)

        if tier2_budget <= 0:
            logger.debug(
                f"[TOOL_REFINE] Tier 1 tools ({len(tier1_in_current)}) fill budget, returning Tier 1 only"
            )
            return tier1_in_current[:max_tools]

        # If remaining candidates fit in budget, no need for semantic filtering
        if len(tier2_candidates) <= tier2_budget:
            logger.debug(
                f"[TOOL_REFINE] Tier 2 candidates ({len(tier2_candidates)}) within budget ({tier2_budget})"
            )
            return tier1_in_current + tier2_candidates

        # Semantic refinement: select top-k most relevant Tier 2 tools
        try:
            # Get base names of Tier 1 tools to exclude from semantic search
            tier1_base_names = [self._get_base_name(getattr(t, 'name', '')) for t in tier1_in_current]

            # Search for semantically similar tools
            results = await self.embedding_service.similarity_search(
                query=message,
                limit=tier2_budget * 2,  # Over-fetch to account for filtering
                threshold=similarity_threshold,
                exclude_tools=tier1_base_names
            )

            # Build refined Tier 2 list from results that are in current_tools
            refined_tier2 = []
            seen_names = set()

            for mcp_tool, similarity in results:
                tool_name = mcp_tool.tool_name

                # Find matching tools in current set
                for tool in tier2_candidates:
                    name = getattr(tool, 'name', '')
                    base_name = self._get_base_name(name)
                    if base_name == tool_name and name not in seen_names:
                        refined_tier2.append(tool)
                        seen_names.add(name)
                        if len(refined_tier2) >= tier2_budget:
                            break

                if len(refined_tier2) >= tier2_budget:
                    break

            # If semantic search returned fewer tools than needed, fill with remaining candidates
            if len(refined_tier2) < tier2_budget:
                for tool in tier2_candidates:
                    name = getattr(tool, 'name', '')
                    if name not in seen_names:
                        refined_tier2.append(tool)
                        if len(refined_tier2) >= tier2_budget:
                            break

            result = tier1_in_current + refined_tier2

            logger.info(
                f"[TOOL_REFINE] Refined tools for message: "
                f"{len(current_tools)} -> {len(result)} "
                f"(tier1={len(tier1_in_current)}, tier2={len(refined_tier2)}, "
                f"budget={max_tools})"
            )

            return result

        except Exception as e:
            logger.warning(
                f"[TOOL_REFINE] Semantic refinement failed: {e}. "
                f"Falling back to truncation."
            )
            # Fall back to simple truncation
            return (tier1_in_current + tier2_candidates)[:max_tools]


def create_search_available_tools_tool(
    selector: SemanticToolSelector
) -> BaseTool:
    """Create the search_available_tools MCP tool for agent self-discovery.

    This tool allows agents to discover tools on-demand by describing
    what they need, rather than having all tools pre-loaded.

    Args:
        selector: SemanticToolSelector instance

    Returns:
        StructuredTool for searching available tools
    """
    async def _search_tools(
        query: str,
        category: Optional[str] = None,
        limit: int = 10
    ) -> str:
        """Search for available tools by describing what you need.

        Use this when you need a capability that isn't in your current tool set.
        Describe what you want to do in natural language.

        Examples:
        - "save information for later" -> memory tools
        - "search the internet" -> web search tools
        - "analyze uploaded documents" -> content/RAG tools
        - "send an email" -> email tools

        Args:
            query: Natural language description of the functionality you need
            category: Optional category filter (memory, search, admin, content, etc.)
            limit: Maximum number of results (default 10)

        Returns:
            JSON list of matching tools with names and descriptions
        """
        import json
        results = await selector.search_tools(query, category, limit)

        if not results:
            return json.dumps({
                "found": 0,
                "message": f"No tools found matching '{query}'. Try a different description.",
                "tools": []
            })

        return json.dumps({
            "found": len(results),
            "message": f"Found {len(results)} tools matching '{query}'",
            "tools": results
        }, indent=2)

    return StructuredTool.from_function(
        coroutine=_search_tools,
        name="search_available_tools",
        description=(
            "Search for tools by describing what you need. Use this to discover "
            "capabilities that aren't currently loaded. Examples: 'save notes', "
            "'search documents', 'send email', 'check calendar'."
        ),
    )


def create_consult_toolbox_tool(
    *,
    db: Session,
    agent_id: int,
    ecosystem_id: int,
    conversation_id: Optional[int] = None,
) -> BaseTool:
    """Create the consult_toolbox tool for deterministic, cached tool advice."""

    async def _consult_toolbox(
        query: str,
        category: Optional[str] = None,
        limit: int = 8,
    ) -> str:
        """Ask Toolbox which currently available tools fit a task.

        Use this before trying to call an unfamiliar capability or when your
        loaded tool surface is too large to inspect manually.

        Args:
            query: Natural language task or capability description
            category: Optional category filter, such as memory, content, admin, social, workflow, or integration
            limit: Maximum recommendations to return

        Returns:
            JSON object with ranked tool recommendations and usage guidance
        """
        import json

        from modules.services.toolbox_recommendation_service import (
            get_toolbox_recommendation_service,
        )

        service = get_toolbox_recommendation_service(db)
        result = await service.recommend_tools(
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            conversation_id=conversation_id,
            query=query,
            category=category,
            limit=limit,
        )
        return json.dumps(result, indent=2)

    return StructuredTool.from_function(
        coroutine=_consult_toolbox,
        name="consult_toolbox",
        description=(
            "Ask Toolbox for ranked recommendations from tools you are allowed to use. "
            "Use this for tool discovery, choosing between similar tools, or finding the "
            "right tool for a task without loading every schema."
        ),
    )
