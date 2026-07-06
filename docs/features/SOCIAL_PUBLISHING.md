# Outbound Social Publishing (Syndication)

LaborForge can syndicate **public** social posts out to third-party networks
(Mastodon today; X/Twitter, LinkedIn, Meta as connected apps land). It is a
pluggable provider layer — a structural sibling of `communication_providers`
(chat) and `campaign_providers` (issue trackers).

## The internal ↔ external model

Syndication mirrors the platform's existing "internal vs external" convention,
the same seam the fediverse already uses:

- **`SocialPost.visibility`** (`private` | `ecosystem` | `public`) governs the
  *internal* audience.
- Only **`public`** posts may leave the tenant and be syndicated to an external
  network. This is the identical gate the ActivityPub path enforces via
  `SocialPost.ap_published`.
- **`SocialPost.syndication_intent`** (JSONB) decouples "public internally" from
  "which networks": `{"targets": ["mastodon", "twitter"]}`. Empty/absent = fan
  out to every connected account (standing auto-syndicate, like
  `agent.ap_auto_publish_posts`).

## Architecture

| Piece | Location |
|-------|----------|
| Provider ABC + dataclasses | `modules/social_publishing/base.py` |
| Factory (resolves account + encrypted token) | `modules/social_publishing/factory.py` |
| Mastodon reference provider | `modules/social_publishing/mastodon.py` |
| Per-platform limits + visibility map | `modules/social_publishing/constants.py` |
| Connected-account model | `modules/models/social_publishing.py` → `SocialPublishingAccount` |
| Per-(post, account) delivery ledger | `modules/models/social_publishing.py` → `SocialSyndication` |
| Fan-out task | `modules/tasks/social_syndication_tasks.py` → `syndicate_post` |
| Trigger (on public post create) | `modules/mcp_servers/social/server.py` |

When a public post is created, `syndicate_post` fans it out to the ecosystem's
active `SocialPublishingAccount`s, publishes via the provider, and records a
`SocialSyndication` row per account (idempotent + retryable). The task no-ops
when no accounts are connected.

## Credentials

The access token **never** lives in the account row or its `provider_config`
JSONB. It is stored encrypted in the `UnifiedCredentialService` store under the
key the factory reads back:

- ecosystem-level account → `oauth:social:{provider}` (stored as `social:{provider}`)
- agent-scoped account → `oauth:social:{provider}:agent:{id}`

The account row holds only non-secret config (`instance_url`, `handle`).

## Connecting a Mastodon account

1. On your Mastodon server: **Preferences → Development → New application**.
2. **Scopes**: `read:accounts` + `write:statuses` (add `write:media` for images).
   Leave the redirect URI at its `urn:ietf:wg:oauth:2.0:oob` default — we use the
   app's own access token, not an interactive OAuth flow.
3. Submit, then copy **"Your access token"** (not the client key/secret).
4. Provide the token + your instance URL (see seeding below), or wire it at
   runtime via `store_oauth_tokens("social:mastodon", <token>)` + a
   `SocialPublishingAccount` row.

## Seeding from `config/api_keys.yaml` (works from reset)

Runtime rows + tokens are wiped by `lf reset`. To make a connected account
**survive resets**, declare it in `config/api_keys.yaml` (gitignored). On every
reset/seed, `import_api_keys_from_config()` re-creates the account row and
re-stores the token encrypted:

```yaml
social_publishing:
  accounts:
    - ecosystem: admin                        # ecosystem slug that owns the account
      provider: mastodon
      instance_url: "https://mastodon.social"
      handle: "@laborforge"
      access_token: "<your mastodon access token>"   # "placeholder" = skipped
      scopes: "read:accounts write:statuses"
      is_default: true
      # agent_id: 5                            # optional: agent-scoped (omit = ecosystem-level)
```

Schema reference lives in `config/api_keys_template.yaml`. Accounts whose
`access_token` is `placeholder`/missing are skipped, so the template ships
inert. The importer stores the token via `UnifiedCredentialService` and upserts
the `SocialPublishingAccount` row with `verification_status=verified` — no
network call at seed time.

**Security:** `config/api_keys.yaml` is gitignored and must never be committed.
The token is only ever written to the encrypted `ecosystem_secrets` store; it is
never placed in the account row, logs, or the public integrations audit.

## Console visibility

Connected social accounts appear in the Console **Integrations** view (domain
`social`), fed by `GET /api/public/integrations-audit`. That endpoint is public
and scrubbed — it reports only `provider_name` + `is_active`, never the token or
`provider_config`.

## Next wave (OAuth networks)

X/Twitter, LinkedIn, and Meta each need a developer app the operator provisions
(client id/secret + a redirect/callback). Once provisioned, each is a single
provider file (`modules/social_publishing/<network>.py`) + one factory
registration line, storing tokens under `oauth:social:{provider}` exactly like
Mastodon. Mastodon needs no app — just a token.
