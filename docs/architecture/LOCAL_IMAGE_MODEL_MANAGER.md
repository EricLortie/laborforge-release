# Local Image Model Manager (ollama-style find / pull / select)

| | |
|---|---|
| **Status** | Proposed — design; Phase 1 (CLI discover/pull) implemented |
| **Created** | 2026-06-27 |
| **Owner** | Eric Lortie |
| **Scope** | An ollama-style loop for **local** image models — *find* (browse installed + installable), *pull* (install by name), *select* (set as the ecosystem's image model) — built on the catalog/discovery/selection spine we already have, and **strictly gated** so the management plane never crosses into the inference path or trips degradation/circuit-breaker/cost alarms. |
| **Related** | [LOCAL_IMAGE_GENERATION.md](LOCAL_IMAGE_GENERATION.md), [GENERATIVE_WORK_HOPPER.md](GENERATIVE_WORK_HOPPER.md), `modules/api/model_catalog.py`, `modules/providers/model_discovery.py`, `modules/tasks/generation_gate.py` |

---

## 1. Goal

Make local image models as easy to find and use as `ollama pull`: an operator
(later: an admin UI) browses the engine's model library, installs one by name,
and points an ecosystem at it — with model details (capability, size class)
served so the choice is informed. Cloud image providers stay selected the same
way they are today (cascading `model_config`); this manager is about the *local*
library experience.

## 2. What already exists (most of the spine)

- **Selection** — cascading `model_config.image_generation = {provider, model}` → `UnifiedModelResolver` → the `ImageBackend` factory. Changing it selects another provider/model. ✅
- **Catalog** — `ProviderModel` (capability flags incl. `supports_image_generation`, family, pricing, `is_available`) + `ProviderModelSnapshot`/`…CapabilityHistory`; the `model_catalog` API is queryable and capability-filtered (already understands `image_generation`/`text_to_image`). ✅
- **Discovery** — `ModelDiscoveryService` discovers per-provider models via `client.list_models()` with Redis cache + stale-refresh (cloud providers today). ✅
- **The engine's library** — LocalAI exposes `/v1/models` (installed) and `/models/available` (a ~1,200-entry gallery: SD 1.5/SDXL/SD 3.5, FLUX, Qwen-Image, …) + `POST /models/apply` to install. This is the ollama-library analog, already in the engine we run. ✅

## 3. The gap

1. **No discovery of the local engine's library** — nothing reads `/models/available` (installable) or `/v1/models` (installed) into a browsable surface.
2. **No pull UX** — the CLI installs only the *configured* model at reset; there's no "browse and install model X".
3. **No size/VRAM metadata** for an informed "fits my box" choice.
4. **Selection not wired to the library** — picking an installable model should install-then-set.

## 4. Architecture

```
  Operator / admin UI / agent(read)            ── management plane ──
        │                                       (OUT-OF-BAND: never the
        ▼                                        inference/cost/degradation path)
  Model Manager
    ├─ discover():  installed = GET /v1/models      → usable now
    │               installable = GET /models/available (image-filtered) → pullable
    ├─ pull(name):  POST /models/apply (+ step/size overrides) → poll job
    └─ select(name): install-if-needed → set model_config.image_generation
        │
        ▼
  Catalog / resolution (inference plane)
    - INSTALLED local models → ProviderModel rows (is_available=True) → RESOLVABLE
    - INSTALLABLE (gallery)  → live/cached list only → NOT persisted, NOT resolvable
```

Key separation: **installable ≠ resolvable.** Gallery models are browsable but
never enter the resolver as selectable until actually installed — so the resolver
can't pick a model that isn't present (which would 500 and trip degradation).

## 5. GATING — the non-negotiable spine

Discovery and pull are a **management plane** and must be isolated from the
inference plane so they "never sound alarms in the wrong circumstances":

1. **Out-of-band from the inference path.** Discovery/pull talk to the engine's
   *management* endpoints directly (plain HTTP). They do **NOT** go through the
   LLM/image provider client, the **circuit breaker**, **cost metering**, or the
   **degradation system**. A gallery query failing must never open a circuit,
   write a `DegradationEvent`, mark a provider degraded, or bake an agent/ecosystem
   inactive.
2. **Local-only / environment-gated.** Active only when the image capability
   resolves to a **local** provider (`openai_compatible`/`localai`) AND the
   engine is reachable. In prod / cloud-image deployments it is inert (the cloud
   backend has no gallery). Derives from `get_current_environment()` /
   `is_local_mode_active()` + a live reachability probe — never a bespoke
   `*_ENABLED` flag.
3. **Soft-fail, never raise.** Engine down/unreachable → friendly message +
   empty/cached result + exit 0. Discovery is best-effort; its failure is not a
   platform fault.
4. **Capability-availability reuse.** Surfaced only where the
   `image_generation` capability is available (the `EffectiveToolState` /
   `capability_engine_available` gate). No engine → no manager surface, no
   attempt, no alarm.
5. **Authz / least privilege.** Pull installs software + weights — an **admin /
   local-operator** action, not a tenant or agent capability. Agents may *read*
   the catalog (to inform a request) but never install. Tenants don't pull
   arbitrary models.
6. **$0, no metering.** Discovery + pull are not inference — they create no cost
   rows and trip no cost/rate guards.
7. **Catalog hygiene.** Only installed models become `ProviderModel` rows
   (`is_available=True`); the ~1,200 gallery entries are a transient
   browse list, never dumped into the catalog (no pollution, no accidental
   resolution).

## 6. Phased roadmap

1. ✅ **CLI discover + pull** (`lf image models list` / `install`) — operator plane, reachability-gated, soft-fail.
2. ✅ **Select** — `lf image models use <name>` sets `model_config.image_generation` (validates installed first) via `EcosystemService`.
3. ✅ **Served discovery API** — `GET /model-catalog/image-models` (superuser) + `LocalImageModelManager` service: read-only, out-of-band, soft, returns installed + installable with size/VRAM class. *(install→`ProviderModel` upsert deferred to when the picker/catalog needs persisted rows.)*
4. ⏳ **Frontend picker** — GameTheme model-manager surface (browse → pull → use).
5. **Multi-provider** — once a second local provider lands (hardening), the
   manager spans engines; selection/failover chooses among installed models
   across providers (the same catalog + single-flight, per-engine keys).

## 7. Size/VRAM metadata

The gallery gives names + descriptions but not reliable VRAM. Phase 3 adds a
small curated `family → size_class` map (sd-1.5 → ~4 GB, sdxl → ~8 GB, flux →
~12–24 GB, with quantized variants lower) + a heuristic from the tag, so the
picker can show "fits 8 GB". Kept as data, operator-extendable.

## 8. Open questions

- Where does `select` write from the CLI — a thin admin API call vs direct DB? (Lean: a small admin endpoint, reused by CLI + UI.)
- Per-engine single-flight keys once multiple local engines coexist (parallelism vs one-at-a-time).
- Whether agents get a *read-only* "what image models are available" tool (informs prompts) — gated read, never install.
