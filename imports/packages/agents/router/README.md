# Router — Instinct

| Field | Value |
|-------|-------|
| Slug | `router` |
| Class | Instinct (reflex) |
| Kind | `router` |
| Capability | `reflex.route` |
| Ecosystem | `admin` (platform agent) |
| Tools | none |
| Output | constrained JSON contract (`router`) |

## What it is

A routing reflex. Given an input and a fixed set of labels it returns exactly one label. The cheap branch step for workflows.

## How it runs

Router is a **reflex Instinct**: invoked with a typed input via
`InstinctService.invoke_instinct(db, "router", input)` (or the `consult_instinct`
MCP tool). One constrained LLM call — no conversation, no tools, no memory. The
cheapest model tier is resolved at invoke time; the output is validated against
the `router` contract in `modules/services/instinct_contracts.py`.

See [docs/architecture/INSTINCTS.md](../../../../docs/architecture/INSTINCTS.md).
