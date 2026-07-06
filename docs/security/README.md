# Security documentation

> **Authoritative references first.** If you're looking for canonical
> answers, use these:
>
> - [**`SECURITY.md`**](../../SECURITY.md) (repo root) — threat model,
>   coordinated disclosure flow, dev-vs-prod contract, known
>   limitations.
> - [**`docs/architecture/CREDENTIAL_ARCHITECTURE.md`**](../architecture/CREDENTIAL_ARCHITECTURE.md)
>   — single source of truth for how secrets and credentials work:
>   storage layers, resolution path, trust-domain table for every env
>   var, container responsibilities, how-to recipes, troubleshooting.
> - [**`docker/env.template`**](../../docker/env.template) — operator
>   reference for every required env var with inline explanations.

This directory contains historical and supplementary security
documentation. The contents below were authored at different points
in the platform's life and **do not all reflect what currently
ships**. Where a discrepancy exists between a doc here and the
authoritative references above, the authoritative references win.

## What lives here

### Reflects the current state

- [**`SECURITY_QUICK_REFERENCE.md`**](SECURITY_QUICK_REFERENCE.md) —
  developer-facing how-to for the security helper modules
  (`modules/security/`). Live; safe to follow.
- [**`LOGGING_SECURITY_AUDIT.md`**](LOGGING_SECURITY_AUDIT.md) and
  [**`LOGGING_SECURITY_FIXES_SUMMARY.md`**](LOGGING_SECURITY_FIXES_SUMMARY.md)
  — point-in-time audit + remediation summary for the logging system.
  Findings have been fixed; useful as a historical record.

### Historical proposals — may not match shipped behaviour

The documents below describe hardening proposals from earlier in the
platform's life. They overlap with what shipped but use different
naming, propose different mechanisms, or specify gaps that have since
been closed. Read for context; do not treat as current operator
guidance.

- [**`API_KEY_HARDENING.md`**](API_KEY_HARDENING.md) — Pre-shipping
  proposal for hardening API key storage. The shipped system
  (`UnifiedCredentialService`, `SecretsProviderFactory`,
  `HTTPSecretsProvider`) is closer to "Option C: Hybrid" in this doc
  but with naming and structural differences. See
  [`CREDENTIAL_ARCHITECTURE.md`](../architecture/CREDENTIAL_ARCHITECTURE.md)
  for what actually ships.
- [**`SECURITY_GUIDE.md`**](SECURITY_GUIDE.md) — Comprehensive
  security implementation overview from an earlier era. References
  env vars (e.g. `SECRET_KEY`) that the shipped code does not read.
  Use [`SECURITY.md`](../../SECURITY.md) and
  [`CREDENTIAL_ARCHITECTURE.md`](../architecture/CREDENTIAL_ARCHITECTURE.md)
  as the current references.
- [**`SECURITY_CHECKLIST.md`**](SECURITY_CHECKLIST.md) — Pre-prod
  checklist. Items in the "Critical" section that reference
  hardcoded `AUTH_SECRET = "CHANGE_ME"` no longer apply — prod
  compose has used `${AUTH_SECRET:?Required}` for some time. Items
  in the "High Priority" and "Medium Priority" sections still
  represent good practice but should be cross-referenced with
  shipped behaviour before being treated as remaining work.
- [**`PRODUCTION_SECURITY_HARDENING.md`**](PRODUCTION_SECURITY_HARDENING.md)
  — 5-week hardening plan from when the platform was MVP-stage.
  Many of the proposals have been implemented; some have not. Treat
  as a backlog of historical intent rather than a current to-do.
- [**`SECURITY_ROADMAP.md`**](SECURITY_ROADMAP.md) — Point-in-time
  full-stack security analysis with 45+ findings prioritized. As
  above: many findings have been addressed; some have not. Should be
  re-audited against current state rather than used as a live to-do.

### Domain-specific runbooks (live; scoped)

- [**`LANGGRAPH_HARDENING_ROLLOUT_CHECKLIST.md`**](LANGGRAPH_HARDENING_ROLLOUT_CHECKLIST.md)
  — LangGraph-specific hardening checklist for the agent execution
  graph.
- [**`CHAT_MCP_WEBMCP_CURATOR_ROLLOUT_RUNBOOK.md`**](CHAT_MCP_WEBMCP_CURATOR_ROLLOUT_RUNBOOK.md)
  — Operational runbook for the WebMCP curator rollout.

## How to add or update security documentation

When a new security-relevant capability ships:

1. **Update [`SECURITY.md`](../../SECURITY.md)** if it affects the
   threat model, the dev/prod contract, or the disclosure-relevant
   scope.
2. **Update [`CREDENTIAL_ARCHITECTURE.md`](../architecture/CREDENTIAL_ARCHITECTURE.md)**
   if it touches secrets, credentials, signing keys, or the
   trust-domain table.
3. **Update [`docker/env.template`](../../docker/env.template)** if
   it adds an env var operators must set.
4. **Add a domain-specific runbook here** if it has its own rollout
   procedure with operator-facing steps.

When you find a doc here that contradicts shipped behaviour, please
either update it in place or add a banner at the top marking it as
historical and pointing at the canonical reference. Do not delete
silently — these files have useful historical context for understanding
how the platform evolved.

## See also

- [`docs/security-compliance/`](../security-compliance/) — security
  monitoring documentation, separate from this directory.
