"""
CommandCatalogService — assemble the slash-command palette for one conversation.

The palette merges four kinds of agent-instructable concepts into a single
ranked list:

  - skill     : items from SkillService.get_accessible_skills (cascading)
  - workflow  : items from workflows.queries.get_available_workflows
  - tool      : MCP tools the active agent can call
  - memory    : built-in memory ops (recall, save, forget)
  - control   : built-in chat-control commands (help, clear, config, agent)

The result is read by GET /api/conversations/{slug}/commands and by the
client-side slash-command autocomplete. Validation of selected commands at
message-send time goes through CommandIntentService (Phase 3).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.mcp.tool_discovery import get_tool_discovery_service
from modules.schemas.chat_commands import CommandCatalogItem, CommandKind
from modules.services.skill_service import SkillService
from modules.workflows.queries import get_available_workflows


# ---------------------------------------------------------------------------
# Built-in command registry (static — not in the DB)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _BuiltIn:
    kind: CommandKind
    ref: str
    name: str
    description: str
    icon: Optional[str] = None
    params_schema: Optional[Dict[str, Any]] = None


_BUILTINS: List[_BuiltIn] = [
    _BuiltIn(
        kind="control",
        ref="help",
        name="Help",
        description="Show all commands available in this chat.",
        icon="help",
    ),
    _BuiltIn(
        kind="control",
        ref="clear",
        name="Clear context",
        description="Soft-clear the working context window for this turn. Does not delete history.",
        icon="clear_all",
    ),
    _BuiltIn(
        kind="control",
        ref="agent",
        name="Switch agent",
        description="Address a different agent for the next turn (alternative to @mention).",
        icon="swap_horiz",
        params_schema={
            "type": "object",
            "properties": {"slug": {"type": "string"}},
            "required": ["slug"],
        },
    ),
    _BuiltIn(
        kind="control",
        ref="config",
        name="Configure session",
        description="Per-session overrides (model, temperature). Not persisted to the agent.",
        icon="tune",
        params_schema={
            "type": "object",
            "properties": {
                "model": {"type": "string"},
                "temperature": {"type": "number"},
            },
        },
    ),
    _BuiltIn(
        kind="memory",
        ref="recall",
        name="Recall memory",
        description="Search agent memory for a phrase and inject the top results.",
        icon="psychology",
        params_schema={
            "type": "object",
            "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
            "required": ["query"],
        },
    ),
    _BuiltIn(
        kind="memory",
        ref="save",
        name="Save to memory",
        description="Save the current message (or a substring) to agent memory.",
        icon="save",
        params_schema={
            "type": "object",
            "properties": {"content": {"type": "string"}, "scope": {"type": "string"}},
        },
    ),
    _BuiltIn(
        kind="memory",
        ref="forget",
        name="Forget memory",
        description="Mark a memory entry inactive by id or fuzzy query.",
        icon="delete_outline",
        params_schema={
            "type": "object",
            "properties": {"id": {"type": "integer"}, "query": {"type": "string"}},
        },
    ),
]


def builtin_refs() -> set[tuple[CommandKind, str]]:
    """Set of (kind, ref) pairs known to the built-in registry."""
    return {(b.kind, b.ref) for b in _BUILTINS}


# ---------------------------------------------------------------------------
# Catalog service
# ---------------------------------------------------------------------------

class CommandCatalogService:
    """Build and serve the slash-command catalog for one conversation."""

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    def build(
        self,
        agent_id: Optional[int] = None,
        query: Optional[str] = None,
        limit: int = 50,
    ) -> List[CommandCatalogItem]:
        """
        Build the catalog for the (ecosystem, agent) pair, filtered by query.

        agent_id is currently used only to scope MCP tool intersection; future
        phases may use it to filter skills by agent capability profile.
        """
        items: List[CommandCatalogItem] = []
        items.extend(self._skills(query))
        items.extend(self._workflows(query))
        items.extend(self._tools(query))
        items.extend(self._builtins(query))

        ranked = self._rank(items, query)
        return ranked[:limit]

    # -- per-kind loaders ---------------------------------------------------

    def _skills(self, query: Optional[str]) -> List[CommandCatalogItem]:
        service = SkillService(self.db, self.ecosystem_id)
        skills = service.get_accessible_skills(
            search=query,
            include_system=True,
            include_public=True,
            limit=200,
        )
        out: List[CommandCatalogItem] = []
        for s in skills:
            if s.ecosystem_id == self.ecosystem_id:
                source = "catalog:skill:ecosystem"
            elif s.is_system:
                source = "catalog:skill:system"
            else:
                source = "catalog:skill:public"
            out.append(
                CommandCatalogItem(
                    kind="skill",
                    ref=s.slug,
                    id=s.id,
                    name=s.name,
                    description=s.description,
                    icon=s.icon,
                    category=s.category,
                    tags=list(s.tags or []),
                    params_schema=s.input_schema or None,
                    source=source,
                )
            )
        return out

    def _workflows(self, query: Optional[str]) -> List[CommandCatalogItem]:
        workflows = get_available_workflows(self.db, self.ecosystem_id)
        out: List[CommandCatalogItem] = []
        q = (query or "").lower()
        for w in workflows:
            if not getattr(w, "is_active", True):
                continue
            haystack = " ".join(
                [w.name or "", w.slug or "", w.description or ""]
            ).lower()
            if q and q not in haystack:
                continue
            source = (
                "catalog:workflow:ecosystem"
                if w.ecosystem_id == self.ecosystem_id
                else "catalog:workflow:system"
            )
            out.append(
                CommandCatalogItem(
                    kind="workflow",
                    ref=w.slug,
                    id=w.id,
                    name=w.name,
                    description=w.description,
                    icon=None,
                    category=getattr(w, "workflow_category", None),
                    tags=list(getattr(w, "tags", []) or []),
                    params_schema=w.input_schema or None,
                    source=source,
                )
            )
        return out

    def _tools(self, query: Optional[str]) -> List[CommandCatalogItem]:
        discovery = get_tool_discovery_service()
        tools = discovery.get_all_mcp_tools(ecosystem_id=self.ecosystem_id)
        out: List[CommandCatalogItem] = []
        q = (query or "").lower()
        for t in tools:
            if not t.get("enabled", True):
                continue
            name = t.get("name") or ""
            desc = t.get("description") or ""
            if q and q not in (name + " " + desc).lower():
                continue
            out.append(
                CommandCatalogItem(
                    kind="tool",
                    ref=name,
                    id=t.get("id"),
                    name=name,
                    description=desc,
                    icon=None,
                    category=None,
                    tags=[],
                    params_schema=t.get("input_schema") or None,
                    source=f"mcp:{t.get('server_id')}",
                )
            )
        return out

    def _builtins(self, query: Optional[str]) -> List[CommandCatalogItem]:
        q = (query or "").lower()
        out: List[CommandCatalogItem] = []
        for b in _BUILTINS:
            if q and q not in (b.ref + " " + b.name + " " + b.description).lower():
                continue
            out.append(
                CommandCatalogItem(
                    kind=b.kind,
                    ref=b.ref,
                    id=None,
                    name=b.name,
                    description=b.description,
                    icon=b.icon,
                    category=None,
                    tags=[],
                    params_schema=b.params_schema,
                    source="builtin",
                )
            )
        return out

    # -- ranking ------------------------------------------------------------

    @staticmethod
    def _rank(
        items: List[CommandCatalogItem],
        query: Optional[str],
    ) -> List[CommandCatalogItem]:
        """Rank: exact-prefix > word-prefix > substring; builtins float on empty query."""
        q = (query or "").strip().lower()

        def score(item: CommandCatalogItem) -> tuple:
            ref = (item.ref or "").lower()
            name = (item.name or "").lower()
            if not q:
                # No query: built-ins first (discoverability), then skills, workflows, tools
                kind_order = {"control": 0, "memory": 1, "skill": 2, "workflow": 3, "tool": 4}
                return (kind_order.get(item.kind, 9), name)
            # With query: exact ref match wins, then prefix on ref/name, then substring
            if ref == q or name == q:
                return (0, name)
            if ref.startswith(q) or name.startswith(q):
                return (1, name)
            if q in ref or q in name:
                return (2, name)
            return (3, name)

        return sorted(items, key=score)
