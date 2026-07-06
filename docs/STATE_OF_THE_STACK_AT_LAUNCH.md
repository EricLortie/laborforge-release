# State of the Stack at Launch

**Status:** Assessment / snapshot
**Last updated:** 2026-06-26
**Method:** Static code analysis of the repository (multi-subsystem deep dive).
**Not re-verified by a live boot _for this write-up_** — the 37+ container stack
was not run during this analysis. (The platform itself is not untested: it has
run in production and locally many times and has served millions of tokens
through its instances. The caveat is about *this document's* method, not the
software's maturity.) Verdicts are from reading code, compose files, seed
contracts, and migrations; a few runtime behaviors (esp. "does it pass health
on boot from a *clean* clone") are inferred, not observed here. Treat "Works"
as "wired and complete in code." Open uncertainties are listed per section.

This document answers: **what actually functions in a fresh, source-available
install, and what doesn't?** It complements
[`SOURCE_AVAILABLE_READINESS.md`](SOURCE_AVAILABLE_READINESS.md) (which covers the
release mechanics) by mapping the functional surface.

---

## TL;DR

- **The stack is more complete than "can't create agents/ecosystems" suggests.**
  Runtime creation of both agents and ecosystems is fully wired (backend
  service → REST → UI). The real gaps are (a) **no tenant self-service** —
  ecosystem creation is superuser-only, and (b) **first-run friction** for a
  keyless install.
- **The core agent loop is real and graceful.** `/messages/stream` →
  `ConversationGraphExecutor` → provider factory → LangGraph streaming is
  complete end-to-end, with layered graceful failure when no LLM key is
  present (SSE error events, not crashes).
- **The blocker to a *useful* install is credentials, not code.** Without an
  LLM provider key in `ecosystem_secrets`, infrastructure boots and tools/
  janitors run, but agents can't actually respond.
- **Default seed profile assumes funded providers.** A keyless install must use
  `lf reset --profile minimal`, or the strict integrity gates can fail the seed.
- **The default superuser (`admin@example.org`) ships with a blank password**
  (SSO-only). A fresh operator has no interactive admin login out of the box.
- **CI only gates unit tests.** All integration/e2e/smoke and real
  agent-execution flows are auto-skipped in CI — so the end-to-end loop is
  unverified by automation.

---

## Capability matrix

| Capability | Verdict | Notes |
|---|---|---|
| Infra boots (postgres/redis/chroma/api/workers) | **Works** | Dev compose has insecure default secrets; only `INTERNAL_SERVICE_JWT_SECRET` is hard-required. |
| Seed completes **without LLM keys** | **Partial** | Only `--profile minimal` (`oss_minimal`, admin ecosystem only) is designed to succeed keyless. Default `standard` expects funded providers. |
| Create **agent** at runtime | **Works** | `POST /api/agents`; any ecosystem member; full UI. |
| Create **ecosystem** at runtime | **Partial** | Works, but **superuser-only**; no tenant self-service path. |
| Add agents/ecosystems "as code" (import) | **Works** | Package import + YAML seeder is the canonical bulk path. |
| User **register** | **Partial** | Endpoint works but **closed by default** (invite-required / signup disabled). |
| User **login (password)** | **Works** | bcrypt + HS256 JWT, sessions, MFA. |
| Login as the seeded superuser | **Broken (by default)** | Seeded superuser has a blank password → SSO-only. |
| SSO login | **Partial** | Code complete; no providers configured on a fresh install. |
| Multi-tenant isolation | **Works** | Per-route membership checks + memory RLS. (Enforcement is per-route, not global middleware.) |
| Core agent chat/execution | **Works** | Fully wired; needs an LLM key to actually respond; graceful without. |
| Providers / credential resolution | **Works** | 12 providers; file→DB→cache→env cascade. |
| Memory (store/recall) | **Works** | RLS-enforced; degrades to lexical search without an embedding key. |
| MCP servers | **Works** | 45 compose services / 54 packages; framework real. |
| External tool gateway | **Works** | `/api/external/tools/*`, mounted, token-auth. |
| No-LLM smoke suite | **Works** | `lf tools call smoke`; never triggers inference. |
| Celery background jobs | **Works** | ~191 scheduled; mostly cheap/no-LLM janitors. |
| Frontend build | **Works** | Vite builds; never typechecks (~575 latent `tsc` errors). |
| Degradation/integrity auto-disable | **Works** | Real; flips `agent.enabled`/`ecosystem.is_active` on sustained errors. |

---

## 1. Bootstrap, first-run & seeding

**Path from clean clone:** the `lf` Go CLI `reset` tool
(`cli/internal/tools/lifecycle/reset.go:144`) orchestrates ~12–15 steps:
compose down → wipe volumes → start postgres/redis/chroma → start API (180s
health wait, `reset.go:361`) → pg extensions + `alembic upgrade head`
(`reset.go:378`) → start workers/MCP → sign packages → pre-seed analyzer gate
→ `scripts/seed/run_seed.py` (`reset.go:1036`) → consent convergence → health
→ ecosystem validation → bootstrap Local Coding Agent with 5 retries
(`reset.go:679`).

**Hard gates / requirements:**
- `config/api_keys.yaml` is a **hard gate, checked twice** — the CLI refuses to
  reset without it (`reset.go:154`) and `run_seed.py:451` exits 10 if absent.
  It's gitignored; only `config/api_keys_template.yaml` ships. *A fresh clone
  cannot reset until the user copies the template* (existence, not validity, is
  what's checked).
- Dev compose hard-fails only on `INTERNAL_SERVICE_JWT_SECRET`
  (`docker-compose.dev.yml:76`); `APP_SECRET`/`AUTH_SECRET`/`POSTGRES_PASSWORD`
  have insecure dev defaults, so dev boots without a `.env`. Prod marks all
  three REQUIRED (`docker/env.template`).

**What seeding creates:** 9 ecosystems ship on disk (`admin, athenaeum, brand,
eric, hipster-energy, polygone, public, social, sonder-uncertainly`). The
default `standard`/`local_launch_dev` contract seeds all 9 with dozens of
agents; **`oss_minimal` seeds only `admin`**. One seeded superuser,
`admin@example.org` (blank password). Plus provider-model catalog, jobs, MCP
instances, social rooms, documents, workflows.

**First-run verdict: PARTIAL — keyless install needs `--profile minimal`.** The
CLI default profile `standard` resolves to `SEED_PROFILE=local_launch_dev`
(`reset_options.go:1584`), which `extends prod_launch` and keeps strict proofs
(memory/ontology/RAG/onboarding) that need a funded LLM/embedding provider. A
keyless default reset risks **exit 16** (onboarding audit) / **exit 15** (final
integrity gate, strict by default, `run_seed.py:1600`). The keyless path
exists but is opt-in: `--profile minimal` → `oss_minimal` sets the strict audits
to `false` so the seed completes.

**Fresh-user minimum path:**
1. `cp config/api_keys_template.yaml config/api_keys.yaml` (mandatory).
2. Dev: nothing else. Prod: set APP_SECRET / AUTH_SECRET / INTERNAL_SERVICE_JWT_SECRET.
3. `lf reset --profile minimal --confirm` if you have **no** LLM keys.
4. To log in: configure SSO matching `admin@example.org`, or edit admin
   `users.yaml` to add your own email / set a password.

*Uncertainty:* whether a keyless `standard` reset reliably fails vs limps to a
warning depends on runtime circuit timing and environment resolution — not run
here. Whether placeholder `api_keys.yaml` values are tolerated end-to-end (vs
rejected at provider-model sync) is unconfirmed; only the file-existence gate
is certain.

## 2. Ecosystem & agent lifecycle

**This corrects a common assumption — both CAN be created at runtime.**

- **Agent creation — WORKS** for any ecosystem member (superuser anywhere):
  `POST /api/agents` (`modules/api/agents.py:784`) → `AgentService.create(...)`
  (`modules/services/entity_management/agent_service.py:155`), gated by
  membership + feature flags + subscription limits. Full 7-tab UI
  (`AgentEditPage.tsx`, `AgentFormContainer.tsx`), route `agents/new`.
- **Ecosystem creation — WORKS but superuser-only.** Three live paths:
  `POST /api/admin/ecosystems` (`modules/api/admin.py:105`, router-level
  superuser dependency), a duplicate route at `auth.py:1521`, and an onboarding
  draft→activate wizard (`onboarding.py:321`/`:481`). UI:
  `SuperadminEcosystemOnboardingPage.tsx` (4-step wizard, `requireSuperuser`).
  `MyEcosystemsPage` is a picker with **no create affordance**.
- **Supported bulk path:** package import ("agents/ecosystems as code") via
  `modules/api/ecosystem_migration.py:330` + the YAML seeder — functional, not
  the only path.

**Risks / smells:**
- **No tenant self-service** ecosystem creation — end users can't create their
  own ecosystem (`auth.py:1558` enforces `require_superuser`). *This is likely
  what was perceived as "can't create ecosystems."*
- **Convergence violations:** the `auth.py` and onboarding paths use direct ORM
  `Ecosystem(...)`/`Agent(...)` writes, bypassing the `EcosystemService`
  convergence spine that `CLAUDE.md` mandates — rows may diverge (skipped
  post-create hooks/versioning).
- **Duplicate `POST /api/admin/ecosystems`** (admin.py vs auth.py) — registration
  order determines which wins; the later-mounted `auth.py` direct-ORM version
  may shadow the service-routed one.

## 3. Auth, users & multi-tenancy

- **Login (password): Works** — custom endpoints in `modules/api/auth.py`
  (`/auth/register` `:753`, `/auth/login` `:503`, `/auth/login-cookie` `:1106`,
  refresh/MFA). bcrypt (12 rounds, `modules/security/passwords.py:30`), HS256
  JWT signed with `AUTH_SECRET` (fail-closed), 1h access / 7d refresh + server
  session rotation.
- **Self-registration: closed by default** — `custom_register` consults the
  participation policy; defaults are `self_signup_enabled=False` /
  `invite_required=True` (`cascading_config.py:4154`), and admin
  `ecosystem.yaml:2071` sets `public_signup_enabled: false`. Returns 403 unless
  the operator flips the flag or uses an invite (legacy
  `ALLOW_OPEN_REGISTRATION=true` override exists).
- **Default superuser: blank password.** `admin@example.org`
  (`admin/users.yaml`), `is_superuser: true`, `hashed_password: ""` (SSO-attach
  by email). Login-cookie rejects blank-password users (`auth.py:1141`). **No
  hardcoded credentials anywhere.** A fresh operator must wire SSO or set a
  password manually.
- **SSO: Partial** — code complete; providers load from the `OAuthProviderConfig`
  DB table; `config/sso_secrets.yaml` is gitignored (template only); unconfigured
  on a fresh install.
- **Multi-tenancy: Works** — ecosystem resolved via `X-Ecosystem-Slug`
  (subdomain) → custom domain → `X-Ecosystem-ID` → path (dev)
  (`dependencies.py:38`). Membership/superuser checks are **per-route helpers**
  (`access.py:23`), **not global middleware** — any router that forgets to call
  them is unguarded (not audited across all ~220 routers).

## 4. Core agent runtime (chat / providers / memory)

- **Execution path: WORKS end-to-end.** Real files are under
  `modules/conversations/` (not `modules/langgraph/`): authenticated
  `POST /{slug}/messages/stream` → `add_message_stream()`
  (`conversations.py:5534`, SSE) → `ConversationGraphExecutor.execute_turn()`
  → `GraphFactory` builds the graph and calls `get_llm_client()`
  (`graph_factory.py:2474`) → `graph.astream_events(...)`
  (`graph_executor.py:4331`) → persists messages. A pre-execution gate
  (`graph_executor.py:2026`) blocks with `ECOSYSTEM_INACTIVE`/`AGENT_DISABLED`
  before any LLM call.
- **No-key behavior: graceful, no crash.** Keys resolve from `ecosystem_secrets`
  via `UnifiedCredentialService.get_provider_credentials()`
  (`credential_service.py:424`); missing/expired keys raise typed errors that
  map to SSE `error`/`quota_exhausted`/`rate_limited` events with a correlation
  ID — never an HTTP 500.
- **Providers: Works** — 12 text-gen providers allowlisted (`factory.py:18`):
  openai, anthropic, gemini, ollama, openrouter, huggingface, mistral, cohere,
  together, perplexity, groq, deepseek; LiteLLM unified dispatch + native
  clients. Cascade: cache → ecosystem DB secret → optional admin fallback
  (disabled for tenants by default).
- **Memory: Works (not aspirational)** — `LaborForgeMemoryStore`
  (`memory_store.py:300`) hybrid retrieval (pgvector dense + tsvector/trigram
  lexical + optional rerank). RLS is real (migration `7a1e9c0b2d4f` FORCEs RLS +
  `tenant_isolation` policies); writes under a non-BYPASSRLS role raise
  `PermissionError` (fail-closed). **Embedding key not strictly required** —
  `EmbeddingService` returns `degraded=True` instead of throwing; rows persist
  and stay lexically searchable, with a later backfill task.
- **Degradation/integrity is real and scheduled** —
  `evaluate_degradation_thresholds_task` (every 5 min, `celery_app.py:1332`)
  flips `agent.enabled=False` / `ecosystem.is_active=False` on sustained
  provider/error thresholds. Re-enabling without fixing root cause is the
  documented footgun (see `CLAUDE.md`).

## 5. MCP servers, tool surface & background jobs

- **MCP servers: Works (framework-real)** — 45 `mcp-*` compose services / 54
  packages under `modules/mcp_servers/` (real implementations on the
  `_framework/base_server.py` + `@mcp_tool` base, not stubs). Credentials via
  `SECRETS_PROVIDER: http` → `HTTPSecretsProvider` proxying
  `/api/internal/credentials/secret` (no MCP server holds `APP_SECRET`).
  Env profiles: local 40 / dev 34 / prod 35 / minimal 29.
- **Tool gateway: Works** — `/api/external/tools/{execute,available,health}`
  (`modules/api/external_tools.py:26`), mounted in `runtime/api.py:214`,
  dispatching through the same `MCPClientManager` as internal agents;
  `ExternalAgentAccess` token auth (`lf_ext_` prefix).
- **Smoke suite: Works, no-LLM confirmed** — `lf tools call smoke`
  (`cli/internal/tools/smoketools/smoke.go:80`);
  `tests/smoke_test_tool_integration.py` runs 9 sections (discovery, reads,
  memory round-trip, content, social, ontology, tool-discovery, event-chain,
  ui-compose) and **explicitly never triggers LLM inference**.
- **Celery jobs: Works** — `beat_schedule` has ~191 entries
  (`celery_app.py:431`); workers `worker`/`worker-low`/`celery-beat`. Mostly
  cheap no-LLM janitors (memory decay/prune, degradation lifecycle, provider
  health probe, comms DLQ drain, storage lifecycle, oauth refresh, workflow
  recovery, bootstrap self-heal). LLM-needing jobs: memory-extraction/
  -consolidation, custom-field/ontology extraction, condition classification.

**Works without LLM keys:** MCP servers start & answer (health/reads/CRUD),
gateway dispatch, all smoke suites, and the majority of beat janitors.
**Needs keys:** the inference jobs above + actual agent turns.

*Gotchas:* `INTERNAL_SERVICE_JWT_SECRET` unset = no MCP containers start; MCP
container staleness after code changes (rebuild required); smoke depends on the
bootstrapped local-agent token; README/CLAUDE.md per-server counts are stale vs
the 45/54 reality.

## 6. Frontend

- **Build: Works** — `vite build` compiles but never typechecks
  (`frontend/package.json`); the only gate is the ratcheting budget. Current
  `maxErrors = 575` (`frontend/typecheck-budget.json`), down from 814 (June
  2026). ~575 latent `tsc` errors ship; CI blocks *new* ones. Type-safety debt
  is large but contained and trending down.
- **Major flows are real, not stubbed:** create/edit agent (`AgentEditPage.tsx`
  + 7-tab `AgentFormContainer.tsx`), chat (`ChatPage.tsx` — game/avatar/
  podcast modes, voice, artifacts), auth (`LoginPage.tsx` — password + SSO +
  MFA + dev bypass).
- **Public `/discover` vs authenticated `/ecosystem/*` is clean** —
  `/discover/*` under `<PublicLayout>` (real `DiscoverPage` + agents/jobs/
  workflows/skills/content/media); `/ecosystem/:slug/*` wrapped in
  `EcosystemProvider` + `ProtectedRoute`; `/ecosystem` redirects to `/discover`.
  Matches the `CLAUDE.md` contract.
- **Create-ecosystem UI is superuser-only** (onboarding wizard); `MyEcosystemsPage`
  has no create affordance.
- **Minor cruft:** debug `console.log('🔵 VOICE DEBUG')` in `AgentEditPage.tsx`;
  ~72 thin TODOs (densest `VectorDBPage.tsx`, cosmetic). No dead route shells.

*Uncertainty:* build/`tsc` not actually run; the 575 is the asserted budget
ceiling. Not every one of ~100 routes was verified to render.

## 7. Tests, CI & code health

- **Scale:** ~998 backend pytest files (`tests/unit` 946, `tests/integration`
  93, `tests/e2e` 3), 17 standalone `smoke_test_*.py` (not pytest-collected),
  133 frontend Vitest files, 51 Go CLI `_test.go` files. Roughly 1 test file per
  2 backend modules.
- **CI gates (`.github/workflows/ci.yml`):** frontend-unit (vitest + typecheck
  budget), cli-tests (`go test ./...`), convergence-analyzer (AST scan for
  direct-ORM writes), backend-unit (real Postgres+pgvector+RLS+migrations, then
  `pytest tests/unit/ --maxfail=20` with `TEST_MODE=true` LLM stubbed).
- **CI does NOT run** integration/e2e/performance/smoke — `conftest.py:184`
  fail-closed auto-skips `requires_network`/`requires_llm`/`requires_docker`/
  `requires_running_api` unless `PYTEST_ENABLE_*` is set (never in CI). **So the
  real agent-execution loop, live MCP, and end-to-end flows are unverified by
  automation.**
- **Known-rot signals (low):** ~8 plain skips / 15 skipif / 16 xfail. Hard-skipped
  files include `test_document_authoring_workflow.py` ("needs update for Phase 2
  API"), `test_multi_tenant_task_management.py`, parts of
  `test_unified_prompt_builder.py` ("incorrect model names / patches
  non-existent attribute"), `test_reasoning_model_detection.py` ("circular
  import"). ~34 TODO/FIXME in `modules/`.
- **Lint is lenient and ungated:** ruff/flake8 ignore E501 (+ F401 in flake8);
  `vulture.ini` exists but vulture/ruff/flake8 are **not wired into CI**.
- **Read:** CRUD/structural/RLS paths (auth, agent/ecosystem, graph build) are
  unit-covered with a stubbed LLM and look **stable**; true LLM execution lives
  in the un-run integration/e2e tier.

---

## Consolidated launch picture

**What a fresh operator gets, keyless (`--profile minimal`):** a booting
platform with the `admin` ecosystem, MCP servers responding, tools/janitors
running, the frontend serving, and the full create-agent/create-ecosystem
machinery present — but **no agent can actually answer** until a real LLM key is
added to `ecosystem_secrets`, and **no interactive admin login** until SSO or a
password is configured.

**The honest one-liner:** the engine is built and wired; it ships without fuel
(LLM credentials) and without ignition keys (an operator login), and its
self-service edges (tenant ecosystem creation, open registration) are
deliberately closed. None of that is "broken" — but it's the difference between
"the code exists" and "a stranger can clone it and have a working agent in ten
minutes." They can't, yet, without the documented setup.

## Top gaps to close (if a usable OSS launch is the goal)

1. **A documented, keyless "hello world" path** — `--profile minimal` + how to
   add one LLM key + how to get an admin login (the blank-password superuser is
   a trap for new operators).
2. **An operator login that works out of the box** — seed an admin with a
   set-on-first-run password, or document the SSO/password step prominently.
3. **Decide on self-service** — if tenants should create their own ecosystems,
   that path doesn't exist; if not, document it as intentional.
4. **Fix the convergence smells** — duplicate `POST /api/admin/ecosystems` and
   the direct-ORM ecosystem/agent writes in `auth.py`/onboarding.
5. **Reconcile stale docs** — README/CLAUDE.md MCP server counts vs the 45/54
   reality; the dead `laborforge.io` federation node.
6. **Acknowledge the unverified tier** — the end-to-end agent loop has no CI
   coverage; a single live smoke run should be part of any release checklist.

## Method & caveats

Seven parallel read-only investigations (bootstrap, ecosystem/agent lifecycle,
auth/tenancy, core runtime, MCP/tools/jobs, frontend, tests/CI). All findings
are from static analysis; nothing was booted or executed. Every section above
carries its own open uncertainties — the recurring one is that "wired and
complete in code" was not confirmed against a running stack.
