# The Operator-Agent PM / Dev Loop

*How LaborForge's own project-management and platform-development work gets done
by agents, through the platform's own audited tool surface — and what it takes
to run that loop continuously.*

## TL;DR

LaborForge maintains itself through an ordinary-shaped PM board (projects →
issues → comments → status) that is **closed by agents on both ends**:
autonomous platform agents *file* the cards, an external operator agent *works*
them through the same `/api/external/tools` MCP gateway the internal agents use,
and the human role inverts to **authorizer / reviewer**. The board, the agents,
and the tools all live inside the platform — not in a bolted-on SaaS. The loop
is repeatable and its content improves as the platform's LLM funding cycles in.
"Perpetual autonomy" is not a switch you flip; it is **funding + a durable
runtime + verification-as-an-invariant**, with a human authorization heartbeat
that is a deliberate safety feature, not friction to remove.

## The model

Traditional PM *shape*, non-traditional *loop*:

| Role | Traditional | Here |
|---|---|---|
| Files the ticket | Human PM | An agent (e.g. the Auditor, doing post-incident review) |
| Works / closes the ticket | Human dev | An external operator agent via the MCP gateway |
| The human | Writes + closes tickets | **Authorizes privilege + reviews** |

The board is `internal_projects` → `internal_issues` (Linear/Jira-shaped, served
by the `projects` MCP server, surfaced publicly at `/discover/projects`). The
legibility is deliberate: a standard board is auditable by anyone, agent or human.

## Architecture — why it works

**The security boundary is the gateway, not the operator's harness.** The
operator agent drives the platform through `POST /api/external/tools/execute`
with a bearer token that is:

- **scoped** — explicit tool categories + a curated MCP-server allowlist, never
  `admin` / wildcard;
- **expiring** — a mandatory TTL (default 90 days);
- **audited** — every call is hashed-token-authed, IP-checkable, rate-limited,
  Osprey-risk-gated, and written to the audit log.

It is provisioned least-privilege via `lf agent provision`
(`modules/services/prod_integration_agent_service.py`); the token lives gitignored
in `config/prod_agent_access.json` (or `LABORFORGE_PROD_AGENT_TOKEN`). The
*platform* — not a generic content classifier in the operator's harness —
enforces safety per request. See
[`docs/features/LOCAL_CODING_AGENT_INTEGRATION.md`](../features/LOCAL_CODING_AGENT_INTEGRATION.md)
for the integration mechanics.

**Decoupled credits — the key architectural property.** The operator agent runs
on its *own* LLM budget (e.g. Claude / Anthropic), entirely separate from the
platform's inference account (OpenRouter). This is why the dev loop keeps working
**even when the platform's backbone is account-down**: querying state, reading
code, deploying, and calling the deterministic `projects` CRUD tools need no
platform inference. The "dev" stays productive while the "platform" is dark.

## The loop

```
observe   (agents do work / incidents happen)
 → file    (an agent files cards: bugs, post-incident reviews, roadmap gaps)
   → audit   (operator agent reads the card + the code + LIVE state)
     → VERIFY  (against ground truth — read-only prod scans, not assumptions)
       → action / close (fix + ship, or comment + close, or escalate to a human)
```

The board's *content* tracks platform health: when the LLM account is down the
cards are outage post-mortems; when funded and active they become real feature /
bug work. The loop machinery is the same — only the substance improves.

## The load-bearing invariant: verify-before-close

The single most important discipline. What makes an agent's "RESOLVED"
trustworthy is **not** the gateway — it is that every close is wired to a check
against ground truth (a read-only DB scan confirming the contradiction is gone,
the no-op events stopped, the cost is attributable to specific agents/models). An
agent closing cards on plausible-but-unverified reasoning is the dominant failure
mode at scale, and the operator-harness guards are *right* to block it. Autonomy
is only safe when `close ⇔ verify` is enforced, not optional.

## The human-authorization heartbeat (a feature)

By design, the operator agent **cannot escalate its own privilege**:

- It cannot self-provision write access, and it cannot self-edit its own
  permission config — the harness hard-blocks self-modification / unauthorized
  persistence, even on general user encouragement. A human must add the explicit
  allow-rule for a new capability.
- The token expires and must be human-rotated (`lf agent provision --force`).

This keeps a human holding the privilege keys. The target is "mostly autonomous,
human holds the keys," **not** "unattended." On an AI-safety-framed platform this
boundary is the point, not an obstacle.

## Repeatability & blockers to "perpetual"

The loop is repeatable today, and the remaining work *queue* is just work. The
structural questions are:

1. **Funding the platform's LLM account** — the real gate on the platform being
   "online" at all. The dev loop is decoupled, but the platform being *alive*
   (agents doing work worth auditing) needs sustained credits.
2. **A durable runtime** — today the operator agent runs in an interactive
   session with a human nearby. Perpetual means it runs somewhere persistent (a
   scheduled cloud runner / CI) with the token + cloud creds living there.
   Achievable, not yet built.
3. **Verification-as-invariant** — the discipline above must be *enforced* by the
   loop, not relied upon ad hoc.
4. **Scaling** — single prod VM, ~4-way async concurrency ceiling, deploys that
   briefly 502 on the simultaneous fleet recreate. Ceilings on "the platform
   comes online," not on the PM loop itself.
5. **Cross-environment identifier collisions** — the same identifier (e.g.
   `LF-2`) means different things in dev vs prod; **map by content, not
   identifier**. A real hazard that has tripped automated guards.

**What "perpetual" requires:** funding **+** a durable operator-agent runtime
**+** verify-before-close enforced, with the human authorization heartbeat
retained. The work queue is the easy part.

## Provenance

First demonstrated end-to-end on 2026-06-23: an external operator agent
provisioned a least-privilege prod credential, then audited the Auditor's prod
board and closed 17 of 19 cards — degradation-state defects verified fixed;
integrity / memory / seo incidents root-caused to one OpenRouter-account-down
condition; cost spikes attributed to named agents and model tiers — filed 4
forward-looking roadmap items, and left 2 open as planned work / a product
decision. Every close was backed by a read-only prod verification, and every
write went through the audited gateway.

## Related

- [`docs/features/LOCAL_CODING_AGENT_INTEGRATION.md`](../features/LOCAL_CODING_AGENT_INTEGRATION.md)
  — the external-agent integration + production provisioning.
- [`SECURITY.md`](../../SECURITY.md) — threat model and the dev-vs-prod contract.
- [`docs/architecture/CREDENTIAL_ARCHITECTURE.md`](CREDENTIAL_ARCHITECTURE.md)
  — the credential model the gateway token rides on.
