"""
Extended Agent State with Scratchpad Support

Extends LangGraph's MessagesState with a scratchpad for tracking
agent reasoning and tool execution across multiple steps.

Following LangGraph best practices from:
https://github.com/langchain-ai/langgraph/blob/main/docs/docs/tutorials/web-navigation/web_voyager.ipynb

State Schema Evolution (2025-2026):
- Phase 1: Original flat fields (legacy, maintained for compatibility)
- Phase 2: Added namespaced structures (working_memory, context, reflection)
- Phase 3: Code reads from namespaced, writes to both (gradual migration)
- Phase 4: Legacy flat fields removed (after stable production usage)
"""

from typing import TypedDict, Annotated, List, Optional, Dict, Any, Literal
from langchain_core.messages import BaseMessage, SystemMessage
from langgraph.graph.message import add_messages


# ============================================================================
# NAMESPACED STATE STRUCTURES (Phase 2+)
# ============================================================================

class WorkingMemoryState(TypedDict, total=False):
    """Working memory for multi-step execution.

    Groups scratchpad, todos, and tool-related state.
    """
    scratchpad: List[SystemMessage]  # Working notes across tool calls
    todos: List[Dict[str, Any]]  # Persistent todo list
    todo_applied_ops: List[str]  # Idempotency guard for todo operations
    active_tools: List[str]  # Currently active tool names (for per-message refinement)


class ContextState(TypedDict, total=False):
    """Tenant and execution context.

    Groups ecosystem, user, agent, and conversation identifiers.
    """
    ecosystem_id: int  # Multi-tenant isolation
    user_id: int  # User for personalized memory (-1 for agent-only)
    agent_id: Optional[int]  # Agent for agent-specific memory
    conversation_id: Optional[int]  # Conversation for team/handoff memory
    memory_scope: str  # Memory scope configuration ("all", "user", "agent", etc.)
    interaction_context: Optional[Dict[str, Any]]  # Additional interaction metadata


class ReflectionState(TypedDict, total=False):
    """Reflection state for quality-aware execution.

    Groups all fields related to response quality and retry logic.
    """
    quality_score: Optional[float]  # Current response quality (0.0-1.0)
    reflection_count: int  # Number of reflection/retry attempts
    max_reflections: int  # Maximum reflection attempts allowed
    should_retry: bool  # Flag indicating if retry is needed
    improved_prompt: Optional[str]  # Improved prompt for retry
    reflection_enabled: bool  # Whether reflection is enabled
    quality_threshold: float  # Quality threshold for retry decisions


# ============================================================================
# MAIN STATE CLASS (with both legacy and namespaced fields)
# ============================================================================

class LaborForgeAgentState(TypedDict, total=False):
    """
    Extended agent state with scratchpad for multi-step reasoning.

    This state schema supports both legacy flat fields and new namespaced structures
    for gradual migration. New code should prefer reading from namespaced fields
    when available, falling back to legacy fields.

    CORE FIELDS (always present):
        messages: Conversation history (with LangGraph's add_messages reducer)
        iteration_count: Current iteration number (for loop prevention)
        max_iterations: Maximum allowed iterations

    NAMESPACED STRUCTURES (Phase 2+):
        working_memory: Scratchpad, todos, active tools
        context: Ecosystem, user, agent, conversation IDs
        reflection: Quality score, retry logic

    LEGACY FLAT FIELDS (maintained for compatibility):
        scratchpad, todos, todo_applied_ops: -> working_memory
        ecosystem_id, user_id, agent_id, conversation_id: -> context
        quality_score, reflection_count, etc.: -> reflection
    """
    # === CORE FIELDS (always present) ===
    messages: Annotated[List[BaseMessage], add_messages]
    iteration_count: int
    max_iterations: int
    # Effort ("brain ladder") level for this turn: 'smooth'|'mid'|'big'|'galaxy'
    # (or None/absent ⇒ mid). Drives per-turn thinking; see
    # modules/conversations/effort.py.
    effort: Optional[str]

    # === NAMESPACED STRUCTURES (Phase 2+) ===
    working_memory: WorkingMemoryState
    context: ContextState
    reflection: ReflectionState

    # === LEGACY FLAT FIELDS (maintained for compatibility) ===
    # Working memory fields (-> working_memory)
    scratchpad: List[SystemMessage]
    todos: List[Dict[str, Any]]
    todo_applied_ops: List[str]

    # Context fields (-> context)
    ecosystem_id: int
    user_id: int
    agent_id: Optional[int]
    conversation_id: Optional[int]
    interaction_context: Optional[Dict[str, Any]]

    # Reflection fields (-> reflection)
    quality_score: Optional[float]
    reflection_count: int
    max_reflections: int
    should_retry: bool
    improved_prompt: Optional[str]
    reflection_enabled: bool
    quality_threshold: float

    # Prompt metrics (for analytics persistence)
    prompt_metrics: Optional[Dict[str, Any]]


# ============================================================================
# STATE ACCESS HELPERS
# ============================================================================

def get_working_memory(state: LaborForgeAgentState) -> WorkingMemoryState:
    """Get working memory from state, preferring namespaced over legacy.

    Args:
        state: Current agent state

    Returns:
        WorkingMemoryState with scratchpad, todos, etc.
    """
    # Prefer namespaced structure if available
    if "working_memory" in state and state.get("working_memory"):
        return state["working_memory"]

    # Fall back to legacy flat fields
    return {
        "scratchpad": state.get("scratchpad", []),
        "todos": state.get("todos", []),
        "todo_applied_ops": state.get("todo_applied_ops", []),
        "active_tools": [],
    }


def get_context(state: LaborForgeAgentState) -> ContextState:
    """Get context from state, preferring namespaced over legacy.

    Args:
        state: Current agent state

    Returns:
        ContextState with ecosystem_id, user_id, etc.
    """
    # Prefer namespaced structure if available
    if "context" in state and state.get("context"):
        return state["context"]

    # Fall back to legacy flat fields
    return {
        "ecosystem_id": state.get("ecosystem_id", 0),
        "user_id": state.get("user_id", -1),
        "agent_id": state.get("agent_id"),
        "conversation_id": state.get("conversation_id"),
        "memory_scope": state.get("memory_scope", "all"),
        "interaction_context": state.get("interaction_context"),
    }


def get_reflection(state: LaborForgeAgentState) -> ReflectionState:
    """Get reflection state, preferring namespaced over legacy.

    Args:
        state: Current agent state

    Returns:
        ReflectionState with quality_score, should_retry, etc.
    """
    # Prefer namespaced structure if available
    if "reflection" in state and state.get("reflection"):
        return state["reflection"]

    # Fall back to legacy flat fields
    return {
        "quality_score": state.get("quality_score"),
        "reflection_count": state.get("reflection_count", 0),
        "max_reflections": state.get("max_reflections", 2),
        "should_retry": state.get("should_retry", False),
        "improved_prompt": state.get("improved_prompt"),
        "reflection_enabled": state.get("reflection_enabled", False),
        "quality_threshold": state.get("quality_threshold", 0.7),
    }


def create_namespaced_state_update(
    working_memory: Optional[WorkingMemoryState] = None,
    context: Optional[ContextState] = None,
    reflection: Optional[ReflectionState] = None,
) -> Dict[str, Any]:
    """Create a state update dict with both namespaced and legacy fields.

    This helper ensures that state updates are written to both namespaced
    and legacy fields during the migration period.

    Args:
        working_memory: Updates to working memory fields
        context: Updates to context fields
        reflection: Updates to reflection fields

    Returns:
        Dict suitable for returning from a graph node
    """
    update: Dict[str, Any] = {}

    if working_memory:
        update["working_memory"] = working_memory
        # Also write to legacy fields
        if "scratchpad" in working_memory:
            update["scratchpad"] = working_memory["scratchpad"]
        if "todos" in working_memory:
            update["todos"] = working_memory["todos"]
        if "todo_applied_ops" in working_memory:
            update["todo_applied_ops"] = working_memory["todo_applied_ops"]

    if context:
        update["context"] = context
        # Also write to legacy fields
        if "ecosystem_id" in context:
            update["ecosystem_id"] = context["ecosystem_id"]
        if "user_id" in context:
            update["user_id"] = context["user_id"]
        if "agent_id" in context:
            update["agent_id"] = context["agent_id"]
        if "conversation_id" in context:
            update["conversation_id"] = context["conversation_id"]
        if "interaction_context" in context:
            update["interaction_context"] = context["interaction_context"]

    if reflection:
        update["reflection"] = reflection
        # Also write to legacy fields
        if "quality_score" in reflection:
            update["quality_score"] = reflection["quality_score"]
        if "reflection_count" in reflection:
            update["reflection_count"] = reflection["reflection_count"]
        if "should_retry" in reflection:
            update["should_retry"] = reflection["should_retry"]
        if "improved_prompt" in reflection:
            update["improved_prompt"] = reflection["improved_prompt"]

    return update


def create_initial_state(
    user_message: str,
    system_prompt: Optional[str] = None,
    max_iterations: int = 10,
    ecosystem_id: int = 0,
    user_id: int = -1,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    memory_scope: str = "all",
    reflection_enabled: bool = False,
    quality_threshold: float = 0.7,
    max_reflections: int = 2,
) -> LaborForgeAgentState:
    """
    Create initial state for a conversation with scratchpad.

    Initializes both namespaced structures and legacy flat fields for
    backward compatibility during the migration period.

    Args:
        user_message: Initial user input
        system_prompt: Optional system prompt to prepend
        max_iterations: Maximum iterations to prevent infinite loops
        ecosystem_id: Ecosystem ID for multi-tenant isolation
        user_id: User ID (-1 for agent-only conversations)
        agent_id: Agent ID for agent-specific memory
        conversation_id: Conversation ID for team/handoff memory
        memory_scope: Memory scope configuration ("all", "user", "agent", etc.)
        reflection_enabled: Whether to enable reflection/quality loop
        quality_threshold: Quality threshold for retry decisions (0.0-1.0)
        max_reflections: Maximum reflection/retry attempts

    Returns:
        Initial LaborForgeAgentState with both namespaced and legacy fields
    """
    from langchain_core.messages import HumanMessage

    messages = []

    if system_prompt:
        messages.append(SystemMessage(content=system_prompt))

    messages.append(HumanMessage(content=user_message))

    # Initialize namespaced structures
    working_memory: WorkingMemoryState = {
        "scratchpad": [],
        "todos": [],
        "todo_applied_ops": [],
        "active_tools": [],
    }

    context: ContextState = {
        "ecosystem_id": ecosystem_id,
        "user_id": user_id,
        "agent_id": agent_id,
        "conversation_id": conversation_id,
        "memory_scope": memory_scope,
        "interaction_context": None,
    }

    reflection: ReflectionState = {
        "quality_score": None,
        "reflection_count": 0,
        "max_reflections": max_reflections,
        "should_retry": False,
        "improved_prompt": None,
        "reflection_enabled": reflection_enabled,
        "quality_threshold": quality_threshold,
    }

    return {
        # Core fields
        "messages": messages,
        "iteration_count": 0,
        "max_iterations": max_iterations,

        # Namespaced structures
        "working_memory": working_memory,
        "context": context,
        "reflection": reflection,

        # Legacy flat fields (for backward compatibility)
        "scratchpad": [],
        "todos": [],
        "todo_applied_ops": [],
        "ecosystem_id": ecosystem_id,
        "user_id": user_id,
        "agent_id": agent_id,
        "conversation_id": conversation_id,
        "interaction_context": None,
        "quality_score": None,
        "reflection_count": 0,
        "max_reflections": max_reflections,
        "should_retry": False,
        "improved_prompt": None,
        "reflection_enabled": reflection_enabled,
        "quality_threshold": quality_threshold,
    }


def format_scratchpad(scratchpad: List[SystemMessage]) -> str:
    """
    Format scratchpad for display in prompts.
    
    Args:
        scratchpad: List of SystemMessage representing working notes
    
    Returns:
        Formatted string with numbered steps
    """
    if not scratchpad:
        return ""
    
    formatted = "## Your Working Notes\n"
    formatted += "Track your progress and observations here:\n\n"
    
    for i, msg in enumerate(scratchpad, 1):
        formatted += f"{i}. {msg.content}\n"
    
    return formatted


def format_todos(todos: List[Dict[str, Any]]) -> str:
    """
    Format todos for prompt injection.

    This is intentionally compact and scannable to support long-context work.
    """
    if not todos:
        return ""

    # Order is already normalized by sanitize_todos; fall back to stable ordering.
    try:
        todos_sorted = sorted(todos, key=lambda x: int(x.get("order") or 0))
    except Exception:
        todos_sorted = list(todos)

    status_icon: Dict[str, str] = {
        "pending": "[ ]",
        "in_progress": "[~]",
        "completed": "[x]",
        "cancelled": "[-]",
    }

    formatted = "## Your Todo List\n"
    formatted += "Use this to break work into steps and track progress:\n\n"

    for item in todos_sorted:
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        todo_id = str(item.get("id") or "").strip()
        status = str(item.get("status") or "pending").strip().lower()
        icon = status_icon.get(status, "[ ]")
        formatted += f"- {icon} {content}"
        # Optional notes (keep short to avoid prompt bloat)
        notes = str(item.get("notes") or "").strip()
        if notes:
            notes_short = notes if len(notes) <= 60 else (notes[:60] + "...")
            formatted += f" — note: {notes_short}"
        if todo_id:
            formatted += f" (id: {todo_id})"
        formatted += "\n"

    return formatted

