"""
Local Models Overlay (dev-mode deployment profile).

When enabled (`LF_LOCAL_MODELS_ENABLED=1`), this module rewrites the model
selections that land in the database during seeding so that all agents run
against a host-side Ollama instance instead of the configured cloud providers.

Three overlay hooks, applied at seed time only:

1. `apply_to_model_config(model_config)` — swaps text_generation,
   vision_analysis and embedding onto a verified Ollama trio, and drops
   capabilities Ollama can't service so the platform falls through to
   capability detection rather than seeding broken provider/model rows.

2. `apply_to_agent(provider, model)` — force-clears an agent's explicit
   provider+model so the cascade picks up the swapped admin defaults
   instead of the cloud values declared in agent YAMLs.

3. `ensure_ollama_provider_credential(db, ecosystem_id)` — upserts an
   `EcosystemAPIKey` row pointing at the host's Ollama instance so the
   provider factory's `custom_endpoint` lookup resolves.

This is the architectural replacement for the deleted `local_dev` block
(see `docs/changes/LOCAL_DEV_DELETION_COMPLETE.md`). It lives entirely in
the proper `EcosystemAPIKey` + `model_config` surfaces — no separate
override layer, no DB schema changes.

Text-default history (SUPERSEDED — current defaults are the qwen3 tiered family;
see "TIERED LOCAL MODELS" below): qwen2.5:14b → qwen2.5:7b (2026-06-26) → qwen3
tiered (2026-06-26, CURRENT). The qwen3 `<think>`-leakage that originally pushed
us off qwen3 is now neutralized by `think=false` (forced for every ollama call in
apply_to_litellm_params), so the standard text tier is **qwen3:8b** — fully
GPU-resident on 8 GB with NO partial CPU offload. (The old 14b offloaded ~28/49
layers to system RAM and crawled/crashed under the full ~12 K-token agent prompt;
do not default to it.) gemma3:4b (vision) and bge-m3 (embeddings) are unchanged.
- gemma3:4b    — 3.3 GB, 128K context, multimodal (vision capability)
- bge-m3       — 1.2 GB, 1024-dim embeddings, multilingual, strong on
                 retrieval benchmarks. Used for the embedding capability
                 below.

Embeddings now route to ollama:bge-m3 (1024 dim) in local mode. Phase 0
of the embedding-launch architecture (alembic e7d4c1a8b2f3) added
per-dim columns (vector(1536) + vector(1024) + embedding_dim +
embedding_model) to the three embedding-using tables (agent_memories,
ontology_entities, mcp_discovered_tools), so memory + ontology + tool
discovery all work end-to-end in local mode now.

What's still degraded in local mode:
- Content RAG (ecosystem_document_chunks). The vector_documents path
  doesn't yet use EmbeddingService; per-ecosystem vector providers are
  still cleared to "disabled:none" in ensure_local_mode_provider_rows.
  Phase 1 of the embedding-launch architecture covers this.
- The CLI still sets SKIP_RAG_TASKS=1 in local mode as a conservative
  guard against the (still-active) RAG provider gap. Safe to flip once
  the content RAG path is updated.
"""

import logging
import os
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Endpoint reachable from inside Docker on Win/Mac. Override with
# `LF_LOCAL_MODELS_ENDPOINT` if you're on Linux without host-gateway,
# or pointing at a non-default host.
DEFAULT_OLLAMA_ENDPOINT = "http://host.docker.internal:11434"

# Default Ollama tags per capability/tier. Overridable at SEED TIME via env
# (LF_LOCAL_MODELS_TEXT_MODEL / _BACKGROUND_MODEL / _REASONING_MODEL /
# _VISION_MODEL / _EMBED_MODEL) so an operator can point local mode at whatever
# tags they've pulled — without editing code or hardcoding a model in the CLI.
#
# TIERED LOCAL MODELS (the platform's prod model-tier paradigm, applied locally —
# 2026-06-26). The three platform text capabilities map to local models so
# light agents run a tight/fast model and heavy agents (admin, orchestrators) get
# more room — instead of flattening every agent onto one model:
#   - background_text_generation (economy) -> qwen3:4b   (utility, focused agents)
#   - text_generation            (standard) -> qwen3:8b   (most agents)
#   - reasoning                  (heavy)    -> qwen3:8b   (admin; see note below)
#
# The family moved from qwen2.5 to qwen3: qwen3 is the most stable local
# tool-caller (lowest dropped-tool-calls) and its old `<think>`-leakage problem —
# the exact reason we pinned qwen2.5 — is now fixed by `think=false`, which
# apply_to_litellm_params forces for every ollama call (verified clean output +
# clean tool-calls through the LiteLLM path, 2026-06-26).
#
# WHY THE HEAVY TIER DEFAULTS TO THE STANDARD MODEL (8 GB-first, 2026-06-26):
# admin's empty/degraded replies were a CONTEXT-budget collapse, not a model gap —
# its huge tool surface (~830 granted tools → ~249 K schema tokens) floored the
# prompt budget and truncated the system prompt. The 8 GB-correct fix is NOT a
# bigger model or a bigger window (enlarging the window pushes qwen3:8b into CPU
# offload and every turn crawls at ~10 tok/s). It is the opposite: keep the model
# fully GPU-resident at the standard 16384 window (fast) and SHRINK the prompt to
# fit — the runaway tool grant is capped at the source in local mode
# (_cap_local_tool_grant in graph_factory), with discovery tools preserved so
# agents still reach everything on demand. So the heavy tier is just the standard
# qwen3:8b @ 16384: lean, resident, fast — suitable for a laptop running the
# ecosystem autonomously.
#
# ≥16 GB upgrade: set LF_LOCAL_MODELS_REASONING_MODEL=qwen3:30b-a3b (MoE,
# 3.3B-active) and pull it; assign_agent_local_models pins heavy agents to it when
# present. On that hardware also raise LF_LOCAL_MODELS_OLLAMA_REASONING_NUM_CTX
# (e.g. 32768) so the larger model gets a window worth its weight.
DEFAULT_LOCAL_TEXT_MODEL = "qwen3:8b"
DEFAULT_LOCAL_BACKGROUND_MODEL = "qwen3:4b"
# Heavy/reasoning tier. Defaults to the standard model (qwen3:8b @ 16384): on 8 GB
# the win is a lean prompt + resident model, not a bigger model. Override to
# qwen3:30b-a3b on ≥16 GB VRAM.
DEFAULT_LOCAL_REASONING_MODEL = "qwen3:8b"
DEFAULT_LOCAL_VISION_MODEL = "gemma3:4b"
# bge-m3 produces 1024-dim vectors. The agent_memories / ontology_entities /
# mcp_discovered_tools schemas now provision an embedding_1024 column + HNSW
# index alongside the legacy 1536 column (alembic e7d4c1a8b2f3), so local-mode
# memory + ontology + tool discovery all work end-to-end via this model. Was
# previously in DROPPED_CAPABILITIES because the schema only supported 1536 —
# that constraint is gone.
DEFAULT_LOCAL_EMBED_MODEL = "bge-m3"
# Local image generation (OpenAI-compatible engine, e.g. LocalAI). The default
# is a real LocalAI gallery id: sd-1.5-ggml (Stable Diffusion 1.5 via
# stablediffusion.cpp) — the smallest, most CPU-friendly image model, verified
# to install + serve. (There is NO bare "sdxl" gallery entry.) Point at a
# higher-quality / GPU tag on >=12-16 GB via LF_LOCAL_MODELS_IMAGE_MODEL
# (e.g. sd-3.5-medium-ggml, flux.1-schnell). The operator must have a model by
# this name available on the engine (see docs/architecture/LOCAL_IMAGE_GENERATION.md).
DEFAULT_LOCAL_IMAGE_MODEL = "sd-1.5-ggml"
# Endpoint of the dev-only local image engine, as seen from the API container.
DEFAULT_LOCAL_IMAGE_ENDPOINT = "http://localai:8080"
# Local audio: TTS (audio_generation) + STT (audio_transcription) via the SAME
# host OpenAI-compatible engine (LocalAI's /v1/audio/speech + /v1/audio/
# transcriptions). These are the REAL installable LocalAI model ids — install
# them with scripts/setup_local_voice.py (the localai image can't extract the
# Piper voice archive itself; see docs/architecture/LOCAL_VOICE_PROVIDER.md).
# Overridable per box via LF_LOCAL_MODELS_AUDIO_TTS_MODEL / _STT_MODEL.
DEFAULT_LOCAL_AUDIO_TTS_MODEL = "vits-piper-en_US-amy-sherpa"  # Piper voice; CPU-light
DEFAULT_LOCAL_AUDIO_STT_MODEL = "whisper-small"               # ~465MB, accurate enough
# Voice endpoint as the OpenAI client sees it (base_url INCLUDES /v1, unlike the
# image endpoint which the image backend suffixes itself).
DEFAULT_LOCAL_VOICE_ENDPOINT = "http://localai:8080/v1"


def _env_model(var: str, default: str) -> str:
    """Resolve an Ollama tag from env, falling back to the verified default."""
    return (os.getenv(var, "") or "").strip() or default


def get_local_model_overrides() -> Dict[str, Dict[str, str]]:
    """Capability -> {provider, model} for local mode, env-overridable.

    Read at call time so the seed-subprocess env (where the CLI sets the
    LF_LOCAL_MODELS_* vars) is honored, and so tests can vary the selection.
    """
    text = _env_model("LF_LOCAL_MODELS_TEXT_MODEL", DEFAULT_LOCAL_TEXT_MODEL)
    background = _env_model("LF_LOCAL_MODELS_BACKGROUND_MODEL", DEFAULT_LOCAL_BACKGROUND_MODEL)
    reasoning = _env_model("LF_LOCAL_MODELS_REASONING_MODEL", DEFAULT_LOCAL_REASONING_MODEL)
    overrides = {
        # Standard working tier — most agents.
        "text_generation": {"provider": "ollama", "model": text},
        # Code generation routes to the same local text model. Without this
        # override the merged config would keep the seeded CLOUD code model
        # (admin ecosystem.yaml) and 401 in local-only mode; qwen3:8b handles
        # code adequately for local dev. Override via LF_LOCAL_MODELS_TEXT_MODEL.
        "code_generation": {"provider": "ollama", "model": text},
        # Economy/utility tier (summaries, classification, titling, tool
        # selection, …). Must stay local too — otherwise local mode silently
        # routes every ambient task to the cloud background model and 401s
        # without credits. A smaller/faster model than the standard tier.
        "background_text_generation": {"provider": "ollama", "model": background},
        # Heavy/reasoning tier — tool-heavy agents (admin, orchestrators) that
        # overflow a small model's context with their prompt + tool surface.
        # Job/caller `frontier`/`premium` tiers resolve here; heavy agents are
        # also pinned to it by assign_agent_local_models when it's pulled.
        "reasoning": {"provider": "ollama", "model": reasoning},
        "vision_analysis": {"provider": "ollama", "model": _env_model("LF_LOCAL_MODELS_VISION_MODEL", DEFAULT_LOCAL_VISION_MODEL)},
        "embedding": {"provider": "ollama", "model": _env_model("LF_LOCAL_MODELS_EMBED_MODEL", DEFAULT_LOCAL_EMBED_MODEL)},
        # NOTE: image_generation is added below, GPU-gated (it routes to LocalAI
        # but only when a GPU is present — see the end of this function).
        # Speech routes to the same host OpenAI-compatible engine (LocalAI) as
        # images: TTS via /v1/audio/speech (Piper), STT via /v1/audio/
        # transcriptions (Whisper). The LiveKit worker + voice sidecar read the
        # concrete plugin + base_url from voice_config (see apply_to_voice_config).
        "audio_generation": {"provider": "openai_compatible", "model": _env_model("LF_LOCAL_MODELS_AUDIO_TTS_MODEL", DEFAULT_LOCAL_AUDIO_TTS_MODEL)},
        "audio_transcription": {"provider": "openai_compatible", "model": _env_model("LF_LOCAL_MODELS_AUDIO_STT_MODEL", DEFAULT_LOCAL_AUDIO_STT_MODEL)},
    }
    # image_generation is GPU-GATED: only route it to the local engine when a GPU
    # is present (LF_LOCAL_IMAGE_GPU=1, set by the CLI when it detects one and
    # brings up the CUDA LocalAI overlay). CPU diffusion can't perform (~4-5
    # min/image, overruns the engine request timeout → generations hang), so on a
    # no-GPU box we leave it OUT here and apply_to_model_config() drops it —
    # rather than pointing the capability at an engine that can't serve it.
    # Mirrors the installer's "gate features that can't perform in this env" rule.
    if (os.getenv("LF_LOCAL_IMAGE_GPU", "") or "").strip().lower() in ("1", "true", "yes", "on"):
        overrides["image_generation"] = {
            "provider": "openai_compatible",
            "model": _env_model("LF_LOCAL_MODELS_IMAGE_MODEL", DEFAULT_LOCAL_IMAGE_MODEL),
        }
    return overrides


# Back-compat module attribute (computed from the seed-time env at import).
# Prefer get_local_model_overrides() in new code — call sites below use the
# function so a mid-process env change (e.g. in tests) is reflected.
LOCAL_MODEL_OVERRIDES: Dict[str, Dict[str, str]] = get_local_model_overrides()

# Forced context window for host-local Ollama. Ollama *silently* auto-shrinks
# a model's native context to fit memory unless num_ctx is set explicitly
# (see apply_to_litellm_params) — observed shrink to 4096, which leaves zero
# input budget after the output reserve and stalls every call until the 300 s
# LiteLLM timeout (root cause of 100 % onboarding LLM failures on 2026-05-12,
# 21 agents stuck at stage_completed=0).
#
# 16384: the full platform agent prompt measures ~12.6 K tokens, so the prior
# 8192 truncated every turn — Ollama logged
# `truncating input prompt limit=8192 prompt=12628`, silently dropping ~4.4 K
# tokens of system context. 16384 holds the whole prompt with output headroom.
# Affordable now that the text default is the fully-GPU-resident qwen2.5:7b;
# the 8192 value was a VRAM compromise for the partial-offloaded 14b. Tunable
# via LF_LOCAL_MODELS_OLLAMA_NUM_CTX for tighter- or larger-VRAM deployments.
LOCAL_OLLAMA_NUM_CTX_DEFAULT = 16384
# Heavy/reasoning tier context window. Defaults to the SAME 16384 as the standard
# tier (8 GB-first): on an 8 GB box, enlarging the window to fit a tool-heavy
# prompt is counterproductive — it pushes qwen3:8b into CPU offload and every turn
# crawls (~10 tok/s). The right lever is the opposite: keep the model fully
# GPU-resident at 16384 (fast) and shrink the prompt to fit — admin's runaway tool
# surface is capped at the source in local mode (_cap_local_tool_grant), so the
# big window is no longer needed to hold it. Operators running an actual large
# reasoning model on ≥16 GB VRAM (LF_LOCAL_MODELS_REASONING_MODEL=qwen3:30b-a3b)
# can raise this via LF_LOCAL_MODELS_OLLAMA_REASONING_NUM_CTX=32768.
LOCAL_OLLAMA_REASONING_NUM_CTX_DEFAULT = 16384
LOCAL_OLLAMA_MAX_PREDICT_DEFAULT = 1024

# Embedding co-residency on a shared local GPU (the gold-standard local-chat
# layout). On a single consumer GPU the *interactive* chat model should own the
# VRAM; the embedding model is small, latency-tolerant, and only feeds
# background memory/RAG — so it runs on CPU and never evicts the chat model.
#
#   num_gpu=0   -> force the embedder fully onto CPU (zero GPU layers). Verified
#                 on an RTX 4070 Laptop 8 GB: bge-m3 loads with size_vram=0
#                 alongside a GPU-resident qwen3:8b, COUNT=2 in `ollama ps`.
#   keep_alive  -> hold the embedder warm so it isn't reloaded every call
#                 (measured: cold load ~3.8 s vs warm ~0.2 s).
#
# WHY THIS ALSO NEEDS A DAEMON SETTING: pinning to CPU is necessary but not
# sufficient. Ollama keeps only ONE model resident by default under VRAM
# pressure (computed OLLAMA_MAX_LOADED_MODELS=1 on 8 GB), so loading the
# embedder evicts the chat model regardless of which device it targets — the
# embedding call then stalls behind a reload war (observed: /api/embeddings
# hanging 90-120 s while chat was active). The operator must set
# OLLAMA_MAX_LOADED_MODELS>=2 so the CPU embedder and GPU chat model coexist;
# the local pre-flight (cli/internal/tools/lifecycle/local_models_preflight.go)
# warns when it isn't. With both in place, chat stays fast on the GPU and
# embeddings run concurrently on CPU.
#
# Override via env for larger-VRAM deployments that genuinely want GPU
# embeddings: LF_LOCAL_MODELS_EMBED_NUM_GPU (e.g. a high layer count puts bge-m3
# back on the GPU) / LF_LOCAL_MODELS_EMBED_KEEP_ALIVE (e.g. "-1" pins forever).
LOCAL_OLLAMA_EMBED_NUM_GPU_DEFAULT = 0          # 0 = CPU-only (off the shared GPU)
LOCAL_OLLAMA_EMBED_KEEP_ALIVE_DEFAULT = "30m"   # keep the embedder warm on CPU

# Capabilities that don't get a working local replacement and should be
# dropped from model_config so the seeder doesn't write broken rows.
#
# `embedding` used to be here because the agent_memories.embedding column
# was strictly typed `vector(1536)` and no commonly-available Ollama
# embedding model produced 1536-dim vectors. With Phase 0 of the
# embedding-launch architecture (alembic e7d4c1a8b2f3) the three
# embedding-using tables now have per-dim columns (1536 and 1024), so
# bge-m3 (1024 dim, already installed locally) is a real option and
# `embedding` is no longer dropped — see LOCAL_MODEL_OVERRIDES above.
DROPPED_CAPABILITIES: Tuple[str, ...] = (
    # `image_generation` — and now `audio_generation` / `audio_transcription` —
    # used to be dropped here (Ollama does neither diffusion nor speech). They now
    # route to the host-side OpenAI-compatible engine (LocalAI) via
    # get_local_model_overrides() + OpenAICompatibleBackend, so local mode covers
    # image + speech instead of stripping them (and 401ing on an absent cloud
    # key). See docs/architecture/LOCAL_IMAGE_GENERATION.md. The speech MODELS
    # arrive with the concurrent local-audio work.
    "image_analysis",
    "video_generation",
    "video_analysis",
)


def is_enabled() -> bool:
    """True when the CLI reset has flipped local-models mode on for this run.

    SEED-TIME ONLY. The ``LF_LOCAL_MODELS_ENABLED`` env var is set by the
    CLI on the ``docker exec`` invocation that runs ``scripts.seed.run_seed``,
    so it's present inside that subprocess (and the yaml_seeder /
    apply_to_model_config / apply_to_agent paths called from it). It is
    NOT propagated into the long-running api / worker / celery-beat
    containers — the CLI doesn't write to docker-compose env, on purpose
    (no operator-facing env knobs for safety properties is a standing
    platform rule). So at runtime in those containers this function
    returns False even when the platform is actually running on Ollama.

    Use ``is_local_mode_active(db)`` instead from any code path that runs
    in the api / worker / celery-beat containers. That function queries
    persisted state (a ``ProviderModel`` row tagged with
    ``data_source='local_models_overlay'`` that the overlay itself
    writes during seed), so it reflects observable reality regardless of
    env-var coordination.
    """
    return os.getenv("LF_LOCAL_MODELS_ENABLED", "0").strip().lower() in ("1", "true", "yes")


def is_local_mode_active(db: Optional[Session] = None) -> bool:
    """Runtime observable: is the platform actually serving local models?

    Reads persistent state instead of an env var, so it works from any
    long-running container (api, worker, celery-beat) regardless of
    whether ``LF_LOCAL_MODELS_ENABLED`` was propagated through the
    runtime environment.

    Canonical signal: a ``ProviderModel`` row exists with
    ``data_source = 'local_models_overlay'``. The seed-time
    ``ensure_local_model_rows()`` function in this module writes these
    rows specifically to mark "the overlay was applied here", so their
    presence is unambiguous evidence that the platform is in local mode.
    Manually-seeded ollama rows from elsewhere won't carry that
    data_source and won't trigger this gate — a true intent signal, not
    a heuristic.

    Args:
        db: Optional SQLAlchemy session. If None, opens a short-lived
            ``SessionLocal`` for the query (acceptable cost for prompt-
            building and similar non-hot paths). Pass an existing session
            when one is available to avoid the connection overhead.

    Returns:
        True iff at least one ``ProviderModel`` row with
        ``data_source='local_models_overlay'`` exists. False on any
        error — fail-closed so a transient DB hiccup doesn't spuriously
        flip the platform into local-mode wording when it shouldn't.
    """
    own_session = False
    try:
        if db is None:
            from modules.database import SessionLocal  # noqa: WPS433
            db = SessionLocal()
            own_session = True
        from modules.models import ProviderModel  # noqa: WPS433
        return db.query(ProviderModel).filter(
            ProviderModel.data_source == "local_models_overlay"
        ).first() is not None
    except Exception:
        return False
    finally:
        if own_session and db is not None:
            try:
                db.close()
            except Exception:
                pass


def get_endpoint() -> str:
    """Ollama endpoint as seen from inside the API container."""
    raw = os.getenv("LF_LOCAL_MODELS_ENDPOINT", "").strip()
    return raw or DEFAULT_OLLAMA_ENDPOINT


def get_image_endpoint() -> str:
    """Local image engine (OpenAI-compatible) endpoint, as seen from the API container."""
    raw = os.getenv("LF_LOCAL_MODELS_IMAGE_ENDPOINT", "").strip()
    return raw or DEFAULT_LOCAL_IMAGE_ENDPOINT


def get_voice_endpoint() -> str:
    """Local voice engine (OpenAI-compatible) base_url, as the OpenAI client sees it.

    Includes the /v1 suffix because it's passed straight to the LiveKit `openai`
    plugin's OpenAI AsyncClient base_url and to the sidecar's LocalAI calls.
    Reachable from the livekit-agents + voice-sidecar containers (same network).
    """
    raw = os.getenv("LF_LOCAL_MODELS_VOICE_ENDPOINT", "").strip()
    return raw or DEFAULT_LOCAL_VOICE_ENDPOINT


def _strip_ollama_prefix(model: str) -> str:
    for p in ("ollama_chat/", "ollama/"):
        if model.startswith(p):
            return model[len(p):]
    return model


def _is_thinking_model(model: str) -> bool:
    """Thinking-capable local families whose reasoning trace must be forced off
    (``think=false``) so ``<think>`` tokens don't leak into content/tool-calls.
    Conservative allowlist; non-thinking models (qwen2.5, gemma, llama) are left
    untouched so we never pass an unsupported option."""
    m = _strip_ollama_prefix(str(model)).lower()
    return any(fam in m for fam in ("qwen3", "qwq", "deepseek-r1", "magistral"))


def _reasoning_model_tag() -> str:
    return _strip_ollama_prefix(
        _env_model("LF_LOCAL_MODELS_REASONING_MODEL", DEFAULT_LOCAL_REASONING_MODEL)
    )


# Real-context discovery cache (accuracy correction, NOT a maximizer — see
# get_ollama_num_ctx). Keyed by bare Ollama tag -> (context_length_or_None,
# fetched_at). A short TTL means this costs one /api/show round trip per
# distinct model roughly every 10 minutes, not one per LLM call.
_OLLAMA_CONTEXT_LENGTH_CACHE: Dict[str, Tuple[Optional[int], float]] = {}
_OLLAMA_CONTEXT_LENGTH_CACHE_TTL_SECONDS = 600.0


def _discover_ollama_context_length(model: str) -> Optional[int]:
    """Best-effort real max context length for `model`, straight from Ollama's
    own `/api/show` — ground truth, independent of the `provider_models`
    catalog (whose row for a seed-registered local model can just be an echo
    of this module's own configured default; see `get_local_model_overrides`'s
    "both layers MUST stay in sync" note). The `/api/show` response nests the
    field under an architecture-prefixed key (`qwen3.context_length`,
    `llama.context_length`, `gemma3.context_length`, ...), so this scans for
    any `*.context_length` key rather than assuming one family.

    Cached in-process with a short TTL. Returns None (and caches the miss) on
    any failure — unreachable Ollama, timeout, unrecognized response — so a
    slow or down engine never blocks or slows an LLM call; callers fall back
    to the configured value.
    """
    import json as _json
    import time as _time
    import urllib.request

    tag = _strip_ollama_prefix(str(model))
    cached = _OLLAMA_CONTEXT_LENGTH_CACHE.get(tag)
    if cached is not None and (_time.time() - cached[1]) < _OLLAMA_CONTEXT_LENGTH_CACHE_TTL_SECONDS:
        return cached[0]

    base = (os.getenv("LF_LOCAL_MODELS_OLLAMA_ENDPOINT", "") or "http://host.docker.internal:11434").rstrip("/")
    context_length: Optional[int] = None
    try:
        req = urllib.request.Request(
            base + "/api/show",
            data=_json.dumps({"name": tag}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310
            data = _json.loads(resp.read() or b"{}")
        model_info = data.get("model_info") or {}
        for key, value in model_info.items():
            if key.endswith(".context_length"):
                try:
                    context_length = int(value)
                except (TypeError, ValueError):
                    context_length = None
                break
    except Exception:
        logger.debug(
            "Local models mode: /api/show context-length lookup failed for %r", tag, exc_info=True
        )

    _OLLAMA_CONTEXT_LENGTH_CACHE[tag] = (context_length, _time.time())
    return context_length


def get_ollama_num_ctx(model: Optional[str] = None) -> int:
    """Forced num_ctx for ollama calls in local mode. The heavy/reasoning model
    gets a larger window (tool-heavy agents overflow the standard one); all other
    models get the standard default. Tunable via LF_LOCAL_MODELS_OLLAMA_NUM_CTX /
    LF_LOCAL_MODELS_OLLAMA_REASONING_NUM_CTX.

    The configured value is a deliberate VRAM/speed ceiling for the reference
    8 GB card, not a measurement of any given model's actual capacity (see
    LOCAL_OLLAMA_NUM_CTX_DEFAULT). When `model` names a specific tag, this
    clamps DOWN (never up) to what Ollama's `/api/show` reports as that
    model's real max context — so a model that genuinely supports less than
    the configured default doesn't get handed an invalid/wasteful window. A
    model that supports MORE (e.g. qwen3:8b's real 40960 vs. the 16384
    default) intentionally stays at the configured value: going bigger pushes
    an 8 GB card into slow CPU-offload (see `apply_to_litellm_params`). This
    corrects inaccuracy; it does not chase the model's ceiling.
    """
    if model is not None and _strip_ollama_prefix(str(model)) == _reasoning_model_tag():
        raw = os.getenv("LF_LOCAL_MODELS_OLLAMA_REASONING_NUM_CTX", "").strip()
        try:
            configured = int(raw) if raw else LOCAL_OLLAMA_REASONING_NUM_CTX_DEFAULT
        except ValueError:
            configured = LOCAL_OLLAMA_REASONING_NUM_CTX_DEFAULT
    else:
        raw = os.getenv("LF_LOCAL_MODELS_OLLAMA_NUM_CTX", "").strip()
        try:
            configured = int(raw) if raw else LOCAL_OLLAMA_NUM_CTX_DEFAULT
        except ValueError:
            logger.warning(
                "Local models mode: invalid LF_LOCAL_MODELS_OLLAMA_NUM_CTX=%r; using default %d",
                raw, LOCAL_OLLAMA_NUM_CTX_DEFAULT,
            )
            configured = LOCAL_OLLAMA_NUM_CTX_DEFAULT

    if model is None:
        return configured

    real_max = _discover_ollama_context_length(model)
    if real_max is not None and real_max < configured:
        logger.info(
            "Local models mode: %s's real context (%d) is smaller than the configured "
            "num_ctx (%d); clamping down to what the model actually supports.",
            _strip_ollama_prefix(str(model)), real_max, configured,
        )
        return real_max
    return configured


def get_ollama_max_predict() -> int:
    """Cap on max_tokens / num_predict for ollama calls in local mode."""
    raw = os.getenv("LF_LOCAL_MODELS_OLLAMA_MAX_PREDICT", "").strip()
    try:
        return int(raw) if raw else LOCAL_OLLAMA_MAX_PREDICT_DEFAULT
    except ValueError:
        logger.warning(
            "Local models mode: invalid LF_LOCAL_MODELS_OLLAMA_MAX_PREDICT=%r; using default %d",
            raw, LOCAL_OLLAMA_MAX_PREDICT_DEFAULT,
        )
        return LOCAL_OLLAMA_MAX_PREDICT_DEFAULT


def apply_to_litellm_params(litellm_params: Dict[str, Any]) -> Dict[str, Any]:
    """Inject ollama runtime constraints when the call routes to ollama.

    Gated on the litellm model prefix (``ollama_chat/`` or legacy
    ``ollama/``) — NOT on the seed-time ``LF_LOCAL_MODELS_ENABLED`` flag.
    The reason: that env var is set during the reset script's seeding
    process but is NOT propagated into the runtime api/worker containers,
    so an ``is_enabled()`` gate here was a silent no-op in production
    despite the seed-time swap to ollama being live. Observed 2026-05-12:
    cost records correctly attributed to ollama, ProviderModel rows seeded
    for qwen2.5:14b, but ``num_ctx`` never reached the runtime — Ollama
    auto-shrank the context window from native 32K → 4K under VRAM
    pressure and ~10% of LLM calls timed out at 300 s.

    When the model prefix indicates ollama, this forces a usable context
    window and caps output length:

    - ``num_ctx`` is set to ``LOCAL_OLLAMA_NUM_CTX_DEFAULT`` (16384) unless
      the caller already specified one. LiteLLM forwards top-level
      ``num_ctx`` into the Ollama ``/api/chat`` options payload, so this
      reaches the model loader and pins the actual KV-cache size — Ollama
      otherwise auto-shrinks the context to fit VRAM headroom (observed:
      32K → 4K on RTX 4070 Laptop 8 GB), which silently breaks every call
      that has a non-trivial prompt.

    - ``max_tokens`` is capped at ``LOCAL_OLLAMA_MAX_PREDICT_DEFAULT``
      (1024). With ``num_ctx=16384`` we MUST leave room for input tokens.
      Without this cap, the platform's default (``max_tokens=4096``) plus a
      full system prompt + ecosystem context + persona quickly overruns
      the context window.

    Idempotent. No-op when the model is NOT routed through ollama.
    Mutates AND returns the dict for convenience at call sites.
    """
    model = str(litellm_params.get("model") or "")
    if not (model.startswith("ollama_chat/") or model.startswith("ollama/")):
        return litellm_params

    num_ctx = get_ollama_num_ctx(model)
    max_predict = get_ollama_max_predict()

    # think=false: qwen3 (and other thinking-capable families) emit `<think>`
    # reasoning tokens into content/tool-calls by default — the exact failure
    # that broke onboarding parsing and made us pin qwen2.5. Force it off so the
    # response is clean. LiteLLM forwards top-level `think` into the ollama
    # payload (verified 2026-06-26: clean content + clean tool_calls). Gated on
    # the family so we never pass `think` to a model that doesn't support it.
    if _is_thinking_model(model) and "think" not in litellm_params:
        # Effort ("brain ladder"): big/galaxy request thinking by passing a
        # reasoning_effort; honor that here so qwen3 & friends actually reason on
        # those turns. Everything else keeps think=false so default responses stay
        # clean (the parsing failure this guard was added for).
        litellm_params["think"] = bool(litellm_params.get("reasoning_effort"))

    # num_ctx: only set if caller hasn't already. LiteLLM passes this
    # straight through into the ollama options payload. Heavy/reasoning model
    # gets the larger window (see get_ollama_num_ctx).
    if "num_ctx" not in litellm_params:
        litellm_params["num_ctx"] = num_ctx

    # max_tokens: cap, don't expand. If somebody's already passing in a
    # smaller value (e.g., a tight summarization call) we respect it.
    current_max = litellm_params.get("max_tokens")
    if current_max is None or current_max > max_predict:
        if current_max is not None:
            logger.info(
                "Local models mode: capping max_tokens %s -> %s for ollama call (model=%s)",
                current_max, max_predict, model,
            )
        litellm_params["max_tokens"] = max_predict

    return litellm_params


def get_ollama_embed_num_gpu() -> int:
    """GPU layer count for ollama EMBEDDING calls in local mode. Default 0 =
    CPU-only, so the embedder never competes with the GPU-resident chat model.
    Tunable via LF_LOCAL_MODELS_EMBED_NUM_GPU for larger-VRAM deployments."""
    raw = os.getenv("LF_LOCAL_MODELS_EMBED_NUM_GPU", "").strip()
    try:
        return int(raw) if raw else LOCAL_OLLAMA_EMBED_NUM_GPU_DEFAULT
    except ValueError:
        logger.warning(
            "Local models mode: invalid LF_LOCAL_MODELS_EMBED_NUM_GPU=%r; using default %d",
            raw, LOCAL_OLLAMA_EMBED_NUM_GPU_DEFAULT,
        )
        return LOCAL_OLLAMA_EMBED_NUM_GPU_DEFAULT


def get_ollama_embed_keep_alive() -> str:
    """keep_alive for ollama EMBEDDING calls — holds the (CPU) embedder warm so
    it isn't reloaded each call. Tunable via LF_LOCAL_MODELS_EMBED_KEEP_ALIVE
    ("-1" pins it resident forever)."""
    raw = os.getenv("LF_LOCAL_MODELS_EMBED_KEEP_ALIVE", "").strip()
    return raw or LOCAL_OLLAMA_EMBED_KEEP_ALIVE_DEFAULT


def apply_to_ollama_embedding_params(litellm_params: Dict[str, Any]) -> Dict[str, Any]:
    """Inject CPU-pin + keep-alive for ollama EMBEDDING calls.

    The embedding analogue of ``apply_to_litellm_params`` (which handles the
    chat path). Where the chat hook forces ``num_ctx`` / ``max_tokens`` /
    ``think``, the embedding hook carries the options that matter for a
    background embedder sharing a consumer GPU with an interactive chat model:

    - ``num_gpu`` (default 0) — run the embedder on CPU so it never evicts the
      GPU-resident chat model. LiteLLM forwards this top-level kwarg into the
      Ollama ``/api/embeddings`` options payload (verified: bge-m3 loads with
      ``size_vram=0`` next to a GPU-resident chat model).
    - ``keep_alive`` (default "30m") — keep the embedder warm between calls.

    Gated on the litellm ollama prefix (``ollama_chat/`` / ``ollama/``) — NOT on
    ``is_enabled()`` — for the same reason as ``apply_to_litellm_params``: the
    seed-time ``LF_LOCAL_MODELS_ENABLED`` flag is not propagated into the
    runtime api/worker containers, so a flag gate here would be a silent no-op
    even though the embedding call really is routing to Ollama.

    Idempotent; respects caller-supplied values. No-op for non-ollama models.
    Mutates AND returns the dict for convenience at call sites.
    """
    model = str(litellm_params.get("model") or "")
    if not (model.startswith("ollama_chat/") or model.startswith("ollama/")):
        return litellm_params

    if "num_gpu" not in litellm_params:
        litellm_params["num_gpu"] = get_ollama_embed_num_gpu()
    if "keep_alive" not in litellm_params:
        litellm_params["keep_alive"] = get_ollama_embed_keep_alive()

    return litellm_params


def apply_to_model_config(
    model_config: Optional[Dict[str, Any]], *, force: bool = False
) -> Dict[str, Any]:
    """Rewrite the seeded `ecosystem.model_config` for local-models mode.

    ``force=True`` applies the overlay regardless of the seed-time env gate —
    for RUNTIME callers (api/worker containers, where ``is_enabled()`` is
    always False by design) that have already established local mode via
    ``is_local_mode_active(db)``. Prefer ``capture_model_config_write()``,
    which combines both signals.
    """
    if not (force or is_enabled()):
        return model_config if isinstance(model_config, dict) else {}

    base = dict(model_config) if isinstance(model_config, dict) else {}
    overrides = get_local_model_overrides()

    for capability, override in overrides.items():
        existing = base.get(capability) if isinstance(base.get(capability), dict) else {}
        # Preserve auxiliary keys (e.g. `dimensions` on embedding) but force
        # provider+model to the local pick. Critically, DROP any cascade-shape
        # keys (`primary`/`fallbacks`) and the stale flat `provider`/`model`
        # from the seeded config first. The platform's steady-state
        # model_config is the cascade shape (`{primary, fallbacks}`), and BOTH
        # `resolve_text_generation_provider_model` and the unified resolver's
        # `resolve_with_fallbacks` PREFER `primary` over a flat
        # provider/model. Merging the flat local override on top of the
        # cascade (the previous `{**existing, **override}`) left a stale
        # `primary` pointing at the now-unreachable cloud provider, so the
        # workflow pre-flight check and the agent's own LLM resolution both
        # routed there — the agent turn called a dead provider and returned
        # empty content even though Ollama was healthy and selected by
        # `default_providers`.
        aux = {
            k: v
            for k, v in existing.items()
            if k not in ("primary", "fallbacks", "provider", "model")
        }
        base[capability] = {**aux, **override}

    for capability in DROPPED_CAPABILITIES:
        base.pop(capability, None)

    # GPU gate: if image_generation wasn't routed local (no GPU — see
    # get_local_model_overrides), drop it from the config so the capability
    # resolves to "unavailable". Otherwise it would keep the seeded cloud
    # provider (401 with no key in local-only mode) or point at a CPU engine that
    # can't perform. With it absent, nothing attempts (or hangs on) image gen.
    if "image_generation" not in overrides:
        base.pop("image_generation", None)

    logger.info(
        "Local models mode: model_config swapped to ollama (%s); dropped %d unservicable capabilities",
        ", ".join(f"{k}={v['model']}" for k, v in overrides.items()),
        len(DROPPED_CAPABILITIES),
    )
    return base


def capture_model_config_write(
    db: Optional[Session], model_config: Optional[Dict[str, Any]]
) -> Dict[str, Any]:
    """Write-spine hook: overlay an INCOMING model_config when local mode applies.

    The entity-management write spine (EcosystemService and friends) derives
    ``capability_models`` strings from whatever ``model_config`` a caller
    hands it. On a local-models stack, a caller holding raw YAML/cloud config
    (a post-seed enrichment pass, a REST/MCP update, an import) would
    re-poison the routing layers with cloud rows — observed 2026-07-03 as the
    admin ecosystem's ``capability_models.embedding`` reverting to
    ``openrouter:qwen/qwen3-embedding-8b`` on a bge-m3 stack, opening the
    openrouter circuit breaker and stalling the work queue.

    This helper is the single choke point for those writes. It applies the
    overlay when EITHER signal says local mode:

    - ``is_enabled()`` — the seed-time env flag (seed subprocess), or
    - ``is_local_mode_active(db)`` — the persisted runtime marker readable
      from api/worker containers.

    Passthrough (unchanged dict) when neither applies. Idempotent — config
    already overlaid comes out identical.
    """
    if not isinstance(model_config, dict):
        return {}
    if is_enabled():
        return apply_to_model_config(model_config)
    if is_local_mode_active(db):
        return apply_to_model_config(model_config, force=True)
    return model_config


def apply_to_settings(
    settings: Optional[Dict[str, Any]], *, force: bool = False
) -> Dict[str, Any]:
    """
    Rewrite EVERY model-routing layer in `ecosystem.settings` for local-models
    mode, not just `model_config`.

    The platform's UnifiedModelResolver consults FOUR layers in priority order:

      1. agent.settings.model_config[capability]
      2. ecosystem.settings.default_providers[capability]
      3. ecosystem.settings.capability_models[capability]   ('provider:model' string)
      4. ecosystem.settings.default_models                  (legacy 'chat'/'embedding')

    The original overlay only patched (1)/equivalent at the ecosystem level.
    Anything left in (2)/(3)/(4) — admin's seeded openrouter values — won wins
    the cascade and re-routed traffic back to the cloud, defeating local mode
    and (worse) keeping OpenRouter credit drain on for memory recall.

    This function is the single update point for ALL layers. No-op when off.
    ``force=True`` bypasses the seed-time env gate for runtime callers that
    established local mode via ``is_local_mode_active(db)`` (e.g. repairing a
    row that a post-seed writer re-poisoned with cloud models).
    """
    if not (force or is_enabled()):
        return settings if isinstance(settings, dict) else {}

    s = dict(settings) if isinstance(settings, dict) else {}
    overrides = get_local_model_overrides()
    # image_generation is GPU-gated: when it's absent from overrides (no GPU),
    # treat it like a DROPPED capability across every routing layer so it resolves
    # to "unavailable" instead of falling back to the seeded cloud provider.
    dropped = tuple(DROPPED_CAPABILITIES) + (
        () if "image_generation" in overrides else ("image_generation",)
    )

    # Layer A: model_config (capability → {provider, model} dict)
    s["model_config"] = apply_to_model_config(s.get("model_config"), force=force)

    # Layer B: capability_models (capability → 'provider:model' string)
    cap_models = dict(s.get("capability_models") or {})
    for capability, override in overrides.items():
        cap_models[capability] = f"{override['provider']}:{override['model']}"
    # Image analysis maps to vision in local mode (the vision model does both)
    if "vision_analysis" in overrides:
        cap_models["image_analysis"] = cap_models["vision_analysis"]
    for capability in dropped:
        cap_models[capability] = "disabled:none"
    s["capability_models"] = cap_models

    # Layer C: default_providers (capability → bare provider name)
    default_providers = dict(s.get("default_providers") or {})
    for capability, override in overrides.items():
        default_providers[capability] = override["provider"]
    for capability in dropped:
        default_providers[capability] = "disabled"
    s["default_providers"] = default_providers

    # Layer D: default_models (legacy 'chat'/'embedding'/'llm_provider')
    default_models = dict(s.get("default_models") or {})
    text = overrides.get("text_generation", {})
    if text:
        default_models["chat"] = f"{text['provider']}:{text['model']}"
        default_models["llm_provider"] = text["provider"]
    # Embedding used to be hardcoded "disabled:none" here because the
    # schema couldn't hold non-1536 vectors. Phase 0 of the embedding-
    # launch architecture (alembic e7d4c1a8b2f3) added per-dim columns,
    # so we now point this at the local embedding model (default ollama:bge-m3,
    # 1024 dim).
    embed_override = overrides.get("embedding")
    if embed_override:
        default_models["embedding"] = f"{embed_override['provider']}:{embed_override['model']}"
    else:
        default_models["embedding"] = "disabled:none"
    s["default_models"] = default_models

    # Voice bridge: point the LiveKit + sidecar TTS/STT paths at LocalAI in local
    # mode. voice_config is a separate config surface from the model-routing
    # layers above (the voice paths read tts_plugin/stt_plugin + base_url from
    # it), so it needs its own rewrite. See apply_to_voice_config.
    s["voice_config"] = apply_to_voice_config(s)

    logger.info(
        "Local models mode: rewrote model_config + capability_models + "
        "default_providers + default_models + voice_config on ecosystem settings"
    )
    return s


def apply_to_voice_config(settings: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Rewrite ``ecosystem.settings['voice_config']`` for local-models mode.

    Bridges the local audio overlay to the actual voice paths. Both the
    livekit-agents worker and the voice sidecar read ``tts_plugin``/``stt_plugin``
    + ``base_url`` from voice_config to drive the OpenAI-compatible plugins
    against LocalAI. base_url is plain, non-secret config (LocalAI ignores the
    api key), so this needs no credential-endpoint surgery.

    Cloud fields (``default_voice_id`` = ElevenLabs) are preserved untouched so
    the prod path is unaffected — local mode simply doesn't use them. No-op
    (returns the existing voice_config) when local mode is off.
    """
    existing: Dict[str, Any] = {}
    if isinstance(settings, dict) and isinstance(settings.get("voice_config"), dict):
        existing = dict(settings["voice_config"])
    if not is_enabled():
        return existing

    overrides = get_local_model_overrides()
    tts_model = overrides.get("audio_generation", {}).get("model") or DEFAULT_LOCAL_AUDIO_TTS_MODEL
    stt_model = overrides.get("audio_transcription", {}).get("model") or DEFAULT_LOCAL_AUDIO_STT_MODEL

    existing.update({
        "enabled": True,
        "stt_plugin": "openai_compatible",
        "stt_model": stt_model,
        "tts_plugin": "openai_compatible",
        "tts_model": tts_model,
        # OpenAI-client base_url for the voice paths -> LocalAI. For a Piper
        # voice the model *is* the voice, so no separate `voice` is needed.
        "base_url": get_voice_endpoint(),
    })
    return existing


def apply_to_agent(
    agent_provider: Optional[str],
    agent_model: Optional[str],
) -> Tuple[Optional[str], Optional[str]]:
    """Force-clear an agent's explicit provider+model so the cascade applies."""
    if not is_enabled():
        return agent_provider, agent_model
    return None, None


def clear_vector_provider_embeddings(db: Session) -> int:
    """Force every ``ecosystem_vector_providers`` row to ``disabled:none``.

    The local-models overlay re-routes embeddings via
    ``ecosystem.settings`` (``model_config`` / ``capability_models`` /
    ``default_providers`` / ``default_models``), but
    ``ecosystem_vector_providers.embedding_model`` is a *separate* table
    seeded by ``modules.seed_vector_db.seed_vector_db_providers`` from the
    YAML model_config *before* the final overlay re-apply runs in
    ``yaml_seeder.seed_all``. The admin ecosystem ends up with
    ``openrouter:qwen/qwen3-embedding-8b`` baked in, which then drives
    real OpenRouter embedding calls (and tripped the provider circuit
    breaker 16 times in a 20-minute window).

    Idempotent. No-op when local mode is off. Returns count of rows touched.
    """
    if not is_enabled():
        return 0

    try:
        from modules.models import EcosystemVectorProvider
    except Exception:
        logger.exception("Local models mode: failed to import EcosystemVectorProvider")
        return 0

    touched = 0
    try:
        rows = (
            db.query(EcosystemVectorProvider)
            .filter(EcosystemVectorProvider.embedding_model != "disabled:none")
            .all()
        )
        for row in rows:
            row.embedding_model = "disabled:none"
            touched += 1
        if touched:
            db.commit()
            logger.info(
                "Local models mode: cleared embedding_model on %d ecosystem_vector_provider rows",
                touched,
            )
    except Exception:
        logger.exception("Local models mode: failed to clear vector-provider embeddings")
        try:
            db.rollback()
        except Exception:
            pass
    return touched


# Heavy agents (broad tool surface / large prompts) that should run on the
# reasoning tier locally rather than the standard model — env-extendable via
# LF_LOCAL_MODELS_HEAVY_AGENT_SLUGS (comma-separated). `admin` is the proven
# case (its tool surface overflows the standard model's context and returns
# empty replies).
DEFAULT_HEAVY_AGENT_SLUGS: Tuple[str, ...] = ("admin",)


def _heavy_agent_slugs() -> set:
    extra = (os.getenv("LF_LOCAL_MODELS_HEAVY_AGENT_SLUGS", "") or "").strip()
    slugs = set(DEFAULT_HEAVY_AGENT_SLUGS)
    if extra:
        slugs |= {s.strip() for s in extra.split(",") if s.strip()}
    return slugs


def _ollama_model_available(model: str) -> bool:
    """Whether an ollama tag is pulled on the host (best-effort; False on any error)."""
    import json as _json
    import urllib.request
    base = (os.getenv("LF_LOCAL_MODELS_OLLAMA_ENDPOINT", "") or "http://host.docker.internal:11434").rstrip("/")
    want = _strip_ollama_prefix(str(model))
    try:
        with urllib.request.urlopen(base + "/api/tags", timeout=5) as resp:  # noqa: S310
            data = _json.loads(resp.read() or b"{}")
        names = {str(m.get("name", "")) for m in data.get("models", [])}
        return want in names or (want + ":latest") in names
    except Exception:
        return False


def assign_agent_local_models(db: Session) -> int:
    """Assign each agent its local-tier model so per-agent sizing survives the
    seed (replaces the old flat clear-all).

    - Heavy agents (``_heavy_agent_slugs()``) are pinned to the reasoning-tier
      model **when it is pulled** — so admin's tool-heavy prompt gets the larger
      model + context instead of overflowing the standard one. When the
      reasoning model is NOT available, they fall back to the standard model
      (null pin → ecosystem cascade) so the stack stays runnable without the
      ~18 GB download.
    - Every other agent is nulled, falling through to the ecosystem's standard
      local model (the prior behavior — and the reason this runs: later seed
      steps can re-stamp a cloud provider/model that 401s in local mode).

    Also strips any per-agent ``settings.model_config``. Idempotent; no-op when
    local mode is off. Returns the number of agents touched.
    """
    if not is_enabled():
        return 0
    try:
        from modules.models import Agent
    except Exception:
        logger.exception("Local models mode: failed to import Agent")
        return 0

    heavy = _heavy_agent_slugs()
    reasoning_model = _reasoning_model_tag()
    reasoning_available = _ollama_model_available(reasoning_model)
    pinned_heavy = 0
    touched = 0
    try:
        for agent in db.query(Agent).all():
            changed = False
            is_heavy = (agent.slug in heavy) and reasoning_available
            if is_heavy:
                if agent.provider != "ollama" or agent.model != reasoning_model:
                    agent.provider = "ollama"
                    agent.model = reasoning_model
                    changed = True
                    pinned_heavy += 1
            elif agent.provider or agent.model:
                agent.provider = None
                agent.model = None
                changed = True
            settings = agent.settings if isinstance(agent.settings, dict) else None
            if settings and settings.get("model_config"):
                agent.settings = {k: v for k, v in settings.items() if k != "model_config"}
                changed = True
            if changed:
                touched += 1
        if touched:
            db.commit()
            logger.info(
                "Local models mode: assigned local-tier models on %d agent(s); "
                "pinned %d heavy agent(s) to reasoning model %r (available=%s)",
                touched, pinned_heavy, reasoning_model, reasoning_available,
            )
        if heavy and not reasoning_available:
            logger.warning(
                "Local models mode: reasoning model %r not pulled — heavy agents "
                "(%s) fall back to the standard model. `ollama pull %s` to enable "
                "the heavy tier.", reasoning_model, sorted(heavy), reasoning_model,
            )
    except Exception:
        logger.exception("Local models mode: failed to assign agent local models")
        try:
            db.rollback()
        except Exception:
            pass
    return touched


# Back-compat alias: the seed flow historically called this the "clear" sweep.
clear_agent_explicit_models = assign_agent_local_models


def ensure_local_provider_models(db: Session) -> int:
    """
    Seed (or update) `ProviderModel` rows for the Ollama models the overlay
    targets. Without these rows, `prompt_budget._get_model_context_window_dynamic`
    falls back to ~8K context, which collapses the usable prompt budget to
    ~4K and silently truncates the system prompt — losing tool definitions,
    memory recall, and a chunk of the agent's identity.

    Idempotent: upserts by (provider, model_id). No-op when local mode off.

    Returns the number of rows touched.
    """
    if not is_enabled():
        return 0

    try:
        from modules.models import ProviderModel
    except Exception:
        logger.exception("Local models mode: failed to import ProviderModel")
        return 0

    # Verified May 2026 against the Ollama library + a typical 8 GB VRAM
    # workstation. Context-window values intentionally undersell the
    # models' native capacity to match what Ollama can actually allocate
    # alongside a partially-CPU-offloaded model — the seeded value drives
    # `prompt_budget`, and lying about it (e.g. claiming 32K when Ollama
    # auto-shrinks to 4K under VRAM pressure) lets the prompt assembler
    # cram 30K-token inputs into a context the model can't accept, which
    # is how 100 % of onboarding calls timed out on 2026-05-12.
    #
    # The runtime forces `num_ctx` via `apply_to_litellm_params` to match
    # these values; both layers MUST stay in sync.
    #
    # - qwen2.5:7b  — native 32K, fully GPU-resident at the 16K we force.
    #                 Function calling, no native vision, no reasoning-token
    #                 leakage (qwen2.5 family; replaced qwen3:8b which
    #                 emitted `<think>...` content).
    # - gemma3:4b   — native 128K, fits fully in 6–8 GB VRAM so we can
    #                 ride closer to the native window. Capping at 16K
    #                 keeps the KV-cache cost manageable for vision frames.
    overrides = get_local_model_overrides()
    text_model = overrides["text_generation"]["model"]
    vision_model = overrides["vision_analysis"]["model"]
    qwen_ctx = get_ollama_num_ctx()
    qwen_max_out = get_ollama_max_predict()

    def _family(tag: str) -> str:
        # "qwen2.5:7b" -> "qwen2.5"; "llama3.1:8b" -> "llama3.1"
        return tag.split(":", 1)[0]

    # Text model: the agents' primary tool-calling brain. Context window
    # matches the num_ctx the runtime forces via apply_to_litellm_params
    # (see get_ollama_num_ctx); both layers MUST stay in sync so prompt_budget
    # never overfills what Ollama will actually allocate.
    seeds = [
        dict(
            provider="ollama", model_name=text_model, model_id=text_model,
            display_name=f"{text_model} (Ollama, local mode)", model_family=_family(text_model),
            supports_function_calling=True, supports_streaming=True, supports_vision=False,
            context_window=qwen_ctx, max_input_tokens=max(qwen_ctx - qwen_max_out, 1024),
            max_output_tokens=qwen_max_out,
            input_price_per_1m_tokens=0.0, output_price_per_1m_tokens=0.0, currency="USD",
            is_available=True, data_source="local_models_overlay",
        ),
    ]
    # Vision model — only a distinct row when it differs from the text model
    # (a multimodal tag can serve both, in which case the text row already
    # covers it and we don't want a duplicate (provider, model_id) upsert that
    # flips supports_function_calling off).
    if vision_model and vision_model != text_model:
        seeds.append(dict(
            provider="ollama", model_name=vision_model, model_id=vision_model,
            display_name=f"{vision_model} (Ollama, local mode)", model_family=_family(vision_model),
            supports_function_calling=False, supports_streaming=True, supports_vision=True,
            context_window=16384, max_input_tokens=15360, max_output_tokens=1024,
            input_price_per_1m_tokens=0.0, output_price_per_1m_tokens=0.0, currency="USD",
            is_available=True, data_source="local_models_overlay",
        ))
    # Image generation model — host-side OpenAI-compatible engine (LocalAI).
    # Token fields are irrelevant for diffusion; the row exists so the overlay
    # marks local mode active (data_source) and the cost spine treats local
    # generation as free ($0 pricing).
    image_model = overrides.get("image_generation", {}).get("model")
    if image_model:
        seeds.append(dict(
            provider="openai_compatible", model_name=image_model, model_id=image_model,
            display_name=f"{image_model} (LocalAI, local mode)", model_family=_family(image_model),
            supports_function_calling=False, supports_streaming=False, supports_vision=False,
            context_window=4096, max_input_tokens=4096, max_output_tokens=1,
            input_price_per_1m_tokens=0.0, output_price_per_1m_tokens=0.0, currency="USD",
            is_available=True, data_source="local_models_overlay",
        ))

    # Voice models — host-side OpenAI-compatible engine (LocalAI): Piper TTS +
    # Whisper STT. Token fields are irrelevant for audio; the rows exist so the
    # overlay marks local mode active and the cost spine treats voice as free.
    for cap in ("audio_generation", "audio_transcription"):
        audio_model = overrides.get(cap, {}).get("model")
        if not audio_model:
            continue
        label = "TTS" if cap == "audio_generation" else "STT"
        seeds.append(dict(
            provider="openai_compatible", model_name=audio_model, model_id=audio_model,
            display_name=f"{audio_model} (LocalAI {label}, local mode)", model_family=_family(audio_model),
            supports_function_calling=False, supports_streaming=False, supports_vision=False,
            context_window=4096, max_input_tokens=4096, max_output_tokens=1,
            input_price_per_1m_tokens=0.0, output_price_per_1m_tokens=0.0, currency="USD",
            is_available=True, data_source="local_models_overlay",
        ))

    touched = 0
    try:
        for s in seeds:
            existing = (
                db.query(ProviderModel)
                .filter_by(provider=s["provider"], model_id=s["model_id"])
                .first()
            )
            if existing:
                for k, v in s.items():
                    setattr(existing, k, v)
            else:
                db.add(ProviderModel(**s))
            touched += 1
        db.commit()
        logger.info(
            "Local models mode: upserted %d ProviderModel rows for ollama (%s)",
            touched,
            ", ".join(s["model_id"] for s in seeds),
        )
    except Exception:
        logger.exception("Local models mode: failed to seed ProviderModel rows")
        try:
            db.rollback()
        except Exception:
            pass
    return touched


def ensure_ollama_provider_credential(db: Session, ecosystem_id: int) -> bool:
    """
    Upsert the Ollama provider credential on the given ecosystem so the
    provider factory's `custom_endpoint` lookup resolves to the host.

    Ollama needs no API key, but the row must exist for the credential
    cascade and provider-factory contracts to find an endpoint. Imported
    lazily so smoke-test paths that exercise just the overlay logic don't
    pull SQLAlchemy.
    """
    if not is_enabled():
        return False

    try:
        from modules.ecosystem_api_keys import EcosystemAPIKeyManager
    except Exception:
        logger.exception("Local models mode: failed to import EcosystemAPIKeyManager")
        return False

    endpoint = get_endpoint()
    try:
        success = EcosystemAPIKeyManager.set_api_key(
            db=db,
            ecosystem_id=ecosystem_id,
            provider="ollama",
            api_key="not-required",
            custom_endpoint=endpoint,
        )
        if success:
            logger.info(
                "Local models mode: registered ollama provider for ecosystem %s at %s",
                ecosystem_id,
                endpoint,
            )
        else:
            logger.warning(
                "Local models mode: failed to register ollama provider for ecosystem %s",
                ecosystem_id,
            )
        return bool(success)
    except Exception:
        logger.exception(
            "Local models mode: error registering ollama provider for ecosystem %s",
            ecosystem_id,
        )
        return False


def ensure_local_image_provider_credential(db: Session, ecosystem_id: int) -> bool:
    """
    Upsert the local image engine (OpenAI-compatible) provider credential so
    the provider factory's `custom_endpoint` lookup resolves to the host-side
    engine (e.g. LocalAI), mirroring ``ensure_ollama_provider_credential``.

    The engine is usually keyless; the row exists so the credential cascade
    and the resolver's `custom_endpoint -> api_base` mapping find an endpoint.
    No-op when local mode is off.
    """
    if not is_enabled():
        return False

    try:
        from modules.ecosystem_api_keys import EcosystemAPIKeyManager
    except Exception:
        logger.exception("Local models mode: failed to import EcosystemAPIKeyManager")
        return False

    endpoint = get_image_endpoint()
    try:
        success = EcosystemAPIKeyManager.set_api_key(
            db=db,
            ecosystem_id=ecosystem_id,
            provider="openai_compatible",
            api_key="not-required",
            custom_endpoint=endpoint,
        )
        if success:
            logger.info(
                "Local models mode: registered openai_compatible image provider for ecosystem %s at %s",
                ecosystem_id,
                endpoint,
            )
        else:
            logger.warning(
                "Local models mode: failed to register openai_compatible image provider for ecosystem %s",
                ecosystem_id,
            )
        return bool(success)
    except Exception:
        logger.exception(
            "Local models mode: error registering openai_compatible image provider for ecosystem %s",
            ecosystem_id,
        )
        return False
