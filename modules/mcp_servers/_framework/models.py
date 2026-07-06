"""
MCP Framework Models

Pydantic models for MCP request/response handling and context management.
Implements MCP 2025-11-25 specification.

References:
- https://modelcontextprotocol.io/specification/2025-11-25/server/tools
- https://modelcontextprotocol.io/specification/2025-11-25/server/resources
"""

from dataclasses import dataclass, field
from typing import Dict, Any, List, Optional, Callable
from pydantic import BaseModel, Field

from modules.mcp_servers._framework.annotations import ToolAnnotations, ResourceAnnotations


# MCP Protocol version
MCP_PROTOCOL_VERSION = "2025-11-25"


class TaskOptions(BaseModel):
    """Options for task-augmented tool requests (MCP 2025-11-25)."""

    ttl: int = Field(
        default=600,
        description="Task time-to-live in seconds",
        ge=1,
        le=86400,
    )


class ToolCallRequest(BaseModel):
    """MCP tools/call request model."""

    name: str = Field(..., description="Tool name to execute")
    arguments: Dict[str, Any] = Field(
        default_factory=dict, description="Tool arguments"
    )
    # Task support (MCP 2025-11-25)
    task: Optional[TaskOptions] = Field(
        default=None,
        description="Task options for async execution"
    )


class TaskResponse(BaseModel):
    """Response for task-augmented tool calls (MCP 2025-11-25)."""

    taskId: str = Field(..., description="Unique task identifier")
    status: str = Field(..., description="Task status: working, completed, failed, cancelled")
    pollInterval: Optional[int] = Field(
        default=5000,
        description="Suggested polling interval in milliseconds"
    )


class ToolCallResponse(BaseModel):
    """MCP tools/call response model."""

    content: List[Dict[str, Any]] = Field(..., description="Tool execution results")
    isError: Optional[bool] = Field(
        False, description="Whether execution resulted in error"
    )
    # Structured content (MCP 2025-11-25)
    structuredContent: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Structured response matching outputSchema"
    )
    # Task response for async execution
    task: Optional[TaskResponse] = Field(
        default=None,
        description="Task info for async execution"
    )


@dataclass
class MCPContext:
    """
    Execution context for MCP tools.

    Contains authenticated context from request headers and additional
    metadata needed for tool execution. This is automatically injected
    into tool handlers.

    SECURITY: This context is extracted from trusted sources (headers, JWT, session).
    LLMs should NEVER be able to set these values directly - they are injected
    by middleware after authentication.

    Access Control Patterns:
    1. Internal: Our platform's agents - full access, trusted headers
    2. External Authenticated: Third-party agents with OAuth/API key
    3. Public: Anonymous access for discovery endpoints

    References:
    - MCP Authorization Spec (Nov 2025): https://modelcontextprotocol.io/specification/draft/basic/authorization
    - OAuth 2.1: https://datatracker.ietf.org/doc/html/draft-ietf-oauth-v2-1-07
    """

    # Core identity (caller context)
    ecosystem_id: Optional[int] = None
    agent_id: Optional[int] = None
    user_id: Optional[int] = None
    conversation_id: Optional[int] = None

    # Request tracking
    request_id: Optional[str] = None
    raw_headers: Dict[str, str] = field(default_factory=dict)

    # Access control fields (OAuth 2.1 / API key support)
    client_type: str = "internal"  # "internal" | "external" | "public"
    scopes: frozenset = field(default_factory=frozenset)  # OAuth scopes granted
    api_key_id: Optional[int] = None  # If authenticated via API key
    external_agent_id: Optional[int] = None  # ExternalAgentRegistration ID
    rate_limit_tier: str = "internal"  # "internal" | "registered" | "guest"
    is_authenticated: bool = False  # True if auth validated (internal/OAuth/API key)

    # JWT claims (when OAuth authenticated)
    jwt_subject: Optional[str] = None  # sub claim
    jwt_issuer: Optional[str] = None  # iss claim
    jwt_expires_at: Optional[int] = None  # exp claim (Unix timestamp)

    def to_kwargs(self) -> Dict[str, Any]:
        """Convert context to kwargs dict for tool handlers."""
        return {
            "ecosystem_id": self.ecosystem_id,
            "agent_id": self.agent_id,
            "user_id": self.user_id,
            "conversation_id": self.conversation_id,
        }

    def has_scope(self, scope: str) -> bool:
        """Check if context has a specific OAuth scope."""
        return scope in self.scopes

    def has_any_scope(self, scopes: List[str]) -> bool:
        """Check if context has any of the specified scopes."""
        return bool(self.scopes & set(scopes))

    def has_all_scopes(self, scopes: List[str]) -> bool:
        """Check if context has all of the specified scopes."""
        return set(scopes) <= self.scopes

    @property
    def is_internal(self) -> bool:
        """Check if this is an internal (our platform) client."""
        return self.client_type == "internal"

    @property
    def is_external(self) -> bool:
        """Check if this is an external authenticated client."""
        return self.client_type == "external"

    @property
    def is_public(self) -> bool:
        """Check if this is a public/anonymous client."""
        return self.client_type == "public"

    def require_scope(self, scope: str, tool_name: str = "tool") -> None:
        """
        Require a specific scope, raising PermissionError if not present.

        Args:
            scope: Required OAuth scope
            tool_name: Tool name for error message

        Raises:
            PermissionError: If scope is not granted
        """
        if not self.has_scope(scope):
            raise PermissionError(
                f"Scope '{scope}' required for {tool_name}. "
                f"Granted scopes: {sorted(self.scopes)}"
            )


@dataclass
class ToolDefinition:
    """
    Definition of an MCP tool.

    Generated from @mcp_tool decorated methods and used to build
    the MCP tools registry for /tools/list endpoint.

    Implements MCP 2025-11-25 tool specification with:
    - outputSchema for structured responses
    - title and icons for display
    - annotations for behavior hints
    """

    name: str
    description: str
    handler: Callable
    input_schema: Dict[str, Any]

    # MCP 2025-11-25 new fields
    title: Optional[str] = None  # Human-readable display title
    output_schema: Optional[Dict[str, Any]] = None  # JSON Schema for structured output
    icons: Optional[List[str]] = None  # Icon URIs/names for display
    annotations: Optional[ToolAnnotations] = None  # Behavior hints

    # MCP Apps UI support
    ui_resource: Optional[str] = None

    # Cost tracking for agent decision making
    action_cost: int = 1

    # Input constraints (enhanced in 2025-11-25)
    input_constraints: Optional[Dict[str, Dict[str, Any]]] = None

    # Approval-gate metadata. Mirrors the @mcp_tool decorator's
    # ``approval_required`` / ``approval_tags`` / ``approval_context``
    # fields. The MCP client dispatcher reads these to decide whether
    # a call needs to route through ``ApprovalGateService.gate_tool_call``
    # before executing. Surfaced over the wire under the LaborForge
    # ``_meta.laborforge.approval`` namespace so discovery can sync them
    # into ``mcp_discovered_tools``.
    approval_required: bool = False
    approval_tags: Optional[List[str]] = None
    approval_context: Optional[str] = None

    # Pay-gate metadata. Parallel shape to the approval-gate fields
    # above. Surfaced over the wire under ``_meta.laborforge.payment``
    # so ``modules.mcp.tool_discovery`` can sync into
    # ``mcp_discovered_tools.payment_*`` columns. The dispatcher reads
    # those columns at call time and routes through
    # ``PaymentGateService.gate_payment_call`` when ``required=True``
    # OR when ecosystem cascading config has a tool-level override.
    payment_required: bool = False
    payment_cents: Optional[int] = None
    payment_currency: Optional[str] = None
    payment_description: Optional[str] = None
    payment_basis: Optional[str] = None
    payment_tags: Optional[List[str]] = None

    def to_mcp_format(self) -> Dict[str, Any]:
        """Convert to MCP protocol format for tools/list response."""
        result = {
            "name": self.name,
            "description": self.description,
            "inputSchema": self._build_input_schema(),
        }

        # MCP 2025-11-25 fields
        if self.title:
            result["title"] = self.title
        if self.output_schema:
            result["outputSchema"] = self.output_schema
        if self.icons:
            result["icons"] = self.icons
        if self.annotations:
            annotations_dict = self.annotations.to_dict()
            if annotations_dict:
                result["annotations"] = annotations_dict

        # _meta carries LaborForge-extension hints alongside the MCP
        # Apps UI fields. The ``ui`` and ``laborforge`` namespaces are
        # independent so clients that only understand one ignore the
        # other rather than choking.
        meta: Dict[str, Any] = {}
        if self.ui_resource:
            meta["ui"] = {"resourceUri": self.ui_resource}

        if self.approval_required or self.approval_tags or self.approval_context:
            meta.setdefault("laborforge", {})["approval"] = {
                "required": bool(self.approval_required),
                "tags": list(self.approval_tags or []),
                "context": self.approval_context,
            }

        if (
            self.payment_required
            or self.payment_cents is not None
            or self.payment_currency
            or self.payment_description
            or self.payment_basis
            or self.payment_tags
        ):
            meta.setdefault("laborforge", {})["payment"] = {
                "required": bool(self.payment_required),
                "cents": self.payment_cents,
                "currency": self.payment_currency,
                "description": self.payment_description,
                "basis": self.payment_basis,
                "tags": list(self.payment_tags or []),
            }

        if meta:
            result["_meta"] = meta

        return result

    def _build_input_schema(self) -> Dict[str, Any]:
        """Build input schema with constraints applied."""
        schema = dict(self.input_schema)

        # Apply input constraints if specified
        if self.input_constraints and "properties" in schema:
            for prop_name, constraints in self.input_constraints.items():
                if prop_name in schema["properties"]:
                    schema["properties"][prop_name].update(constraints)

        return schema

    def validate_output(self, output: Any) -> bool:
        """
        Validate output against outputSchema if defined.

        Args:
            output: Output data to validate

        Returns:
            True if valid or no schema defined, False if invalid
        """
        if not self.output_schema:
            return True

        try:
            import jsonschema
            jsonschema.validate(output, self.output_schema)
            return True
        except ImportError:
            # jsonschema not installed, skip validation
            return True
        except jsonschema.ValidationError:
            return False


class ResourceDefinition(BaseModel):
    """
    MCP resource definition for UI resources.

    Implements MCP 2025-11-25 resource specification with:
    - title and icons for display
    - annotations for metadata hints
    - size for progress display
    """

    uri: str = Field(..., description="Resource URI (e.g., ui://server/component)")
    name: str = Field(..., description="Human-readable resource name")
    description: Optional[str] = Field(None, description="Resource description")
    mimeType: str = Field("text/html", description="Resource MIME type")

    # MCP 2025-11-25 new fields
    title: Optional[str] = Field(None, description="Display title")
    icons: Optional[List[str]] = Field(None, description="Icon URIs")
    size: Optional[int] = Field(None, description="Resource size in bytes")
    annotations: Optional[Dict[str, Any]] = Field(None, description="Resource annotations")

    def to_mcp_format(self) -> Dict[str, Any]:
        """Convert to MCP protocol format."""
        result = {
            "uri": self.uri,
            "name": self.name,
            "mimeType": self.mimeType,
        }

        if self.description:
            result["description"] = self.description
        if self.title:
            result["title"] = self.title
        if self.icons:
            result["icons"] = self.icons
        if self.size is not None:
            result["size"] = self.size
        if self.annotations:
            result["annotations"] = self.annotations

        return result


class ResourceContent(BaseModel):
    """Content of a resource (MCP 2025-11-25)."""

    uri: str = Field(..., description="Resource URI")
    mimeType: str = Field(..., description="Content MIME type")
    text: Optional[str] = Field(None, description="Text content")
    blob: Optional[str] = Field(None, description="Base64-encoded binary content")


class ResourceReadResponse(BaseModel):
    """Response for resource read requests."""

    contents: List[Dict[str, Any]] = Field(..., description="Resource contents")


class InitializeRequest(BaseModel):
    """MCP initialize request (2025-11-25)."""

    protocolVersion: str = Field(
        default=MCP_PROTOCOL_VERSION,
        description="Requested protocol version"
    )
    capabilities: Dict[str, Any] = Field(
        default_factory=dict,
        description="Client capabilities"
    )
    clientInfo: Dict[str, Any] = Field(
        default_factory=dict,
        description="Client information"
    )


class InitializeResponse(BaseModel):
    """MCP initialize response (2025-11-25)."""

    protocolVersion: str = Field(
        default=MCP_PROTOCOL_VERSION,
        description="Negotiated protocol version"
    )
    capabilities: Dict[str, Any] = Field(
        default_factory=dict,
        description="Server capabilities"
    )
    serverInfo: Dict[str, Any] = Field(
        default_factory=dict,
        description="Server information"
    )
    sessionId: Optional[str] = Field(
        None,
        description="Session ID for resumability"
    )


# Server capability definitions (MCP 2025-11-25)
DEFAULT_SERVER_CAPABILITIES = {
    "tools": {
        "listChanged": True,
    },
    "resources": {
        "subscribe": True,
        "listChanged": True,
    },
    "tasks": {
        "requests": ["tools/call"],
    },
    "elicitation": {
        "form": {},
        "url": {},
    },
    "sampling": {},
    "roots": {
        "listChanged": True,
    },
    "logging": {},
}
