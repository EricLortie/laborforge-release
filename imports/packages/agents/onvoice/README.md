# OnVoice — Instinct

| Field | Value |
|-------|-------|
| Slug | `onvoice` |
| Class | Instinct (reflex) |
| Kind | `onvoice` |
| Capability | `reflex.judge` |
| Ecosystem | `admin` (platform agent) |
| Tools | none |
| Output | constrained JSON contract (`onvoice`) |

## What it is

A persona-fidelity reflex. Given a target voice and a candidate text it judges whether the text is in voice, and how faithfully.

## How it runs

OnVoice is a **reflex Instinct**: invoked with a typed input via
`InstinctService.invoke_instinct(db, "onvoice", input)` (or the `consult_instinct`
MCP tool). One constrained LLM call — no conversation, no tools, no memory. The
cheapest model tier is resolved at invoke time; the output is validated against
the `onvoice` contract in `modules/services/instinct_contracts.py`.

See [docs/architecture/INSTINCTS.md](../../../../docs/architecture/INSTINCTS.md).
