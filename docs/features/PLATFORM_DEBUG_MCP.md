# Platform Debug MCP

The `platform-debug` MCP server is the secure debugging surface for platform agents and trusted local coding agents. It wraps existing diagnostics, logging, integrity, test, and recovery services with bounded inputs, redacted outputs, and explicit quality metadata.

## Seed And Runtime Path

The server is defined by the MCP package at `imports/packages/mcp_servers/platform-debug/` and implemented in `modules/mcp_servers/platform_debug/`.

Seed flow:

1. `modules.yaml_seeder.YAMLSeeder` calls `seed_mcp_definitions()`.
2. `seed_mcp_definitions()` loads `imports/packages/mcp_servers/platform-debug/manifest.json` and `server.yaml`.
3. `seed_mcp_instances(..., cleanup=True)` keeps the instance because `platform-debug` is in `CORE_SERVERS`.
4. Tool discovery populates `MCPDiscoveredTool`.
5. Platform agents with matching tool names receive the intended MCP tool access.

Runtime flow:

1. Docker starts `mcp-platform-debug` with `MCP_SERVER=platform-debug`.
2. `modules.mcp_servers._framework.mcp_entrypoint.get_server_class()` resolves `PlatformDebugServer`.
3. Internal agents call through `MCPToolWrapper` and `AgentMCPPermission`.
4. Local external coding agents call through `/api/external/tools/*` and `ExternalToolGateway`.

## Tools

- `platform_debug_snapshot`: one-call health, integrity, MCP, and degradation snapshot.
- `platform_debug_triage`: prioritized recent errors, failed tools, and next diagnostic steps.
- `platform_logs_query`: bounded, redacted structured log query.
- `platform_trace_lookup`: trace-focused log lookup.
- `platform_integrity_latest`: latest integrity report summary.
- `platform_integrity_run`: bounded integrity run with required reason.
- `platform_agent_diagnose`: focused agent provider, degradation, and MCP permission view.
- `platform_mcp_audit`: MCP definitions, instances, discovered tools, and external grants.
- `platform_test_status`: test suite and recent execution status.
- `platform_test_run`: constrained no-LLM smoke execution, dry-run by default.
- `platform_recovery_plan`: read-only recovery recommendations.
- `platform_recovery_execute`: guarded degradation recovery only after explicit confirmation and allowlist grant.

## External Coding Agent Smoke Path

Use the existing local agent token and external tool gateway:

```bash
TOKEN=$(python -c "import json; print(json.load(open('config/local_agent_access.json'))['access_token'])")
curl -s -H "Authorization: Bearer $TOKEN" http://localhost:17000/api/external/tools/available
curl -s -X POST http://localhost:17000/api/external/tools/execute \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"tool":"platform_debug_snapshot","params":{"include_public_status":false},"context":{"reason":"platform-debug smoke"}}'
```

Expected default safety behavior: `platform_recovery_execute` is denied for local coding agents unless an operator explicitly removes the default denylist policy and grants the tool.

## Review Standard

Before broadening access to any new debug tool, review:

- Security: tenant scoping, header-only context, redaction, recovery confirmation, and allowlist behavior.
- Performance: bounded time ranges, limits, and no heavy subprocess work in default paths.
- Accuracy: named evidence sources, timestamps, confidence, and missing-data transparency.
- Signal quality: concise findings, likely subsystem, correlation IDs, and useful next tools.
