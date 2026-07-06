# External Comms — Deferred Ops Checklist

**Status**: action items, run when convenient
**Parent**: [`EXTERNAL_COMMS_ROADMAP.md`](EXTERNAL_COMMS_ROADMAP.md)

This is the operator checklist for things that need a re-seed, rebuild,
or in-DB action to take effect. Built up as comms PRs landed without
the platform being ready to receive their seed/rebuild artifacts.

Run these in any order; nothing is mutually dependent. Mark items
complete as you do them.

## Re-seed admin ecosystem

The admin ecosystem YAML at
`imports/packages/platform/ecosystems/admin/ecosystem.yaml` has been
extended with several new `settings.*` defaults that flow to every
tenant via the cascading config. Re-seed to push them into the DB:

```bash
docker exec laborforge-dev-api-1 python -m modules.seed_complete_database
```

Settings added across recent PRs:

- [ ] `settings.comms_preferences.anomaly_action_mode = "warn"` — PR #66
- [ ] `settings.comms_preferences.tcpa_windows.default = {start: "08:00", end: "21:00"}` — PR #66
- [ ] `settings.comms_preferences.budgets = {daily_usd: null, monthly_usd: null}` — PR #66 (placeholder; advisory until budgets are enforced)
- [ ] `settings.compliance.healthcare_mode = false` — PR #71

These are all benign defaults; tenants that have already set their own
versions in `ecosystem.settings` keep their overrides. The seeder
deep-merges, doesn't clobber.

## Container rebuild for new dependency

PR #65 (TCPA enforcement) added `phonenumbers ^8.13.0` to
`pyproject.toml`. Confirm the image was rebuilt — not just restarted —
after that merge. Symptom of missing rebuild: TCPA tests fail with log
lines `[TCPA] phonenumbers not installed; TCPA enforcement disabled`,
and every TCPA check silently passes (fail-open).

```bash
# Verify
docker exec laborforge-dev-api-1 python -c "import phonenumbers; print(phonenumbers.__version__)"
# If ImportError:
docker compose -f docker/docker-compose.dev.yml build api && \
  docker compose -f docker/docker-compose.dev.yml up -d api worker worker-low celery-beat
```

- [ ] `phonenumbers` import succeeds inside the running api container.

## Verification suite — run once everything's restarted

After re-seed + rebuild, confirm green:

```bash
docker exec laborforge-dev-api-1 pytest tests/unit/comms/ tests/unit/messaging/ -v --tb=short
```

Expected: ~155+ passing, 0 failing. The TCPA test suite specifically
needs `phonenumbers` actually installed to avoid silent fail-open.

- [ ] Full unit suite green.
- [ ] Smoke test still green: `lf tools call smoke` (suite=mcp + suite=all).

## Production deploy: env profile flag

PR #67 added `LABORFORGE_ENV=prod` → fail-hard mode for the
per-provider circuit breaker + send-rate anomaly detector when Redis
is unreachable. The platform already requires `LABORFORGE_ENV=prod`
for the prod profile; no additional env var is needed.

If you're staging a prod cutover for the first time after this lands:

- [ ] Confirm `LABORFORGE_ENV=prod` is set in the prod docker-compose
      override (`docker/docker-compose.prod.yml` or equivalent).
- [ ] Confirm Redis is reachable from the api / worker / celery-beat
      containers (no graceful fall-through to in-mem state in prod).
- [ ] Verify prod boot doesn't raise `CommsRedisRequired` unexpectedly
      — that means Redis is down at boot time and needs to be fixed
      before turning customer traffic on.

## Deferred hardening items (now unblocked)

Three items in [`EXTERNAL_COMMS_PRODUCTION_HARDENING.md`](EXTERNAL_COMMS_PRODUCTION_HARDENING.md)
were specifically deferred until the in-flight queue cleared (PRs
#67–#72 all landed 2026-04-26). They're ready to pick up as standalone
follow-ups:

- [ ] **P1-3** — Provider instance caching (LRU + TTL). Pairs with an
      `httpx.AsyncClient` lifecycle refactor on the providers (long-
      lived client per (tenant, provider), close on TTL expiry).
- [ ] **P1-5** — DRY refactor of `instrumented_send` async/sync
      wrappers. ~250 lines of duplicated logic to consolidate via a
      shared `_BaseSendInstrument` helper. No behavior change.
- [ ] **P2-3** — Backpressure signal upstream when DLQ approaches the
      per-tenant cap. New constant `SOFT_PENDING_PER_TENANT = 5_000`
      (half of `MAX_PENDING_PER_TENANT`); crossing it emits
      `COMMS_BUDGET_WARNING`; crossing the hard cap raises
      `SendRateAnomalyExceeded` for new sends to that (tenant, channel).

## Inbound webhook URLs — register with providers

The Phase 1 inbound dispatcher is wired but no tenant has registered
the webhook URLs with their provider yet. When a tenant wants live
inbound:

- [ ] **Twilio WhatsApp**: in the Twilio console, set the WhatsApp
      sender's "When a message comes in" webhook to
      `https://<host>/api/messaging/webhooks/twilio_whatsapp/{ecosystem_id}`.
- [ ] **Telegram**: call Telegram's `setWebhook` with
      `url=https://<host>/api/messaging/webhooks/telegram/{ecosystem_id}`
      and `secret_token=<the value in CommsProviderInstance.config.webhook_secret_token>`.

The webhook router refuses any provider whose
`supports_signed_webhooks()` returns False, so no tenant can
accidentally expose an unsigned inbound surface — the gate is per-
provider in code.

## Future ops items (not yet shipped)

These belong here when the corresponding PR lands:

- Apple BCSP partner approval lead time (4–8 wk) — start the paperwork
  before iMessage provider engineering begins.
- Meta WhatsApp template approval workflow — admin UI + template
  registry table; until then, sends outside the 24-hour customer-
  service window get refused with Twilio error 63016.
- Voice (LiveKit + ElevenLabs ConvAI + Deepgram) — agent-facing tools
  not yet wired; existing voice infra is half-built but no MCP surface
  for inbound-call handling.
