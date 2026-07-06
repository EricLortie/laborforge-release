"""
LaborForge Tools Module

This module provides infrastructure for tool execution in LangGraph workflows.

NOTE: All agent tools have been migrated to MCP (Model Context Protocol) servers.
The legacy @tool decorated functions are no longer used. Tool access is now via:

- Admin MCP Server: System stats, health, providers, capabilities
- Content MCP Server: Documents, files, summaries, authoring workflows
- Collaboration MCP Server (A2A): Agent discovery, details
- Communication MCP Server: Email, notifications
- Human Interaction MCP Server: User contact, lookup
- Media MCP Server: Images, video, avatars
- Memory MCP Server: Agent memory CRUD
- Search MCP Server: Tavily, Wikipedia
- Vector MCP Server: Vector DB operations
- Workflow MCP Server: Agent tasks, conversations
- Analytics MCP Server: Analytics collection

This module now only contains infrastructure code:
- workflow_nodes.py: LangGraph workflow node helpers
- action_registry.py: Tool action registry
- schemas.py: Data type schemas
- metadata.py: Tool metadata helpers
- conversation_actions.py: Conversation primitives
- docs_generator.py: Documentation generation
"""

__version__ = "2.0.0"  # MCP Migration Complete

# Import infrastructure modules only
try:
    from .workflow_nodes import ToolWorkflowNodes
except ImportError:
    # Graceful fallback if dependencies aren't available
    ToolWorkflowNodes = None

# All tool functions are now accessed via MCP servers, not direct imports.
# Use the MCP client system to call tools.