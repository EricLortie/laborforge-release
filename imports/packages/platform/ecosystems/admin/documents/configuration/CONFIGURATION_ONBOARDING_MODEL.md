# Configuration & Onboarding Model

> **Status: v1 / working draft — the doc we work through to lock install/config for the OSS launch.**
> Companion to [Deployment Profile Matrix](DEPLOYMENT_PROFILE_MATRIX.md). Grounded in a
> code audit (2026-06-27) of: entity-creation paths, the provider/credential model, and the
> three configuration surfaces. Where it says "**GAP**", that's an item to decide/build before
> we lock deployment profiles — see §7.

---

## 0. Thesis

Installing LaborForge is **onboarding an organisation, not configuring an app** — "employees
as a service". The philosophy already lives in the docs; what's missing is the **workflow
sequencing**: the ordered set of decisions an operator (human or agent) walks, and the proof
that all three entry surfaces express the *same* decisions.

Three claims this doc commits to:

1. **Configuration is an ordered set of *orthogonal* decisions** (a DAG with dependencies),
   not a flat menu. "Profile" (`research_node`, `local_ollama`, …) is a **preset vector over
   those decisions**, not a primitive.
2. **The same spec must be expressible three ways** — a **UI** wizard, **MCP** tools, and a
   **structured import** file. They are projections of one decision model.
3. **Today they are complementary, not equivalent.** No single surface (or file) can express a
   full deployment. Closing that is the core launch work. (§5, §7.)

---

## 1. The decision model (the onboarding DAG)

Each step is largely independent of the others *except* where an arrow notes a dependency. A
profile fixes some steps and leaves others free; the install flow walks them in this order:

```
1. HOST/RUNTIME      laptop · server · GCP-VM · airgapped
        │            → governs dependency bootstrap + which preflights apply
        ▼
2. PROVIDER STRATEGY  per provider-class: local-only · single · multi+fallback
        │            → the cross-cutting axis; 24 classes (§3), not just LLM
        ▼
3. CAPABILITIES       which functional outcomes this deployment needs
        │            (text, embedding, search, tts/stt, image, video, storage, …)
        ▼
4. PROVIDER→KEY BIND  assign a provider to each capability + resolve/enter keys
        │            → PREFLIGHT gate (installspec). DEPENDS on 2+3.
        ▼
5. TOPOLOGY/FEATURES  MCP server set · social · federation · media · external integrations
        │            → today the Go archetypes (SkipSocial, UseLocalModels…). **GAP: not declarative.**
        ▼
6. POPULATION         ecosystems (admin / +public / +tenants) · agents · content · jobs
        │            → seed contract + the "four doors" (§2, §4)
        ▼
7. SCALE/TEMPO        cadence_multiplier · per-turn tool budget · context window
                     → tuned to the host from step 1
```

A **profile = a saved vector over steps 1–7.** The install picker offers named presets; an
operator can start from one and override any step.

---

## 2. The onboarding step sequence (what happens, and via which surface)

| # | Step | Decision / action | UI | MCP | Import | Gap to close |
|---|---|---|:--:|:--:|:--:|---|
| 1 | Host/runtime + deps | pick target; bootstrap Docker/deps | partial | — | `lf launch` flag | `lf bootstrap` (Wails) is the human path; agent path = host assumed ready |
| 2 | Provider strategy | local-only / single / multi per class | — | — | — | **Not a first-class step today — inferred.** Should be explicit (§3) |
| 3 | Capabilities | which outcomes are needed | derived from services | — | `capabilities[]` in DeploymentProfile | interactive capability-selection screen **deferred** |
| 4 | Provider→key + preflight | bind providers, resolve keys | per-provider modal | `set_provider_credentials` | declares *requirement* not key | **Preflight covers 7 of 24 classes** (§3) |
| 5 | Topology/features | MCP set, social, federation, media | — | — | archetype filters only | **GAP #1: Go-hardcoded; not in import/MCP/UI** |
| 6a | Ecosystems | which tenants to seed | edit (post-seed) | `create/upsert_ecosystem` | `ecosystem.yaml` + seed contract | full |
| 6b | Agents | create/configure agents | one-at-a-time | `create/upsert_agent` | `agents/*.yaml` | full (four doors) |
| 6c | Content/documents | upload + RAG ingest | knowledge-vault upload | `publish_content` | `documents/` + `index.json` | UI bulk-import thin; RAG degraded in local |
| 6d | Jobs + scheduled work | assign jobs, schedules | read-only taxonomy | via agent/eco ops | `job.yaml` + categories | **no MCP *write* tool for jobs** |
| 6e | Org roles / users | roles, memberships | partial | — | `users.yaml` | **no import/MCP for org-roles; users seed via direct ORM** |
| 6f | Social rooms / federation | rooms; peer trust | — | `create_social_room` | `social_rooms.yaml`; `seed_peers` | **no federation-config tool; rooms have no import reader** |
| 7 | Scale/tempo | cadence, tool budget, ctx | — | — | `scheduling.cadence_multiplier` (seed contract) | per-profile cadence/tool-budget not first-class |

---

## 3. Provider & credential model

**The provider axis is platform-wide — ~24 pluggable classes, not just LLM.** This is the
"all modules have multiple providers" reality:

text/LLM · embedding · vision · image-gen · TTS · STT · voice/realtime · video · web-search ·
web-extraction · browser · **file-storage** · **database** · **vector-db** · memory · phone/SMS ·
email · communication · SSO/OAuth · music · secrets-mgmt · vault · external-agents.

**Local-capable** (no cloud key needed): text/embedding/vision (ollama), STT (whisper),
realtime (livekit), storage (local FS), DB (postgres/sqlite), vector (chroma/pgvector), memory
(native), email (SMTP), search (SearXNG), browser (Playwright), vault (obsidian), secrets (DB).
**Cloud-only**: image-gen, video-gen, music, phone/SMS, SSO, external coding agents.

**"Local-only vs single vs multi-provider" per class:**
- **Local-only** — `LF_LOCAL_MODELS_ENABLED=1`, no cloud keys; LLM/embedding/vision rewritten to
  ollama; storage/db/vector default local. (Content RAG still degraded — known.)
- **Single** — one keyed provider per class; resolves through it, falls back only to admin.
- **Multi + fallback** — multiple keyed providers; resolver picks first healthy; capability
  fallback chains (e.g. search `brave → jina → searxng`) + the donated-key pool add rotation.

**Selection (highest→lowest):** REQUEST (per-invocation, gated by `model_override_policy`) →
AGENT → ECOSYSTEM-primary → ECOSYSTEM-fallback → ADMIN-primary → ADMIN-fallback →
PROVIDER-default. (`modules/providers/unified_model_resolver.py`; tiers `background/standard/
reasoning` → `background_text_generation/text_generation/reasoning`.)

**Credentials — four layers, secret-free spec:** env var → gitignored `config/api_keys.yaml`
→ DB `ecosystem_api_keys` (encrypted, per-tenant) → cache. Tenants do **not** fall back to
admin keys (isolation); platform ecosystems may. Keys never enter a profile/spec — the spec
declares *capability/provider names*, keys resolve at apply. (`UnifiedCredentialService`.)

**Preflight coverage — GAP #2 RESOLVED (Phase 3).** `installspec` preflight now spans the cloud
provider classes a deployment can opt into: LLM/media (`text, embedding, vision, image, video,
tts, stt, music`), research (`search, web_extraction`), and integrations (`file_storage, email,
phone, communication, calendar, sso, project, memory`). Two model changes made it correct:
- **Multi-credential providers** — a provider may require *several* env vars, all present
  (Twilio `SID`+`TOKEN`, S3 access-key+secret, OAuth client-id+secret), not just one key.
- **Distinct credential identities** — the OAuth `google_oauth`/`microsoft_oauth`/`apple_oauth`
  identities are separate from the LLM `google`/`gemini` keys (a `GOOGLE_API_KEY` does not
  satisfy SSO). Non-standard env names are mapped explicitly (`POSTMARK_SERVER_TOKEN`,
  `FIRECRAWL_API_KEY`, `GITHUB_TOKEN`, `SLACK_BOT_TOKEN`).

Every provider/env name is grounded in `imports/packages/platform/system/*_providers.yaml`.
**Deliberately excluded from key-preflight:** the infra classes that default to a *local*
engine — `database` (postgres/sqlite), `vector` (chroma/pgvector), `memory` (native), `secrets`
(database), `vault` (obsidian), `video_editing` (davinci), and all keyless engines (ollama,
whisper, searxng, smtp, local filesystem). They need a running endpoint, not a key; an all-local
install simply declares no cloud capability. Endpoint health-checks for those are a later phase.

---

## 4. Entity creation — the "four doors"

Platform entities are created/configured through up to four converging doors, all landing on
one `entity_management` service (so a row is identical regardless of door). Write-spine
convergence is ~85% complete.

| Entity | Import | Seed | REST | MCP | Canonical service |
|---|:--:|:--:|:--:|:--:|---|
| Ecosystem | ● | ● | ● | ● | `EcosystemService` |
| Agent | ● | ● | ● | ● | `AgentService` |
| Skill | ● | ● | ● | ● (registry import) | `SkillService` |
| Content/document | ● | ● | ● | ● `publish_content` | `ContentService` |
| MCP instance | — | ● | ● | ● | `MCPInstanceService` |
| Social room | — | ● | ● | ● | `SocialRoomService` |
| Job | ● | ● | ● | **— GAP** | `JobService` |
| Workflow | ● | ● | ● | **— GAP** | `WorkflowService` |
| System-prompt template | — | ● | **— (read-only)** | — | `SystemPromptTemplateService` |
| Org roles | — | ● | ● | **— GAP** | `OrgStructureService` |
| Users | — | ● | ● | — | (seed uses direct ORM — **GAP**) |

**Agent creation** (the operator question): UI agent editor (persona, instructions, model,
capabilities, tools-via-jobs, access policy, onboarding) · MCP `create/upsert_agent` · seed/
import `agents/*.yaml`. Tools come **through jobs**, not direct lists (job-first architecture).
**Content upload**: UI knowledge-vault · REST multipart → `ContentService` · MCP
`publish_content` · seed `documents/<category>/` + `index.json` (with `search_tier`, RAG flags).

---

## 5. Surface equivalence — complementary, not equivalent

The blunt finding: **no surface expresses a full deployment; the structured-import path can't
express the topology layer at all.**

| Config area | UI | MCP | Import |
|---|:--:|:--:|:--:|
| Topology/feature flags (archetypes) | — | — | filter-only — **Go presets are the source of truth** |
| Provider keys/credentials | full | full | requirement-only (by design) |
| Ecosystems / Agents | partial / full | full | full |
| Content | full | export-only | full |
| Jobs / scheduled work | read-only | partial | full |
| Models / capability mapping | full | partial | partial |
| System prompt + platform defaults | **full (UI-only)** | — | — |
| Federation peers | — | — | seed-contract only |
| Scale/tempo (cadence, tool budget) | — | — | seed-contract only |

So a real bring-up today needs **import** (roster/strategy) + **CLI preflight** (keys) + **Go
archetype** (topology) + **UI/MCP** (live tweaks). Four surfaces, one of them code. The goal
state is: one declarative spec; UI/MCP/import are read/write projections of it.

---

## 6. Profiles as presets (reverse-map)

Proof the model covers reality — the existing CLI archetypes re-expressed as decision vectors
(steps 1–7). (Full table in the [Deployment Profile Matrix](DEPLOYMENT_PROFILE_MATRIX.md).)

- `local_ollama` = {host: laptop · strategy: local-only · caps: text+embedding · topology: lean ·
  pop: admin (+self-work jobs) · tempo: cadence×2, 8-tool cap}.
- `research_node` = {host: server · strategy: single-cloud · caps: text+embedding+**search** ·
  topology: browser+RAG on, social/fed off · pop: admin+public}.
- `team_server` = {strategy: single/multi · caps: full · topology: social+fed+scheduled on ·
  pop: admin+public}.
- `airgapped` = {host: airgapped · strategy: **should be** local-only (GAP — doesn't set it) ·
  topology: all network off · pop: admin}.

The vectors hold — which means a declarative spec **can** replace the Go presets. That's the
work.

---

## 7. Architectural gaps to close before locking profiles (the agenda)

Prioritised — these are why "lock the profiles" isn't yet safe:

1. **Topology layer is Go-hardcoded (blocker).** `SkipSocial`, `UseLocalModels`, MCP-set,
   archetype composition live in `reset_options.go`. Until step 5 is a **declarative spec**
   (and UI/MCP can read/write it), profiles can't be data, and "structured import profile"
   can't express a full deployment. → Pull topology into the same spec the install-spec started.
2. ~~**Preflight covers 7 of 24 provider classes.**~~ **RESOLVED (Phase 3).** The
   capability→provider→key model now spans the cloud classes a deployment opts into (LLM/media +
   `search/web_extraction` + `file_storage/email/phone/communication/calendar/sso/project/memory`),
   with multi-credential and distinct-OAuth-identity support, all grounded in `*_providers.yaml`.
   Local-default infra (`database/vector/memory-native/secrets/vault/video_editing`) and keyless
   engines are excluded by design — endpoint health-checks for those are still to come.
3. ~~**Provider strategy isn't a first-class step.**~~ **RESOLVED in the spec (Phase 4).**
   `ProviderStrategy` (`local-only | single | mixed`) is a first-class field on the launch spec
   and shapes the key-preflight via `Requirements.ForStrategy`: local-only drops the capabilities
   a local engine serves (no cloud key; endpoint check later), single constrains every capability
   to one provider (errors if it can't serve one). *Remaining:* wiring it into the interactive
   picker + projecting it from the manifest's `provider_strategy` axis (folds into Phase 6).
4. **Door gaps:** jobs/workflows have no MCP *write* tool; org-roles have no import/MCP; users
   seed via direct ORM. Close for full programmatic onboarding.
5. **System-level config is UI-only** (platform prompt, check-in cadence) — no MCP tool, no
   seed/import field. Needs a declarative home for headless/agent installs.
6. **Federation peering has no config tool** (only post-seed `seed_peers` + manual MCP).
7. **Import is a static snapshot** — re-import doesn't update live rows (by design). Decide the
   "update an existing install from a profile" story (reconcile vs replace) — ties to scoped
   seeding.
8. **Substrate ≠ capability.** A profile can enable `social` with no rooms seeded (today's
   local_ollama). The spec should distinguish "feature on" from "substrate present".

---

## 8. Decisions (resolved 2026-06-27)

These were the open questions; resolved here so building can proceed. Revisit if reality pushes back.

1. **One declarative spec; archetypes become named instances of it.** Not a parallel system —
   the profile *is* data. First instance: `imports/packages/platform/system/deployment_profiles.yaml`
   (the manifest). `config.DeploymentProfile` already carries the secret-free
   `capabilities`/`required_providers` half; topology + provider-strategy + scale are added as
   the same vector. `reset_options.go` will *read* presets, not *be* them.
2. **Curated presets over a free decision space — both.** The picker offers the named profiles
   (the matrix) as the common path; advanced/agent callers compose a free vector over the 7
   steps. Presets are just pinned vectors.
3. **Bare vs active local: split — DONE.** `oss_minimal` stays the $0-idle deterministic floor;
   `local_active` (in `seed_contracts.yaml`, `extends: oss_minimal`) adds self-work jobs
   (`project-manager`, `baseline-memory`, `security-monitor`) + `scheduling.cadence_multiplier: 2.0`.
   `local_ollama` seeds `local_active` via a `SEED_PROFILE` pin in `reset_options.go` (keeping its
   `minimal` strategy for the lean container set / no AI-gen). So a fully-local stack now chugs
   along autonomously instead of idling.
4. **v1 OSS picker scope:** host → provider-strategy → a profile preset → key preflight.
   Everything else inherits the preset until explicitly edited. Keep the first run to four
   decisions.
5. **Provider posture is first-class and unconstrained:** all-local / all-cloud / mixed, any
   provider per class, are all valid vectors — chosen at step 2, validated at step 4. The
   target user is anyone (including an autonomous agent) standing up an org for themselves.

## 9. Implementation roadmap (to reach the locked, tested goal)

| Phase | Deliverable | Closes |
|---|---|---|
| **1** ✅ | **Declarative profile manifest** (`deployment_profiles.yaml`) — archetypes as data vectors. *(merged #1249)* | §7.1 (start) |
| **2** ✅ | **Go loader + equivalence test** — `reset_options.go` builds ResetOptions FROM the manifest (Go bodies kept as fallback + test oracle); test asserts each profile reproduces the legacy archetype. Airgapped local-models fix applied. *(merged #1253; cutover #1258)* | §7.1 |
| **3** ✅ | **Preflight over cloud provider classes** — `installspec` capability→provider→key extended to LLM/media + research + integrations, with multi-credential + distinct-OAuth-identity support, grounded in `*_providers.yaml`. Local/keyless endpoint checks deferred. *(this PR)* | §7.2 |
| **4** ◐ | **Provider-strategy as an explicit step** — `ProviderStrategy` (local-only/single/mixed) on the spec, shaping the preflight via `ForStrategy`. *(spec + preflight: this PR; picker/manifest projection → Phase 6)* | §7.3 |
| **5** | **Door + surface gaps** — MCP write tools for jobs/workflows/org-roles; system-prompt + federation config in the spec; user provisioning via the service. | §7.4–7.6 |
| **6** | **Surface projections** — UI install wizard, MCP config tools, and `lf launch --config` all read/write the one spec (incl. an agent authoring its own install). | §0.2, §5 |
| **7** | **Varied-seeding + onboarding test harness** — seed each profile across provider postures (all-local / all-cloud / mixed), run onboarding exercises, assert health + that agents do real work. This is the launch acceptance gate. | the goal |
| **8** | **Scale validation** — exercise large agent counts on capable hosts; confirm the org engine + scheduling hold. | the goal |

The matrix (preset table) and this model (decision space) are the inputs; Phase 7 is the
acceptance gate — "clearly communicated, understood, and tested through varied seeding and
onboarding."

---

*This doc is the spec we lock profiles against — not the other way around. Update it as gaps
close; [Deployment Profile Matrix](DEPLOYMENT_PROFILE_MATRIX.md) is its preset table and
`deployment_profiles.yaml` is the machine-readable manifest.*
