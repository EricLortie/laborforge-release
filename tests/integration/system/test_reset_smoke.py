"""Post-seed stack smoke — requires the live seeded database.

These checks validate the *running* dev stack after reset/seed, not an
isolated pytest schema. Default ``pytest`` uses schema isolation and will
skip these tests unless ``PYTEST_DB_MODE=shared``.

Recommended entry point::

    lf tools run smoke --args '{"suite":"core"}'

Direct::

    docker exec -e PYTEST_DB_MODE=shared laborforge-dev-api-1 \\
        pytest tests/integration/system/test_reset_smoke.py -v
"""

from __future__ import annotations

import time

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.requires_seeded_db,
]


def _wait_for(predicate, timeout_s: int = 20, interval_s: float = 0.5) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval_s)
    return False


def test_database_seeded():
    from modules.database import SessionLocal
    from modules.models import Agent, Ecosystem

    db = SessionLocal()
    try:
        eco_count = db.query(Ecosystem).count()
        agent_count = db.query(Agent).count()
        assert eco_count > 0, "Expected at least one ecosystem after seed"
        assert agent_count > 0, "Expected at least one agent after seed"
    finally:
        db.close()


def test_api_health_endpoint():
    import json
    import urllib.request

    def _healthy() -> bool:
        try:
            resp = urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=5)
            data = json.loads(resp.read().decode("utf-8"))
            return str(data.get("status", "")).lower() == "healthy"
        except Exception:
            return False

    assert _wait_for(_healthy, timeout_s=20), "API /health did not become healthy"


def test_redis_ping():
    import os

    import redis  # type: ignore

    host = os.environ.get("REDIS_HOST") or "redis"
    port = int(os.environ.get("REDIS_PORT") or "6379")
    client = redis.Redis(host=host, port=port, socket_connect_timeout=2, socket_timeout=2)
    assert client.ping() is True


def test_mcp_tools_discovered():
    from modules.database import SessionLocal
    from modules.models import MCPDiscoveredTool, MCPServerInstance

    def _has_tools() -> bool:
        db = SessionLocal()
        try:
            instances = db.query(MCPServerInstance).count()
            tools = db.query(MCPDiscoveredTool).count()
            return instances > 0 and tools > 0
        finally:
            db.close()

    assert _wait_for(_has_tools, timeout_s=30), "MCP tools were not discovered after seed"
