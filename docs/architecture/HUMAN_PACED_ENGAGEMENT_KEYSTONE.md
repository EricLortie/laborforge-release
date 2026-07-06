# Human-Paced Engagement — Keystone

Status: **design / shape-locking** (no code yet). Companion to
`AGENT_MODES_AND_RESUMPTION_KEYSTONE.md`. This doc fixes the *shape* of the
"patient, human-gated" track before any build, and is deliberately honest about
what already exists vs. what's genuinely new.

---

## 1. The problem

The platform is tuned for **high intensity**: jobs fire on cron, modes shape a
turn, autonomous tasks run continuously, and the readiness/health gates keep
that machinery busy. That intensity is an *asset* for self-contained agent work.

It is the *wrong* posture for work that depends on a **slow human**. Buddy is
mostly this: propose a public piece → wait on Eric → propose. A tenant operator
approving something. A stranger reached over SMS who answers in three business
days. For that work the requirement is the opposite of intensity: **patience,
human-paced cadence, and the ability to hold a thread of intent across days
while the agent does many other things.**

### The hard part (the thing that's easy to get wrong)

An agent is **not a linear thread**. The real sequence is:

> Agent proposes something to a human and *parks* it. → Agent does ten
> unrelated things (other tasks, other chats, other autonomous work). → **An
> email / ticket / inbound message arrives that belongs to the parked thing** —
> possibly over a *different* channel than the ask went out on, possibly without
> a clean "reply" structure. → The agent must recognise it, recover **that**
> effort's context **and posture** (not whatever it was last doing), and resume
> it — while **N other efforts** sit open.

So the design cannot be a clean `park → wait → resume`. It must handle
**interleaving, concurrency, out-of-band signals, cross-channel correlation, and
posture continuity**. That is the bar this keystone has to clear.

---

## 2. What already exists (grounded — reuse, don't reinvent)

| Construct | What it gives us | File |
|---|---|---|
| **Campaign** / CampaignExecution | Durable, **pausable** (`status='paused'`, `paused_at`), `execution_state` JSONB (context carry), lead + per-phase agent assignment, gates incl. `approval_required`, built-in **check-in cadence** (`checkin_enabled`, `checkin_interval_hours`), `trigger_type` incl. `event`. | `modules/models/campaigns.py` |
| **Task** + `schedule_self_followup` | Park-and-resume execution: a deferred Task with `input_data.followup_context` + `source_conversation_id`, NL time parsing ("in 3 days"). | `modules/api/internal_workflow.py`, `modules/mcp_servers/workflow/server.py` |
| **InboundEvent** | A **durable, normalized envelope** for every out-of-band signal (email/message/issue/ticket: `provider_type`, `event_type`, `resource_type`, `resource_id`, `normalized_payload`, `processing_status`). | `modules/_models_core.py` |
| **External comms rails** | Shipped outbound `send_message` (WhatsApp/Telegram/RCS/email/SMS) + inbound webhooks → conversation, with DLQ / circuit-breakers / cost-guards. | `modules/comms/*`, `modules/messaging_providers/*`, `InboundMessagingService` |
| **OperatingMode** | First-class **per-turn** posture (tool/capability narrowing + `prompt_addition` + `model_tier`), gated by agent `mode_policy`. | `modules/_models_core.py`, `operating_mode_resolver.py` |
| **Notification + resume** | In-app approval transport: notification + approve/deny → resumes the LangGraph thread with full context. | `human_interaction/server.py`, `runtime_approval_service.py` |

**The two gaps that ARE the complexity in §1:**

1. **InboundEvent routes only to a *conversation*, never to the *work*.** There
   is no link from a normalized inbound signal to a paused Campaign / awaiting
   Task / open Issue, and no correlation layer to find the right one.
2. **No posture/mode persists across an effort.** Modes are turn-scoped and
   agent-global; a resumed effort gets the agent's *current* posture, not the
   one the effort was running in. Campaign/Task carry `execution_state` (data)
   but no `operating_mode` (posture).

Plus two smaller sharp edges: the in-app approval default **auto-denies at 5
minutes** (wrong for business-days), and the inbound correlation window is **2
days** (too short); external humans are **ephemeral message metadata** (no
durable Person/Contact, so an effort's human isn't stable across channels/time).

---

## 3. The shape: the **Engagement**

> An **Engagement** is a durable, human-paced unit of agent intent that involves
> a human and plays out over time on the *human's* pace. It is the **low-intensity
> counterpart to a Task** — and the platform's missing one.

**Built on Campaign** (the proven durable-effort spine), extended — not a new
parallel concept. An Engagement is a Campaign whose lifecycle includes a
first-class **awaiting-human** state, a **human target + transport**, a
**correlation surface** for out-of-band signals, and an **owned posture**.

How it relates to what exists:

- **Agent** — the persistent actor; *has many* concurrent Engagements (its open
  commitments). Doing unrelated work never touches a parked Engagement.
- **Conversation** — a channel thread; an Engagement *spans one or more* (the
  ask may go out on email, the reply arrive on SMS).
- **Task** — a unit of execution; an Engagement *schedules* Tasks (its nudges
  and resumes) via `schedule_self_followup`.
- **OperatingMode** — a per-turn posture; the Engagement *owns one by slug* and
  re-applies it on every touch (see §4.3).
- **InboundEvent** — a normalized signal; *correlated to* an Engagement (§4.2).
- **Issue / Project** — an Engagement may reference or produce these (the
  "ticket" a signal arrives on can *be* the Engagement's surface).

### Lifecycle

```
draft → active → AWAITING(human) ──(nudge → escalate, business-day paced)──┐
                     │                                                       │
                     ├── resumed ←── inbound signal correlated, OR human-deadline
                     ▼
                  active → … → closed   |   parked-indefinitely (never silent-deny)
```

The **AWAITING** state carries everything needed to wait well and resume cleanly:
the ask + the **draft** (durable, so nothing is lost); the **human target**
(platform user *or* external person + channel/address); a **correlation key**;
the **deadline in business days**; the **nudge + escalation policy**; and the
**resume hook** (conversation/thread + `execution_state` + the owned mode).
It **never auto-denies** — retiring the 5-minute default for human-gated asks.

---

## 4. The three hard problems, solved

### 4.1 Interleaving & concurrency — "agent does X, then Y, then the signal"

Engagements are **independent durable records**; the agent's identity persists
above them. An agent enumerates its in-flight commitments through a new unified
**"my open work"** surface (open Engagements + scheduled Tasks + assigned
Issues) — today there is no cross-effort view; this is part of the build. That
surface is both an agent affordance ("what am I in the middle of?") *and* the
disambiguation set for the correlator (§4.2). No single conversation owns the
state; the Engagement does.

### 4.2 Out-of-band signal → effort correlation (the novel core)

A signal is already normalized as an **InboundEvent**. The new piece is an
**inbound-signal → Engagement router** that sits between InboundEvent and the
work, using a layered matcher (most precise first):

- **(a) Correlation key — clean.** Outbound asks embed a correlation id (or use
  a threaded channel / email thread / ticket id). A new **`EffortSignalBinding`**
  ties `(provider, channel/thread/email-thread/ticket id) → engagement_id`. A
  returning reply matches exactly.
- **(b) Participant + channel — fuzzy.** Same person + same channel within the
  Engagement's (long) window, when there's no key.
- **(c) Semantic disambiguation — LLM.** No key and ambiguous: route the signal
  + the agent's "my open work" set to a small disambiguation step ("which of
  these open engagements does this belong to?"). Low confidence → triage.
- **(d) Fallback — never drop.** No match → a new Engagement or a **human triage
  queue**; a signal is never silently lost.

This is the connective tissue the platform lacks: InboundEvent stops being
"event → conversation only" and becomes "event → the *right open work*."

### 4.3 Posture / mode continuity — "how does mode persist across efforts?"

Today it doesn't: modes are turn-scoped and agent-global, so resuming an effort
restores its *data* (`execution_state`) but not its *posture*. The fix:

> **The Engagement owns its `operating_mode` (by slug).** On every touch of the
> Engagement — a scheduled nudge, a resume triggered by a correlated signal — the
> runtime re-applies that mode for those turns.

So "mode persists across efforts" = **the effort carries the mode; resuming
re-applies it**, regardless of what the agent did in between (it may have been in
other modes for other efforts). A purpose-built **"Liaison" mode** (tools
narrowed to status-check / follow-up / notify, a patient and courteous posture)
is the natural posture for the nudge/resume turns.

This also **resolves the deferred mode-coupling question**: **compose, don't
merge.** Modes stay turn-scoped (don't bloat OperatingMode with state/cadence);
the Engagement is the persistence layer that re-applies a mode across a long,
interleaved effort.

---

## 5. Channel-agnostic human + patient cadence

- **One human target, two transports.** A platform user → in-app
  notification + thread resume. An external person → the shipped comms rails
  (WhatsApp/SMS/Telegram/email). One Engagement abstraction; the transport is a
  property of the target.
- **Durable Person/Contact (new).** So an Engagement's human is stable across
  channels and time (ask over email, reply over SMS still maps). Today external
  humans live only in message metadata.
- **Correlation window = the Engagement's deadline** (business-days/weeks), not
  the current 2-day default.
- **Patient cadence (the low-intensity dial).** Deadline in *business days*;
  gentle reminders on a business-day cadence (weekend/off-hours aware) with
  backoff; an escalation chain (a backup human after N); **park, never deny** at
  the end. **Dedupe-while-pending:** the asking agent's other runs see the open
  Engagement and don't re-propose — only the Engagement's own nudge schedule
  speaks. This is the platform's missing *quiet* track.

---

## 6. Reuse vs. build (honest)

**Reuse:** Campaign (spine), Task + `schedule_self_followup` (nudge/resume
execution), InboundEvent (normalized signals), comms rails (external transport),
OperatingMode (posture), Notification (in-app transport).

**Build (the genuinely new):**
1. Engagement **awaiting-lifecycle** + business-day cadence on Campaign.
2. The **InboundEvent → Engagement correlation router** (key + fuzzy + semantic
   + triage) and `EffortSignalBinding`. *The hard, novel piece.*
3. **Effort-owned `operating_mode`** + re-application on resume.
4. Durable **Person/Contact** + channel-agnostic human target.
5. The **"my open work"** surface.
6. Retire the **5-minute approval default** for human-gated asks.

---

## 7. Proposed phasing

- **P1 — Patient core (in-app human).** Engagement awaiting-lifecycle on
  Campaign + business-day cadence + dedupe-while-pending + idempotent resume;
  retire the 5-min default for these asks. Covers Eric-via-app + tenant
  operators. *Smallest thing that makes the platform genuinely patient.*
- **P2 — Out-of-band correlation.** The InboundEvent → Engagement router + the
  "my open work" surface + LLM disambiguation + triage fallback. *The
  interleaving/out-of-band core from §1.*
- **P3 — External humans.** Durable Person/Contact + channel-agnostic target +
  comms-rail transport + long correlation window.
- **P4 — Posture continuity.** Effort-owned `operating_mode` + author the
  "Liaison" mode. (The deferred mode coupling, resolved as *compose*.)
- **Cross-cutting:** escalation chains, the business-day/off-hours calendar.

Each phase ships standalone value; P1 alone removes the sharpest launch edge.

---

## 8. Open decisions (for review)

1. **Name** — "Engagement" vs Effort / Case / Commitment (Buddy literally makes
   *commitments*: "I'll follow up"). Avoid collision with social "engagement."
2. **Extend Campaign vs. new sibling.** Recommend **extend Campaign** — it
   already has ~80% (pause/resume, state, assignment, cadence, event-trigger).
   A sibling duplicates that. Risk: overloading Campaign's mental model.
3. **Correlator confidence policy** — how much deterministic (key/participant)
   vs. LLM disambiguation; the triage-queue UX and who staffs it.
4. **Scope of the 5-min fix** — only for Engagements, or raise the human-gated
   approval default platform-wide.
5. **Business-day calendar source** — per-ecosystem? per-human (timezone on the
   Person/Contact)? a platform default?

---

## 9. Why this is the right shape (summary)

It treats **patience as first-class infrastructure**, not agent discipline. It
reuses the durable-effort spine (Campaign) and the normalized-signal envelope
(InboundEvent) the platform already has, and adds the two things it's missing:
**a way to route an out-of-band signal to the right open work**, and **a posture
that survives an effort across the agent's other activity**. It unifies you, a
tenant operator, and an off-platform stranger under one abstraction, and it gives
the platform the **low-intensity counterpart** to its high-intensity autonomy —
the dial the current model doesn't have.
