"""
Workflow Schema Definitions

Pydantic models for validating ReactFlow workflow definitions.
These schemas provide type-safe validation of workflow structure
before compilation and execution.

Node Types (35 as of 2025):
- Control flow: conditional, loop, parallel, delay, end
- Agent: agent_call, orchestrator, judge
- Data: json_transform, template_render, state_update
- Storage: file_read, file_write, vector_search, vector_upsert
- Integration: http_request, email_send, tool_call
- Document: document_process, document_generate
- And more...
"""

from __future__ import annotations

import logging
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, Field, field_validator, model_validator

logger = logging.getLogger(__name__)


# ============================================================================
# ENUMS
# ============================================================================

class ReactFlowNodeType(str, Enum):
    """Known ReactFlow node types in the workflow system."""
    # Control Flow
    START = "start"
    END = "end"
    CONDITIONAL = "conditional"
    LOOP = "loop"
    PARALLEL = "parallel"
    DELAY = "delay"
    RETRY = "retry"
    ERROR_HANDLER = "error_handler"

    # Agent Nodes
    AGENT = "agent"
    AGENT_CALL = "agent_call"
    ORCHESTRATOR = "orchestrator"
    JUDGE = "judge"
    HUMAN_INPUT = "human_input"

    # Data Transformation
    JSON_TRANSFORM = "json_transform"
    TEMPLATE_RENDER = "template_render"
    STATE_UPDATE = "state_update"
    VARIABLE_SET = "variable_set"
    SCRIPT = "script"

    # Storage Operations
    FILE_READ = "file_read"
    FILE_WRITE = "file_write"
    VECTOR_SEARCH = "vector_search"
    VECTOR_UPSERT = "vector_upsert"
    DATABASE_QUERY = "database_query"

    # Integrations
    HTTP_REQUEST = "http_request"
    EMAIL_SEND = "email_send"
    TOOL_CALL = "tool_call"
    MCP_TOOL = "mcp_tool"
    WEBHOOK = "webhook"

    # Document Operations
    DOCUMENT_PROCESS = "document_process"
    DOCUMENT_GENERATE = "document_generate"
    DOCUMENT_EXTRACT = "document_extract"

    # Media Operations
    IMAGE_GENERATION = "image_generation"
    TEXT_TO_SPEECH = "text_to_speech"
    SPEECH_TO_TEXT = "speech_to_text"

    # Subworkflow
    SUBWORKFLOW = "subworkflow"
    FUNCTION_CALL = "function_call"

    # Custom/Unknown (for extensibility)
    CUSTOM = "custom"


class ConditionType(str, Enum):
    """Condition types for conditional nodes."""
    EQUALS = "equals"
    NOT_EQUALS = "not_equals"
    CONTAINS = "contains"
    NOT_CONTAINS = "not_contains"
    GREATER_THAN = "greater_than"
    LESS_THAN = "less_than"
    IS_EMPTY = "is_empty"
    IS_NOT_EMPTY = "is_not_empty"
    REGEX_MATCH = "regex_match"
    TRUTHY = "truthy"
    FALSY = "falsy"


class HttpMethod(str, Enum):
    """HTTP methods for HTTP request nodes."""
    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"
    HEAD = "HEAD"
    OPTIONS = "OPTIONS"


# ============================================================================
# BASE MODELS
# ============================================================================

class ReactFlowPosition(BaseModel):
    """Position of a node in the ReactFlow canvas."""
    x: float = Field(default=0.0, description="X coordinate")
    y: float = Field(default=0.0, description="Y coordinate")


class ReactFlowNodeData(BaseModel):
    """Base data model for ReactFlow node data.

    This is a flexible model that allows arbitrary data while
    defining common fields used across node types.
    """
    label: Optional[str] = Field(default=None, description="Display label for the node")
    description: Optional[str] = Field(default=None, description="Node description")

    # Agent-related fields
    agent_id: Optional[int] = Field(default=None, description="Agent ID for agent nodes")
    agent_slug: Optional[str] = Field(default=None, description="Agent slug as alternative to ID")

    # Tool-related fields
    tool_name: Optional[str] = Field(default=None, description="Tool name for tool_call nodes")
    tool_args: Optional[Dict[str, Any]] = Field(default=None, description="Tool arguments")

    # Conditional fields
    condition_type: Optional[str] = Field(default=None, description="Type of condition")
    left_operand_key: Optional[str] = Field(default=None, description="State key for left operand")
    right_operand: Optional[Any] = Field(default=None, description="Right operand value")

    # Loop fields
    items_key: Optional[str] = Field(default=None, description="State key containing items to iterate")
    loop_variable: Optional[str] = Field(default="item", description="Variable name for current item")

    # HTTP request fields
    url: Optional[str] = Field(default=None, description="URL for HTTP requests")
    method: Optional[str] = Field(default=None, description="HTTP method")
    headers: Optional[Dict[str, str]] = Field(default=None, description="HTTP headers")
    body: Optional[Any] = Field(default=None, description="Request body")

    # File operation fields
    file_path: Optional[str] = Field(default=None, description="File path for read/write operations")
    content: Optional[str] = Field(default=None, description="Content to write")

    # Vector operation fields
    collection_name: Optional[str] = Field(default=None, description="Vector collection name")
    query: Optional[str] = Field(default=None, description="Search query")
    documents: Optional[List[Any]] = Field(default=None, description="Documents to upsert")

    # Template fields
    template: Optional[str] = Field(default=None, description="Template string")
    template_variables: Optional[Dict[str, Any]] = Field(default=None, description="Template variables")

    # Transform fields
    transformation: Optional[Dict[str, Any]] = Field(default=None, description="JSON transformation spec")
    jq_expression: Optional[str] = Field(default=None, description="JQ expression for transformation")

    # Email fields
    to: Optional[Union[str, List[str]]] = Field(default=None, description="Email recipients")
    subject: Optional[str] = Field(default=None, description="Email subject")

    # State output fields
    output_key: Optional[str] = Field(default=None, description="Key to store output in state")

    # Subworkflow fields
    workflow_id: Optional[int] = Field(default=None, description="Subworkflow ID")
    workflow_slug: Optional[str] = Field(default=None, description="Subworkflow slug")

    # Additional arbitrary data
    config: Optional[Dict[str, Any]] = Field(default=None, description="Additional configuration")

    class Config:
        extra = "allow"  # Allow additional fields for extensibility


class ReactFlowNode(BaseModel):
    """A node in the ReactFlow graph."""
    id: str = Field(..., description="Unique node identifier")
    type: str = Field(..., description="Node type")
    position: ReactFlowPosition = Field(default_factory=ReactFlowPosition, description="Node position")
    data: ReactFlowNodeData = Field(default_factory=ReactFlowNodeData, description="Node configuration data")

    # Optional ReactFlow-specific fields
    width: Optional[float] = Field(default=None, description="Node width")
    height: Optional[float] = Field(default=None, description="Node height")
    selected: Optional[bool] = Field(default=None, description="Whether node is selected")
    dragging: Optional[bool] = Field(default=None, description="Whether node is being dragged")

    class Config:
        extra = "allow"  # Allow additional ReactFlow fields

    @field_validator("id")
    @classmethod
    def validate_id(cls, v: str) -> str:
        """Validate node ID is non-empty."""
        if not v or not v.strip():
            raise ValueError("Node ID cannot be empty")
        return v.strip()

    @field_validator("type")
    @classmethod
    def validate_type(cls, v: str) -> str:
        """Validate node type is non-empty."""
        if not v or not v.strip():
            raise ValueError("Node type cannot be empty")
        return v.strip()


class ReactFlowEdge(BaseModel):
    """An edge connecting two nodes in the ReactFlow graph."""
    id: Optional[str] = Field(default=None, description="Edge identifier")
    source: str = Field(..., description="Source node ID")
    target: str = Field(..., description="Target node ID")
    sourceHandle: Optional[str] = Field(default=None, description="Source handle ID")
    targetHandle: Optional[str] = Field(default=None, description="Target handle ID")

    # Edge styling/labeling
    label: Optional[str] = Field(default=None, description="Edge label")
    type: Optional[str] = Field(default=None, description="Edge type for styling")
    animated: Optional[bool] = Field(default=None, description="Whether edge is animated")

    # Conditional edge data
    data: Optional[Dict[str, Any]] = Field(default=None, description="Edge metadata")

    class Config:
        extra = "allow"  # Allow additional ReactFlow fields

    @field_validator("source", "target")
    @classmethod
    def validate_source_target(cls, v: str) -> str:
        """Validate source/target are non-empty."""
        if not v or not v.strip():
            raise ValueError("Edge source/target cannot be empty")
        return v.strip()

    @model_validator(mode="after")
    def validate_edge(self) -> "ReactFlowEdge":
        """Validate edge doesn't connect node to itself."""
        if self.source == self.target:
            raise ValueError(f"Edge cannot connect node '{self.source}' to itself")
        return self


class ReactFlowDefinition(BaseModel):
    """Complete ReactFlow workflow definition."""
    nodes: List[ReactFlowNode] = Field(default_factory=list, description="List of workflow nodes")
    edges: List[ReactFlowEdge] = Field(default_factory=list, description="List of workflow edges")

    # Optional viewport state
    viewport: Optional[Dict[str, Any]] = Field(default=None, description="ReactFlow viewport state")

    class Config:
        extra = "allow"

    @model_validator(mode="after")
    def validate_graph_structure(self) -> "ReactFlowDefinition":
        """Validate overall graph structure."""
        errors = []

        # Build set of node IDs
        node_ids = {node.id for node in self.nodes}

        # Validate all edges reference existing nodes
        for edge in self.edges:
            if edge.source not in node_ids:
                errors.append(f"Edge references non-existent source node: {edge.source}")
            if edge.target not in node_ids:
                errors.append(f"Edge references non-existent target node: {edge.target}")

        # Check for duplicate node IDs
        if len(node_ids) != len(self.nodes):
            seen = set()
            duplicates = []
            for node in self.nodes:
                if node.id in seen:
                    duplicates.append(node.id)
                seen.add(node.id)
            if duplicates:
                errors.append(f"Duplicate node IDs: {', '.join(duplicates)}")

        if errors:
            raise ValueError("; ".join(errors))

        return self

    def get_node_by_id(self, node_id: str) -> Optional[ReactFlowNode]:
        """Get a node by its ID."""
        for node in self.nodes:
            if node.id == node_id:
                return node
        return None

    def get_outgoing_edges(self, node_id: str) -> List[ReactFlowEdge]:
        """Get all edges originating from a node."""
        return [edge for edge in self.edges if edge.source == node_id]

    def get_incoming_edges(self, node_id: str) -> List[ReactFlowEdge]:
        """Get all edges targeting a node."""
        return [edge for edge in self.edges if edge.target == node_id]

    def get_start_nodes(self) -> List[ReactFlowNode]:
        """Get all nodes with no incoming edges (entry points)."""
        nodes_with_incoming = {edge.target for edge in self.edges}
        return [node for node in self.nodes if node.id not in nodes_with_incoming]

    def get_end_nodes(self) -> List[ReactFlowNode]:
        """Get all nodes with no outgoing edges (terminal nodes)."""
        nodes_with_outgoing = {edge.source for edge in self.edges}
        return [node for node in self.nodes if node.id not in nodes_with_outgoing]


# ============================================================================
# VALIDATION HELPERS
# ============================================================================

class WorkflowSchemaValidator:
    """Validates ReactFlow definitions against Pydantic schemas."""

    @staticmethod
    def validate_definition(
        definition: Dict[str, Any],
        strict: bool = False
    ) -> tuple[bool, List[str], Optional[ReactFlowDefinition]]:
        """
        Validate a ReactFlow definition dict against the schema.

        Args:
            definition: The ReactFlow definition to validate
            strict: If True, reject unknown node types

        Returns:
            Tuple of (is_valid, errors, parsed_definition)
        """
        errors = []
        parsed = None

        try:
            parsed = ReactFlowDefinition.model_validate(definition)

            # Additional validation for strict mode
            if strict:
                known_types = {t.value for t in ReactFlowNodeType}
                for node in parsed.nodes:
                    if node.type not in known_types:
                        errors.append(
                            f"Unknown node type '{node.type}' in node '{node.id}'. "
                            f"Known types: {', '.join(sorted(known_types))}"
                        )

        except Exception as e:
            errors.append(str(e))

        return (len(errors) == 0, errors, parsed)

    @staticmethod
    def validate_node_config(
        node_type: str,
        node_data: Dict[str, Any]
    ) -> List[str]:
        """
        Validate that a node has required configuration for its type.

        Args:
            node_type: The type of node
            node_data: The node's data dictionary

        Returns:
            List of validation errors
        """
        errors = []

        # Define required fields per node type
        required_fields: Dict[str, List[str]] = {
            "agent_call": ["agent_id"],
            "agent": ["agent_id"],
            "http_request": ["url", "method"],
            "conditional": ["condition_type", "left_operand_key"],
            "loop": ["items_key"],
            "document_process": ["file_path"],
            "vector_search": ["collection_name", "query"],
            "vector_upsert": ["collection_name", "documents"],
            "file_read": ["file_path"],
            "file_write": ["file_path", "content"],
            "template_render": ["template"],
            "json_transform": ["transformation"],
            "email_send": ["to", "subject"],
            "tool_call": ["tool_name"],
            "mcp_tool": ["tool_name"],
            "subworkflow": ["workflow_id"],
        }

        if node_type in required_fields:
            for field in required_fields[node_type]:
                if field not in node_data or not node_data[field]:
                    errors.append(f"Missing required field '{field}' for node type '{node_type}'")

        # Validate specific field formats
        if node_type == "http_request" and node_data.get("method"):
            valid_methods = [m.value for m in HttpMethod]
            if node_data["method"].upper() not in valid_methods:
                errors.append(f"Invalid HTTP method: {node_data['method']}")

        if node_type == "conditional" and node_data.get("condition_type"):
            valid_conditions = [c.value for c in ConditionType]
            if node_data["condition_type"] not in valid_conditions:
                errors.append(f"Invalid condition type: {node_data['condition_type']}")

        return errors


def validate_workflow_definition(definition: Dict[str, Any]) -> Dict[str, Any]:
    """
    Convenience function to validate a workflow definition.

    Args:
        definition: The ReactFlow definition dict

    Returns:
        Dict with 'valid', 'errors', and optionally 'parsed' keys
    """
    is_valid, errors, parsed = WorkflowSchemaValidator.validate_definition(definition)
    return {
        "valid": is_valid,
        "errors": errors,
        "parsed": parsed,
    }
