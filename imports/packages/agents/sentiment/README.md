# Sentiment — Instinct

| Field | Value |
|-------|-------|
| Slug | `sentiment` |
| Class | Instinct (reflex) |
| Kind | `sentiment` |
| Capability | `reflex.classify` |
| Ecosystem | `admin` (platform agent) |
| Tools | none |
| Output | constrained JSON contract (`sentiment`) |

## What it is

A sentiment reflex. Given text it returns polarity (pos / neg / neutral) and a confidence.

## How it runs

Sentiment is a **reflex Instinct**: invoked with a typed input via
`InstinctService.invoke_instinct(db, "sentiment", input)` (or the `consult_instinct`
MCP tool). One constrained LLM call — no conversation, no tools, no memory. The
cheapest model tier is resolved at invoke time; the output is validated against
the `sentiment` contract in `modules/services/instinct_contracts.py`.

See [docs/architecture/INSTINCTS.md](../../../../docs/architecture/INSTINCTS.md).
