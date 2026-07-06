# Prod Reset / Launch Checklist — 2026-06 cycle

Single working doc to get prod ready for the next reset, consolidating the
ongoing threads (slugs, conversation_metadata, dev profile, payments, the live
prod forensic sweep) + the launch gotchas. Topical deep-dives are linked, not
duplicated. **The PR-state section (§1) is a dated snapshot — re-check before
acting.** Last updated 2026-06-14.

## The plan (sequence)

1. **Land remaining code PRs to `main`** (§1).
2. **Dev E2E reset first** with the new `dev` (federated-minimal) profile — cheap,
   validates the session's fixes before spending prod credits (§3). See
   [FEDERATION_LOCAL_DEV.md](../features/FEDERATION_LOCAL_DEV.md) for federation
   wiring, nginx routes, and connect-without-full-reset steps.
3. **Prod**: deploy `main` → rebuild images → `prod_launch` seed → post-seed
   verify (§4). Set the env overrides (§2) and verify provider health *before*
   seeding.

---

## §1. Code — on `main` before the reset

The reset seeds from `main` **and rebuilds the prod image**, so every merged PR
takes effect (Stripe SDK install, MCP healthcheck fix, openapi fix, slug +
metadata fixes, etc.).

**Merged ✅ (this cycle's fixes):**
- Slugs: agent name+hash #842, workflow #845, content taxonomy #846, doc #847
- `conversation_metadata` JSONB write-loss (MutableDict) #848; onboarding `stage` #840
- Summarizer / MCP crash-loop / circuit traps #823, #832, #833, #834, #835; readiness stuck-escape #836
- Vector-enrichment perf #838; job-template stale-draft recovery #839
- Activity-readiness gate #826; dev = federated-minimal #854, #859
- Monetization keystone doc #868

**Open — decide before reset:**
- [ ] **#872 — payments Phase 0** (Stripe SDK dep + `/openapi.json` 500 fix). *Recommended: merge.* The dep install needs the rebuild; the openapi fix restores `/docs`. No operational risk on its own (Stripe stays inert without keys).
- [ ] **Concurrent work (confirm with owners):** #871 / #873 (agent operating modes), #874 (public ecosystem members). Decide land-vs-after for each.

---

## §2. Prod env / config (operator) — CRITICAL footguns

- [ ] **VM `.env` provider overrides.** Prod compose defaults are an *unexecuted* GCP cutover: `SECRETS_PROVIDER:-gcp` + `DEFAULT_STORAGE_PROVIDER:-google_cloud` (docker-compose.yml:146/150/285/287/344/346/392). `gcp` black-holes platform credential reads; `google_cloud` seeds the literal `${GCS_BUCKET_NAME}` → all uploads fail. **The VM `.env` MUST set** `SECRETS_PROVIDER=database` and `DEFAULT_STORAGE_PROVIDER=local` (or fully-configured real GCP). See [CREDENTIAL_ARCHITECTURE.md](../architecture/CREDENTIAL_ARCHITECTURE.md).
- [ ] **Trust-domain secrets** independently generated in prod: `APP_SECRET` (encryption), `AUTH_SECRET` (user JWT), `INTERNAL_SERVICE_JWT_SECRET` (service-to-service).
- [ ] **Seed profile + MCP env are fail-closed to prod.** With `ENVIRONMENT=production` and `LABORFORGE_ENV` unset, it resolves to the `prod` MCP profile + `prod_launch` seed. Do **not** reintroduce a dev default (the 06-13 footgun).
- [ ] **Provider health BEFORE seeding.** If the platform chat-default model is rate-limited/down upstream, the seed bakes ~40/63 agents `is_active=False` into the run (the 06-13 failure). Verify the chat default is healthy + OpenRouter credits loaded *before* kicking the seed.
- [ ] **Credits sized for `prod_launch`.** Onboarding + image-gen + the summarizer backlog drain. Image-gen ≈ $0.068/img; summarizer ≈ 83% of input tokens (dominant lever). Budget deliberately.

---

## §3. Pre-reset verification — dev E2E first (cheap)

- [ ] Rebuild the CLI so the new profiles/fixes are in the binary: `cd cli && make local`.
- [ ] **Dev E2E reset** with the new `dev` profile (= `local_dev_federated`, #859): minimal local + federation peer to prod, ~$0 idle. `lf reset` → profile `dev`.
  - Expect the **"Federating with production" step to WARN** if prod's deployed code doesn't serve the federation Instance Card yet — fail-open, **not** a failure (prod hasn't shipped recently).
- [ ] **No-LLM smoke gate** (before any credits): `lf tools call smoke` (or `docker exec laborforge-dev-api-1 python tests/smoke_test_tool_integration.py`).
- [ ] Spot-confirm the session's fixes on the dev reset: onboarding `stage` advances (not frozen), no MCP crash-loops, `/openapi.json` → 200, agent slugs are `name-hash`, no degradation cascade.

---

## §4. Prod reset / deploy

- [ ] Deploy `main` to the VM + **rebuild images** (installs `stripe` from #872, picks up all merged fixes).
- [ ] Run the `prod_launch` seed (CLI reset / deterministic seed).
- [ ] **Post-reset: re-bootstrap the external agent** — `lf` reset wipes the registered Local Coding Agent; the cached token then auths as the wrong agent. Run `bootstrap_local_coding_agent(db, force=True)` (recipe in [LAUNCH_READINESS_CHECKLIST.md](../development/LAUNCH_READINESS_CHECKLIST.md)). The CLI reset attempts this with retries; verify it succeeded.
- [ ] **Post-seed verify (live):** degradation states clean; agents active per consent; content vectorizing; **`mcp-search` + `mcp-agent-control` now healthy** (the #834/#835 fix — they were crash-looping 2,000+× pre-fix); summarizer draining; `/openapi.json` 200; smoke green.

---

## §5. Operator decisions (launch-day, not code)

- [ ] **Summarizer backlog**: ensure credits + healthy provider so the ~722-doc backlog drains (else discovery cards stay sparse) — or accept gradual post-launch fill.
- [ ] **Conditional consent**: review the conditions of agents at `conditions_pending` (16 on the last run — a real "consented-with-conditions" outcome, activity-allowed by design). Confirm the review surface (consent notification "Approve & Enable" / admin MCP `condition_resolution_tools`) is visible in the UI.
- [ ] **Image-gen budget**: ecosystem logos/covers on by default; agent AI avatars off unless `ENABLE_AGENT_AVATAR_SEEDING=true`.
- [ ] **Payments scope**: is Phase 1 (test-mode donations) in scope for *this* launch? Gated on an operator Stripe account (test keys + products + webhook). See [MONETIZATION_ARCHITECTURE.md](../architecture/MONETIZATION_ARCHITECTURE.md). If yes, the donation-page + price-sync + e2e follow once the account exists.

---

## §6. Deferred / post-launch (captured, not blocking)

- Payments Phases 1–4 (donation page, `EcosystemBalance` wallet + per-tenant `billing_mode` for free/donation/subscription/usage, Connect/payouts) — [MONETIZATION_ARCHITECTURE.md](../architecture/MONETIZATION_ARCHITECTURE.md).
- Slug scope-rescopes (`TestSuite`/`EvalDataset`/`GitSyncSource` → per-ecosystem; needs migration) — [SLUG_ARCHITECTURE.md](../architecture/SLUG_ARCHITECTURE.md).
- Dev-profile refinement: use `dev` + `lean_mcp` toggle for admin-tier MCP footprint (replaces removed `admin_only` profile).
- mcp-content vector-enrichment N+1 batching (the larger N+1 beyond the #838 log/count fix).
- `conversation_metadata`: #848 wrapped the column in `MutableDict`, fixing the write-loss class platform-wide; remaining is just nested-mutation edge cases (need `flag_modified`).

---

## §7. Topical docs (linked, not duplicated)

| Area | Doc |
|---|---|
| Dev rehearsal reset path + post-reset bootstrap + smoke gate | docs/development/LAUNCH_READINESS_CHECKLIST.md |
| Models / tiers | docs/architecture/LAUNCH_MODELS.md |
| Memory / RLS roles | docs/architecture/MEMORY_LAUNCH_CHECKLIST.md |
| Credential trust domains | docs/architecture/CREDENTIAL_ARCHITECTURE.md |
| Provider isolation | docs/deployment/PROVIDER_ISOLATION_RUNBOOK.md |
| RLS rollout | docs/deployment/RLS_EXTENSION_RUNBOOK.md |
| Workflows | docs/architecture/WORKFLOW_LAUNCH_READINESS.md |
| Voice / browser public surface | docs/architecture/VOICE_BROWSER_PUBLIC_LAUNCH.md |
| Payments | docs/architecture/MONETIZATION_ARCHITECTURE.md (+ legacy PAYMENTS_LAUNCH_PLAN.md) |
| Slugs | docs/architecture/SLUG_ARCHITECTURE.md |

**Incident forensics:** write-ups in [`docs/incidents/20260613-prod-run/`](../incidents/20260613-prod-run/). Read-only probes: [`scripts/debug/live_forensic.py`](../../scripts/debug/live_forensic.py), [`pass2.sql`](../../scripts/debug/pass2.sql), [`log_sweep.sh`](../../scripts/debug/log_sweep.sh). Raw CSV/tgz dumps stay local under `prod-forensics/` (gitignored). Full index: [`scripts/debug/README.md`](../../scripts/debug/README.md).
