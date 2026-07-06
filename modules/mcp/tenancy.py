"""
MCP tenancy and runtime selection helpers.

These helpers separate:
- deployment/runtime shape (shared runtime vs tenant/user runtime)
- tenant activation (credentials, OAuth, entitlement)
- runtime health and tool discovery scope

The goal is to keep most MCP domains on a shared runtime while allowing
tenant-specific activation and preserving true per-tenant runtimes where needed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import MCPServerDefinition, MCPServerInstance, MCPServerOAuthConnection

TENANCY_SHARED_STATELESS = "shared_stateless"
TENANCY_SHARED_WITH_TENANT_CREDENTIALS = "shared_with_tenant_credentials"
TENANCY_TENANT_RUNTIME_REQUIRED = "tenant_runtime_required"
TENANCY_LOCAL_OR_USER_SCOPED = "local_or_user_scoped"

SHARED_RUNTIME_CLASSIFICATIONS = {
    TENANCY_SHARED_STATELESS,
    TENANCY_SHARED_WITH_TENANT_CREDENTIALS,
}


def _default_gateway_url() -> str:
    candidate = (os.getenv("MCP_RUNTIME_GATEWAY_URL", "http://mcp-runtime:8090") or "").strip()
    return candidate or "http://mcp-runtime:8090"


@dataclass(frozen=True)
class MCPTenancyProfile:
    classification: str
    activation_mode: str
    health_scope: str
    tool_catalog_scope: str
    shared_runtime: bool
    uses_tenant_credentials: bool
    preserve_instance_rows: bool


def _normalize_required_secrets(required_secrets: Any) -> List[Any]:
    if isinstance(required_secrets, list):
        return required_secrets
    return []


def _normalize_capability_metadata(capability_metadata: Any) -> Dict[str, Any]:
    if isinstance(capability_metadata, dict):
        return dict(capability_metadata)
    return {}


def _infer_classification(
    *,
    scope: str,
    auth_type: str,
    required_secrets: List[Any],
    capability_metadata: Dict[str, Any],
) -> str:
    tenancy = capability_metadata.get("tenancy") if isinstance(capability_metadata.get("tenancy"), dict) else {}
    explicit = (tenancy.get("classification") or "").strip().lower()
    if explicit:
        return explicit

    scope = (scope or "").strip().lower()
    auth_type = (auth_type or "").strip().lower()
    capabilities = capability_metadata.get("capabilities", {})
    mcp_connection = capability_metadata.get("mcp_connection", {})
    if not isinstance(capabilities, dict):
        capabilities = {}
    if not isinstance(mcp_connection, dict):
        mcp_connection = {}

    if scope == "user":
        return TENANCY_LOCAL_OR_USER_SCOPED

    if capability_metadata.get("requires_vm"):
        return TENANCY_TENANT_RUNTIME_REQUIRED

    if bool(capabilities.get("multi_tenant")):
        if auth_type == "oauth" or required_secrets:
            return TENANCY_SHARED_WITH_TENANT_CREDENTIALS
        return TENANCY_SHARED_STATELESS

    if scope == "ecosystem":
        shared_runtime_endpoint = bool(
            mcp_connection.get("command")
            or mcp_connection.get("gateway_url")
            or (
                isinstance(mcp_connection.get("url"), str)
                and (
                    "host.docker.internal" in mcp_connection["url"]
                    or "localhost" in mcp_connection["url"]
                    or "mcp-" in mcp_connection["url"]
                )
            )
        )
        if shared_runtime_endpoint and not capability_metadata.get("allowed_ecosystems"):
            if auth_type == "oauth" or required_secrets:
                return TENANCY_SHARED_WITH_TENANT_CREDENTIALS
            return TENANCY_SHARED_STATELESS
        return TENANCY_TENANT_RUNTIME_REQUIRED

    if auth_type == "oauth":
        return TENANCY_SHARED_WITH_TENANT_CREDENTIALS

    if required_secrets:
        return TENANCY_SHARED_WITH_TENANT_CREDENTIALS

    return TENANCY_SHARED_STATELESS


def build_tenancy_metadata_from_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """
    Enrich raw MCP package config with normalized tenancy metadata.
    """
    capability_metadata = _normalize_capability_metadata(config.get("capability_metadata"))
    capability_metadata["seed_enabled"] = bool(config.get("enabled", True))
    required_secrets = _normalize_required_secrets(config.get("required_secrets"))
    classification = _infer_classification(
        scope=config.get("scope", "ecosystem"),
        auth_type=config.get("auth_type", "static"),
        required_secrets=required_secrets,
        capability_metadata=capability_metadata,
    )
    shared_runtime = classification in SHARED_RUNTIME_CLASSIFICATIONS

    capability_metadata["tenancy"] = {
        "classification": classification,
        "activation_mode": "request" if shared_runtime else ("user" if classification == TENANCY_LOCAL_OR_USER_SCOPED else "instance"),
        "health_scope": "runtime" if shared_runtime else "instance",
        "tool_catalog_scope": "definition" if shared_runtime else "instance",
        "shared_runtime": shared_runtime,
        "uses_tenant_credentials": bool(required_secrets) or (config.get("auth_type") == "oauth"),
        "preserve_instance_rows": classification not in SHARED_RUNTIME_CLASSIFICATIONS,
    }
    return capability_metadata


def get_tenancy_profile(definition: MCPServerDefinition) -> MCPTenancyProfile:
    capability_metadata = _normalize_capability_metadata(getattr(definition, "capability_metadata", None))
    required_secrets = _normalize_required_secrets(getattr(definition, "required_secrets", None))
    classification = _infer_classification(
        scope=getattr(definition, "scope", "ecosystem"),
        auth_type=getattr(definition, "auth_type", "static"),
        required_secrets=required_secrets,
        capability_metadata=capability_metadata,
    )
    tenancy = capability_metadata.get("tenancy") if isinstance(capability_metadata.get("tenancy"), dict) else {}
    shared_runtime = classification in SHARED_RUNTIME_CLASSIFICATIONS
    return MCPTenancyProfile(
        classification=classification,
        activation_mode=tenancy.get("activation_mode") or ("request" if shared_runtime else ("user" if classification == TENANCY_LOCAL_OR_USER_SCOPED else "instance")),
        health_scope=tenancy.get("health_scope") or ("runtime" if shared_runtime else "instance"),
        tool_catalog_scope=tenancy.get("tool_catalog_scope") or ("definition" if shared_runtime else "instance"),
        shared_runtime=bool(tenancy.get("shared_runtime", shared_runtime)),
        uses_tenant_credentials=bool(tenancy.get("uses_tenant_credentials", bool(required_secrets) or getattr(definition, "auth_type", "static") == "oauth")),
        preserve_instance_rows=bool(tenancy.get("preserve_instance_rows", classification not in SHARED_RUNTIME_CLASSIFICATIONS)),
    )


def uses_shared_runtime(definition: MCPServerDefinition) -> bool:
    return get_tenancy_profile(definition).shared_runtime


def uses_definition_scoped_tool_catalog(definition: MCPServerDefinition) -> bool:
    return get_tenancy_profile(definition).tool_catalog_scope == "definition"


def requires_tenant_runtime(definition: MCPServerDefinition) -> bool:
    return get_tenancy_profile(definition).classification == TENANCY_TENANT_RUNTIME_REQUIRED


def get_connection_config_from_definition(definition: MCPServerDefinition) -> Dict[str, Any]:
    capability_metadata = _normalize_capability_metadata(getattr(definition, "capability_metadata", None))
    mcp_connection = capability_metadata.get("mcp_connection", {})
    if not isinstance(mcp_connection, dict):
        mcp_connection = {}
    config = {
        "transport": mcp_connection.get("transport", getattr(definition, "transport_type", "sse") or "sse"),
        "timeout": mcp_connection.get("timeout", 30),
    }
    if "url" in mcp_connection:
        config["url"] = mcp_connection["url"]
    elif config["transport"] in {"sse", "http", "websocket"}:
        config["url"] = f"http://mcp-{definition.name}:8080/mcp/"

    if "gateway_url" in mcp_connection:
        config["gateway_url"] = mcp_connection["gateway_url"]
    if "command" in mcp_connection:
        config["command"] = mcp_connection["command"]
    if "args" in mcp_connection:
        config["args"] = mcp_connection["args"]
    if "env" in mcp_connection:
        config["env"] = mcp_connection["env"]
    if config.get("transport") == "stdio":
        # The definition declares ``stdio`` because that's the wire
        # protocol the underlying MCP server speaks (npx-spawned
        # JSON-RPC over pipes). But LaborForge never spawns those
        # subprocesses locally inside Python containers — they're
        # dispatched through the mcp-runtime gateway over HTTP.
        # The instance's ``transport`` is therefore ``gateway`` (the
        # platform-side routing decision), while ``server_name`` +
        # ``command`` + ``args`` carry the originally-declared stdio
        # spec for the gateway to spawn on its end.
        config.setdefault("gateway_url", _default_gateway_url())
        config.setdefault("server_name", definition.name)
        config["transport"] = "gateway"
    return config


def get_effective_connection_config(
    definition: Optional[MCPServerDefinition] = None,
    runtime_instance: Optional[MCPServerInstance] = None,
) -> Dict[str, Any]:
    config: Dict[str, Any] = {}
    if definition is not None:
        config.update(get_connection_config_from_definition(definition))
    instance_config = getattr(runtime_instance, "connection_config", None)
    if isinstance(instance_config, dict):
        config.update(instance_config)
    return config


def get_runtime_probe_url(
    definition: Optional[MCPServerDefinition] = None,
    runtime_instance: Optional[MCPServerInstance] = None,
) -> Optional[str]:
    config = get_effective_connection_config(
        definition=definition,
        runtime_instance=runtime_instance,
    )

    for key in ("url", "gateway_url"):
        candidate = config.get(key)
        if not isinstance(candidate, str):
            continue
        candidate = candidate.strip()
        if not candidate:
            continue
        parsed = urlparse(candidate)
        if parsed.scheme and parsed.netloc:
            return candidate
    return None


def _shared_runtime_rank(instance: MCPServerInstance, ecosystem_id: Optional[int]) -> tuple[int, str, int]:
    if instance.ecosystem_id is None:
        primary_rank = 0
    elif ecosystem_id is not None and instance.ecosystem_id == ADMIN_ECOSYSTEM_ID:
        primary_rank = 1
    elif ecosystem_id is not None and instance.ecosystem_id == ecosystem_id:
        primary_rank = 2
    elif instance.ecosystem_id == ADMIN_ECOSYSTEM_ID:
        primary_rank = 3
    else:
        primary_rank = 4
    return (primary_rank, instance.instance_name or "", int(instance.id or 0))


def select_preferred_runtime_instance(
    definition: MCPServerDefinition,
    instances: Iterable[MCPServerInstance],
    ecosystem_id: Optional[int] = None,
) -> Optional[MCPServerInstance]:
    candidates = list(instances)
    if not candidates:
        return None

    if uses_shared_runtime(definition):
        candidates.sort(key=lambda instance: _shared_runtime_rank(instance, ecosystem_id))
        return candidates[0]

    def tenant_rank(instance: MCPServerInstance) -> tuple[int, str, int]:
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
        return (primary_rank, instance.instance_name or "", int(instance.id or 0))

    candidates.sort(key=tenant_rank)
    return candidates[0]


def select_effective_runtime_instances(
    instances: Iterable[MCPServerInstance],
    ecosystem_id: Optional[int] = None,
) -> List[MCPServerInstance]:
    grouped: Dict[int, List[MCPServerInstance]] = {}
    passthrough: List[MCPServerInstance] = []

    for instance in instances:
        if getattr(instance, "definition", None) is None or instance.definition_id is None:
            passthrough.append(instance)
            continue
        grouped.setdefault(int(instance.definition_id), []).append(instance)

    selected: List[MCPServerInstance] = []
    for definition_id in sorted(grouped):
        group = grouped[definition_id]
        definition = group[0].definition
        preferred = select_preferred_runtime_instance(definition, group, ecosystem_id=ecosystem_id)
        if preferred is None:
            continue
        if uses_shared_runtime(definition):
            selected.append(preferred)
        else:
            selected.extend(sorted(group, key=lambda instance: (instance.instance_name or "", int(instance.id or 0))))

    return selected + passthrough


def resolve_runtime_instance_for_definition(
    db: Session,
    definition: MCPServerDefinition,
    ecosystem_id: Optional[int] = None,
    require_enabled: bool = True,
) -> Optional[MCPServerInstance]:
    query = db.query(MCPServerInstance).filter(
        MCPServerInstance.definition_id == definition.id
    )
    if require_enabled:
        query = query.filter(MCPServerInstance.enabled == True)  # noqa: E712

    instances = query.all()
    return select_preferred_runtime_instance(definition, instances, ecosystem_id=ecosystem_id)


def is_tenant_ready_for_definition(
    db: Session,
    definition: MCPServerDefinition,
    ecosystem_id: Optional[int],
    runtime_instance: Optional[MCPServerInstance] = None,
) -> bool:
    profile = get_tenancy_profile(definition)
    if not profile.uses_tenant_credentials:
        return True

    if (definition.auth_type or "").strip().lower() == "oauth":
        if runtime_instance is None:
            runtime_instance = resolve_runtime_instance_for_definition(
                db,
                definition,
                ecosystem_id=ecosystem_id,
                require_enabled=False,
            )
        if runtime_instance and runtime_instance.oauth_status in {"authenticated", "not_required"}:
            return True
        if runtime_instance:
            oauth_connection = db.query(MCPServerOAuthConnection).filter(
                MCPServerOAuthConnection.mcp_instance_id == runtime_instance.id,
                MCPServerOAuthConnection.enabled == True,  # noqa: E712
            ).first()
            if oauth_connection:
                return True

    from modules.mcp.tool_discovery import is_server_configured

    # If we haven't resolved an instance yet (non-oauth path), do it now so
    # the filter can consult instance.secrets for externally-seeded shared
    # secrets (e.g. shared-secret JWT minter keys). One extra query but only
    # at filter-check time, and only for tenants with tenant credentials.
    if runtime_instance is None:
        runtime_instance = resolve_runtime_instance_for_definition(
            db,
            definition,
            ecosystem_id=ecosystem_id,
            require_enabled=False,
        )
    return is_server_configured(definition, ecosystem_id, db, instance=runtime_instance)
