# Local Ollama profile + concurrent local stacks

Two related capabilities for running LaborForge cheaply on a laptop:

1. **`local_ollama`** — the leanest fully-local reset profile: a minimal stack
   with every agent pointed at a host Ollama instance, zero cloud credits.
2. **`lf instance`** — run *more than one* local stack at the same time, each
   isolated on its own compose project and host-port offset, without colliding
   with your primary dev stack.

---

## 1. The `local_ollama` minimal profile

```bash
# Pull the text / tool-calling model into your host Ollama first. The default is
# qwen3:8b — fully VRAM-resident on an 8 GB GPU (fast), and clean: the qwen3
# `<think>` leakage is now forced off (`think=false`) on every ollama call.
ollama pull qwen3:8b

# Then reset the primary stack into local-Ollama minimal mode:
lf reset --profile local_ollama
```

What it does (all inherited from `minimal` unless noted):

- **Every agent runs on host Ollama** (`UseLocalModels`), reached at
  `http://host.docker.internal:11434` from inside Docker. A host-side
  reachability + models-pulled **pre-flight** runs before any destructive
  action — it checks only the model(s) the profile will actually use (just the
  text model, since vision is off), so a minimal stack needs **one** `ollama
  pull`.
- **Admin ecosystem only**, ~1 lean MCP set (`LABORFORGE_ENV=minimal`), no
  federation / social / vision / browser / voice / video / docs / RAG, no AI
  image generation.
- **Agents are marked consent-exempt** (`SKIP_AGENT_ONBOARDING`, non-prod only)
  so the seed completes without driving a slow local model through the LLM
  onboarding flow.

### Choosing a model (no hardcoding)

The model is **not** hardcoded. The overlay
([`modules/local_models_overlay.py`](../../modules/local_models_overlay.py))
reads `LF_LOCAL_MODELS_TEXT_MODEL` / `_BACKGROUND_MODEL` / `_REASONING_MODEL` /
`_VISION_MODEL` / `_EMBED_MODEL`, defaulting to a **tiered qwen3 family** so light
agents run a tight model and heavy agents get more room:

| Tier | Default | Used by |
|------|---------|---------|
| `text_generation` (standard) | `qwen3:8b` | most agents |
| `background_text_generation` (economy) | `qwen3:4b` | utility/focused agents |
| `reasoning` (heavy) | `qwen3:8b` | admin/orchestrators (8 GB-first — see overlay note) |
| `vision_analysis` | `gemma3:4b` | multimodal |
| `embedding` | `bge-m3` | memory / ontology / tool-discovery |

Override per-reset:

```bash
# Via a reset arg (chat/tool invocation):
lf reset  # -> reset tool with profile=local_ollama text_model=llama3.1:8b

# Or via env (honored by both the host pre-flight and the seeder):
LF_LOCAL_MODELS_TEXT_MODEL=llama3.1:8b lf reset --profile local_ollama
```

**Model recommendation (RTX 4070 laptop, 8 GB VRAM, June 2026):**

| Model | Why | Caveat |
|-------|-----|--------|
| `qwen3:8b` (default) | Fully VRAM-resident at the 16384 window → ~30–50 tok/s (snappy); strongest local tool-caller; `<think>` leakage forced off via `think=false`. | Reasoning model — relies on the `think=false` path (wired in `apply_to_litellm_params`). Verify clean output if you change that path. |
| `qwen2.5:14b` | Higher raw tool-calling quality. | **Does not fit 8 GB:** ~73% offloads to CPU RAM → single-digit tok/s and Ollama-runner stalls under the full agent prompt. Only sensible on ≥12–16 GB VRAM. |
| `qwen3:30b-a3b` | ≥16 GB upgrade for the heavy/reasoning tier (MoE, 3.3B-active). | Needs ≥16 GB; set `LF_LOCAL_MODELS_REASONING_MODEL` + a larger `_NUM_CTX`. |

Historical note: an earlier pin moved *off* qwen3 because it leaked `<think>`
tokens into content. That is resolved — `apply_to_litellm_params` forces
`think=false` on every ollama call (verified clean 2026-06-26) — so qwen3 is the
default again. If you ever see `<think>` in agent output, that path regressed.

---

## 2. Concurrent local stacks (`lf instance`)

Run a second (third, …) local stack next to your primary dev stack. Each
instance is a distinct docker compose **project** (`laborforge-<name>`) with a
uniform **host-port offset** (`index * 1000`), so nothing collides — containers,
host ports, named volumes, and the network are all project-scoped.

```bash
lf instance create scratch     # registers it; allocates the next offset (api 18000)
lf instance ls                 # dev (primary) + scratch, with ports + status
lf instance up scratch         # compose up on offset ports + migrate + seed (local_ollama)
#   -> reachable at http://localhost:18000 (api), http://localhost:18003 (frontend)
lf instance down scratch       # stop its containers
lf instance rm scratch         # tear down + forget
lf instance env scratch        # show the compose env (port offsets, BASE_URL)
```

`up` flags: `--profile <p>` (default `local_ollama`), `--text-model <tag>`,
`--no-seed`.

### How isolation works

The foundation is an **instance-parameterized dev compose**
([`docker/docker-compose.dev.yml`](../../docker/docker-compose.dev.yml)):

- **No fixed `container_name:` directives** — compose auto-names
  `<project>-<svc>-1`, so the `-p` project name fully separates containers.
- **Every published host port** is wrapped as `${LF_PORT_<base>:-<base>}`. With
  no env set, defaults apply (the primary stack is byte-identical to before).
  For a secondary, `lf instance` derives `LF_PORT_<base> = base + offset` by
  **parsing the live compose file** — drift-free, no hardcoded port list.

Every `lf instance` operation runs through `compose.Context` with the instance's
own `-p laborforge-<name>`, so it is **isolated by construction**: it can never
touch the primary `dev` stack, even on a bug. Named volumes and the network are
project-scoped automatically.

Each instance gets its own generated `INTERNAL_SERVICE_JWT_SECRET` (the one
dev-compose var with no built-in default), persisted in the registry at
`~/.laborforge/instances.json`. `APP_SECRET`/`AUTH_SECRET`/etc. fall back to the
shared dev defaults — fine for local dev (each instance has its own database).

### Sharing Ollama across instances

Run **one** Ollama on the host (`ollama serve`). Every instance reaches it at
`host.docker.internal:11434`, so the model loads into memory **once** no matter
how many stacks you run — the cheapest way to run several local instances.

### Prerequisite: sign packages on the primary first

Secondary instances share the repo's `imports/` tree (bind-mounted). Package
signatures are written there by a normal reset of the **primary** stack. Run a
normal `lf reset` once before bringing up instances so the signatures exist;
instances reuse them.

---

## Follow-ups (intentionally not in the MVP)

- **Worktree per instance.** Today every instance shares the current checkout
  (its compose bind-mounts the same source). `Instance.SourceRoot` already
  exists as the hook: a future mode would point each instance at its own git
  worktree so two **branches** can run concurrently. The registry schema already
  carries the field; the bring-up just needs to run compose from that
  `SourceRoot` instead of the current root.

- **`lf instance reset <name>` with full parity.** `lf instance up` does a lean
  bring-up (up → migrate → seed) via `compose.Context`. It deliberately skips
  the heavier reset steps (tenant snapshot, package signing, the pre-seed
  analyzer gate, consent convergence, local-coding-agent bootstrap) that
  [`reset.go`](../../cli/internal/tools/lifecycle/reset.go) performs. Giving
  instances that full parity means making `reset.go` instance-aware: it has ~28
  hardcoded `laborforge-dev-<svc>-1` `docker exec` targets and 6 compose-arg
  builders that omit `-p`. The safe way to do it is to **centralize every
  compose invocation through one `-p`-aware helper** (so completeness is
  structural, not per-call) and replace the literal container names with an
  instance resolver defaulting to the primary `dev` stack. That is its own PR —
  a miss would let a secondary reset operate on the primary stack, and it can't
  be end-to-end tested from a worktree.

- **Runtime reasoning-disable** for thinking models (e.g. `qwen3.6:9b`). The
  overlay's seed-time env doesn't propagate into the long-running api/worker
  containers (documented in `local_models_overlay.py`), so a `think:false`
  switch must be model-prefix-gated at runtime the way `num_ctx` already is —
  not env-gated. Until then, prefer a non-reasoning text model.
