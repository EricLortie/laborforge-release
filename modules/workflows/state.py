"""
LangGraph Workflow State Schema

Defines the state structure for all LangGraph workflows in LaborForge.
Uses Pydantic for validation and type safety.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from typing_extensions import Annotated
import operator


class WorkflowState(BaseModel):
    """
    Base state for all LangGraph workflows.
    
    This state is passed between nodes in a workflow and provides:
    - Execution context (workflow_id, execution_id, ecosystem_id)
    - Dynamic state dictionary (nodes can read/write arbitrary keys)
    - Accumulated data (logs, errors) that append with each node
    - Node outputs (keyed by node_id for debugging)
    - Control flow (current_node, should_stop)
    
    State Update Pattern:
    - `state`: Dict values are merged using operator.or_ (union)
    - `logs`: Lists are appended using operator.add (concatenation)
    - `errors`: Lists are appended using operator.add (concatenation)
    - `node_outputs`: Dict values are merged using operator.or_ (union)
    - Other fields: Replaced on update (last write wins)
    
    Example Usage:
        ```python
        # In a node
        def my_node(state: WorkflowState) -> Dict[str, Any]:
            # Read from state
            input_value = state.state.get("my_input")
            
            # Do work
            result = process(input_value)
            
            # Return state updates
            return {
                "state": {"my_output": result},
                "logs": ["Processed successfully"],
                "current_node": "my_node"
            }
        ```
    """
    
    # =========================================================================
    # Execution Context (Read-only for nodes)
    # =========================================================================
    
    # NOTE:
    # Some legacy/mixed workflow code paths still attempt to construct WorkflowState-like dicts
    # without workflow_id/execution_id (e.g., when emitting partial status snapshots).
    # Making these optional prevents hard failures during reset/bootstrap, while still allowing
    # the executor to populate them for real LangGraph executions.
    workflow_id: Optional[int] = Field(default=None, description="ID of the workflow being executed")
    execution_id: Optional[int] = Field(default=None, description="ID of this execution instance")
    ecosystem_id: int = Field(..., description="Ecosystem this workflow belongs to")
    
    # =========================================================================
    # Dynamic State (Nodes can read/write)
    # =========================================================================
    
    state: Annotated[Dict[str, Any], operator.or_] = Field(
        default_factory=dict,
        description="Dynamic state dictionary - nodes can store arbitrary key-value pairs"
    )
    
    # =========================================================================
    # Accumulated Data (Appended by nodes)
    # =========================================================================
    
    logs: Annotated[List[str], operator.add] = Field(
        default_factory=list,
        description="Execution logs - each node appends log messages"
    )
    
    errors: Annotated[List[Dict[str, Any]], operator.add] = Field(
        default_factory=list,
        description="Error records - each failed node appends error details"
    )
    
    # =========================================================================
    # Node Outputs (Keyed by node_id)
    # =========================================================================
    
    node_outputs: Annotated[Dict[str, Any], operator.or_] = Field(
        default_factory=dict,
        description="Output from each node keyed by node_id - useful for debugging"
    )
    
    # =========================================================================
    # Control Flow
    # =========================================================================
    
    current_node: Optional[str] = Field(
        default=None,
        description="ID of the currently executing node"
    )
    
    should_stop: bool = Field(
        default=False,
        description="Flag to stop workflow execution (set by error handler or conditional nodes)"
    )

    # =========================================================================
    # Budget Tracking (Runtime cost monitoring)
    # =========================================================================

    tokens_used: int = Field(
        default=0,
        description="Total tokens consumed during workflow execution"
    )

    tool_calls_count: int = Field(
        default=0,
        description="Total tool/MCP calls made during workflow execution"
    )

    llm_calls_count: int = Field(
        default=0,
        description="Total LLM API calls made during workflow execution"
    )

    estimated_cost_usd: float = Field(
        default=0.0,
        description="Estimated cost in USD based on token usage"
    )

    budget_warnings: Annotated[List[str], operator.add] = Field(
        default_factory=list,
        description="Budget warning messages accumulated during execution"
    )

    budget_exceeded: bool = Field(
        default=False,
        description="Flag indicating workflow exceeded budget limits"
    )

    # =========================================================================
    # Loop Detection (Tool call history for pattern detection)
    # =========================================================================

    tool_call_history: Annotated[List[Dict[str, Any]], operator.add] = Field(
        default_factory=list,
        description="History of tool calls for loop detection. Format: [{tool, params_hash, timestamp, node_id}]"
    )

    class Config:
        arbitrary_types_allowed = True
        json_schema_extra = {
            "example": {
                "workflow_id": 1,
                "execution_id": 123,
                "ecosystem_id": 1,
                "state": {
                    "user_input": "Hello world",
                    "processed_output": "HELLO WORLD"
                },
                "logs": [
                    "Started workflow execution",
                    "Node 'process_text' completed successfully",
                    "Workflow completed"
                ],
                "errors": [],
                "node_outputs": {
                    "process_text": {"result": "HELLO WORLD"}
                },
                "current_node": "process_text",
                "should_stop": False
            }
        }

    # -------------------------------------------------------------------------
    # Compatibility helpers
    # -------------------------------------------------------------------------
    # Many legacy workflow nodes were written assuming the workflow state is a dict.
    # LangGraph passes a Pydantic WorkflowState instance. Provide minimal dict-like
    # accessors so nodes can do things like state["ecosystem_id"] or state.get("x").

    def __getitem__(self, key: str) -> Any:
        """
        Dict-style access for backward compatibility.

        - If key is a top-level WorkflowState attribute, return it.
        - Otherwise, read from the dynamic `state` dict.
        """
        if hasattr(self, key):
            return getattr(self, key)
        if isinstance(self.state, dict) and key in self.state:
            return self.state[key]
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        """Dict-style get() for backward compatibility."""
        try:
            return self[key]
        except KeyError:
            return default


def create_initial_state(
    workflow_id: int,
    execution_id: int,
    ecosystem_id: int,
    input_state: Dict[str, Any]
) -> WorkflowState:
    """
    Create initial workflow state with execution context and input.
    
    Args:
        workflow_id: ID of the workflow definition
        execution_id: ID of this execution instance
        ecosystem_id: Ecosystem the workflow belongs to
        input_state: Initial state provided by user/trigger
    
    Returns:
        WorkflowState initialized with execution context and input
    
    Example:
        ```python
        initial_state = create_initial_state(
            workflow_id=1,
            execution_id=123,
            ecosystem_id=1,
            input_state={"topic": "AI workflows"}
        )
        ```
    """
    return WorkflowState(
        workflow_id=workflow_id,
        execution_id=execution_id,
        ecosystem_id=ecosystem_id,
        state=input_state if input_state is not None else {},
        logs=[f"Initialized workflow {workflow_id}, execution {execution_id}"],
        errors=[],
        node_outputs={},
        current_node=None,
        should_stop=False
    )


def merge_state_updates(
    current_state: WorkflowState,
    updates: Dict[str, Any]
) -> WorkflowState:
    """
    Merge node updates into current state following reducer rules.
    
    This function applies the same merging logic that LangGraph uses:
    - Dict fields with operator.or_: Merge/union dicts
    - List fields with operator.add: Concatenate lists
    - Other fields: Replace (last write wins)
    
    Args:
        current_state: Current workflow state
        updates: Updates returned by a node
    
    Returns:
        New WorkflowState with updates applied
    
    Example:
        ```python
        current = WorkflowState(...)
        updates = {
            "state": {"new_key": "value"},
            "logs": ["New log entry"],
            "current_node": "next_node"
        }
        new_state = merge_state_updates(current, updates)
        ```
    """
    # Convert current state to dict
    state_dict = current_state.model_dump()
    
    # Apply updates following reducer rules
    for key, value in updates.items():
        if key == "state" and isinstance(value, dict):
            # Merge state dicts (operator.or_)
            state_dict["state"] = {**state_dict.get("state", {}), **value}
        elif key == "node_outputs" and isinstance(value, dict):
            # Merge node_outputs dicts (operator.or_)
            state_dict["node_outputs"] = {**state_dict.get("node_outputs", {}), **value}
        elif key in ["logs", "errors"] and isinstance(value, list):
            # Append to lists (operator.add)
            state_dict[key] = state_dict.get(key, []) + value
        else:
            # Replace value (last write wins)
            state_dict[key] = value
    
    # Create new state
    return WorkflowState(**state_dict)

