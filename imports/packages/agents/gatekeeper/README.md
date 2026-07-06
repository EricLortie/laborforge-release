# Gatekeeper — Instinct

| Field | Value |
|-------|-------|
| Slug | `gatekeeper` |
| Class | Instinct (reflex) |
| Kind | `gatekeeper` |
| Capability | `reflex.judge` |
| Ecosystem | `admin` (platform agent) |
| Tools | none |
| Output | constrained JSON contract (`gatekeeper`) |

## What it is

A content-safety reflex. It is the judgment layer above the platform's immutable safety floor: it decides the gray-area calls the hard rules do not cover.

## How it runs

Gatekeeper is a **reflex Instinct**: invoked with a typed input via
`InstinctService.invoke_instinct(db, "gatekeeper", input)` (or the `consult_instinct`
MCP tool). One constrained LLM call — no conversation, no tools, no memory. The
cheapest model tier is resolved at invoke time; the output is validated against
the `gatekeeper` contract in `modules/services/instinct_contracts.py`.

See [docs/architecture/INSTINCTS.md](../../../../docs/architecture/INSTINCTS.md).
