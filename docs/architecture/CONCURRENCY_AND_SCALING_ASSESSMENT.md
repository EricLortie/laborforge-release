# Concurrency & Scaling — Architecture Assessment

Assessed 2026-06-28 via three independent code audits (config layer, Celery workers,
API event loop). Written to answer one question honestly: **is the concurrency/scaling
subsystem properly architected?** Short answer: **no — it's a designed core that was
grown around by accrual, with one severe, already-measured ceiling that was documented
and then not fixed.** The distrust is justified. The good news: every problem is
understood and has a best-practices path; none are mysteries.

## TL;DR — three problems, ranked

| # | Problem | Severity | Status |
|---|---|---|---|
| **A** | **API event-loop ceiling ≈ 6 concurrent requests.** `async def` handlers do **sync** DB I/O on the event loop, so effective concurrency collapses to the uvicorn worker count. | 🔴 **Critical (keystone)** | **Already measured + documented 2026-06-16, explicitly NOT fixed** |
| **B** | **Worker pool wrong for workload.** `prefork` (a CPU pool) runs 100% I/O-bound tasks → memory bloat (each child loads the full app), 40 s cold-start, prefetch head-of-line blocking. | 🟠 High | Band-aided (concurrency bumped), root cause open |
| **C** | **Config incoherence.** A real `concurrency_config.py` (profiles) exists, but ~60% of concurrency knobs bypass it (hardcoded in compose / orphaned env vars). The `CONCURRENCY_PROFILE` lever moves only ~40% of the controls. | 🟠 High | Two parallel systems; no per-install or per-tenant scaling |

A is the **keystone**: until it's fixed, B and C improve background throughput and
per-install footprint, but the API still serializes at ~6 — so the platform doesn't
actually scale to concurrent users no matter what else you tune. A also makes the
`langgraph_max_concurrency` / `conversation_max_concurrent` limits effectively moot
(the loop is blocked before they matter).

---

## Problem A — the event-loop ceiling (keystone)

Full measured detail already exists in
[`API_CONCURRENCY_EVENT_LOOP_BLOCKING.md`](API_CONCURRENCY_EVENT_LOOP_BLOCKING.md)
(2026-06-16). Summary:

- **~613 `async def` handlers inject a SYNC SQLAlchemy `Session`** (`modules/database.py`
  `get_db` → `SessionLocal`). Every `db.query()` is a blocking socket round-trip **on the
  event loop**. Middleware opens sync sessions **5× per request** on the loop too.
- **Measured:** at concurrency 16, ~4.4 s/request vs ~227 ms isolated — ~12–13×
  degradation; latencies move in lockstep (serialized).
- **Effective ceiling = `UVICORN_WORKERS`** (prod **6**, dev **1**). The DB pool (~240 of
  350) and CPU are *not* the limit — the blocked loop is.
- **SSE / chat streaming runs on the same workers** → streams stall behind blocked
  requests.
- The doc lays out the fix ladder and states plainly it was **not applied**. That deferral
  is the accreted debt this assessment exists to surface.

**Fix ladder (best practice):**
1. **Tier 1 (sprint):** convert the ~20–30 hottest handlers `async def → def` (FastAPI
   runs `def` handlers in a threadpool, ~40 threads) *or* wrap their DB blocks in
   `run_in_threadpool`; wrap the middleware sync-session opens. Lifts those paths from
   ~6 to ~240 concurrent. High leverage, bounded.
2. **Tier 2:** high-traffic services + middleware to async DB.
3. **Tier 3 (durable):** full `AsyncSession` migration — architecturally correct,
   weeks of invasive work.

Do **not** "fix" by adding workers (6→12 only moves the ceiling to 12) or by tuning the
pool (already adequate).

---

## Problem B — worker pool wrong for the workload

What's **sound** (keep): the 3-tier queue taxonomy (`high_priority` / `default` /
`low_priority`) is well-designed and evidence-driven; `acks_late` +
`reject_on_worker_lost` give reliable delivery; `max_tasks_per_child` caps leaks.

What's **wrong**:
- **`worker_pool='prefork'` for 100% I/O-bound tasks** (LLM, embeddings, RAG, SMTP — all
  `asyncio.run()` inside the child). Prefork is for CPU work. Consequence: each child
  loads the full app (~400 MiB) → the measured **6.1 GiB across worker + worker-low**;
  ~40 s cold-start (heavy imports + MCP registry on import).
- **`prefetch_multiplier=4` with minutes-long tasks** → head-of-line blocking; the team
  already hit this (summarization starving high_priority) and band-aided by raising
  concurrency 2→4→8 instead of fixing the pool.
- **No per-task time limits on ~60%** of tasks (30 min global default kills long RAG
  batches mid-run); **no idempotency guard** despite `acks_late` redelivery (double-send
  / duplicate-chunk risk).

**Fix:** switch the I/O queues to a **thread pool** (`--pool=threads`) — the right choice
*for this codebase* because tasks call `asyncio.run()`, which conflicts with gevent's hub;
threads give per-task loops, share memory (one process), and release the GIL during I/O.
Add `prefetch_multiplier=1`, per-task soft/hard limits, and idempotency keys on
side-effecting tasks. Estimated **~50% worker-memory cut (~3 GiB) + large throughput
gain**. **Gate: task thread-safety review** (prefork gave per-process isolation; threads
share state).

---

## Problem C — config incoherence (why it won't scale per install)

`modules/concurrency_config.py` defines 5 profiles (cloud/production/conservative/
balanced/aggressive) and is correctly wired into **LLM, embeddings, LangGraph,
scheduler-max**. But the rest bypasses it:

| Knob | Where | Wired to profile? |
|---|---|---|
| Celery `--concurrency` / `--pool` | hardcoded in `docker-compose*.yml` | ❌ |
| `prefetch` / `max_tasks_per_child` / time limits | hardcoded in `celery_app.py` | ❌ |
| `UVICORN_WORKERS` | compose (dev 1 / prod 6) | ❌ |
| DB `pool_size` / `max_overflow` | `database.py` env-only | ❌ |
| Scheduler (13 knobs) | compose env defaults | ❌ (only `MAX_CONCURRENT_JOBS` nominally) |
| Postgres `max_connections` / Redis | compose literals | ❌ |

**Consequence:** set `CONCURRENCY_PROFILE=conservative` on a 2-core/4 GB box and LLM +
embeddings go sequential — but Celery still forks 4+8, the DB pool stays 20+40, uvicorn
stays at its default, Postgres stays 350. The profile is **partly cosmetic**; the stack
does **not** actually scale down (or up) per install. There's also **no per-ecosystem**
concurrency (multi-tenant noisy-neighbor risk).

**Fix:** make `concurrency_config` the single source of truth — derive Celery
pool+concurrency, uvicorn workers, DB pool, scheduler knobs, and interdependent values
(e.g. Postgres `max_connections` ≈ Σ(workers × pool)) from the active profile; keep env
overrides; (stretch) per-ecosystem limits via the cascading config.

---

## Remediation roadmap

| Phase | Scope | Serves | Risk | Effort |
|---|---|---|---|---|
| **1 — Worker pool** | thread-safety review → `--pool=threads` on I/O queues, `prefetch=1`, per-task limits, idempotency | performance + memory | medium (thread-safety) | ~1–2 days |
| **2 — Config unification** | every concurrency knob derives from `concurrency_config`; profiles actually scale per install; derive interdependent values | scale per varied install | low–med | ~2–3 days |
| **3 — Event-loop keystone** | Tier 1 (hot handlers + middleware → threadpool/`def`), then Tier 2, then Tier 3 (AsyncSession) | real concurrent-user scale | high / invasive | Tier 1 ~1 sprint; full = weeks |

**Recommended sequence:** **1 → (2 alongside) → 3**. Phase 1 is a fast, visible win that
also closes the runtime-footprint thread; Phase 2 makes "scales per install" real; Phase
3 is the keystone for actual concurrent-user scale and should be a deliberate, staged
project (Tier 1 first). If the priority is raw concurrent-user scale over footprint,
**Phase 3 Tier 1 is the single highest-impact change** and could lead.

**The meta-lesson:** Problem A was found, measured, and shelved once already. The risk
isn't *not knowing* — it's this assessment becoming more shelf-ware. Each phase should
land as code with a before/after measurement, not just a plan.
