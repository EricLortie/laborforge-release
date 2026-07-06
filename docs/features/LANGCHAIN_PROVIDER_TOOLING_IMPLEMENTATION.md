# Provider-Aware Chat, Tools, and Multi‑Tenant Orchestration (Implementation Plan)

## Objectives
- Unify chat/agent orchestration across heterogeneous providers while preserving provider-specific semantics (tool-calling vs ReAct, streaming vs invoke, parameter names, token limits).
- Make tool loading, execution, and monitoring dynamic, multi-tenant aware, and extensible (system/ecosystem/agent scope) with a custom tool builder.
- Keep LangChain at the core: prompts, agents, memory, tools, callbacks, streaming, and leverage advanced LangChain patterns.

## Guiding Principles
- **Capability-first selection**: detect provider+model capabilities at runtime; select function-calling or ReAct accordingly.
- **Provider-specific adapters**: never force OpenAI semantics; map to each provider’s native APIs and streaming formats.
- **Multi-tenant inheritance**: System → Ecosystem → Agent configuration cascade; no hardcoding; every decision honors tenant context.
- **Tooling-first architecture**: canonical naming, ecosystem-aware instantiation, typed I/O, analytics, safe error handling.
- **Progressive enhancement**: safe fallbacks for non-streaming providers; graceful degradation when capabilities/keys are missing.

## Affected/Relevant Modules
- Chat API: `modules/api/conversations.py`
- Agent core: `modules/langchain_agents.py`, `modules/langchain_core.py`
- Tools: `modules/langchain_tools.py`, `modules/tool_registry.py`, `modules/tool_registry_manager.py`
- Providers: `modules/providers/*`, factory `modules/providers/factory.py`
- Capabilities: `modules/capability_detector.py`
- Streaming: `modules/streaming/*`
- Multi-tenant: `modules/cascading_config.py`, `modules/ecosystem_api_keys.py`
- Logging/Cost: `modules/logging_utils.py`, `modules/cost_tracker.py`, `modules/pricing_manager.py`

---

## Phase -1 – Agent-to-Agent Test Conversations (New)
- Introduce agent-to-agent seeded test conversations (Admin Agent → Test Agents) instead of user → agent for post-boot checks.
- Prompts are literal and contextual: e.g., "The system has just come online. I am testing your <capability>." plus minimal technical instructions.
- Seed under admin ecosystem; conversations labeled as test data; expand to scheduled post-boot checks later.
- Frontend: add support for initiating and inspecting agent-to-agent test runs from an Admin panel (deferred to UI work).

Changes:
- Extend `modules/import_test_data.py` to optionally create seeded agent→agent conversations/messages.
- Add CSV rows for agent-to-agent tests in `imports/test_data` or reuse admin agents created in `imports/admin/agents.csv` with a new test CSV.

---

## Phase 0 – Prep and Impact Analysis
- Inventory active providers/models and their capabilities (tool calls, streaming, context, params).
- Lock in prompt variable names and runtime inputs for both tool-calling and ReAct:
  - Input key: `input`
  - ReAct: ensure `MessagesPlaceholder("agent_scratchpad")` and pass `agent_scratchpad=[]` at runtime.
- Identify and document where inputs/outputs are built and parsed.

Impact: primarily `langchain_agents.py`, provider wrappers, streaming adapters, and conversations API.

---

## Phase 1 – Invocation Semantics and Fallbacks (Required)
- ReAct inputs: always pass `{ "input": ..., "agent_scratchpad": [] }` on `agent_executor.stream()` and `invoke()`.
- Non-streaming fallback: when provider doesn’t stream, `invoke()` then chunkify text into SSE content chunks and emit `end`.
- SSE resilience: wrap provider streaming in try/except; on error emit `{type: "error"}` + `end`.

Changes:
- `modules/langchain_agents.py`: ensure ReAct inputs include `agent_scratchpad=[]`; keep function-calling inputs minimal.
- `modules/streaming/unified_manager.py`: add invoke fallback chunkification and consistent end/error signaling.

---

## Phase 2 – Provider Parameter Mapping and Headers (Required)
- Centralize mapping (e.g., `max_tokens` vs `max_new_tokens`, `top_p`/`top_k`, penalties) and per-provider defaults.
- Normalize headers/endpoints per provider; support ecosystem-level custom endpoints.

Changes:
- `modules/providers/*`: accept structured `ProviderParams`, map to native args/headers.
- `modules/providers/factory.py`: construct `ProviderParams` from `agent_config` + ecosystem overrides.

---

## Phase 3 – Token Counting and Context Limits (Required)
- Add `TokenBudgetManager` with provider-aware tokenization and max context enforcement:
  - OpenAI/OpenRouter: `tiktoken`
  - Anthropic/Gemini: native/heuristic estimators
  - HF/Ollama: heuristic or model tokenizer if available
- Pre-trim chat history, system and tool descriptions.

Changes:
- New: `modules/token_budget.py`
- Integrate in `modules/api/conversations.py` and `modules/langchain_agents.py` before prompt assembly/stream.

---

## Phase 4 – Capability-Driven Agent Selection (Refine)
- Use capability-first selection (tool/function & streaming) from `modules/capability_detector.py`.
- Refine OpenRouter using normalized flags in `modules/providers/openrouter.py` (e.g., `supports_function_calling`, `supports_streaming`).
- HF/Groq/Mistral (no native tools): remain ReAct with correct prompt + runtime inputs.

Changes: `modules/langchain_agents.py`, `modules/capability_detector.py`, `modules/providers/openrouter.py`.

---

## Phase 5 – Streaming Adapters and Response Normalization (Enhancement)
- Adapters exist for `openai`, `anthropic`, `gemini`, `ollama`, `langchain` bridge.
- Optional: add adapters for `groq`, `mistral` if native streaming is used; else ensure invoke fallback.

Changes: `modules/streaming/provider_adapters.py` (+ registrations).

---

## Phase 6 – Tools System Expansion & Custom Tool Builder (High Impact)
- Canonicalization & de-dup (done). Extend tool registry for a custom tool builder:
  - Tool schema: name, description, arg schema (JSON Schema/Pydantic), execution backend (`@tool`, HTTP, Python callable), permission scope (system/ecosystem/agent), rate limits, caching.
  - Input validation: auto-generate `args_schema` for LangChain tools from JSON Schema.
  - Ecosystem-aware instantiation: inject `ecosystem_id` into tool runs for key/endpoint lookups.
  - Composition: allow tools that orchestrate other tools (depth limits, cost guardrails).

Changes:
- `modules/tool_registry_manager.py`: CRUD and generation of LangChain `BaseTool` from registry.
- `modules/langchain_tools.py`: factory to create tools from registry entries (dynamic import/generated `@tool`).
- New (optional): `modules/tool_builder.py` – compile/validate/cached build of custom tools.

Multi-tenant governance:
- Enforce permission scope and ecosystem enablement for tools; validate per-user access.

---

## Phase 7 – Multi‑Tenant Inheritance and Governance (Required)
- Configuration cascade: System → Ecosystem → Agent via `CascadingConfigManager`.
- Provider keys/endpoints resolved per ecosystem via `ecosystem_api_keys`.
- Chat flow enforces tool permission scope and user membership.

Changes:
- `modules/api/conversations.py`: resolve effective tools and provider config using cascade.
- `modules/cascading_config.py`, `modules/tool_registry_manager.py`: merge logic & resolution.

---

## Phase 8 – Error Normalization, Logging, and Cost Tracking (Required)
- Normalize provider error surfaces; JSON-serializable logs (Enums → strings).
- Cost/usage tracking:
  - Provider-specific usage hooks and pricing; OpenRouter vendor-aware costs; HF via estimates if provider lacks usage metrics.

Changes: `modules/logging_utils.py` (Enum coercion), `modules/cost_tracker.py`, `modules/pricing_manager.py`, hooks in conversations end-of-request.

---

## Phase 9 – Tests and Matrix Validation (Required)
- Matrix tests:
  - OpenRouter (GPT) function-calling + streaming: tool calls and normalized chunks.
  - Gemini function-calling + streaming: tool calls.
  - HF ReAct + invoke fallback: tools execute; no prompt var/type errors; chunking consistent.
  - Anthropic absent keys: graceful failure; UI-friendly error.
  - Ollama ReAct: tools execute; no assumptions of tool-calling.

Changes: extend `scripts/test_real_tool_use.py`; add `tests/providers/test_matrix.py` and chat tests.

---

## Phase 10 – LangChain Advanced Patterns (Optional)
- RunnableGraph: compose preprocessing (token trim), agent execution, tool post-processing, and output formatting as a graph per provider.
- Callbacks & tracing: integrate LangSmith/LangChain callbacks for tool traces in dev.
- Memory: switch to LC memory variants suited for long chats (e.g., summary buffer).
- Guardrails: structured outputs for providers that support it; resilient parsing fallback.

---

## Risks & Mitigations
- Provider drift/dep changes: pin minimal compatible versions; provide shims.
- Recursive tool chains: enforce recursion depth/cost/time budgets.
- Token estimator inaccuracies: conservative buffers; max-iterations/timeouts on ReAct loops.

---

## Rollout Plan
1. Phase 1–3 (reliability essentials): ReAct inputs, fallbacks, parameter mapping, token budgets.
2. Phase 6–7 (tool builder + multi-tenant governance).
3. Phase 8–9 (observability + test matrix).
4. Phase 5 & 10 (adapters for more providers + LC advanced features).

---

## Deliverables
- Updated modules: `langchain_agents.py`, `langchain_core.py`, `streaming/provider_adapters.py`, `providers/*`, `capability_detector.py`, `langchain_tools.py`, `tool_registry_manager.py`, `ecosystem_api_keys.py`, `logging_utils.py`, `cost_tracker.py`.
- New: `token_budget.py`, optional `tool_builder.py`.
- Docs: provider matrix, tool builder guide, multi-tenant inheritance spec, error/usage conventions.
- Tests: provider matrix, tool flows, non-streaming fallback, error paths, multi-tenant permission tests. 