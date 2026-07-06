# Generative Work Hopper & Capability Availability

| | |
|---|---|
| **Status** | Proposed — design for future work; not yet implemented |
| **Created** | 2026-06-27 |
| **Owner** | Eric Lortie |
| **Scope** | Slow generative work (image/audio/video generation, bulk embeddings, …) must never block an interactive or reset-time path. It belongs in a **gated background hopper** that drains over time, and any capability that can't actually be served in its current context must be **gated off, not silently failing**. |
| **Related** | [LOCAL_IMAGE_GENERATION.md](LOCAL_IMAGE_GENERATION.md) (first slow generator), `modules/tasks/image_generation_tasks.py` (existing hopper primitive), tool-awareness / `EffectiveToolState` (availability-tied capabilities), `celery_app.py` beat schedule, `background_llm_tasks gate on health` (the skip-if-down precedent) |

---

## 1. The trigger

A reset on the `local_ollama` (CPU) profile exposed the problem. The seed
generates agent avatars + ecosystem branding **synchronously and serially**
during the reset — [`generate_agent_profile_photos`](../../modules/seed_complete_database.py)
runs `asyncio.run()` over every agent, each `await generate_image()` blocking.
Avatars/logos are generated at **1024²**; on a CPU diffusion engine that is
~30 min *per image*, so a ~17-agent ecosystem turns a reset into a multi-hour,
timeout-prone block — and at the engine's per-request timeout it produces
nothing at all.

The lesson generalizes beyond CPU image gen: **any** slow generator (a busy
cloud queue, audio/video, large embedding backfills) blocking a reset or a
request is the same bug. The fix is structural.

## 2. Principles

1. **Never block on slow generation.** Interactive and reset-time paths enqueue work and return; the work drains in the background.
2. **A gated hopper, not a firehose.** The queue self-limits: bounded concurrency, health-gated, rate-limited, retried with backoff, idempotent/deduped.
3. **Capabilities are availability-tied.** If no engine can serve a capability in this context, the capability is **not offered** — agents don't get the tool, the seed doesn't enqueue, the UI reflects it. No silent failures, no offering something that can't deliver. (Extends the existing `EffectiveToolState` model.)
4. **Engine-appropriate requests.** Request parameters (size, steps) are derived from what the resolved engine can actually do in budget — not hardcoded to cloud-class values.
5. **Observable.** The hopper's depth/progress is queryable — "N pending, M done" — so a slow drain is visible, not mysterious.

## 3. What already exists (and the gap)

The hopper *primitive* is already here: [`modules/tasks/image_generation_tasks.py`](../../modules/tasks/image_generation_tasks.py) has Celery tasks — `generate_missing_agent_avatars` (bounded `limit`, `low_priority` queue, idempotent on missing avatars), `generate_agent_avatar_task`, and `ensure_primary_agents_have_avatars`. Re-running drains agents that still lack avatars.

The gaps:

| Gap | Detail |
|---|---|
| **Seed bypasses it** | The seed calls the synchronous `EntityImageService.generate_image()` loop instead of enqueuing. This is the actual blocker. |
| **No concurrency gate vs a single engine** | A single CPU/GPU model instance serves one request at a time; multiple workers on `low_priority` would hammer it concurrently and thrash. |
| **Batch-level, not item-level, time budget** | `soft_time_limit=600` covers a *batch of 10*; one slow image can blow the whole task. Slow engines need a per-item budget. |
| **No engine-availability gate** | Tasks attempt generation even when the engine is down/unconfigured, piling up failures (the inverse of [background LLM tasks gating on health]). |
| **No capability-availability tie** | The seed enables avatar seeding and agents get the tool regardless of whether any image engine can serve it. |
| **Cloud-class request params** | 1024²/1792² requested unconditionally; a CPU engine can't meet that in budget. |

## 4. Design

### 4.1 Enqueue, don't block
The seed (and any caller) **enqueues** generation and returns. Two equivalent shapes; prefer (a):
- **(a) Rely on the standing drain.** The seed leaves avatars/branding unset; the beat-scheduled `generate_missing_agent_avatars` (idempotent, bounded) drains them over time. Reset completes in seconds.
- **(b) Explicit kickoff.** The seed fires a single non-blocking enqueue (`.delay()`) to prime the hopper immediately rather than waiting for the next beat tick.

Either way the reset never runs `asyncio.run(generate_all)` inline. (Consequence: the `local_ollama` profile should **not** flip on synchronous avatar/branding seeding — that earlier choice is what introduced the block; it should hand off to the hopper instead.)

### 4.2 Gate the hopper
- **Single-flight per engine.** Route image generation to a **concurrency-1** lane (dedicated queue/worker, or a distributed lock keyed by engine) so one model instance is never asked for two images at once. A GPU engine can raise the lane width via config.
- **Per-item time budget.** Process one item per task (or a small N) with a budget sized to the engine (`LF_LOCAL_MODELS_IMAGE_*` / resolved engine profile), so a slow item fails itself, not its neighbors.
- **Health gate.** Skip when the engine is unavailable (mirror `skip_if_backbone_down`): probe engine readiness; if down, no-op + reschedule rather than fail. Avoids failure pile-ups.
- **Retry + backoff + dedupe.** Idempotent on "still missing"; bounded retries with backoff; a failing item doesn't spin.
- **Bounded + self-re-arming.** Each run takes a small batch; the beat re-arms until the hopper is dry.

### 4.3 Engine-appropriate sizing
Request size/steps resolve from the engine's capability profile, not a constant. A CPU diffusion engine resolves to a small size + few steps (so each item fits the per-item budget); a GPU/cloud engine resolves to full size. This is where the [LOCAL_IMAGE_GENERATION.md] step pin generalizes into a per-engine request profile (size **and** steps **and** timeout together).

### 4.4 Capability availability (the "don't offer what you can't deliver" half)
`image_generation` becomes availability-tied through `EffectiveToolState`:
- **Resolver** checks for a reachable, model-loaded engine for the capability.
- **No engine →** the capability is *absent*: agents don't receive the tool, the seed doesn't enqueue avatars/branding, surfaces show it unavailable.
- **Engine present but slow →** offered, but routed through the gated hopper (async), never inline.

This is the structural answer to "it should work or not offer the capability": presence of the capability is a function of real, probed availability.

### 4.5 Observability
The hopper exposes depth + progress (pending vs done per entity type), surfaced in reset output and an admin/diagnostics view, so a long CPU drain reads as "37 avatars queued, 4 done" rather than silence.

## 5. Generalization

The same gated-hopper shape serves every slow/expensive generator: audio/voice synthesis, video, OCR/vision batch jobs, large embedding backfills, bulk content authoring. The reusable contract: **enqueue → single-flight-per-resource → health-gated → per-item budget → retry/dedupe → observable depth → availability-tied capability.** Image generation is the first concrete implementation; the lane/gate primitives should be written to be reused (e.g. a `single_flight(resource_key)` helper + a health-gated task base), not image-specific.

## 6. Phased roadmap

1. ✅ **Stop the block.** Seed enqueues; inline `asyncio.run` generation removed from the reset path. (Unblocks the CPU `local_ollama` reset.)
2. ✅ **Gate the hopper.** Single-flight (`single_flight` Redis lock), per-run wall-clock budget, engine health gate (`image_engine_available`), self-re-arm on progress.
3. ✅ **Engine-appropriate size.** Local size cap is per-ecosystem configurable (`images.generation.max_dimension` → env → default), engine-aware (cloud unbounded). *(Steps remain engine-install-level via the CLI; per-request `quality`/per-type sizes are a documented follow-on.)*
4. ✅ **Capability availability.** `image_generation` gated in `EffectiveToolState` (`get_tools_for_agent` drops `generate_image` when no engine) — agents aren't offered what can't run.
5. ✅ **Observability + fairness.** Unified `drain_image_hopper` interleaves branding + avatars (neither starves) under one lock; `image_hopper_depth(db)` reports pending counts; the run logs `generated / failed / remaining`.
6. ⏳ **Generalize.** Extract `single_flight` + the health-gated drain pattern for the next slow generator (audio/video) — sets up the next local image provider.

## 7. Open questions

- **Single-flight mechanism:** dedicated concurrency-1 queue/worker vs a Redis lock keyed by engine — which composes better with the existing Celery routing?
- **Availability probe cost:** how often to probe engine readiness, and where to cache it (so `EffectiveToolState` is cheap per request).
- **Cloud vs local default:** keep fast cloud generation synchronous at seed (branding ready immediately) and only async the slow path, or always-async for one code path? (Leaning always-async for uniformity + the gating benefits.)
- **Backpressure surfacing:** how a queued-but-not-yet-generated avatar renders in the UI (placeholder vs hidden) until the hopper catches up.
