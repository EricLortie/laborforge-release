"""
Tool Turn Coordinator
Handles proper tool call execution and ToolMessage conversion for all providers.
"""

import json
import logging
from dataclasses import dataclass
from typing import List, Dict, Any, Optional, Callable
from langchain_core.messages import AIMessage, ToolMessage
from modules.database import SessionLocal

logger = logging.getLogger(__name__)

@dataclass
class ToolCall:
    """Represents a tool call from an AI message."""
    id: str
    name: str
    args: Dict[str, Any]

def extract_tool_calls(ai: AIMessage) -> List[ToolCall]:
    """Extract tool calls from an AI message, handling different provider formats."""
    calls = []
    for c in (ai.tool_calls or []):
        # Handle different provider formats for tool call ID
        tool_call_id = (
            c.get("id") or 
            c.get("tool_call_id") or 
            c.get("call_id") or 
            c.get("toolCallId")  # Gemini format
        )
        
        # Handle different provider formats for tool name
        tool_name = (
            c.get("name") or 
            c.get("function", {}).get("name") or
            c.get("functionName")  # Gemini format
        )
        
        # Handle different provider formats for arguments
        tool_args = (
            c.get("args") or 
            c.get("arguments") or 
            c.get("function", {}).get("arguments") or
            c.get("functionArguments") or  # Gemini format
            {}
        )
        
        # Parse arguments if they're a string (common in some providers)
        if isinstance(tool_args, str):
            try:
                tool_args = json.loads(tool_args)
            except json.JSONDecodeError:
                logger.warning(f"Failed to parse tool arguments as JSON: {tool_args}")
                tool_args = {}
        
        if tool_call_id and tool_name:
            calls.append(ToolCall(
                id=tool_call_id,
                name=tool_name,
                args=tool_args
            ))
        else:
            logger.warning(f"Invalid tool call format: {c}")
    
    return calls

def to_tool_message(tool_call_id: str, content: str) -> ToolMessage:
    """Convert tool result to ToolMessage with proper tool_call_id."""
    return ToolMessage(content=content, tool_call_id=tool_call_id)

class ToolTurnCoordinator:
    """Coordinates tool execution and ensures proper ToolMessage conversion."""
    
    def __init__(self, tool_registry: Dict[str, Callable], logger: Optional[logging.Logger] = None):
        self.tools = tool_registry  # tool_name -> callable
        self.logger = logger or logging.getLogger(__name__)
        self.tool_call_history = []  # Track recent tool calls to detect loops
        self._base_to_tool_names = self._build_base_name_index()

    def _build_base_name_index(self) -> Dict[str, List[str]]:
        """
        Build an index for resolving base tool names to namespaced tool names.

        Namespaced MCP tools follow: mcp__<definition>__<tool>
        """
        index: Dict[str, List[str]] = {}
        for name in self.tools.keys():
            base = name
            if isinstance(name, str) and name.startswith("mcp__"):
                parts = name.split("__", 2)
                if len(parts) == 3 and parts[2]:
                    base = parts[2]
            index.setdefault(base, []).append(name)
        for base, names in index.items():
            index[base] = sorted(set(names))
        return index

    def _pick_preferred_tool_name(self, candidates: List[str]) -> str:
        if not candidates:
            return ""
        admin = [n for n in candidates if n.startswith("mcp__admin__")]
        if admin:
            return sorted(admin)[0]
        return sorted(candidates)[0]

    def _resolve_tool_name(self, requested_name: str) -> str:
        """
        Resolve a requested tool name to an executable tool registry key.

        If the model calls a base name (e.g., "get_system_stats"), map it to a
        namespaced tool when available (e.g., "mcp__admin__get_system_stats").

        Also tolerates two well-attested confusions:

        - **Capability-format names**: agents see their own ``capabilities``
          list in dotted ``category.action`` shape (``media.generate_image``,
          ``knowledge.web_search``, ``memory.persist``) and sometimes call the
          tool with that string instead of the bare tool name. Tarot of the
          Times caught this in conv 54 — instructions said "Use
          `generate_image`," capabilities listed `media.generate_image`, and
          the model chose the dotted form. The tool *was* available, but
          unfindable under the wrong name. F18.
        - **Namespaced MCP names not yet covered by the base-index**: same
          path, treated identically.

        The strategy is conservative: try the requested name verbatim, then
        try the base-name index, then if there's a single dot in the
        requested name, strip the prefix and retry. We do NOT try arbitrary
        substring fuzzing — only the exact "category.action -> action"
        shape that capability strings produce.
        """
        if requested_name in self.tools:
            return requested_name
        candidates = self._base_to_tool_names.get(requested_name)
        if candidates:
            chosen = self._pick_preferred_tool_name(candidates)
            if chosen:
                return chosen

        # Capability-format fallback: media.generate_image -> generate_image
        # The split is conservative — one dot, no further dots, no MCP-style
        # double underscore prefix (those are handled by the base-name index).
        if (
            "." in requested_name
            and not requested_name.startswith("mcp__")
            and requested_name.count(".") == 1
        ):
            _, bare = requested_name.split(".", 1)
            if bare and bare in self.tools:
                return bare
            bare_candidates = self._base_to_tool_names.get(bare)
            if bare_candidates:
                chosen = self._pick_preferred_tool_name(bare_candidates)
                if chosen:
                    return chosen

        return requested_name

    def _expand_allowed_tools(self, allowed_tools: List[str]) -> set[str]:
        """
        Expand an allowlist that may contain base tool ids into namespaced tool names.

        Also tolerates the capability-format dotted shape (see
        ``_resolve_tool_name``) so that a job's ``tool_policy.always_include``
        listing ``media.generate_image`` (capability-shaped, in line with the
        rest of an agent's capability declarations) resolves to the actual
        ``generate_image`` tool rather than silently dropping out of the
        allowlist. F18.
        """
        expanded: set[str] = set()
        for name in allowed_tools:
            if name in self.tools:
                expanded.add(name)
                continue
            candidates = self._base_to_tool_names.get(name)
            if candidates:
                expanded.update(candidates)
                continue
            # Capability-format fallback (single-dot, non-mcp prefix).
            if (
                isinstance(name, str)
                and "." in name
                and not name.startswith("mcp__")
                and name.count(".") == 1
            ):
                _, bare = name.split(".", 1)
                if bare and bare in self.tools:
                    expanded.add(bare)
                    continue
                bare_candidates = self._base_to_tool_names.get(bare)
                if bare_candidates:
                    expanded.update(bare_candidates)
        return expanded
    
    def run_tools_for_ai_message(self, ai: AIMessage, ecosystem_id: int, allowed_tools: Optional[List[str]] = None, state: Optional[dict] = None) -> List[ToolMessage]:
        """Execute tools for an AI message and return ToolMessage responses.
        
        Args:
            ai: AI message with tool calls
            ecosystem_id: Ecosystem context
            allowed_tools: Whitelist of allowed tools
            state: LangGraph state (for tools that need agent_id, conversation_id, etc.)
        """
        tool_calls = extract_tool_calls(ai)
        tool_msgs: List[ToolMessage] = []
        
        if not tool_calls:
            self.logger.debug("No tool calls found in AI message")
            return tool_msgs
        
        # Resolve tool names (base -> namespaced) before allowlist filtering
        resolved_calls: List[ToolCall] = []
        for c in tool_calls:
            resolved_name = self._resolve_tool_name(c.name)
            if resolved_name != c.name:
                resolved_calls.append(ToolCall(id=c.id, name=resolved_name, args=c.args))
            else:
                resolved_calls.append(c)
        tool_calls = resolved_calls

        # Filter tool calls to only allowed tools (strict whitelist; supports base names)
        if allowed_tools:
            allowed_set = self._expand_allowed_tools(allowed_tools)
            valid_calls = [c for c in tool_calls if c.name in allowed_set]
            invalid_calls = [c for c in tool_calls if c.name not in allowed_set]
            
            if invalid_calls:
                self.logger.warning(f"Filtered out {len(invalid_calls)} invalid tool calls: {[c.name for c in invalid_calls]}")
                
                # Send consolidated guardrail message for invalid tools
                if invalid_calls:
                    guardrail_msg = (
                        f"Requested tools not available: {', '.join({c.name for c in invalid_calls})}. "
                        f"Available tools: {', '.join(sorted(allowed_tools))}. "
                        f"Continue without unavailable tools."
                    )
                    tool_msgs.append(to_tool_message(invalid_calls[0].id, guardrail_msg))
            
            tool_calls = valid_calls

        # Deduplicate identical tool calls within this turn
        # This prevents the model from calling the same tool with same args multiple times
        tool_calls, deduped_count = self._deduplicate_tool_calls(tool_calls)
        if deduped_count > 0:
            self.logger.warning(
                f"[TOOL_DEDUPE] Deduplicated {deduped_count} duplicate tool calls in single turn"
            )

        # Limit max tool calls per turn to prevent runaway execution
        MAX_TOOL_CALLS_PER_TURN = 10
        if len(tool_calls) > MAX_TOOL_CALLS_PER_TURN:
            self.logger.warning(
                f"[TOOL_LIMIT] Limiting tool calls from {len(tool_calls)} to {MAX_TOOL_CALLS_PER_TURN}"
            )
            excess_calls = tool_calls[MAX_TOOL_CALLS_PER_TURN:]
            tool_calls = tool_calls[:MAX_TOOL_CALLS_PER_TURN]
            # Notify model about skipped calls
            tool_msgs.append(to_tool_message(
                excess_calls[0].id,
                f"Tool call limit reached ({MAX_TOOL_CALLS_PER_TURN} per turn). "
                f"Skipped {len(excess_calls)} additional calls. Process results and continue."
            ))

        # Check for repeated tool calls (loop detection)
        if self._detect_tool_call_loop(tool_calls):
            self.logger.warning("Detected repeated tool calls, breaking loop")
            loop_break_msg = "Tool call was not available. Please answer directly in natural language."
            tool_msgs.append(to_tool_message(tool_calls[0].id, loop_break_msg))
            return tool_msgs
        
        # Track tool calls for loop detection
        self._track_tool_calls(tool_calls)
        
        self.logger.info(f"Processing {len(tool_calls)} valid tool calls: {[c.name for c in tool_calls]}")
        
        for call in tool_calls:
            try:
                # Get tool function from registry
                tool_func = self.tools.get(call.name)
                if tool_func is None:
                    error_msg = f"Tool '{call.name}' not found or disabled."
                    self.logger.warning(error_msg)
                    tool_msgs.append(to_tool_message(call.id, error_msg))
                    continue
                
                # Execute tool with ecosystem context and state
                self.logger.debug(f"Executing tool '{call.name}' with args: {call.args}")
                
                # Build kwargs for tool invocation
                kwargs = dict(call.args)
                
                # Inject ecosystem_id if not already in args
                if 'ecosystem_id' not in kwargs:
                    kwargs['ecosystem_id'] = ecosystem_id
                
                # Inject state for tools that need it (memory tools, document authoring, etc.)
                if state is not None:
                    self.logger.info(
                        "Tool state injection: passing state to '%s' (agent_id=%s ecosystem_id=%s)",
                        call.name,
                        state.get("agent_id"),
                        state.get("ecosystem_id"),
                    )
                    try:
                        result = tool_func(**kwargs, state=state)
                        self.logger.info("Tool state success: '%s' executed with state", call.name)
                    except TypeError as e:
                        # Tool doesn't accept state parameter, call without it
                        if 'state' in str(e):
                            self.logger.debug(f"Tool '{call.name}' doesn't accept state parameter, calling without it")
                            result = tool_func(**kwargs)
                        else:
                            # Different TypeError, re-raise
                            raise
                else:
                    self.logger.warning(
                        "Tool state missing: no state passed to run_tools_for_ai_message for '%s'",
                        call.name,
                    )
                    result = tool_func(**kwargs)
                
                # Normalize result to string
                result = self._maybe_enrich_social_reaction_counts(call.name, result)

                if not isinstance(result, str):
                    # Ensure stable output across providers
                    result = json.dumps(result, ensure_ascii=False, indent=None)
                
                self.logger.debug(f"Tool '{call.name}' completed successfully")
                tool_msgs.append(to_tool_message(call.id, result))
                
            except Exception as e:
                # CRITICAL: Always return a ToolMessage with the SAME tool_call_id
                error_msg = f"ERROR: {type(e).__name__}: {str(e)}"
                self.logger.error(f"Tool '{call.name}' failed: {error_msg}")
                tool_msgs.append(to_tool_message(call.id, error_msg))
        
        self.logger.info(f"Generated {len(tool_msgs)} tool messages")
        return tool_msgs

    def _maybe_enrich_social_reaction_counts(self, tool_name: str, result: Any) -> Any:
        """
        Best-effort enrichment: ensure social post objects include `reaction_counts`.

        Motivation:
        - Some MCP social tools may return posts without `reaction_counts`.
        - The UI and downstream tooling expect reaction counts to be present.
        - DB has denormalized `SocialPost.reaction_counts` which is cheap to attach.
        """
        try:
            if not isinstance(tool_name, str):
                return result

            base = tool_name
            if tool_name.startswith("mcp__"):
                parts = tool_name.split("__", 2)
                if len(parts) == 3 and parts[2]:
                    base = parts[2]

            social_targets = {
                "get_ecosystem_feed",
                "get_my_posts",
                "search_posts",
                "get_post",
                "list_posts",
            }
            if base not in social_targets:
                return result

            obj: Any = result
            if isinstance(result, str):
                try:
                    obj = json.loads(result)
                except Exception:
                    return result

            # Collect candidate post IDs
            post_ids: List[int] = []

            def _collect_ids(x: Any) -> None:
                if isinstance(x, dict):
                    pid = x.get("post_id", x.get("id"))
                    if isinstance(pid, int):
                        post_ids.append(pid)
                    for v in x.values():
                        _collect_ids(v)
                elif isinstance(x, list):
                    for it in x:
                        _collect_ids(it)

            _collect_ids(obj)
            post_ids = list({pid for pid in post_ids if isinstance(pid, int) and pid > 0})
            if not post_ids:
                return result

            # Fetch reaction_counts in one query
            from modules.models import SocialPost

            db = SessionLocal()
            try:
                rows = (
                    db.query(SocialPost.id, SocialPost.reaction_counts)
                    .filter(SocialPost.id.in_(post_ids))
                    .all()
                )
            finally:
                db.close()

            rc_map: Dict[int, Any] = {int(pid): (rc or {}) for pid, rc in rows}

            def _apply_counts(x: Any) -> None:
                if isinstance(x, dict):
                    pid = x.get("post_id", x.get("id"))
                    if isinstance(pid, int) and pid in rc_map and "reaction_counts" not in x:
                        x["reaction_counts"] = rc_map.get(pid) or {}
                    for v in x.values():
                        _apply_counts(v)
                elif isinstance(x, list):
                    for it in x:
                        _apply_counts(it)

            _apply_counts(obj)

            # If original was string JSON, return string JSON
            if isinstance(result, str):
                return json.dumps(obj, ensure_ascii=False, indent=None)
            return obj
        except Exception:
            return result
    
    def _detect_tool_call_loop(self, tool_calls: List[ToolCall]) -> bool:
        """Detect if the same tool calls are being repeated (indicating a loop).
        
        A loop is when the SAME tool is called in the IMMEDIATE previous turn.
        This allows retries after errors, but prevents true infinite loops where
        the model keeps making the exact same call with the exact same args.
        """
        if len(tool_calls) == 0:
            return False
        
        # Only check the IMMEDIATE previous call (not last 3)
        # This allows retries after errors while preventing true loops
        if len(self.tool_call_history) < 1:
            return False
        
        current_call_names = tuple(sorted(c.name for c in tool_calls))
        previous_call_names = self.tool_call_history[-1]
        
        # Only block if EXACT same tools called in immediate previous turn
        # AND we've seen this pattern at least 2 times in a row (3+ total identical calls)
        if current_call_names == previous_call_names:
            # Check if this is the 3rd+ consecutive identical call
            consecutive_count = 1
            for i in range(len(self.tool_call_history) - 1, -1, -1):
                if self.tool_call_history[i] == current_call_names:
                    consecutive_count += 1
                else:
                    break
            
            # Block after 3+ consecutive identical calls
            if consecutive_count >= 2:
                self.logger.warning(f"Detected {consecutive_count + 1} consecutive identical tool calls: {current_call_names}")
                return True

        return False

    def _deduplicate_tool_calls(self, tool_calls: List[ToolCall]) -> tuple:
        """
        Deduplicate identical tool calls within a single turn.

        When the model makes multiple identical tool calls (same name + args),
        only execute the first one. This prevents wasted execution when the model
        "batches" the same operation multiple times.

        Returns:
            Tuple of (deduplicated_calls, count_removed)
        """
        if len(tool_calls) <= 1:
            return tool_calls, 0

        seen = set()
        unique_calls = []

        for call in tool_calls:
            # Create a hashable signature from name + sorted args
            try:
                args_key = json.dumps(call.args, sort_keys=True, default=str)
            except Exception:
                args_key = str(call.args)

            signature = (call.name, args_key)

            if signature not in seen:
                seen.add(signature)
                unique_calls.append(call)

        removed_count = len(tool_calls) - len(unique_calls)
        return unique_calls, removed_count

    def _track_tool_calls(self, tool_calls: List[ToolCall]) -> None:
        """Track tool calls for loop detection."""
        call_names = tuple(sorted(c.name for c in tool_calls))
        self.tool_call_history.append(call_names)
        
        # Keep only last 5 tool call sets
        if len(self.tool_call_history) > 5:
            self.tool_call_history = self.tool_call_history[-5:]

def create_tool_turn_coordinator(tool_adapter, ecosystem_id: int) -> ToolTurnCoordinator:
    """Create a tool turn coordinator using the existing tool adapter."""
    # Get available tools from the adapter
    tools = {}
    
    try:
        # Get enabled tools for this ecosystem
        from modules.tool_registry_manager import get_tool_registry_manager
        from modules.database import SessionLocal
        
        db = SessionLocal()
        try:
            tool_manager = get_tool_registry_manager(db)
            ecosystem_tools = tool_manager.get_ecosystem_tools(ecosystem_id)
            
            for tool_config in ecosystem_tools:
                if tool_config.get('is_enabled', False):
                    tool_id = tool_config['tool_id']
                    # Create a wrapper function that calls the tool adapter
                    def make_tool_wrapper(tool_id, tool_adapter):
                        def tool_wrapper(**kwargs):
                            return tool_adapter._call_existing_tool(tool_id, kwargs.get('query', ''), **kwargs)
                        return tool_wrapper
                    
                    tools[tool_id] = make_tool_wrapper(tool_id, tool_adapter)
                    logger.debug(f"Registered tool: {tool_id}")
        
        finally:
            db.close()
    
    except Exception as e:
        logger.error(f"Failed to create tool coordinator: {e}")
    
    return ToolTurnCoordinator(tools, logger)
