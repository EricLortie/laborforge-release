"""
MCP Elicitation Package

Implements the Elicitation feature for MCP 2025-11-25 specification.
Enables servers to request structured input from users during tool execution.

Modes:
- Form: Structured data collection with JSON Schema validation
- URL: Redirect to external URLs for OAuth flows or sensitive data entry

Usage:
    from modules.mcp.elicitation import ElicitationManager, ElicitationMode

    manager = ElicitationManager.get_default()

    # Create form elicitation
    elicitation = await manager.create_form_elicitation(
        session_id="session-123",
        task_id="task-456",
        schema={
            "type": "object",
            "properties": {
                "name": {"type": "string", "minLength": 1},
                "email": {"type": "string", "format": "email"}
            },
            "required": ["name", "email"]
        },
        title="Enter your information",
    )

    # Or URL elicitation for OAuth
    elicitation = await manager.create_url_elicitation(
        session_id="session-123",
        task_id="task-456",
        url="https://auth.example.com/oauth/authorize?...",
        title="Sign in with Example",
    )

References:
- https://modelcontextprotocol.io/specification/2025-11-25/client/elicitation
"""

from modules.mcp.elicitation.models import (
    ElicitationMode,
    ElicitationState,
    ElicitationRequest,
    ElicitationResult,
    ElicitationInfo,
    URL_ELICITATION_REQUIRED_ERROR,
)
from modules.mcp.elicitation.manager import (
    ElicitationManager,
    get_elicitation_manager,
)

__all__ = [
    "ElicitationMode",
    "ElicitationState",
    "ElicitationRequest",
    "ElicitationResult",
    "ElicitationInfo",
    "ElicitationManager",
    "get_elicitation_manager",
    "URL_ELICITATION_REQUIRED_ERROR",
]
