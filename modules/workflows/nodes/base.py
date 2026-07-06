"""
Base Node Class for LangGraph Workflows

This module defines the abstract base class that all workflow nodes inherit from.
It provides common functionality for state management, error handling, and
conversion to LangGraph node functions.
"""

import re
import logging
from abc import ABC, abstractmethod
from typing import Dict, Any, Callable, Optional, Union
from datetime import datetime, timezone

from langgraph.types import Command
from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class NodeExecutionError(Exception):
    """Raised when a node fails to execute"""
    def __init__(self, node_id: str, message: str, original_error: Optional[Exception] = None):
        self.node_id = node_id
        self.original_error = original_error
        super().__init__(f"Node '{node_id}' failed: {message}")


def _split_handlebars_if_inner(inner: str) -> tuple[str, Optional[str]]:
    """
    Split the body of a Handlebars-style `{{#if}}...{{/if}}` at the top-level `{{else}}`.
    """
    depth = 0
    k = 0
    while k < len(inner):
        if inner.startswith("{{#if", k):
            m_open = re.match(r"\{\{#if\s+([^}]+)\}\}", inner[k:])
            if m_open:
                depth += 1
                k += m_open.end()
                continue
        if inner.startswith("{{/if}}", k):
            depth -= 1
            k += len("{{/if}}")
            continue
        if inner.startswith("{{else}}", k) and depth == 0:
            return inner[:k], inner[k + len("{{else}}") :]
        k += 1
    return inner, None


def _convert_handlebars_each_blocks(template: str) -> str:
    """
    Convert `{{#each path}} ... {{this}} ... {{/each}}` to Jinja2 for-loops.

    Packaged workflows historically used a Handlebars-like syntax while interpolation
    is evaluated with Jinja2 (`_interpolate`).
    """
    out: list[str] = []
    cur = 0
    while True:
        m = re.search(r"\{\{#each\s+([^}]+)\}\}", template[cur:])
        if not m:
            out.append(template[cur:])
            return "".join(out)
        abs_start = cur + m.start()
        out.append(template[cur:abs_start])
        expr = m.group(1).strip()
        start_body = cur + m.end()
        end = template.find("{{/each}}", start_body)
        if end == -1:
            out.append(template[abs_start:])
            return "".join(out)
        body = template[start_body:end].replace("{{this}}", "{{ lf_each_item }}")
        out.append("{% for lf_each_item in " + expr + " %}" + body + "{% endfor %}")
        cur = end + len("{{/each}}")


def _convert_handlebars_if_blocks(template: str) -> str:
    """
    Convert nested `{{#if expr}} ... {{else}} ... {{/if}}` blocks to Jinja2.
    """
    out: list[str] = []
    i = 0
    while i < len(template):
        j = template.find("{{#if", i)
        if j == -1:
            out.append(template[i:])
            break
        out.append(template[i:j])
        m = re.match(r"\{\{#if\s+([^}]+)\}\}", template[j:])
        if not m:
            out.append(template[j : j + 2])
            i = j + 2
            continue
        expr = m.group(1).strip()
        inner_start = j + m.end()
        depth = 1
        k = inner_start
        end_abs: Optional[int] = None
        while k < len(template):
            if template.startswith("{{#if", k):
                m2 = re.match(r"\{\{#if\s+([^}]+)\}\}", template[k:])
                if m2:
                    depth += 1
                    k += m2.end()
                    continue
            if template.startswith("{{/if}}", k):
                depth -= 1
                if depth == 0:
                    end_abs = k
                    break
                k += len("{{/if}}")
                continue
            k += 1
        if end_abs is None:
            out.append(template[j:inner_start])
            i = inner_start
            continue
        inner = template[inner_start:end_abs]
        true_part, false_part = _split_handlebars_if_inner(inner)
        if false_part is not None:
            block = (
                "{% if " + expr + " %}"
                + _convert_handlebars_if_blocks(true_part)
                + "{% else %}"
                + _convert_handlebars_if_blocks(false_part)
                + "{% endif %}"
            )
        else:
            block = (
                "{% if " + expr + " %}"
                + _convert_handlebars_if_blocks(inner)
                + "{% endif %}"
            )
        out.append(block)
        i = end_abs + len("{{/if}}")
    return "".join(out)


def _convert_legacy_handlebars_templates(template: str) -> str:
    """Normalize legacy packaged-workflow templates to Jinja2."""
    if "{{#if" not in template and "{{#each" not in template:
        return template
    converted = _convert_handlebars_each_blocks(template)
    converted = _convert_handlebars_if_blocks(converted)
    return converted


def _working_state(state: Any) -> Dict[str, Any]:
    """Return the dynamic workflow-state dict regardless of how it is passed.

    Workflow nodes read and write the merged dynamic dict that LangGraph stores
    on ``WorkflowState.state``. Depending on the call path a node may receive
    the ``WorkflowState`` object, its ``model_dump()`` dict (which nests the
    dynamic dict under a ``"state"`` key), or a bare working dict. Normalise all
    three to the working dict so callers always read/write the right place.

    There is intentionally **no** ``"data"`` key anywhere in ``WorkflowState`` or
    the reducer; nodes that historically read ``state.get("data", {}).get(...)``
    always resolved to ``None``/``{}`` and either raised "key not found" or
    silently emitted empty output. Read through this helper (or, better, through
    :meth:`WorkflowNode._get_input_value`) instead. The first instance fixed was
    LoopNode in PR #980.
    """
    inner = getattr(state, "state", None)
    if isinstance(inner, dict):
        return inner
    if isinstance(state, dict):
        nested = state.get("state")
        if isinstance(nested, dict):
            return nested
        return state
    return {}


def _get_nested_state_value(container: Any, key: str) -> Any:
    """Resolve a (possibly dot-notation) key from a state container.

    Walks dotted paths like ``"parsed_outline.sections"`` across nested dicts or
    attributes. Returns ``None`` if any segment is missing. This mirrors the
    SwitchNode/conditional-edge resolution so node inputs can address nested
    function-call outputs the same way conditional edges do.
    """
    current = container
    for part in key.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        elif hasattr(current, part):
            current = getattr(current, part)
        else:
            return None
        if current is None:
            return None
    return current


class WorkflowNode(ABC):
    """
    Base class for all workflow nodes.
    
    Each node represents a single operation in a workflow (e.g., call an agent,
    make an HTTP request, transform data). Nodes receive the current workflow state,
    perform their operation, and return partial state updates.
    
    Attributes:
        node_id: Unique identifier for this node instance
        node_type: Type of node (e.g., 'agent_call', 'http_request')
        config: Node-specific configuration
        label: Human-readable label for the node
    """
    
    def __init__(
        self,
        node_id: str,
        node_type: str,
        config: Dict[str, Any],
        label: Optional[str] = None
    ):
        """
        Initialize a workflow node.
        
        Args:
            node_id: Unique identifier for this node
            node_type: Type of node (must match NODE_LIBRARY definitions)
            config: Configuration dict with node-specific parameters
            label: Optional human-readable label
        """
        self.node_id = node_id
        self.node_type = node_type
        self.config = config
        self.label = label or node_id
        
    @abstractmethod
    async def execute(self, state: WorkflowState) -> Union[Dict[str, Any], Command]:
        """
        Execute the node's logic and return state updates or a Command.

        This method must be implemented by all node subclasses. It receives
        the current workflow state and returns either:
        - A dictionary of state updates (traditional pattern)
        - A Command object for direct routing (LangGraph v0.6+ pattern)

        Args:
            state: Current workflow state

        Returns:
            Either:
            - Dictionary of state updates. Common keys:
              - state: Dict of key-value pairs to merge into state.state
              - logs: List of log messages to append
              - errors: List of error dicts to append
            - Command object for explicit routing:
              - Command(goto="next_node") - route to specific node
              - Command(update={...}, goto="next_node") - update state and route
              - Command(goto=END) - end the workflow

        Raises:
            NodeExecutionError: If the node fails to execute
        """
        pass
    
    def to_langgraph_node(self) -> Callable:
        """
        Convert this node to a LangGraph-compatible node function.

        This wraps the execute() method with error handling, logging,
        and state update tracking. The returned function can be added
        directly to a LangGraph StateGraph.

        Supports two return types from execute():
        - Dict[str, Any]: Traditional state update dictionary
        - Command: LangGraph Command for explicit routing (passes through directly)

        Returns:
            Async function that takes WorkflowState and returns state updates or Command
        """
        async def node_func(state: WorkflowState) -> Union[Dict[str, Any], Command]:
            start_time = datetime.now(timezone.utc)

            try:
                logger.info(f"Executing node: {self.node_id} ({self.node_type})")

                # DEBUG: Log current state keys
                if hasattr(state, 'state'):
                    logger.debug(f"Node {self.node_id} - State keys: {list(state.state.keys())}")

                # Execute the node logic
                result = await self.execute(state)

                # Calculate execution time
                duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

                # If node returns a Command, pass it through with minimal wrapping
                # Commands provide explicit routing and are the modern LangGraph pattern
                if isinstance(result, Command):
                    logger.info(f"Node {self.node_id} returned Command (goto={getattr(result, 'goto', None)})")
                    return result

                # Traditional dict return - wrap with state updates
                # Compatibility: older nodes returned `data` instead of `state`.
                state_update = result.get("state", None)
                if state_update is None:
                    state_update = result.get("data", {})
                if state_update is None:
                    state_update = {}
                logger.debug(f"Node {self.node_id} returning state keys: {list(state_update.keys())}")

                # Build state updates
                updates = {
                    "state": state_update,
                    "logs": [f"[{self.node_id}] Completed in {duration_ms}ms"],
                    "node_outputs": {
                        self.node_id: {
                            "result": result,
                            "duration_ms": duration_ms,
                            "timestamp": start_time.isoformat()
                        }
                    }
                }

                # Add any custom logs from the node
                if "logs" in result:
                    updates["logs"].extend(result["logs"])

                # Add any errors from the node (non-fatal)
                if "errors" in result:
                    updates["errors"] = result["errors"]

                # Check if node wants to stop the workflow
                if result.get("should_stop", False):
                    updates["should_stop"] = True

                logger.info(f"Node {self.node_id} completed successfully")
                return updates

            except Exception as e:
                # Calculate execution time even on failure
                duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

                logger.error(f"Node {self.node_id} failed: {str(e)}", exc_info=True)

                # Return error state updates
                error_dict = {
                    "node_id": self.node_id,
                    "node_type": self.node_type,
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "duration_ms": duration_ms
                }

                return {
                    "errors": [error_dict],
                    "logs": [f"[{self.node_id}] FAILED: {str(e)}"],
                    "should_stop": True,  # Stop workflow on node failure
                    "node_outputs": {
                        self.node_id: {
                            "error": error_dict,
                            "duration_ms": duration_ms
                        }
                    }
                }

        return node_func
    
    def _get_state_value(self, state: WorkflowState, key: str, default=None):
        """
        Safely get a value from WorkflowState, handling both Pydantic model and dict.
        
        Args:
            state: WorkflowState object or dict
            key: Key to retrieve (supports nested keys like "state.my_key" or top-level "workflow_id")
            default: Default value if key not found
            
        Returns:
            Value from state or default
        """
        if hasattr(state, key):
            # Direct attribute access (workflow_id, execution_id, ecosystem_id)
            return getattr(state, key, default)
        elif hasattr(state, 'state') and isinstance(state.state, dict):
            # WorkflowState.state dict
            return state.state.get(key, default)
        elif isinstance(state, dict):
            # Legacy dict access
            return state.get(key, default)
        else:
            return default

    def _get_input_value(self, state: WorkflowState, key: str, default: Any = None) -> Any:
        """Read a node input from the dynamic workflow-state dict (``state.state``).

        This is the canonical read path for workflow node inputs. ``key`` may be
        dot-notation addressing a nested value (e.g. ``"parsed_outline.sections"``
        or a nested function-call output). Returns ``default`` when the key is
        absent or resolves to ``None``.

        Replaces the long-standing antipattern ``state.get("data", {}).get(key)``:
        ``WorkflowState`` has no ``data`` field and nothing writes
        ``state.state["data"]``, so those reads always resolved to ``None`` --
        raising "key not found" or silently emitting empty output (the bug class
        first fixed for LoopNode in PR #980). The matching write side returns
        outputs under ``{"state": {...}}`` so the reducer merges them where
        downstream nodes and conditional edges can read them.
        """
        value = _get_nested_state_value(_working_state(state), key)
        return default if value is None else value

    def _interpolate(self, template: str, state: WorkflowState) -> Any:
        """
        Replace {{variable}} placeholders using Jinja2 templating.
        
        This allows node configurations to reference state values dynamically with full
        Jinja2 syntax support, including nested attribute access, filters, and tests.
        
        Examples:
            - {{input.content_id}} - Access workflow input
            - {{state.user_id}} - Access intermediate state
            - {{conversation_data.message_count}} - Access nested data
            - {{items | length}} - Use Jinja2 filters
        
        Args:
            template: String with {{variable}} placeholders
            state: Current workflow state
            
        Returns:
            Interpolated value (string or original type if template evaluates to non-string)
        """
        if not isinstance(template, str):
            return template
        
        # Check if this is actually a template (contains {{ }})
        if '{{' not in template:
            return template

        # Packaged workflows historically used Handlebars-like `{{#if}}` / `{{#each}}`;
        # runtime interpolation is Jinja2 — normalize before compile.
        if "{{#if" in template or "{{#each" in template:
            template = _convert_legacy_handlebars_templates(template)
        
        try:
            from jinja2.sandbox import SandboxedEnvironment
            from jinja2 import StrictUndefined
            
            # Special case: If template is just {{variable_name}} or {{variable.attribute}},
            # return the object directly to prevent dict/list objects from being stringified
            import re
            # Match {{variable}} or {{variable.attribute}} or {{variable.attribute.nested}}
            var_match = re.match(r'^\{\{\s*([\w.]+)\s*\}\}$', template)
            if var_match:
                var_path = var_match.group(1)
                context = self._build_template_context(state)
                # Handle nested attribute access (e.g., summarizer_result.tool_calls)
                parts = var_path.split('.')
                value = context
                try:
                    for part in parts:
                        if isinstance(value, dict):
                            value = value.get(part) if isinstance(value, dict) else getattr(value, part, None)
                        elif hasattr(value, part):
                            value = getattr(value, part)
                        elif hasattr(value, '__getitem__'):
                            value = value[part]
                        else:
                            value = None
                            break
                        if value is None:
                            break
                    # For direct variable templates ({{input.foo}}), missing optional
                    # values should resolve to None instead of raising StrictUndefined.
                    return value
                except (AttributeError, KeyError, TypeError):
                    return None
            
            # Create sandboxed Jinja2 environment for security
            env = SandboxedEnvironment(
                undefined=StrictUndefined,  # Raise error on undefined variables
                autoescape=False  # Don't HTML-escape (not rendering HTML)
            )
            
            # Add utility functions to Jinja2 globals
            from datetime import datetime, timezone
            env.globals['now'] = lambda: datetime.now(timezone.utc).isoformat()
            env.filters['ternary'] = lambda value, true_value, false_value: true_value if value else false_value
            
            # Build template context from workflow state
            context = self._build_template_context(state)
            
            # Render template
            rendered = env.from_string(template).render(**context)
            
            # Try to parse as native Python type if it's a simple value
            # This allows {{42}} to return int 42 instead of string "42"
            if rendered and rendered[0] in '0123456789-[{':
                try:
                    import json
                    return json.loads(rendered)
                except (json.JSONDecodeError, ValueError):
                    pass
            
            return rendered
            
        except Exception as e:
            logger.warning(
                f"Template interpolation failed in node {self.node_id}: {str(e)}. "
                f"Template: {template[:100]}"
            )
            raise NodeExecutionError(
                self.node_id,
                f"Template interpolation failed: {str(e)}",
                original_error=e
            )
    
    def _build_template_context(self, state: WorkflowState) -> Dict[str, Any]:
        """
        Build Jinja2 template context from workflow state.
        
        Provides access to all workflow state data through intuitive variable names:
        - input: Initial workflow input parameters (dot-notation accessible)
        - state: All state data (includes input + intermediate data)
        - workflow_id, execution_id, ecosystem_id: Execution context
        - node_outputs: Output from previous nodes
        - logs, errors: Accumulated workflow logs/errors
        
        Args:
            state: Current workflow state
            
        Returns:
            Dictionary of template variables
        """
        # Wrapper class to make dict keys accessible via dot notation in Jinja2
        class DotDict:
            """Allow dict access via attributes for Jinja2 templates."""
            def __init__(self, data):
                self.__dict__.update(data if isinstance(data, dict) else {})
            
            def __getitem__(self, key):
                return self.__dict__[key]
            
            def get(self, key, default=None):
                return self.__dict__.get(key, default)
        
        # Handle both WorkflowState (Pydantic) and dict
        if hasattr(state, 'state'):
            # WorkflowState Pydantic model
            state_data = state.state
            context = {
                'input': DotDict(state_data),  # Dot-notation accessible
                'state': DotDict(state_data),  # Also dot-notation
                'workflow_id': state.workflow_id,
                'execution_id': state.execution_id,
                'ecosystem_id': state.ecosystem_id,
                'node_outputs': DotDict(state.node_outputs) if state.node_outputs else DotDict({}),
                'logs': state.logs,
                'errors': state.errors,
                'current_node': state.current_node,
            }
            # Also expose top-level keys directly for convenience
            for key, value in state_data.items():
                if isinstance(value, dict):
                    context[key] = DotDict(value)
                else:
                    context[key] = value
        else:
            # Dict state (fallback)
            state_data = state.get('state', {})
            context = {
                'input': DotDict(state_data),
                'state': DotDict(state_data),
                'workflow_id': state.get('workflow_id'),
                'execution_id': state.get('execution_id'),
                'ecosystem_id': state.get('ecosystem_id'),
                'node_outputs': DotDict(state.get('node_outputs', {})),
                'logs': state.get('logs', []),
                'errors': state.get('errors', []),
            }
            # Also expose top-level keys directly
            for key, value in state_data.items():
                if isinstance(value, dict):
                    context[key] = DotDict(value)
                else:
                    context[key] = value
        
        return context
    
    def _interpolate_dict(self, template_dict: Dict[str, Any], state: WorkflowState) -> Dict[str, Any]:
        """
        Recursively interpolate all string values in a dictionary.
        
        Args:
            template_dict: Dictionary potentially containing {{state.key}} placeholders
            state: Current workflow state
            
        Returns:
            Dictionary with all string values interpolated
        """
        result = {}
        for key, value in template_dict.items():
            if isinstance(value, str):
                result[key] = self._interpolate(value, state)
            elif isinstance(value, dict):
                result[key] = self._interpolate_dict(value, state)
            elif isinstance(value, list):
                result[key] = [
                    self._interpolate(item, state) if isinstance(item, str)
                    else self._interpolate_dict(item, state) if isinstance(item, dict)
                    else item
                    for item in value
                ]
            else:
                result[key] = value
        return result
    
    def _get_config_value(self, key: str, default: Any = None, required: bool = False) -> Any:
        """
        Safely get a configuration value with validation.
        
        Args:
            key: Configuration key to retrieve
            default: Default value if key not found
            required: If True, raises error if key not found
            
        Returns:
            Configuration value
            
        Raises:
            NodeExecutionError: If required key is missing
        """
        if key not in self.config:
            if required:
                raise NodeExecutionError(
                    self.node_id,
                    f"Required configuration key '{key}' not found"
                )
            return default
        return self.config[key]
    
    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} id={self.node_id} type={self.node_type}>"


class ProviderAwareNode(WorkflowNode):
    """
    Base class for nodes that interact with ecosystem providers.
    
    This class provides helper methods for accessing provider services
    (file storage, vector storage, etc.) using the ecosystem's configured
    default providers, with optional override capability.
    
    The "Active Provider" pattern:
    - By default, uses the ecosystem's configured default provider
    - Optionally allows override via 'provider_override' config
    - Leverages existing service layer (FileStorageService, VectorProviderService, etc.)
    """
    
    def __init__(
        self,
        node_id: str,
        node_type: str,
        config: Dict[str, Any],
        label: Optional[str] = None,
        db = None
    ):
        """
        Initialize a provider-aware node.
        
        Args:
            node_id: Unique identifier for this node
            node_type: Type of node
            config: Configuration dict
            label: Optional human-readable label
            db: Database session (required for provider access)
        """
        super().__init__(node_id, node_type, config, label)
        self.db = db
        
        if db is None:
            logger.warning(f"Node {node_id} initialized without database session")
    
    def _get_file_storage_service(self, state: WorkflowState):
        """
        Get FileStorageService for this ecosystem.
        
        Args:
            state: Current workflow state (must contain ecosystem_id)
            
        Returns:
            FileStorageService instance
        """
        from modules.services.file_storage_service import FileStorageService
        
        ecosystem_id = state.get("ecosystem_id")
        if not ecosystem_id:
            raise NodeExecutionError(
                self.node_id,
                "ecosystem_id not found in state"
            )
        
        return FileStorageService(self.db, ecosystem_id)
    
    def _get_vector_provider_service(self, state: WorkflowState):
        """
        Get VectorProviderService for this ecosystem.
        
        Args:
            state: Current workflow state (must contain ecosystem_id)
            
        Returns:
            VectorProviderService instance
        """
        from modules.services.vector_provider_service import VectorProviderService
        
        ecosystem_id = state.get("ecosystem_id")
        if not ecosystem_id:
            raise NodeExecutionError(
                self.node_id,
                "ecosystem_id not found in state"
            )
        
        return VectorProviderService(self.db, ecosystem_id)
    
    def _get_content_vector_service(self, state: WorkflowState):
        """
        Get ContentVectorService for this ecosystem.
        
        This service handles the full document processing pipeline:
        file storage → text extraction → chunking → embedding → vector storage.
        
        Args:
            state: Current workflow state (must contain ecosystem_id)
            
        Returns:
            ContentVectorService instance
        """
        from modules.services.content_vector_service import ContentVectorService
        
        ecosystem_id = state.get("ecosystem_id")
        if not ecosystem_id:
            raise NodeExecutionError(
                self.node_id,
                "ecosystem_id not found in state"
            )
        
        return ContentVectorService(self.db, ecosystem_id)


class AgentAwareNode(WorkflowNode):
    """
    Base class for nodes that interact with AI agents.
    
    This class provides helper methods for:
    - Assembling hierarchical prompts (System -> Ecosystem -> Agent)
    - Creating UnifiedAgent instances with proper configuration
    - Accessing agent-related services
    
    The hierarchical prompt assembly pattern:
    - System Prompt (Level 1): Platform-wide instructions
    - Ecosystem Prompt (Level 2): Ecosystem-specific context
    - Agent Instructions (Level 3): Agent persona and capabilities
    
    This ensures consistent agent behavior across chat and workflow contexts.
    """
    
    def __init__(
        self,
        node_id: str,
        node_type: str,
        config: Dict[str, Any],
        label: Optional[str] = None,
        db = None
    ):
        """
        Initialize an agent-aware node.
        
        Args:
            node_id: Unique identifier for this node
            node_type: Type of node
            config: Configuration dict
            label: Optional human-readable label
            db: Database session (required for agent access)
        """
        super().__init__(node_id, node_type, config, label)
        self.db = db
        # Note: db=None at compile time is normal - nodes create their own session in execute()
    
    def _get_agent_from_db(self, agent_id: int):
        """
        Get an agent from the database.
        
        Args:
            agent_id: ID of the agent to retrieve
            
        Returns:
            Agent model instance
            
        Raises:
            NodeExecutionError: If agent not found
        """
        from modules.models import Agent
        
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            raise NodeExecutionError(
                self.node_id,
                f"Agent with ID {agent_id} not found"
            )
        
        return agent
