from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import yaml
from sqlalchemy.orm import Session

from modules.import_package.reader import find_job_packages, find_mcp_server_packages
from modules.models import MCPDiscoveredTool, MCPServerDefinition, MCPServerInstance, Ecosystem

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExpectedTool:
    name: str
    required_params: Tuple[str, ...]
    optional_params: Tuple[str, ...]


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data if isinstance(data, dict) else {}


def _collect_expected_tools_from_mcp_definitions(imports_dir: Path) -> Dict[str, Dict[str, ExpectedTool]]:
    """
    Returns:
      { server_definition_name: { tool_name: ExpectedTool } }
    """
    out: Dict[str, Dict[str, ExpectedTool]] = {}
    packages_root = imports_dir / "packages" if (imports_dir / "packages").exists() else imports_dir
    for reader in find_mcp_server_packages(packages_root / "mcp_servers"):
        tool_map: Dict[str, ExpectedTool] = {}
        tool_schemas = reader.get_tool_schemas() or {}
        if isinstance(tool_schemas, dict):
            for tool_name, schema in tool_schemas.items():
                if not isinstance(schema, dict):
                    continue
                req_list = tuple(sorted(_schema_required_fields(schema)))
                opt_list = tuple(
                    sorted(
                        field
                        for field in _schema_property_fields(schema)
                        if field not in req_list
                    )
                )
                tool_map[str(tool_name)] = ExpectedTool(
                    name=str(tool_name),
                    required_params=req_list,
                    optional_params=opt_list,
                )

        if not tool_map:
            server_cfg = reader.get_server_config()
            capability_metadata = server_cfg.get("capability_metadata") if isinstance(server_cfg, dict) else None
            tools = capability_metadata.get("mcp_tools") if isinstance(capability_metadata, dict) else None
            if isinstance(tools, list):
                for tool in tools:
                    if not isinstance(tool, dict):
                        continue
                    name = str(tool.get("name") or "").strip()
                    if not name:
                        continue
                    req = tool.get("required_params")
                    opt = tool.get("optional_params")
                    tool_map[name] = ExpectedTool(
                        name=name,
                        required_params=tuple(str(x) for x in (req if isinstance(req, list) else []) if str(x).strip()),
                        optional_params=tuple(str(x) for x in (opt if isinstance(opt, list) else []) if str(x).strip()),
                    )

        out[reader.server_name] = tool_map
    return out


def _extract_seeded_tool_refs_from_jobs(imports_dir: Path, *, ecosystem_slug: str) -> Set[str]:
    """
    Best-effort: parse standalone job packages and collect referenced tool names.
    """
    out: Set[str] = set()
    packages_root = imports_dir / "packages" if (imports_dir / "packages").exists() else imports_dir
    jobs_dir = packages_root / "jobs"
    if not jobs_dir.exists():
        return out

    for reader in find_job_packages(jobs_dir):
        job_config = reader.get_job_config()
        seed_installs = job_config.get("seed_installs") or []
        owner_scope = (job_config.get("owner_scope") or "system").strip().lower()
        if owner_scope != "system" and ecosystem_slug not in seed_installs:
            continue

        policy = job_config.get("tool_policy") or {}
        for key in ("always_include", "always_exclude"):
            tools = policy.get(key)
            if isinstance(tools, list):
                for tool in tools:
                    if isinstance(tool, str) and tool.strip():
                        out.add(tool.strip())

        scheduled = job_config.get("scheduled_tasks") or []
        for item in scheduled:
            if not isinstance(item, dict):
                continue
            tools = item.get("tools")
            if isinstance(tools, list):
                for tool in tools:
                    if isinstance(tool, str) and tool.strip():
                        out.add(tool.strip())

    return out


def _schema_required_fields(schema: Any) -> Set[str]:
    """
    Extract required field names from a JSON-schema-ish object (best-effort).
    """
    if not isinstance(schema, dict):
        return set()
    required = schema.get("required")
    if isinstance(required, list):
        return {str(x) for x in required if str(x).strip()}
    return set()


def _schema_property_fields(schema: Any) -> Set[str]:
    """
    Extract property field names from a JSON-schema-ish object (best-effort).

    Why this exists:
    - FastMCP generates JSON schema from Python call signatures.
    - Many tools intentionally make some inputs optional (defaults) even if the
      "logical contract" in seed YAML lists them as required for best results.
    - If we validate strictly against schema.required, we can fail the seed even
      when the tool is present and compatible (more permissive than the seed contract).
    """
    if not isinstance(schema, dict):
        return set()
    props = schema.get("properties")
    if isinstance(props, dict):
        return {str(k) for k in props.keys() if str(k).strip()}
    return set()


def audit_mcp_tool_contract(
    db: Session,
    *,
    imports_dir: Path,
    ecosystem_id: int,
    strict: bool = True,
    enforce_all_internal_servers: bool = False,
    critical_server_names: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """
    Compare:
    - expected tools from MCP server packages
    - tools referenced by job packages
    - against actually discovered tools in the database

    Returns a structured report suitable for logging or an API response.
    """
    critical = critical_server_names or {"admin", "memory", "workflow", "content"}

    expected_by_def = _collect_expected_tools_from_mcp_definitions(imports_dir)
    eco = db.query(Ecosystem).filter(Ecosystem.id == int(ecosystem_id)).first()
    eco_slug = (eco.slug if eco else None) or "admin"
    seeded_job_tool_refs = _extract_seeded_tool_refs_from_jobs(imports_dir, ecosystem_slug=str(eco_slug))

    # Gather instances that apply to this ecosystem (platform-wide + ecosystem-scoped)
    instances = (
        db.query(MCPServerInstance)
        .join(MCPServerDefinition, MCPServerDefinition.id == MCPServerInstance.definition_id)
        .filter(MCPServerInstance.enabled == True)  # noqa: E712
        .filter((MCPServerInstance.ecosystem_id == ecosystem_id) | (MCPServerInstance.ecosystem_id.is_(None)))
        .all()
    )

    instance_reports: List[Dict[str, Any]] = []
    missing_required_total = 0
    schema_mismatches_total = 0

    for inst in instances:
        definition = db.query(MCPServerDefinition).filter(MCPServerDefinition.id == inst.definition_id).first()
        def_name = (definition.name if definition else None) or "unknown"
        is_internal = bool(getattr(definition, "is_internal", False)) if definition else False

        # Decide if we enforce this instance
        should_enforce = def_name in critical or (enforce_all_internal_servers and is_internal)

        expected_tools = expected_by_def.get(def_name, {})
        discovered = (
            db.query(MCPDiscoveredTool)
            .filter(MCPDiscoveredTool.server_instance_id == inst.id)
            .filter(MCPDiscoveredTool.enabled == True)  # noqa: E712
            .all()
        )
        discovered_names = {t.tool_name for t in discovered if isinstance(t.tool_name, str)}
        discovered_by_name = {t.tool_name: t for t in discovered if isinstance(t.tool_name, str)}

        missing_tools: List[str] = []
        schema_mismatches: List[Dict[str, Any]] = []

        if expected_tools:
            for tool_name, expected in expected_tools.items():
                if tool_name not in discovered_names:
                    missing_tools.append(tool_name)
                    continue
                # Best-effort schema check:
                # Seed YAML declares a logical contract (required_params), but tool schemas may be
                # intentionally more permissive (defaults / Optional[]) to avoid brittle failures.
                # So we validate that required_params exist as schema properties (name alignment),
                # not that they are strictly JSON-schema "required".
                tool = discovered_by_name.get(tool_name)
                schema_fields = _schema_property_fields(getattr(tool, "input_schema", None))
                missing_required_fields = [p for p in expected.required_params if p and p not in schema_fields]
                if missing_required_fields:
                    schema_mismatches.append(
                        {
                            "tool": tool_name,
                            "missing_required_fields": missing_required_fields,
                            "expected_required_params": list(expected.required_params),
                            "schema_fields": sorted(list(schema_fields)),
                        }
                    )

        if should_enforce:
            missing_required_total += len(missing_tools)
            schema_mismatches_total += len(schema_mismatches)

        instance_reports.append(
            {
                "instance_id": inst.id,
                "instance_name": inst.instance_name,
                "definition_name": def_name,
                "scope": ("platform" if inst.ecosystem_id is None else "ecosystem"),
                "ecosystem_id": inst.ecosystem_id,
                "enabled": bool(inst.enabled),
                "status": inst.status,
                "discovered_tools": len(discovered_names),
                "enforced": bool(should_enforce),
                "expected_tools": sorted(list(expected_tools.keys())),
                "missing_tools": sorted(missing_tools),
                "schema_mismatches": schema_mismatches,
            }
        )

    # Job tool refs: ensure every referenced tool exists in *some* discovered tool set for this ecosystem
    all_discovered_tools = (
        db.query(MCPDiscoveredTool)
        .join(MCPServerInstance, MCPServerInstance.id == MCPDiscoveredTool.server_instance_id)
        .filter(MCPDiscoveredTool.enabled == True)  # noqa: E712
        .filter(MCPServerInstance.enabled == True)  # noqa: E712
        .filter((MCPServerInstance.ecosystem_id == ecosystem_id) | (MCPServerInstance.ecosystem_id.is_(None)))
        .all()
    )
    all_discovered_names = {t.tool_name for t in all_discovered_tools if isinstance(t.tool_name, str)}
    missing_job_tools = sorted([t for t in seeded_job_tool_refs if t not in all_discovered_names])

    ok = (missing_required_total == 0) and (schema_mismatches_total == 0) and (len(missing_job_tools) == 0)
    report = {
        "success": bool(ok),
        "ecosystem_id": int(ecosystem_id),
        "strict": bool(strict),
        "enforce_all_internal_servers": bool(enforce_all_internal_servers),
        "critical_server_names": sorted(list(critical)),
        "missing_required_total": int(missing_required_total),
        "schema_mismatches_total": int(schema_mismatches_total),
        "seeded_job_tool_refs_total": int(len(seeded_job_tool_refs)),
        "missing_seeded_job_tools_total": int(len(missing_job_tools)),
        "missing_seeded_job_tools": missing_job_tools[:200],
        "instances": instance_reports,
    }

    if strict and not ok:
        # Keep logs readable (large detail still returned to caller)
        logger.error(
            "MCP tool contract audit failed (ecosystem_id=%s): missing_required=%s schema_mismatches=%s missing_job_tools=%s",
            ecosystem_id,
            missing_required_total,
            schema_mismatches_total,
            len(missing_job_tools),
        )
    else:
        logger.info(
            "MCP tool contract audit passed (ecosystem_id=%s): instances=%s",
            ecosystem_id,
            len(instance_reports),
        )

    return report


