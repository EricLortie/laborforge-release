from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy.orm import Session

from modules.models import MCPServerDefinition, MCPServerInstance
from modules.mcp.tenancy import (
    is_tenant_ready_for_definition,
    resolve_runtime_instance_for_definition,
)


def validate_required_mcp_surfaces(
    db: Session,
    *,
    ecosystem_id: int,
    mcp_requirements: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    Validate that an ecosystem has the required MCP capability surfaces.

    Contract:
    - Only evaluates requirement entries where required=true.
    - Supports selectorType=mcp_definition and selectorType=mcp_instance.
    - Scope handling:
      - platform: instance.ecosystem_id IS NULL
      - ecosystem: instance.ecosystem_id == ecosystem_id
      - any: either platform or ecosystem scope
      - (missing/unknown): treated as ecosystem scope for safety

    Returns:
        List of missing requirement descriptors. Empty => OK.
    """
    reqs = mcp_requirements.get("requirements") or []
    if not isinstance(reqs, list):
        return []

    missing: List[Dict[str, Any]] = []

    for req in reqs:
        if not isinstance(req, dict):
            continue
        if not bool(req.get("required")):
            continue

        selector_type = (req.get("selectorType") or "").strip()
        scope = (req.get("scope") or "").strip().lower()

        if selector_type == "mcp_definition":
            definition_name = (req.get("definitionName") or "").strip()
            if not definition_name:
                continue

            definition = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.name == definition_name)
                .first()
            )
            if not definition:
                missing.append(
                    {
                        "selectorType": "mcp_definition",
                        "definitionName": definition_name,
                        "scope": scope or "ecosystem",
                        "reason": "definition not found",
                        "required": True,
                        "permissionLevel": req.get("permissionLevel"),
                    }
                )
                continue

            runtime_instance = resolve_runtime_instance_for_definition(
                db,
                definition,
                ecosystem_id=ecosystem_id,
                require_enabled=True,
            )
            if not runtime_instance:
                missing.append(
                    {
                        "selectorType": "mcp_definition",
                        "definitionName": definition_name,
                        "scope": scope or "ecosystem",
                        "reason": "no enabled instance found",
                        "required": True,
                        "permissionLevel": req.get("permissionLevel"),
                    }
                )
                continue

            if not is_tenant_ready_for_definition(
                db,
                definition,
                ecosystem_id,
                runtime_instance=runtime_instance,
            ):
                # Platform-scoped requirements resolve through platform instances and
                # do not require per-tenant activation records.
                if (
                    (scope == "platform")
                    or (getattr(definition, "scope", None) == "platform")
                    or (runtime_instance.ecosystem_id is None)
                ):
                    continue
                missing.append(
                    {
                        "selectorType": "mcp_definition",
                        "definitionName": definition_name,
                        "scope": scope or "ecosystem",
                        "reason": "tenant activation is not configured",
                        "required": True,
                        "permissionLevel": req.get("permissionLevel"),
                    }
                )

        elif selector_type == "mcp_instance":
            instance_id_raw = (
                req.get("instanceId")
                or req.get("instance_id")
                or req.get("mcp_instance_id")
                or req.get("mcpInstanceId")
            )
            instance_name = (
                req.get("instanceName") or req.get("instance_name") or req.get("mcpInstanceName")
            )
            instance_id: int | None = None
            instance: MCPServerInstance | None = None

            if instance_id_raw is not None:
                try:
                    instance_id = int(instance_id_raw)
                except (TypeError, ValueError):
                    instance_id = None

            if instance_id:
                instance = (
                    db.query(MCPServerInstance)
                    .filter(MCPServerInstance.id == instance_id)
                    .filter(MCPServerInstance.enabled == True)  # noqa: E712
                    .first()
                )
            elif isinstance(instance_name, str) and instance_name.strip():
                instance = (
                    db.query(MCPServerInstance)
                    .filter(MCPServerInstance.instance_name == instance_name.strip())
                    .filter(MCPServerInstance.enabled == True)  # noqa: E712
                    .first()
                )
                instance_id = instance.id if instance else None

            if not instance:
                missing.append(
                    {
                        "selectorType": "mcp_instance",
                        "instanceId": instance_id,
                        "instanceName": instance_name.strip() if isinstance(instance_name, str) else None,
                        "scope": scope or "ecosystem",
                        "reason": "no enabled instance found",
                        "required": True,
                        "permissionLevel": req.get("permissionLevel"),
                    }
                )
                continue

            # Hard scope sanity check
            if scope == "platform" and instance.ecosystem_id is not None:
                missing.append(
                    {
                        "selectorType": "mcp_instance",
                        "instanceId": instance_id,
                        "instanceName": instance.instance_name,
                        "scope": scope,
                        "reason": "instance is not platform-scoped",
                        "required": True,
                        "permissionLevel": req.get("permissionLevel"),
                    }
                )
            elif scope == "ecosystem" and instance.ecosystem_id != ecosystem_id:
                missing.append(
                    {
                        "selectorType": "mcp_instance",
                        "instanceId": instance_id,
                        "instanceName": instance.instance_name,
                        "scope": scope,
                        "reason": "instance is not in ecosystem scope",
                        "required": True,
                        "permissionLevel": req.get("permissionLevel"),
                    }
                )

        else:
            # Unknown selector types are ignored for now (future: tool_name, provider, etc.)
            continue

    return missing


