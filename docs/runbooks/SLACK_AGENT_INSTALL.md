# Slack Agent Install Runbook

> **Scope.** End-to-end install of a LaborForge agent into a Slack
> workspace via the `integration_self` MCP server. Slack is the
> reference **tier-A OAuth-into-a-workspace-with-bot-identity** install —
> distinct shape from Discord (bot token paste, no OAuth), Linear
> (OAuth on the user level), and Google Calendar (OAuth + co-write).
>
> Phase 1 of [`docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`](../plans/AGENT_SELF_INTEGRATION_PLAN.md), PR #16.

Slack OAuth v2 is workspace-scoped: the install lands a **bot token**
(`xoxb-...`) that the agent uses to act as the Slack app's bot user,
plus optionally a **user token** (`xoxp-...`) for the installing
user. There is no `ConnectedAccount` co-write — Slack identity is
workspace-scoped, not user-scoped, and the bot user is shared across
every install for the same Slack app.

## Pre-flight

- [ ] Local stack up (see [`DISCORD_AGENT_INSTALL.md`](./DISCORD_AGENT_INSTALL.md) pre-flight).
- [ ] A **Slack app** at https://api.slack.com/apps. From the app
      settings note the *Client ID*, *Client Secret*, and
      *Signing Secret* (the Signing Secret is for inbound webhook
      signature verification — analogous to Discord's public key).
- [ ] Bot scopes configured on the Slack app to match the
      ``INTEGRATION_OAUTH_CONFIGS["slack"].default_scopes`` set —
      currently:

      ```text
      app_mentions:read
      channels:read
      channels:history
      chat:write
      chat:write.public
      commands
      im:history
      im:read
      im:write
      users:read
      ```

      A scope mismatch surfaces at `complete_oauth` time with a
      `missing_scope` error from Slack.
- [ ] Redirect URI: `https://<your-domain>/auth/integration-callback`
      added under *OAuth & Permissions → Redirect URLs*.
- [ ] You are a workspace member with permission to install apps.
      Enterprise Grid orgs require a workspace owner to approve.
- [ ] You have a tenant-issued ``int_*`` integration invite token.

## Ceremony — six MCP calls

State machine: `proposed → awaiting_creds → credentials_stored →
oauth_url_emitted → credentials_stored → binding_created →
inbound_routing_configured → verified → active`. The
`inbound_routing_configured` step exists for Slack like it does for
Discord — it's where the install registers slash commands +
subscribes the bot to events.

### 1. `propose_integration_install` (state → `proposed`)

```jsonc
{
  "kind": "communication",
  "provider_name": "slack",
  "intended_config": {
    "workspace_subdomain": "<your-workspace>.slack.com"
  },
  "intended_binding": {
    "channel_id": "<slack channel id, e.g. C0123456>"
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

Slack needs three credentials stored before OAuth:

```jsonc
{
  "proposal_id": <id>,
  "credentials": {
    "client_id": "<from Slack app settings>",
    "client_secret": "<from Slack app settings>",
    "signing_secret": "<from Slack app settings, for webhook signature verification>"
  }
}
```

The `signing_secret` is what the platform uses to verify inbound
event payloads from Slack — distinct from the bot token (which
the agent uses to call Slack APIs outbound).

### 4. `initiate_oauth` + `complete_oauth` (state → `oauth_url_emitted` → `credentials_stored`)

`initiate_oauth` builds:

```text
https://slack.com/oauth/v2/authorize
  ?client_id=<client_id>
  &redirect_uri=<callback>
  &scope=app_mentions:read,channels:read,...
  &state=<hmac-signed token>
```

> Note: Slack uses comma-separated scopes (not space-separated).
> The platform's OAuth service handles this — the install operator
> doesn't need to think about it.

The user clicks through, picks the workspace, grants the requested
scopes, and Slack redirects with `code` + `state`. Agent calls
`complete_oauth`:

```jsonc
{
  "proposal_id": <id>,
  "callback_url": "https://<your-domain>/auth/integration-callback?code=...&state=..."
}
```

`complete_oauth` exchanges the code at
`https://slack.com/api/oauth.v2.access`. The response has a
distinctive shape:

```jsonc
{
  "ok": true,
  "access_token": "xoxb-...",
  "token_type": "bot",
  "scope": "app_mentions:read,...",
  "bot_user_id": "U0123BOT",
  "app_id": "A0123ABC",
  "team": { "id": "T0123XYZ", "name": "Acme" },
  "authed_user": {
    "id": "U0456OPS",
    "access_token": "xoxp-...",
    "scope": "...",
    "token_type": "user"
  }
}
```

The platform stores:

- `access_token` → the bot token (top-level — the agent uses this).
- `bot_user_id` → in `provider_config` for outbound message attribution.
- `authed_user.access_token` → the user token, stored under a
  separate slot so kinds that need to act *as the user* (e.g.
  shortcut handlers) can use it. Optional — most agents won't need it.

### 5. `bind_self_to_channel` (state → `binding_created`)

```jsonc
{
  "proposal_id": <id>,
  "channel_id": "C0123456"
}
```

Creates the `CommunicationProvider` + the `AgentCommunicationBinding`.
**No co-write** — Slack workspace identity stays on the
`CommunicationProvider` row.

### 6. `verify_install` (state → `inbound_routing_configured` → `verified` → `active`)

Slack's `verify_install` runs **two** smoke steps:

1. `provider_health` — standard check.
2. `slack_event_subscription_sync` (NEW for Slack) — calls
   `apps.event.authorizations.list` to confirm the bot is enrolled
   in the workspace's event delivery + verifies the requested
   `commands` scope is granted (so `/lf` slash commands route
   correctly).

> **The Slack-specific smoke step is gated by the same
> ``_VERIFY_STEPS_BY_PROVIDER`` mapping introduced for Discord in
> PR #11.** Adding Slack to the mapping is a follow-up PR (#16b)
> after PR #11 merges; until then, Slack install advances on
> ``provider_health`` alone, and the operator runs the event
> subscription check manually via the Slack app settings UI.

## Verification (post-install)

1. **Slack-side**: in the workspace, type `/lf ping` in a channel
   the bot is in. The Slack app's slash command handler should
   respond.
2. **Slack-side, async**: post `@<bot-name> hello` and confirm an
   event is delivered to the configured Events API endpoint.
3. **DB-side**:
   ```sql
   SELECT cp.id, cp.provider_name, cp.oauth_status, cp.is_active
   FROM communication_providers cp
   WHERE cp.id = <provider_id>;
   ```
   Expect `('slack', 'connected', True)`.

## Failure recovery

| Failing step | Stays at | Recovery |
|---|---|---|
| `complete_oauth` (`missing_scope`) | `oauth_url_emitted` | Slack app's bot scopes don't include one of the requested scopes. Add the missing scope on https://api.slack.com/apps, then re-install (the install URL forces re-consent on scope change). |
| `complete_oauth` (`invalid_redirect_uri`) | `oauth_url_emitted` | The redirect URI on the Slack app doesn't exactly match the platform's callback. Common cause: trailing slash difference. |
| `bind_self_to_channel` (`not_in_channel`) | `credentials_stored` | The bot isn't a member of the target channel. Either invite the bot manually (`/invite @<bot>`) or pick a channel the bot is already in. ``chat:write.public`` allows posting without joining for public channels — confirm the scope is granted. |
| `verify_install` (`slack_event_subscription_sync_failed`) | `binding_created` | The bot has the wrong subscription set. Re-enable event subscriptions in the Slack app config + retry. |

## Token security

- Bot tokens are stored encrypted at rest via
  `UnifiedCredentialService` like every other secret.
- Signing secrets are used **server-side only** to verify inbound
  webhook signatures; they never leave the platform.
- User tokens (`xoxp-`) are stored in a separate slot from bot
  tokens (`xoxb-`) and the per-shape capability gate refuses to
  hand a user token to a kind that only asked for the bot token.

## Teardown

1. `proposal.state = 'revoked'` + transition entry.
2. `CommunicationProvider.is_active = False`.
3. Revoke the install from
   https://your-workspace.slack.com/apps/manage — clicking
   "Remove App" revokes the bot token immediately.
4. The signing secret on the Slack app itself is still valid until
   the app is deleted from the developer portal.

## Cross-references

- Plan: [`docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`](../plans/AGENT_SELF_INTEGRATION_PLAN.md) → PR #16
- Sibling runbooks:
  [`docs/runbooks/DISCORD_AGENT_INSTALL.md`](./DISCORD_AGENT_INSTALL.md),
  [`docs/runbooks/LINEAR_AGENT_INSTALL.md`](./LINEAR_AGENT_INSTALL.md),
  [`docs/runbooks/GOOGLE_CALENDAR_AGENT_INSTALL.md`](./GOOGLE_CALENDAR_AGENT_INSTALL.md)
- Communication kind descriptor: [`imports/packages/platform/system/provider_kinds/communication.yaml`](../../imports/packages/platform/system/provider_kinds/communication.yaml)
- Slack OAuth config: [`modules/services/integration_oauth_service.py`](../../modules/services/integration_oauth_service.py) (`INTEGRATION_OAUTH_CONFIGS["slack"]`)
