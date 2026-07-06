"""
System Prompt Templates for Structured Output and Agent Behavior

This module provides prompt templates that teach agents how to use structured output
effectively and defines core behavioral guidelines. These prompts are integrated
into agent system prompts when structured output is enabled.

Architecture:
- Used by modules/conversations/graph_factory.py and unified_prompt_builder.py
- Respects agent-specific instructions and persona
- Provides examples for each artifact type
- Includes provider-specific context
- Defines platform-wide behavioral expectations
"""

from typing import Optional, List, Dict, Any
import logging

logger = logging.getLogger(__name__)


# ============================================================================
# AGENT BEHAVIOR GUIDELINES (Cascading config key: agent.behavior_guidelines)
# ============================================================================

AGENT_BEHAVIOR_GUIDELINES = """## Response Guidelines
- Provide substantive responses; explain your assessment.
- Act rather than describe. Be direct.
- Include text with tool calls; call multiple tools in parallel.
- Summarize tool results before continuing.
"""

# Keep old name for backwards compatibility
AGENT_BEHAVIOR_GUIDELINES_CONCISE = AGENT_BEHAVIOR_GUIDELINES
AGENT_BEHAVIOR_GUIDELINES_DEFAULT = AGENT_BEHAVIOR_GUIDELINES


# ============================================================================
# ECOSYSTEM RESOURCES (Cascading config key: ecosystem.resources_context)
# ============================================================================

ECOSYSTEM_RESOURCES = """## Resources
- {document_count} documents in knowledge base
- Agents: {agent_names}
- Search via: {search_tools}
"""

# Keep old names for backwards compatibility
ECOSYSTEM_RESOURCES_CONCISE = ECOSYSTEM_RESOURCES
ECOSYSTEM_RESOURCES_DEFAULT = ECOSYSTEM_RESOURCES


# ============================================================================
# TOOL STRATEGY (Cascading config key: agent.tool_strategy)
# ============================================================================

TOOL_STRATEGY = """## Tool Usage
- Include text with tool calls; call independent tools in parallel
- Use tools for current info/actions, not general knowledge
- Cite sources and summarize results
"""

# Keep old names for backwards compatibility
TOOL_STRATEGY_CONCISE = TOOL_STRATEGY
TOOL_STRATEGY_DEFAULT = TOOL_STRATEGY


# ============================================================================
# MAIN STRUCTURED OUTPUT INSTRUCTIONS
# ============================================================================

# The verbose version has been removed - use CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS
# which provides the same guidance in ~60 lines instead of ~360


# ============================================================================
# CONTEXT-AWARE PROMPT BUILDER
# ============================================================================

def build_structured_system_prompt(
    agent_base_instructions: str,
    provider: str,
    model: str,
    ecosystem_id: int,
    available_tools: Optional[List[str]] = None,
    tool_categories: Optional[Dict[str, List[str]]] = None
) -> str:
    """
    Build complete system prompt with structured output instructions.
    
    This function combines:
    1. Agent's base instructions/persona
    2. Provider/model context
    3. Tool availability context
    4. Structured output instructions
    
    Args:
        agent_base_instructions: The agent's existing instructions/persona
        provider: LLM provider name (e.g., "openrouter")
        model: Model name (e.g., "openai/gpt-4")
        ecosystem_id: Ecosystem ID for context
        available_tools: Optional list of tool names
        tool_categories: Optional dict mapping categories to tool lists
    
    Returns:
        Complete system prompt with structured output instructions
    
    Example:
        >>> prompt = build_structured_system_prompt(
        ...     agent_base_instructions="You are a helpful research assistant.",
        ...     provider="openrouter",
        ...     model="openai/gpt-4",
        ...     ecosystem_id=1,
        ...     available_tools=["search", "summarize"]
        ... )
    """
    # Start with base instructions
    prompt_parts = [agent_base_instructions]
    
    # Add provider/model context
    context_section = f"""

---

## Your Configuration

- **Provider**: {provider}
- **Model**: {model}
- **Ecosystem ID**: {ecosystem_id}
"""
    
    # Add tool context if provided
    if available_tools:
        tool_count = len(available_tools)
        context_section += f"- **Available Tools**: {tool_count} tools"
        
        if tool_categories:
            category_count = len(tool_categories)
            context_section += f" across {category_count} categories\n"
            
            # List categories
            context_section += "\n### Tool Categories:\n"
            for category, tools in tool_categories.items():
                context_section += f"- **{category}**: {', '.join(tools[:5])}"
                if len(tools) > 5:
                    context_section += f" (+{len(tools) - 5} more)"
                context_section += "\n"
        else:
            context_section += "\n"
    
    prompt_parts.append(context_section)
    
    # Add structured output instructions (try cascading config first)
    structured_output = CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS  # Fallback
    try:
        from modules.cascading_config import CascadingConfigManager
        from modules.database import SessionLocal
        
        db = SessionLocal()
        try:
            config_manager = CascadingConfigManager(db)
            template = config_manager.get_system_prompt_template(
                template_key="structured_output.concise",
                ecosystem_id=ecosystem_id
            )
            if template:
                structured_output = template
        finally:
            db.close()
    except Exception as e:
        logger.warning(f"Failed to get structured output instructions from cascading config, using fallback: {e}")
    
    prompt_parts.append("\n---\n")
    prompt_parts.append(structured_output)
    
    # Combine all parts
    full_prompt = "\n".join(prompt_parts)
    
    logger.info(
        f"Built structured system prompt: "
        f"base_len={len(agent_base_instructions)}, "
        f"total_len={len(full_prompt)}, "
        f"tools={len(available_tools) if available_tools else 0}"
    )
    
    return full_prompt


# ============================================================================
# MINIMAL INSTRUCTIONS (For tight token budgets)
# ============================================================================

MINIMAL_STRUCTURED_OUTPUT_INSTRUCTIONS = """
## Response Format

Respond as JSON with this structure:
```
{
  "message": "Your response (markdown OK)",
  "artifacts": [{"artifact_id": "id", "display_type": "table|chart|code|etc", "title": "Title", "data": {...}}],
  "tools_used": ["tool_name"],
  "confidence": 0.95
}
```

Display types: table, chart, code, card_list, tool_output, system_status

Use artifacts for structured data. Always include message field.
"""


# ============================================================================
# CONCISE INSTRUCTIONS (Balanced: Clear but brief)
# ============================================================================

CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS = """
## Response Format

Structure responses as AgentResponse JSON:
```json
{
  "message": "Your explanation (markdown supported)",
  "artifacts": [
    {
      "artifact_id": "unique-id",
      "display_type": "table|chart|code|card_list|tool_output|system_status",
      "title": "Title",
      "data": {...}
    }
  ],
  "tools_used": ["tool1"],
  "confidence": 0.95
}
```

### Display Types

- **table**: Data tables with headers/rows (`{"headers": [...], "rows": [[...]]}`)
- **chart**: Visualizations (`{"chart_type": "bar|line|pie", "labels": [...], "datasets": [...]}`)
- **code**: Code blocks (`{"code": "...", "language": "python", "filename": "..."}`)
- **card_list**: Card grids (`{"cards": [{"title": "...", "content": "..."}]}`)
- **tool_output**: Tool results (`{"tool_name": "...", "result": {...}}`)
- **system_status**: Health dashboards (`{"metrics": {"db": {"status": "healthy"}}}`)

### Guidelines

- **message** is required - explain what you're showing
- **artifacts** for structured data - tables, charts, code, not plain text
- **tools_used** - list any tools you called
- **confidence** - 0.0-1.0 scale
- Multiple artifacts OK - combine tables + charts as needed
- Unique artifact_id per response

### Example (Tool Listing)

```json
{
  "message": "I have **12 tools** across 4 categories:",
  "artifacts": [{
    "artifact_id": "tools-1",
    "display_type": "table",
    "title": "Available Tools",
    "data": {
      "headers": ["Tool", "Category", "Description"],
      "rows": [
        ["get_weather", "API", "Fetch weather data"],
        ["search_docs", "Search", "Search knowledge base"]
      ]
    }
  }],
  "tools_used": [],
  "confidence": 1.0
}
```
"""


def build_minimal_structured_prompt(
    agent_base_instructions: str,
    provider: str,
    model: str
) -> str:
    """
    Build minimal structured output prompt (for token-constrained models).
    
    Args:
        agent_base_instructions: The agent's existing instructions
        provider: Provider name
        model: Model name
    
    Returns:
        Minimal system prompt with structured output instructions
    """
    return f"{agent_base_instructions}\n\n{MINIMAL_STRUCTURED_OUTPUT_INSTRUCTIONS}"


# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

def get_tool_categories_from_tool_list(tools: List[Any]) -> Dict[str, List[str]]:
    """
    Extract tool categories from a list of tool objects.
    
    Args:
        tools: List of tool objects (LangChain tools or dicts)
    
    Returns:
        Dict mapping category names to lists of tool names
    """
    categories = {}
    
    for tool in tools:
        # Get tool name
        if hasattr(tool, 'name'):
            tool_name = tool.name
        elif isinstance(tool, dict) and 'name' in tool:
            tool_name = tool['name']
        else:
            continue
        
        # Get category (default to "General")
        if hasattr(tool, 'category'):
            category = tool.category
        elif isinstance(tool, dict) and 'category' in tool:
            category = tool['category']
        else:
            category = "General"
        
        # Add to categories dict
        if category not in categories:
            categories[category] = []
        categories[category].append(tool_name)
    
    return categories


def should_use_minimal_prompt(model: str, max_tokens: Optional[int] = None) -> bool:
    """
    Determine if we should use minimal prompt based on model constraints.
    
    Args:
        model: Model name
        max_tokens: Optional max token limit
    
    Returns:
        True if minimal prompt should be used
    """
    # Models known to have small context windows
    small_context_models = [
        "gpt-3.5-turbo",
        "claude-instant",
        "mistral-7b",
        "llama-2-7b",
    ]
    
    # Check if model is in small context list
    for small_model in small_context_models:
        if small_model in model.lower():
            return True
    
    # Check token limit
    if max_tokens and max_tokens < 8000:
        return True
    
    return False


def estimate_prompt_tokens(prompt: str) -> int:
    """
    Rough estimate of token count for a prompt.
    
    Uses simple heuristic: ~4 characters per token (OpenAI average).
    
    Args:
        prompt: The prompt text
    
    Returns:
        Estimated token count
    """
    return len(prompt) // 4


# ============================================================================
# MEMORY SYSTEM PROMPT TEMPLATES
# ============================================================================

MEMORY_INSTRUCTIONS = """
## Memory System

{name_ref} have access to long-term memory (shown in "What I Remember About You" above).

**Memory Tools**: Use `save_memory(content, category, importance)` to save key facts, `recall_memory(query)` to search, `list_my_memories()` to browse.

**Best Practices**: Save user preferences/goals proactively. Use categories: 'preferences', 'projects', 'goals'. Set importance 0.0-1.0 (critical info = 0.8+).
"""

# Keep old names for backwards compatibility
MEMORY_INSTRUCTIONS_CONCISE = MEMORY_INSTRUCTIONS
MEMORY_INSTRUCTIONS_FULL = MEMORY_INSTRUCTIONS

MEMORY_DISCIPLINE = """
### Progress Rule (No Duplicate Work)
- Before creating content/alerts/artifacts, check memory and existing records for the same entity/topic.
- If something already exists, extend/update it instead of creating a parallel version.
- After producing something new, save a concise memory entry with a stable key (type + subject + ecosystem) and where it lives.
"""

# Keep old names for backwards compatibility
MEMORY_DISCIPLINE_CONCISE_DEFAULT = MEMORY_DISCIPLINE
MEMORY_DISCIPLINE_FULL_DEFAULT = MEMORY_DISCIPLINE


def get_memory_instructions(agent_name: str = None, concise: bool = True, ecosystem_id: int | None = None) -> str:
    """
    Get memory-aware instructions to add to agent prompts.

    This is the canonical source for memory instructions - used by graph_factory
    and can be customized per ecosystem via prompt configuration.

    Args:
        agent_name: Optional agent name for personalization
        concise: Ignored (kept for backwards compatibility) - always returns concise version
        ecosystem_id: Optional ecosystem ID for cascading config lookup

    Returns:
        Formatted string with memory instructions
    """
    name_ref = f"As {agent_name}, you" if agent_name else "You"
    base = MEMORY_INSTRUCTIONS.format(name_ref=name_ref)

    # Optional: inject discipline from cascading config
    discipline = ""
    if ecosystem_id is not None and int(ecosystem_id) > 0:
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal

            db = SessionLocal()
            try:
                cfg = CascadingConfigManager(db)
                discipline = cfg.get_system_prompt_template(
                    template_key="memory.discipline", ecosystem_id=int(ecosystem_id)
                ) or ""
            finally:
                db.close()
        except Exception:
            discipline = ""

    if not discipline.strip():
        discipline = MEMORY_DISCIPLINE

    return (base.rstrip() + "\n\n" + discipline.strip() + "\n")


# ============================================================================
# SKILLS SYSTEM PROMPT TEMPLATES
# ============================================================================

SKILL_INSTRUCTIONS = """
## Skills System

{name_ref} have access to reusable skills—parameterized prompt templates for complex work.

**Skill Tools**: Use `list_available_skills()` to discover what's available, `preview_skill(slug, params)` to see how it resolves, `execute_skill(slug, params)` to run it.

**When to Use**: For multi-step procedures (writing, analysis, design workflows). Skills encode proven patterns—use them instead of reinventing each time.

**Creating Skills**: When you develop an effective approach, save it as a skill using `create_skill()` so you and others can reuse it.
"""

# Keep old names for backwards compatibility
SKILL_INSTRUCTIONS_CONCISE = SKILL_INSTRUCTIONS
SKILL_INSTRUCTIONS_FULL = SKILL_INSTRUCTIONS


def get_skill_instructions(agent_name: str = None, concise: bool = True, ecosystem_id: int | None = None) -> str:
    """
    Get skill system instructions to add to agent prompts.

    This is the canonical source for skill instructions - used by UnifiedPromptBuilder
    and can be customized per ecosystem via prompt configuration.

    Args:
        agent_name: Optional agent name for personalization
        concise: Ignored (kept for backwards compatibility)
        ecosystem_id: Optional ecosystem ID for cascading config lookup

    Returns:
        Formatted string with skill instructions
    """
    name_ref = f"As {agent_name}, you" if agent_name else "You"

    # Try cascading config first
    if ecosystem_id is not None and int(ecosystem_id) > 0:
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal

            db = SessionLocal()
            try:
                cfg = CascadingConfigManager(db)
                template = cfg.get_system_prompt_template(
                    template_key="skills.instructions", ecosystem_id=int(ecosystem_id)
                )
                if template and template.strip():
                    return template.format(name_ref=name_ref).strip()
            finally:
                db.close()
        except Exception:
            pass

    return SKILL_INSTRUCTIONS.format(name_ref=name_ref).strip()


def get_behavior_guidelines(ecosystem_id: int | None = None, concise: bool = False) -> str:
    """
    Get agent behavior guidelines from cascading config.

    This is the canonical source for behavior guidelines - used by UnifiedPromptBuilder.
    Can be customized per ecosystem via prompt configuration.

    Args:
        ecosystem_id: Ecosystem ID for cascading config lookup
        concise: Ignored (kept for backwards compatibility)

    Returns:
        Behavior guidelines string
    """
    # Try cascading config first
    if ecosystem_id is not None and int(ecosystem_id) > 0:
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal

            db = SessionLocal()
            try:
                cfg = CascadingConfigManager(db)
                template = cfg.get_system_prompt_template(
                    template_key="agent.behavior_guidelines", ecosystem_id=int(ecosystem_id)
                )
                if template and template.strip():
                    return template.strip()
            finally:
                db.close()
        except Exception as e:
            logger.debug(f"Failed to get behavior guidelines from cascading config: {e}")

    return AGENT_BEHAVIOR_GUIDELINES.strip()


def get_response_format_hint(context_type: str) -> str:
    """
    Get response format hint for a specific conversation context.

    DEPRECATED: Format hints have been removed as they duplicated guidance
    already present in behavior guidelines. This function now returns empty
    string for backwards compatibility.

    Args:
        context_type: Ignored

    Returns:
        Empty string (format hints removed)
    """
    return ""


def get_tool_strategy(ecosystem_id: int | None = None, concise: bool = False) -> str:
    """
    Get tool usage strategy from cascading config.

    Args:
        ecosystem_id: Ecosystem ID for cascading config lookup
        concise: Ignored (kept for backwards compatibility)

    Returns:
        Tool strategy string
    """
    # Try cascading config first
    if ecosystem_id is not None and int(ecosystem_id) > 0:
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal

            db = SessionLocal()
            try:
                cfg = CascadingConfigManager(db)
                template = cfg.get_system_prompt_template(
                    template_key="agent.tool_strategy", ecosystem_id=int(ecosystem_id)
                )
                if template and template.strip():
                    return template.strip()
            finally:
                db.close()
        except Exception as e:
            logger.debug(f"Failed to get tool strategy from cascading config: {e}")

    return TOOL_STRATEGY.strip()


def get_query_specific_tool_guidance(
    user_message: str,
    top_tools: List[tuple[str, str, float]] | None = None,
) -> str:
    """
    Build lightweight query-specific tool guidance for prompt assembly.

    Args:
        user_message: Current user/request text.
        top_tools: Ranked tuples of (tool_name, description, relevance_score).

    Returns:
        A concise guidance block or an empty string.
    """
    if not user_message or not top_tools:
        return ""

    lines = ["## Likely Useful Tools", f"Current request: {user_message.strip()[:240]}"]
    for name, description, score in top_tools[:3]:
        desc = (description or "").strip()
        score_pct = int(max(0.0, min(1.0, float(score))) * 100)
        if desc:
            lines.append(f"- `{name}` ({score_pct}% relevance): {desc[:160]}")
        else:
            lines.append(f"- `{name}` ({score_pct}% relevance)")
    lines.append("- Prefer the smallest set of relevant tools that can answer the request.")
    return "\n".join(lines).strip()


def get_ecosystem_resources_template(concise: bool = False) -> str:
    """
    Get ecosystem resources template string (with placeholders).

    This returns a template with {placeholders} that should be filled
    by the builder with actual ecosystem data.

    Args:
        concise: Ignored (kept for backwards compatibility)

    Returns:
        Template string with placeholders
    """
    return ECOSYSTEM_RESOURCES


