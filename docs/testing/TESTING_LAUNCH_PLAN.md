# Testing Launch Plan

**Date:** 2026-05-28
**Status:** Working document — read this before doing testing work
**Owner:** TBD
**Supersedes:** Nothing yet (see [Document Map](#document-map))

A single working document for getting LaborForge's test suite from "exists" to "gates launch". Built from a five-agent parallel audit (backend / MCP+agential / frontend / security / infrastructure), then every consequential claim was verified against the actual code on `fix/onboarding-session-lifecycle` at the time of writing.

---

## TL;DR

- The **test infrastructure is genuinely excellent**: Postgres schema isolation per run, SAVEPOINT-based session bind, dual-role RLS fixtures, a `TEST_MODE` LLM stub, a no-LLM agential smoke suite, ~600 backend test files, 70 frontend test files. 384 commits to `tests/` in the last 3 months — actively maintained.
- The **signal is broken**: there is no `.github/workflows/` running tests. The only CI is a `.gitlab-ci.yml` running Vulture / Bandit / pycodestyle, written as JSON-in-YAML, last touched 2025-09-07. Every shipped commit is on operator faith.
- The **MCP-exposed testing surface for agents already exists**: the `diagnostics` and `platform_debug` MCP servers register ~40 tools (`test_run`, `test_list`, `frontend_test_report`, `health_quick`, `integrity_run`, `validate_mcp_tool`, `fix_stuck_conversations`, etc.). This is the agents-as-code testing primitive — it's real, not aspirational.
- The **government target** ([project_strategic_objective_govt_donation](../../)) is blocked by three classes of gap: theatre tests (assertion commented out, audit "test" is `count >= 0`), missing compliance scaffolding (bilingual / WCAG AA / data residency = 0 tests), and CI absent. None of these are infrastructure problems — they're investment problems.

**Recommended ordering**: wire CI → repair theatre tests → expose missing MCP testing tools → fill compliance scaffolding. Phases below.

---

## Table of Contents

1. [Document Map](#document-map)
2. [Verified State](#verified-state)
3. [Quality Tiers](#quality-tiers)
4. [Agents-as-Code Testing Surface](#agents-as-code-testing-surface)
5. [Launch-Blocking Gaps](#launch-blocking-gaps)
6. [Phased Plan](#phased-plan)
7. [Open Questions](#open-questions)
8. [Quick Reference](#quick-reference)

---

## Document Map

LaborForge already has several testing documents. This is the working master; the others remain useful for the slices they cover.

| Doc | Status | Use for |
|---|---|---|
| **This file** — [docs/testing/TESTING_LAUNCH_PLAN.md](TESTING_LAUNCH_PLAN.md) | Active | Launch-readiness, phased plan, MCP exposure, compliance |
| [docs/TEST_AUDIT.md](../TEST_AUDIT.md) | Active | Tactical punch list (delete X, fix Y) — last updated 2026-03-23 |
| [docs/testing/TESTING_SYSTEM_AUDIT.md](TESTING_SYSTEM_AUDIT.md) | **Obsolete — see below** | Historical context only |
| [docs/testing/TESTING_SYSTEM_README.md](TESTING_SYSTEM_README.md) | Active | How the test_engine.py system works today |
| [docs/testing/TESTING_SUITE.md](TESTING_SUITE.md) | Active | Test suite organization reference |
| [docs/testing/TEST_LOGGING_STRATEGY.md](TEST_LOGGING_STRATEGY.md) | Active | Logging in tests |
| [.claude/skills/laborforge-smoke-test/SKILL.md](../../.claude/skills/laborforge-smoke-test/SKILL.md) | Active | Authoritative reference for the agential smoke suite |
| [tests/CLAUDE.md](../../tests/CLAUDE.md) | Active | Test author guide — fixtures, markers, conventions |

**On the obsolete doc**: [TESTING_SYSTEM_AUDIT.md](TESTING_SYSTEM_AUDIT.md) flagged `modules/test_engine.py` as "hardcoded stubs that pretend to test" (Option 1/2/3 to fix). Verified 2026-05-28: `test_engine.py` line 1–6 docstring now reads *"This module integrates pytest with the database test suite system, executing real pytest tests instead of hardcoded stubs."* It calls `subprocess.run(["pytest", …])` and parses JSON output. The stub-theatre problem was solved (Option 2 from the audit). The audit doc should be moved to `docs/archive/` with a one-line note that it's resolved.

---

## Verified State

Each claim below was checked against the actual codebase on `fix/onboarding-session-lifecycle`, 2026-05-28.

### Test counts

- **Backend Python**: ~600 test files across `tests/unit/`, `tests/integration/`, `tests/security/`, `tests/resilience/`, `tests/performance/`, `tests/eval/`, `tests/golden/`, plus 12 top-level `smoke_test_*.py` files (~4,868 LOC of smoke alone).
- **Frontend**: 70 unit/component test files in `frontend/src/**/__tests__/`, 1,388 `it(...)` cases. 23 Playwright specs in `frontend/tests/e2e/browser/`, 197 `test(...)` cases.
- **Go CLI**: 23 `*_test.go` files under `cli/internal/`.
- **Test-adjacent modules** in `modules/`: `test_engine.py`, `test_discovery.py`, `test_prerequisites.py`, `test_scheduler.py`, `seed_test_suites.py` — these are the DB-driven test execution system, not tests themselves.
- **Recent activity**: 384 commits to `tests/` in the last 3 months = 76% of all `tests/` commits ever. The suite is being actively grown.

### Test infrastructure (the good stuff)

- **Schema-per-run isolation** — [tests/conftest.py:84-102, 213-222](../../tests/conftest.py). Each run gets a `pytest_<uuid12>` Postgres schema, dropped at teardown. `PYTEST_KEEP_SCHEMA=1` keeps it for debugging.
- **SAVEPOINT session binding** — [tests/_db_isolation.py](../../tests/_db_isolation.py). Rebinds `SessionLocal.configure(bind=connection, join_transaction_mode="create_savepoint")` so every code path's `SessionLocal()` joins one outer transaction. Docstring cites the 2026-05-23 incident where naive `rollback()` leaked 59 test ecosystems into live DB and drove 61% of incident-comms workflow load. The lesson is hard-coded into the infra.
- **Safety gates** — [tests/conftest.py:153-169](../../tests/conftest.py). Tests marked `requires_llm`, `requires_network`, `requires_docker`, `requires_running_api` skip unless `PYTEST_ENABLE_*=1`. Fail-closed.
- **TEST_MODE LLM stub** — [modules/providers/litellm_unified.py:960-967](../../modules/providers/litellm_unified.py). When `TEST_MODE=true`, completions return `f"[stub] Echo: {last_user_msg[:100]}"` without calling external LLMs. One toggle, zero network.
- **Dual-role RLS fixtures** — [tests/integration/memory/conftest.py:31](../../tests/integration/memory/conftest.py). `AdminSessionLocal` (BYPASSRLS) and `SessionLocal` (`laborforge_app` role) for testing the same code path under both roles.

### CI

- **`.github/workflows/` does not exist.** Only [.github/dependabot.yml](../../.github/dependabot.yml) and [.github/pull_request_template.md](../../.github/pull_request_template.md). Verified by directory listing.
- **`.gitlab-ci.yml` exists but is degenerate.** Contents at [.gitlab-ci.yml](../../.gitlab-ci.yml) — a 26-line file written as JSON-formatted YAML, generator stamp `2025-09-07T10:25:45`. Single stage `quality` runs `vulture / unimport / pycodestyle / bandit / cleanup_toolkit`. No test execution.
- **No pre-commit hooks** (no `.pre-commit-config.yaml`, no `.husky`).
- **No unified `lf test` command** in the Go CLI. Python, TS, and Go tests each have separate invocation paths.

### Theatre tests (assertions that don't assert)

These look like coverage but produce no signal. Verified line-by-line:

- **Static multi-tenancy guard, assertion commented out** — [tests/security/test_multi_tenancy_isolation.py:163-178](../../tests/security/test_multi_tenancy_isolation.py). The function scans API files for queries missing `ecosystem_id` filters, prints violations to stdout, and ends with `# This is a soft check - we report but don't fail / # Enable the assertion below to make this a hard failure: / # assert len(all_violations) == 0`. Every missing filter passes CI.
- **Missing-header test accepts any 4xx** — [tests/security/test_multi_tenancy_isolation.py:461-469](../../tests/security/test_multi_tenancy_isolation.py). `assert response.status_code in [400, 401, 403, 422]` — can't distinguish auth gate from tenancy enforcement.
- **Audit "test" is `count >= 0`** — [tests/security/test_multi_tenancy_isolation.py:380-408](../../tests/security/test_multi_tenancy_isolation.py). Asserts a non-negative integer. That's not a test.
- **RLS tests `pytest.skip` if role bypasses RLS** — [tests/integration/memory/test_rls_isolation.py:55, 83, 131](../../tests/integration/memory/test_rls_isolation.py). The file docstring (lines 8-13) acknowledges this as intentional, explaining that "production must not connect as superuser, and the gcp_configure_secrets + initdb flow enforces that." Still, in CI with a misconfigured Postgres role the entire RLS guarantee evaporates with a green build. **Treat as a known limitation, not a bug, but add a CI gate that fails the session if `current_user` bypasses RLS.**
- **Whole RBAC file skipped** — [tests/integration/ecosystems/test_rbac.py:7](../../tests/integration/ecosystems/test_rbac.py): `pytestmark = pytest.mark.skip(reason="Test file uses legacy API routes - needs update")`. Headline `test_rbac.py` doesn't run. Live RBAC coverage is `test_rbac_expanded.py` + scatter.
- **Mock-the-mock pattern** — [tests/unit/agents/test_agent_model_unit.py:11-120](../../tests/unit/agents/test_agent_model_unit.py). Creates `Mock()`, sets attributes, asserts the attributes. Tests Python's `Mock` library, not LaborForge. Pattern visible in ~339 files.

### What was claimed by the audit and is wrong / outdated

- The cross-audit doc [TESTING_SYSTEM_AUDIT.md](TESTING_SYSTEM_AUDIT.md) accused `modules/test_engine.py` of being stub theatre. **Not true any more** — it's now a real pytest subprocess wrapper (see [Document Map](#document-map)).
- One agent reported `.gitlab-ci.yml` as "malformed JSON, not YAML, appears corrupted." **Closer to true than false** — JSON is technically valid YAML and the file does parse, but the format is non-idiomatic and the file hasn't been touched in 8 months. Treat as "effectively dead" rather than "corrupted."
- MCP server count reported variously as 54 / 49 / 37. **Authoritative**: [modules/CLAUDE.md](../../modules/CLAUDE.md) says "37 MCP server implementations". The directory listing of `modules/mcp_servers/` shows ~49 directories, but ~12 are framework/audit/shared directories not actual servers.

---

## Quality Tiers

Test quality at LaborForge is bimodal. Foundation tests written by the team are launch-grade. Newer tests added since Feb 2026 are often AI-generated boilerplate.

### Tier S — launch-grade, don't break these

- **Memory RLS isolation** — [tests/integration/memory/test_rls_isolation.py](../../tests/integration/memory/test_rls_isolation.py). Dual-session, real Postgres role enforcement, proves fail-closed for the no-context case. Best-tested subsystem in the codebase.
- **Multi-tenant authorization hardening** — [tests/integration/api/test_multitenant_authorization_hardening.py](../../tests/integration/api/test_multitenant_authorization_hardening.py). Real login, real headers, asserts 403 on every cross-ecosystem endpoint.
- **Secret-leak pipeline e2e** — [tests/security/test_secret_leak_pipeline_e2e.py](../../tests/security/test_secret_leak_pipeline_e2e.py). Six end-to-end scenarios including cross-tenant resolution refusal and audit-trail integrity.
- **Agential smoke suite** — [tests/smoke_test_tool_integration.py](../../tests/smoke_test_tool_integration.py) (1,103 lines). The `_classify_tool_failure` classifier separates `runtime_error` / `scope_drift` / `not_in_registry` / `feature_not_ready` — prevents wall-of-noise. Uses the same external-agent path real agents traverse.
- **Schema-isolation infra** — [tests/conftest.py](../../tests/conftest.py) + [tests/_db_isolation.py](../../tests/_db_isolation.py). Real-world incident driving the design.

### Tier A — solid, with gaps

- Auth happy-path coverage ([tests/unit/auth/](../../tests/unit/auth/) — register/login/refresh).
- MCP framework contracts ([tests/unit/mcp_framework/](../../tests/unit/mcp_framework/) — 12 files).
- Memory server tools ([tests/unit/mcp_servers/test_memory_server.py](../../tests/unit/mcp_servers/test_memory_server.py) — 83 tests).
- Admin server tools ([tests/unit/mcp_servers/test_admin_server.py](../../tests/unit/mcp_servers/test_admin_server.py) — 73 tests).
- Federation tool surface ([tests/unit/mcp_servers/test_federation_tools.py](../../tests/unit/mcp_servers/test_federation_tools.py) — 49 tests).
- LiteLLM provider integration ([tests/unit/providers/](../../tests/unit/providers/) — 28 files covering cost callback, idempotency, rate limit, guardrails, transient-error detection).
- Voice provider integration ([tests/unit/voice/](../../tests/unit/voice/) — ElevenLabs ConvAI, OpenAI Realtime, websocket+VAD, resilience).
- Degradation surface coverage ([tests/unit/test_ecosystem_auto_recovery.py](../../tests/unit/test_ecosystem_auto_recovery.py), [test_self_healing_services.py](../../tests/unit/test_self_healing_services.py), [test_threshold_monitor_service.py](../../tests/unit/test_threshold_monitor_service.py)).

### Tier B — superficial

- Many MCP server unit tests check only "import + register" (e.g. [test_admin_server.py:24-80](../../tests/unit/mcp_servers/test_admin_server.py), [test_federation_tools.py:18-58](../../tests/unit/mcp_servers/test_federation_tools.py)). Surface present, handler behaviour not.
- Graph factory / executor tests often assert on locally-constructed dicts rather than executor output ([test_graph_executor_gates.py:134-147](../../tests/unit/conversations/test_graph_executor_gates.py)).
- Credential service tests use `_FakeCredentialService` ([tests/security/test_agent_binding_credential_isolation.py:65](../../tests/security/test_agent_binding_credential_isolation.py)) that does no encryption — encryption-at-rest is never exercised end-to-end.

### Tier C — theatre or dead

- See [Theatre tests](#theatre-tests-assertions-that-dont-assert) above.
- Skipped-module tests: [test_rbac.py](../../tests/integration/ecosystems/test_rbac.py), [test_complex_task_approval.py](../../tests/unit/tasks/test_complex_task_approval.py), [test_document_authoring_integration.py](../../tests/integration/workflows/test_document_authoring_integration.py).
- Mock-the-mock unit tests ([test_agent_model_unit.py](../../tests/unit/agents/test_agent_model_unit.py) and ~339 similar).

### Tier F — missing

- Bilingual / WCAG AA real / data-residency / PIPEDA tests = **zero**.
- Alembic migration chain integrity = **no real tests**.
- Celery beat task tenant-context = **zero**.
- System-agent admin-ecosystem cascade = **zero**.
- `SECRETS_PROVIDER=http` credential-proxy transport tests = **zero**.
- JWT forgery / cross-tenant replay = **zero**.

---

## Agents-as-Code Testing Surface

This is the section the original audit missed. LaborForge has already built a substantial MCP-exposed testing surface — agents can run tests, query results, validate themselves, and trigger recoveries without operator help. The platform partially fulfills its own agents-as-code promise.

### What exists today

**Diagnostics MCP server** ([modules/mcp_servers/diagnostics/server.py](../../modules/mcp_servers/diagnostics/server.py)) — 30 `@mcp_tool`-decorated entry points, manifest at [imports/packages/mcp_servers/diagnostics/manifest.json](../../imports/packages/mcp_servers/diagnostics/manifest.json) (port 17126, scope `platform`, capabilities include `diagnostics.testing`, `diagnostics.health`, `diagnostics.remediation`):

| Tool | Purpose |
|---|---|
| `health_quick` | ~10s system health check (DB, Redis, Celery, API) |
| `preflight_check` | Pre-flight validation before launching expensive ops |
| `health_comprehensive` | Deep health check |
| `health_provider` | Per-provider health (LLM, voice, embedding) |
| `integrity_run` | Run integrity checks |
| `integrity_report` | Query latest integrity results |
| `get_platform_status` | Overall platform state |
| `system_triage` | Investigate platform-wide issues |
| `system_resources` | CPU / memory / disk |
| `system_benchmark` | Performance benchmark |
| `diagnose_workflow` | Investigate a workflow execution |
| `diagnose_agent` | Investigate an agent's state |
| `diagnose_logs` | Log analysis |
| **`test_run`** | **Execute a test suite** |
| **`test_list`** | **List available test suites** |
| **`test_history`** | **Query past test executions** |
| `frontend_test_list` | List frontend test suites |
| `frontend_test_results` | Query frontend test results |
| `frontend_test_report` | Generate frontend test report |
| `frontend_ui_review` | UI review automation |
| `export_diagnostics` | Bundle a diagnostic snapshot |
| `fix_stuck_conversations` | Auto-recovery: stuck conversations |
| `fix_circuit_breaker` | Auto-recovery: reset breakers |
| `clear_degradation` | Auto-recovery: clear degradation state |
| `fix_celery_tasks` | Auto-recovery: Celery |
| `validate_mcp_tool` | Validate a platform MCP tool |
| `audit_mcp_server` | Audit a platform MCP server |
| `mcp_compliance_report` | Generate MCP compliance report |
| `validate_external_mcp_tool` | Validate a third-party MCP tool |
| `audit_external_mcp_server` | Audit a third-party MCP server |

**Platform Debug MCP server** ([modules/mcp_servers/platform_debug/server.py](../../modules/mcp_servers/platform_debug/server.py)) — 12 tools, scope `platform`:

| Tool | Purpose |
|---|---|
| `platform_debug_snapshot` | Bundle a debug snapshot |
| `platform_debug_triage` | Triage a platform issue |
| `platform_logs_query` | Query LogEntry / mcp_tool_call_logs / degradation_states |
| `platform_trace_lookup` | Trace ID lookup |
| `platform_integrity_latest` | Latest integrity result |
| `platform_integrity_run` | Run integrity |
| `platform_agent_diagnose` | Per-agent diagnosis |
| `platform_mcp_audit` | MCP audit |
| `platform_test_status` | Test execution status |
| `platform_test_run` | Run tests |
| `platform_recovery_plan` | Plan a recovery |
| `platform_recovery_execute` | Execute a recovery |

**Test execution backbone** — [modules/test_engine.py](../../modules/test_engine.py). `TestExecutionEngine` (~100+ lines verified) runs `subprocess.run(["pytest", ...])` with `--json-report`, parses output, stores in `TestExecution` table. The `TestSuite` ORM model is the configuration layer. Trigger sources: `MANUAL`, `SYSTEM_START`, `SYSTEM_RESTART`, `SCHEDULED`, **`AGENT_REQUESTED`** — agent-initiated test runs are first-class.

**Smoke suite via external agent** — every smoke test uses the same `ClaudeCodePlatformClient` path that real external agents use ([.claude/skills/laborforge-smoke-test/SKILL.md:117-134](../../.claude/skills/laborforge-smoke-test/SKILL.md)). Auth, scoping, RLS are real, not bypassed.

**Package validation MCP tools** — [modules/mcp_servers/admin/tools/package_analyzer_tools.py](../../modules/mcp_servers/admin/tools/package_analyzer_tools.py) — `analyze_package_imports` + `get_package_analysis_summary`. Per [modules/CLAUDE.md](../../modules/CLAUDE.md), used by Guard agent in scheduled check-ins. Ed25519 manifest signing, two profiles (`seed` for trusted bundles, `strict` for external uploads). This is exactly the surface a package-author agent needs.

### What's missing from the agent surface

Gaps where an agent today would have to escalate to a human:

1. **No `validate_migration` MCP tool.** An agent authoring schema work can't pre-check for multiple-heads, can't dry-run upgrade/downgrade, can't compare `Base.metadata.create_all()` vs head revision. This is exactly the gap [feedback_alembic_in_worktrees](../../) flags as a hard merge blocker.
2. **No `validate_agent_self` MCP tool.** An agent can't check that its own `model` is real in `config/api_keys.yaml`, that its `capabilities` resolve to live tools, that its `provider` is healthy. Today these failures land silently as `DegradationState`.
3. **No `validate_capability_taxonomy` MCP tool.** [imports/packages/platform/system/capability_taxonomy.yaml](../../imports/packages/platform/system/capability_taxonomy.yaml) is the canonical capability schema; package-author agents need a way to lint their `agent.yaml` against it before seeding. Surface invented for [feedback_authoring_packages_read_schemas_first](../../).
4. **No `coverage_for_change` MCP tool.** Agents writing code can't ask "which tests touch the lines I changed". Without this, agents either run everything (slow) or run nothing (regressions ship).
5. **No `validate_rls_role` MCP tool.** The CI gate the audit recommends (fail session if `current_user` bypasses RLS) belongs in the agent's preflight surface too — an agent triaging the memory subsystem should be able to ask "is this connection RLS-enforced?" without writing SQL.
6. **No `dry_run_seed` MCP tool.** Package-author agents need a way to preview what `seed_complete_database` would do for a new ecosystem/agent without committing. The package analyzer does the static part; the dynamic side (capability matching, job assignment, manifest defaults drift) is unexposed.
7. **No `test_generate` MCP tool.** Coding agents (Guard, Code Reviewer) should be able to ask the platform to scaffold a test for a given module/function, then run it. The diagnostics server runs tests but doesn't author them.
8. **No `audit_credential_proxy` MCP tool.** Validates that the `SECRETS_PROVIDER=http` sidecar pattern is intact — no MCP container holds `APP_SECRET`, internal-JWT auth on `/api/internal/credentials/secret` is enforced, trust-domain split between `APP_SECRET` / `AUTH_SECRET` / `INTERNAL_SERVICE_JWT_SECRET` is real. A standing tool here would let Guard or a security agent verify the credential model continuously, not just at boot.

### Quality of the MCP testing surface itself

The risk is that the testing tools are themselves under-tested. Sampling:

- `diagnostics/server.py` is ~4,500 lines, 30 tools. The audit found ~17 tests across `tests/unit/mcp_servers/` files referencing diagnostics tools, but no comprehensive `test_diagnostics_server.py`.
- `platform_debug/server.py` similarly has no dedicated test file.
- `test_engine.py` (the pytest subprocess wrapper) is not itself tested — if it parses `--json-report` output wrong, every agent-triggered test run could report wrong results.

**Implication**: before depending on agent-triggered testing in CI, the agent-facing testing tools need their own test coverage. See Phase 3 below.

---

## Launch-Blocking Gaps

Prioritized by risk × cost, with cross-references to the [Tier](#quality-tiers) and the verified file/line.

### Tier 1 — pipeline (no signal at all)

**1.1 No CI runs tests.** Highest-leverage single fix in the entire plan. 1,388 frontend cases + 197 Playwright + thousands of Python = zero PR-time signal. Add `.github/workflows/test.yml`. Required for merge to `main`. *Verified at [.github/](../../.github/) — only dependabot + PR template.*

**1.2 `.gitlab-ci.yml` is effectively dead.** JSON-formatted YAML, generator stamp 2025-09-07, quality-only stage. Either repair or delete — don't leave dead CI.

**1.3 No agential smoke gate.** [The smoke suite](../../.claude/skills/laborforge-smoke-test/SKILL.md) is operator-invoked only. Add `lf tools call smoke` (or its MCP equivalent) as a CI step. Recent commits like `fix(policy): scrub remaining hardcoded provider defaults in voice stack` would have been caught here.

### Tier 2 — theatre repairs

**2.1 Uncomment the multi-tenancy static guard.** [tests/security/test_multi_tenancy_isolation.py:178](../../tests/security/test_multi_tenancy_isolation.py). One line. Fix everything it surfaces. Without this, every query missing `ecosystem_id` ships green.

**2.2 Make RLS skips hard fails in CI.** [tests/integration/memory/test_rls_isolation.py:55,83,131](../../tests/integration/memory/test_rls_isolation.py). Skip is the right local-dev behaviour but in CI it must be `pytest.fail(...)` if `_connection_bypasses_rls()` returns true. New env flag `PYTEST_RLS_STRICT=1`.

**2.3 Replace `assert count >= 0` audit "tests".** [tests/security/test_multi_tenancy_isolation.py:380-408](../../tests/security/test_multi_tenancy_isolation.py). Audit completeness needs actual completeness assertions — every privileged op produces a `LogEntry` row.

**2.4 Narrow `[400, 401, 403, 422]` accepting tests.** [tests/security/test_multi_tenancy_isolation.py:461-469](../../tests/security/test_multi_tenancy_isolation.py). Pick the right code; assert exactly that.

**2.5 Repair or delete entirely-skipped files.** [test_rbac.py](../../tests/integration/ecosystems/test_rbac.py), [test_complex_task_approval.py](../../tests/unit/tasks/test_complex_task_approval.py), [test_document_authoring_integration.py](../../tests/integration/workflows/test_document_authoring_integration.py). The green-board metric is currently lying.

### Tier 3 — platform coverage holes

**3.1 No reusable FakeLLM fixture.** Build one with realistic streaming shapes, tool calls, mid-stream errors, finish reasons. Migrate graph_factory / graph_executor tests onto it. Today they assert on locally-constructed error dicts ([test_graph_executor_gates.py:134-147](../../tests/unit/conversations/test_graph_executor_gates.py)).

**3.2 MCP server handler tests — top priority surfaces.** `jobs`, `projects`, `ontology`, `vm_provisioning`, `platform_gateway`. Existing tests are import + register; real handler behaviour, error paths, tenant-scoping aren't covered.

**3.3 Test the testing tools.** Diagnostics + platform_debug + test_engine have no dedicated test files. Before agents trigger CI gates via MCP, these need coverage.

**3.4 Alembic chain integrity test.** Empty DB → all revisions apply, no multiple heads, downgrade round-trip on the last 10 revisions. Combined with `Base.metadata.create_all() vs head` schema equivalence check.

**3.5 Celery beat-task tenant-context tests.** Per [CLAUDE.md](../../CLAUDE.md): "Never run ad-hoc memory queries as the Postgres superuser in code paths that reach users." `AdminSessionLocal` (BYPASSRLS) in workers has no boundary tests. Highest cross-tenant leak surface, zero coverage.

**3.6 Credential-proxy auth tests.** `INTERNAL_SERVICE_JWT` forgery, expiry, cross-tenant replay against `/api/internal/credentials/secret`. The `SECRETS_PROVIDER=http` contract is unverified at the transport layer.

**3.7 System-agent admin-cascade tests.** "System agents from 'admin' ecosystem cascade to all ecosystems (except 'Admin Agent')" is the explicit-allow path with no test. Multi-tenancy tests cover the deny path only.

### Tier 4 — government compliance (target: [project_strategic_objective_govt_donation](../../))

**4.1 Bilingual test fixture.** Every user-facing string surface must render fr-CA and en-CA.

**4.2 Real WCAG AA.** Re-enable color-contrast in [frontend/tests/e2e/browser/test_accessibility.spec.ts:21](../../frontend/tests/e2e/browser/test_accessibility.spec.ts). Adopt `checkA11y` from [frontend/src/test/a11y.ts:13](../../frontend/src/test/a11y.ts) in unit tests for every page. Currently the helper has zero callers.

**4.3 Data-residency tests.** Region-pinning, Canadian GCP region assertions, cross-region call rejection.

**4.4 Audit-completeness tests.** Every privileged op produces a `LogEntry`; rows are append-only against `laborforge_app`.

**4.5 JWT forgery / cross-tenant replay tests.** Token minted for tenant A rejected against tenant B's endpoints. No test of expired-token rejection beyond a literal `"invalidtoken"` string.

### Tier 5 — frontend rigor

**5.1 Auth/tenant kernel unit tests.** `LoginPage`, `EcosystemProvider`, `SessionManager` carry `X-Ecosystem-ID` injection and 401 refresh — currently zero unit tests.

**5.2 Adopt MSW or delete the scaffolding.** [frontend/src/mocks/handlers.ts](../../frontend/src/mocks/handlers.ts) is imported by zero test files.

**5.3 Storybook decision.** 5 stories total against 1,129 source files. Either populate and gate via Chromatic or remove the dependency.

**5.4 Subdomain routing tests.** [frontend/tests/e2e/browser/test_subdomain_routing.spec.ts:27](../../frontend/tests/e2e/browser/test_subdomain_routing.spec.ts) is gated by `TEST_USE_SUBDOMAINS=true` — skipped by default. Make this part of a CI-time matrix.

---

## Phased Plan

Each phase is sized to land in a single milestone branch (one logical change per commit per [CLAUDE.md commit granularity rule](../../CLAUDE.md)). Each phase has a clear exit condition.

### Phase 1 — Restore the gate (week 1)

**Exit condition**: PRs cannot merge `main` without green tests.

- [ ] Add `.github/workflows/test.yml` running `pytest tests/unit/` + `pytest tests/integration/` (with `TEST_MODE=true`) + `npm run test` + `npx playwright test` + `make -C cli test`. Set as required status check.
- [ ] Add `.github/workflows/smoke.yml` running `lf tools call smoke` against a seeded fixture stack. Required for `main`.
- [ ] Decide on `.gitlab-ci.yml`: repair it (regenerate from current state) or delete it. Don't leave dead CI.
- [ ] Add `.pre-commit-config.yaml` with `pytest --collect-only` (catches import errors fast) + frontend lint.

### Phase 2 — Stop the bleeding (week 2)

**Exit condition**: no test in the suite produces fake-green signal.

- [ ] Uncomment [tests/security/test_multi_tenancy_isolation.py:178](../../tests/security/test_multi_tenancy_isolation.py). Fix everything it surfaces.
- [ ] Convert [test_rls_isolation.py:55,83,131](../../tests/integration/memory/test_rls_isolation.py) skips → hard fails in CI (env-gated).
- [ ] Replace [test_multi_tenancy_isolation.py:380-408](../../tests/security/test_multi_tenancy_isolation.py) audit "tests" with real completeness assertions.
- [ ] Narrow [test_multi_tenancy_isolation.py:461-469](../../tests/security/test_multi_tenancy_isolation.py) to specific status codes.
- [ ] Repair or delete: [test_rbac.py](../../tests/integration/ecosystems/test_rbac.py), [test_complex_task_approval.py](../../tests/unit/tasks/test_complex_task_approval.py), [test_document_authoring_integration.py](../../tests/integration/workflows/test_document_authoring_integration.py).
- [ ] Archive [docs/testing/TESTING_SYSTEM_AUDIT.md](TESTING_SYSTEM_AUDIT.md) to `docs/archive/` with a note that test_engine.py was refactored.

### Phase 3 — Test the testing surface (week 3)

**Exit condition**: agents can be trusted to drive CI gates.

- [ ] Write `tests/unit/mcp_servers/test_diagnostics_server.py` — handler-level tests for all 30 tools.
- [ ] Write `tests/unit/mcp_servers/test_platform_debug_server.py` — 12 tools.
- [ ] Write `tests/unit/test_test_engine.py` — verify pytest JSON parsing, error mapping, agent-triggered execution path.
- [ ] Build `FakeLLM` fixture in `tests/_fakes/llm.py` — streaming shapes, tool calls, mid-stream errors, finish reasons. Migrate 5 graph_factory tests onto it as proof.

### Phase 4 — Platform coverage (weeks 4–5)

**Exit condition**: no high-stakes MCP server lacks handler-behaviour coverage.

- [ ] Handler tests for `jobs`, `projects`, `ontology`, `vm_provisioning`, `platform_gateway`.
- [ ] Alembic chain integrity test (no multi-head, every revision applies to empty DB, downgrade round-trip on last 10 revisions).
- [ ] Celery beat-task tenant-context tests for the canonical scheduled tasks ([modules/celery_app.py:beat_schedule](../../modules/celery_app.py)).
- [ ] `SECRETS_PROVIDER=http` proxy auth tests — forged/missing/expired `INTERNAL_SERVICE_JWT` against `/api/internal/credentials/secret`.
- [ ] System-agent admin-cascade tests — admin agents visible in every ecosystem, "Admin Agent" exception honored.

### Phase 5 — Expand the agent testing surface (weeks 6–7)

**Exit condition**: package-author and coding agents can self-verify without operator help.

Each item below is a new MCP tool on the diagnostics or admin server. Specs to draft as part of the work.

- [ ] **`validate_migration`** (diagnostics) — chain integrity, multi-head check, dry-run upgrade/downgrade, schema-equivalence vs `Base.metadata.create_all()`.
- [ ] **`validate_agent_self`** (admin) — given an `agent_id`, check `model` exists in configured providers, `capabilities` resolve to live tools, provider health is green, no active `DegradationState`.
- [ ] **`validate_capability_taxonomy`** (admin) — lint an `agent.yaml` against [capability_taxonomy.yaml](../../imports/packages/platform/system/capability_taxonomy.yaml).
- [ ] **`coverage_for_change`** (diagnostics) — given a file/line range, return tests that touch those lines.
- [ ] **`validate_rls_role`** (diagnostics) — probe `current_user` for BYPASSRLS; return strict/permissive verdict.
- [ ] **`dry_run_seed`** (admin) — simulate `seed_complete_database` for a new package; return planned writes, capability matches, defaults drift, would-be `DegradationState`.
- [ ] **`test_generate`** (diagnostics) — scaffold a test from a module/function signature; run it via `test_run`; return diff.
- [ ] **`audit_credential_proxy`** (diagnostics) — verify no MCP container holds `APP_SECRET`, internal-JWT auth enforced, trust-domain split intact.

Add an MCP capability `testing.self_serve` covering these. Agents with this capability gain self-verification.

### Phase 6 — Government compliance (weeks 8–10)

**Exit condition**: WCAG AA, bilingual, data-residency are CI-gated.

- [ ] Re-enable color-contrast in [test_accessibility.spec.ts:21](../../frontend/tests/e2e/browser/test_accessibility.spec.ts).
- [ ] Adopt [a11y.ts:13](../../frontend/src/test/a11y.ts) `checkA11y` in unit tests — start with auth/tenant kernel pages.
- [ ] Bilingual test fixture — every user-facing string surface renders fr-CA and en-CA.
- [ ] Region-pinning tests — Canadian GCP region assertions, cross-region call rejection at the network boundary.
- [ ] Audit-completeness tests — every privileged op produces a `LogEntry`; rows append-only against `laborforge_app`; tamper test for at least one critical op.
- [ ] JWT forgery + cross-tenant replay tests on every authenticated endpoint.

### Phase 7 — Frontend rigor (week 11)

**Exit condition**: the auth/tenant kernel and the top 20 pages have unit tests.

- [ ] Unit tests for `LoginPage`, `EcosystemProvider`, `SessionManager`.
- [ ] Top 20 pages by traffic — unit tests gating their PR.
- [ ] MSW decision: adopt in unit tests for the new pages or delete scaffolding.
- [ ] Storybook decision: 50 stories or delete Chromatic.
- [ ] Subdomain routing — add a CI matrix entry with `TEST_USE_SUBDOMAINS=true`.

---

## Open Questions

These need a call from Eric before the plan locks. None are blockers for Phase 1.

1. **Where should new MCP tools live?** `diagnostics` is the natural home for testing-flavored tools (`validate_migration`, `coverage_for_change`, etc.). `admin` is the natural home for tenant-write tools (`dry_run_seed`, `validate_agent_self`). But `validate_capability_taxonomy` could go either way. Suggest a quick decision on the line — pick something and standardize.
2. **What's the CI runner budget?** A full `pytest tests/` + `npm test` + Playwright + smoke run is non-trivial. Options: (a) single GHA matrix, (b) self-hosted runner with Docker stack always-on, (c) tier into PR-fast / nightly-full. Pre-credit-gate compatibility argues for (b).
3. **Should agent-triggered CI gates be allowed pre-launch?** Phase 3 makes the surface trustable, but the policy call is whether (e.g.) the Guard agent can _gate_ a PR by running tests, or only _comment_ on it.
4. **Migration testing strategy**: hand-rolled chain integrity test in pytest, or adopt a library (e.g. `pytest-alembic`)? The CLAUDE.md rule against hand-rolling makes the library route attractive.
5. **Frontend coverage gating**: enforce a coverage floor (e.g. 60% on new code) via CI, or wait until pages have unit tests by design? The lower-friction path is the latter, but the latter takes longer.
6. **Government-compliance scope**: are PIPEDA / ITSG-33 audits expected to consume the LaborForge test suite directly, or do we package an export of test evidence? The latter is much cheaper if acceptable.

---

## Quick Reference

### Local test invocation (today)

```bash
# Backend unit + integration
docker exec laborforge-dev-api-1 pytest tests/unit/ -v --tb=short
docker exec laborforge-dev-api-1 pytest tests/integration/ -v --tb=short

# Backend with coverage
docker exec laborforge-dev-api-1 pytest tests/ --cov=modules --cov-report=html

# Agential smoke (pre-credit gate — broadest no-LLM coverage)
lf tools call smoke

# Specific smoke suite
lf tools call smoke --param suite=mcp
lf tools call smoke --param suite=all

# Direct smoke (when CLI unavailable)
docker exec laborforge-dev-api-1 python tests/smoke_test_tool_integration.py

# Frontend
cd frontend && npm test
cd frontend && npx playwright test

# Go CLI
cd cli && make test
```

### Key file index

- [tests/conftest.py](../../tests/conftest.py) — schema isolation + safety gates
- [tests/_db_isolation.py](../../tests/_db_isolation.py) — SAVEPOINT pattern + incident docstring
- [tests/CLAUDE.md](../../tests/CLAUDE.md) — test author guide
- [modules/test_engine.py](../../modules/test_engine.py) — DB-driven test suite execution
- [modules/mcp_servers/diagnostics/server.py](../../modules/mcp_servers/diagnostics/server.py) — 30 agent-accessible testing/health tools
- [modules/mcp_servers/platform_debug/server.py](../../modules/mcp_servers/platform_debug/server.py) — 12 platform debug tools
- [modules/providers/litellm_unified.py:960](../../modules/providers/litellm_unified.py) — TEST_MODE stub
- [.claude/skills/laborforge-smoke-test/SKILL.md](../../.claude/skills/laborforge-smoke-test/SKILL.md) — smoke suite reference
- [imports/packages/mcp_servers/diagnostics/manifest.json](../../imports/packages/mcp_servers/diagnostics/manifest.json) — diagnostics MCP manifest

### Theatre tests to fix first

1. [tests/security/test_multi_tenancy_isolation.py:178](../../tests/security/test_multi_tenancy_isolation.py) — uncomment assertion
2. [tests/security/test_multi_tenancy_isolation.py:380-408](../../tests/security/test_multi_tenancy_isolation.py) — replace `count >= 0`
3. [tests/security/test_multi_tenancy_isolation.py:461-469](../../tests/security/test_multi_tenancy_isolation.py) — narrow status codes
4. [tests/integration/ecosystems/test_rbac.py:7](../../tests/integration/ecosystems/test_rbac.py) — repair or delete
5. [frontend/tests/e2e/browser/test_accessibility.spec.ts:21](../../frontend/tests/e2e/browser/test_accessibility.spec.ts) — re-enable color-contrast

---

## Revision History

| Date | Change |
|---|---|
| 2026-05-28 | Initial document. Five-agent parallel audit + verified findings + MCP exposure plan + 7-phase rollout. |
