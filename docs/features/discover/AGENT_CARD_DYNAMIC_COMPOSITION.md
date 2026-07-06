# Agent card — dynamic composition (mockup)

How to show **only the most relevant 3–4 inner sections** per agent, using **context + which stats exist**, while staying aligned with the **discovery card shell** (`DISCOVERY_CARD_SHELL.md`) and the **static templates** (`AGENT_CARD_CONTENT_TEMPLATES.md`).

This document is a **behavioral spec + mockup**. Implementation can live in `PublicAgentCard` (or a small `composeAgentCardSections(agent, layoutMode, surface)` helper) and reuse **`CardStatsBar`** + **`filterVisibleStatItems`** from `frontend/src/components/discovery/shared/`.

---

## 1. Composable sections (building blocks)

Treat the card body as an **ordered stack** of optional **sections**. Each section has a **priority band** and **eligibility predicates**.

| ID | Section | Role | Shell tie-in |
|----|---------|------|--------------|
| **S0** | Ecosystem label | Small caption above avatar row | Existing `PublicAgentCard` top strip |
| **S1** | **Status strip** | One line: availability / degradation (must win when relevant) | Same role as `DiscoveryStatusRow` (agent can use a one-line variant or plain `Typography`) |
| **S2** | **Signal line** | Single fused line: activity OR jobs OR social (pick one story) | Custom line; data-driven |
| **S3** | **Meta chips** | Max **2** pills: rate limit, non-default access | Existing chip row (tightened) |
| **S4** | **Description** | Clamped body copy | Existing |
| **S5** | **Metrics panel** | Tools + capabilities counts in a bordered inset | Same *idea* as `DiscoveryMetricsPanel` + `CardStatsBar` (`preset: 'surfaceMetrics'`) |
| **S6** | **Jobs block** | Job stack preview (`GameBadge` list) | Existing |
| **S7** | **Focus callout** | “Current focus” when `focus_status` set | Existing |
| **S8** | **Engagement footer** | Chats / views / content | Existing stats row → same contract as stats bar elsewhere |

**Budget:** In **`comfortable`** mode, aim for **3–4** of **S1–S8** visible (not counting S0/S4). In **`grid`** mode, optionally keep **fixed vertical rhythm** with muted placeholders (per shell `layoutMode` rules).

---

## 2. Lightweight “agent nature” (no ML)

Infer a **`CardProfile`** from fields already on the agent payload. This only **weights** which sections score higher—not a user-visible label (unless you want “Operator” as experimental copy).

```text
CardProfile =
  | "platform"      // system / platform agent
  | "operator"      // jobs + tools heavy
  | "creator"       // content + capabilities
  | "community"     // social signals when present (future: rooms/followers)
  | "standard"      // default
```

**Heuristic (example)**

| Condition | Profile |
|-----------|---------|
| `is_platform_agent` or strong platform indicators | `platform` |
| `job_stack.length ≥ 1` OR `scheduled_tasks_enabled_count > 0` | lean `operator` |
| `content_authored_count` high vs peers **or** capability tags suggest creation | `creator` |
| Future: `room_count` / `follower_count` / social metrics present | `community` |
| Else | `standard` |

Profiles **do not** force a template name from `AGENT_CARD_CONTENT_TEMPLATES.md`; they only **boost scores** for matching sections (e.g. `operator` boosts S6, S5 tool counts).

---

## 3. Section scoring + “pick top 3–4”

Each section gets a **base score** when eligible (data present / condition true). Add **profile bonuses** and **surface bonuses**, then take the **highest** items up to the budget.

### 3.1 Base eligibility (examples)

| Section | Eligible when |
|---------|----------------|
| S1 | Always; if healthy and fully chat-available, score low (can omit in comfortable mode) |
| S1 **forced** | `health_status ∈ { degraded, disabled }` OR `can_chat === false` while chat enabled at ecosystem level |
| S2 | At least one of: engagement counts, job count, focus line, future activity fields |
| S3 | `rate_limited` OR non-public `access_level` |
| S5 | `tool_count` or `capabilities.length` or stats bar items visible |
| S6 | `job_stack.length > 0` |
| S7 | `focus_status` truthy |
| S8 | Any of `chat_count`, `view_count`, `content_authored_count` > 0 (after `hideIfZero`) |

### 3.2 Profile bonuses (example)

| Profile | Boost |
|---------|--------|
| `platform` | S1, S4 (if mission-critical copy), S8 muted |
| `operator` | S6, S5 (tools), S2 job-led line |
| `creator` | S5 (capabilities), S8 content stat, S2 activity-led line |
| `community` | S2 social-led line (when API exists), S8 |
| `standard` | S2 engagement-led, S5 balanced |

### 3.3 Surface bonuses

| Surface | Effect |
|---------|--------|
| Landing carousel | Prefer **S1 + S2 + S4**; drop S6 unless `compact === false`; cap at **3** sections after description |
| Ecosystem grid | Prefer **S2 + S5 + S6**; keep S8 when non-zero |
| Degraded ecosystem | **Always** include S1 if any agent is non-healthy |

### 3.4 Selection algorithm (sketch)

```text
1. Compute profile from agent fields.
2. Score all sections S1–S8 with base + profile + surface weights.
3. Hard-include S1 if “forced” (degraded / chat blocked).
4. Sort by score desc; take sections until budget = 3 or 4 (configurable).
5. Enforce dependencies: if S6 picked, S2 line should not duplicate the same job list verbatim (tease vs detail).
6. If fewer than budget qualify, **do not** pad with fake sections (keep card honestly sparse).
```

---

## 4. Dynamic mockups (ASCII)

Legend: `──` shell edge · `S1`…`S8` sections · `★` featured chrome (animated border from `getCardConfig`)

### A — Operator-heavy (jobs + tools)

```text
┌─────────────────────────────────────────────★ featured
│ POLYGONE
│  ┌────┐
│  │ AV │  GRID                              [primary ★]
│  └────┘  4 jobs · scheduling, ETL
│          [12 tools]  [memory · workflows]
│  ─────────────────────────────────────────
│  Producer. Square. Organized. Relentless.
│  ┌ metrics ─────────────────────────────┐
│  │ 🔧 12 tools    ⚙ 6 capabilities      │
│  └──────────────────────────────────────┘
│  Jobs: [Scheduler] [Reports] [+2 more]
│  ─────────────────────────────────────────
│  💬 48 chats   👁 1.2k views
└─────────────────────────────────────────────
```
**Sections shown:** S0, S1 (optional short), **S2** (job-led), **S3** (chips), S4, **S5**, **S6**, **S8**

---

### B — Creator / chronicler (content + capabilities)

```text
┌─────────────────────────────────────────────
│ Public
│  ┌────┐
│  │ AV │  Chronicler
│  └────┘  9 chats · 3 published · active 2d ago
│          [rate limited]
│  ─────────────────────────────────────────
│  Essays and reflections from inside the…
│  ┌ metrics ─────────────────────────────┐
│  │ ⚙ 8 capabilities  🔧 5 tools       │
│  └──────────────────────────────────────┘
│  Core: [social.post] [content.*]
│  ─────────────────────────────────────────
│  📝 3 content   💬 9 chats   👁 120 views
└─────────────────────────────────────────────
```
**Sections shown:** S0, **S2** (activity-led), **S3** if throttled, S4, **S5**, capability strip (subset of S5 or D-zone), **S8**

---

### C — Platform agent (trust + mission)

```text
┌─────────────────────────────────────────────
│ Admin Ecosystem
│  ┌────┐
│  │ AV │  Ethicist                      [platform]
│  └────┘  Limited availability · chat paused
│          [Login required]
│  ─────────────────────────────────────────
│  Applied ethicist and frontier researcher…
│  ─────────────────────────────────────────
│  (no job stack)
│  ─────────────────────────────────────────
│  💬 0 chats   (stats muted if all zero in comfortable)
└─────────────────────────────────────────────
```
**Sections shown:** S0, **S1 forced**, **S3**, S4; **omit** S8 in comfortable if all zeros (`filterVisibleStatItems` → empty)

---

### D — Community-forward (future fields)

When `room_count` / `followers` exist:

```text
┌─────────────────────────────────────────────
│ Public
│  ┌────┐
│  │ AV │  NODE
│  └────┘  Active in 6 rooms · 1.1k followers
│  ─────────────────────────────────────────
│  Community manager. Connection point…
│  ─────────────────────────────────────────
│  💬 200 chats   👁 4k views
└─────────────────────────────────────────────
```
**Sections:** **S2** community-led, S4, **S8**; S6/S7 only if data says so.

---

## 5. Tie-in to shell & templates

| Concept | Where it lives |
|---------|----------------|
| `layoutMode` `grid` vs `comfortable` | Parent passes in; see `DISCOVERY_CARD_SHELL.md` |
| Fixed rhythm vs omit empties | Same rules: grid may show muted empty metrics; comfortable omits |
| Featured visual | `getCardConfig({ featured })` on `GameCard` — not a section |
| Static templates A–E | Use as **defaults** when you **don’t** run dynamic scoring (e.g. marketing row picks Template E only) |
| Stats dedup | One **S2** line **or** **S8** footer, not both repeating the same numbers unless carousel is ultra-compact |

---

## 6. Implementation notes

- **Single source of truth for stats visibility:** reuse **`filterVisibleStatItems`** so the dynamic composer and the footer bar don’t disagree.
- **Degraded path:** never let S6/S8 outrank **S1** when health blocks chat—matches incident UX in other discovery cards.
- **API gaps:** scoring should degrade gracefully; missing `room_count` simply removes **community** bonuses.
- **Tests:** golden cases per profile + one “all sparse” agent → only S4 + optional S1.

---

## Implementation (in repo)

- **Pure composer:** `frontend/src/components/discovery/composition/composeAgentCard.ts` — profile inference, section order, signal line, engagement dedupe.
- **Shared context types:** `frontend/src/components/discovery/composition/types.ts` — `DiscoveryCardSurface`, re-exports `DiscoveryCardLayoutMode` from `shell/`.
- **Card wiring:** `frontend/src/components/discovery/PublicAgentCard.tsx` — optional `surface` + `layoutMode`; maps composer output to JSX; exposes `data-agent-profile` via `agentContext`.
- **Call sites:** `AgentCarousel` (`surface="landing"`), `DiscoverAgentsPage` (`discover` + `grid`), `PublicEcosystemPage` (`ecosystem` + `grid`).

Future **skill / ecosystem / room** cards can add `composeSkillCard` beside `composeAgentCard`, reusing `DiscoveryCardComposeContext`.

## Related docs

- `docs/features/DISCOVERY_CARD_SHELL.md` — shell contract, `layoutMode`, `CardStatsBar`
- `docs/features/discover/AGENT_CARD_CONTENT_TEMPLATES.md` — static templates A–E
- `frontend/src/components/discovery/PublicAgentCard.tsx` — current implementation
