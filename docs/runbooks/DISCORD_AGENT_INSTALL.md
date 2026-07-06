# Discord Agent Install Runbook

> **Scope.** End-to-end install of a LaborForge agent into a Discord
> guild via the `integration_self` MCP server (Phase 1 of
> [`docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`](../plans/AGENT_SELF_INTEGRATION_PLAN.md)).
> Use this when the platform has been seeded, the chat-provider stack is
> healthy (see [`feedback_check_chat_provider_health_before_reset.md`](../../../README.md)),
> and an agent identity is ready to invite a bot into a real Discord
> test guild.
>
> Discord is the **reference tier-A install** for the integration_self
> ceremony. Slack, Google Calendar, and Linear (PRs #13–15) follow the
> same shape but swap credential / OAuth flavors.

## Pre-flight

Confirm:

- [ ] Local stack is up: `docker compose -f docker/docker-compose.dev.yml ps`
      shows `laborforge-dev-api-1`, `laborforge-dev-postgres-1`, and the
      relevant MCP server containers `Up`.
- [ ] The external coding-agent bootstrap has run since the last
      reset (`bootstrap_local_coding_agent(force=True)`; see CLAUDE.md
      §"Re-bootstrap the External Agent After Every Reset").
- [ ] The agent that will run the install ceremony exists and has
      ecosystem membership.
- [ ] You have a **Discord application + bot user** created at
      https://discord.com/developers/applications. Note the
      *Application ID* and *Bot Token*.
- [ ] You are a member of a Discord **test guild** with `Manage
      Server` permission so you can use the install link.
- [ ] You have a tenant-issued **integration invite token**
      (prefix ``int_*``) for the install ceremony — generate via
      `POST /api/admin/integration-invites/`.

## Ceremony — one-shot install

The install is six MCP calls against the `integration_self` server,
issued by the agent (not the operator). The state machine on
`IntegrationProposal` advances `proposed → awaiting_creds →
credentials_stored → oauth_url_emitted → binding_created →
inbound_routing_configured → verified → active`.

### 1. `propose_integration_install` (state → `proposed`)

```jsonc
{
  "kind": "communication",
  "provider_name": "discord",
  "intended_config": {
    "guild_id": "<test guild id>"
  },
  "intended_binding": {
    "channel_id": "<channel to bind into>"
  },
  "trust_posture": "proposal_only"
}
```

Returns a `proposal_id`. The proposal is now `proposed` and visible to
the operator at `/api/integration-proposals/{id}`.

### 2. `accept_invite` (state → `awaiting_creds`)

The operator passes the `int_*` token to the agent (out of band — DM,
console paste, however the tenant wires it).

```jsonc
{
  "proposal_id": <id>,
  "invite_token": "int_..."
}
```

This consumes the token, hashes it at rest, advances state to
`awaiting_creds`, and unlocks credential ingest.

### 3. `store_integration_credential` (state → `credentials_stored`)

Discord install needs two credential shapes — the bot token and the
public key for interaction signature verification.

```jsonc
{
  "proposal_id": <id>,
  "credentials": {
    "bot_token": "<bot token from developer portal>",
    "application_public_key": "<ed25519 public key hex>"
  }
}
```

Each entry is routed through `UnifiedCredentialService.store_secret`,
encrypted at rest, and bound to the proposal's eventual
`ProviderRow.id` once the row exists.

### 4. `initiate_oauth` + `complete_oauth` (state → `oauth_url_emitted` → `credentials_stored`)

Discord bot installs are **not** a standard OAuth code exchange — the
flow ends when the human user clicks "Authorize" in Discord. The
`initiate_oauth` tool emits the install URL:

```text
https://discord.com/oauth2/authorize
  ?client_id=<application_id>
  &scope=bot+applications.commands
  &permissions=<bitmask>
  &guild_id=<guild_id>
```

The operator clicks the URL, authorizes the bot into the test guild,
and then calls `complete_oauth` with the proposal id (no `code`
parameter needed for the bot-install shape — completion just records
that the human flow finished).

### 5. `bind_self_to_channel` (state → `binding_created`)

Atomic multi-row write: creates the `ProviderRow`, the
`ProviderBinding` (the channel binding), and any co-write descriptors
(none on Discord — co-writes are for Google / Microsoft OAuth lineages).

```jsonc
{
  "proposal_id": <id>,
  "channel_id": "<discord channel id>"
}
```

On success, `proposal.completed_provider_id` is populated and the
credentials stored in step 3 are now keyed to this row.

### 6. `verify_install` (state → `inbound_routing_configured` → `verified` → `active`)

Runs the kind's standard health check + Discord-specific slash-command
sync via `PUT /applications/{application_id}/commands`. On success the
proposal lands in `active` with `completed_at` stamped.

```jsonc
{ "proposal_id": <id> }
```

The response includes a `steps_run` array — for Discord that's
`provider_health` + `slash_command_sync` with the count of commands
registered (default `/ping`; tenants override via
`provider_config.slash_commands`).

## Verification (post-install)

Three checks the operator runs after `verify_install` succeeds:

1. **Discord-side**: `/ping` appears in the test guild's slash-command
   picker.
2. **DB-side**: `SELECT state, completed_provider_id, completed_at FROM
   integration_proposals WHERE id = <id>;` returns `('active', <id>,
   <timestamp>)`.
3. **MCP-side**: A subsequent `bind_self_to_channel` for the same
   `(kind, provider_id, channel_id)` returns
   `error_code=binding_exists` (idempotency proof).

## Failure recovery

The state machine is forward-only on success and stays at the last
good state on failure — there's no automatic rollback. Per-state
recovery:

| Failing step | Proposal stays at | Recovery |
|---|---|---|
| `accept_invite` (bad/expired token) | `proposed` | Operator issues a new `int_*` token + agent retries. |
| `store_integration_credential` (shape mismatch) | `awaiting_creds` | Fix shape in the tool call + retry. The credential service is idempotent on `(proposal_id, shape_kind)`. |
| `initiate_oauth` (URL build error — missing `application_id`) | `awaiting_creds` | Re-run `store_integration_credential` with `application_id` + retry. |
| `complete_oauth` (human declined) | `oauth_url_emitted` | Agent re-issues `initiate_oauth`; operator re-authorizes. |
| `bind_self_to_channel` (channel not in guild) | `credentials_stored` | Fix channel_id + retry. The multi-row write rolls back on any individual failure. |
| `verify_install` (health_check_failed) | `binding_created` | Investigate the provider row (`is_active`, `oauth_status`) — usually the bot was kicked from the guild or the token was reset. |
| `verify_install` (slash_command_sync_failed) | `binding_created` | Inspect `steps_run[].details` — Discord returns the exact HTTP error. Common cause: bot lacks `applications.commands` scope; re-run the install URL with the scope included. |

The proposal's `state_transitions` JSONB column is **append-only** —
every retry / failure is recorded with the step name and the agent
that called it, so the audit trail survives even when state stays put.

## Teardown

To unwind an install:

1. Set `proposal.state = 'revoked'` + append a transition.
2. Mark the `ProviderRow` `is_active=False` (do NOT delete — the
   integrity system uses it).
3. Revoke the bot via the Discord developer portal (kicks it from all
   guilds simultaneously).
4. The cascade: `provider_bindings` referencing the row stay in place
   (history-preserving) but become unreachable from the binding-lookup
   path because of the `is_active` filter.

## Smoke harness (test infrastructure)

An end-to-end smoke test that mocks the Discord API and walks the
proposal through every state is part of **PR #13** so it can stack
cleanly on `verify_install` (PR #11). Until then, the manual ceremony
above is the gate.

When that lands, run it with:

```bash
docker exec laborforge-dev-api-1 pytest \
    tests/integration/integration_self/test_discord_install_e2e.py \
    -v --tb=short
```

It exercises all six MCP calls + state assertions without touching a
real Discord guild — every `requests.put`/`requests.post` is patched.

## Cross-references

- Plan: [`docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`](../plans/AGENT_SELF_INTEGRATION_PLAN.md)
- Provider kind config: [`modules/api/_provider_kinds/kind_config.py`](../../modules/api/_provider_kinds/kind_config.py)
- Discord descriptor: [`imports/packages/platform/system/provider_kinds/communication.yaml`](../../imports/packages/platform/system/provider_kinds/communication.yaml)
- MCP server: [`modules/mcp_servers/integration_self/server.py`](../../modules/mcp_servers/integration_self/server.py)
- Token security: [`modules/security/token_security.py`](../../modules/security/token_security.py) (`int_*` prefix)
- OAuth service: [`modules/services/integration_oauth_service.py`](../../modules/services/integration_oauth_service.py) (`discord_bot` config)
- Audit table: `external_agent_audit_log` — every step writes a row.
