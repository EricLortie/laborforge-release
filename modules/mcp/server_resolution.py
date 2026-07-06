from __future__ import annotations

from typing import Optional, Tuple

from sqlalchemy import or_
from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import MCPServerDefinition, MCPServerInstance
from modules.mcp.tenancy import select_preferred_runtime_instance, uses_shared_runtime


def _server_rank(
    row: Tuple[MCPServerInstance, MCPServerDefinition],
    ecosystem_id: Optional[int],
) -> Tuple[int, str, str, int]:
    instance, definition = row

    if ecosystem_id is not None:
        if instance.ecosystem_id == ecosystem_id:
            primary_rank = 0
        elif instance.ecosystem_id == ADMIN_ECOSYSTEM_ID:
            primary_rank = 1
        elif instance.ecosystem_id is None:
            primary_rank = 2
        else:
            primary_rank = 3
    else:
        if instance.ecosystem_id is None:
            primary_rank = 0
        elif instance.ecosystem_id == ADMIN_ECOSYSTEM_ID:
            primary_rank = 1
        else:
            primary_rank = 2

    return (
        primary_rank,
        definition.name or "",
        instance.instance_name or "",
        int(instance.id or 0),
    )


def resolve_mcp_server_instance(
    db: Session,
    *,
    server_name: str,
    ecosystem_id: Optional[int] = None,
    require_enabled: bool = True,
) -> MCPServerInstance:
    """Resolve an MCP server instance using the same precedence across surfaces."""
    normalized_name = (server_name or "").strip()
    if not normalized_name:
        raise LookupError("MCP server name is required")

    query = (
        db.query(MCPServerInstance, MCPServerDefinition)
        .join(MCPServerDefinition, MCPServerDefinition.id == MCPServerInstance.definition_id)
        .filter(
            or_(
                MCPServerDefinition.name == normalized_name,
                MCPServerInstance.instance_name == normalized_name,
            )
        )
    )

    if require_enabled:
        query = query.filter(MCPServerInstance.enabled == True)  # noqa: E712

    rows = query.all()
    if not rows:
        raise LookupError(f"MCP server '{normalized_name}' not found")

    instances = [row[0] for row in rows]
    definitions_by_id = {row[1].id: row[1] for row in rows if row[1] is not None}

    exact_instance_matches = [
        instance for instance in instances if (instance.instance_name or "").strip() == normalized_name
    ]
    if exact_instance_matches:
        exact_instance_matches.sort(key=lambda instance: (instance.instance_name or "", int(instance.id or 0)))
        return exact_instance_matches[0]

    grouped = {}
    for instance in instances:
        grouped.setdefault(instance.definition_id, []).append(instance)

    ranked_rows: list[Tuple[MCPServerInstance, MCPServerDefinition]] = []
    for definition_id, instance_group in grouped.items():
        definition = definitions_by_id.get(definition_id)
        if definition is None:
            continue
        if uses_shared_runtime(definition):
            preferred = select_preferred_runtime_instance(
                definition,
                instance_group,
                ecosystem_id=ecosystem_id,
            )
            if preferred is not None:
                ranked_rows.append((preferred, definition))
        else:
            scoped_instances = instance_group
            if ecosystem_id is not None:
                scoped_instances = [
                    instance
                    for instance in instance_group
                    if instance.ecosystem_id in {ecosystem_id, ADMIN_ECOSYSTEM_ID, None}
                ]
            if not scoped_instances:
                continue
            ranked_rows.extend((instance, definition) for instance in scoped_instances)

    if not ranked_rows:
        raise LookupError(f"MCP server '{normalized_name}' not found")

    ranked_rows.sort(key=lambda row: _server_rank(row, ecosystem_id))
    return ranked_rows[0][0]
