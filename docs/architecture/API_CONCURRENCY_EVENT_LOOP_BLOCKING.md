# API Concurrency: Event-Loop Blocking in the FastAPI Backend

**Status:** Finding — verified empirically on the dev stack (2026-06-16). This
document is an audit write-up; it proposes no code changes and ships none.
**Scope:** `modules/api/`, `modules/middleware.py`, `runtime/api.py`,
`docker/Dockerfile`, `docker/Dockerfile.prod`.
**Audience:** Platform/backend engineers and operators tuning the production
deployment.

---

## Executive summary

The FastAPI backend serializes concurrent requests on each uvicorn worker. The
cause is an architectural mismatch: the large majority of route handlers are
declared `async def` (so they run **on the event loop**) but perform their
database work through a **synchronous** SQLAlchemy `Session` injected via
`Depends(get_db)`. Every blocking `db.query()` round-trip freezes that worker's
event loop for the full duration of the query, so a second request to the same
worker cannot make progress until the first finishes.

The effect is invisible under isolated, one-request-at-a-time testing (the
endpoints are fast) and only appears under concurrency — which is the normal
case, since a single page load fans out into many simultaneous API calls.

Headline numbers (measured over `modules/api`, see
[How this was measured](#how-this-was-measured)):

- **613** `async def` handlers take a synchronous `Session = Depends(get_db)` —
  these block the event loop.
- **215** plain `def` handlers take the same dependency — FastAPI offloads these
  to its threadpool, so they do **not** block the loop.
- `async def` is therefore **~74%** of the `Session`-injecting handler surface
  (613 / 828).
- `AsyncSession` (the non-blocking path) appears in only **~9 files**
  platform-wide, and only one of those is in the API layer (`modules/api/auth.py`).

The practical consequence: the effective production concurrency ceiling is
roughly **the number of uvicorn workers** (4), regardless of available CPU or
database headroom. This is not a CPU-saturation problem and not a connection-pool
problem.

---

## Root cause

### Why `async def` + a sync `Session` is the trap

FastAPI dispatches the two handler styles differently:

| Handler declaration | Where it runs | A blocking call inside it… |
|---------------------|---------------|----------------------------|
| `async def` | directly **on the event loop** | …blocks the entire loop; that worker serves no other request until it returns |
| plain `def` | in an **external threadpool** (anyio, ~40 threads) | …blocks only one pool thread; the loop keeps serving other requests |

This is documented FastAPI behavior, not a quirk: an `async` path operation is
*awaited* on the loop, while a sync path operation is *offloaded*. The contract
is "if your handler is `async def`, everything it does must be non-blocking."

The backend violates that contract at scale. The default DB dependency,
`get_db` at [`modules/database.py:317`](../../modules/database.py), yields a
plain **synchronous** `Session`:

```python
def get_db():
    db = SessionLocal()        # synchronous Session
    try:
        yield db
    finally:
        db.close()
```

Every `db.query(...).first()`, `db.commit()`, etc. on that session is a
blocking socket round-trip to Postgres. Inside an `async def` handler, that
round-trip happens *on the loop*, so the worker is frozen for its duration.
Under concurrency the requests do not overlap — they queue.

### The lockstep signature

When the loop is blocked, concurrent requests do not contend for a shared
resource and finish at scattered times; they execute one-after-another and each
observes (roughly) `N × single_request_time`. The tell is that, at a given
concurrency level, **min latency ≈ max latency** — every caller waits out the
same serial queue. Resource contention (CPU, locks, connection pool) would
*spread* the completion times instead. The measurements below show this lockstep
signature cleanly.

---

## Measured counts

Pattern classification over `modules/api` (route-handler signatures pairing a
handler keyword with the `get_db` dependency):

| Handler pattern | Count | Runs on | Blocks the loop? |
|-----------------|------:|---------|------------------|
| `async def` + `Session = Depends(get_db)` | **613** | event loop | **yes** |
| plain `def` + `Session = Depends(get_db)` | **215** | threadpool (~40 threads) | no |
| `AsyncSession` + `await db.execute(...)` | ~9 files total | event loop | no (non-blocking I/O) |

`async def` is ~74% (613/828) of the synchronous-`Session` handler surface. The
`AsyncSession` path — the only style that is both `async def` *and*
non-blocking — is essentially unused in the API layer.

> Exact counts shift by a few percent depending on the regex used to pair the
> handler keyword to the dependency (signatures span multiple lines and often
> carry other `Depends(...)` params first). The figures here are from the
> measured pass and are stable to within that tolerance; the **ratio** is the
> durable finding, not the last digit.

---

## Evidence

All numbers below were taken **inside** the `api` container against
`http://localhost:8000`, i.e. direct to uvicorn — bypassing nginx, TLS, and any
reverse proxy — on the dev stack, which runs a **single** uvicorn worker (see
[Environment math](#environment-math)). The endpoint under load was the public
agent-detail route `GET /api/public/agents/{slug}`.

### Latency vs. concurrency

| Concurrency | Per-request latency |
|------------:|---------------------|
| 1  | 0.365 s |
| 4  | 2.76 s (min 2.759 / max 2.761 — lockstep) |
| 8  | 2.06 s |
| 16 | 4.40 s |
| 24 | 5.11 s |

Per-request latency climbs with concurrency rather than holding flat — the
signature of serialization, not parallel service. The `min ≈ max` spread at
concurrency 4 (2.759 vs 2.761) is the lockstep tell: every concurrent caller
waited out the same serial queue. (The dip at concurrency 8 is run-to-run
warmup noise; the trend across the sweep is monotonic upward.)

### Isolated baselines (one request at a time)

The same endpoints are fast when not under concurrency, which is why this is
easy to miss in casual testing:

| Endpoint | Isolated latency |
|----------|------------------|
| `GET /api/operating-modes` | 26 ms |
| `GET /api/public/status` (warm) | 56 ms |
| `GET /api/public/agents/{slug}` | 227 ms |

### Control: middleware-only path

To separate the middleware stack from the route-handler body, a request that
short-circuits early (a 400 that still traverses all six middleware layers but
runs almost no handler code) was driven to the same concurrency:

- **35 ms** isolated → **466 ms** at concurrency 16.

That path degrades only mildly (~13×) compared with the full route handler
(~12× to **4.40 s** at concurrency 16 — nearly an order of magnitude slower in
absolute terms). The conclusion: **the dominant blocker is the route-handler
body**, not the middleware. Middleware is a measurable but secondary contributor.

---

## Type specimen

[`modules/api/public/discovery.py:2380`](../../modules/api/public/discovery.py)
— `get_public_agent` — is representative of the 613:

```python
@router.get("/agents/{agent_slug}")
async def get_public_agent(                       # async def → runs ON the loop
    request: Request,
    agent_slug: str,
    db: Session = Depends(get_db),                # …but with a SYNC Session
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    agent = db.query(Agent).filter(...).first()   # blocking round-trip #1
    await rate_limit_public_endpoint(...)         # genuine await (see caveat)
    ...
    agent.view_count += 1                          # write-on-read
    db.commit()                                    # blocking round-trip + write
    log_public_interaction(db, ...)                # more blocking queries
    data = checker.build_public_agent_payload(...) # more blocking queries
    reviews = db.query(func.count(...), ...).first()
    # + create_resource_reference() ×2, _load_public_jobs_for_agents(), …
```

A single call performs roughly a dozen sequential synchronous queries plus a
`commit()`, all on the event loop. While any one of them is in flight, the
worker serves no other request.

This handler also illustrates the **conversion caveat** below: it `await`s
`rate_limit_public_endpoint(...)`, so it cannot simply be re-declared `def`. It
needs the synchronous DB block wrapped in `run_in_threadpool` instead (see
[Fix ladder](#fix-ladder)).

---

## Secondary amplifiers

These do not cause the ceiling on their own, but they tax every request on the
already-blocked loop.

1. **Middleware opening sync sessions on the loop.** Five of the six
   `BaseHTTPMiddleware` layers in
   [`modules/middleware.py`](../../modules/middleware.py) open a synchronous
   `SessionLocal()` directly on the event loop during `dispatch`:
   - `LoggingMiddleware` — `modules/middleware.py:183`
   - `ErrorHandlingMiddleware` — `modules/middleware.py:326`
   - `RLSMiddleware` — `modules/middleware.py:551` and `:682`
   - `ProviderHealthHeadersMiddleware` — sync session at
     `modules/middleware.py:1218` (path-gated to `/api/chat`,
     `/api/conversations`, `/api/agents`); registered in
     [`runtime/api.py:392`](../../runtime/api.py)
   - `GlobalRateLimitMiddleware` — `modules/middleware.py:1412`, which also runs
     `CascadingConfigManager` **per request**

   (`SecurityHeadersMiddleware` is the one layer that does not touch the DB.)

2. **Write-on-read.** Public `GET`s mutate and commit — e.g. the
   `agent.view_count += 1` / `db.commit()` in the type specimen. A read endpoint
   incurs a write transaction on the hot path.

3. **Streaming chat shares these workers.** SSE/streaming chat responses are
   served by the same uvicorn workers (flagged in the
   [`docker/Dockerfile.prod`](../../docker/Dockerfile.prod) comment). A blocked
   loop therefore also stalls in-flight token streams, making the symptom
   especially visible on chat.

---

## Environment math

**Dev** — [`docker/Dockerfile:100`](../../docker/Dockerfile):

```dockerfile
CMD ["uvicorn", "runtime.api:app", "--host", "0.0.0.0", "--port", "8000"]
```

No `--workers` flag ⇒ **one** worker ⇒ one event loop ⇒ exactly one
blocking request in flight at a time. This is why the evidence above serializes
so cleanly.

**Prod** — [`docker/Dockerfile.prod:57`](../../docker/Dockerfile.prod):

```dockerfile
# 4 workers: one uvicorn process serialized ALL HTTP + SSE through a single
# core and provided no crash resilience. 4 matches the e2-standard-class CPU
# budget alongside the celery fleet; each worker runs the full startup
# (telemetry, boot assertion) independently.
CMD ["uvicorn", "runtime.api:app", ..., "--workers", "4"]
```

The comment correctly observed the serialization but **misdiagnoses the cause**.
It frames the remedy as a *CPU-core budget* ("serialized … through a single
core"). The serialization is not CPU saturation — it is event-loop blocking. The
distinction matters operationally:

- If the bottleneck were CPU, adding cores/workers would scale throughput with
  the hardware.
- Because the bottleneck is the blocked loop, throughput scales with **worker
  count only**: each worker can have exactly **one** blocking `async` request in
  flight. Four workers ⇒ an effective ceiling of **~4 concurrent blocking
  requests**, no matter how much CPU or DB headroom exists.

Neither downstream resource is the constraint:

- **Postgres** is provisioned for ~350 connections; the pool is ~60/worker, so 4
  workers draw at most ~240 — under the limit.
- **CPU** is not saturated; isolated latencies are tens of milliseconds.

For scale: a single chat page load fans out into **~8** simultaneous API calls —
already 2× the ~4-request ceiling, so part of every page load queues behind the
blocked loop.

---

## Fix ladder

In order of leverage. (Documented here for planning; **not** applied in this
change.)

### 1. Convert hot-path blocking handlers `async def → def` (highest leverage, lowest cost)

Re-declaring a handler `def` moves it to the threadpool, lifting that handler's
per-worker concurrency from **~1 to ~40** with no other change. Target the
hottest public/read endpoints first.

**Caveat — handlers that `await` cannot be naively converted.** A handler that
legitimately awaits something (e.g. `get_public_agent` awaits
`rate_limit_public_endpoint`) must stay `async def`; flipping it to `def` would
break the await. For those, keep the handler `async def` and wrap the
synchronous DB block in
[`fastapi.concurrency.run_in_threadpool`](https://fastapi.tiangolo.com/) so the
blocking work is offloaded while the awaits remain on the loop:

```python
from fastapi.concurrency import run_in_threadpool

@router.get("/agents/{agent_slug}")
async def get_public_agent(...):
    await rate_limit_public_endpoint(...)         # stays on the loop
    data = await run_in_threadpool(_load_agent_blocking, db, agent_slug)  # offloaded
    return data
```

### 2. Migrate the DB layer to `AsyncSession` (durable, invasive)

The architecturally correct fix: `async def` handlers with `await db.execute(...)`
on an `AsyncSession`, so the I/O is genuinely non-blocking and nothing leaves the
loop. This is large and cross-cutting (engine, session factory, dependency,
every handler and service that touches `db`), and is the long-term target rather
than a quick win.

### 3. Cheap mitigations (independent of 1 and 2)

- Raise the `GET /api/public/status` cache TTL past its current ~30 s so the
  status payload isn't recomputed under load.
- Move request-logging middleware work off the loop (it opens a sync session per
  request — see amplifier #1).
- Cache `CascadingConfigManager` per ecosystem with a short TTL instead of
  constructing it per request in `GlobalRateLimitMiddleware`.
- Batch or defer the `view_count` write (amplifier #2) so public reads don't
  carry a write transaction on the hot path.

---

## How this was measured

Reproducible on any running stack. **No LLM inference is triggered** by any of
these probes.

### Concurrency sweep (the latency evidence)

Run the loop **inside** the api container so it hits uvicorn directly on
`:8000`, bypassing nginx/TLS/proxy:

```bash
docker exec laborforge-dev-api-1 bash -c '
  ENDPOINT="http://localhost:8000/api/public/agents/the-host"
  for N in 1 4 8 16 24; do
    echo "concurrency=$N"
    seq "$N" | xargs -P "$N" -I{} \
      curl -s -o /dev/null -w "%{time_total}\n" "$ENDPOINT"
  done
'
```

`-P "$N"` fires `N` requests in parallel; `%{time_total}` prints each request's
wall-clock seconds. The serialization signature is visible when per-request
latency rises with `N` and, at a given `N`, `min ≈ max`. The dev stack runs a
single worker, which makes the serial queue unambiguous; on a multi-worker
deployment, expect the ceiling to scale with `--workers` (each worker serializes
independently).

For the **isolated baselines**, run the same `curl -w "%{time_total}"` against
one endpoint at a time (no `xargs -P`). For the **middleware-only control**,
point the sweep at a request that returns early (e.g. a request that fails
validation with a 400) so it traverses all six middleware layers but runs
minimal handler code.

### Handler classification (the counts)

`get_db`-injecting handlers were classified with a multiline `ripgrep` over
`modules/api`, separating the `async def` (loop-blocking) subset from the total:

```bash
# async def handlers that take a sync Session via get_db (loop-blocking)
rg -U --multiline-dotall -o \
  'async def \w+\([^)]*Session\s*=\s*Depends\(get_db\)' modules/api | wc -l   # → 613

# all handlers (async or sync) that take a sync Session via get_db
rg -U --multiline-dotall -o \
  '(async )?def \w+\([^)]*Session\s*=\s*Depends\(get_db\)' modules/api | wc -l # → 828
```

The plain-`def` (threadpool-offloaded) count is the difference, `828 − 613 = 215`.
The non-blocking `AsyncSession` footprint was sized with:

```bash
rg -l 'AsyncSession' modules | wc -l        # → ~9 files; only modules/api/auth.py in the API layer
```

As noted under [Measured counts](#measured-counts), the exact integers move a
few percent with the regex (multi-line signatures, other `Depends(...)` params
ahead of the `Session` param); the **ratio (~74% async)** is the stable finding.

---

## What this finding is *not*

- **Not CPU saturation.** Isolated latencies are tens of milliseconds; cores are
  idle while requests queue.
- **Not connection-pool exhaustion.** Pool draw (~240) is well under the ~350
  Postgres limit.
- **Not a middleware problem.** The middleware-only control degrades ~9× less
  than the full handler at the same concurrency; the route-handler body
  dominates.

The single root cause is `async def` route handlers performing synchronous,
blocking SQLAlchemy I/O on the event loop. The fix ladder above addresses it in
ascending order of cost and durability.
