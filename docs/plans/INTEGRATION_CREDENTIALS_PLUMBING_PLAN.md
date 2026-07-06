# Phase 1 Integration Credentials Plumbing Plan

> **Status:** DRAFT — ready for execution.
> **Effort:** ~4 hours focused work. Three PRs.
> **Owner:** TBD.
> **Prereq merges:** PR #653 (display_name fix) + PR #654 (alembic migration).
> **Authoring context:** Executed by a future Claude session running in a
> web-browser environment against the main checkout (not a worktree).
> Self-contained — assumes only the merged state of `main`, no prior
> conversation context.

## What this fixes

The Phase 1 `integration_self` MCP server runs an install ceremony for
external systems (Discord, Slack, Linear, Google Calendar, etc.). At
runtime it asks `UnifiedCredentialService` for per-provider OAuth
client credentials via well-known secret keys
(`integration:{provider_name}:client_id`, `:client_secret`, etc.).

The seed-time importer at
[`modules/import_api_keys.py:_import_integration_oauth_credentials`](../../modules/import_api_keys.py)
already routes some `api_keys.yaml` blocks to those secret keys at
reset/seed time. **Three real gaps block end-to-end Phase 1 launch:**

1. The importer does not know about `slack` — PR #16 added
   `INTEGRATION_OAUTH_CONFIGS["slack"]` but no seed-time path exists.
2. The importer does not know about `discord_bot` — PR #9 added the
   OAuth config but Discord's non-standard shape (bot_token +
   public_key, not client_id + client_secret) was never wired in.
3. The live `config/api_keys.yaml` has zero Phase 1 integration
   blocks. Even the six providers the importer already supports
   (`google_calendar`, `google_mail`, `outlook_calendar`,
   `microsoft_mail`, `linear`, `jira`, `github_issues`) produce
   "skipped (placeholder or missing)" log lines at every reset.

After this plan:

- Every Phase 1 install kind has a seed-time path through
  `api_keys.yaml`.
- `api_keys_template.yaml` documents the exact shape for every
  provider, with portal URLs + which Phase 1 runbook each block
  unlocks.
- An operator who supplies the right values at seed time gets a
  working install ceremony with no further configuration.

## Current state (verified against main as of 2026-06-06)

### What the importer already handles

The `integration_configs` dict at
`modules/import_api_keys.py:1197-1240` covers seven providers, all
using the same shape:

```yaml
<provider_block>:
  client_id: <value>
  client_secret: <value>
  # optional pre-authorized tokens:
  access_token: <optional>
  refresh_token: <optional>
```

Storage:
- `integration:{provider_name}:client_id`
- `integration:{provider_name}:client_secret`
- `oauth_token:{provider_name}:access_token` (if pre-auth supplied)
- `oauth_token:{provider_name}:refresh_token` (if pre-auth supplied)

All written to the **admin ecosystem** so the cascade (admin →
tenant) makes them available platform-wide unless a tenant overrides.

### What's missing

| Provider | Importer entry | api_keys.yaml block | Storage shape needed |
|---|---|---|---|
| `google_calendar` | ✅ | ❌ missing | client_id, client_secret |
| `google_mail` | ✅ (shares with google_calendar) | ❌ missing | (inherited) |
| `outlook_calendar` | ✅ | ❌ missing | client_id, client_secret |
| `microsoft_mail` | ✅ (shares with outlook_calendar) | ❌ missing | (inherited) |
| `linear` | ✅ | ❌ missing | client_id, client_secret |
| `jira` | ✅ | ❌ missing | client_id, client_secret |
| `github_issues` | ✅ | ❌ missing | client_id, client_secret |
| **`slack`** | ❌ missing | ❌ missing | client_id, client_secret, **signing_secret** |
| **`discord_bot`** | ❌ missing | ❌ missing | **application_id, bot_token, public_key** (no OAuth code-exchange) |

## Architecture decisions

### Decision A — Platform-level vs tenant-level credentials

**Decision:** api_keys.yaml seeds **platform-level** credentials on
the admin ecosystem. Tenants without their own app inherit via
cascade. Tenants who bring their own app override via
`store_integration_credential` (Phase 1 PR #8 ceremony).

**Rationale:** Mirrors how `linear` / `jira` / etc. work today. Keeps
the operator's setup story to "edit one file, run one reset." Tenants
that need per-app isolation (e.g. an enterprise Slack workspace) go
through the agent install ceremony with their own values.

### Decision B — Discord's non-OAuth shape

Discord bot installs are **not standard OAuth 2.0 code exchange**.
The operator clicks the authorize URL → Discord redirects with
`?guild_id=...&permissions=...` (no `code` parameter, no token
exchange). The bot's authentication is the `bot_token`, which lives
on the Discord application (developer portal) and is constant across
all guilds the bot is invited into.

**Storage keys for Discord:**
- `integration:discord_bot:client_id` — Discord's `application_id`
  (used to build the install URL via the existing OAuth config's
  `authorization_endpoint`)
- `integration:discord_bot:bot_token` — for outbound API calls as
  the bot
- `integration:discord_bot:public_key` — Ed25519 public key, for
  verifying inbound interaction webhook signatures

**Rationale:** Discord lets the application_id serve as the OAuth
client_id for the install-URL machinery. Adding bot_token +
public_key as siblings keeps the storage-key shape parallel to
Slack (which also has three keys: client_id + client_secret +
signing_secret).

### Decision C — Slack's third key

Slack's Events API verifies webhook payloads via an HMAC-SHA256
signature using the app's **signing_secret**. This is distinct from
the bot OAuth token (which is per-workspace) and the client_secret
(which authorizes the OAuth code-exchange).

**Storage keys for Slack:**
- `integration:slack:client_id`
- `integration:slack:client_secret`
- `integration:slack:signing_secret`

**Rationale:** Without `signing_secret` the inbound event path
can't verify Slack's signature → every incoming event would be
rejected → the install ceremony's
`verify_install` smoke step (PR #11) for inbound routing would
never go green.

### Decision D — Backward compatibility

The importer's existing seven providers are not modified. The
extension is additive — new entries in `integration_configs` dict +
a per-provider `extra_keys` list for slack signing_secret / discord
bot_token + public_key. Blocks not present in api_keys.yaml continue
to log "skipped (placeholder or missing)" with no behavioral change.

## PR sequence

Three independent PRs. Each revertable on its own.

| # | Title | Touches | Lines | Depends on |
|---|---|---|---|---|
| **α** | `feat(import): extend integration OAuth importer for Slack + Discord` | `modules/import_api_keys.py` + new unit tests | ~150 | — |
| **β** | `chore(config): document Phase 1 integration blocks in api_keys_template` | `config/api_keys_template.yaml` + `config/README.md` | ~120 | — |
| **γ** | `docs(integration-self): operator setup guide for integration credentials` | `docs/runbooks/INTEGRATION_CREDENTIALS_SETUP.md` + cross-links from existing runbooks | ~200 | α, β (cross-references their shapes) |

PR α can ship before PR β — it's idempotent against an absent block.
PR β can ship before PR α — placeholder entries are skipped. PR γ
should ship last so it can cross-reference the final shapes.

## PR α — Importer extension

### Files to change

1. **`modules/import_api_keys.py`** — extend
   `_import_integration_oauth_credentials` (line 1177).

   **Edit 1**: add Slack + Discord entries to `integration_configs`
   dict (after line 1239, before `}` on line 1240):

   ```python
   'slack': {
       'provider_type': 'communication',
       'provider_name': 'slack',
       'config_keys': ['slack'],
       'token_config_key': 'slack',
       # Slack has a third shared secret (signing_secret for
       # Events API webhook verification) beyond the standard
       # client_id / client_secret pair.
       'extra_secrets': ['signing_secret'],
   },
   'discord_bot': {
       'provider_type': 'communication',
       'provider_name': 'discord_bot',
       'config_keys': ['discord_bot', 'discord'],
       'token_config_key': 'discord_bot',
       # Discord install is NOT standard OAuth code-exchange.
       # ``application_id`` serves as the OAuth client_id; there
       # is no client_secret. The bot_token + public_key sit
       # under the same provider namespace as siblings.
       'shape': 'bot_install',
       'extra_secrets': ['bot_token', 'public_key', 'application_id'],
   },
   ```

   **Edit 2**: refactor the credential-write block (currently lines
   1267-1301) to handle the new `shape` and `extra_secrets`
   keys:

   - If `shape == 'bot_install'`: skip the standard
     client_id/client_secret check. Iterate `extra_secrets`,
     reading each from `integration_config` and writing under
     `integration:{provider_name}:{secret_name}` keys.
     `application_id` from the YAML maps to
     `integration:discord_bot:client_id` for OAuth URL building
     compatibility (since the existing OAuth machinery looks up
     `client_id`).
   - Otherwise (default OAuth shape): keep current behavior for
     client_id + client_secret, then ALSO iterate `extra_secrets`
     (if any) and write each under
     `integration:{provider_name}:{secret_name}`.

   Skeleton (drop-in for the relevant section):

   ```python
   shape = integration_info.get('shape', 'oauth_code_exchange')
   extra_secrets = integration_info.get('extra_secrets', [])

   if shape == 'bot_install':
       # Discord-style: no client_secret, no code exchange.
       # ``application_id`` is what Discord calls the client_id
       # for OAuth URL building; we map it onto the standard
       # client_id key so the existing OAuth config machinery
       # finds it.
       application_id = integration_config.get('application_id')
       if application_id and application_id != 'placeholder':
           credential_service.provider.store_secret(
               key=f"integration:{provider_name}:client_id",
               value=application_id,
               metadata={'integration': provider_name, 'credential_type': 'application_id'},
           )
           imported.append({
               'integration': provider_name,
               'provider_type': provider_type,
               'credentials': 'application_id',
           })
       else:
           results['skipped'].append(f"{provider_name} application_id (placeholder or missing)")
   else:
       # Existing client_id + client_secret path — unchanged.
       client_id = integration_config.get('client_id')
       client_secret = integration_config.get('client_secret')
       if client_id and client_id != 'placeholder' and client_secret and client_secret != 'placeholder':
           # ... existing two store_secret calls ...
       else:
           results['skipped'].append(f"{provider_name} OAuth client (placeholder or missing)")

   # Extra named secrets (Slack signing_secret, Discord bot_token + public_key).
   for secret_name in extra_secrets:
       if secret_name == 'application_id':
           continue  # Already handled above for bot_install shape.
       secret_value = integration_config.get(secret_name)
       if secret_value and secret_value != 'placeholder':
           credential_service.provider.store_secret(
               key=f"integration:{provider_name}:{secret_name}",
               value=secret_value,
               metadata={'integration': provider_name, 'credential_type': secret_name},
           )
           results['imported'].append(f"{provider_name} {secret_name}")
       else:
           results['skipped'].append(f"{provider_name} {secret_name} (placeholder or missing)")
   ```

2. **`tests/unit/import_api_keys/test_integration_oauth_import.py`**
   (new file) — three test cases:

   - `test_slack_block_writes_three_keys` — supply a `slack:` block
     with non-placeholder values; assert three
     `integration:slack:*` keys land in the mocked secrets
     provider.
   - `test_discord_bot_block_writes_application_id_as_client_id` —
     supply `discord_bot:` block with `application_id` +
     `bot_token` + `public_key`; assert
     `integration:discord_bot:client_id` (=application_id) +
     `:bot_token` + `:public_key` written, no `:client_secret`.
   - `test_placeholder_values_skipped` — supply block with
     `placeholder` for every value; assert no `store_secret`
     calls.

### Verification

```bash
docker exec laborforge-dev-api-1 pytest \
    tests/unit/import_api_keys/test_integration_oauth_import.py \
    -v --tb=short
```

Then a manual round-trip check after seed:

```python
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from sqlalchemy import text
db = SessionLocal()
rows = db.execute(text(
    \"SELECT ecosystem_id, secret_key FROM ecosystem_secrets \"
    \"WHERE secret_key LIKE 'integration:%' \"
    \"ORDER BY secret_key\"
)).fetchall()
for r in rows: print(f'  {r.secret_key}')
"
```

Expected after a seed where api_keys.yaml has `slack:` +
`discord_bot:` blocks with real values:

```
integration:discord_bot:application_id  (or :client_id depending on shape)
integration:discord_bot:bot_token
integration:discord_bot:public_key
integration:slack:client_id
integration:slack:client_secret
integration:slack:signing_secret
```

## PR β — `api_keys_template.yaml` population

### Files to change

1. **`config/api_keys_template.yaml`** — add a new section near the
   top, after the LLM provider blocks. Use the exact shape the
   importer expects.

   ```yaml
   # ──────────────────────────────────────────────────────────────────
   # Integration OAuth client credentials
   #
   # These power the Phase 1 integration_self install ceremony
   # (docs/plans/AGENT_SELF_INTEGRATION_PLAN.md).  Each block is
   # OPTIONAL — leaving a block out (or values as ``placeholder``)
   # skips that provider at seed time and the install ceremony will
   # refuse to run for that provider until credentials are supplied
   # at runtime via the store_integration_credential MCP tool.
   #
   # All values land on the ADMIN ecosystem at seed time. Tenants
   # inherit via cascade unless they override per-tenant.
   # ──────────────────────────────────────────────────────────────────

   # --- Google Calendar / Gmail ---------------------------------------
   # Same OAuth client serves both Google Calendar and Gmail.
   # Get from: https://console.cloud.google.com/apis/credentials
   # Redirect URI: https://<your-domain>/auth/integration-callback
   # Unlocks: docs/runbooks/GOOGLE_CALENDAR_AGENT_INSTALL.md
   google_calendar:
     client_id: placeholder
     client_secret: placeholder

   # --- Microsoft Outlook / Mail -------------------------------------
   # Same OAuth client serves both Outlook Calendar and Mail.
   # Get from: https://entra.microsoft.com (App registrations)
   # Redirect URI: https://<your-domain>/auth/integration-callback
   outlook_calendar:
     client_id: placeholder
     client_secret: placeholder

   # --- Linear -------------------------------------------------------
   # Get from: https://linear.app/settings/api/applications
   # Redirect URI: https://<your-domain>/auth/integration-callback
   # Unlocks: docs/runbooks/LINEAR_AGENT_INSTALL.md
   linear:
     client_id: placeholder
     client_secret: placeholder

   # --- Jira ---------------------------------------------------------
   # Get from: https://developer.atlassian.com/console/myapps/
   jira:
     client_id: placeholder
     client_secret: placeholder

   # --- GitHub Issues ------------------------------------------------
   # Get from: https://github.com/settings/developers (OAuth Apps)
   github_issues:
     client_id: placeholder
     client_secret: placeholder

   # --- Slack --------------------------------------------------------
   # Get from: https://api.slack.com/apps (your app → Basic Information)
   # Redirect URI: https://<your-domain>/auth/integration-callback
   # Bot scopes must match INTEGRATION_OAUTH_CONFIGS["slack"].default_scopes:
   #   app_mentions:read, channels:read, channels:history, chat:write,
   #   chat:write.public, commands, im:history, im:read, im:write,
   #   users:read
   # Unlocks: docs/runbooks/SLACK_AGENT_INSTALL.md
   slack:
     client_id: placeholder
     client_secret: placeholder
     # Signing secret (NOT client_secret) — for inbound Events API
     # webhook signature verification.
     signing_secret: placeholder

   # --- Discord ------------------------------------------------------
   # Get from: https://discord.com/developers/applications
   #   - General Information → Application ID
   #   - Bot → Reset Token (bot_token)
   #   - General Information → Public Key
   # NOT a standard OAuth code-exchange flow — no client_secret.
   # Unlocks: docs/runbooks/DISCORD_AGENT_INSTALL.md
   discord_bot:
     application_id: placeholder
     bot_token: placeholder
     # Ed25519 public key (hex) for verifying inbound interaction
     # webhook signatures.
     public_key: placeholder
   ```

2. **`config/README.md`** — add a paragraph pointing operators at
   the new integration section + cross-reference to
   `INTEGRATION_CREDENTIALS_SETUP.md` (PR γ).

### Verification

```bash
docker exec laborforge-dev-api-1 python -c "
import yaml
with open('/app/config/api_keys_template.yaml') as f:
    cfg = yaml.safe_load(f)
expected = {'google_calendar', 'outlook_calendar', 'linear', 'jira',
            'github_issues', 'slack', 'discord_bot'}
present = set(cfg) & expected
missing = expected - present
assert not missing, f'missing integration blocks in template: {missing}'
print(f'all {len(expected)} integration blocks present')
"
```

## PR γ — Operator setup guide

### File to create

**`docs/runbooks/INTEGRATION_CREDENTIALS_SETUP.md`** — operator-facing
doc tying together:

- Pre-flight checklist (developer-portal accounts for each provider).
- Per-provider section with: portal URL, exact fields to copy, the
  `api_keys.yaml` block shape, what runbook the values unlock.
- The seed → runtime flow diagram showing `api_keys.yaml` →
  `import_api_keys.py` → `ecosystem_secrets` →
  `IntegrationOAuthService._get_client_credentials` → install
  ceremony.
- Per-tenant override path: when a tenant brings their own app, use
  `store_integration_credential` directly (the Phase 1 PR #8 tool)
  instead of editing `api_keys.yaml`.
- Troubleshooting:
  - "Why is provider X still saying needs_auth after I added the
    block?" → Did you reset/seed? Did values still say
    `placeholder`? Check the `import_api_keys` logs at seed time
    for "skipped" lines.
  - "I changed `api_keys.yaml` and reset but nothing changed" →
    Verify the file got bind-mounted into the container at
    `/app/config/api_keys.yaml`. Verify there's no syntax error
    (the importer log lines should show "Loaded API keys config
    from ...").
  - "Where does the bot_token actually get USED?" → Cross-link to
    `IntegrationOAuthService` lookup code paths.

### Updates to existing runbooks

Add a banner at the top of each of these runbooks pointing at the
new setup guide:

- `docs/runbooks/DISCORD_AGENT_INSTALL.md`
- `docs/runbooks/SLACK_AGENT_INSTALL.md`
- `docs/runbooks/LINEAR_AGENT_INSTALL.md`
- `docs/runbooks/GOOGLE_CALENDAR_AGENT_INSTALL.md`
- `docs/runbooks/INTEGRATION_INSTALLS_OVERVIEW.md`

Format:

```markdown
> **Before you start:** make sure
> [`INTEGRATION_CREDENTIALS_SETUP.md`](./INTEGRATION_CREDENTIALS_SETUP.md)
> is followed — without the provider's OAuth client credentials in
> `config/api_keys.yaml`, the install ceremony's
> `initiate_oauth` call will fail with "client_id not found in
> ecosystem secrets."
```

## Testing strategy

### Unit tests (PR α)

Per the "Verification" block above — three cases covering Slack
shape, Discord bot_install shape, and placeholder skip behavior.
All mock `UnifiedCredentialService.provider.store_secret` to avoid
DB access; no live DB needed.

```bash
docker exec laborforge-dev-api-1 pytest \
    tests/unit/import_api_keys/test_integration_oauth_import.py \
    -v --tb=short
```

### Round-trip test (after seed)

Once all three PRs land + `api_keys.yaml` is populated with at
least one real provider's values + `lf` reset has run, the
expected state is:

```sql
SELECT ecosystem_id, secret_key
FROM ecosystem_secrets
WHERE secret_key LIKE 'integration:%'
ORDER BY secret_key;
```

For a fully populated api_keys.yaml: 18 rows total (3 keys × 2
discord shape providers + 2 keys × 6 standard OAuth providers).
For a partial population (e.g. only Google Calendar): 2 rows.

### End-to-end install (the "big test")

After credentials land + PRs #653 + #654 + this plan all merge,
walk the cheapest end-to-end install (Discord — bot-token paste,
no OAuth roundtrip):

```bash
# From the integration_self MCP server tool call sequence:
1. propose_integration_install(kind=communication, provider_name=discord, ...)
2. accept_invite(proposal_id, invite_token=<int_*>)
3. store_integration_credential(proposal_id, credentials={bot_token, application_public_key})
   # NOTE: with api_keys.yaml populated, this step is OPTIONAL — the
   # ceremony falls back to the admin-ecosystem-stored values.
4. initiate_oauth(proposal_id) → returns Discord authorize URL
5. (operator clicks URL, picks guild, authorizes bot)
6. complete_oauth(proposal_id, callback_url=...)
7. bind_self_to_channel(proposal_id, channel_id=<discord channel>)
8. verify_install(proposal_id)
   → expect: state='active', steps_run=[provider_health,
     slash_command_sync] both ok
```

Success criteria:
- `/ping` command appears in the Discord test guild after step 8.
- `SELECT state FROM integration_proposals WHERE id=...` returns
  `'active'`.

## Cross-references

- Phase 1 master plan: [`AGENT_SELF_INTEGRATION_PLAN.md`](./AGENT_SELF_INTEGRATION_PLAN.md)
- Per-provider runbooks: [`docs/runbooks/INTEGRATION_INSTALLS_OVERVIEW.md`](../runbooks/INTEGRATION_INSTALLS_OVERVIEW.md)
- Existing importer: [`modules/import_api_keys.py`](../../modules/import_api_keys.py)
- OAuth config registry: [`modules/services/integration_oauth_service.py`](../../modules/services/integration_oauth_service.py) (`INTEGRATION_OAUTH_CONFIGS`)
- Credential lookup path: `IntegrationOAuthService._get_client_credentials` in the same file
- Runtime store: [`modules/services/credential_service.py`](../../modules/services/credential_service.py) (`UnifiedCredentialService`)
- Architecture: [`docs/architecture/CREDENTIAL_ARCHITECTURE.md`](../architecture/CREDENTIAL_ARCHITECTURE.md)

## Out of scope (deliberate)

- **Per-tenant credential UI.** Operators edit `api_keys.yaml` for
  platform-level defaults; per-tenant overrides happen via the
  install ceremony's `store_integration_credential` tool.
  An admin UI for managing per-tenant credentials directly is a
  separate concern.
- **Credential rotation automation.** The existing
  `credential_rotation_service.py` handles OAuth token refresh.
  Periodic rotation of CLIENT secrets is outside Phase 1.
- **Encrypted-at-rest checks for api_keys.yaml itself.** The file is
  gitignored + bind-mounted into the container; further hardening
  (e.g. SOPS, age encryption) is a separate decision.
- **Multi-region / multi-environment apps.** A single Slack/Discord
  app per platform deployment is assumed. Multi-region installs
  with per-region OAuth clients would need
  `integration_configs` to grow a region key — defer until needed.
- **Backfilling existing ConnectedAccount rows.** The two
  ConnectedAccount rows already in ecosystem 4
  (buddy@laborforge.io + eidolon.eric@gmail.com) are left alone;
  this plan only adds the seed-time path for future installs.

## Rollback plan

Each PR is revertable on its own.

- **PR α revert:** importer goes back to handling only the original
  seven providers. `api_keys.yaml` blocks for slack / discord_bot
  log "skipped" again.
- **PR β revert:** `api_keys_template.yaml` returns to its previous
  state. Live `api_keys.yaml` (which is gitignored) is unaffected.
  Any operator who populated values keeps them.
- **PR γ revert:** the operator guide disappears + the banners
  vanish from the runbooks. Functional behavior unchanged.

## Execution checklist (for the browser session)

- [ ] Pull latest main; verify PR #653 + PR #654 are merged.
- [ ] Run `docker exec laborforge-dev-api-1 alembic upgrade head`
      to apply PR #654's migration.
- [ ] Branch `claude/integration-creds-importer` off main → PR α
      changes + tests → commit → push → open PR.
- [ ] Branch `claude/integration-creds-template` off main → PR β
      changes → commit → push → open PR.
- [ ] After PR α + β merge: branch
      `claude/integration-creds-setup-guide` off main → PR γ →
      commit → push → open PR.
- [ ] When all three merge: pick one provider (recommend Discord —
      cheapest e2e), supply real values in
      `C:/Dev/Code/laborforge/config/api_keys.yaml`, run `lf`
      reset/seed, walk the Discord runbook end-to-end.
- [ ] Report back: state of proposal after `verify_install`,
      whether `/ping` appears in the test guild, any drift from
      the plan.

Plan reference: `docs/plans/AGENT_SELF_INTEGRATION_PLAN.md` §"Phase 1
PR sequence" — this plan closes the last gap between code-merged
Phase 1 and operator-ready Phase 1.
