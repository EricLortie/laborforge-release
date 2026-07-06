"""Seed FederationConfig from federation_settings.yaml.

Ensures the federation master switch and inbound/outbound policies exist in the
database after every reset — not only when FederationTrustService lazily creates
a row on first API access.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

logger = logging.getLogger(__name__)

_DEFAULT_FEDERATION_SETTINGS_YAML = (
    Path(__file__).resolve().parents[2]
    / "imports"
    / "packages"
    / "platform"
    / "system"
    / "federation_settings.yaml"
)


def load_federation_settings_yaml(
    yaml_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Load federation_settings.yaml; returns {} when missing or unreadable."""
    path = yaml_path or _DEFAULT_FEDERATION_SETTINGS_YAML
    if not path.exists():
        logger.warning("[FED_SEED] federation settings YAML not found: %s", path)
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("[FED_SEED] failed to load federation settings YAML: %s", exc)
        return {}


def federation_config_fields_from_yaml(
    settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Map YAML sections to FederationConfig column values."""
    settings = settings if settings is not None else load_federation_settings_yaml()
    master = settings.get("master") or {}

    fields: Dict[str, Any] = {
        "is_active": True,
        "federation_enabled": master.get("enabled", True),
        "kill_switch_reason": master.get("kill_switch_reason"),
        "inbound_settings": settings.get("inbound") or {"enabled": True, "a2a": {"enabled": True}},
        "outbound_settings": settings.get("outbound") or {
            "enabled": True,
            "invocation": {"enabled": True},
        },
        "trust_settings": settings.get("trust") or {
            "default_trust_level": "unknown",
            "demotion": {"enabled": True, "consecutive_failures_threshold": 5},
            "auto_block": {"enabled": True, "abuse_reports_threshold": 3},
        },
        "abuse_settings": settings.get("abuse") or {"enabled": True},
        "circuit_breaker_settings": settings.get("circuit_breaker") or {"enabled": True},
        "monitoring_settings": settings.get("monitoring") or {"enabled": True},
        "seed_server_settings": settings.get("seed_servers") or {"enabled": True},
        "maintenance_mode": bool((settings.get("maintenance") or {}).get("enabled", False)),
        "maintenance_message": (settings.get("maintenance") or {}).get("message"),
    }
    return fields


def seed_federation_settings(db, *, yaml_path: Optional[Path] = None) -> Dict[str, Any]:
    """Upsert the active FederationConfig row from YAML. Idempotent."""
    from modules.models import FederationConfig

    settings = load_federation_settings_yaml(yaml_path)
    fields = federation_config_fields_from_yaml(settings)

    existing = (
        db.query(FederationConfig)
        .filter(FederationConfig.is_active == True)  # noqa: E712
        .first()
    )

    if existing:
        for key, value in fields.items():
            if hasattr(existing, key):
                setattr(existing, key, value)
        db.commit()
        db.refresh(existing)
        logger.info("[FED_SEED] updated FederationConfig id=%s", existing.id)
        return {"action": "updated", "config_id": existing.id, "federation_enabled": existing.federation_enabled}

    from modules.models import FederationConfig as FC

    config = FC(**fields)
    db.add(config)
    db.commit()
    db.refresh(config)
    logger.info("[FED_SEED] created FederationConfig id=%s", config.id)
    return {"action": "created", "config_id": config.id, "federation_enabled": config.federation_enabled}


def ensure_federation_mcp_instance(db) -> Dict[str, Any]:
    """Ensure a platform Federation MCP instance row exists when the profile includes it."""
    from modules.mcp_environment_profiles import get_servers_for_environment
    from modules.models import MCPServerDefinition, MCPServerInstance

    active = get_servers_for_environment()
    if "federation" not in active:
        return {"action": "skipped", "reason": "federation not in active MCP profile"}

    if os.getenv("SKIP_FEDERATION", "").strip().lower() in ("1", "true", "yes", "on"):
        return {"action": "skipped", "reason": "SKIP_FEDERATION set"}

    definition = db.query(MCPServerDefinition).filter(MCPServerDefinition.name == "federation").first()
    if not definition:
        return {"action": "skipped", "reason": "federation MCP definition missing"}

    existing = (
        db.query(MCPServerInstance)
        .filter(
            MCPServerInstance.definition_id == definition.id,
            MCPServerInstance.ecosystem_id.is_(None),
        )
        .first()
    )
    if existing:
        if not existing.enabled or existing.status not in ("active", "external"):
            existing.enabled = True
            existing.status = "active"
            db.commit()
        return {"action": "exists", "instance_id": existing.id}

    metadata = definition.capability_metadata if isinstance(definition.capability_metadata, dict) else {}
    mcp_conn = metadata.get("mcp_connection") if isinstance(metadata.get("mcp_connection"), dict) else {}
    server_url = (mcp_conn.get("url") or "http://mcp-federation:8080/mcp").rstrip("/")
    container_slug = definition.name.replace("_", "-")

    instance = MCPServerInstance(
        definition_id=definition.id,
        ecosystem_id=None,
        instance_name=f"{definition.display_name} (Platform)",
        container_name=f"laborforge-dev-mcp-{container_slug}-1",
        status="active",
        connection_config={
            "url": server_url,
            "transport": mcp_conn.get("transport") or "sse",
        },
        region=None,
        enabled=True,
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)
    logger.info("[FED_SEED] created federation MCP instance id=%s", instance.id)
    return {"action": "created", "instance_id": instance.id}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from modules.database import SessionLocal

    _db = SessionLocal()
    try:
        print(seed_federation_settings(_db))
    finally:
        _db.close()
