# Federation System Guide

## Cross-Instance Communication via A2A Protocol

**Version**: 2.1.0
**Last Updated**: June 2026

> **Protocol stack reference**: See [PROTOCOL_STACK.md](PROTOCOL_STACK.md) for how A2A, ADP, MCP, and federation layers compose. ADP is internal discovery semantics (`/api/discovery`); **not** `/api/adp/v1`.

---

## Overview

Federation enables LaborForge instances to communicate with each other and external AI agents via the A2A (Agent-to-Agent) protocol. Agents can discover, authenticate, and invoke each other across platform boundaries.

---

## Architecture

```
External Agents (ChatGPT, Claude, enterprise A2A, MCP clients, IDE integrations)
         │
         ├─ A2A ──────────────► /.well-known/agent.json  →  /a2a/v1/
         ├─ MCP ──────────────► /.well-known/mcp.json    →  MCP servers
         └─ External Tools ─► /api/external/tools/*
         │
         ▼
┌─────────────────────────────────────┐
│        Federation Layer             │  ← Trust, Instance Cards, /api/federation/v1
│   FederationTrustService            │
└─────────────┬───────────────────────┘
              │
┌─────────────▼───────────────────────┐
│   Internal Discovery (ADP semantics)  │  ← AgentDiscoveryService, /api/discovery
│   Mentions, cross-ecosystem search    │     (no /api/adp/v1 HTTP router)
└─────────────┬───────────────────────┘
              │
┌─────────────▼───────────────────────┐
│        Tool Layer (MCP)             │  ← In-process and sidecar tool execution
└─────────────────────────────────────┘
```

| Layer | Protocol | Purpose |
|-------|----------|---------|
| A2A | Google/Linux Foundation | **External** agent interoperability (Agent Card + tasks) |
| Federation | LaborForge | Trust management, instance cards, peering |
| ADP | LaborForge (draft spec) | **Internal** discovery model — `/api/discovery`, mentions |
| MCP | Anthropic | Tool execution |

---

## Trust System

### Trust Levels

| Level | Capabilities |
|-------|--------------|
| `unknown` | Discovery only |
| `verified` | Search, limited invoke |
| `trusted` | Full invoke, mesh routing, content |
| `blocked` | Nothing - all requests rejected |

### Automatic Trust Management

**Auto-Verification**: Peers passing Instance Card cryptographic verification upgrade from `unknown` to `verified`.

**Auto-Demotion**:
- 5 consecutive failures
- >30% failure rate in 24h
- Signature verification failures

**Auto-Blocking**:
- 3 abuse reports
- 3 signature forgery attempts
- 10 rate limit violations

### Reputation Scoring

Peers have reputation score (0.0 to 1.0):
- New peers start at 0.5
- Success: +0.1
- Failure: -0.2
- Daily decay toward 0.5

---

## Kill Switch

Emergency control over all external connections.

| State | Effect |
|-------|--------|
| Enabled | All federation active |
| Kill Switch | ALL external blocked |
| Maintenance | Temporarily disabled with message |

```
# Emergency disable
activate_federation_kill_switch(reason="Security incident")

# Re-enable
deactivate_federation_kill_switch()
```

---

## Peer Management

```
# List peers
list_federation_peers()

# Adjust trust
set_peer_trust_level(peer_id=123, level="trusted")

# Block
block_peer(peer_id=789, reason="Spam")
```

---

## Abuse Reporting

```
report_peer_abuse(
    instance_id="abc123",
    category="spam",        # spam, harassment, malicious, unauthorized_access
    severity="medium",      # low, medium, high, critical
    description="Repeated unwanted invocations"
)
```

---

## A2A Protocol

### Agent Card Discovery

External agents discover via `/.well-known/agent.json`:

```json
{
  "name": "LaborForge Instance",
  "protocolVersions": ["1.0"],
  "supportedInterfaces": [
    {"protocol": "json-rpc", "url": "/a2a/v1/"}
  ],
  "skills": [
    {"id": "analyst", "name": "Research Analyst"},
    {"id": "platform:content_search", "name": "Content Search"}
  ]
}
```

### Task Methods

| Method | Description |
|--------|-------------|
| `SendMessage` | Start/continue task |
| `GetTask` | Get task state |
| `CancelTask` | Cancel running task |
| `ListTasks` | List tasks |

### Platform Skills

| Skill | Description |
|-------|-------------|
| `platform:content_search` | Federated content search |
| `platform:content_rag` | RAG query |
| `platform:content_read` | Read content |

---

## Content Access

| Level | Description |
|-------|-------------|
| `none` | No external access |
| `discoverable` | Appears in search, no content |
| `readable` | Full read access |
| `writable` | Collaboration allowed |

---

## Configuration

Settings in `imports/packages/platform/system/federation_settings.yaml`:

```yaml
master:
  enabled: true

inbound:
  a2a:
    require_authentication: true
    rate_limit_per_minute: 60

trust:
  default_trust_level: unknown
  demotion:
    consecutive_failures_threshold: 5
```

---

## Scheduled Tasks

| Task | Schedule | Purpose |
|------|----------|---------|
| `check_peer_health` | 10 min | Verify availability |
| `update_peer_reputation` | Hourly | Apply adjustments |
| `apply_reputation_decay` | Daily 3 AM | Decay scores |
| `execute_gossip_protocol` | 6 hours | Discover new peers |

---

## Incident Response

### Under Attack

1. `activate_federation_kill_switch(reason="Investigating")`
2. Check `list_abuse_reports()` and `list_federation_peers()`
3. `block_peer(peer_id=123, reason="Attack source")`
4. Document in memory
5. `deactivate_federation_kill_switch()`

---

## Security

- **Identity**: Ed25519 keypairs, signed Instance Cards
- **Multi-tenancy**: Respects ecosystem boundaries
- **Rate limiting**: Per-peer with circuit breakers
- **Audit**: All federated access logged

---

## Troubleshooting

| Issue | Check |
|-------|-------|
| "Federation disabled" | `get_federation_status()` - kill switch active? |
| Peers not reachable | `list_federation_peers()` - network/blocking? |
| Trust not upgrading | Auto-verify enabled? Signature failures? |
| High failure rates | Circuit breaker status, error patterns |
