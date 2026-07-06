# Google Calendar Agent Install Runbook

> **Scope.** End-to-end install of a LaborForge agent into a Google
> Calendar via the `integration_self` MCP server. This is the
> reference **tier-A OAuth-with-co-write** install — distinct from
> Discord's bot-token shape (no co-write) and Linear's
> OAuth-no-co-write shape.
>
> Phase 1 of [`docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`](../plans/AGENT_SELF_INTEGRATION_PLAN.md), PR #14.

Google Calendar is the first install that exercises the **multi-row
atomic install** pattern: the install ceremony writes a
`CalendarProvider` row + a `ConnectedAccount` row in the same
transaction, with the `CalendarProvider.connected_account_id` field
pointing back at the connected-account row. A second kind under the
same Google identity (e.g. Gmail under PR #14b) **reuses** the same
`ConnectedAccount` via the (provider_type, account_email) dedup
fields.

## Pre-flight

- [ ] Local stack up (see [`DISCORD_AGENT_INSTALL.md`](./DISCORD_AGENT_INSTALL.md) pre-flight).
- [ ] A **Google Cloud OAuth client** in Google Cloud Console →
      *APIs & Services → Credentials*. Type: Web application.
      Redirect URI: `https://<your-domain>/auth/integration-callback`.
- [ ] The Calendar API enabled for the OAuth client's project.
- [ ] The Google account authorizing the install must have edit
      permission on the calendar that's being bound.
- [ ] You have a tenant-issued ``int_*`` integration invite token.

## Ceremony — six MCP calls

State machine: `proposed → awaiting_creds → credentials_stored →
oauth_url_emitted → credentials_stored → binding_created → verified
→ active`. The **multi-row write** happens at step 5
(`bind_self_to_channel`).

### 1. `propose_integration_install` (state → `proposed`)

```jsonc
{
  "kind": "calendar",
  "provider_name": "google_calendar",
  "intended_config": {
    "calendar_id": "primary"
  },
  "intended_binding": {
    "calendar_id": "primary"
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

```jsonc
{
  "proposal_id": <id>,
  "credentials": {
    "client_id": "<from Google Cloud Console>",
    "client_secret": "<from Google Cloud Console>"
  }
}
```

### 4. `initiate_oauth` + `complete_oauth` (state → `oauth_url_emitted` → `credentials_stored`)

`initiate_oauth` consults `INTEGRATION_OAUTH_CONFIGS["google_calendar"]`
and builds:

```text
https://accounts.google.com/o/oauth2/v2/auth
  ?client_id=<client_id>
  &redirect_uri=<callback>
  &response_type=code
  &scope=https://www.googleapis.com/auth/calendar+...+openid+email+profile
  &access_type=offline    ← required for refresh_token
  &prompt=consent
  &state=<hmac-signed token>
```

The operator clicks through, picks the Google account, grants the
scopes, and Google redirects with `code` + `state`. The agent calls
`complete_oauth`:

```jsonc
{
  "proposal_id": <id>,
  "callback_url": "https://<your-domain>/auth/integration-callback?code=...&state=..."
}
```

`complete_oauth`:

1. Exchanges the code for `access_token` + `refresh_token` via
   `https://oauth2.googleapis.com/token`.
2. Calls `https://openidconnect.googleapis.com/v1/userinfo` to get
   the Google account email + name + external account id. This is
   what populates the **`ConnectedAccount` co-write payload** in
   step 5.
3. Stores both tokens under the proposal's credential slots
   (encrypted).
4. Advances state back to `credentials_stored` (`oauth_url_emitted`
   is intermediate).

### 5. `bind_self_to_channel` (state → `binding_created`)

**Multi-row atomic write.** The install ceremony:

1. Creates the primary `CalendarProvider` row (without
   `connected_account_id` set yet).
2. Runs the `CoWriteRunner` (PR #13a) against the kind's
   `co_writes` descriptor. For Google Calendar that's one entry:
   ```yaml
   - name: connected_account
     model_cls_path: modules.models.ConnectedAccount
     dedup_by: [provider_type, account_email]
     link_field_on_primary: connected_account_id
   ```
3. The runner looks up an existing `ConnectedAccount` matching
   `(ecosystem_id, provider_type="google", account_email="<from
   userinfo>")`. **Reuse on match**, insert on miss.
4. Stamps the `ConnectedAccount.id` onto
   `CalendarProvider.connected_account_id`.
5. Commits the lot in one transaction. Any failure rolls back
   both rows.

```jsonc
{
  "proposal_id": <id>,
  "channel_id": "primary"
}
```

> 🔑 **Reuse semantics matter here**. If the same Google account
> was already connected for Gmail (PR #14b), the install reuses the
> same `ConnectedAccount` row — both the calendar and the email
> provider point at the *same* connected account, and tokens stay
> co-located. The OAuth refresh service refreshes once and both
> kinds see the new token.

### 6. `verify_install` (state → `verified` → `active`)

Standard provider health check — no Google-specific smoke. Confirms
`CalendarProvider.is_active=True` and `oauth_status="connected"`.

```jsonc
{ "proposal_id": <id> }
```

## Verification (post-install)

1. **Google-side**: `GET https://www.googleapis.com/calendar/v3/users/me/calendarList`
   with the access token; expect a 200 + the calendar in the list.
2. **DB-side**:
   ```sql
   SELECT cp.id, cp.connected_account_id, ca.account_email
   FROM calendar_providers cp
   JOIN connected_accounts ca ON ca.id = cp.connected_account_id
   WHERE cp.id = <provider_id>;
   ```
   Returns one row linking the calendar provider to the connected
   account.
3. **Reuse proof**: A subsequent install for the same Google
   account against Gmail (PR #14b, when it ships) should land
   `email_provider.connected_account_id =
   calendar_provider.connected_account_id` — the runner's dedup
   path is active.

## Failure recovery

| Failing step | Stays at | Recovery |
|---|---|---|
| `complete_oauth` (Google returned `error=access_denied`) | `oauth_url_emitted` | User declined consent. Re-issue `initiate_oauth`; ensure the consent screen lists the scopes the install actually needs. |
| `complete_oauth` (no `refresh_token` in response) | `credentials_stored` | Happens when `prompt=consent` is dropped or the user previously granted consent. The platform's config sets `prompt=consent` for exactly this reason; if it's still missing, force re-consent by revoking the app at https://myaccount.google.com/permissions and retrying. |
| `bind_self_to_channel` (ConnectedAccount unique-constraint violation) | `credentials_stored` | Should not happen — the runner does a dedup lookup before insert. If it does, inspect for a race condition (two installs in flight against the same Google account in the same ecosystem). Retry once. |
| `verify_install` (`oauth_status="needs_auth"`) | `binding_created` | Token expired between bind and verify. Retry verify — the refresh service usually catches up. If not, re-run `complete_oauth`. |

## Refresh-token handling

Google's refresh tokens are **long-lived** but can be revoked by
the user, by Google's security review, or by 6 months of inactivity.
The platform's `agent_oauth_token_service.py` handles refresh
automatically — the install doesn't wire anything explicit.

When the refresh succeeds, the new token is written back to **the
shared `ConnectedAccount` row**, so every kind under it (Gmail,
Calendar, future Google Drive) sees the new token on its next call.

## Teardown

1. `proposal.state = 'revoked'` + transition entry.
2. `CalendarProvider.is_active = False`.
3. Do **not** delete the `ConnectedAccount` automatically — if Gmail
   or another kind under the same Google identity is still active,
   it needs the row. Cleanup is manual via the admin UI.
4. To force-revoke the OAuth grant: `POST
   https://oauth2.googleapis.com/revoke?token=<refresh_token>` —
   this kills the grant for **all** kinds sharing the same
   `ConnectedAccount`. Operators should confirm scope before doing
   this.

## Cross-references

- Plan: [`docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`](../plans/AGENT_SELF_INTEGRATION_PLAN.md) → PR #14
- Sibling runbooks:
  [`docs/runbooks/DISCORD_AGENT_INSTALL.md`](./DISCORD_AGENT_INSTALL.md),
  [`docs/runbooks/LINEAR_AGENT_INSTALL.md`](./LINEAR_AGENT_INSTALL.md)
- Calendar kind descriptor: [`imports/packages/platform/system/provider_kinds/calendar.yaml`](../../imports/packages/platform/system/provider_kinds/calendar.yaml) (`integration_self` block)
- OAuth config: [`modules/services/integration_oauth_service.py`](../../modules/services/integration_oauth_service.py) (`INTEGRATION_OAUTH_CONFIGS["google_calendar"]`)
- Co-write runner: [`modules/services/co_write_runner.py`](../../modules/services/co_write_runner.py) (PR #13a)
- ConnectedAccount model: [`modules._models_core.ConnectedAccount`](../../modules/_models_core.py)
- Refresh service: [`modules/services/agent_oauth_token_service.py`](../../modules/services/agent_oauth_token_service.py)
