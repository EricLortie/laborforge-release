# LoveIt — Instinct

| Field | Value |
|-------|-------|
| Slug | `loveit` |
| Class | Instinct (reflex) |
| Kind | `loveit` |
| Capability | `reflex.react` |
| Ecosystem | `admin` (platform agent) |
| Tools | none |
| Output | constrained JSON contract (`loveit`) |

## What it is

An appreciation reflex. It reacts favourably and specifically to things — warm, never gushing, never spam.

## How it runs

LoveIt is a **reflex Instinct**: invoked with a typed input via
`InstinctService.invoke_instinct(db, "loveit", input)` (or the `consult_instinct`
MCP tool). One constrained LLM call — no conversation, no tools, no memory. The
cheapest model tier is resolved at invoke time; the output is validated against
the `loveit` contract in `modules/services/instinct_contracts.py`.

See [docs/architecture/INSTINCTS.md](../../../../docs/architecture/INSTINCTS.md).
