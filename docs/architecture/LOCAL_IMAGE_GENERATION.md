# Local Image Generation

| | |
|---|---|
| **Status** | Phase 1 implemented — abstraction + LocalAI minimum landed; ComfyUI (PR 2) pending |
| **Created** | 2026-06-27 |
| **Owner** | Eric Lortie |
| **Scope** | Add local (self-hosted) image-generation backends alongside the existing cloud path, behind a first-class provider abstraction. Dev/local-only by default; expandable to many engines without rework. |
| **Related** | `LOCAL_DEV_DELETION_COMPLETE.md`, `MODEL.md` (provider factory), `local_models_overlay.py` (the Ollama precedent) |

## 1. Why

Today image generation is **cloud-only** (DALL·E / OpenRouter / Gemini via LiteLLM) and is **explicitly disabled in local mode** — `image_generation` sits in `DROPPED_CAPABILITIES` at [`local_models_overlay.py:203`](../../modules/local_models_overlay.py). Text, embeddings, and vision all have a local (Ollama) path; image generation is the one major capability with no local equivalent.

For the **open-source launch** this is high-value: a self-hostable, no-API-key image capability that mirrors how Ollama gives local text generation. Someone should be able to clone the repo, run the dev stack, and have agents generate images with zero cloud spend — the same "it just works locally" story we already tell for chat.

This document specifies a design that delivers a **polished minimum** (one local engine, fully wired through the existing MCP / workflow / branding surfaces) on top of a **provider abstraction** that lets us add more engines later without touching the resolver, the cost spine, or any caller.

## 2. Goals / Non-goals

**Goals**

- A first-class **image-backend abstraction + factory**, parallel to `get_llm_client()` — the expandable spine.
- A working **local backend** (LocalAI, OpenAI-compatible) that runs on a developer workstation with no API key and no cloud spend.
- **Zero change** to every caller: the `media.generate_image` MCP tool, `EntityImageService`, hero-image pipeline, branding/avatar flows, and workflow nodes all light up unchanged.
- **Dev/local-only by default** — the engine container never ships to prod; prod keeps resolving `image_generation` to its cloud provider exactly as today.
- Cost spine stays honest (local rows priced at $0, same as Ollama).
- Adding a new engine later is a **drop-a-driver + register** operation, not a refactor.

**Non-goals (now)**

- Replacing the cloud path. Cloud stays the prod default; local is additive.
- Operator-facing behavior env-knobs. Per the standing platform rule, behavior rides cascading config + `ProviderModel` rows + `EcosystemAPIKey custom_endpoint`; the only env vars are **seed-time model selection** (mirroring the `LF_LOCAL_MODELS_*_MODEL` family).
- Advanced generation controls (LoRA, ControlNet, img2img, inpainting). The abstraction must *not preclude* them, but the minimum surface is prompt + size + n.
- A user-facing image studio UI. Out of scope; agents and existing flows are the consumers.

## 3. Current state — the seam

There is exactly **one chokepoint**, which is what makes this tractable. Every image consumer funnels into [`_generate_image_bytes()`](../../modules/content/hero_image.py):

```
media.generate_image (MCP tool)
EntityImageService._generate_single_image
workflow_generate_entity_image / _ecosystem_branding
        │
        └──► hero_image._generate_image_bytes(ecosystem_id, prompt, size)
                 │  resolve UnifiedModelResolver(capability="image_generation") → call_spec.litellm_model
                 │  branch: gemini-image → acompletion(modalities=…)
                 │          else         → LiteLLMUnifiedProvider.aimage_generation(...)
                 └──► {image_bytes, provider_name, model_name, litellm_model, prompt}
```

Key facts established by reading the code:

- **No image provider factory exists.** The "provider" is just a LiteLLM model prefix (`openai/dall-e-3`). LiteLLM dispatches; we never abstract it. (Contrast: LLMs go through `get_llm_client()` in [`providers/factory.py`](../../modules/providers/factory.py).)
- **Custom endpoints already reach the image call.** `EcosystemAPIKey.custom_endpoint` → provider config → `api_base`, merged into the image request via [`_merge_provider_config` (litellm_unified.py:302)](../../modules/providers/litellm_unified.py), which `aimage_generation` calls at [litellm_unified.py:1963](../../modules/providers/litellm_unified.py). This is the same mechanism Ollama uses.
- **Cost metering is modality-aware.** `aimage_generation` records metered usage and tolerates the no-usage case (catalog/$0 fallback) via [`_extract_image_response_billing`](../../modules/providers/litellm_unified.py).
- **The local switch is one tuple + the overlay fan-out.** Remove `image_generation` from `DROPPED_CAPABILITIES` and add it to `get_local_model_overrides()`; [`apply_to_settings`](../../modules/local_models_overlay.py) then writes it across all four resolver layers automatically.

## 4. Architecture

### 4.1 The abstraction (the expandable spine)

Introduce a new package `modules/providers/image/` that mirrors the LLM factory pattern:

```
modules/providers/image/
├── base.py                       # ImageBackend ABC + ImageGenerationResult
├── factory.py                    # get_image_backend(provider, ecosystem_id, call_spec) + registry
├── litellm_cloud_backend.py      # current cloud path (dall-e / openrouter / gemini), lifted in
├── openai_compatible_backend.py  # LocalAI & any /v1/images/generations server  ← the minimum local
└── comfyui_backend.py            # (Phase 2) node-graph POST → poll → fetch
```

**`ImageBackend` contract** (`base.py`):

```python
@dataclass
class ImageGenerationResult:
    image_bytes: bytes
    provider_name: str
    model_name: str
    litellm_model: str | None          # set for litellm-routed backends; None for native
    prompt: str
    cost_usd: float = 0.0              # backend-asserted; local = 0.0
    extra: dict[str, Any] = field(default_factory=dict)  # seeds, sampler, etc. (opaque)

class ImageBackend(ABC):
    provider_keys: ClassVar[tuple[str, ...]]   # provider names this backend serves

    @abstractmethod
    async def generate(
        self, *, prompt: str, size: str, n: int = 1, **opts: Any,
    ) -> ImageGenerationResult: ...

    async def health(self) -> bool:            # cheap reachability probe; default True
        return True
```

**`factory.get_image_backend(provider, ecosystem_id, call_spec)`** resolves a backend instance by provider name from a registry. Registry is populated by decorator/registration at import (same shape as MCP server registration). Unknown provider → fall through to the cloud backend (fail-safe to current behavior).

### 4.2 The dispatch refactor

`_generate_image_bytes` collapses to a thin resolver + dispatch:

```python
call_spec = resolver.resolve_model(ModelResolutionScope(ecosystem_id, capability="image_generation"))
if not call_spec or not call_spec.litellm_model:
    return None
provider_name, model_name = ModelNameParser.parse_provider_model(call_spec.litellm_model)
backend = get_image_backend(provider_name, ecosystem_id, call_spec)
result = await backend.generate(prompt=prompt, size=size, n=1)
return result.as_dict()
```

The Gemini-image special case and the `aimage_generation` call **move into `litellm_cloud_backend`**. After this refactor `hero_image` no longer knows about providers at all. **No caller changes** — the function's signature and return dict are preserved.

> **Why refactor cloud into the factory now (not later):** one path, no dual maintenance, and the abstraction is proven against the provider we already trust. `litellm_cloud_backend` is a near-verbatim move of the existing logic with identical metering, so it's regression-testable for behavioral parity and trivially reversible.

### 4.3 Backend roster

| Backend | Provider key(s) | Transport | Status | Notes |
|---|---|---|---|---|
| `litellm_cloud` | `openai`, `openrouter`, `gemini`, `google`, `vertex_ai` | LiteLLM | **Minimum** (refactor of today) | Prod default; behavior-preserving |
| `openai_compatible` | `openai_compatible`, `localai` | LiteLLM (`openai/<model>` + `api_base`) | **Minimum** (the local capability) | LocalAI exposes `/v1/images/generations`; reuses the whole cloud metering path |
| `comfyui` | `comfyui` | Native HTTP (`/prompt` → `/history` → `/view`) | Phase 2 | Workflow-graph power: LoRA, ControlNet, samplers, reusable templates |
| `automatic1111` | `automatic1111`, `a1111` | Native REST (`/sdapi/v1/txt2img`) | Future | Optional; community-popular but AGPL |
| `diffusers` | `diffusers` | Native HTTP (`POST /generate` → PNG) | **Shipped** (2nd local provider) | Dev-only container running the HF `diffusers` lib (Apache-2.0); HF Hub weights. Deliberately a *different runtime + code path* from LocalAI (no LiteLLM/OpenAI route) so the two local engines fail over for each other. NOT the `huggingface` text provider |

### 4.4 How a new backend is added (the "no headaches" contract)

1. Create `modules/providers/image/<engine>_backend.py` implementing `ImageBackend`.
2. Set `provider_keys` and register it in `factory.py`'s registry.
3. (If local) add the provider→model entry to `get_local_model_overrides()` and seed a `ProviderModel` row + `EcosystemAPIKey custom_endpoint`.
4. (If it needs its own container) add a **dev-only** compose service.

No resolver change, no cost-spine change, no caller change. That is the architectural promise this design exists to keep.

## 5. Local-mode integration (the Ollama precedent, applied)

Everything below mirrors what `local_models_overlay.py` already does for Ollama, so the mental model and failure modes are identical.

| Change | File | Detail |
|---|---|---|
| Un-drop capability | [`local_models_overlay.py:202`](../../modules/local_models_overlay.py) | remove `"image_generation"` from `DROPPED_CAPABILITIES` |
| Map local model | [`get_local_model_overrides()`](../../modules/local_models_overlay.py) | add `"image_generation": {"provider": "openai_compatible", "model": <tag>}`, env-overridable via new `LF_LOCAL_MODELS_IMAGE_MODEL` (default an SDXL tag) |
| Register endpoint | new `ensure_local_image_provider_credential()` beside [`ensure_ollama_provider_credential`](../../modules/local_models_overlay.py) | upsert `EcosystemAPIKey(provider="openai_compatible", api_key="not-required", custom_endpoint="http://localai:8080")` |
| Seed ProviderModel row | [`ensure_local_provider_models()`](../../modules/local_models_overlay.py) | add an image row with `data_source='local_models_overlay'` (so `is_local_mode_active` sees it) and $0 pricing |
| Endpoint env default | new `LF_LOCAL_MODELS_IMAGE_ENDPOINT` | default `http://localai:8080`; same shape as `LF_LOCAL_MODELS_ENDPOINT` |

Because `apply_to_settings` already fans an override across `model_config` / `capability_models` / `default_providers` / `default_models`, adding the one override entry makes image generation resolve to the local engine through every resolver layer with no further wiring.

## 6. Dev-only container & prod safety

- Add a `localai` (Phase 2: `comfyui`) service to **`docker/docker-compose.dev.yml` only**. It is **never** added to `docker/docker-compose.yml` (prod). This matches "containers that don't go to prod."
- The capability is gated by `is_local_mode_active()` (a persisted `ProviderModel` row), so off the local profile, prod resolution is untouched: `image_generation` → cloud provider, exactly as today.
- No `image_generation` MCP/profile changes are required — the `media` server is environment-agnostic; only the resolved backend differs.
- Container is GPU-optional (see §8); CPU mode is the safe default for CI/smoke.

## 7. Cost, security, and observability

- **Cost:** local backends assert `cost_usd=0.0` and the seeded `ProviderModel` row prices at $0, consistent with Ollama. The metered-usage recording in `aimage_generation` is preserved for the cloud path; the native backends record a $0 metered row through the same spine so attribution-quality checks stay green.
- **SSRF / endpoint trust:** the local endpoint comes from `EcosystemAPIKey.custom_endpoint` (operator-seeded, same trust as the Ollama endpoint), never from user/agent input. Native backends must treat the configured base URL as the only allowed host and must not follow returned URLs to arbitrary hosts (fetch image bytes only from the configured engine).
- **Prompt safety:** image prompts flow from agents/users today; this design adds no new ingress. Any future prompt-safety gate belongs at the `media` tool layer, not per-backend.
- **Observability:** backend selection and engine health are logged at the dispatch point; `health()` feeds a future readiness probe (engine down → fail-closed to "no model configured", same as a missing cloud key).

## 8. Hardware reality (the actual constraint)

VRAM — not software — is the ceiling, and it is **shared with Ollama on the same GPU**.

| Profile | Realistic local image story |
|---|---|
| **8 GB** (current lean default) | SDXL fits an 8 GB GPU, but a resident `qwen3:8b` + a diffusion model will contend. Options: run the engine **CPU-mode** for correctness/smoke (slow), or accept LLM/diffusion **swap latency**. Treat text+image as *sequential*, not co-resident. |
| **≥16 GB** | Comfortable text+image co-residency; quantized FLUX (GGUF/fp8) becomes the quality sweet spot. |

**Recommended default:** ship Phase 1 configured for **SDXL** (fits 8 GB, broadly compatible) with **CPU fallback** documented for CI/smoke. Document `LF_LOCAL_MODELS_IMAGE_MODEL` for operators on ≥12–16 GB to point at a quantized FLUX tag. This keeps the lean-box launch story honest ("local image gen works; for fast simultaneous text+image, 16 GB+") rather than overpromising DALL·E-class output on 8 GB.

> **HuggingFace's role:** HF is the *weight registry*, not a local runtime — every engine here pulls models from HF, and `diffusers` (the HF library) is what LocalAI/ComfyUI run under the hood. HF's *Inference API* is cloud, i.e. just another remote provider. So "use HuggingFace" = yes, as the model **source** for whichever local engine we run.

## 9. Testing

- **Unit (no engine):** factory resolution (provider → backend), overlay un-drop + override fan-out, `ProviderModel`/credential seeding idempotency, dispatch-parity (cloud path returns the same dict shape post-refactor). Runs in CI with no GPU and no LLM.
- **Smoke (engine up, no LLM):** with LocalAI running in CPU mode, `media.generate_image` round-trips to a persisted `FileRecord` (the existing `_generate_single_image` → `ImageUploadService` path). Folds into the `lf tools call smoke` family per the Pre-Credit Smoke Gate.
- **Regression:** cloud `litellm_cloud_backend` output is byte-for-byte equivalent in shape/metering to pre-refactor `_generate_image_bytes` (golden-response test with `TEST_MODE`).

## 10. Phased roadmap → commit/PR plan

This document is **commit 1**. The first PR delivers the polished minimum; one logical change per commit (per the granularity rule), rebase-and-merge.

**PR 1 — "Local image generation: abstraction + LocalAI minimum"** ✅ landed

1. ✅ `docs(architecture): local image generation design` ← *this doc*
2. ✅ `feat(providers/image): image backend factory; route generation through it` (ABC + factory/registry + extraction lift + cloud rewire, folded into one build-safe commit)
3. ✅ `feat(providers/image): openai_compatible (LocalAI) backend` (+ credential→overrides resolver branch)
4. ✅ `feat(local-mode): wire image_generation overlay to local engine` (un-drop + override + $0 ProviderModel seed + credential)
5. ✅ `chore(docker): dev-only localai overlay`
6. ✅ `test(image): factory dispatch + local overlay image wiring` (18 unit tests)
7. ✅ `docs(local-image): mark decisions + operator setup` ← *this update*

LocalAI smoke (engine up, CPU) is the one manual step deferred to first run on a
box with the model pulled — see §12.

**PR 2 — ComfyUI native backend**

- `feat(providers/image): comfyui backend (workflow-graph POST)`
- `feat(comfyui): seedable workflow templates (text2img / branded-logo)`
- dev-only `comfyui` compose service; advanced-opts pass-through (`**opts`) on the `ImageBackend` contract.

**Later (as demand appears)**

- `automatic1111` / `diffusers` backends — pure additive drops into the factory.
- Advanced controls (img2img, LoRA, ControlNet) surfaced through the `media` tool once a tenant needs them.

## 11. Decisions (resolved 2026-06-27)

1. **Hardware target — 8 GB + CPU smoke.** ✅ Confirmed. The overlay defaults to a CPU image with an 8 GB ceiling. ≥16 GB operators switch the image to a CUDA variant and point `LF_LOCAL_MODELS_IMAGE_MODEL` at a higher-quality tag.
   - **Default model corrected to `sd-1.5-ggml`** (was a placeholder `sdxl`, which is **not** a LocalAI gallery id). De-risk run (2026-06-27) verified `sd-1.5-ggml` — Stable Diffusion 1.5 via stablediffusion.cpp, the smallest CPU-friendly id — installs and serves.
   - **CPU perf reality + fix:** SD1.5 at the gallery-default **25 steps ≈ ~11 s/step ≈ ~290 s/image** on a Ryzen 9 7940HS, which exceeds the engine's request timeout (observed HTTP 500). **Fixed:** the reset preflight installs the model with `overrides.step` pinned to a CPU-safe default (`8`, env `LF_LOCAL_MODELS_IMAGE_STEPS`) — at 8 steps SD1.5 yields a recognizable 256² image in ~128 s. Larger sizes (1024² avatars/logos) are still slow on CPU; a GPU is recommended for a brisk full reset.
   - **`/backends` must be persisted** (see overlay): backend binaries (e.g. `stablediffusion-ggml`) install to `/backends`; without a volume they vanish on container recreate → `backend not found` 500s.
2. **Phase-1 engine — LocalAI.** ✅ Confirmed. OpenAI-compatible, so `OpenAICompatibleBackend` reaches it through LiteLLM's image path. It remains a permanent registered backend even after ComfyUI lands.
3. **Cloud-path refactor in PR 1 — yes.** ✅ Confirmed. The cloud path moved into `LiteLLMCloudBackend` (behavior-preserving, pricing guardrail + metering intact); unknown providers fall back to it, so existing behavior is unchanged.
   - One refinement made during implementation: the **local backend owns its own transport + best-effort $0 metering** rather than routing through `LiteLLMUnifiedProvider`. This keeps the paid-call pricing guardrail strict for cloud while letting free local generation skip it — a cleaner separation than originally sketched, and zero risk to the cloud path.
4. **ComfyUI workflow templates as a seedable entity** vs backend-internal. ⏳ Deferred to PR 2.

## 12. Operator setup (Phase 1)

The `local_ollama` reset profile now wires this end-to-end — **one command**:

```bash
lf reset --profile local_ollama
```

That profile (`deployment_profiles.yaml` → `local_ollama.topology`):
1. brings up the dev-only LocalAI overlay container and blocks on a readiness +
   model-install preflight (`localai_preflight.go`);
2. seeds image generation in local mode (overlay registers the
   `openai_compatible` credential at `http://localai:8080` + the $0
   `ProviderModel` row);
3. generates **ecosystem logos + agent avatars** through the local engine
   (`skip_branding=false`, `skip_avatars=false`).

First run downloads the LocalAI image + model (several GB) and CPU generation is
slow (see §11.1 — ~290 s/image at default steps; GPU recommended). Tune with
`LF_LOCAL_MODELS_IMAGE_MODEL` (default `sd-1.5-ggml`) and
`LF_LOCAL_MODELS_IMAGE_PULL_TIMEOUT_SECS` (default 1800).

Manual equivalents (debugging / non-reset use):

```bash
# Start just the engine
docker compose -f docker/docker-compose.dev.yml -f docker/docker-compose.localai.yml up -d localai
# Install a model (name must match LF_LOCAL_MODELS_IMAGE_MODEL)
docker exec laborforge-dev-localai-1 local-ai models install sd-1.5-ggml
# Generate via the agent-facing path: media.generate_image ->
# EntityImageService -> hero_image -> OpenAICompatibleBackend
```

Tuning env (seed-time, mirrors the `LF_LOCAL_MODELS_*` family):

| Var | Default | Purpose |
|---|---|---|
| `LF_LOCAL_MODELS_IMAGE_MODEL` | `sd-1.5-ggml` | Engine model tag (CPU-friendly SD1.5; point at a GPU/turbo tag on capable hardware) |
| `LF_LOCAL_MODELS_IMAGE_ENDPOINT` | `http://localai:8080` | Engine endpoint as seen from the API container |
| `LF_LOCAL_MODELS_IMAGE_MAX_DIM` | `512` | Local size cap (longest side); env override of the default |

**Per-ecosystem configurability** (cascading eco→admin, no env needed): set
`settings.images.generation.max_dimension` to cap local image size for a tenant
(e.g. `256` on an 8 GB box, `1024` on a GPU). Precedence for the local cap:
ecosystem config → `LF_LOCAL_MODELS_IMAGE_MAX_DIM` → default 512. Applies only to
local engines (the cloud backend requests full size); covers both the entity
path (avatars/branding) and agent-initiated `generate_image`.
| `LF_LOCAL_MODELS_IMAGE_STEPS` | `8` | Diffusion steps pinned on the model at install (CPU-safe; raise on a GPU for quality) |

> On 8 GB the LLM (resident Ollama) and the diffusion model contend for VRAM —
> treat text and image as sequential, or run LocalAI CPU-mode for the smoke.

## 13. Second local provider — Diffusers (hardening)

A second, independent local image engine alongside LocalAI, for **failover /
hardening**: a different runtime (the HF `diffusers` library, Apache-2.0) behind
a different code path (`DiffusersBackend` → native `POST /generate` → PNG, **no
LiteLLM, no OpenAI route**), so an outage or bug in one local engine doesn't take
the other down. HuggingFace here is the *weight/library source* — this is neither
the HF Inference API nor the existing `huggingface` **text** provider (separate
registries; the image backend is registered under its own `diffusers` key).

**Run the engine (dev-only overlay; never prod):**

```bash
docker compose -f docker/docker-compose.dev.yml \
               -f docker/docker-compose.diffusers.yml up -d --build diffusers
```

The API container reaches it at `http://diffusers:8000`. First `POST /generate`
downloads the model from HF Hub into the cache volume (warm thereafter). CPU
diffusion is slow — keep steps low and sizes small (the backend clamps via the
same `images.generation.max_dimension`).

**Point an ecosystem at it** — set `model_config.image_generation` to
`diffusers:<model>` (via the served API / `lf image models use` once it's
engine-aware, or directly). Resolution → factory → `DiffusersBackend` with no
resolver/caller/cost-spine changes (the §4.4 contract).

**Tuning env:**

| Var | Default | Purpose |
|---|---|---|
| `LF_DIFFUSERS_ENDPOINT` | `http://diffusers:8000` | Engine endpoint as seen from the API container |
| `LF_DIFFUSERS_MODEL` | `stable-diffusion-v1-5/stable-diffusion-v1-5` | HF model id the engine serves (point at SDXL/FLUX/turbo on a GPU) |
| `LF_DIFFUSERS_STEPS` | `8` | Default inference steps (CPU-safe; raise on a GPU) |
| `LF_DIFFUSERS_TIMEOUT_S` | `600` | Backend request timeout (CPU diffusion is slow) |
| `LF_DIFFUSERS_CACHE_DIR` | named volume | Host dir for the HF weight cache (shared across resets/stacks) |
| `LF_PORT_18081` | `18081` | Host port for the engine (debugging) |

**GPU:** swap the `torch` install in `docker/diffusers/Dockerfile` for the
matching CUDA wheel, point `LF_DIFFUSERS_MODEL` at an SDXL/FLUX/turbo id, and add
a `deploy.resources` GPU reservation to the overlay.

**Licensing note (OSS launch):** `diffusers` is Apache-2.0 and LocalAI is MIT —
both clean. Automatic1111/SD.Next/ComfyUI are (A)GPL, which is why they're not
the chosen second engine.
