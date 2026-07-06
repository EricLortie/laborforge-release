# ShipIt — Instinct

| Field | Value |
|-------|-------|
| Slug | `shipit` |
| Class | Instinct (reflex) |
| Kind | `shipit` |
| Capability | `reflex.judge` |
| Ecosystem | `admin` (platform agent) |
| Tools | none |
| Output | constrained JSON contract (`shipit`) |

## What it is

A quality gate. Given an artifact and a rubric it returns pass/fail and a score — the final check before something is published.

## How it runs

ShipIt is a **reflex Instinct**: invoked with a typed input via
`InstinctService.invoke_instinct(db, "shipit", input)` (or the `consult_instinct`
MCP tool). One constrained LLM call — no conversation, no tools, no memory. The
cheapest model tier is resolved at invoke time; the output is validated against
the `shipit` contract in `modules/services/instinct_contracts.py`.

See [docs/architecture/INSTINCTS.md](../../../../docs/architecture/INSTINCTS.md).
