# Unified Budget-Aware Prompt Assembly

**Status:** Design + Phase 1 in progress
**Author:** platform
**Origin:** A local-mode error audit (2026-06-28) surfaced a recurring
`ContextWindowExceeded` refusal — agent 8's "ecosystem evaluation" built a
16,724-token prompt that overflowed qwen3:8b's 16,384 window. That single
symptom traced to a structural gap that has existed (unnoticed) for a long
time.

---

## 1. The problem (bigger than one prompt)

LaborForge has **one** budget-aware prompt assembler — `PromptBudgetManager` +
`UnifiedPromptBuilder` — and it is wired into **exactly one** path: the agent
**chat turn** (`conversations/graph_executor.py` → `graph_factory.py`). That
path resolves the model's real context window, reserves output headroom, caps
the tool surface (`_cap_local_tool_grant`), and truncates sections to fit.

**Every other LLM call builds its prompt ad-hoc with no window-fitting at
all.** A read-only audit found ~20 such paths. The highest-risk inject large,
unbounded, *variable* content into a small fixed template:

| Path | Injects | On overflow |
|---|---|---|
| `agent_onboarding_service._llm_evaluate_ecosystem` | full ecosystem settings dump + up to 10 agent personas | refuse → heuristic fallback (the 16,724 incident) |
| `conversations/memory_extractor._extract_with_llm` | full conversation history | refuse → empty extraction |
| `memory/write_classifier._classify_llm` | up to 10 candidate memory blocks (unbounded) | refuse → classify INDEPENDENT |
| `services/social_room_service._dispatch_governed_social_response` | full recent conversation context | refuse → event marked failed |
| `services/forum_room_engagement_service.engage_for_event` | 8 recent posts (unbounded per-post) | refuse → event failed |
| `services/reranker_service.LLMRerankerProvider.rerank` | query + N full doc chunks | refuse → fall back to BM25 |
| `services/hierarchical_summarization_service` | compounding chunk/section/doc summaries | implicit |
| `services/query_expansion` / `query_decomposition` | raw user query | refuse → original query |
| `evals/persona_judge`, `evals/judge` | persona + instructions + message (partial caps) | refuse → error dict |
| …~10 more (ontology extraction, oversight review, command catalog, avatar self-design, integrity classifiers, visibility classifier) | varies | varies |

Two properties make this invisible and corrosive:

1. **Every ad-hoc path "fails" via a silent graceful fallback** (return empty,
   use a heuristic, drop to BM25). The platform keeps running, so nobody
   notices the LLM step is being skipped — the capability silently degrades to
   its non-LLM shadow. (Cost attribution is fine; *quality* is not.)

2. **The only backstop is refuse-only, and it has a hole.** The guardrail
   (`providers/llm_guardrails.py`, `MODEL_CONTEXT_UTILIZATION_LIMIT=0.90`)
   *raises* `ContextWindowExceeded` — it never trims. It runs in
   `LiteLLMUnifiedProvider.chat()`, but the LangGraph `ChatLiteLLM` path calls
   `litellm.completion()` directly and **bypasses it**. So the platform's
   prompt-size safety net is both reactive (refuse, don't fit) and incompletely
   wired.

### Is "the budget" a meaningful number?

The context window is a hard physical constraint — yes, real. But a *single*
budget number is the wrong abstraction:

- The meaningful budget is **per (model × agent × task)**: qwen3:8b = 16K local
  vs a cloud model at 200K–1M; admin's ~830-tool surface vs a focused agent;
  RAG-heavy vs memory-heavy work. The platform already resolves the window
  per-model (`_get_model_context_window_dynamic`, 6-strategy chain) — that part
  is right.
- The 90% threshold is a **backstop heuristic**, not a plan. A plan *targets*
  `window − output_reserve − margin` and **fits before the call**.
- **Platform ambition scales prompts UP; local models cap the window DOWN — the
  budget is where that tension lands.** More agents, capabilities, tools,
  memory, bigger ecosystems = bigger prompts. Invisible at 1M cloud tokens; a
  wall at 16K local. The budget isn't a target to hit — it's the surface where
  "how much capability can this model host" gets decided.

So: the budget should be (a) **fit to**, not refused at, and (b) a
**capability-availability input**, not just a render-time check.

---

## 2. Current-state map

```
                         ┌─────────────────────────────────────────┐
  AGENT CHAT TURN ───────▶ UnifiedPromptBuilder (chat-state aware)  │
  (graph_executor)       │   → PromptBudgetManager.enforce_budget   │ BUDGET-AWARE
                         │   → _cap_local_tool_grant (Ollama only)  │ (1 path)
                         └─────────────────────────────────────────┘
                                          │
   ~20 AD-HOC PATHS ──────────────────────┼──── (no window-fitting) ──┐
   (eval, summarize, classify,            │                           │
    rerank, engage, extract, …)           ▼                           ▼
                                  litellm.completion ────▶  llm_guardrails
                                  (ChatLiteLLM bypasses ──X    (refuse-only,
                                   the guardrail)              0.90 ceiling)
```

**Reusable today (no chat coupling):** `PromptBudgetManager` constructor +
`context_window` resolution (`_get_model_context_window_dynamic`),
`TokenCounter.count_tokens` / `truncate_to_token_limit`,
`_scale_config_for_context_window`, `enforce_budget(**sections)` (per-section
caps; protected set never truncated).

**Chat-entangled (stays in `UnifiedPromptBuilder`):** memory semantic search
(needs `user_message`), state introspection (scratchpad/todos/mode/errors),
modality/interaction detection (reads `conversation_metadata`).

**Capability-gating spine:** `EffectiveToolState` (granted/available/usable),
`compute_effective_tool_policy`, and `_cap_local_tool_grant` — the last is the
*existing proof that budget can drive capability*, but it is **Ollama-only**
and hardcoded at 15% of `num_ctx`.

---

## 3. Target architecture (three layers)

**Layer 1 — a shared fitter primitive (this PR).**
Extract a standalone, chat-free helper that any path can call:

```
fit_to_budget(variable_text, *, fixed_overhead_text, model, provider,
              ecosystem_id, db, output_reserve) -> FitResult
```

It reuses `PromptBudgetManager`'s window resolution + `TokenCounter`, computes
`available = window − output_reserve − overhead − margin`, truncates
`variable_text` to fit, and returns `{text, truncated, fit, available_tokens,
reason}`. When even the fixed overhead doesn't fit (`available <= 0`) it returns
`fit=False` with a machine-readable reason — a **capability signal**, not a
silent empty string. Latency-free (counting + slicing), no network.

This is deliberately simpler than the full 22-section model: the high-risk
ad-hoc paths inject *one* big variable blob (history, settings dump, candidate
list, doc chunks) into a small template — `fit_to_budget` is the right shape for
them. Multi-section callers can still use `PromptBudgetManager.enforce_budget`.

**Layer 2 — route the ad-hoc paths through it (this PR starts; rest phased).**
Each path declares its variable blob + fixed template and fits before the call.
Order by risk: ecosystem-eval (confirmed incident) → memory_extractor /
write_classifier → social/forum engagement → reranker → the rest. The "fail"
mode changes from *silent skip* to *fit-and-run with a truncation note* (and,
where truncation is unacceptable, an explicit degraded result the caller can
surface).

**Layer 3 — budget as a capability-gating input (phased, design only here).**
Three seams (from the audit) turn the refuse-backstop into proactive gating:
1. **Generalize `_cap_local_tool_grant`** beyond Ollama — drive it from the
   resolved window (any provider), so the tool surface is capped *before*
   assembly on any constrained model.
2. **Budget-aware `fallback_to_all`** in `compute_effective_tool_policy` — when
   "all tools" can't fit the window, demote to a fitted allowlist.
3. **`EffectiveToolState.degraded_reason`** — mark tools dropped for budget (vs
   server-down) so the prompt/toolbox can say "available but too large for this
   context; search to load on demand" instead of silently hiding them.

And **close the guardrail hole**: ensure the context check runs on the
LangGraph `ChatLiteLLM` path too (today it bypasses `llm_guardrails`), and let
the guardrail's refusal carry the capability signal rather than a bare raise.

---

## 4. Phased plan

| Phase | Scope | Risk | Status |
|---|---|---|---|
| **1** | Shared `fit_to_budget` primitive + tests (additive, no behavior change) | Low | **this PR** |
| **2a** | Apply to `_llm_evaluate_ecosystem` (the confirmed 16,724 incident) | Low (1 path) | **this PR** |
| **2b** | Apply to memory_extractor + write_classifier (well-contained) | Low | this PR if clean, else next |
| **2c** | social/forum engagement, reranker, summarization, query expand/decompose | Medium | follow-up |
| **3a** | Generalize `_cap_local_tool_grant` to all providers (Seam #1) | Medium | follow-up |
| **3b** | Budget-aware `fallback_to_all` + `degraded_reason` (Seams #2/#3) | Medium | follow-up |
| **3c** | Wire the guardrail onto the LangGraph path; refusal → capability signal | Medium | follow-up |
| **4** | (optional) Refactor the chat path to consume the shared primitive (dedupe) | Higher | later |

**Non-goals / guardrails for this work:**
- Do **not** refactor `UnifiedPromptBuilder` / the chat turn in early phases —
  it works; touching it is high-risk. The shared primitive is *additive*.
- No invented numeric defaults: caps derive from the resolved model window +
  cascading-config (`prompt_runtime.*`), never hardcoded magic numbers.
- Truncation must be **observable** — every fit that drops content logs it and
  (where the caller has a result shape) flags `truncated=true`, so silent skips
  become visible.

---

## 5. What this PR delivers

- This design doc.
- Layer 1: `fit_to_budget` (+ unit tests) — the reusable primitive.
- Layer 2a: `_llm_evaluate_ecosystem` routed through it — the confirmed
  overflow path now fits qwen3:8b's window instead of refusing + falling back.
- (2b if clean.)

Everything else is laid out above as sequenced follow-ups, each its own PR.
