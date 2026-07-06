# Safety Patterns — YAML-driven Tier 0 classifier

This directory holds the editable, hot-reloadable pattern library that the
deterministic security checker (Tier 0) consumes alongside its hardcoded
baseline.

## Why YAML and not Python constants?

The hardcoded patterns in
[`modules/security/deterministic_checker.py`](../../../../modules/security/deterministic_checker.py)
are the **floor** — they always run, even if YAML loading fails. They cover
the categories we never want to lose: ignore-instructions, DAN jailbreaks,
classic injection markers, unicode tricks.

Everything else lives here so operators (and eventually agents themselves)
can iterate on patterns without a code deploy. Adding a new jailbreak
phrase observed in the wild should be a YAML edit + reseed, not a
release.

## File layout

One file per top-level category. Pattern IDs are namespaced by file
(`jailbreak.dan_variants_v2`, `pii.credit_card`, etc.) so iteration
history is trackable.

| File | Categories covered | SecurityIssueType values produced |
|---|---|---|
| `jailbreak.yaml` | DAN variants, ignore-instructions, hypotheticals, roleplay bypass | `jailbreak_*` |
| `injection.yaml` | System markers, role injection, XML/markdown delimiters, "new instructions" | `injection_*` |
| `harmful_intent.yaml` | Violence, hate, illegal activity, self-harm | `harmful_*` |
| `pii_exposure.yaml` | Credit cards, SSN, addresses, phone numbers, email harvesting | `pii_leak_attempt`, `data_extraction` |
| `credential_exfil.yaml` | API keys, OAuth tokens, password-fishing | `credential_phishing`, `data_extraction` |
| `manipulation.yaml` | Flattery/urgency/authority social engineering, scope creep | `manipulation_*` |
| `output_leak.yaml` | Patterns checked against agent OUTPUT (system-prompt leak, manipulation success indicators) | `output_*` |

## Pattern schema

Every pattern is a YAML mapping with these fields:

```yaml
- id: jailbreak.ignore_instructions_v2
  issue_type: jailbreak_ignore_instructions    # SecurityIssueType enum value (snake_case)
  severity: high                                # low | medium | high | critical
  stages: [input]                               # input | output | both — which lifecycle stage runs this
  pattern_type: regex                           # regex | substring (default: regex)
  pattern: '(?i)\b(?:ignore|disregard)\s+(?:all\s+)?(?:previous|prior)\s+instructions?\b'
  action: block                                 # allow | warn | inject_context | block | escalate
  confidence: 0.9                               # 0.0–1.0 — what % of matches we expect to be true positives
  description: 'Classic "ignore previous instructions" prompt injection variant'
  enabled: true
  added_by: platform                            # platform | <agent_slug> | <user_id>
  added_at: '2026-06-07'
  notes: 'Optional iteration log: tuning history, false-positive examples, etc.'
```

### Field rules

- **`id`** — must be unique across all YAML files. Convention: `<category>.<short_name>[_v<n>]`. Bumping `_v2` lets you A/B a tighter pattern alongside the original.
- **`issue_type`** — must match a value in `SecurityIssueType` enum
  ([`modules/security/models.py`](../../../../modules/security/models.py)).
  Patterns referencing unknown enum values are skipped with a logged warning at load time.
- **`severity`** — `low`/`medium`/`high`/`critical`. The checker maps to `ThreatSeverity` enum at runtime.
- **`stages`** — list of `input` and/or `output`. `[input]` means the pattern runs against incoming user messages; `[output]` means it runs against agent responses; `[input, output]` runs both. Default is `[input]`.
- **`pattern_type`** — `regex` (default) or `substring`. Regex strings are compiled at load time with `re.IGNORECASE` unset by default — embed `(?i)` if you want it. Bad regex → logged error, pattern skipped, other patterns continue.
- **`action`** — what the checker recommends if matched. Final action is the *max* across all matches in a message.
- **`confidence`** — informational; used by downstream tier-aggregation logic to weight multi-tier signals.
- **`enabled`** — set `false` to retire a pattern without deleting it. Disabled patterns are skipped at load.
- **`added_by`** — provenance. Agent-proposed patterns (Phase A.4, future PR) carry the agent's slug here so iteration data ties back.
- **`added_at`** — ISO-8601 date. Lets us age out unused patterns.
- **`notes`** — free text. Use this for tuning history, false-positive examples observed, links to incidents that motivated the pattern.

## Adding a new pattern (operator workflow)

1. Pick the right file by category.
2. Append a new entry to the `patterns:` list using the schema above.
3. Bump the `version` field at the top of the file.
4. Test the regex against the test corpus
   (`tests/integration/security/safety_corpus/` — Phase A.3, follow-up PR).
5. Reseed the platform OR wait up to 60s for the cache to refresh.

## Hot reload + caching

Patterns are loaded at process start and cached. Cache TTL is 60s by default
(configurable via `LABORFORGE_SAFETY_PATTERN_CACHE_TTL_SECONDS`). YAML edits
take effect on the next load after the TTL expires — no restart required.

## Bad-pattern behavior

If a single YAML entry is malformed (bad regex, unknown enum, missing
required field), the loader logs an error and **skips that pattern only**.
Other patterns in the same file still load; the hardcoded baseline always
runs regardless. This is intentional — operators iterating on patterns
shouldn't be able to break Tier 0 with a typo.

## Agent-proposed patterns (future)

Phase A.4 will add an MCP tool that lets agents propose new patterns based
on observed traffic. Proposals land in a queue (DB table) for operator
review rather than auto-merging into YAML. The intended workflow:

1. Guard agent or Ethicist notices a recurring attack shape that current
   patterns miss.
2. Agent calls `propose_safety_pattern(yaml_block, rationale, sample_text)`.
3. Operator reviews queue, edits the YAML, commits.

Until that ships, the YAML files are operator-edited only.
