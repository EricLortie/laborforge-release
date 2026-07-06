#!/usr/bin/env python3
"""
Post-deploy MCP fleet verification gate.

Exit 0 when the MCP fleet passes deploy checks; non-zero otherwise.
Intended to run inside the API container after compose up:

    docker compose exec -T api python scripts/deploy/verify_mcp_fleet.py
"""
from __future__ import annotations

import json
import sys
import time

from modules.database import SessionLocal
from modules.services.mcp_fleet_health import collect_mcp_fleet_health

# Allow MCP discovery / health checks to settle after compose up.
DEFAULT_GRACE_SECONDS = 90


def main() -> int:
    grace = DEFAULT_GRACE_SECONDS
    if len(sys.argv) > 1:
        try:
            grace = max(0, int(sys.argv[1]))
        except ValueError:
            pass

    if grace > 0:
        time.sleep(grace)

    db = SessionLocal()
    try:
        fleet = collect_mcp_fleet_health(db)
        payload = {
            "enabled_instances": fleet.enabled_instances,
            "healthy_instances": fleet.healthy_instances,
            "unhealthy_instances": fleet.unhealthy_instances,
            "unhealthy_rate": fleet.unhealthy_rate,
            "tools_discovered": fleet.tools_discovered,
            "mcp_tools_absent": fleet.mcp_tools_absent,
            "evaluation_suppressed": fleet.evaluation_suppressed,
            "suppression_reason": fleet.suppression_reason,
            "passes_deploy_gate": fleet.passes_deploy_gate,
            "failure_reason": fleet.deploy_gate_failure_reason(),
        }
        print(json.dumps(payload))
        return 0 if fleet.passes_deploy_gate else 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
