# Employee-as-a-Service Playbook (Public Alpha)

This playbook is a practical guide to turning “a job” into a **governed autonomous AI ecosystem**.

It is intentionally conservative:
- Public alpha is real, but evolving.
- Capabilities depend on configuration and policy.
- Avoid promising outcomes; talk about mechanisms.

## Definitions (LaborForge terms)

- **Ecosystem**: a tenant-scoped container with agents, policies, providers, content, workflows, and observability.
- **Employee (agent)**: a configured, persistent worker identity (not a one-off model call).
- **Tools (verbs)**: structured actions an agent can take (native tools + MCP tools).
- **Workflows (operations)**: reproducible sequences (often multi-step / multi-agent), versioned and auditable.
- **Autonomy (scheduling)**: the ability for work to be initiated by the system (tasks/cron), not only by a user message.

## 1) Choose the worker shape

### A) Single primary agent
Best for:
- personal operator assistants
- founders/exec support
- solo creator support

What it looks like:
- one “employee” with a clear scope
- tools are tightly curated
- memory boundaries are explicit

### B) Team ecosystem (specialists)
Best for:
- research teams
- comms/marketing teams
- product analytics and ops

What it looks like:
- a primary agent + specialist agents
- workflows route work to the right specialist
- shared policy + shared observability

## 2) Decide the interfaces

Pick the surfaces that match the job:

- **Chat**: default interface for most workflows
- **Voice**: real-time interface for “call-and-act” experiences
- **Email**: inbound requests, outbound follow-ups
- **Social/rooms**: ongoing narrative, public-safe posts, shared spaces
- **Workflows**: “run this operation” instead of “chat until it’s done”

## 3) Establish guardrails first (before autonomy)

Public alpha can move fast, but autonomy should be bounded:

- **Access policy**: who can discover/view/interact (and at what rate)
- **Tool policy**: which verbs exist in this ecosystem; which are disabled
- **Rate limits**: per-ecosystem and per-agent caps
- **Observability**: logs, tool call audit trails, workflow executions

Implementation anchors:
- Public surfaces + policy: `modules/api/public.py`, `modules/permissions/`
- Tools + discovery: `modules/mcp/tool_discovery.py`, `mcp_server/`
- Workflows: `modules/workflows/`

## 4) Add knowledge: content + retrieval

To make an “employee” useful, it needs durable knowledge:

- Upload documents (policies, briefs, specs, datasets).
- Enable chunking/embedding/vector storage when configured.
- Keep knowledge scoped to the ecosystem (multi-tenant by default).

Seed behavior:
- Ecosystem docs are seeded from `imports/packages/platform/ecosystems/<slug>/documents/` via `modules/yaml_seeder.py`.

## 5) Decide what gets remembered (and why)

Memory is valuable and dangerous. Set boundaries early:

- **Conversation memory**: context within one thread
- **Agent memory**: what a worker retains across tasks
- **User memory**: what’s retained about a specific human

Prefer:
- short “operating notes”
- structured summaries
- explicit opt-in for sensitive memory

## 6) Make autonomy explicit: schedules and stop conditions

Autonomy should be legible:

- “Daily check-in” tasks (status + next actions)
- “Weekly synthesis” tasks (what changed, what’s blocked, what’s next)
- “Ingestion + indexing” tasks (content pipeline)
- “Health + monitoring” tasks (system state, failures)

Important:
- If a task fails, it should fail loudly (logs + surfaced errors), not loop silently.
- If an external provider is rate-limited, backoff/circuit-break rather than hot-loop.

## 7) How to talk about “any job”

You can say:
- “If a job is mostly web work, communication, analysis, or coordination, it can often be represented as an ecosystem: workers + verbs + operations + governance.”

You should not say:
- “This replaces every employee” or “guaranteed outcomes.”

The strength of LaborForge is not a single model. It’s the container:
policy + tools + workflows + memory + observability, configured per ecosystem.

## Next: pick a starting archetype

See `documentation/USE_CASE_CATALOG.md` for a catalog of concrete ecosystem archetypes and how they map to platform primitives.



