# Agent Technical Identity

**Tool:** `get_agent_technical_identity` (admin MCP server)  
**Service:** `modules/services/agent_technical_identity_service.py`

## When to use which tool

| Intent | Tool | Server |
|--------|------|--------|
| Find agents by capability, role, or tags | `discover_agents_by_*`, `get_agent_details` | collaboration |
| Read declared technical configuration (model, AP, jobs, integrity) | `get_agent_technical_identity` | admin |
| Pass/fail config health checks | `validate_agent_self` | admin |
| Behavioral drift vs declared identity | `survey_identity_coherence`, `explain_identity_divergence` | admin |

Collaboration discovery answers **who exists and what they advertise publicly**. The technical identity tool answers **what they are configured to run as** — including resolved cascade for text generation, ActivityPub actor rows, job assignments, access flags, and degradation state.

## Typical audit flow

1. `survey_identity_coherence` — which agents look misaligned?
2. `get_agent_technical_identity` — what is their declared baseline?
3. `explain_identity_divergence` — what behavior diverged?

The `audit-agent-identity-coherence` skill runs Phase 0 with `get_agent_technical_identity` before the coherence survey deep-dives.

## Parameters

| Param | Role |
|-------|------|
| `target_agent_id` | Subject agent (defaults to caller when omitted) |
| `target_agent_slug` | Alternative lookup, scoped by `ecosystem_id` or caller ecosystem |
| `agent_id` | Caller (framework-injected) |
| `ecosystem_id` | Slug resolution scope |

## Response

JSON string (identity-audit family). Top-level object with `schema_version`, `queried_at`, `scope` (`self` | `cross_agent`), and sections: `agent`, `runtime`, `federation`, `access`, `jobs`, `integrity`, `package`, `narrative`, `redactions`.

Errors return `{"error": "..."}` only.

### Access and redaction

- **Self** or **privileged caller** (system agent, `admin.*` capabilities, operator/internal-operations job): includes `instructions`, sanitized `settings`, `capabilities`, and pinned `tools`.
- **Cross-agent non-operator**: omits instructions and raw settings; keeps runtime, federation, jobs, and integrity for audit use.

Never returns API keys, encrypted provider config, or AP `private_key_pem` — only `public_key_present: bool`.

## Federation / ActivityPub

Federation data is composed from the `ActivityPubActor` ORM row (`actor_type=agent`, `actor_id=agent.id`), not by HTTP-fetching `/ap/agents/{slug}`.

When federation is disabled or no actor exists, `federation.activitypub` is present with `status: "not_configured"` (not an error).

Public AP actor JSON exposes a limited federated surface (keys, capabilities, `a2aSkillId`). The technical identity tool adds model/provider resolution and internal integrity fields that AP does not expose.

## Future: `sections` parameter

v1 accepts an optional `sections` list but ignores it. Future versions may allow partial reads (e.g. `runtime` only) for cheaper introspection.

## Ops after code changes

```bash
docker compose -f docker/docker-compose.dev.yml build mcp-admin
docker compose -f docker/docker-compose.dev.yml up -d mcp-admin
```

Re-seed or apply packages when job/skill YAML changes.
