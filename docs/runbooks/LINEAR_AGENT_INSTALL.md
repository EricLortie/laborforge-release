# Linear Agent Install Runbook

> **Scope.** End-to-end install of a LaborForge agent into a Linear
> workspace via the `integration_self` MCP server. The
> reference **tier-A OAuth-with-no-co-write** install — distinct from
> Discord (bot token, no co-write) and Google Calendar
> (OAuth + ConnectedAccount co-write).
>
> Phase 1 of [`docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`](../plans/AGENT_SELF_INTEGRATION_PLAN.md).

Linear is a tenant-installable issue tracker that uses **OAuth 2.0**
with refresh tokens, no per-user `ConnectedAccount` row, and no
inbound-routing webhook. The install ceremony is the standard
six-step shape minus the inbound configuration step from Discord.

## Pre-flight

- [ ] Local stack up (see [`DISCORD_AGENT_INSTALL.md`](./DISCORD_AGENT_INSTALL.md) pre-flight).
- [ ] A **Linear OAuth app** at https://linear.app/settings/api/applications.
      Note the *Client ID* and *Client Secret*. The redirect URI is
      `https://<your-domain>/auth/integration-callback`.
- [ ] The Linear workspace user authorizing the install has at
      minimum *Workspace member* permission. Admin install grants
      broader access — agent capabilities cap what's actually
      reachable.
- [ ] You have a tenant-issued ``int_*`` integration invite token.

## Ceremony — six MCP calls

State machine: `proposed → awaiting_creds → credentials_stored →
oauth_url_emitted → credentials_stored → binding_created → verified
→ active`. Same shape as Discord, no `inbound_routing_configured`
step.

### 1. `propose_integration_install` (state → `proposed`)

```jsonc
{
  "kind": "project",
  "provider_name": "linear",
  "intended_config": {
    "workspace_url": "https://linear.app/<workspace-slug>"
  },
  "intended_binding": {
    "team_id": "<linear team id or null for all teams>"
  },
  "trust_posture": "proposal_only"
}
```

### 2. `accept_invite` (state → `awaiting_creds`)

```jsonc
{
  "proposal_id": <id>,
  "invite_token": "int_..."
}
```

### 3. `store_integration_credential` (state → `credentials_stored`)

Linear OAuth needs the tenant's OAuth app credentials so the install
ceremony can build the authorize URL. Per-tenant OAuth client_id +
client_secret are stored on the proposal:

```jsonc
{
  "proposal_id": <id>,
  "credentials": {
    "client_id": "<from Linear app settings>",
    "client_secret": "<from Linear app settings>"
  }
}
```

> ✋ The `client_secret` is the tenant's, not the platform's — this
> is the "bring your own OAuth app" path. A future PR adds a
> platform-managed OAuth app where this step is skipped.

### 4. `initiate_oauth` + `complete_oauth` (state → `oauth_url_emitted` → `credentials_stored`)

`initiate_oauth` consults `INTEGRATION_OAUTH_CONFIGS["linear"]` and
builds:

```text
https://linear.app/oauth/authorize
  ?client_id=<client_id>
  &redirect_uri=<callback>
  &response_type=code
  &scope=read+write+issues:create+comments:create
  &state=<hmac-signed token>
  &prompt=consent
```

The operator clicks through, authorizes the workspace, and Linear
redirects to the platform callback with `code` + `state`. The
operator pastes the resulting URL into the agent's
`complete_oauth` call:

```jsonc
{
  "proposal_id": <id>,
  "callback_url": "https://<your-domain>/auth/integration-callback?code=...&state=..."
}
```

`complete_oauth` exchanges the code for `access_token` +
`refresh_token` via `https://api.linear.app/oauth/token`, stores both
under the proposal's credential slots (encrypted), and advances state.

### 5. `bind_self_to_channel` (state → `binding_created`)

```jsonc
{
  "proposal_id": <id>,
  "channel_id": "<linear team id or 'workspace' for all teams>"
}
```

This creates the `ProjectProvider` row + the `AgentProjectBinding`.
**No co-write** — Linear's identity doesn't flow through
`ConnectedAccount` because Linear is workspace-scoped, not
user-account-scoped.

### 6. `verify_install` (state → `verified` → `active`)

Linear has no kind-specific smoke step. `verify_install` just runs
the standard `provider_health` check — confirms `is_active=True`
and `oauth_status="connected"`. On success the proposal lands in
`active`.

```jsonc
{ "proposal_id": <id> }
```

## Verification (post-install)

1. **Linear-side**: GraphQL ping —
   ```graphql
   query { viewer { id name } }
   ```
   via the issued access token; expect a `viewer` block.
2. **DB-side**: `SELECT state, completed_provider_id FROM
   integration_proposals WHERE id = <id>;` → `('active', <id>)`.
3. **Capability**: The agent's `project.*` capabilities now resolve
   to Linear via the standard provider dispatch.

## Failure recovery

| Failing step | Stays at | Recovery |
|---|---|---|
| `complete_oauth` (invalid `state`) | `oauth_url_emitted` | Re-issue `initiate_oauth` — state tokens are single-use. |
| `complete_oauth` (Linear returned an error) | `oauth_url_emitted` | Check Linear app config (redirect URI, scopes). Linear surfaces errors in the callback URL's `error` + `error_description` params. |
| `bind_self_to_channel` (team doesn't exist) | `credentials_stored` | Confirm `team_id` against the Linear API; retry. |
| `verify_install` (`oauth_status="needs_auth"`) | `binding_created` | The token expired between store and verify. Re-run `complete_oauth` with a fresh authorize round-trip. |

## Refresh-token handling

Linear OAuth supports refresh tokens (`supports_refresh=True` in
`INTEGRATION_OAUTH_CONFIGS["linear"]`). The platform's standard
refresh service (`modules/services/agent_oauth_token_service.py`)
picks them up automatically — no install-time wiring needed. When
the access token expires, the next provider call triggers a refresh
via the stored `refresh_token`.

If the refresh itself fails (revoked, workspace removed the app),
the provider row's `oauth_status` flips to `expired` /
`revoked` and an operator must re-run the install ceremony to land
in `active` again.

## Teardown

1. `proposal.state = 'revoked'` + transition entry.
2. `ProjectProvider.is_active = False`.
3. Revoke the integration from the Linear workspace settings (kicks
   the OAuth app for all installs against the same client_id, so
   only do this if you're tearing down every tenant install).

## Cross-references

- Plan: [`docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`](../plans/AGENT_SELF_INTEGRATION_PLAN.md) → PR #15
- Sibling runbook: [`docs/runbooks/DISCORD_AGENT_INSTALL.md`](./DISCORD_AGENT_INSTALL.md)
- Project kind descriptor: [`imports/packages/platform/system/provider_kinds/project.yaml`](../../imports/packages/platform/system/provider_kinds/project.yaml) (`integration_self` block)
- OAuth config: [`modules/services/integration_oauth_service.py`](../../modules/services/integration_oauth_service.py) (`INTEGRATION_OAUTH_CONFIGS["linear"]`)
- Provider model: [`modules.models.ProjectProvider`](../../modules/_models_core.py)
- Refresh service: [`modules/services/agent_oauth_token_service.py`](../../modules/services/agent_oauth_token_service.py)
