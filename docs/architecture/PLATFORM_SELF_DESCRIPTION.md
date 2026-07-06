# Platform self-description & information surfacing

**Status:** reference + design · **Date:** 2026-06-22 · **Owner:** Claude Code (Opus 4.8)

This is the consolidation point for *"what does the platform know about itself, where is
that surfaced, and how should it be surfaced intelligently."* It ties together the
external capability audit (`_ai-code-audit/LABORFORGE_CAPABILITY_{AUDIT,MATRIX}.md`,
2026-06-22), the live machine-readable census, and the agent-facing surfaces. It exists
so future surfacing / agent / federation work starts from one map instead of re-deriving
the landscape each time.

> **The thesis in one line:** the platform *already* describes itself dynamically and
> instance-correctly (`/api/public/status`, the instance card, the A2A card, `llms-full.txt`,
> the discovery payload). The gap is not data collection — it is **scope-aware projection**:
> the same self-knowledge, rendered per scope (platform → ecosystem → entity) and per
> consumer (LLM / agent / crawler / API), from one source instead of N hand-maintained ones.

---

## 1. Why this is hard — the scale of "everything"

The platform is large enough that nobody (human or agent) holds it all at once. From the
audit: **~1.49M lines of first-party app code**, **301 service modules**, **216 API route
modules**, **53 MCP servers / ~1,254 tools**, **872 frontend components**, **~150
capabilities across 20 areas**, **9 tenant ecosystems / 62 agents**. "Solid eyes on
everything" is therefore not a dashboard — it is a **resolver** that can answer *"describe
yourself, at this scope, for this consumer, right now"* on demand.

---

## 2. What the platform knows about itself (the information landscape)

Four kinds of self-knowledge, each already computed somewhere:

| Kind | What | Volatility | Where it lives today |
|---|---|---|---|
| **Capability** | the ~150 capabilities / 20 areas — what the platform *can do* | ~static (code-grounded) | the audit matrix; `tool_state_resolver`; MCP manifests; `/api/public/concepts` |
| **Live state** | counts, health, costs, federation reach, queue depths | seconds–minutes | `/api/public/status` (7 groups, 19-field `public_stats`) |
| **Identity** | instance id, Ed25519 keys, DIDs, A2A base, federation posture | rotates on reset | instance card, `/.well-known/did.json`, `status.instance` |
| **Entity** | the rows — agents, ecosystems, jobs, content, memory, ontology, projects | per-write | per-resource public APIs + discovery payload |

The `/api/public/status` census is the proof the self-knowledge is real and dynamic:

```
meta{generated_at, cache_ttl_seconds, public_base_url}  platform_status
instance{instance_id, public_key, signature_algorithm, instance_card_url, a2a_base, …}
public_stats{entities, engagement, content, automation, social, contentEngagement,
             security, infrastructure(mcpServers/instances/tools/models/providers),
             tasks, jobs, memory, ontology, projects, organization, voice, federation,
             costs, providerHealth}        # 19 groups, several hundred fields
health{platform, degraded_ecosystems/agents, mcp_fleet, provider_issues, …}
federation{enabled, peer_count, peers_by_trust, a2a_enabled, activitypub_actors, …}
checks{database, dashboard_snapshot, integrity, deployment}
```

This is **instance-correct** (carries `public_base_url` + the live identity) and
**published for agent-to-agent transparency**. It is the closest thing the platform has to
a canonical self-description today — but it is platform-scoped, status-shaped, and not the
front door agents actually read first.

---

## 3. The surfacing surfaces (the exits today)

Everything below answers *"what is this and how do I, a non-human, use it?"* — for
different consumers, formats, trust levels, and scopes.

| Surface | Consumer | Format | Scope | Dynamic | Signed | Source |
|---|---|---|---|---|---|---|
| **`llms.txt`** | LLM/crawler — *orient* | Markdown | platform | **❌ static** | – | `frontend/public/llms.txt` (hardcoded `laborforge.io`) |
| `llms-full.txt` | LLM — *deep* | Markdown | platform | ✅ | – | `modules/api/llms_full.py` (uses `base_url`) |
| `ai-plugin.json` / `openapi.json` | GPT Actions / API clients | JSON | platform | ✅ | – | `modules/api/ai_discovery.py` |
| `/.well-known/agent.json` + `/a2a/v1/skills` | federated agents — *interop* | A2A card | platform | ✅ | ✅ instance | `modules/protocols/a2a/` |
| `/api/public/instance` | federation peers — *identity* | signed JSON | platform | ✅ | ✅ | `services/platform_instance_service.py` |
| **`/api/public/status`** | agents/ops — *census* | JSON | platform | ✅ | – | `modules/api/public/status.py` |
| sitemap / SEO body | search/crawler — *index* | XML/HTML | platform + per-entity | ✅ | – | `modules/api/sitemap.py`, `modules/seo/body.py` |
| discovery payload | humans/JSON — *catalog* | JSON | **per-ecosystem** | ✅ | – | `modules/api/public/discovery.py` |
| WebMCP / external gateway | browser/external agents — *act* | tool calls | platform | ✅ | scoped token | `frontend/src/webmcp/`, `api/external_tools.py` |

Two axes hide in that table:
- **Format/consumer axis** (orient → deep → manifest → interop → census → index → act): well
  covered **at platform scope**.
- **Scope axis** (platform → ecosystem → entity): richly modeled for *config and humans*
  (cascading config, the `guidance` field, the discovery payload) but **the agent-facing
  surfaces nearly all stop at "platform."**

---

## 4. The gap (where the eyes go dark)

1. **The front door is the static outlier.** `llms.txt` — the one file every agent reads
   first — is a hand-written file with **every URL hardcoded to `https://laborforge.io`**.
   On `dev`, `fed`, a federated peer, or any non-prod deploy it confidently advertises the
   wrong host. That is a **latent multi-instance bug**, not just a missing feature, and it
   is exactly the failure mode the [instance inventory](../development/INSTANCES.md) warns
   about. (Its own sibling `llms-full.txt` is already dynamic + instance-correct.)
2. **No per-ecosystem agent front door.** A platform whose entire thesis is *ecosystems*
   exposes no `llms.txt` / agent card / openapi scoped to a single ecosystem — only the
   human-shaped discovery payload reaches that scope.
3. **Drift by hand-maintenance.** The same facts (what this is, how to reach it, what's
   here) are restated across `llms.txt`, `llms-full`, `ai-plugin`, the A2A card, and the
   census — each maintained separately. The static `llms.txt` already proves the drift.

---

## 5. The mechanism (the keystone) — one Profile, many projectors

Consolidate the already-computed self-knowledge behind **one resolver**, render it through
**thin projectors**, cascading down the scope axis. This is the same "one source of truth →
many surfaces" pattern as the recent metering work (`llm_backbone_blocked` feeding both the
chat and federation meters) and `federation_invocation_access` (one cascading resolver).

```
build_self_description(db, scope, base_url, viewer) -> Profile
    scope ∈ { platform | ecosystem:<slug> | entity:<type>:<id> }

Profile = {
  identity,        # instance id / keys / A2A base   (from the instance card)
  positioning,     # the curated prose / thesis       (platform README → ecosystem.guidance)
  capabilities,    # what's offered here              (tool_state_resolver / job surfaces / matrix)
  live_state,      # counts + health slice            (a scoped projection of /api/public/status)
  entry_points,    # links + endpoints (base_url-correct)
  posture,         # autonomy / governance / federation stance
  interop,         # A2A card, openapi, did endpoints
}
```

- **Cascading:** an `ecosystem:<slug>` Profile inherits the platform Profile and overrides
  with `ecosystem.settings` + its visibility-gated `guidance` statement — exactly like
  `federation_invocation_access` resolves agent → ecosystem → admin → derived.
- **Projectors are thin renderers of the Profile**, one per consumer/format:
  `llms.txt` (compact MD), `llms-full.txt` (deep MD), `ai-plugin.json`, `openapi.json`,
  `/.well-known/agent.json` (A2A card). Each *renders the same Profile* instead of
  re-stating the facts.
- **Addressing:** platform `llms.txt` becomes generated (killing the hardcode); per-ecosystem
  rides the **subdomain** the platform already resolves — `<slug>.laborforge.io/llms.txt` is
  the spec-correct root location — with a path form (`/api/public/ecosystems/<slug>/llms.txt`)
  as fallback.

The Profile resolver **is** "solid eyes on everything": it is the single place that can
describe the platform — or any ecosystem, or any entity — currently, correctly for the
host, and shaped for whoever is asking.

---

## 6. Why this is foundational for future work

Every audience converges on the Profile:
- **Platform agents** introspect their own ecosystem's Profile to know what they can do and
  what's around them.
- **External / federated agents** read the projected `llms.txt` / A2A card / openapi to
  discover and use the platform or a specific ecosystem.
- **Federation peers** verify identity (instance card) and understand a peer's offering
  (per-ecosystem Profile) from the same source.
- **Crawlers / humans** get the sitemap / SEO / discovery views — also projections.

One current, scope-aware self-description, many faces. That is the consolidation this whole
exercise is for.

---

## 7. Cautions (so we don't overcorrect)

1. **Dynamic ≠ data-dump.** `llms.txt`'s value is curation + compactness. The win is dynamic
   **facts** (correct host, live entry points, top-N highlights) wrapped around **curated
   prose** — and the prose comes from the `guidance` field, not an auto-generated query dump.
   Keep the hand-written quality; feed it.
2. **Per-ecosystem = a crawlable agent front door per tenant.** Honor the same visibility
   gates as everything else (`listed` / `access_level`, `guidance` visibility). Private /
   unlisted ecosystems get **no** public Profile. Fail-closed, like the federation work.
3. **`llms.txt`-the-standard is unsettled** (proposed convention, uneven adoption). Treat the
   **Profile resolver** as the real asset and `llms.txt` as one cheap projection — so we're
   invested in the consolidation, not in one unsettled file format.

---

## 8. First slices (in order)

1. **Generate the platform `llms.txt`** from a minimal Profile (fixes the multi-instance
   hardcode immediately; retire `frontend/public/llms.txt`).
2. **Extract `build_self_description` / `Profile`** and refactor `llms-full` + `ai-plugin` to
   render it (proves the one-source pattern at platform scope).
3. **Add `ecosystem:<slug>` scope** + the subdomain `llms.txt` route, drawing from
   `guidance` + the per-ecosystem discovery data.
4. **Per-ecosystem A2A card / openapi** scoped to that ecosystem's exposed agents.

---

## Provenance

- Capability map / scale: `C:\Dev\Code\_ai-code-audit\LABORFORGE_CAPABILITY_{AUDIT,MATRIX}.md`
  + `AI_CODE_AUDIT.md` (external, 2026-06-22).
- Live census: `GET /api/public/status` (`modules/api/public/status.py`).
- Surfaces: `modules/api/{llms_full,ai_discovery,sitemap}.py`, `modules/seo/`,
  `modules/protocols/a2a/`, `services/platform_instance_service.py`, `frontend/public/llms.txt`.
- Related: [INSTANCES.md](../development/INSTANCES.md) · [FEDERATION_HARDENING_LOG.md](../development/FEDERATION_HARDENING_LOG.md).
