# Integration Installs — Operator Overview

> **Audience.** Platform operators and on-call engineers running the
> Phase 1 ``integration_self`` ceremony for the first time.
>
> Per-provider runbooks are in this directory:
>
> - [`DISCORD_AGENT_INSTALL.md`](./DISCORD_AGENT_INSTALL.md)
> - [`LINEAR_AGENT_INSTALL.md`](./LINEAR_AGENT_INSTALL.md)
> - [`GOOGLE_CALENDAR_AGENT_INSTALL.md`](./GOOGLE_CALENDAR_AGENT_INSTALL.md)
> - [`SLACK_AGENT_INSTALL.md`](./SLACK_AGENT_INSTALL.md)
>
> This overview is the **starting point** when you don't yet know
> which install shape you're dealing with.

## What `integration_self` does

`integration_self` is an MCP server that lets a LaborForge agent
install itself into an external system — Discord guild, Slack
workspace, Linear team, Google Calendar — by walking through a
six-step state machine. Each step is one MCP tool call:

```text
propose_install
    │
    ▼
accept_invite            (single-use ``int_*`` token)
    │
    ▼
store_integration_credential   (one call per credential shape the kind needs)
    │
    ▼
initiate_oauth ─────────►  oauth_url_emitted  ◄───── complete_oauth
    │                                                      │
    └──────────────────────────┬───────────────────────────┘
                               ▼
                       bind_self_to_channel
                               │
                               ▼
                       verify_install (advances to ``active``)
```

The proposal stays in the database from start to finish; every
transition is appended to an `IntegrationProposal.state_transitions`
JSONB column so the audit trail survives failures.

## The four install shapes

Every Phase 1 install fits into one of four shapes. Pick the right
one by looking at the provider's auth model.

| Shape | Auth model | Co-write? | Reference runbook |
|---|---|---|---|
| **A — Bot token paste** | Tenant pastes a bot token + signing material; no platform OAuth round-trip | No | [Discord](./DISCORD_AGENT_INSTALL.md) |
| **B — OAuth, workspace-scoped, bot identity** | Standard OAuth 2.0; install produces a bot identity scoped to the workspace | No | [Slack](./SLACK_AGENT_INSTALL.md) |
| **C — OAuth, user-level, no co-write** | Standard OAuth 2.0; install produces a workspace-level token; identity is workspace, not user | No | [Linear](./LINEAR_AGENT_INSTALL.md) |
| **D — OAuth + ConnectedAccount co-write** | OAuth 2.0; install writes a primary `*Provider` row + a `ConnectedAccount` row in the same transaction so a second kind under the same identity reuses it | Yes | [Google Calendar](./GOOGLE_CALENDAR_AGENT_INSTALL.md) |

Shape D is the multi-row install; it's also the one that exercises
the [`CoWriteRunner`](../../modules/services/co_write_runner.py)
service.

## Choosing a shape (cheat sheet)

```text
Does the provider issue OAuth tokens?
├─ No  → Shape A (Discord)
└─ Yes:
   ├─ Is the OAuth grant attached to a workspace's bot identity?
   │  ├─ Yes → Shape B (Slack)
   │  └─ No (user-level OAuth) → continue
   ├─ Does a second kind under the same identity need to share
   │  the OAuth tokens (e.g. Gmail + Google Calendar share the
   │  same Google account)?
   │  ├─ Yes → Shape D (Google Calendar / Gmail / Microsoft Mail / Outlook)
   │  └─ No  → Shape C (Linear / Jira / GitHub Issues)
```

## Mechanics that hold across all four shapes

### Token shapes & storage

Every credential a tenant supplies — bot token, OAuth access token,
OAuth refresh token, signing secret, API key, client secret —
flows through `UnifiedCredentialService.store_secret`, encrypted at
rest with the master key. The `integration_self.store_credential`
tool's per-shape capability check refuses to store a credential
into a slot the kind hasn't declared.

### State preservation on failure

Every step in the state machine **stays at the last good state**
on failure. There is no automatic rollback. The proposal carries an
append-only `state_transitions` array; the recovery row in each
per-provider runbook tells the operator what to retry and from
where.

### Trust posture

Every proposal carries a `trust_posture` field:

- `proposal_only` (default) — proposal lands in `proposed` and waits
  for an operator to issue the `int_*` invite token. The agent
  cannot proceed without it.
- `auto_apply` — the agent proceeds automatically. Allowed only when
  the agent is on the per-tenant `integration.auto_apply` allowlist.
  Phase 1 deployments leave this off.

### `int_*` invite tokens

Single-use, SHA-256 hashed at rest, generated via
`/api/admin/integration-invites/`. The token never appears in
plaintext after issuance — operators copy it to the agent via the
tenant's own channel (DM, console paste, etc.).

### Audit log

Every step writes a row to `external_agent_audit_log` with the
acting agent, the kind, the proposal id, and success/failure
metadata. Operators investigating a stuck install can read this
table for the full ceremony history.

## Pre-flight (universal)

Before starting **any** install:

- [ ] Local stack up: `docker compose -f docker/docker-compose.dev.yml ps`
      shows API + relevant MCP containers `Up`.
- [ ] External coding-agent bootstrap has run since the last reset
      (see CLAUDE.md §"Re-bootstrap the External Agent After Every
      Reset").
- [ ] The agent that will run the install ceremony exists and is an
      ecosystem member.
- [ ] You have a tenant-issued ``int_*`` integration invite token
      ready to share with the agent.

Provider-specific pre-flight (Discord app, Slack app, Linear OAuth
app, Google Cloud OAuth client) is in the per-provider runbook.

## Smoke gate (before going live)

Before adding LLM provider credits / running expensive end-to-end
tests, verify the platform tool surface is healthy:

```bash
lf tools call smoke
```

This exercises the `integration_self` tool registry, the proposal
state machine, and the credential storage path **without** any LLM
inference. See `.claude/skills/laborforge-smoke-test/SKILL.md`.

## When something breaks

1. **What state is the proposal in?**
   ```sql
   SELECT id, kind, state, completed_provider_id, completed_at
   FROM integration_proposals WHERE id = <id>;
   ```
2. **What was the last transition?**
   ```sql
   SELECT state_transitions FROM integration_proposals WHERE id = <id>;
   ```
   Read the last entry — it records the step that failed + the
   acting agent + the error code.
3. **Per-provider runbook — recovery section.** Each runbook has a
   table keyed on the state the proposal is stuck at. Find the row
   and follow the recovery procedure.
4. **`external_agent_audit_log`** has the full request payload for
   every step, including the agent-identity context (`agent_id`,
   `ecosystem_id`).
5. **If the install is fundamentally broken** and needs to start
   over: set `proposal.state = 'revoked'`, mark the `ProviderRow`
   `is_active=False`, and start a new `propose_install` from
   scratch. The previous proposal stays in the audit history.

## Authoring a new install kind

When a fifth tier-A lineage shows up (e.g. Microsoft Teams, a
different calendar provider, etc.), the work is roughly:

1. Add the kind's manifest extension (or extend an existing
   manifest) — `credential_shapes`, `oauth_config_key`,
   `co_writes`, `install_ceremony` — in
   `imports/packages/platform/system/provider_kinds/<kind>.yaml`.
   See PR #3.
2. Add the provider to `INTEGRATION_OAUTH_CONFIGS` in
   `modules/services/integration_oauth_service.py` (skip if
   bot-token-only like Discord).
3. If the install needs a kind-specific smoke at `verify_install`
   time (e.g. Discord slash-command sync, Slack event subscription
   sync), add it to `_VERIFY_STEPS_BY_PROVIDER` in
   `modules/mcp_servers/integration_self/server.py`.
4. Write a runbook in `docs/runbooks/` — match the structure of an
   existing runbook in the same shape (A/B/C/D).
5. Add an alignment test in
   `tests/unit/api/_provider_kinds/test_<provider>_install_descriptor.py`
   that proves the descriptor + OAuth config + co-write fields
   line up.
6. **Leave ``agent_install_safe`` on the kind at ``false``** until
   the install ceremony has been verified end-to-end against a
   real test environment. Flipping the flag is the **last** PR
   in the sequence.

## Cross-references

- Plan: [`docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`](../plans/AGENT_SELF_INTEGRATION_PLAN.md)
- Provider kind framework: [`modules/api/_provider_kinds/`](../../modules/api/_provider_kinds/)
- MCP server: [`modules/mcp_servers/integration_self/server.py`](../../modules/mcp_servers/integration_self/server.py)
- Co-write runner: [`modules/services/co_write_runner.py`](../../modules/services/co_write_runner.py)
- OAuth service: [`modules/services/integration_oauth_service.py`](../../modules/services/integration_oauth_service.py)
- Credential service: [`modules/services/credential_service.py`](../../modules/services/credential_service.py)
- Audit log: `external_agent_audit_log` (model: `modules._models_core.ExternalAgentAuditLog`)
- Token security: [`modules/security/token_security.py`](../../modules/security/token_security.py) (`int_*` prefix)
