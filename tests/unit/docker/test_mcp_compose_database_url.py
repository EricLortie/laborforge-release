"""Ensure Python MCP services declare DATABASE_URL in compose files."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
PROD_COMPOSE = REPO_ROOT / "docker" / "docker-compose.yml"
DEV_COMPOSE = REPO_ROOT / "docker" / "docker-compose.dev.yml"

# Node gateway / non-Python MCP image — no app DB session.
EXEMPT_SERVICES = frozenset({"mcp-runtime"})


def _load_compose(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _python_mcp_services(compose: dict) -> list[str]:
    services = compose.get("services") or {}
    names: list[str] = []
    for name, cfg in services.items():
        if not name.startswith("mcp-"):
            continue
        if name in EXEMPT_SERVICES:
            continue
        build = cfg.get("build") or {}
        dockerfile = build.get("dockerfile") if isinstance(build, dict) else None
        if dockerfile == "docker/Dockerfile.mcp":
            names.append(name)
    return sorted(names)


@pytest.mark.unit
def test_prod_mcp_python_services_declare_database_url() -> None:
    compose = _load_compose(PROD_COMPOSE)
    missing: list[str] = []
    for service_name in _python_mcp_services(compose):
        env = (compose.get("services") or {}).get(service_name, {}).get("environment") or {}
        if not isinstance(env, dict) or not env.get("DATABASE_URL"):
            missing.append(service_name)
    assert not missing, f"prod MCP services missing DATABASE_URL: {missing}"


@pytest.mark.unit
def test_dev_mcp_anchor_declares_database_url() -> None:
    """Dev MCP services inherit DATABASE_URL from the x-mcp-env anchor."""
    compose = _load_compose(DEV_COMPOSE)
    anchor = compose.get("x-mcp-env") or {}
    assert anchor.get("DATABASE_URL"), "x-mcp-env anchor must declare DATABASE_URL"
    assert anchor.get("ADMIN_DATABASE_URL"), "x-mcp-env anchor must declare ADMIN_DATABASE_URL"

    # Spot-check a service that relies on the anchor (no per-service override).
    admin_env = (compose.get("services") or {}).get("mcp-admin", {}).get("environment") or {}
    assert admin_env.get("<<") or admin_env.get("DATABASE_URL"), (
        "mcp-admin should inherit DATABASE_URL via <<: *mcp-env"
    )
