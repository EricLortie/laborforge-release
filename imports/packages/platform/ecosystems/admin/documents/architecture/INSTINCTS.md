# Instincts — constrained-output reflex agents

An **Instinct** is an agent whose identity is a **closed output contract**, not a
free-form persona. Its possible outputs are small enough to enumerate and
validate every one of them — which is exactly what makes a narrow agent safe to
put in front of a broad one's work (a gate, a judge, a router). The seeded
`bot` agent (constrained "Bot-speak" output) is the prototype; the launch roster
adds nine single-purpose reflexes.

## How an Instinct is invoked

A caller (an agent, a workflow node, or an autonomy gate) reaches an Instinct
over one of two rails. The **reflex rail** is the new, lightweight path; the
**capable rail** is the existing `summon_bot` sub-agent machinery.

```mermaid
flowchart TB
    Caller["Caller — bot · orchestrator · workflow · gate"]
    Caller -->|reflex| CI["consult_instinct · invoke_instinct()"]
    Caller -->|capable| SB["summon_bot"]

    subgraph REFLEX["Reflex rail — one constrained call, no conversation"]
      CI --> SVC["InstinctService"]
      SVC --> STEP["1 resolve agent by slug<br/>2 cheapest tier (no hardcoded model)<br/>3 one llm.chat — no convo / memory / tools<br/>4 parse + validate contract"]
      STEP --> RES["InstinctResult — validated verdict (+ cost, timeline event)"]
    end

    subgraph CAPABLE["Capable rail — full sub-agent turn"]
      SB --> SAE["SubAgentExecutor"]
      SAE --> CONV["isolated sub-conversation + memory + tool selection + graph loop"]
      CONV --> BOT["Bot result"]
    end

    REG["Output contracts (9)"] -. validates .-> STEP
    RES --> Caller
    BOT --> Caller
```

Plain-text view of the same flow:

```
                         Caller
              (bot · orchestrator · workflow · gate)
                   |                         |
              reflex rail                capable rail
                   v                         v
        consult_instinct /              summon_bot
        invoke_instinct()                   |
                   |                         v
            InstinctService            SubAgentExecutor
                   |                         |
        one constrained call:        full sub-agent turn:
        - resolve agent by slug      - isolated conversation
        - cheapest tier              - memory + tool selection
        - one llm.chat               - multi-step graph loop
          (NO convo/memory/tools)          |
        - parse + validate                 v
                   |                    Bot result
                   v
            InstinctResult  <-- validated against the
          (verdict + cost + event)     output-contract registry
```

## The two rails

| | Reflex rail | Capable rail |
|---|---|---|
| Entry | `consult_instinct` (MCP) or `invoke_instinct()` (in-process) | `summon_bot` |
| Engine | `InstinctService` | `SubAgentExecutor` |
| Cost | one cheap LLM call | a full turn |
| Conversation / memory / tools | **none** | yes |
| Members | the nine reflex instincts below | `bot` |

The reflex rail deliberately skips the conversation, graph, memory, and
tool-selection machinery — it is a plain function call on the caller's session,
so it can be a "stepping point" inside an ongoing turn or workflow. The capable
rail is correct when the Instinct needs tools and iteration.

## Output contracts

Each reflex Instinct emits one validated shape (`modules/services/instinct_contracts.py`):

| Instinct | Verdict |
|---|---|
| `gonogo` | `go` / `no_go` + reason — the action gate |
| `gatekeeper` | `allow` / `block` + category — content-safety judgment |
| `onvoice` | in-voice? + fidelity score — persona check before publish |
| `shipit` | pass / fail + score — publish quality gate |
| `router` | one label from a caller-supplied set — cheap branch step |
| `loveit` | a short favourable reaction |
| `tldr` | a one-line gist |
| `sentiment` | polarity + confidence |
| `duplicate` | novel? + which item it duplicates |

## How it's represented (no migration)

An Instinct is an ordinary `Agent` row. The class is carried by existing fields,
so it needs no schema change:

- `tags` includes `instinct`
- `settings.instinct` = `{ kind, reflex, tier }` — `kind` selects the contract;
  `reflex: false` marks the capable end (`bot`), keeping it off the reflex rail
- `response_format: json`
- `model_config` is **omitted** — the cheapest tier is resolved at call time, so
  no model name is hardcoded in the package

The API exposes a computed `agent_class` (`instinct` / `standard`) derived from
`settings.instinct`, which the frontend uses for the Instinct badge, filter, and
the verdict-forward chat card.

## Where it pays off

The highest-value placement is as an **evaluator at an autonomy gate** (the AEP
chokepoint): a mandatory `gonogo` or `gatekeeper` reflex in front of a
high-stakes action is a cheap, narrow, auditable check — small enough to
validate, logged in the same trace, and versionable independently of the agent
it guards.

See also: the engineering design note at `docs/architecture/INSTINCTS.md`.
