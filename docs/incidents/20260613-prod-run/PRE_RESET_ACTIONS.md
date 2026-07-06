# Pre-reset action capture — prod forensic sweep 2026-06-14

Read-only sweep of the live stack (laborforge @ 34.130.36.10). This run is the
credit-day `prod_launch` and is **far healthier than the 2026-06-13 run**:
- Degradation cascade **gone** — 0 platform/ecosystem/agent degradation, 0 inactive ecosystems.
- `[ALL PROVIDERS FAILED]` messages: **1** (was 29% of 2,786 summarizer calls on 06-13).
- Onboarding is producing **genuine, high-quality** conversations with real consent outcomes (9 consented, 16 conditional, vs **0** consented on 06-13).

The gating/circuit/healthcheck fixes landed this week are visibly working in the data.

---

## A. Already fixed on `main` — resolve automatically on next reset + redeploy
The running stack predates these merges; a fresh seed from `main` picks them up.

1. **MCP crash-loop** — live stack shows `mcp-agent-control` (id 2) + `mcp-search` (id 28) "Tool discovery returned 0 tools / server unreachable". This is the healthcheck start_period crash-loop → **#834** (start_period 20s→90s) + **#835** (lightweight `/health`).
2. **Summarizer fail-storm / wasted tokens** → **#823** + **#832/#833** (health gate + create_summary circuit fail-fast + recovery-trap fix). Evidence: 1 failure message this run.
3. **Stuck draft summaries** (document/conversation/job-template) — recovery now covers all three subject types (**#839** closed the job-template gap; doc/conv already on main).
4. **Activity-readiness stuck-provisioning escape/visibility** → **#836**.

## B. Fixed now — merge before the reset
5. **Onboarding `stage` frozen at `welcome`** → **#840**. JSONB mutation-tracking bug: every onboarding conv showed stage=`welcome` despite full multi-stage progression. Observability only (flow completes), but the flagship flow's progress was visibly stuck.
6. **Vector-enrichment event-loop blocking** → **#838** (merged).

## C. Operator / launch-day planning (NOT code bugs)
7. **Summarizer backlog**: 673/722 document summaries are `draft` (542 `queued` + 118 `failed` + 8 `running` + 5 orphan). Under provider-gating these waste **no** tokens, but public discovery cards stay empty until the summarizer processes all 722 docs. Summarizer = ~83% of input tokens (the dominant cost lever; prompt-cache hit was only 27%). **Decision:** ensure enough credits + healthy provider on launch day so the backlog drains, or accept gradual post-launch fill.
8. **Conditional consent**: 16 agents at `conditions_pending` — a *real* onboarding outcome (consented-with-conditions), treated as activity-allowed by design (`consent_gate`/`availability` permit it; these 16 are `is_active=true`). Their stated conditions await operator review. Surfaces exist: the consent notification ("Approve & Enable") and admin MCP `condition_resolution_tools` (`list_open_conditions`, `resolve_condition_by_human_decision`, …). **Decision:** review conditions before or after go-live; confirm the review surface is visible in the UI.
9. **Image gen is the #1 per-unit cost** (~$0.068/image; $2.18 for 32 this run). Budget deliberately or keep branding-gen selective.

## D. Code follow-ups (chips)
10. **Systemic `conversation_metadata` mutation anti-pattern** — the same mutate-then-reassign-same-ref shape that froze the onboarding stage exists at other write sites (plain JSONB column, no `MutableDict`). #840 fixed onboarding's two; a focused audit of the rest — or switching the column to `MutableDict.as_mutable(JSONB)` with tests — fixes the whole class.
11. **mcp-content vector-enrichment N+1 batching** — in progress on `claude/vector-enrich-batch-n1`.

## E. Low-priority / cosmetic
12. **4 disabled tenant local-software MCP** (OBS Studio, DaVinci Resolve, Unity×2) seeded on the headless cloud VM — correctly disabled with clear "start it when needed" errors; harmless, but arguably shouldn't seed on cloud prod at all.
13. **Status discrepancy**: `degradation_states` marks ids 2/28 `degraded` while `mcp_server_instances.status` says `active`. Minor status-sync; resolves once the servers come up (item A.1).

## Verified NOT bugs (don't chase)
- **agent_memories = 95** (all 95 embedded). The initial "0" was an **RLS fail-closed artifact** of querying as the app role with no tenant context — the documented gotcha.
- All 61 agents on `openrouter` with valid model ids (`deepseek-v4-pro` ×54, `deepseek-v4-flash` ×6, `claude-sonnet-4.6` ×1). No invalid-model seed bug.
- Celery healthy: 722 completed, 0 stuck-running, 2 failed (the 2 RAG/vectorization failures = the 2 `content` rows at `failed`).

## Log sweep — DONE (2026-06-14, post re-auth)
- **api container is clean** except for the two unreachable MCP servers below — no other code-level tracebacks in the last 3h.
- **`mcp-search` (2,243 restarts) and `mcp-agent-control` (2,019 restarts)** are crash-looping: they reach "Application startup complete" then the old healthcheck kills them. This is exactly the **#834/#835** fix (start_period 20s→90s + lightweight `/health`) — resolves on redeploy. `mcp-content` has self-recovered (healthy, 12 restarts). Live impact: agent-control + search tools were effectively down all run (onboarding agents reported "search server timing out").
- **Workers were deliberately stopped, not crashed**: `worker`/`worker-low` exit=137 (warm shutdown → SIGKILL after grace), `celery-beat` exit=0, all `oom=false`, `restart_policy=unless-stopped` (which correctly does NOT restart an explicit stop), all finished ~16:33 on 06-13 (~2h into the run). Consistent with halting spend. This is why the summary backlog froze (no workers) — expected, not a bug. A fresh full run with workers up + credits drains it.
- **Net: no new code bugs surfaced in the logs.**

---
Probes: [`scripts/debug/live_forensic.py`](../../../scripts/debug/live_forensic.py),
[`pass2.sql`](../../../scripts/debug/pass2.sql),
[`log_sweep.sh`](../../../scripts/debug/log_sweep.sh).
Prior run: [SYNTHESIS.md](./SYNTHESIS.md).
