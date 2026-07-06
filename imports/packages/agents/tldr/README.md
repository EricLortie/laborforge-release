# TLDR — Instinct

| Field | Value |
|-------|-------|
| Slug | `tldr` |
| Class | Instinct (reflex) |
| Kind | `tldr` |
| Capability | `reflex.summarize` |
| Ecosystem | `admin` (platform agent) |
| Tools | none |
| Output | constrained JSON contract (`tldr`) |

## What it is

A one-line summary reflex. Given text it returns a single-line gist.

## How it runs

TLDR is a **reflex Instinct**: invoked with a typed input via
`InstinctService.invoke_instinct(db, "tldr", input)` (or the `consult_instinct`
MCP tool). One constrained LLM call — no conversation, no tools, no memory. The
cheapest model tier is resolved at invoke time; the output is validated against
the `tldr` contract in `modules/services/instinct_contracts.py`.

See [docs/architecture/INSTINCTS.md](../../../../docs/architecture/INSTINCTS.md).
