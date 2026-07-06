# modules/agents/policy/freshness.py
from __future__ import annotations
from typing import TypedDict, Literal, Dict, Any, Optional, List
import re
from langchain_core.messages import AnyMessage, HumanMessage, AIMessage
from langchain_core.runnables import RunnableConfig

# ---- State ----
FreshRoute = Literal["search_then_answer", "answer_direct"]

class AgentState(TypedDict):
    """State for the agent graph - manually managed in current version."""
    messages: List[AnyMessage]
    history: List[AnyMessage]  # Filtered conversation history based on memory_scope
    memory_scope: str  # "all", "session", or "none"
    ecosystem_id: int
    agent_id: Optional[int]  # CRITICAL: Required for memory tools to identify the calling agent
    iteration_count: int
    max_iterations: int
    # Confidence tracking fields
    confidence_score: float  # 0.0-1.0, extracted from LLM response
    agent_threshold: float  # Agent's configured confidence threshold
    needs_review: bool  # Whether response should be flagged for human review
    flag_reason: Optional[str]  # Reason for flagging (if needs_review=True)
    review_id: Optional[int]  # ID of created review record
    review_status: Optional[str]  # "pending", "approved", "rejected", "error"
    sensitive_tools: List[str]  # List of tools requiring approval

# ---- Config adapter ----
class FreshnessPolicyConfig:
    """
    Loads and caches policy config from CascadingConfigManager (admin → ecosystem → agent).
    Example expected structure:
    {
      "agents": {
        "defaults": {
          "freshness": {
            "strategy": "posthoc_enforce",  # none|heuristic_regex|llm_classifier|posthoc_enforce|force_tool
            "regex_terms": ["today","latest","price","schedule","news","\\d{4}"],
            "force_tool_name": "tavily_search",
            "max_posthoc_loops": 1,
            "enable_parallel_tools": true
          }
        }
      }
    }
    """
    def __init__(self, ecosystem_id: int, agent_id: Optional[int] = None, db=None):
        from modules.cascading_config import CascadingConfigManager
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        # Pass db to avoid connection leaks in long-running processes
        cfg = CascadingConfigManager(db).get_all_settings_for_ecosystem(ecosystem_id) or {}
        # Agent-specific override path (optional)
        agent_over = (cfg.get("agents", {}).get("overrides", {}) or {}).get(str(agent_id), {})
        defaults = cfg.get("agents", {}).get("defaults", {}) or {}
        self._fresh = {**defaults.get("freshness", {}), **agent_over.get("freshness", {})}

    @property
    def strategy(self) -> str:
        return str(self._fresh.get("strategy", "posthoc_enforce"))

    @property
    def regex(self) -> re.Pattern:
        terms: List[str] = self._fresh.get("regex_terms", ["today","latest","price","schedule","news",r"\d{4}"])
        pattern = r"\b(" + "|".join(terms) + r")\b"
        return re.compile(pattern, re.IGNORECASE)

    @property
    def force_tool_name(self) -> Optional[str]:
        return self._fresh.get("force_tool_name")

    @property
    def max_posthoc_loops(self) -> int:
        return int(self._fresh.get("max_posthoc_loops", 1))

    @property
    def enable_parallel_tools(self) -> bool:
        return bool(self._fresh.get("enable_parallel_tools", True))

# ---- Pre-route decision (optional) ----
def freshness_route_decision(
    state: AgentState,
    config: FreshnessPolicyConfig,
) -> FreshRoute:
    """
    Config-driven pre-routing.
    - none: always answer_direct (let LLM tool-call decide)
    - heuristic_regex: use regex on the latest HumanMessage
    - llm_classifier: (placeholder) call a cheap classifier model elsewhere; here defaults to answer_direct
    - posthoc_enforce / force_tool: pre-route does not force, still answer_direct (enforcement happens post-hoc)
    """
    strategy = config.strategy
    if strategy == "none":
        return "answer_direct"

    last = state["messages"][-1] if state["messages"] else None
    last_human = (last if isinstance(last, HumanMessage)
                  else next((m for m in reversed(state["messages"]) if isinstance(m, HumanMessage)), None))

    if strategy == "heuristic_regex" and last_human:
        return "search_then_answer" if config.regex.search(last_human.content or "") else "answer_direct"

    if strategy == "llm_classifier":
        # Hook for future: call a small model; default conservative.
        return "answer_direct"

    # For posthoc_enforce / force_tool we don't pre-route; we'll enforce after first agent turn.
    return "answer_direct"

# ---- Post-hoc enforcement (single turn loop) ----
def needs_posthoc_enforcement(
    state: AgentState,
    config: FreshnessPolicyConfig
) -> bool:
    """
    True if policy requires a grounding tool but the last AIMessage did not invoke any tool this turn.
    Trigger conditions (example):
      - strategy == "posthoc_enforce": if last HumanMessage matches regex and last AIMessage has no tool_calls
      - strategy == "force_tool": always force the configured tool once
    """
    strategy = config.strategy
    msgs = state["messages"]
    if not msgs:
        return False
    ai = next((m for m in reversed(msgs) if isinstance(m, AIMessage)), None)
    human = next((m for m in reversed(msgs) if isinstance(m, HumanMessage)), None)

    if strategy == "force_tool":
        return True if ai and not getattr(ai, "tool_calls", None) else False

    if strategy == "posthoc_enforce":
        if human and config.regex.search(human.content or ""):
            return True if ai and not getattr(ai, "tool_calls", None) else False

    return False

# ---- Tool forcing helper ----
def build_forced_tool_ai_message(tool_name: str, arguments: Dict[str, Any]) -> AIMessage:
    """
    Return a synthetic AIMessage with a single tool_call to kick ToolNode.
    LangChain will accept AIMessage(tool_calls=[...]) to drive ToolNode.
    """
    from langchain_core.messages import AIMessage
    # Minimal structure for a tool call (schema varies by LC version; adapt if needed)
    return AIMessage(
        content="",
        additional_kwargs={
            "tool_calls": [{
                "id": "forced_tool_1",
                "type": "tool_call",
                "function": {"name": tool_name, "arguments": arguments}
            }]
        }
    ) 