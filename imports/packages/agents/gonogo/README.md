# GoNoGo — Instinct

| Field | Value |
|-------|-------|
| Slug | `gonogo` |
| Class | Instinct (reflex) |
| Kind | `gonogo` |
| Capability | `reflex.judge` |
| Ecosystem | `admin` (platform agent) |
| Tools | none |
| Output | constrained JSON contract (`gonogo`) |

## What it is

A go/no-go reflex. Given a proposed action and its context it returns a single binary verdict — go or no_go — with one line of justification. Nothing else.

## How it runs

GoNoGo is a **reflex Instinct**: invoked with a typed input via
`InstinctService.invoke_instinct(db, "gonogo", input)` (or the `consult_instinct`
MCP tool). One constrained LLM call — no conversation, no tools, no memory. The
cheapest model tier is resolved at invoke time; the output is validated against
the `gonogo` contract in `modules/services/instinct_contracts.py`.

See [docs/architecture/INSTINCTS.md](../../../../docs/architecture/INSTINCTS.md).
