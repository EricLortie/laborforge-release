# Credential Architecture

> The single-source-of-truth for how secrets, credentials, and signing
> keys work in LaborForge. If you're reading another doc that
> contradicts this one, this one wins — please open a PR to fix the
> other one.

## Audience and scope

This document is for:

- New contributors trying to add a feature that reads a credential
- Operators preparing a deployment
- Reviewers auditing a PR that touches secrets

It covers: where secrets live, how they're resolved, which container
needs which env var, and the rules that prevent cross-tenant leakage.

It does NOT cover: how individual provider APIs work (LLM, voice, etc.)
— that's the provider's documentation.

## TL;DR

- **One process holds the master decryption key:** the `api` container,
  via `APP_SECRET`. Workers and `celery-beat` also hold it because they
  do encryption work directly.
- **Every other container** (MCP servers, livekit-agents, voice
  sidecar) **proxies** credential reads through the api container via
  `SECRETS_PROVIDER=http`. They do not need `APP_SECRET`.
- **API keys for external providers** (OpenAI, Anthropic, Brave, etc.)
  live in `ecosystem_secrets` (Postgres table, Fernet-encrypted).
  `config/api_keys.yaml` is the **seed-time** source — edits there do
  not take effect until the next reset.
- **Trust domains have names.** Three of the secret env vars (`APP_SECRET`,
  `AUTH_SECRET`, `INTERNAL_SERVICE_JWT_SECRET`) protect distinct trust
  domains. See [the trust-domain table](#trust-domain-table) below — never
  share keys across domains in production.
- **Tenant isolation is enforced:** tenant ecosystems (`is_platform=False`)
  can never read another tenant's secrets. Platform ecosystems (admin,
  brand, public, etc.) cascade up to admin on misses.

## The picture

```
                  ┌────────────────────────────────────────────┐
                  │   api container (holds APP_SECRET)         │
                  │   ┌─────────────────────────────────────┐  │
                  │   │ UnifiedCredentialService            │  │
                  │   │  └─ SecretsProviderFactory          │  │
                  │   │      └─ DatabaseSecretsProvider     │  │
                  │   │          └─ Fernet(APP_SECRET) ──┐  │  │
                  │   └──────────────────────────────────┼──┘  │
                  │                                      │     │
                  │            ┌─────────────────────────▼──┐  │
                  │            │ ecosystem_secrets (Postgres)│  │
                  │            │ Fernet-encrypted ciphertext │  │
                  │            └────────────────▲────────────┘  │
                  │                             │              │
                  │ ┌───────────────────────────┴────────────┐ │
                  │ │ /api/internal/credentials/secret       │ │
                  │ │  (JWT-authed; INTERNAL_SERVICE_JWT_SECRET │ │
                  │ │   verification)                        │ │
                  │ └────────────────▲───────────────────────┘ │
                  └──────────────────┼─────────────────────────┘
                                     │ HTTPS + signed JWT
            ┌────────────────────────┼────────────────────────┐
            │                        │                        │
            ▼                        ▼                        ▼
   ┌────────────────┐      ┌────────────────┐      ┌────────────────┐
   │ mcp-search     │      │ mcp-content    │      │ livekit-agents │
   │ HTTPSecrets-   │      │ HTTPSecrets-   │      │ HTTPSecrets-   │
   │ Provider       │      │ Provider       │      │ Provider       │
   │ (no APP_SECRET)│      │ (no APP_SECRET)│      │ (no APP_SECRET)│
   └────────────────┘      └────────────────┘      └────────────────┘
```

The same pattern repeats for every MCP server (46 of them). Each one
runs `SECRETS_PROVIDER=http` (set by the shared compose anchor) and
fetches decrypted secrets over HTTPS from the api container. Only one
process in the cluster needs to know how to decrypt the master store.

## The four storage layers

### 1. File: `config/api_keys.yaml` — seed-time only

- **What it is:** A gitignored YAML file with platform-wide and
  per-ecosystem credential overrides.
- **When it's read:** Only by `modules/import_api_keys.py` during
  database seeding (called from the reset/seed flows).
- **When it's NOT read:** At runtime. **Editing this file does nothing
  until the next seed/reset run.**
- **What seeding does:** Calls `UnifiedCredentialService.set_provider_api_key()`
  which writes Fernet-encrypted ciphertext into `ecosystem_secrets`.
- **Format:** See the embedded comment block in
  [`imports/packages/platform/ecosystems/admin/api_keys.yaml`](../../imports/packages/platform/ecosystems/admin/api_keys.yaml) —
  that's the canonical file-format reference.

If your platform isn't picking up a key change you made, the answer is
almost always "rerun the seed."

### 2. Database: `ecosystem_secrets` table — canonical runtime store

- **What it is:** Postgres table holding Fernet-encrypted secret
  ciphertext, keyed by `(ecosystem_id, secret_key)`.
- **Key namespace:** Hierarchical, colon-separated:
  - `api:<provider>:api_key` — provider API keys (`api:openai:api_key`,
    `api:brave:api_key`, …)
  - `api:<provider>:endpoint` — custom base URLs
  - `api:<provider>:config` — provider-specific extra config (JSON)
  - `tool:<tool>:<credential>` — per-tool credentials
  - `mcp:<server_id>:<credential>` — per-MCP-instance credentials
  - `oauth:<provider>:<token_type>` — OAuth tokens
  - `system:<component>:<secret>` — system-internal secrets
  - `cred:<namespace>:<identifier>` — **shape-validated credentials**
    (newer). Used for non-API-key credential types: username/password
    for UI-driven logins, captured session cookies for resumed browser
    sessions, persistent-browser-profile pointers. See
    [Credential shapes](#credential-shapes) below.
- **Who can write:** `UnifiedCredentialService.set_provider_api_key()`
  and friends — always via the service, never directly. The service
  invalidates the cache and emits audit events on writes.
- **Encryption:** Fernet with a key derived from `APP_SECRET` via
  PBKDF2-HMAC-SHA256 (600,000 iterations). Implemented in
  [`modules/encryption.py:get_encryption_key()`](../../modules/encryption.py).
- **Tenant isolation:** Enforced by ORM `ecosystem_id` filters AND
  Postgres RLS policies (enabled in migration `7a1e9c0b2d4f`). See
  [MEMORY_LAUNCH_CHECKLIST.md](MEMORY_LAUNCH_CHECKLIST.md) for the
  database roles (`laborforge_app` vs `laborforge_admin`).

### 3. Cache: Redis L1 — separately encrypted

- **What it is:** A short-TTL cache of decrypted credentials in Redis,
  used to avoid hitting Postgres on every credential lookup.
- **Why a separate encryption layer:** Defense in depth. A Redis dump
  alone reveals nothing — values are Fernet-encrypted again with a
  cache-specific key.
- **Cache encryption key:** Derived from `CREDENTIAL_CACHE_ENCRYPTION_KEY`
  (preferred) or `APP_SECRET` (fallback). See
  [`modules/services/credential_cache_encryption.py`](../../modules/services/credential_cache_encryption.py).
- **Invalidation:** Automatic on writes through `UnifiedCredentialService`;
  also invalidated by background expiration sweeps.

### 4. Environment variables — operator surface

- **What they are:** Process-level env vars set via `docker/.env` or
  the deployment's secret manager.
- **What's in them:** Keys that the application code itself needs to
  function — encryption keys, JWT signing keys, OAuth client secrets,
  etc. **Not** external provider API keys (those live in
  `ecosystem_secrets`).
- **Authoritative list:** See [the trust-domain table](#trust-domain-table)
  below. `docker/env.template` is the operator-facing template.

## Resolution path

When code calls `UnifiedCredentialService.get_provider_api_key('brave')`
for an ecosystem, this is the sequence:

```
1. L1 cache (Redis)
   ├─ hit → decrypt with cache key → return
   └─ miss → continue

2. Ecosystem-specific DB row
   ├─ found → decrypt with APP_SECRET-derived key → cache → return
   └─ not found → continue

3. Admin cascade (only if ecosystem is_platform=True)
   ├─ admin ecosystem has it → decrypt → cache → return
   └─ not found → continue

4. Environment variable fallback
   ├─ env var present → return
   └─ not present → return None
```

**Tenant ecosystems** (the actual customer ecosystems, with
`is_platform=False`) **skip step 3 entirely** — they never cascade
to admin. This is the multi-tenant isolation guarantee.

Implementation: [`modules/services/credential_service.py`](../../modules/services/credential_service.py),
specifically `_get_with_cascade()` and `_is_platform_ecosystem()`.

## Provider backends

The factory routes to different backends depending on environment:

| Backend | Used by | When |
|---------|---------|------|
| `database` | All tenant ecosystems, always. Platform ecosystems when `SECRETS_PROVIDER=database` (the dev default). | Local dev; production environments that want to keep secrets in Postgres. |
| `http` | Every MCP container, livekit-agents, voice sidecar. | Always — these processes proxy through api to avoid holding `APP_SECRET`. |
| `gcp` | Platform ecosystems when `SECRETS_PROVIDER=gcp`. | Production deployments on GCP. Reads from Google Secret Manager. |
| `aws` | Platform ecosystems when `SECRETS_PROVIDER=aws`. | Production deployments on AWS. |
| `azure` | Platform ecosystems when `SECRETS_PROVIDER=azure`. | Production deployments on Azure. |
| `hashicorp` | Platform ecosystems when `SECRETS_PROVIDER=hashicorp`. | Production deployments using Vault. |
| `env` | Development only. | Lightweight local testing — secrets pulled directly from process env. |

**Tenant ecosystems always use `database`.** The `SECRETS_PROVIDER`
env var only affects platform ecosystems (admin, brand, etc.). This
is the hybrid routing rule in
[`SecretsProviderFactory`](../../modules/providers/secrets/factory.py).

The `http` backend
([`modules/providers/secrets/http.py`](../../modules/providers/secrets/http.py))
is the special case: it doesn't decrypt anything itself, it calls
`/api/internal/credentials/secret` on the api container and returns
whatever that endpoint hands back. This is what lets MCP containers
do credential reads without holding the master decryption key.

## Credential shapes

The original `api:<provider>:api_key` / `oauth:<provider>:...` key
conventions assumed every credential was either a single secret string
or an OAuth token-pair. Once tenants started installing publishing
capabilities that authenticate against web UIs (Substack with
username + password, Bluesky with app-passwords, any site whose API
can't reach surfaces the UI can), an explicit shape registry became
necessary.

[`modules/services/credential_shapes.py`](../../modules/services/credential_shapes.py)
declares every shape as a `CredentialShape` dataclass with required
fields, optional fields, and per-field primitive type checks. The
registry today carries:

| Shape | Required fields | Used by |
|---|---|---|
| `api_key` | `api_key` | Traditional provider tokens. |
| `oauth_token` | `access_token` | OAuth 2.x flows. |
| `username_password` | `username`, `password` | UI-driven logins (Substack, Bluesky, anything without a useful API). |
| `session_cookie` | `domain`, `cookie_jar` | Resumed browser sessions captured from a logged-in browser (`storage_state.json` shape). |
| `browser_profile_ref` | `backend`, `profile_id` | Pointer to a persistent browser profile in Browserbase, Playwright user-data-dir, etc. |

Shape-validated credentials live under the `cred:<namespace>:<identifier>`
key prefix — distinct from the older `api:` / `oauth:` / `tool:` /
`mcp:` / `system:` prefixes so existing flows are untouched. The
`UnifiedCredentialService` surface for them:

```python
service.store_credential(
    namespace="substack",      # tenant-chosen logical group
    identifier="default",      # distinguishes multiple creds in same namespace
    shape_type="username_password",
    values={"username": "...", "password": "...", "mfa_secret": "..."},
)

creds = service.get_credential(
    namespace="substack",
    identifier="default",
    expected_shape="username_password",  # raises on mismatch
)

service.delete_credential(namespace="substack", identifier="default")

# Admin inventory (never returns secret values):
service.list_shaped_credentials(namespace="substack")
```

**Encryption, cascade, RLS, audit, cache invalidation:** all unchanged.
The shape wrapper sits *above* the existing `SecretsProvider` —
nothing about the at-rest format, the master KDF input (`APP_SECRET`),
the four-layer resolution path, or the tenant-isolation guarantees
changes.

**Validation is strict on purpose.** Required fields can't be missing
or empty-string. Declared types are enforced (with `bool` rejected
where `int` is declared, because it's almost always a programming
bug). Unexpected fields raise — a typo in a field name (`passwrod`)
caught at store time is much cheaper than the resulting failed login
weeks later.

Adding a new shape: append to `SHAPES` in `credential_shapes.py` with
a one-line description, list required/optional fields and field types,
and update the table above. No platform-wide code change required —
the shape is data, not behavior. The same `cred:<namespace>:<id>` key
prefix carries every shape.

## Agent bindings: `config/agent_bindings.yaml` + `secrets_ref`

`config/api_keys.yaml` seeds **ecosystem-level provider credentials**
(Anthropic, OpenAI, OpenRouter). `config/agent_bindings.yaml` seeds
**per-agent bindings** — the credential and provider configuration that
wires one specific agent in one specific ecosystem to one specific
external resource (typically a Gmail inbox via IMAP/SMTP app-password).
Both files are gitignored; both are read at seed time and not at
runtime; both fan their values into `ecosystem_secrets`.

`agent_bindings.yaml` differs from `api_keys.yaml` in that the
EmailProvider row created downstream carries connection metadata
(host, port, username, polling interval) that has to live in a JSONB
column for the existing IMAP/SMTP provider classes to keep working.
Historically the seeder also wrote the password into that JSONB blob
— which meant the password lived plaintext in `email_providers.provider_config`
/ `email_providers.inbound_config` and could leak via any GET endpoint
that didn't carefully redact the column. PR #427 closed that hole.

The current contract: **passwords live in `UnifiedCredentialService`
only.** The JSONB columns hold a `secrets_ref` pointer plus the
non-sensitive connection metadata. At runtime, a thin resolver in
`modules/services/email_provider_runtime.py` fetches the credential
and hydrates the legacy plaintext fields on a returned copy of the
config dict — the resolver-returned dict feeds the existing IMAP /
SMTP code paths unchanged.

### Shape of the `secrets_ref` pointer

```jsonc
// email_providers.inbound_config
{
  "method": "imap",
  "imap_host": "imap.gmail.com",
  "imap_port": 993,
  "imap_username": "agent@example.com",  // non-sensitive, plaintext OK
  "use_ssl": true,
  "polling_interval": 60,
  "secrets_ref": {                       // ← the pointer
    "namespace": "agent_external",
    "identifier": "agent-slug",
    "shape": "username_password"         // optional; raises on mismatch
  }
  // imap_password intentionally absent
}
```

### Runtime resolution

`modules/services/email_provider_runtime.hydrate_secrets_ref(db, ecosystem_id, config, field_prefix)`
is called from:

- `inbound_email_polling.py` before each poll — hydrates
  `inbound_config` → adds `imap_username` + `imap_password` so the
  legacy IMAP code finds them.
- `provider_verification_service.py` before the verifier — hydrates
  both `inbound_config` and `provider_config`.
- `build_email_provider_runtime_config` — the outbound SMTP path also
  goes through the same helper (with `field_prefix="smtp"`).

The resolver returns a shallow copy with the pointer stripped and the
prefix fields populated. Original DB rows are never mutated by
resolution.

### Failure modes

| Situation | Behavior |
|---|---|
| `secrets_ref` absent (legacy plaintext row) | Pass-through — the existing `imap_password` field is used. Backward-compat for pre-PR-#427 rows. |
| `secrets_ref` present, credential exists | Hydrate plaintext fields, strip pointer, proceed. |
| `secrets_ref` present, credential missing | `MissingCredentialError` — polling skips with a warning, verification marks `verification_status="failed"` with the diagnostic message. No raw exception bubble. |
| `secrets_ref` shape mismatch (operator stored a different credential shape between cycles) | `MissingCredentialError` — treated as if the credential were missing. |
| Pointer malformed (string instead of dict, missing keys) | `MissingCredentialError` raised before the credential service is called. Defense in depth. |

### Rotation flow

Operators rotate by editing `agent_bindings.yaml` with the new password
and re-running the seeder. The seeder:

1. Reads the existing credential at `cred:{namespace}:{identifier}`.
2. Compares user-data fields against the YAML values (ignores reserved
   `__shape__` / `__stored_at__` keys).
3. If different (or no prior credential), flags the binding as
   "rotated" and resets the EmailProvider row's `verification_status`
   to `"unverified"` + clears `verification_error` +
   `verification_last_checked_at`.
4. Stores the new credential, overwriting the old encrypted blob.
5. The verification-notification surface re-fires because the status
   moved back to unverified.
6. Operator clicks "Verify Connection" (or calls
   `POST /api/email-providers/{id}/verify`), which runs IMAP LOGIN +
   SELECT INBOX against the new credential.

If the YAML matches what's already stored (idempotent re-run), the
verified state is preserved.

### What is and isn't redacted at the API surface

`modules/api/email_providers._mask_sensitive_config` redacts any
field whose name matches the sensitive allowlist or whose name ends
in `_password`, `_secret`, `_token`, or `_api_key`. The allowlist
covers `smtp_password`, `imap_password`, `password`, `app_password`,
`api_key`, `client_secret`, `refresh_token`, `access_token`,
`bearer_token`, and several provider-specific aliases. The suffix
rule catches any future field that fits the pattern without an
explicit allowlist entry.

A `secrets_ref` pointer is **not** masked — it carries only
namespace+identifier+shape (no secret material), so revealing it to
ecosystem admins is fine. The masking helper passes it through.

### Tests

| File | Scope |
|---|---|
| `tests/unit/api/test_email_providers_masking.py` | API-side masking (32 cases) |
| `tests/unit/services/test_email_provider_secrets_ref.py` | `hydrate_secrets_ref` helper (15 cases) |
| `tests/unit/test_seed_agent_bindings.py` (`TestSecretsRefAtRest`, `TestRotationResetsVerification`) | Seeder behavior at JSONB write + rotation (15 cases) |
| `tests/security/test_agent_binding_credential_isolation.py` | The 5-statement contract narrative (11 cases) |

## Secret-leak intake: `leak_intake` namespace

The `secrets_ref` flow covers credentials that operators *intentionally*
seed via `config/agent_bindings.yaml`. The dual problem — credentials
that end up in the database *unintentionally* (user pastes a Gmail
app-password into a chat, a workflow logs a JWT, a memory chunk
captures an API key the agent dictated back to itself) — is handled
by a separate but compatible pipeline that lands them in the same
encrypted store under a dedicated namespace.

### Flow

```
agent / operator types or generates content
       │
       ▼  (lands in messages.content, etc.)
LaborForge DB
       │
       ▼  every hour, Celery beat
scan_for_secret_leaks task
       │
       ▼  SecretDetector.scan_text
detection spans (start, end, shape, confidence, preview)
       │
       ▼  open one alert per (table, row, span, shape)
SecretLeakAlert row (status="open")
       │
       ▼  SecretLeakNotificationService
notification to Guard + ecosystem admins
       │
       ▼  Guard / operator reviews via MCP tool
scrub_secret_leak(alert_id, action="scrub" | "dismiss")
       │
       ┌────scrub────┐         ┌────dismiss────┐
       │                       │
       ▼                       ▼
1. Extract value         1. Mark alert "dismissed"
2. Store in              2. Leave source row alone
   leak_intake:<id>      3. Archive notifications
   (api_key shape)       4. Reason recorded for audit
3. Replace span with
   <<secret:...>> token
4. Mark alert "scrubbed"
5. Archive notifications
```

### What lives in `cred:leak_intake:*`

Each scrubbed leak gets a credential row at
`cred:leak_intake:leak-<alert_id>-<short_uuid>` with the `api_key`
shape — `{"api_key": "<the_extracted_value>"}`. The `api_key` shape
is a forensic catch-all: regardless of whether the leaked thing was
a Gmail password, a JWT, or an OpenAI key, it gets stored with the
raw bytes in the `api_key` field. The semantic shape lives on
`SecretLeakAlert.suspected_shape`, not on the credential row.

Nothing in the platform routes active credential lookups through
`leak_intake`. The namespace exists so:

  - **Forensic recovery.** If the leaked credential is real and
    legitimately needed elsewhere (e.g., rotating it on the
    upstream service), an operator can fetch it from the credential
    store via `UnifiedCredentialService.get_credential(namespace="leak_intake", identifier=...)`.
  - **Auditability.** Every scrub is durable — the alert row carries
    the namespace+identifier pointer, so questions like "what was
    actually scrubbed from message 1831?" have a single-query
    answer.

### The detector shapes

Phase 1 covers high-precision shapes only — patterns with very few
false positives in normal agent-platform text. Confidence is a hint
to the auditor agent's policy ("auto-scrub high-confidence shapes
without human review", "queue contextual-line hits for explicit
confirmation"):

| Shape | Confidence | What fires |
|---|---|---|
| `anthropic_key`, `openrouter_key` | 0.99 | `sk-ant-...`, `sk-or-...` |
| `slack_bot_token`, `slack_user_token`, `google_oauth_access_token`, `private_key_pem` | 0.99 | Provider-specific prefixes + PEM blocks |
| `openai_key`, `jwt` | 0.95 | `sk-proj-...`, three-part `eyJ.eyJ.<sig>` |
| `url_embedded_credentials` | 0.90 | `scheme://user:pass@host` |
| `gmail_app_password`, `sk_prefix_api_key` | 0.85 | 16-char lowercase 4-group, generic `sk-*` |
| `contextual_password_line`, `contextual_api_key_line` | 0.70 | `password: <value>`, `API_KEY = "..."` |

The shape registry is data, not behavior — adding a new high-
precision shape means a one-line entry in `KNOWN_SHAPES` plus a regex
in `modules/services/secret_detector.py`. No service or schema
changes required.

### What's not in scope for phase 1

  - **Auto-scrub.** Detection always fires a notification + opens an
    alert; resolution requires an explicit call. Phase 2 may auto-
    scrub the highest-confidence shapes (≥0.99) after an opt-in.
  - **Entropy heuristics.** Shape-agnostic high-entropy matchers
    catch novel credential formats but produce too many false
    positives in transcripts (UUIDs, embedding chunks, image hashes).
    Phase 2 territory once the high-precision shapes have a baseline.
  - **Scan targets beyond `messages.content`.** The schema is
    shape-ready for `agent_memories.content`, `log_entries.message`,
    JSONB nested fields via `source_path` — adding them is a
    per-table handler in `_SOURCE_HANDLERS`.
  - **Vector-store re-embed.** If a scrubbed message was embedded
    into ChromaDB, that copy still has the secret. Flagged as a
    follow-up in alert rows; addressed when we wire the re-embed
    pipeline.
  - **Render-time resolution of `<<secret:leak_intake/...>>` tokens.**
    The token in the source row stays opaque forever. If an operator
    needs the value, they hit the credential store directly — the
    rendered conversation transcript never reveals it.

### Tests

| File | Scope |
|---|---|
| `tests/unit/services/test_secret_detector.py` | Pure detector function (39 cases) |
| `tests/unit/services/test_secret_scrubber_service.py` | Scrub + dismiss lifecycle (18 cases) |
| `tests/unit/services/test_secret_leak_notification_service.py` | Priority + content (10 cases) |
| `tests/unit/tasks/test_secret_leak_scan.py` | Celery scanner worker (12 cases) |
| `tests/unit/mcp_servers/test_security_secret_leaks.py` | MCP tools on `SecurityServer` (13 cases) |

### Runbook

See `docs/architecture/SECRET_LEAK_DETECTION.md` for the Guard /
operator runbook: how to triage open alerts, when to scrub vs.
dismiss, troubleshooting drift and missing-credential errors.

## Trust-domain table

Every secret-bearing env var, what it protects, and which containers
must have it. **Production must set every var listed as "required."**

| Env var | Trust domain | Required by | Notes |
|---|---|---|---|
| `APP_SECRET` | Master Fernet KDF input. Decrypts `ecosystem_secrets` for every tenant in the cluster. | `api`, `worker`, `worker-low`, `celery-beat`, `frontend` (build only) | The single highest-blast-radius secret. Lose it and the platform loses access to every stored credential. Never set this on an MCP container. |
| `ENCRYPTION_KEY` | Alternative to `APP_SECRET`: a pre-generated Fernet key used directly (bypasses KDF). | Same as `APP_SECRET` if used. | Set this OR `APP_SECRET`, not both. Production preferred. |
| `CREDENTIAL_CACHE_ENCRYPTION_KEY` | Fernet key for Redis-cached credentials (defense in depth). | Same set as `APP_SECRET`. | If unset, derived from `APP_SECRET`. |
| `AUTH_SECRET` | HS256 signing key for user-facing JWT access tokens. | `api`, frontend (verify), workers | Compromise = impersonate any user. |
| `REFRESH_SECRET` | HS256 signing key for refresh tokens. | `api` | Defaults to `${AUTH_SECRET}` if unset, but **production should set independently** to allow rotation of refresh keys without invalidating live access tokens. |
| `OAUTH2_CLIENT_SECRET` | OAuth2-as-server client secret (when LaborForge acts as an OAuth2 server for federated agents). | `api` | Defaults to `${AUTH_SECRET}` if unset; same separation reasoning as `REFRESH_SECRET`. |
| `GUEST_SESSION_SECRET_KEY` | Signs unauthenticated guest-session cookies. | `api` | Defaults to `${AUTH_SECRET}` if unset. |
| `INTERNAL_SERVICE_JWT_SECRET` | HS256 signing key for service-to-service JWTs (api ↔ MCP servers, api ↔ workers, api ↔ voice/livekit sidecars). | `api` (verifier) + every MCP server, livekit-agents, voice sidecar (signers) | **Must be identical across all containers in the cluster.** Mismatch causes 401s that surface as "credential not configured" — see [Troubleshooting](#troubleshooting). |
| `VOICE_SIDECAR_JWT_SECRET` | Historical alias for `INTERNAL_SERVICE_JWT_SECRET`. Same trust domain. | Legacy callers (voice sidecar). New code should use `INTERNAL_SERVICE_JWT_SECRET`. | The internal credentials endpoint accepts tokens signed with either secret during the deprecation window. |
| `LIMINAL_AUTH_SECRET` | Shared secret with the tenant Liminal MCP service for HMAC-signed cross-system calls. | `api` (signer), `liminal-mcp` (verifier) — both sides must match. | Dev compose sets a working default; prod compose doesn't reference it (tenant Liminal creds come from `ecosystem_secrets` via the cascade in prod). |
| `INTERNAL_JWT_SECRET_KEY` | (Legacy constant in `modules/api/internal_auth.py`.) | Internal admin endpoints. | TODO: consolidate with `INTERNAL_SERVICE_JWT_SECRET` in a future PR. |
| `SECRETS_PROVIDER` | Not a secret. The factory selector that picks the backend for platform ecosystems (`database` / `gcp` / `aws` / `azure` / `hashicorp` / `env` / `http`). | All containers; MCPs always set `http`. | Default is `database` in dev, `gcp` in prod. |

## Container responsibilities

Who needs `APP_SECRET` and who doesn't:

| Container | `APP_SECRET`? | Why |
|---|---|---|
| `api` | **Yes** | Holds the credential service. Verifies the internal credentials JWT. |
| `worker`, `worker-low`, `celery-beat` | **Yes** | Run encryption work directly (memory writes, vector embeddings, etc.). |
| `frontend` (build) | Yes (build-time) | Used by Vite to bake some build-time signed values. Not used at runtime by the static server. |
| Every MCP container (46 of them) | **No** | Uses `SECRETS_PROVIDER=http` via the [shared compose anchor](../../docker/docker-compose.dev.yml). Proxies reads through `/api/internal/credentials/secret`. |
| `livekit-agents` | **No** | Same pattern as MCP. See compose comment at the livekit-agents service block. |
| `voice` sidecar | **No** | Same pattern. |
| `nginx`, `postgres`, `redis`, `chroma`, `phoenix`, `minio` | **No** | Infrastructure — no application credential reads. |

If you're authoring a new container and you find yourself wanting
`APP_SECRET` on it, **stop and ask first**. The principle of least
privilege is structural here: a per-process compromise should not give
the attacker the keys to every tenant's stored API keys.

## Dev vs prod contract

The two compose files implement different fail modes:

| Behavior | `docker-compose.dev.yml` | `docker-compose.yml` (prod) |
|---|---|---|
| Missing critical secret | Falls back to a named-default ending in `-not-for-production-...`. Stack boots; secret material is well-known. | `:?Required` blocks startup. Stack refuses to come up. |
| `APP_SECRET` | Default: `laborforge-dev-app-secret-not-for-production-123456` | `${APP_SECRET:?Required...}` — must be set. |
| `INTERNAL_SERVICE_JWT_SECRET` | `${INTERNAL_SERVICE_JWT_SECRET:?required - set in docker/.env}` (no silent default; recent tightening) | `:?Required` |
| `LIMINAL_AUTH_SECRET` | Named-default; prod compose doesn't reference it at all. | Not used at compose level; tenant creds come from `ecosystem_secrets`. |
| Postgres role separation | Single-role test passwords baked into compose. | `laborforge_app` / `laborforge_admin` via env. |
| `SECRETS_PROVIDER` (platform ecos) | `database` (default) | `gcp` (default) |

**Generate production secrets** with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Each `:?Required` var in prod compose needs its own value. **Do not
share keys across trust domains** — `APP_SECRET`, `AUTH_SECRET`, and
`INTERNAL_SERVICE_JWT_SECRET` should each be independently generated.

## How-to recipes

### Add a new secret env var

1. Pick the right name. It should be self-descriptive and not collide
   with any trust domain in the [table above](#trust-domain-table). If
   it represents the same trust domain as an existing var, reuse the
   existing var.
2. Decide who needs it:
   - **API-side only?** Add to `api` service env block in both
     `docker-compose.dev.yml` and `docker-compose.yml`.
   - **MCP/sidecar processes need it?** Add to the `x-mcp-env` anchor
     in dev compose, and to each MCP service in prod compose. Prefer
     fetching the value via `HTTPSecretsProvider` if it's a
     per-ecosystem credential (in which case it doesn't need to be in
     env at all — it lives in `ecosystem_secrets`).
3. Update [`docker/env.template`](../../docker/env.template) with the
   new var and an inline comment explaining it.
4. Add a row to [the trust-domain table](#trust-domain-table) in this
   document.
5. For dev: provide a working `:-default-not-for-production-...` so
   the stack boots.
6. For prod: use `:?Required - <reason>` to fail-closed.

### Add a new MCP server that reads a provider credential

Don't manually add `APP_SECRET` to the new MCP — use the compose
anchor. In `docker-compose.dev.yml`:

```yaml
mcp-mything:
  <<: *mcp-base          # image, volumes, networks, restart, depends_on, healthcheck
  container_name: laborforge-dev-mcp-mything-1
  environment:
    <<: *mcp-env         # MCP_PORT, API_BASE_URL, SECRETS_PROVIDER=http,
                         # INTERNAL_SERVICE_JWT_SECRET, LOG_LEVEL, ENVIRONMENT
    MCP_SERVER: mything
    REDIS_URL: redis://redis:6379  # if your server uses Redis
  ports:
    - "127.0.0.1:1710X:8080"
  mem_limit: 256m
  cpus: "0.25"
```

The anchor gives you `SECRETS_PROVIDER=http` automatically. Inside
your MCP code, call `UnifiedCredentialService` exactly as the api
container would — the factory routes it to `HTTPSecretsProvider`
under the hood and the call works identically.

For prod compose: until prod is anchored too (tracked separately),
inline the same env vars per service. Every prod MCP needs at minimum:

```yaml
environment:
  - MCP_SERVER=mything
  - MCP_PORT=8080
  - API_BASE_URL=http://api:8000
  - SECRETS_PROVIDER=http
  - INTERNAL_SERVICE_JWT_SECRET: ${INTERNAL_SERVICE_JWT_SECRET:?Required}
```

### Add a per-ecosystem provider key (e.g., a tenant's own OpenAI key)

```bash
# Via the seed flow (dev):
edit imports/packages/platform/ecosystems/<slug>/api_keys.yaml
docker exec laborforge-dev-api-1 python -m modules.seed_complete_database

# Or via UI (any env):
Settings → API Keys → add provider key
```

The UI path goes through `UnifiedCredentialService.set_provider_api_key()`
and takes effect immediately.

### Rotate `APP_SECRET`

This is a coordinated operation because every `ecosystem_secrets` row
was encrypted with the current key. Steps:

1. Generate a new `APP_SECRET` value.
2. Bring the api container up with a temporary dual-key configuration
   (decrypt with old, re-encrypt with new). This requires a one-time
   migration job — see [`modules/services/credential_service.py`](../../modules/services/credential_service.py)
   for the rotation hooks (TODO: dedicated rotation runbook).
3. Validate every ecosystem can still read its keys.
4. Deploy the new `APP_SECRET` to every container that needs it.
5. Remove the dual-key fallback.

Do not rotate by simply changing the value — every existing
ciphertext row will become unreadable.

### Rotate `AUTH_SECRET` or `INTERNAL_SERVICE_JWT_SECRET`

Easier than `APP_SECRET` rotation because no stored ciphertext is
involved — just the active signing key. The cost is live tokens
become invalid. Recipe:

1. Generate new value.
2. Configure dual-secret verification (the
   [internal credentials endpoint](../../modules/api/internal_credentials.py)
   already does this — it accepts tokens signed with either
   `VOICE_SIDECAR_JWT_SECRET` or `INTERNAL_SERVICE_JWT_SECRET`).
3. Deploy new value to all containers.
4. Wait for the longest token TTL to elapse (typically 1 hour for
   access, 30 days for refresh).
5. Remove the old secret.

## Troubleshooting

### "API key not configured for ecosystem N"

Misleading message. Most often means **the API key IS configured but
the resolver can't reach it**. Three causes, in order of frequency:

1. **MCP container can't auth to the internal credentials endpoint.**
   Check `docker logs laborforge-dev-mcp-<server>-1` for
   `HTTPSecretsProvider.get_secret unexpected status: ... status=401
   body={"detail":"Invalid token"}`. If you see this, the signer and
   verifier are reading different env vars. The post-PR-#299 fix
   accepts either `VOICE_SIDECAR_JWT_SECRET` or
   `INTERNAL_SERVICE_JWT_SECRET` for verification — make sure at
   least one is consistently set across all containers.
2. **MCP container can't decrypt locally because it has stale
   `APP_SECRET` config.** Symptom: `Decryption failed: ... Failed to
   decrypt secret`. Fix: ensure the MCP service uses
   `SECRETS_PROVIDER=http` and does not have its own `APP_SECRET`.
3. **The key isn't actually seeded.** Run
   `docker exec laborforge-dev-postgres-1 psql -U laborforge_admin -d
   app_db -c "SELECT ecosystem_id, secret_key FROM ecosystem_secrets
   WHERE secret_key='api:<provider>:api_key';"` — if no rows, you need
   to (re)seed.

### Stack fails to build with "required variable X is missing"

The variable is `:?Required` in compose. Set it in `docker/.env`. Use
the generator: `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

If this surprises you, you may have inherited a recent tightening —
check the most recent compose changes in git history.

### MCP server logs `Insecure development key for credential cache encryption`

The container's `CREDENTIAL_CACHE_ENCRYPTION_KEY` and `APP_SECRET`
are both unset, so it's using a hardcoded dev fallback. Two cases:

- **Dev:** Expected behavior, harmless. The fallback only protects
  cache entries, which are themselves redacted dumps of secrets that
  exist in the DB already.
- **Prod:** A bug — production compose should set
  `CREDENTIAL_CACHE_ENCRYPTION_KEY` explicitly or rely on
  `APP_SECRET` derivation. Audit the compose env block.

### Decryption fails after a successful seed

`APP_SECRET` changed between seed-time and runtime. Either:

- A docker-compose change altered the env var.
- The seed was performed against a different `.env` than the one the
  running stack uses.
- `APP_SECRET` was rotated without re-encryption (don't do this — see
  the [rotation recipe](#rotate-app_secret)).

To recover: restore the original `APP_SECRET`, OR drop and reseed
`ecosystem_secrets` (`DELETE FROM ecosystem_secrets;` then reseed).

## Pre-launch / pre-OSS checklist

Before going public:

- [ ] No real secrets in `config/api_keys_template.yaml` or any
      tracked file. Use `"placeholder"` or `"REPLACE_WITH_OPENSSL_RAND_HEX_32"`.
- [ ] No debug dumps in tracked files (no `*secret*debug*.txt`).
- [ ] [`docker/env.template`](../../docker/env.template) lists every
      env var the code reads.
- [ ] [`SECURITY.md`](../../SECURITY.md) at repo root with disclosure
      address.
- [ ] This document is linked from `README.md` and `QUICKSTART.md`.
- [ ] CI gates: a job that boots both compose files with the dev
      defaults and checks every MCP can read its provider keys.

## See also

- [`SECURITY.md`](../../SECURITY.md) — threat model and responsible
  disclosure.
- [`docker/env.template`](../../docker/env.template) — operator
  reference for every required env var.
- [`docker-compose.dev.yml`](../../docker/docker-compose.dev.yml) —
  the `x-mcp-base` and `x-mcp-env` anchors at the top are
  documentation in their own right.
- [`modules/services/credential_service.py`](../../modules/services/credential_service.py)
  — `UnifiedCredentialService` — the typed entry point.
- [`modules/providers/secrets/factory.py`](../../modules/providers/secrets/factory.py)
  — `SecretsProviderFactory` — hybrid platform/tenant routing.
- [`modules/providers/secrets/http.py`](../../modules/providers/secrets/http.py)
  — `HTTPSecretsProvider` — the proxy used by every container that
  isn't api.
- [`modules/encryption.py`](../../modules/encryption.py) —
  Fernet key derivation.
- [`modules/api/internal_credentials.py`](../../modules/api/internal_credentials.py)
  — the API-side endpoint that HTTPSecretsProvider calls.
- [`imports/packages/platform/ecosystems/admin/api_keys.yaml`](../../imports/packages/platform/ecosystems/admin/api_keys.yaml)
  — embedded reference for the file format.
- [MEMORY_LAUNCH_CHECKLIST.md](MEMORY_LAUNCH_CHECKLIST.md) — Postgres
  role separation and RLS for tenant isolation.
