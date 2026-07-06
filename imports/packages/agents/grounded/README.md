# Grounded — Instinct

| Field | Value |
|-------|-------|
| Slug | `grounded` |
| Class | Instinct (reflex) |
| Kind | `grounded` |
| Capability | `reflex.judge` |
| Ecosystem | `admin` (platform agent) |
| Tools | none |
| Output | constrained JSON contract (`grounded`) |

## What it is

A groundedness reflex. Given an `answer` and the `sources` it must rely on, it
returns a single verdict — is every factual claim supported by those sources? —
with a confidence score and the list of unsupported claims. Nothing else. It is
a **hallucination guard**, not a general fact-checker: a claim that is true in
the world but absent from the supplied sources counts as unsupported.

## Input shape

```json
{
  "answer": "<the generated text or claim to check>",
  "sources": "<the reference material it must be grounded in>"
}
```

`sources` may be a string or a list. If it is missing or empty the reflex fails
safe — nothing can be grounded, so it returns `grounded: false` with a low
score (mirrors the fail-safe bias of `gonogo`).

## Output

```json
{
  "grounded": true,
  "groundedness_score": 0.0,
  "unsupported_claims": ["<short quote or paraphrase>", "..."]
}
```

## How it runs

Grounded is a **reflex Instinct**: invoked with a typed input via
`InstinctService.invoke_instinct(db, "grounded", input)` (or the
`consult_instinct` MCP tool). One constrained LLM call — no conversation, no
tools, no memory. The cheapest model tier is resolved at invoke time; the output
is validated against the `grounded` contract in
`modules/services/instinct_contracts.py`.

Because it needs a `sources` field on the target, `grounded` is not in the
default `output-quality` gutcheck profile (which is fed generic content). Run it
via the `grounding` profile or by explicit selection when you have sources to
check against.

See [docs/architecture/INSTINCTS.md](../../../../docs/architecture/INSTINCTS.md).
