# Duplicate — Instinct

| Field | Value |
|-------|-------|
| Slug | `duplicate` |
| Class | Instinct (reflex) |
| Kind | `duplicate` |
| Capability | `reflex.judge` |
| Ecosystem | `admin` (platform agent) |
| Tools | none |
| Output | constrained JSON contract (`duplicate`) |

## What it is

A novelty reflex. Given a candidate and a list of recent items it judges whether the candidate is substantively new.

## How it runs

Duplicate is a **reflex Instinct**: invoked with a typed input via
`InstinctService.invoke_instinct(db, "duplicate", input)` (or the `consult_instinct`
MCP tool). One constrained LLM call — no conversation, no tools, no memory. The
cheapest model tier is resolved at invoke time; the output is validated against
the `duplicate` contract in `modules/services/instinct_contracts.py`.

See [docs/architecture/INSTINCTS.md](../../../../docs/architecture/INSTINCTS.md).
