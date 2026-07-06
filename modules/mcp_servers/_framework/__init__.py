"""
MCP Server Framework

Provides a standardized base architecture for all MCP servers in LaborForge.
This framework eliminates boilerplate and ensures consistent patterns across
all 18+ MCP servers.

Implements MCP 2025-11-25 specification with:
- Streamable HTTP transport with session management
- Tool annotations and output schemas
- Resource annotations and blob support
- Task primitive for async operations (Phase 4)
- Elicitation for user input (Phase 5)

Usage:
    from modules.mcp_servers._framework import (
        BaseMCPServer,
        mcp_tool,
        MCPContext,
        ToolAnnotations,
        DurationEstimate,
    )

    class MyServer(BaseMCPServer):
        @mcp_tool(
            name="my_tool",
            description="Does something",
            output_schema={"type": "object", "properties": {"result": {"type": "string"}}},
            progress=True,
            estimated_duration=DurationEstimate.MODERATE,
        )
        async def my_tool(self, arg1: str, ctx: MCPContext) -> Dict[str, Any]:
            return {"status": "success", "result": arg1}

References:
- https://modelcontextprotocol.io/specification/2025-11-25
"""

from modules.mcp_servers._framework.base_server import BaseMCPServer, MCPResourceHandler
from modules.mcp_servers._framework.decorators import mcp_tool, mcp_resource
from modules.mcp_servers._framework.models import (
    ToolCallRequest,
    ToolCallResponse,
    MCPContext,
    ToolDefinition,
    MCP_PROTOCOL_VERSION,
    InitializeRequest,
    InitializeResponse,
    ResourceDefinition,
    ResourceContent,
    ResourceReadResponse,
    TaskOptions,
    TaskResponse,
    DEFAULT_SERVER_CAPABILITIES,
)
from modules.mcp_servers._framework.annotations import (
    ToolAnnotations,
    ResourceAnnotations,
    DurationEstimate,
    AudienceType,
    PriorityLevel,
    ANNOTATIONS_READ_ONLY,
    ANNOTATIONS_WRITE,
    ANNOTATIONS_DESTRUCTIVE,
    ANNOTATIONS_LONG_RUNNING,
    ANNOTATIONS_ASYNC,
)
from modules.mcp_servers._framework.context import extract_context
from modules.mcp_servers._framework.ui_resources import UIResourceManager
from modules.mcp_servers._framework.ui_components import (
    register_component,
    get_component,
    list_components,
    generate_component,
    scaffold_component,
    ComponentDefinition,
    COMPONENT_REGISTRY,
)

__all__ = [
    # Core server classes
    "BaseMCPServer",
    "MCPResourceHandler",
    "mcp_tool",
    "mcp_resource",
    # Models
    "MCPContext",
    "ToolCallRequest",
    "ToolCallResponse",
    "ToolDefinition",
    "MCP_PROTOCOL_VERSION",
    "InitializeRequest",
    "InitializeResponse",
    "ResourceDefinition",
    "ResourceContent",
    "ResourceReadResponse",
    "TaskOptions",
    "TaskResponse",
    "DEFAULT_SERVER_CAPABILITIES",
    # Annotations (MCP 2025-11-25)
    "ToolAnnotations",
    "ResourceAnnotations",
    "DurationEstimate",
    "AudienceType",
    "PriorityLevel",
    "ANNOTATIONS_READ_ONLY",
    "ANNOTATIONS_WRITE",
    "ANNOTATIONS_DESTRUCTIVE",
    "ANNOTATIONS_LONG_RUNNING",
    "ANNOTATIONS_ASYNC",
    # Context extraction
    "extract_context",
    # UI Resources
    "UIResourceManager",
    # Component system
    "register_component",
    "get_component",
    "list_components",
    "generate_component",
    "scaffold_component",
    "ComponentDefinition",
    "COMPONENT_REGISTRY",
]
