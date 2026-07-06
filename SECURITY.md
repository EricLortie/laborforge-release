# Security policy

Thank you for helping keep LaborForge secure.

## Reporting a vulnerability

> **Note on maintenance status.** LaborForge is released as an unmaintained
> demonstration artifact (see [`NOTICE`](NOTICE)). There is **no guaranteed
> response and no active security team.** The process below is best-effort and
> the response targets are aspirational, not commitments. The
> `security@laborforge.ai` inbox and domain may not remain active. If you run a
> fork in production, you are responsible for your own security response.

**Please do not file public issues for security vulnerabilities.**

Email security reports (best-effort) to: `security@laborforge.ai`

If a topic is sensitive enough to warrant encryption, request a PGP
key in your first message and we'll respond with one.

On a best-effort basis (no guarantee — see the note above), the original maintainer aimed to:

- Acknowledge receipt within **2 business days**
- Provide an initial assessment within **5 business days**
- Coordinate a disclosure timeline that gives operators time to patch
  before public disclosure (typically 60–90 days, expedited for
  active exploitation)

Reports that include a clear reproduction, impact analysis, and a
suggested mitigation are the easiest to act on. Researchers acting
in good faith are welcome to test against their own LaborForge
deployments; please do not test against production deployments you
do not operate.

## Scope

In scope:

- The LaborForge platform code in this repository (Python backend,
  React frontend, MCP servers, Celery workers).
- The Docker compose configuration shipped in `docker/`.
- Credential and secret handling (see
  [`docs/architecture/CREDENTIAL_ARCHITECTURE.md`](docs/architecture/CREDENTIAL_ARCHITECTURE.md)).
- Multi-tenant isolation between ecosystems.
- Authentication and authorization (user JWT, internal service JWT,
  OAuth2 surfaces).
- Agent capability gating and tool execution sandboxing.

Out of scope (please report upstream):

- Vulnerabilities in third-party dependencies (please report to the
  upstream maintainer and we'll consume the fix on their schedule).
- Vulnerabilities in external LLM/voice/search providers we integrate
  with.
- Vulnerabilities in user-deployed tenant code (custom MCP servers,
  custom workflows) that are not part of this repository.

## Threat model summary

LaborForge is a multi-tenant agentic platform. Each tenant
("ecosystem") runs autonomous agents with access to shared
infrastructure (Postgres, Redis, MCP servers, LLM providers). The
threats we explicitly defend against:

| Threat | Mitigation |
|---|---|
| **Cross-tenant data access** | Postgres row-level security (RLS) on memory and credential tables, ORM-level `ecosystem_id` filters on every query, hybrid secrets-provider routing that pins tenant ecosystems to the local database (no cloud-secret backend). See [MEMORY_LAUNCH_CHECKLIST.md](docs/architecture/MEMORY_LAUNCH_CHECKLIST.md). |
| **Cross-tenant credential leakage** | Tenant ecosystems (`is_platform=False`) never cascade up to admin for credential reads. Platform ecosystems cascade by design. See `_is_platform_ecosystem()` in [credential_service.py](modules/services/credential_service.py). |
| **MCP-server compromise leaks master keys** | Only the `api` container holds `APP_SECRET` (the master Fernet KDF input that decrypts every tenant's stored API keys). Every MCP container, sidecar, and worker that legitimately needs credential reads uses `HTTPSecretsProvider`, which proxies through `/api/internal/credentials/secret` on the api container. Per-process compromise of an MCP server does not yield the keys to other tenants. |
| **Internal-service token forgery** | All internal HTTP between api and MCP/sidecar processes is JWT-authenticated with `INTERNAL_SERVICE_JWT_SECRET` (HS256). The credential-fetch endpoint additionally enforces a whitelist of allowed key prefixes (`api:`, `tool:`, `mcp:`, `oauth:`, `system:`) and a per-token ecosystem-id binding. |
| **Encrypted-at-rest credential exposure** | `ecosystem_secrets` rows are Fernet-encrypted with a key derived from `APP_SECRET` via PBKDF2-HMAC-SHA256 (600,000 iterations). Redis cache layer adds a second independent encryption with `CREDENTIAL_CACHE_ENCRYPTION_KEY`. |
| **Replay of internal service tokens** | Internal JWTs are short-lived (default 60s) and bind to the requesting ecosystem. The internal credentials endpoint also rejects tokens missing the `exp` claim. |
| **Agent privilege escalation via tool misuse** | Capability-gated tool surfacing: each agent's accessible tools are filtered by declared capability against a registry. Admin-cascade agents (`is_platform_agent=True` in admin ecosystem) get cross-tenant read access for diagnostics — never write. |
| **Tenant operator privilege escalation** | Auth tokens scope to a single user; cross-ecosystem actions require explicit membership and role. Superusers exist for platform operations but are not assumable by tenant users. |

Threats we **do not yet fully defend against** and that operators
should account for:

- **A compromised `api` container** yields `APP_SECRET` and therefore
  the full encrypted credential store. Mitigations are in code-path
  hardening, not in further blast-radius limitation. Production
  deployments should run `api` in a hardened VM/pod with minimal
  attack surface and treat the api container's host as the platform's
  single trust root.
- **A compromised database admin role** (`laborforge_admin`) bypasses
  RLS. Mitigations are operational (limit access, audit), not in
  code. See [MEMORY_LAUNCH_CHECKLIST.md](docs/architecture/MEMORY_LAUNCH_CHECKLIST.md).
- **Side-channel attacks on shared infrastructure** (e.g., Redis cache
  inference, Postgres query timing). Not currently a defense target;
  if you operate LaborForge at scale where this matters, deploy
  per-tenant infrastructure.

## Dev vs production secret handling

Two compose files implement different failure modes for secret env
vars. **Operators must understand the difference before deploying.**

| Behavior | `docker/docker-compose.dev.yml` | `docker/docker-compose.yml` |
|---|---|---|
| Missing critical secret | Falls back to named default ending in `-not-for-production-...`. Stack boots; secret material is well-known. | `${VAR:?Required}` blocks startup. Stack refuses to come up. |
| Use for | Local development, CI, sample/demo deployments. | Real deployments handling tenant data. |

**Never run the dev compose against tenant data**. The dev defaults
for `APP_SECRET`, `AUTH_SECRET`, `OAUTH2_CLIENT_SECRET`, etc. are
public knowledge (they're in this repository) — using them in
production would mean every other LaborForge developer in the world
can decrypt your tenants' credentials.

**Production setup checklist:**

1. Generate fresh values for every required secret:
   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
2. Set them in your deployment's secret manager (GCP Secret Manager,
   AWS Secrets Manager, HashiCorp Vault, Kubernetes secrets, etc.).
3. Reference them in the prod compose's `${VAR:?...}` lookups via your
   secret-manager's compose integration.
4. **Do not share keys across trust domains.** `APP_SECRET`,
   `AUTH_SECRET`, and `INTERNAL_SERVICE_JWT_SECRET` are three
   independent secrets. Generate each separately. See the
   [trust-domain table](docs/architecture/CREDENTIAL_ARCHITECTURE.md#trust-domain-table)
   for the full list.

**Pre-open-source / pre-public-launch credential hygiene:**

The shipped, committed files are placeholder-only — `config/api_keys_template.yaml`
and every `imports/packages/**/api_keys.yaml` are audited to contain no real
secrets, and a leak-detection pipeline (`modules/services/secret_detector.py` +
`tests/security/test_secret_leak_pipeline_e2e.py`) guards regressions. The
**gitignored** `config/api_keys.yaml` in a local dev checkout, however, may hold
**live third-party test credentials** (a real Mastodon access token, a Telegram
bot token, real cloud LLM/search keys) used to exercise integrations locally.
Before the project goes public — or before any of those accounts back a
production deployment — **rotate them:**

1. Rotate the live social/messaging tokens (the Mastodon app token, the Telegram
   `@BotFather` token). The local test values must never be what a public or
   production instance relies on.
2. Rotate any cloud provider keys that were ever committed to a private repo's
   history (OpenRouter, OpenAI). Git history retains them even after deletion.
3. Confirm the real file is still gitignored and not bundled by any package
   export: `git check-ignore config/api_keys.yaml` and no `api_keys.yaml` copy
   under `modules/export` / `modules/import_package`.
4. Keep real values ONLY in the gitignored `config/api_keys.yaml` and
   `docker/.env`. The committed template ships placeholders whose donation
   channels already point to LaborForge — see
   [`docs/configuration/DONATION_CHANNELS.md`](docs/configuration/DONATION_CHANNELS.md).

A complete operator reference for every required env var lives in
[`docker/env.template`](docker/env.template) with inline
explanations. The architectural rationale (why each var exists,
what it protects, who holds it) is in
[`docs/architecture/CREDENTIAL_ARCHITECTURE.md`](docs/architecture/CREDENTIAL_ARCHITECTURE.md).

## Known limitations and acknowledgments

- **Dev defaults are public.** The hardcoded `-not-for-production-`
  values in `docker-compose.dev.yml` exist so the stack boots cleanly
  for new contributors. They are by design publicly known. Any LaborForge
  developer can decrypt a dev-default `ecosystem_secrets` row. This
  is acceptable for development; treat dev databases as untrusted.
- **`config/api_keys.yaml` is seed-time only.** Editing the file at
  runtime does nothing. The canonical runtime store is the
  `ecosystem_secrets` Postgres table. See
  [`docs/architecture/CREDENTIAL_ARCHITECTURE.md`](docs/architecture/CREDENTIAL_ARCHITECTURE.md).
- **`VOICE_SIDECAR_JWT_SECRET` and `INTERNAL_SERVICE_JWT_SECRET`** are
  historical naming of the same trust domain. The internal credentials
  endpoint currently accepts tokens signed with either, as a
  deprecation-window mitigation. New code should use
  `INTERNAL_SERVICE_JWT_SECRET`; the alias will be removed in a
  future release.
- **Production secret rotation** for `APP_SECRET` requires a
  re-encryption migration (the master key derives the Fernet key for
  every stored ciphertext). Rotation of `AUTH_SECRET` and JWT signing
  keys is straightforward — see
  [`docs/architecture/CREDENTIAL_ARCHITECTURE.md`](docs/architecture/CREDENTIAL_ARCHITECTURE.md#how-to-recipes)
  for the procedure.

## Acknowledgments

Security researchers who report valid vulnerabilities will be
credited in the release notes for the fix (with their permission).
If you'd prefer to remain anonymous, please indicate that in your
report.

## See also

- [`docs/architecture/CREDENTIAL_ARCHITECTURE.md`](docs/architecture/CREDENTIAL_ARCHITECTURE.md)
  — the full credential architecture reference.
- [`docs/architecture/MEMORY_LAUNCH_CHECKLIST.md`](docs/architecture/MEMORY_LAUNCH_CHECKLIST.md)
  — multi-tenant isolation for memory, including the RLS posture.
- [`docker/env.template`](docker/env.template) — operator reference
  for required env vars.
- [`docs/security/`](docs/security/) — auditor-level references and
  historical hardening proposals (note: some are aspirational; check
  dates).
