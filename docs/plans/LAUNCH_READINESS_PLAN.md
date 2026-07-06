# Launch Readiness Plan — External Integrations

Source: full-stack integration audit (2026-07-02, six-domain fan-out over
payments, social/messaging, model providers, storage/email, MCP fleet,
auth/deploy). This plan tracks the **code work** needed before launch;
credential provisioning and browser-based tire-kicking are follow-up phases.

## Audit verdict (short form)

- **Solid, creds-only**: Stripe subscriptions backend, Discord/Slack/Telegram/
  Twilio messaging, 16 model providers, S3/GCS/Azure/MinIO/local storage,
  SSO (Google/Microsoft/Apple), external agent gateway, webhook framework.
- **Functional, rough edges**: donations backend (no public UI), ActivityPub
  federation, GCP deploy (no IaC/TLS), Prometheus+OTEL observability,
  calendar/PM OAuth integrations, Browserbase (silent fallback).
- **Slop found**: Cloudflare R2 provider (imports `aiobotocore`, not in deps —
  can never load), GitHub storage provider (incoherent), `providers/analytics.py`
  stub, SMS/push notification channels (preference flags with no sender),
  `TEST_MODE` LLM stub with no prod guard, **email verification dispatch broken**
  (`EmailVerificationService` calls a nonexistent `EmailService.send_template_email`),
  search MCP server missing its `imports/packages` YAML.
- **Missing**: magic-link auth, public pricing/billing page, public donate page,
  Twitter/X + Reddit + LinkedIn + Meta posting (out of scope for launch), Sentry,
  Terraform.

## Workstreams

### WS1 — Auth: magic links + fix broken verification email (2026-07-02)
- [x] Fix `EmailVerificationService.send_verification_email` to use the real
      `EmailService(db, ecosystem_id).send_email(...)` API (was a silent
      AttributeError → verification emails never sent). Sends via the admin
      ecosystem (id=1) default provider; owns its session (fire-and-forget).
- [x] `MagicLinkToken` model + migration `97945b596309` (mirrors
      `EmailVerification`: sha256 token hash, single-use, 15-min expiry,
      requesting-IP audit column).
- [x] `MagicLinkService` alongside `EmailVerificationService`.
- [x] `POST /auth/magic-link/request` (enumeration-safe: always 200; per
      IP+email rate limit; 60s cooldown; respects lockout) and
      `POST /auth/magic-link/verify` (browser-first: sets the same HttpOnly
      `auth`/`refresh_token` cookies as `/auth/login-cookie`; MFA accounts get
      the standard `mfa_token` handshake completed via `/auth/login-cookie/mfa`;
      SecurityAudit events on success/failure).
- [x] Frontend: LoginPage "Email me a sign-in link" + `/login/magic` verify
      page (handles MFA step inline).
- [x] Unit tests: `tests/unit/auth/test_magic_link.py` (service lifecycle +
      endpoints, enumeration safety, replay, cookie session round-trip).

### WS2 — Storage provider cleanup (2026-07-02)
- [x] `cloudflare_r2.py` rewritten on boto3 (S3-compatible endpoint), real
      `BaseStorageProvider` interface; old file also had an undefined-name bug
      and placeholder keys in multipart paths. Factory `required_packages` →
      `["boto3"]`.
- [x] `github.py` evaluated: **kept** — coherent, complete, backed by a
      550-line unit suite; only defect was an unused import (removed).
- [x] ~~Delete `modules/providers/analytics.py`~~ **Audit premise was wrong**:
      it's the live GA4 read-provider factory (imported by
      `analytics_snapshot_tasks`, `ga_analytics_snapshot_service`); the
      NotImplementedError is a normal ABC method. Left untouched.

### WS3 — Safety guards & registry hygiene (2026-07-02)
- [x] `TEST_MODE` guard: `_test_mode_active()` refuses the stub path when the
      environment classifies as production (fail-closed), one CRITICAL log.
- [x] Browserbase→Playwright fallback now logs a warning and returns
      `requested_backend`/`fallback_reason` metadata (config-missing and
      runtime-error fallbacks both covered).
- [x] Search MCP package: YAML existed but listed 5 of 11 tools — synced tool
      list + params; `TAVILY_API_KEY` expressed as optional `config_schema`
      slot (manifest controls `required_secrets` and is Ed25519-signed; its
      stale `components.tools: 4` count left for the reset's re-signing step).

### WS4 — Test debt on launch-path integrations (2026-07-02)
- [x] `test_slack.py` (53 tests). Found two real inbound-classification bugs,
      both **fixed** in `slack.py`: self-message echo loop (own messages
      re-triggered the agent) and `bot_id` ignored (other apps' messages
      surfaced as human).
- [x] `test_node.py` (29 tests).

### WS5 — Revenue frontend (2026-07-02)
- [x] Public pricing page at `/pricing` (`PricingPage.tsx` +
      `components/billing/`): tier cards, monthly/yearly toggle, current-plan
      badge, billing-portal button, checkout redirect, `is_custom` contact
      state. Also fixed backend falsy-zero bug ($0 prices serialized as null)
      in `modules/api/subscriptions.py`.
- [x] Donate page **already existed** (`/donate`, InsertTokensPage) — added
      the missing post-checkout success/cancel handling
      (`DonationCheckoutResult`), explicit same-page return URLs, thank-you
      config actually rendered.
- [ ] `/pricing` on subdomain/tenant layouts; usage/limits UI (client
      functions exist, no surface yet).

### Deferred (post-launch or operator tasks)
- SMS/push notification channels: either implement a Twilio SMS sender for the
  notification system or hide the `sms_enabled`/`push_enabled` toggles.
- Sentry integration; Grafana dashboards; Terraform/IaC; TLS automation.
- Social posting integrations (X/Reddit/LinkedIn/Meta) — new provider work.
- Stripe operational setup: keys, dashboard products, price IDs into
  `imports/packages/platform/system/subscriptions.yaml`, webhook registration.
- Credential provisioning pass (LLM keys, BRAVE_API_KEY, OAuth apps).

## Verification path

Containers bind-mount the **main checkout**, not this worktree. Run tests
against the worktree with an overlay mount:

```bash
docker compose -f docker/docker-compose.dev.yml run --rm --no-deps \
  -v "<worktree>:/app" api pytest tests/unit/... -v --tb=short
```

Same trick for `alembic revision --autogenerate` (drop `--no-deps` so the
postgres dependency is reachable).
