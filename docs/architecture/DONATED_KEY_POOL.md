# Donated LLM Key Pool — deterministic provider-key failover

**Status:** Design (approved, pre-implementation)
**Scope:** Platform **and** every tenant ecosystem (one scoped system)
**Owner:** platform / resilience

## Summary

Let people **donate an LLM-provider API key** (OpenRouter first) through the
donations / insert-credits surface. Donated keys go into a **securely-stored,
health-ranked queue**. When the active provider key fails — invalid (401) or
out of credits (402) — the platform **deterministically rotates** to the next
working key in the queue and keeps serving.

The defining constraint: **recovery is pure code — no LLM is ever in the
recovery loop.** Failure is detected by regex/exception classification,
rotation is a DB pointer move + a re-issued HTTP call, and re-validation is a
keyed `/credits` probe. So the platform heals even when the thing that's broken
*is* inference.

It is **scoped**: the platform is simply `ecosystem_id = 1`; a tenant ecosystem
gets the identical feature under its own `ecosystem_id`, gated by a per-tenant
toggle. One set of elements, parameterized by scope — never two code paths.

### Completion criteria
The current OpenRouter key can fail → the ecosystem degrades → the platform
walks its queue of securely-stored donated keys until one works → service
resumes — with zero LLM calls involved, and independently for the platform or
any tenant that has the feature enabled.

## Design principles

1. **Deterministic, LLM-free recovery.** Detection, rotation, and re-validation
   are all classification + DB + HTTP. Never call an LLM to recover from an LLM
   outage.
2. **Scope = `ecosystem_id`.** Platform is `ecosystem_id = 1`. Tenants are their
   own id. Every model row, service call, endpoint, and view takes a scope.
3. **One set of elements.** The pool table, the `KeyPoolService`, the
   submission endpoint, the failover hook, and the status view are
   scope-parameterized — not duplicated per scope.
4. **Isolation preserved.** A tenant's donated keys back **only that tenant's**
   inference. This rides the existing credential cascade
   (`ecosystem → admin`, with tenant→admin fallback forbidden), so no donated
   key ever leaks across tenants.
5. **Build on what exists.** Almost every primitive is already present (below);
   this is assembly + one table + a form + the rotation glue.

## What already exists (integration points)

| Capability | Where | Use |
|---|---|---|
| Key resolution chokepoint | `UnifiedCredentialService._get_with_cascade()` (`modules/services/credential_service.py:307`) → `_resolve_overrides()` (`modules/providers/unified_model_resolver.py:1230`) | Resolution-time active-key selection |
| Innermost LLM call | `litellm_unified.py:1261` `completion(**litellm_params)` | In-request rotate-and-retry |
| Failure classifier | `modules/providers/retry.py` `_classify_error()` | Distinguishes 401-hard / 402-credits / transient / rate-limit |
| Credit-exhaustion signals | `credit_exhaustion_signals.py` `error_message_indicates_provider_credit_exhaustion()` | 402 detection |
| Transient-auth carve-out | `litellm_prefix_guard.py` `_is_transient_auth_blip()` ("(governor)", "no cookie auth") | Don't rotate on a flap |
| OpenRouter health check | `modules/providers/openrouter.py:457` `test_connection()` → `/credits` | Validate-before-store + health beat |
| Encrypted secret storage | `UnifiedCredentialService.store_credential()` (Fernet / `APP_SECRET`) | Store donated keys (no plaintext in pool table) |
| Public unauthenticated form pattern | `modules/api/donations.py` `POST /public/checkout` (`ecosystem_slug` query) | Mirror for `add-key` |
| Rate limiting | `modules/auth/rate_limiter.py` `enforce_rate_limit()` | Throttle public submissions |
| Frontend donation form | `frontend/src/pages/InsertTokensPage.tsx`, `frontend/src/api/donations.ts` | Mirror for the key-donation card |
| Degradation + recovery (LLM-free) | `DegradationState` / `DegradationActionService` | Persisted state + recovery hook |
| Cascading config | per-ecosystem `settings.*` | The per-tenant toggle |

**Missing (to build):** the pool table, the `KeyPoolService` + rotation, the
public `add-key` endpoint + form, the health/recovery beat, the scoped status
view, and the per-ecosystem toggle/settings.

## Data model

```python
class ProviderKeyPool(Base):
    """A donated provider key available as fallback for one ecosystem."""
    id: int
    ecosystem_id: int          # 1 = platform; tenant id otherwise. INDEXED.
    provider: str              # "openrouter" (extensible)
    secrets_ref: dict          # {namespace, identifier} -> the key in
                               # UnifiedCredentialService (encrypted). NEVER
                               # store the plaintext key in this table.
    status: str                # untested | active | exhausted | auth_failed | revoked
    priority: int              # lower = tried first (default: by balance desc)
    balance_usd: float | None  # last health-check reading
    last_checked_at: datetime | None
    last_used_at: datetime | None
    donor_label: str | None    # optional attribution ("anon" by default)
    created_at: datetime
    # UNIQUE(ecosystem_id, provider, secrets_ref-identifier)

class ProviderKeyRotationEvent(Base):
    """Audit trail — every rotation, deterministic + inspectable."""
    id: int
    ecosystem_id: int
    provider: str
    from_ref: str | None       # secrets identifier or "primary"
    to_ref: str | None
    reason: str                # "auth_failure_401" | "credit_exhaustion_402" | "recovered"
    rotated_at: datetime
```

The ecosystem's **own primary key** stays where it is
(`api:<provider>:api_key` in `ecosystem_secrets`); the pool holds **donated
backups only**. Requires one Alembic migration — **author on a normal `main`
checkout, not a worktree** (down_revision staleness → multiple-heads).

## Components

### 1. Public donation form + endpoint (scoped)
A "Donate an API key" card on the donation surface. Platform donations page →
no slug → `ecosystem_id = 1`. A tenant's donation/support view →
`?ecosystem_slug=<tenant>` → that tenant's pool. Same component + endpoint.

`POST /api/donations/public/add-key` (unauthenticated, rate-limited
~5/IP/hr via `enforce_rate_limit`):
1. **Validate before store** — `openrouter.test_connection()`; reject if not
   `ok` or `balance < threshold`.
2. **Store encrypted** — `UnifiedCredentialService.store_credential(namespace="donated_llm_keys", identifier=<uuid>, ...)`.
3. **Enqueue** — insert a `ProviderKeyPool` row (`status=active`, `balance_usd`,
   `ecosystem_id` from the slug, `donor_label` optional).
4. **Respond** — thank-you only. **Never** echo the key back.

Only enqueues if the target ecosystem's `donated_keys.enabled` is true.

### 2. Secure storage
Keys live encrypted in `UnifiedCredentialService` (Fernet / `APP_SECRET`); the
pool table holds only a `secrets_ref` + non-secret metadata. No readback API.
Admin can revoke (status=revoked + delete the credential).

### 3. Deterministic failover (the heart — no LLM anywhere)
Two cooperating, scope-aware mechanisms:

- **Active-key selection (persistent).** Resolution calls
  `KeyPoolService.active_key(provider, ecosystem_id)` → the ecosystem's primary
  if not flagged-failed, else the top-priority `active` pool key for that
  ecosystem. Pure DB query at the resolution chokepoint. Subsequent calls keep
  using the promoted key until it too fails.
- **Failure → rotate (immediate).** On **401-hard** or **402** for the active
  key, a deterministic handler in `retry.py` / the circuit breaker:
  (1) marks the failed key (`auth_failed` / `exhausted`) + writes a rotation
  event, (2) advances the active pointer, (3) retries the in-flight request with
  the next key. Regex classification + DB writes + a re-issued HTTP call — no
  inference.

Transient / rate-limit / transient-auth-blip do **not** rotate (they retry the
same key) — only a *real* bad/exhausted key triggers rotation.

**Isolation:** `active_key(...)` is per-ecosystem; a tenant's pool serves only
that tenant. The existing `ecosystem → admin` cascade is unchanged (admin pool
only assists platform-class ecosystems, never tenants).

### 4. Health + recovery beat (no LLM)  *(shipped)*
`modules/tasks/donated_key_pool_tasks.py:health_check_donated_key_pools` — a
Celery beat (every 15 min, low-priority) that re-probes the pool via the provider
`/credits` check and reactivates keys that now pass (a refund/top-up, or a key
knocked out by a transient probe blip). **Recovery-only + cheap:** it probes ONLY
currently-DOWN keys, so a healthy pool fires zero calls, and it never demotes an
active key — the live failover path already drops dead keys on use.
`ProviderKeyPoolService.health_check()` does the per-ecosystem work; the beat
sweeps every ecosystem that has pool keys. (Primary-key recovery is owned
separately by the in-process circuit cooldown + `ProviderCircuitBreaker`, not
this beat.)

### 5. Per-ecosystem toggle + settings  *(shipped — cascading config)*
Resolved through `CascadingConfigManager.get_setting("donated_keys.enabled", …)`
— no bespoke env var:
- `settings.donated_keys.enabled` (bool) — governs BOTH whether the ecosystem
  accepts donated keys (the donate form) AND whether its inference falls back to
  the pool. Cascades **ecosystem → admin (platform) → hardcoded default `true`**,
  so the feature is on everywhere by default; an operator opts an ecosystem (or
  the whole platform, via the admin ecosystem) out. `ProviderKeyPoolService.is_enabled()`
  reads it; the pool stays inert until a key is donated, so default-on is safe.
- **Operator UI:** Settings → **Donated Keys**
  (`/ecosystem/<slug>/settings/donated-keys`; `GET/PUT/DELETE /api/settings/donated-keys`)
  — toggle + "reset to inherited" (shows whether the value is inherited).
- **Seed knob:** a package `ecosystem.yaml` may declare a top-level
  `donated_keys: { enabled: false }` (lifted into `settings` by the seeder like
  `operating_modes`); only needed to opt OUT, since the default is enabled.
- `settings.donated_keys.usage_scope` (`ambient_only` | `all`) — *planned* privacy
  control (whether donated keys back all inference or only non-sensitive ambient
  work). Deferred: enforcement needs request-mode plumbing through credential
  resolution; the `enabled` toggle ships first.

### 6. Scoped status view + admin  *(shipped)*
Public aggregate (`GET /key-pool/public/status`: count + ~fallback $) renders on
the donate page (Phase 2 `DonateKeyCard`). Admin management is in **Settings →
Donated Keys** beneath the toggle: `GET /key-pool/admin/keys` (masked — a ref
handle, status, balance, donor, last-checked; never the plaintext key) with
per-key `POST …/{id}/retest` (re-probe + reconcile), `…/revoke`, and
`…/reactivate` — all `require_ecosystem_admin_or_superuser`, ecosystem-scoped.

## Failover flow (completion-criteria walkthrough)

```
LLM call (ecosystem X) → resolve key = KeyPoolService.active_key(openrouter, X)
   → X primary (healthy) ──────────────► call succeeds
   → X primary 402 (out of credits)
        retry.py classifies "budget"  → mark primary failed (DB) + rotation event
        active_key now returns top donated key in X's pool
        in-request retry with donated key ──► call succeeds   [recovered, no LLM]
   → later: health beat probes primary's /credits; refunded → status active
        active_key returns primary again                       [restored, no LLM]
```

## Failure signals → action

| Signal | Detected by | Action |
|---|---|---|
| 401 invalid key (hard) | `retry.py` auth patterns + `LLMAuthenticationError`, **minus** transient-blip carve-out | mark key `auth_failed`, **rotate** |
| 402 out of credits | `error_message_indicates_provider_credit_exhaustion()` / `LLMBudgetError` | mark key `exhausted`, **rotate** |
| 429 rate limit | `LLMRateLimitedError` | backoff, **same key** |
| 5xx / DNS / timeout | transient patterns | short backoff, **same key** |
| "(governor)" / "no cookie auth" | `_is_transient_auth_blip()` | transient, **same key** |
| DB / ORM error | type/module blocklist | fail request, **never** rotate |

## Security & privacy

- **Validate before store; never read back.** Encrypted at rest (`APP_SECRET`).
- **Rate-limit** public submissions; anonymous donor by default.
- **Abuse:** keys are billing credentials, not code — but a donated key's owner
  **can see traffic routed through it** in their own OpenRouter dashboard
  (usage, and per their settings, prompt content). The form **discloses** this;
  `usage_scope=ambient_only` (default) keeps tenant-private chat off donated
  keys. A tenant may opt into `all` knowingly.
- **Isolation:** per-ecosystem pools; no cross-tenant or implicit tenant→admin
  pooling.
- **Revocation:** admin revoke removes the key from rotation immediately.

## Phased plan

1. **Engine (proves completion criteria).** `ProviderKeyPool` +
   `ProviderKeyRotationEvent` models (+ migration on `main`), `KeyPoolService`
   (scoped `active_key` / `rotate` / `record`), the rotate-on-401/402 hook in
   `retry.py`, and resolution-time active-key selection — all taking
   `ecosystem_id`. Seed a backup key via CLI/admin to prove platform failover.
2. **Intake.** Public `add-key` endpoint (validate→store→enqueue, scoped) + the
   donate-a-key card on the platform donation surface, then the tenant surface.
3. **Toggle + tenant view.** `donated_keys.enabled` / `usage_scope` settings,
   the scoped status component beside tenant donation stats, gating the form +
   pool on the toggle.
4. **Resilience + ops.** Health/recovery beat, admin pool view, donor
   attribution, rotation observability.

## Future

- **Other providers.** `provider` is a column from day one; add Anthropic /
  OpenAI by giving each a `test_connection`-style health probe + the same pool
  rows. The rotation logic is provider-agnostic.
- **Smarter ordering.** Balance-weighted or round-robin across healthy keys to
  spread donor cost.
