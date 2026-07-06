# Platform Key Lifecycle — unified generation, tracking, rotation, reuse

**Status:** Design / plan (for review before implementation).
**Decision:** stack-authoritative for runtime keys; CLI delegates; the release
root-of-trust key is the one bootstrap exception.
**Relates to:** [CREDENTIAL_ARCHITECTURE.md](CREDENTIAL_ARCHITECTURE.md) (secret
*storage*) · [KEY_PROVISIONING.md](KEY_PROVISIONING.md) (CLI root key) ·
[FEDERATION_IDENTITY_STANDARD.md](FEDERATION_IDENTITY_STANDARD.md).

## Problem

The platform mints cryptographic keys in several places with no shared
lifecycle — generation, tracking, rotation, and reuse are ad hoc:

- `PlatformInstanceService._generate_identity` — the per-install instance
  Ed25519 identity (stored in admin-ecosystem settings JSONB; rotates on reset).
- `import_package/signature_verifier.generate_signing_keypair` — manifest
  signing keypair (`keys/`).
- `cli/internal/tools/packages` — the CLI's key generation (now incl. the
  release root, plus a separate `cli/internal/secrets` backend abstraction).

Meanwhile secret **storage** is already mature and centralized in the stack
(`modules/providers/secrets/` + `UnifiedCredentialService`): provider backends
(`database`, `http`, `gcp_secret_manager`, AWS/Vault behind optional deps) with
get/set/delete/rotate, Fernet-at-rest, Redis cache, tenant isolation/RLS, a
credential-shapes registry, and audit.

So the gap is not storage — it's a **key lifecycle** layer, and a second
(smaller) secret abstraction having appeared in the Go CLI. This doc unifies
them.

## Principle: one model, split by what the secret IS

| Secret class | Authority | Mechanism | Notes |
|---|---|---|---|
| Tenant / provider credentials (API keys, OAuth, UI logins) | **Stack** (exists) | `UnifiedCredentialService` + `ecosystem_secrets` | Unchanged. |
| Platform **runtime** keys (instance identity, future per-agent / per-service keys) + their rotation & tracking | **Stack** (to build) | **KeyLifecycleService** over the existing `SecretsProvider` + a key **registry** table | The new piece. |
| **Release root-of-trust** signing key (manifest root) | **CLI** (bootstrap) | `package_provision_root_key` → secret manager | Cannot depend on the stack — see below. |

### Why the root key is the exception

The release root signs the canonical agent packages that the stack itself
verifies. It is therefore the platform's **root of trust** and must be
generatable + escrowable by the release owner **independent of any running
stack** (the stack can't be the authority for the key that authenticates the
stack's own code — chicken-and-egg). So root-key generation stays in the CLI
and escrows directly to the secret manager. Every *other* key is a runtime key
the stack owns.

## Stack-side: `KeyLifecycleService` (new)

Layered on `SecretsProvider` (storage) — it does **not** reinvent storage.

```python
class KeyLifecycleService:
    def generate(purpose: str, algorithm="ed25519", *, rotate_existing=False) -> KeyRecord
    def get_public(purpose: str) -> bytes            # PEM/Multikey; non-secret
    def get_private(purpose: str) -> bytes           # gated to api/workers only
    def rotate(purpose: str) -> KeyRecord            # new active; prior → retired (verify window)
    def list() -> list[KeyRecord]                    # the registry (no private material)
    def fingerprint(purpose: str) -> str
```

- **Generation:** Ed25519 to start (algorithm-extensible). PEM forms PKCS8
  (private) / PKIX (public) and the `sha256(raw_pub)[:16]` fingerprint — the
  exact conventions the existing Python `signature_verifier` and the Go CLI
  already use, so keys are interchangeable across surfaces.
- **Private storage:** via `SecretsProvider` under a `system:keys:<purpose>:private`
  namespace → `database` provider in dev (Fernet/`APP_SECRET`), `gcp_secret_manager`
  in prod. Only `api`/`worker` processes resolve private keys; `http`-proxy MCPs
  never hold them (existing least-privilege contract).
- **Public + metadata:** in the registry table (below) — public keys and
  lifecycle metadata are non-secret and broadly readable.

### Registry table (the "tracking" you asked for)

New table `platform_signing_keys` (**migration authored on `main`, not in a
worktree** — stale `down_revision` rule):

| Column | Purpose |
|---|---|
| `purpose` | logical key id, e.g. `instance_identity`, `manifest_dev`, `agent:<slug>` |
| `version` | rotation version (monotonic per purpose) |
| `algorithm` | `ed25519` (extensible) |
| `public_key` | PEM / multibase (non-secret) |
| `fingerprint` | `sha256(raw_pub)[:16]` |
| `status` | `active` \| `retired` \| `compromised` |
| `backend_ref` | where the private half lives (`SecretsProvider` key / SM ref) |
| `created_at` / `rotated_at` / `retired_at` | lifecycle timestamps |

Multiple versions per purpose enable **rotation with a verification grace
window** (verifiers accept `active` + recently-`retired`), and answer "what
keys exist, how old, last rotated, revoked?" in one query.

## Surfaces

- **API (admin, superuser):** `GET /api/admin/keys` (registry — public metadata
  only), `GET /api/admin/keys/{purpose}/public`, `POST /api/admin/keys/{purpose}/rotate`.
  No endpoint ever returns a private key (services that need one use the existing
  internal-credentials proxy pattern).
- **MCP (admin server):** a `manage_signing_keys` tool (list / status / rotate)
  for operator + agent-driven ops (e.g., Guard monitoring key age / flagging
  overdue rotation in scheduled check-ins).
- **CLI:** delegates to the admin API for stack-owned keys (list / rotate /
  status) — a thin client, **no parallel store**. Keeps only
  `package_provision_root_key` (the bootstrap exception), realigned to the
  stack's secret-manager naming / region / IAM conventions so there is **one**
  GCP integration, not two.

## Consistency conventions (shared CLI ↔ stack)

- Algorithm **Ed25519**; private PEM **PKCS8** (`PRIVATE KEY`), public **PKIX**
  (`PUBLIC KEY`); **Multikey** (`z6Mk…`) for did:web verification methods.
- Fingerprint **`sha256(raw_pub)[:16]`** everywhere (already matches across the
  Go CLI, `signature_verifier`, and the federation identity layer — verified by
  the Go↔Python interop check).
- Secret-manager secret names `laborforge-<purpose>`; private-key
  `SecretsProvider` namespace `system:keys:<purpose>:private`.
- Region/replication: user-managed replication pinned to the configured
  residency region (Canada) for the sovereignty objective.

## Prerequisite: make the Python GCP backend prod-real

`gcp_secret_manager.py` exists (uses Google's `secretmanager` client) but is
gated on the optional `google-cloud-secret-manager` dep and the
`SECRETS_PROVIDER=gcp` prod-config landmines (the default currently black-holes
platform creds; see the prod-env-overrides note in
[CREDENTIAL_ARCHITECTURE.md](CREDENTIAL_ARCHITECTURE.md) and the prod-overrides
memory). The stack's own GCP backend must actually work before the
KeyLifecycleService can use it in prod.

## Phased plan

1. **Foundations** (on `main`): registry migration + `KeyLifecycleService`
   (generate/get/rotate/list/fingerprint) over `SecretsProvider`; unit tests.
   New code, not yet wired — no behavior change.
2. **Adopt the instance key:** migrate `PlatformInstanceService` onto the
   service (preserve/define the rotate-on-reset semantics); fold the dev manifest
   keygen. First real consumer.
3. **Surfaces:** admin API endpoints + `manage_signing_keys` MCP tool; point the
   CLI at the API for list/rotate/status.
4. **Prod GCP:** make `GCPSecretManagerProvider` prod-real (dep + config fixes);
   realign the CLI root-key escrow to the shared conventions.
5. **Root-of-trust integration:** the CLI-provisioned root escrows into the same
   secret-manager conventions; the stack reads the public root for verification
   (already does via `manifest_root_public.pem`).
6. **Rotation ops:** scheduled-rotation beat task (opt-in) + Guard key-age
   monitoring; verifiers accept `active` + retired-window keys.

## Open questions for review

- **Instance key migration:** today it lives in admin-ecosystem settings and
  rotates on DB reset. Moving it into the registry/SecretsProvider changes that
  home — do we preserve rotate-on-reset, or make instance identity *stable*
  across resets (which federation peers would prefer)? This is a federation-
  identity behavior choice, not just plumbing.
- **Scope of "runtime keys":** instance + per-agent are clear. Do user-facing
  JWT/`AUTH_SECRET`-class secrets (env-var trust domains) come under the registry
  too, or stay env-only? (Leaning: env-only — they're process config, not
  generated/tracked keys.)
- **Rotation grace window** length per purpose (verification must accept retired
  keys for that long).
