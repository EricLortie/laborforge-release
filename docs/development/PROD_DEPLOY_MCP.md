# Production Deploy — MCP Fleet Requirements

## Full-stack deploy only

On production VMs, **never** run a partial compose up such as:

```bash
# WRONG on prod — stops MCP containers without bringing them back
docker compose -f docker/docker-compose.yml up -d api worker worker-low celery-beat
```

Use one of:

- `lf tools run gcp_vm_deploy` (canonical — full `compose up -d --remove-orphans`)
- `lf tools run cloud_deploy`
- [`scripts/debug/prod_stack_recovery.sh`](../debug/prod_stack_recovery.sh) for recovery

`lf sync` rebuilds changed core services and calls `RecoverMCPServers()` for MCP; raw SSH partial `up` does **not**.

## Post-deploy verification

After deploy, the CLI runs [`scripts/deploy/verify_mcp_fleet.py`](../deploy/verify_mcp_fleet.py) inside the API container (90s grace for discovery).

Manual check:

```bash
docker compose -f docker/docker-compose.yml exec -T api python scripts/deploy/verify_mcp_fleet.py
docker compose -f docker/docker-compose.yml exec -T api python scripts/debug/mcp_fleet_audit.py
bash scripts/debug/prod_stack_eyeball.sh
```

See [`scripts/debug/README.md`](../debug/README.md) for the full prod operator toolkit.

Deploy gate fails when:

- Zero discovered tools with ≥5 enabled MCP instances
- MCP fleet unhealthy rate ≥ 50%

## Suppress fleet evaluation during intentional rollouts

Set on workers/API during controlled maintenance:

```bash
MCP_FLEET_EVAL_SUPPRESSED=1
```

Also suppressed automatically during seeding gate / warmup ([`modules/seeding_gate.py`](../../modules/seeding_gate.py)).

## Platform degradation

When MCP tools are broadly absent, platform thresholds (`mcp_fleet_unhealthy_rate`, `mcp_tools_absent`) trip **platform degraded** and block `mcp_tool_calls`. See [`docs/features/MCP_FLEET_DEGRADATION_AUDIT.md`](../../docs/features/MCP_FLEET_DEGRADATION_AUDIT.md).
