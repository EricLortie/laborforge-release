"""
Pydantic schemas for the in-chat slash-command system.

These describe the wire format for:
  - The catalog endpoint (GET /api/conversations/{slug}/commands)
  - The per-message command envelope (message_metadata.commands[])
"""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


CommandKind = Literal["skill", "workflow", "tool", "memory", "control"]


class CommandCatalogItem(BaseModel):
    """One row in the slash-command palette."""

    kind: CommandKind
    ref: str = Field(
        ...,
        description="Stable identifier: skill/workflow slug, MCP tool name, or built-in command name.",
    )
    id: Optional[int] = Field(
        default=None,
        description="Numeric id when the item is a DB row (skill/workflow). None for tools and built-ins.",
    )
    name: str
    description: Optional[str] = None
    icon: Optional[str] = None
    category: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    params_schema: Optional[Dict[str, Any]] = Field(
        default=None,
        description="JSON-Schema fragment describing accepted params. None == no params.",
    )
    source: str = Field(
        ...,
        description=(
            "Provenance string for debugging and UI tooltips, e.g. "
            "'catalog:skill:ecosystem', 'catalog:workflow:system', 'mcp:<server>', 'builtin'."
        ),
    )

    model_config = ConfigDict(extra="forbid")


class CommandCatalogResponse(BaseModel):
    """Response for GET /api/conversations/{slug}/commands."""

    items: List[CommandCatalogItem]
    total: int
    query: Optional[str] = None


class MessageCommandRef(BaseModel):
    """
    One command the user attached to a chat message.

    Lives at message_metadata.commands[i]. Validated server-side against the
    catalog before being threaded into the agent's turn context.
    """

    kind: CommandKind
    ref: str
    id: Optional[int] = None
    params: Dict[str, Any] = Field(default_factory=dict)
    label: Optional[str] = Field(
        default=None,
        description="Display label captured client-side; helpful for audit logs.",
    )
    source: Optional[str] = Field(
        default=None,
        description="Provenance recorded by the client; informational only.",
    )

    model_config = ConfigDict(extra="forbid")
