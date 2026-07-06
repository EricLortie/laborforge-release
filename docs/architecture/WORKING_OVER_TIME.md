# Working Over Time — how an agent carries work across time

> Status: decision guide + coherence contract. The *mechanisms* described here
> all ship today; the **coherence layer** (the unified "my open work" surface and
> cross-mechanism linkage) is phased at the end of this document.

LaborForge gives an agent several different ways to *not finish something right
now* — to defer, schedule, wait, or hand off, and pick the work back up later.
Each is legitimately distinct. The risk is not that we have too many; it's that
nothing tells an agent (or a package author) **which one to reach for**, and
nothing stops the same piece of work from being tracked in two of them at once.

> **The rule of thumb:** many threads are good; tangled threads are not. A single
> unit of intent should live in **exactly one** mechanism, owned by one entity,
> closed once. When two mechanisms genuinely both apply, **link** them — don't
> duplicate them.

---

## The mechanisms

| Mechanism | Reach for it when… | Agent tool | Durable record | Cadence / how it comes back | Owner → closer |
|---|---|---|---|---|---|
| **Self-followup** (deferred self-execution) | *You* need to continue your own work at a later time, and **no human is in the loop**. "Pick this back up in 3 days." | `schedule_self_followup(description, when, context)` — workflow MCP | a `Task` (`task_type="self_followup"`, `function_name="execute_agent_task"`) | the scheduler fires at `scheduled_for`; your `context` is hydrated back into working memory | the agent → runs once (or on its cron) and completes |
| **Engagement** (patient, human-paced) | You're **waiting on a specific human's decision** and must wait at *their* pace (days), without nagging or auto-denying. | `open_engagement` / `list_open_engagements` / `resolve_engagement` — human_interaction MCP | an **Engagement** on a `Campaign` (`settings["engagement"]`) | business-day nudge sweep (`engagement.process_nudges`); resolved when the human answers via the approval pill | the agent owns it; the human's answer (or `resolve_engagement`) closes it |
| **Approval** (block-now on a human) | You need a human **yes/no before you act**, and it's reasonable to surface it inline *now* (not a multi-day wait). | `request_approval` — human_interaction MCP | a `Notification` (+ in-conversation approval artifact) | resumes the paused graph thread on decision; **may auto-expire** (`expires_in_hours`) | the agent's turn is paused; the decision resumes it |
| **Issue / ticket** (human-tracked backlog) | The work is a **trackable backlog item** a human (or team) should see, prioritize, and schedule — a bug, a feature, a chore. | `create_issue` (+ project tools) — projects MCP | an `InternalIssue` in an `InternalProject` (status workflow, assignees, `due_date`, labels) | **passive** — it sits in the backlog; nothing auto-resurfaces it to an agent (see *Tangle 4*) | whoever is assigned; closed by status → `done` |
| **Campaign** (multi-phase coordination) | Work spans **multiple phases and/or multiple agents**, with hand-offs and phase gates. | `create_campaign` (+ phase/assignment tools) — campaigns MCP | a `Campaign` (+ phases, assignments, hand-offs) | phase transitions + optional per-agent **check-ins** (`checkin_enabled`, LLM-gated) | the lead agent; closed when phases complete |
| **Job** (recurring authored cadence) | A **recurring** unit of work on an operator/author-defined schedule (daily report, weekly sweep). Authored in a package, not created at runtime. | *(authored)* — `job.yaml` `scheduled_tasks` with a `cadence` | a `JobInstall`; the runner fans out a `Task` per due window | `run_job_schedule_runner` (every ~5 min) creates deterministic `Task`s; temp jobs auto-retire (`until` / `expires_at` / `max_runs`) | the package/operator; per-window Tasks complete |
| **Operating mode** (posture, not a thread) | You want to **change how you work** (tool scope, model tier, prompt addition) for a turn or an effort — not defer anything. | mode selection / `mode_policy` | turn-scoped `conversation_metadata["operating_mode"]` | re-applied per turn; an Engagement persists its mode for re-application on resume | n/a — composes *with* the above, it is not a unit of work |
| **Escalation** (beyond your authority) | The decision is **above your authority or expertise** and must go up the org hierarchy. | `escalate_issue` — org_structure MCP | a delegation / escalation record | routed to the next level / admin / human | the higher agent or human resolves |

(Bootstrap one-shots — `ecosystem_memory_bootstrap`, `assistant_orientation`, etc. — are the *platform's* run-once Tasks, not a runtime agent choice; listed in [Working Over Time §appendix] only for completeness.)

---

## The decision tree

```
Is this work a change in how I work right now (tools / model / posture)?
  └─ yes → operating mode. (Not a deferred thread. Stop here.)

Do I need to defer or wait?
  ├─ I just need to continue MY OWN work later, no human involved
  │     └─ schedule_self_followup(when=…)            # Task
  │
  ├─ I'm waiting on a HUMAN's decision
  │     ├─ …and it's fine to wait days, patiently      → open_engagement     # Engagement
  │     ├─ …and I need a yes/no NOW, inline             → request_approval    # Notification
  │     └─ …and it's above my authority                → escalate_issue      # Escalation
  │
  ├─ This is a backlog item a human should track/prioritize
  │     └─ create_issue                                 # InternalIssue
  │
  ├─ This spans multiple phases / multiple agents
  │     └─ create_campaign                              # Campaign
  │
  └─ This should recur on a fixed schedule
        └─ author a Job with a cadence                  # Job  (author-time, not runtime)
```

**Worked example — Buddy proposing a public piece about Eric:**
- Buddy drafts the piece *now* (no deferral).
- Buddy needs Eric's go-ahead and Eric may take days → **Engagement** (`open_engagement`), not `request_approval` (which could auto-expire) and not an Issue (Eric isn't running a backlog).
- If Buddy wanted to *also* remember to refresh the piece quarterly → that's a **Job** (recurring), authored in Buddy's package — a separate, non-conflicting thread.
- Buddy does **not** also `schedule_self_followup("check if Eric replied")` — the Engagement already owns the waiting and the nudge cadence. Doing both is the tangle this guide exists to prevent.

---

## Coherence rules (the invariants that keep threads from tangling)

1. **One intent, one mechanism, one owner.** A unit of work lives in exactly one
   of the mechanisms above. Before you open a new thread, check your open work
   (see rule 4) — if it's already tracked, act on the existing thread instead of
   creating a parallel one.

2. **Waiting-on-a-human is owned by the Engagement, not also by a Task.** The
   Engagement *is* the wait. Don't `schedule_self_followup` to "check if they
   replied" — the nudge sweep and the approval-pill resume already do that, and a
   parallel Task will fire independently and double-act.

3. **Link, don't duplicate.** When two mechanisms genuinely both apply (e.g. an
   Engagement whose outcome should also be a tracked Issue), they should
   **reference** each other by a shared correlation key rather than each holding a
   private copy of the intent. *(The correlation key is phased below; until it
   lands, prefer a single mechanism and mention the other in its description.)*

4. **"My open work" is one surface.** An agent should be able to ask *"what am I
   carrying?"* once and see every open thread — engagements, self-followups,
   assigned issues, campaign roles — in one deduped list. *(Phased below. Today
   these are three separate list tools; treat that as a gap, not a license to
   double-track.)*

5. **Tickets are human-tracked; self-resurfacing work is a Task or Engagement.**
   An `InternalIssue` is a backlog item for *people* to see and schedule. Nothing
   automatically brings an assigned issue back to an agent. If you need the work
   to come back to *you* on its own, use `schedule_self_followup` (time-based) or
   an Engagement (human-gated) — optionally linked to the issue.

6. **Cadence gating is intentional and asymmetric — know why.** Reminding a human
   is inference-free, so the **engagement nudge sweep is deliberately *not*
   LLM-gated** (it must fire even when the model backbone is down). Anything that
   spends an LLM turn — **campaign check-ins, self-followups that run an agent,
   job fan-out** — *is* gated (`skip_if_backbone_down`) so it defers cleanly during
   an outage. If you add a new producer, gate it iff it spends inference.

---

## Where it's actually tangled today (honest assessment)

Most of the conceptual separation is sound — each mechanism has a real, distinct
job. The genuine gaps, in priority order:

1. **No unified "my open work" view.** Engagements, self-followup Tasks, assigned
   Issues, and Campaign roles are four separate queries that don't cross-
   reference. An agent can't easily see it's about to double-track. *(Rule 4.)*

2. **No cross-mechanism linkage.** Nothing connects an Engagement to the Issue it
   should produce, or a self-followup to the Campaign it belongs to. Each
   mechanism dedupes only within itself (`schedule_self_followup` doesn't dedupe at
   all — `DedupeStrategy.NONE`). *(Rule 3.)*

3. **Tickets don't self-resurface.** `InternalIssue.due_date` exists but no sweep
   nudges on overdue issues or brings an assigned issue back to its agent. A
   ticket is a passive record. This is *fine if intended* (humans run the backlog)
   but should be **stated**, not accidental. *(Rule 5.)*

Two things that look like tangles but are **fine by design**, and should not be
"fixed":

- **Engagement lives inside Campaign.** That's deliberate reuse of Campaign's
  durable lifecycle, not an overload. An Engagement is queryable as
  `settings["engagement"]`; a plain Campaign has no such key.
- **Asymmetric LLM gating** (engagement nudges un-gated, check-ins gated) is
  correct — see rule 6. It needs *documenting*, which this does, not changing.

---

## The plan (coherence layer)

Phased, each independently shippable. The first two also unblock the Engagement
keystone's **P2 correlation router** (which matches an inbound email/ticket
against the agent's open work — impossible without a unified surface + keys).

- **C1 — Unified "my open work" surface.** One read-only aggregator (service +
  agent tool) returning the agent's open threads across mechanisms — engagements,
  self-followup Tasks, assigned Issues, Campaign roles — normalized to a common
  shape (`kind`, `title`, `waiting_on`, `deadline_at`, `link`), sorted by urgency.
  This is the practical anti-tangle: *see all threads, don't duplicate them.*

- **C2 — Correlation key + linkage.** A lightweight, optional `correlation_key`
  (and/or `links: [{kind, id}]`) carried by each mechanism so related threads
  reference each other instead of duplicating intent. Lets C1 collapse "the same
  work seen in two places" into one row, and gives the P2 router its match target.

- **C3 — Engagement P2 correlation router** (from the engagement keystone): an
  inbound out-of-band event (email/ticket reply) is matched — by correlation key,
  then participant/channel, then LLM disambiguation against C1's open-work list —
  back to the parked thread it belongs to, and never dropped.

- **C4 — (optional) Ticket ↔ agent resurfacing.** If we want assigned Issues to
  come back to agents, either a gentle overdue/assignment sweep *or* the explicit
  pattern "link the Issue to a self-followup/Engagement that owns the cadence."
  Decide deliberately; don't grow a second nudge system by accident.

- **C5 — Surface the decision tree to agents.** Fold the decision tree (above)
  into agent-facing guidance (a prompt section or skill) so the choice is made
  well at runtime, not just documented here.

See also: [HUMAN_PACED_ENGAGEMENT_KEYSTONE.md](HUMAN_PACED_ENGAGEMENT_KEYSTONE.md)
(the Engagement design and its P2–P4 phases) and
[AGENT_MODES_AND_RESUMPTION_KEYSTONE.md](AGENT_MODES_AND_RESUMPTION_KEYSTONE.md)
(operating modes / posture).
