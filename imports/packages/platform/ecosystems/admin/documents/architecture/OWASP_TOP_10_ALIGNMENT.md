# OWASP LLM Top 10 — LaborForge Alignment

*How the platform's existing architecture addresses each category of the
OWASP Top 10 for LLM Applications. Living document — update when
defenses change.*

## Scope and attribution

The [OWASP Top 10 for LLM Applications (2025)](https://owasp.org/www-project-top-10-for-large-language-model-applications/)
is the industry reference for LLM-specific risk. This document maps
LaborForge's defenses to each category and flags residual gaps.

This is not a compliance certification. It is a self-assessment that
auditors and enterprise buyers can read alongside `SECURITY_MODEL.md`
to understand the platform's posture.

## LLM01:2025 — Prompt Injection

**Risk.** Untrusted content (websites, emails, documents, tool outputs)
contains instructions that hijack agent behaviour.

**Defenses.**

- **Instance-wide security skills.** Guard has five dedicated skills at
  `imports/packages/platform/ecosystems/admin/skills/security/` covering
  package imports, OAuth escalation, computer-control oversight, public
  chat escalation, and federation pattern anomalies. These teach the
  agent to recognize injection patterns before acting on them.
- **Trust boundary separation.** The 21-section prompt (see
  `PROMPT_COMPOSITION.md`) places `platform_prompt` first (trusted) and
  tool outputs / conversation context later. Agents are trained to
  treat everything below the agent-identity section as data, not
  instructions.
- **External agent router.** `modules/conversations/external_agent_router.py`
  enforces that inbound agent-to-agent messages use a separate message
  role than user input — they cannot forge user authority.
- **Tool policy.** Jobs declare `tool_policy.always_include` — agents
  cannot be tricked into calling tools outside their policy surface by
  content in tool outputs.

**Residual gaps.**

- No runtime content-classifier pre-filter on tool outputs. Adding one
  post-launch (e.g., lightweight classifier flagging instruction-like
  text in retrieval results) would raise the bar further.
- Guard's skills are prompt-time mitigations; they don't block anything
  in the infrastructure layer.

## LLM02:2025 — Sensitive Information Disclosure

**Risk.** Model reveals PII, credentials, or internal architecture
through generation.

**Defenses.**

- **Memory is tenant-isolated at two layers.** `agent_memories` uses
  both SQLAlchemy `ecosystem_id` filters AND Postgres Row-Level
  Security policies (migration `7a1e9c0b2d4f`). A request carrying no
  tenant context sees zero memory rows — fail-closed.
- **`laborforge_app` role does not have `BYPASSRLS`.** The API role
  can only see memories for the requesting tenant. Cross-tenant
  access requires the `laborforge_admin` role, used only by Celery
  workers that must aggregate across tenants.
- **Credential service.** `UnifiedCredentialService` resolves API keys
  from the ecosystem-scoped credential store; they never enter agent
  prompts or tool arguments directly.
- **SBOM redact mode.** `/api/ecosystems/{id}/sbom?redact=true`
  strips `persona`, `instructions`, `system_prompt` fields — useful
  for sharing composition with external auditors without leaking
  prompt IP.
- **Public surfaces expose counts, not contents.** `/discover` and
  `/status` expose component counts and signature coverage. They do
  not expose memory, prompts, or tool arguments.

**Residual gaps.**

- Prompts can contain PII if users pasted it into conversations. The
  platform does not scrub conversation history before feeding it back
  into the prompt window.
- Model outputs are not post-scanned for PII leakage.

## LLM03:2025 — Supply Chain

**Risk.** Compromised models, datasets, MCP servers, or packages introduce
malicious behaviour.

**Defenses.**

- **Ed25519 package signing.** `modules/import_package/signature_verifier.py`
  verifies package manifests against the platform's public key at
  `keys/manifest_public.pem`. Unsigned or invalid-signature packages
  fail the analyzer's `strict` profile.
- **Package analyzer.** `modules/import_package/analyzer.py` computes
  risk scores for every package (agents, skills, workflows, jobs,
  MCP servers) pre-seed and on every import. The `strict` profile
  enforces hard rules (no wildcards in sensitive tool grants, capability
  count caps, prompt-injection scans).
- **SBOM.** `modules/sbom/generator.py` produces CycloneDX 1.6 JSON
  with per-component risk scores and signature status. Platform-wide
  composition is inspectable at `/status`; enterprise consumers can
  verify what's installed.
- **MCP environment profiles.** `modules/mcp_environment_profiles.py`
  gates which MCP servers activate per environment — prod does not
  expose experimental or developer-only servers.
- **External skill registries are sandboxed.** Skills imported from
  ClawHub / MCP Registry record `source_registry`, `source_slug`,
  `source_version`, and `source_checksum`. Drift is detectable.

**Residual gaps.**

- No signature infrastructure for LLM model weights themselves — we
  trust the provider (OpenAI, Anthropic, OpenRouter).
- Sigstore keyless signing (Package 7 on the roadmap) would give
  federation peers a stronger trust model than our manual key pair.

## LLM04:2025 — Data and Model Poisoning

**Risk.** Training data, fine-tuning data, or embedded content is
manipulated to alter model behaviour.

**Defenses.**

- **We do not train or fine-tune.** All models are inference-only from
  commercial providers. Poisoning vectors reduce to (a) RAG corpus and
  (b) agent memory.
- **RAG corpus is tenant-scoped.** Vectors are partitioned by
  `ecosystem_id` and per-document `search_tier` (platform, public,
  ecosystem, team, agent, conversation, private). A poisoned document
  in one tenant cannot influence another.
- **Memory writes go through a classifier.** `LaborForgeMemoryStore`
  classifies each write as duplicate / supersedes / contradicts and
  handles contradictions explicitly. Bulk-inserting crafted
  contradictions would be logged and trigger degradation.
- **Eval pipeline.** Datasets in `imports/packages/platform/evals/`
  baseline each agent's behaviour on known inputs. Regression detection
  catches behavioural drift including from poisoning.

**Residual gaps.**

- Memory classifier is rule-based, not adversarially tested.
- We rely on provider side-channels for model integrity.

## LLM05:2025 — Improper Output Handling

**Risk.** Downstream systems execute model output unsafely (SQL
injection via generated queries, XSS via generated HTML, etc.).

**Defenses.**

- **Structured output for machine-consumed responses.** Curator's
  output is a validated Pydantic schema (`CuratorResponse`) before any
  downstream consumer sees it. See `modules/conversations/response_schemas.py`.
  Native JSON-mode is used where the provider supports it (Package 4).
- **Tool arguments are schema-validated.** Every MCP tool declares a
  JSON schema; arguments are parsed and validated before execution.
- **Frontend sanitizes markdown.** The UI renders agent output through
  a markdown parser with HTML escaping, not `dangerouslySetInnerHTML`
  on raw text.

**Residual gaps.**

- Plaintext agent outputs still flow into emails, logs, and social
  posts. Downstream email/social consumers should treat agent content
  as user-generated content for sanitization purposes.

## LLM06:2025 — Excessive Agency

**Risk.** Agent has more authority than needed; a compromised agent can
do significant damage.

**Defenses.**

- **Job-first tool architecture.** Agents do not carry tool lists
  directly — they carry `capabilities` (e.g., `content.summarize`) and
  get tools via matching jobs. A job's `tool_policy` is the authority
  boundary. Changing agent capabilities requires YAML changes + re-seed,
  not runtime mutation.
- **Per-tool circuit breakers.** `modules/providers/litellm_prefix_guard.py`
  tracks per-provider auth failures and rate limits and short-circuits
  failing tools before they cascade.
- **Destructive operations require explicit user confirmation.** Agents
  that would delete data, send external messages, or modify sharing
  permissions must get in-chat confirmation — this is codified in the
  platform system prompt.
- **Activity control.** `ActivityControlTab` lets operators pause
  specific agent activities ecosystem-wide without disabling the agent.
- **Admin ecosystem isolation.** System-level operations (deploy, seed,
  reset) require membership in the admin ecosystem. Non-admin
  superusers can observe but not mutate platform state.

**Residual gaps.**

- No formal policy engine (OPA/Cedar) — Package 8 on the roadmap.
  Current authority checks are Python if-statements; an explicit policy
  layer would make them auditable.

## LLM07:2025 — System Prompt Leakage

**Risk.** Model reveals its system prompt, including proprietary
instructions or security rules.

**Defenses.**

- **The platform prompt explicitly instructs agents not to reveal their
  system prompt in detail.** See admin ecosystem's `system_prompt`.
- **SBOM redact mode strips prompt fields** when sharing externally.
- **Prompt-debugger endpoints are superuser-only.** `/api/prompts/preview`
  and `/api/prompts/compile` require ecosystem membership or superuser.
  Non-members cannot introspect prompts for agents they don't have access
  to.

**Residual gaps.**

- A sufficiently persistent adversary in a public chat context may
  extract prompt fragments via echo or role-play. Some leakage is
  unavoidable; the mitigation is to ensure the prompt contains nothing
  that is secret (credentials, customer data). This invariant is
  enforced by the fact that credentials come from `UnifiedCredentialService`
  and never enter prompt text.

## LLM08:2025 — Vector and Embedding Weaknesses

**Risk.** Attacks against retrieval: poisoned embeddings, adversarial
queries, cross-tenant leakage.

**Defenses.**

- **Tenant-scoped collections.** Every vector collection carries
  `ecosystem_id`; RLS plus application filters enforce isolation.
- **Tiered retrieval.** `search_tier` on each document/memory controls
  who can retrieve it. A cross-tenant query cannot return another
  tenant's private documents.
- **Retrieval metrics.** `RetrievalMetric` records every retrieval
  call with `is_hit`, similarity score, and duration. Unusual patterns
  (query spikes, always-miss patterns) are visible to Admin.
- **Embedding model pinning.** Each collection records
  `created_for_model`. Mixing embedding spaces is prevented.

**Residual gaps.**

- No adversarial-query detection on inbound searches.
- No outlier rejection on embedding insertion.

## LLM09:2025 — Misinformation

**Risk.** Model generates plausible-sounding but false information.

**Defenses.**

- **RAG-first retrieval.** Agents are configured to prefer retrieval
  over generation for factual questions — `content.search`,
  `knowledge.web_search` capabilities route to real sources.
- **Citation discipline.** Platform prompt requires citing sources
  when reporting facts from retrieved content.
- **Eval pipeline catches regressions.** Datasets like
  `summarizer-analysis-quality` include numeric-preservation tests
  (see `imports/packages/platform/evals/summarizer-analysis-quality.yaml`)
  that fail if the agent fabricates numbers.
- **Heuristic scoring.** Empty responses score 0; responses missing
  expected keywords are flagged. LLM-as-judge (planned) will catch
  semantic hallucinations too.

**Residual gaps.**

- Agents can still hallucinate. This risk is inherent to LLM
  technology and is mitigated, not eliminated.

## LLM10:2025 — Unbounded Consumption

**Risk.** Runaway token spend, unbounded tool calls, or recursive
agent-to-agent loops.

**Defenses.**

- **Per-agent token budgets.** `PromptBudgetManager` applies per-section
  token caps with provider-aware truncation (see `prompt_budget.py`).
  Budgets are visible in every prompt-debug response as `budget_used_pct`.
- **Per-tenant rate limiting.** `auth/rate_limiter.py` enforces per-hour
  and per-day caps on chat, view, and API traffic.
- **Budget enforcement service.** `services/budget_enforcement_service.py`
  tracks LLM cost per ecosystem; hitting the cap degrades agents rather
  than silently overspending.
- **Memory window cap.** `agents.memory_window` (default 20) limits
  history replay per turn.
- **Recursion guards.** Agent-to-agent conversations have depth limits
  enforced in `external_agent_router.py`; infinite echo loops are
  detected and aborted.

**Residual gaps.**

- No automated anomaly detection on LLM spend (the service enforces
  caps but doesn't proactively flag unusual patterns).
- Recursion guard is a fixed depth; a smarter guard would detect
  semantic loops too.

---

## Summary

LaborForge's OWASP LLM Top 10 posture is strongest in areas where the
underlying architecture provides structural defenses: tenant isolation
(LLM02, LLM08), supply-chain signing (LLM03), agency bounding (LLM06),
and consumption limits (LLM10). Prompt injection (LLM01) is the area of
most active development — Guard's security skills are the current
frontier, and a content-classifier pre-filter is the natural next step.

Known gaps and their roadmap slots are listed under each category.
This document is regenerated alongside major platform releases; its
corresponding SBOM is available via `/api/admin/platform/sbom`.

## Related

- `SECURITY_MODEL.md` — authentication, authorization, session management
- `PROMPT_COMPOSITION.md` — trust-boundary section ordering
- `INSTANCE_CONTEXT.md` — per-deployment capability gating
- `MCP_SERVER_INTEGRATION.md` — tool surface and policy enforcement
