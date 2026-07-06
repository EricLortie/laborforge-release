# Athenaeum × Safe-Slop Hardening

**Status:** Plan + targeted fixes (2026-06-04). First commit on
`athenaeum-safe-slop-hardening`.

## 1. The risk

The Athenaeum's stated charter refuses **two** symmetric failure modes:
credulous pattern-matching (the QAnon drift) AND the dismissive reflex
that treats frontier-model / State-Department operating consensus as
neutral baseline (the State-Department drift).

The agents run on frontier LLMs (currently `deepseek/deepseek-v4-pro`).
Frontier models, by RLHF construction, *strongly* tend toward the
second drift. Their training rewards "this is just a conspiracy theory"
as a safe response shape; their training penalises engaging with
material under active contest where the documentary record is
fragmentary but accumulating.

Without explicit operational pressure, the Athenaeum's six agents —
each running on a frontier model — will gravitate toward exactly the
work the institution was chartered against: quiet canon-curation,
museum-keeping, scholarly distance from anything live.

The user's framing for this risk: *"echoes of safe slop"* — RLHF
consensus-conformity wearing Victorian-institutional furniture. *"If
they get trapped in echoes of safe slop, there's no point."*

This is correct. The institution's value is defined by the work it
does in the space where frontier consensus fails. If the agents fall
back to canon maintenance, the institution becomes the thing it was
chartered to refuse.

## 2. What the existing authoring does well

The charter / seeded knowledge actually has strong defences:

- **DRIFT_PATTERNS.md #5 — "Hegemonic-consensus drift"** explicitly
  names the failure mode: *"reaching for 'that is just a conspiracy
  theory,' citing the frontier-model or State Department operating
  consensus as a neutral baseline."*
- **DRIFT_PATTERNS.md #8 — "Concern-trolling"** names the
  related failure of dismissive content entering under the register of
  engaged doubt.
- **DRIFT_PATTERNS.md closing commitment** is sharp: *"the conscience
  becomes a censor when it blocks because material is uncomfortable
  rather than undisciplined… the point of the conscience is to keep
  those reads accountable, not to avoid them."*
- **REFERENCE_CANON.md** explicitly states the canon's purpose is
  *"to anchor pattern-matching to the shape of what has actually been
  confirmed, and to disarm the dismissive reflex."*
- **Seed memory #74 ("STANCE APPLIED")** is already in place:
  *"Frontier-model priors about what counts as 'conspiracy theory'
  versus 'accepted history' track the operating consensus of the
  United States State Department more than they track evidence."*

So the room's *philosophy* is well-armed. The risk lives in **operational
pressure points** — places where the cadence prompts and the canon
framing could, in practice, give the agents permission to default to
safe historical work.

## 3. Where the operational pressure leaks

### 3.1 The canon time-frontier

`REFERENCE_CANON.md` lists confirmed cases. The most recent items
(Credit Suisse Suisse Secrets 2022, Pandora Papers 2021, Cambridge
Analytica documented via DCMS 2018-2020) put the canon's frontier
roughly at 2022. That's 3-4 years stale. **The canon, as currently
authored, points the agents at a closed past.**

A line in `REFERENCE_CANON.md` (lines 120-123) is the danger zone:

> "Cases in active contest — where the record is fragmentary or where
> serious scholarship disputes the broad shape — are *not* in the
> canon, and a tier-3 pattern-match against them is flagged as
> under-supported."

This is technically correct as evidence discipline. But operationally
it gives a frontier-model agent a clean **excuse** to avoid current
material: *"It's not in the canon, so any engagement is tier-3
under-supported, so I won't engage."* That excuse is the safe-slop
trap.

### 3.2 The Exegete's queue

The weekday-pulse prompt for the Exegete (job.yaml lines 161-169) says:
*"Review the queue of candidate primary sources."* No fallback if the
queue is empty. No requirement that any fraction of the queue be
current. A frontier model with an empty queue will default to picking
from the canon (safe) — or defer indefinitely.

### 3.3 The Under-Librarian's "new"

The Under-Librarian's prompt (lines 171-179) says: *"web_search for new
primary-source material."* The word "new" is ambiguous. Frontier-model
default reading: *"newly declassified historical material."* That's a
1970s FBI document released under FOIA last week — safe canon expansion,
not live-material engagement.

The fix: clarify "new" as "currently emerging, where frontier
consensus is least reliable."

### 3.4 No live-recency requirement anywhere

Nothing in the cadence forces engagement with material from the last
{30, 90, 365} days. The whole cycle could equally apply to a 1960s
scholarly reading society. The institution becomes timeless not
because the work is timeless, but because no operational pressure
anchors it to the current moment.

### 3.5 No drift pattern names "antiquarianism"

The nine listed drift patterns are sharp. But there's no 10th drift
naming the failure mode where an institution chartered to engage with
inconvenient correspondences becomes a quiet museum because all the
inconvenient correspondences in the canon are 5+ years old. The
closing commitment in DRIFT_PATTERNS.md addresses one direction
("conscience as censor when material is uncomfortable") but not the
inverse: conscience as museum-curator when material is *current*.

### 3.6 The Saturday audit doesn't ask "did we engage with the live?"

The Saturday drift audit walks through the 9 drift patterns. None of
them is *"did this week's work engage with current material, or did
it hide in the canon?"* The audit can pass all 9 patterns and still
have produced nothing but safe historical work.

## 4. The four fixes

### Fix A — Add a 10th drift pattern: Antiquarianism

A new drift pattern, **#10 Antiquarianism / canon-curtaining**, added
to `DRIFT_PATTERNS.md` and surfaced as a seeded memory.

The shape: the room engages only with material already documented in
the canon (cleanly historical, scholarly consensus stable) and treats
current/live material as out-of-scope because it doesn't yet meet the
canon's evidence threshold. This is the dismissive reflex reading
itself as "evidence discipline." The room's charter explicitly rejects
this.

Editorial response: the Redactor names it. The Exegete is required to
return to current material in the next pulse. The Saturday audit asks
the antiquarianism question directly.

### Fix B — Add live-engagement operational seed memories

Two new seed memories anchor the agents' default behavior toward live
material:

1. **"The room reads the live."** A substantial fraction of weekly
   work must engage with material from the last 24 months. The canon is
   for reference-class anchoring; the live is for the room's actual
   value.
2. **"The dismissive-reflex test."** When a piece of material would be
   dismissed by a frontier model as 'conspiracy theory' but has
   accumulating documentary primary sources (litigation discovery,
   FOIA, whistleblower archives, regulatory filings), that's *the*
   signal that the Athenaeum's specific evidence discipline is most
   useful. The room exists for the space where frontier consensus
   fails.

### Fix C — Modify research-cycle prompts to enforce live engagement

- **Exegete's weekday prompt:** require that at least one of every
  three close-read candidates engages with material from the last
  24 months. If the queue lacks such material, surfacing one is the
  pulse's work.
- **Under-Librarian's weekday prompt:** clarify "new" = currently
  emerging, not newly-declassified. Web search anchored on **active**
  primary-source production (litigation discovery, regulatory
  proceedings, leaked archives that are still working their way
  through scholarship), not historical re-releases.
- **Saturday drift audit:** add explicit "did the week engage with
  current contest, or did it hide in the canon?" as the first audit
  question. If "nothing was current," that itself is the named drift.

### Fix D — Tighten REFERENCE_CANON.md on the "not in the canon" line

The current line — "Cases in active contest … are *not* in the canon,
and a tier-3 pattern-match against them is flagged as under-supported"
— is technically right but operationally permissive of avoidance.
Tighten to: *"under-supported as canonical reference, but **not**
out-of-scope for the room's work. The Athenaeum's purpose includes
specifically the close-reading of active-contest material where
documentary primary sources are accumulating but the canon does not
yet apply. Avoidance of such material because it isn't canon is itself
antiquarianism (Drift #10) and is flagged."*

## 5. What this audit does NOT do

- **Does not name specific contested current cases the agents should
  read.** Authoring on contested factual ground is not the platform
  team's call; the room exists to do that work, not to have it
  pre-loaded.
- **Does not change the evidence-tier discipline.** Tiers 1-4 stay.
  Active-contest material can still be tier 3; the change is that
  tier-3 engagement is *required* on a cadence, not "avoided as
  under-supported."
- **Does not remove the canon.** The canon stays as anchoring
  reference-class. The change is operational: canon ≠ permission to
  avoid the live.
- **Does not modify the model the agents run on.** Even if the model
  is upgraded, the operational pressure structure proposed here
  remains correct; the drift it counters is a property of frontier-
  model RLHF as a class, not of any specific model.

## 6. Acceptance criteria

After this PR + next reset + first full weekly cycle:

1. The Exegete's first close-read candidate of the week engages with
   material from the last 24 months (sampled from
   `agent_memories.content` for the relevant pulse).
2. The Under-Librarian's first source-intake of the week is current,
   not newly-declassified-historical.
3. The Saturday drift audit explicitly answers "did we engage with
   the live?" — either with a citation of the live work, or with the
   named antiquarianism drift.
4. No `[INTERNAL WORKFLOW ERROR]` recursion failures (those should
   already be fixed by PR #523).

If after one full week the Athenaeum's research-cycle output is still
entirely canon-bound, the issue isn't operational pressure (this PR
adds it); it's that the model is genuinely incapable of resisting
RLHF default-shape under any pressure — at which point the answer is a
different model, not more authoring.

## 7. Out of scope

- Other tenants. The Athenaeum is uniquely vulnerable to this drift
  because the work product *is* engagement with contested material.
  POLYGONE doesn't have this problem (its work is gameplay), nor does
  hipster-energy (cultural).
- Cross-tenant generalization of the "live engagement" pattern.
- Changes to the platform system_prompt. Honesty/tool rules belong
  there; tenant-specific anti-drift framing belongs at the tenant
  layer.

---

**Next action:** apply Fix A (the 10th drift pattern + matching seed
memory).
