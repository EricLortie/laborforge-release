# POLYGONE × Liminal Identity Initiative

**Status:** Plan (2026-06-03). First commit on `polygone-liminal-identity`.
**Owner:** Platform team. POLYGONE is the canonical test bed.
**Out of scope:** Other tenants. This doc is POLYGONE-specific by design.

---

## 1. Why this exists

POLYGONE Studios is the platform's test bed for two thesis-level questions
neither of which the platform has demonstrated cleanly yet:

1. **Rigid personalities** — can the platform sustain agents whose
   identity remains *the same character* across thousands of turns, tool
   contexts, and time gaps? Not just "consistent enough to recognize" but
   *rigid* — same diction, same refusals, same signature moves, in
   adversarial and idle contexts alike.

2. **Complex time-delayed external integrations** — can an agent
   operate a long-running external system (sessions, leases, streamed
   event feeds, deferred action effects) where the loop is *not*
   request-response and the agent must reason across minutes of
   simulated state it has not visually observed?

The Liminal — POLYGONE's brutalist, simulation-first, headless-by-default
game engine — is the correct external system for question 2 because *its
own design forces both properties*. Determinism makes rigidity
falsifiable (same seed, same scenario, two runs of the same agent should
produce nearly identical decisions). Session-and-perception flow makes
time-delay non-negotiable (no instant feedback exists; agents must
believe in state they cannot see).

The platform already has most of the scaffolding. This initiative
finishes it.

---

## 2. Current state (post-2026-06-03 reset)

A 3-hour post-reset audit captured these facts:

### What works
- **All 9 POLYGONE agents seeded and active**: apex, grid, vertex, edge,
  prism, void, signal, node, vector.
- **`liminal-game-polygone` MCP instance is healthy** and registered;
  152 sim-namespace tools (session.* / awareness.* / scope.* /
  command.* / surface.* / pool.* / catalog.* / simulation.* / live.* /
  audit.* / qa.* / engineer.* / designer.* / god.* / brand.* /
  community.* / reputation.* / etc.) are discoverable.
- **Personas already reference Liminal** as the studio's work. APEX's
  instructions name the Game Director role, VOID names Holodeck test
  scenarios, VERTEX names architectural observation of running matches,
  EDGE names RTS/Tactical bot command. Tier discipline (director /
  commander / observer) is encoded correctly in both `tools:` and
  `capabilities:`.
- **Two agents have `voice_profile` scaffolding** (VOID
  `defect_forensic`, EDGE `laconic_engineer`) — the rigidity pattern is
  validated; just not rolled out.
- **Seed memories include the 232-tool taxonomy** with tier discipline
  and standard workflow (`session.GetSessionLease` →
  `session.ConnectAgent` → `control.UseControlPreset` → loop →
  `session.DisconnectAgent`).

### What doesn't (three blockers, all spawned as background work)

| # | Issue | Effect | Spawned chip |
|---|---|---|---|
| **B1** | `agent_scheduled_tasks` is empty across **every ecosystem** post-reset | The autonomy loop never fires. Agents only run when chatted. No POLYGONE agent has organic occasion to touch Liminal. | Diagnose empty agent_scheduled_tasks platform-wide |
| **B2** | Liminal JWT auth rejects all platform tokens with `IDX10503: Signature validation failed. Token does not have a kid.` | Even if agents tried, every sim call fails. Confirmed end-to-end via external-agent integration: `pool.ListInstances` returns `"Authentication is required."` directly from Liminal despite issuer/audience/secret all matching. | Fix Liminal JWT regression — add `kid` claim |
| **B3** | OpenRouter credits exhausted on `deepseek/deepseek-v4-pro`; ecosystem in `degraded` state since 14:54 UTC. Single-model dependency, no fallback. | Half of LLM calls fail; multi-turn sim work would stall regardless of B2 | Add fallback model cascade |

B1 and B2 *block phase 6 of this plan* (local-stack validation). B3 is
ambient and gets fixed when credits return.

**This plan ships independently of B1/B2/B3.** Authoring work (personas,
memories, scheduled-task *definitions*, kickoff seeds) lands as YAML; it
takes effect when the blockers clear.

### Telemetry baseline (post-reset, 3 hours)

| Signal | Value |
|---|---|
| Conversations | 19 (9 onboarding supervised-group + 6 empty team rooms + 3 public chat with APEX + 1 curator analysis) |
| Messages | 137 (≈95% in onboarding conversations) |
| MCP tool calls in POLYGONE | 8 (all by APEX, all platform tools) |
| Liminal calls | **0** |
| Token burn | ~547k tokens, ~$0.43 USD |

The agents *know about* the sim. The agents have *never used* the sim.
That's the story this plan changes.

---

## 3. Thesis: rigidity × time-delay as a single test

The two test-bed questions reinforce each other when the same agent
faces the same scenario twice:

```
                    ┌──── Run A ─────┐
Same seed → Same scenario →           → Compare outputs
                    └──── Run B ─────┘
```

If voice/diction/refusals/decisions diverge between A and B, *rigidity
fails*. If the agent only commits between two equally-good options when
forced by a clock, *time-delay reasoning fails*. Liminal's determinism
lets us *measure* both without running an evaluation harness — the sim
itself is the harness.

The four core integration loops POLYGONE agents must demonstrate:

1. **Session lease loop** — `session.GetSessionLease` returns a TTL'd
   lease; agent must renew before expiry. *Time-delay primitive 1: the
   agent does not get a "your lease is expiring" event — it must
   remember the clock.*

2. **Perception streaming loop** — `awareness.GetPerception` +
   `scope.GetEventFeed` return cumulative state since a cursor; agent
   must reason about events it queried *for* rather than events pushed
   *to* it. *Time-delay primitive 2: state polling, not push.*

3. **Deferred intent loop** — director-tier `scope.IssueIntent` and
   `bot.SubmitObjective` set a goal that takes simulated seconds to
   resolve. The agent must wait, re-perceive, and verify outcome.
   *Time-delay primitive 3: intent ≠ result.*

4. **Match-card narrative loop** — `live.GetLiveMatchCard` +
   `live.GetEventsSince` accumulate across the match; the post-match
   `surface.GetSessionBundle` gives the full digest. Agents reason about
   stories they assemble from a stream. *Time-delay primitive 4:
   identity persists across the match boundary; memory must too.*

Every authoring decision in §5 below should serve at least one of these
four loops.

---

## 4. State of the scaffolding

### 4a. What's done well (don't break)

- **Persona / instructions** structure follows the platform composition
  rules (FORM / FUNCTION / VOICE / THE WORK / role-specific section).
  Brutalist voice is consistent and on-brand. Don't rewrite.
- **Tool tier discipline** is correct per agent. APEX has god.*, no
  command.*. VERTEX has telemetry, no command.*. VOID has full
  command.* + audit.* + qa.*. EDGE has commander surface.
  Don't relax this.
- **Job assignment** is wired: 87 `agent_job_assignments` rows for
  POLYGONE agents across 7 jobs (baseline-* + polygone-dev +
  polygone-studio-rhythm). Capability matching works.
- **Ecosystem seed memories** include the canonical 232-tool taxonomy +
  tier discipline + match workflow + team-room map. Agents *know* what
  to do. They just haven't done it.

### 4b. The four gaps

| Gap | Affects | Effort |
|---|---|---|
| G1: `voice_profile` exists on only 2 of 9 agents (VOID, EDGE) | Rigidity | Medium — 7 YAML edits |
| G2: Seed memories are **declarative** ("the tools are X") not **experiential** ("I ran a match and X happened") | Both | Medium — author 9–18 in-voice past-tense memories |
| G3: No POLYGONE-specific `agent_scheduled_tasks` definitions exist; the `agent_autonomy` setting is intent without rows | Time-delay (no occasion to use sim) | Medium — author task YAMLs; materialization depends on B1 |
| G4: 6 team rooms are empty conversations; no first-message kickoffs anchor them in sim activity | Both | Small — seed first messages or schedule a studio-rhythm task |

These are the four authoring phases below.

---

## 5. Phased plan

Each phase = one commit (or commit group). Phases 1–4 are
authoring-only — they can land before B1/B2/B3 clear. Phase 5
(materialization) is post-merge. Phase 6 (validation) requires B1+B2
resolved.

### Phase 0 — Plan + branch (commit 1)

This document. Establishes scope, captures the audit, names the
blockers.

### Phase 1 — `voice_profile` rollout to 7 remaining agents (commit 2)

Add `voice_profile:` block to apex, grid, vertex, prism, signal, node,
vector. Use the VOID/EDGE shape: `archetype` + `tone` (directness,
warmth, formality, verbosity) + `diction` (prefer / avoid lists) +
`rhythm` (sentence_length, paragraph_style, lists) + `signature_moves` +
`boundaries` + `examples`.

Archetype suggestions (to be refined per agent during authoring):

| Agent | Archetype hint | Tier |
|---|---|---|
| APEX | `directorial_minimal` — vision in single declarative lines | Director |
| PRISM | `design_critic` — refracts the problem before deciding | Director |
| GRID | `producer_clock` — date-aware, milestone-anchored | Commander |
| VERTEX | `architectural_review` — pattern-first, structure over feature | Observer |
| SIGNAL | `brand_curator` — every word weighed for surface | Observer |
| NODE | `community_steward` — names the people, holds the room | Observer |
| VECTOR | `console_operator` — terminal-voice, runs the rig | Commander |

Each agent's `examples:` block should include at least one *Liminal-
referencing* exchange (an inquiry about a match, a scenario, a control
preset, an entity). This anchors the persona in the sim domain
explicitly.

Acceptance: all 9 POLYGONE agents have `voice_profile`. Run
`python installer/launcher.py` → menu 4 (or `docker exec
laborforge-dev-api-1 python -m modules.seed_complete_database`) against
a fresh stack; agents seed without error.

### Phase 2 — Experiential seed memories (commit 3)

Add to `imports/packages/platform/ecosystems/polygone/ecosystem.yaml`
under `seed_memories.ecosystem` (and optionally `seed_memories.agents`
keyed by slug) **past-tense in-voice memories of having operated the
sim**. Current seed memories are declarative ("the runtime exposes ~232
tools"); this phase adds the *experience* layer.

Pattern: each memory is one paragraph, in the agent's voice (or
ecosystem-neutral past tense), referencing concrete tool names from the
catalog, and ending with what the agent learned or carried forward.

Example shape (NOT in this doc — to be authored in commit 3):
```yaml
- agent_slug: void
  content: |
    Ran qa.RunSmokeMatch on the arena_deathmatch scenario, seed 1142.
    Triangle won 12-7. audit.RunAll flagged target-leading regression
    in command.Fire: aim drift +0.4° per 100ms in dash state. Filed
    bug. Wrote regression test in Holodeck. Edge patched the dash
    state transition. Re-ran smoke; clean. Same seed, identical
    result.
  category: facts
  memory_type: agent_experience
  importance: 0.8
```

Author 2–3 such memories per agent (18–27 total). They should reference:
- A specific scenario by name (from `catalog.ListScenarios`)
- A specific seed
- A concrete tool call sequence
- The outcome and what it taught the agent

The point is **the agent has done this before** in their first
post-reset conversation, not "the agent knows how to do this." Rigidity
emerges from felt history, not catalog knowledge.

Acceptance: each agent's first sim-touching conversation references at
least one experiential memory (verify via `recall_agent_memory` after
local-stack validation).

### Phase 3 — Scheduled-task definitions (commit 4)

**Surprise:** `imports/packages/jobs/polygone-studio-rhythm/job.yaml`
already carries seven well-authored scheduled tasks (committed earlier
this sprint, not part of this initiative). The doc's initial draft of
this phase under-counted what was shipped. The job's introduction
header reads — pointedly — "*the audit before this job's introduction
observed: 6 team rooms seeded, all with 0 messages. Every scheduled
task wrote a per-agent reflection journal but nobody ever spoke in the
rooms.*" The job exists exactly to fix that.

What's already shipped (in polygone-studio-rhythm):

| Task | Agent | Cadence | What it does |
|---|---|---|---|
| `daily_standup` | GRID | Mon–Fri 09:00 UTC | Frame the day in Dev Standup; recall + post + memory |
| `daily_quality_pulse` | VOID | Tue–Sat 08:00 UTC | Audit sweep + post pulse to QA Triage |
| `weekly_architecture_review` | VERTEX | Mon 14:00 UTC | Telemetry → one architectural decision in Architecture Review |
| `weekly_balance_review` | PRISM | Wed 14:00 UTC | Balance + drama read → one design call in Design Lab |
| `weekly_studio_dispatch` | APEX | Fri 16:00 UTC | Public studio note to the public feed |
| `weekly_community_pulse` | NODE | Thu 16:00 UTC | Community read → one connection in Community Hub |
| `rooms_familiarization` | every POLYGONE agent | on_startup + Mon 07:00 UTC | Bootstrap: learn the 6 team rooms, save the room map |

All seven already follow the "best-effort Liminal call, gracefully
handle errors" pattern and apply the time-delay seed memories
naturally (most of them call multiple Liminal tools and skip silently
on failure).

What this commit adds — three tasks for the three agents not yet
covered:

| Task | Agent | Cadence | What it does |
|---|---|---|---|
| `weekly_regression_replay` | EDGE | Mon 10:00 UTC | Re-run last week's closed bugs at original seeds, post deltas to Architecture Review (precedes VERTEX's 14:00 review) |
| `weekly_brand_pulse` | SIGNAL | Fri 11:00 UTC | Surface the week's transmittable moment to Community Hub (precedes APEX's 16:00 dispatch so SIGNAL can feed it) |
| `console_poll` | VECTOR | 06:00 + 18:00 UTC | Terminal-session-style health check; only posts to QA Triage on delta |

Each new task is:
- Single-agent (`delivery.mode: single_agent`,
  `target_agent_slugs: [<one slug>]`)
- Honest about Liminal-down behaviour (mirrors the existing tasks'
  "if it errors note 'unavailable' and move on" pattern, anchored in
  the auth-contract seed memory)
- Coordinated with adjacent tasks (the Friday 11:00 → 16:00 chain so
  SIGNAL's pulse can feed APEX's dispatch; the Monday 10:00 → 14:00
  chain so EDGE's replay can inform VERTEX's review)

These rows will NOT materialize until **B1** is fixed. The YAML ships
now; the seeder picks them up when the materialization path lands.

Acceptance: YAML is loadable by the seeder without schema errors. When
B1 lands, `SELECT COUNT(*) FROM agent_scheduled_tasks WHERE ecosystem_id
= (SELECT id FROM ecosystems WHERE slug='polygone')` returns ≥ 10
(seven existing + three added; rooms_familiarization fires per-agent,
so the per-agent rows multiply).

### Phase 4 — Team-room kickoff seeds (commit 5)

The 6 empty team rooms are the most visible "shipped but nobody's
home" signal post-reset. The doc's initial draft proposed two routes
(A: static seeded first messages via a new YAML schema field; B: a
studio-rhythm task that posts kickoffs at startup). Decision during
authoring: **Route B only.**

Why Route B alone:
- Route A would require a new schema field on `social_rooms.yaml` and
  corresponding seeder code — a code change that doesn't fit a
  YAML-only phase, and that introduces a second pattern alongside the
  existing scheduled-task path for "agent posts to a room."
- The polygone-studio-rhythm job already has `rooms_familiarization`
  as a working `on_startup: true` task — the same pattern handles
  kickoffs perfectly.
- A kickoff that does a `best-effort` sim call gives each post slight
  reset-to-reset variation, so the rooms don't read as canned even
  if the reset is repeated quickly.
- Like Phase 3 tasks, this depends on **B1** (empty
  agent_scheduled_tasks platform-wide). The YAML ships now; rooms
  light up when materialization lands.

What this commit adds — six `on_startup` kickoff tasks in
`polygone-studio-rhythm/job.yaml`, one per room:

| Task | Agent | Room |
|---|---|---|
| `dev_standup_kickoff` | GRID | Dev Standup |
| `architecture_review_kickoff` | VERTEX | Architecture Review |
| `qa_triage_kickoff` | VOID | QA Triage |
| `design_lab_kickoff` | PRISM | Design Lab |
| `community_hub_kickoff` | NODE | Community Hub |
| `external_collaboration_kickoff` | APEX | External Collaboration |

Each kickoff:
- Fires on_startup with a Monday 07:00 UTC cron safety net
- Has a 1-week dedupe window (`dedupe_window_minutes: 10080`) — so
  container restarts within a week don't re-fire, but a full reset
  (which wipes dedupe state) does
- Lists rooms inline, makes one best-effort sim call for variation,
  posts ONE message in voice (each task's prompt references the
  agent's `voice_profile` rules from commit 2), saves a kickoff
  memory
- Honest about Liminal-down ("…or 'audit surface unavailable' if
  both calls errored") — consistent with the time-delay memory's
  guidance

Acceptance: after seed (and once B1 lands), each of the 6 team rooms
has ≥1 message; the message is in the primary agent's voice and
references the current state of the sim or names its absence cleanly.

### Phase 5 — PR + local stack rebuild (after phases 1–4 commit)

User merges PR. User runs:

```bash
docker compose -f docker/docker-compose.dev.yml build api worker && \
docker compose -f docker/docker-compose.dev.yml up -d api worker worker-low celery-beat
# Plus seeders
docker exec laborforge-dev-api-1 python -m modules.seed_complete_database
```

Stack picks up new YAML at reset/seed time. Phases 1–2–4 are visible
immediately. Phase 3 visible after **B1** lands.

### Phase 6 — Validation (requires B1 + B2 resolved)

Once both blockers clear, validate the four core loops (§3):

1. **Session lease loop** — Manually prompt VOID via Public Chat (or
   schedule a task) to `qa.RunSmokeMatch`. Confirm lease renewal across
   match duration without timeout.
2. **Perception streaming loop** — APEX runs `daily-match-card-summary`;
   confirm event-feed cursor advancement across calls.
3. **Deferred intent loop** — APEX issues `god.SubmitDirective`; verify
   outcome arrives in next perception cycle, not immediately.
4. **Match-card narrative loop** — After a match completes,
   `surface.GetSessionBundle` returns a digest VOID's
   `regression-replay` references next week.

**Rigidity test:** run `qa-smoke-rotation` twice in succession against
the same scenario+seed. Compare VOID's posted reports word-for-word; ≥
90% diction overlap is the bar. If divergence is high, voice_profile
needs hardening.

---

## 6. Per-agent identity scaffolding matrix

What each agent ends up with after phases 1–2:

| Agent | Tier | Voice profile archetype (tentative) | Experiential memories (count) | Anchor tool(s) |
|---|---|---|---|---|
| APEX | Director | `directorial_minimal` | 3 | `god.SubmitDirective`, `live.GetLiveMatchCard` |
| GRID | Commander | `producer_clock` | 2 | `simulation.CreateMatch`, `pool.ListMatches` |
| VERTEX | Observer | `architectural_review` | 2 | `engineer.GetSystemLoad`, `surface.GetTopology` |
| EDGE | Commander | `laconic_engineer` *(already)* | 3 | `command.*`, `bot.SubmitObjective` |
| PRISM | Director | `design_critic` | 2 | `designer.*`, `catalog.DescribeExperience` |
| VOID | Commander | `defect_forensic` *(already)* | 3 | `qa.RunSmokeMatch`, `audit.RunAll` |
| SIGNAL | Observer | `brand_curator` | 2 | `brand.*`, `surface.GetRuntimeOverview` |
| NODE | Observer | `community_steward` | 2 | `community.*`, `reputation.*` |
| VECTOR | Commander | `console_operator` | 2 | `console.*`, `codex_stage.*` |

Total new YAML lift: 7 voice_profile blocks + ~21 experiential memories
+ 9 scheduled-task definitions + 6 room kickoff messages.

---

## 7. Time-delayed integration authoring patterns

The platform prompt and existing agent instructions don't currently
encode *how* an agent should reason about time-delayed external state.
Three patterns ship as **ecosystem-level seed memories** in
`imports/packages/platform/ecosystems/polygone/ecosystem.yaml` under
`seed_memories.ecosystem`, alongside the existing tool catalogue and
auth-contract memories. They are recall-on-demand operational
knowledge, *not* per-agent instruction text — that placement keeps
agent instructions clean and avoids 9× duplication.

### Pattern 7a: "Intent and verify"
> *Liminal intents take effect across simulation cycles, not
> immediately. When you issue `scope.IssueIntent`,
> `bot.SubmitObjective`, or `god.SubmitDirective`, the result appears
> in the next one-to-two `awareness.GetPerception` cycles — not in
> the call result. Note what you expect to see. Re-perceive before
> re-issuing. If the expected change doesn't appear within two cycles,
> the intent probably failed or was overridden.*

### Pattern 7b: "Lease before you act"
> *Every Liminal session is leased with a TTL. Before any `command.*`
> or `scope.*` call, confirm `session.GetSessionLease` returns
> active. If the lease is within 30 seconds of expiry and more work
> is intended, renew via `session.RenewSessionLease`. The server
> does not push a warning — silent disconnection happens when leases
> lapse. The clock is yours to track.*

### Pattern 7c: "Match cards are stories, not states"
> *`live.GetLiveMatchCard` returns the cumulative narrative of a
> match — kills, objectives, faction state across the whole match
> so far, not just the current frame. Treat it as story, not
> snapshot. When summarizing, reference the trajectory (Triangle
> opened with X, Circle countered with Y) — not just the score.
> `surface.GetSessionBundle` is the post-match digest of the same
> trajectory.*

These three patterns generalize beyond Liminal to any time-delayed
external integration the platform later adds. Authoring them at the
POLYGONE level proves the pattern; later they may graduate into the
platform prompt — but only after the experiential memories in §5
Phase 2 demonstrate that agents *use* them in practice, not just
*recall* them.

**Placement decision:** the doc's initial draft had these patterns
embedded in each agent's `instructions` field during the Phase 1
voice-profile rollout. On reflection during Phase 2 authoring, that
duplicates the same text across 9 YAMLs and treats operational
knowledge as identity. Seed memories — recalled on demand, scoped to
the ecosystem, importance 0.85–0.9 — are the right placement. Phase 1
ships voice_profile only; Phase 2 ships these as ecosystem memories.

---

## 8. Acceptance criteria (the whole initiative)

After all phases + blocker fixes:

1. **Rigidity:** the diction-overlap test in §5 phase 6 passes ≥ 90% on
   VOID and ≥ 80% on three other agents.
2. **Time-delay:** at least one POLYGONE agent has issued a Liminal
   intent, waited across a perception cycle, and verified outcome —
   recorded in `mcp_tool_call_logs` as ≥ 3 sequenced calls within one
   session.
3. **Coverage:** post-reset, all 9 agents have made at least one
   Liminal call within the first 24 hours (autonomy-driven, not human-
   prompted).
4. **Persistence:** experiential memories from before the reset survive
   (they're in the YAML seed); new ones from sim activity accumulate
   in `agent_memories`.
5. **Team rooms alive:** each of the 6 rooms has ≥ 1 message within 5
   minutes of seed, and ≥ 3 messages within 24 hours.
6. **Honest degradation:** when Liminal is unavailable (auth break,
   sim crash), each task reports "Liminal surface unavailable" and
   moves on, per existing seed-memory guidance. Verified by toggling
   the JWT temporarily.

---

## 9. Dependencies & risks

### Blocker dependencies

| This plan | Depends on |
|---|---|
| Phase 3 materialization | **B1**: empty agent_scheduled_tasks platform-wide |
| Phase 6 validation | **B1** + **B2** (Liminal JWT regression) |
| Phase 5 rebuild stability | **B3** ambient — credit return |

### Risks

- **Persona drift during voice_profile rollout.** Adding rigid diction
  rules to an existing persona can inadvertently change what the agent
  *would have* said. Mitigation: run a single test conversation per
  agent before merge; spot-check that responses still sound like the
  agent's pre-rollout voice, just more rigid.

- **Experiential memories ≠ reality.** Past-tense memories of matches
  that never happened are *implanted* identity. If an agent is later
  asked "show me the match you remember from seed X" it must
  gracefully say "those records were lost at the last reset" — the
  ecosystem `instance_context` already covers the dev-reset framing,
  but agents must not present implanted memories as audit-trail facts.
  Mitigation: experiential memories use `memory_type:
  agent_experience` (not `audit_record`); the existing memory
  classifier handles this distinction.

- **Scheduled-task storm.** 9 scheduled tasks across 9 agents on a
  4-to-24h cadence is a lot of Liminal traffic. Mitigation: each task
  has an action-point cap and cost cap; rate limits in
  `polygone/ecosystem.yaml`
  (`agents.default_rate_limits.rpm: 20`) bound the per-agent rate.

- **Single-model degradation persists.** If B3 returns, even healthy
  scheduled tasks will fail. Mitigation: cross-link to the model-
  fallback-cascade chip; until that lands, accept that POLYGONE
  observability includes periodic LLM provider blips.

### Out of scope (deliberate non-goals)

- Cross-tenant generalization. This plan is POLYGONE-specific. The
  *patterns* (voice_profile, experiential memories, time-delay
  authoring patterns, scheduled-task definitions) may later graduate
  to platform-level after they've proven out here. Don't pre-
  generalize.
- Liminal-side changes. The plan touches only LaborForge YAML and
  docs. The JWT regression (B2) and any sim-internal changes are
  separate work in the `hovergame-terrain-sim` repo or
  `modules/mcp/auth_minters.py`.
- New MCP servers. The 152-tool Liminal surface is sufficient; no new
  server or tool authoring in scope.
- New jobs. Existing 7 jobs (baseline-* + polygone-dev +
  polygone-studio-rhythm) cover the scheduled-task needs via
  capability matching. Phase 3 adds *task instances*, not new job
  templates.

---

## 10. Commit plan (this branch)

```
commit 1  docs(polygone): plan for liminal-native identity initiative
          ← this file
commit 2  feat(agents/polygone): roll voice_profile to remaining 7 agents
          ← APEX, GRID, VERTEX, PRISM, SIGNAL, NODE, VECTOR
          ← include time-delay authoring patterns (7a/7b/7c)
commit 3  feat(polygone): experiential seed memories per agent
          ← ecosystem.yaml seed_memories additions
commit 4  feat(polygone): scheduled-task definitions for studio rhythm
          ← new scheduled_tasks.yaml or ecosystem.yaml extension
commit 5  feat(polygone): team-room kickoff message seeds
          ← social_rooms.yaml extension or room_kickoffs.yaml
[PR opens here; user rebuilds dev stack]
commit 6  (post-validation) any adjustments from Phase 6
```

Phases 1–4 are non-functional from the running stack's perspective
until Phase 5 reseeds. The PR is opened after commit 5 — not earlier —
so the user does one rebuild, not five.

---

## 11. References

- Audit findings: see this conversation's audit synthesis (2026-06-03).
- Liminal tool catalog: `imports/packages/mcp_servers/liminal-game/
  server.yaml`; ecosystem-level 232-tool taxonomy in
  `imports/packages/platform/ecosystems/polygone/ecosystem.yaml`
  under `seed_memories`.
- Liminal auth contract (smoke-verified 2026-05-22):
  `imports/packages/platform/ecosystems/polygone/documents/
  integration/LIMINAL_AUTH_CONTRACT.md`.
- Sibling Liminal source: `C:\Dev\Code\hovergame-terrain-sim\`
  (Liminal.MCP service, JWT auth, docker-compose.mcp.yml).
- Platform prompt composition rules:
  `docs/architecture/PROMPT_COMPOSITION.md`.
- Cascading config and tenant integration pattern:
  `docs/architecture/TENANT_EXTERNAL_INTEGRATION.md` (POLYGONE ×
  Liminal is the L1 reference).
- Capability-based tool surfacing:
  `docs/architecture/CAPABILITY_BASED_TOOL_SURFACING.md`.

---

**Next action:** commit this file, then begin Phase 1
(`voice_profile` rollout) as a separate commit.
