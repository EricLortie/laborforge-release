# Testing Plan: Provider‑Aware Tooling, Prompts, and Multi‑Tenant Chat

## Goals
- Verify provider‑specific chat behavior across function‑calling and ReAct agents
- Ensure tools load and execute correctly with multi‑tenant inheritance (System → Ecosystem → Agent)
- Exercise streaming adapters, non‑streaming fallbacks, prompt placeholders, agent inputs, token budgets
- Validate robust error/usage logging and graceful failure when keys/capabilities are missing

## Scope & Philosophy
- Tests will be literal and explicit about what is being validated (“Hi there this is a test of your 'tool type' to determine 'feature'”).
- Initial runs are expected to fail until the implementation phases are completed (so we can track progress), and then pass.
- Prefer end‑to‑end tests through real FastAPI endpoints (`/api/conversations/...`), with seeding of dedicated test agents.

## Existing test references
- `scripts/test_real_tool_use.py` (realistic manual tests)
- `tests/*` (API, auth, conversations, tools, etc.)
- We will complement these with a provider matrix focused on prompts/tools and multi‑tenant behavior.

---

## Data Seeding Plan (Multi‑Tenant)

Important: In the current app, the admin ecosystem is `ecosystem_id = 1`. To avoid breaking existing assumptions, we will:
- Use `ecosystem_id = 1` for seeded “Test Agents” (admin ecosystem)
- Optionally add a dedicated “Test Lab” ecosystem (e.g., id = 101) if we need isolation for failure-mode tests

### Seeded entities
- Ecosystem API keys (via `ecosystem_api_keys`):
  - openrouter (present)
  - gemini (present)
  - anthropic (absent intentionally → graceful failure path)
  - huggingface (present)
  - ollama (present; local dev if available)

- Provider Models (declared in settings or test fixtures):
  - OpenRouter: `openai/gpt-oss-20b` (or GPT‑4o equivalent) — function‑calling
  - Gemini: `models/gemini-1.5-flash-8b-latest` — function‑calling
  - HuggingFace: `openai/gpt-oss-20b` — ReAct only (no native tool calls)
  - Ollama: `llama3.2` — ReAct only
  - Anthropic: no key — test missing key behavior

- Agents (in CSV `imports/laborforge/agents.csv` or system import CSV):
  - `Test Agent — OpenRouter Tools`
    - provider: `openrouter`
    - model: `openai/gpt-oss-20b`
    - tools: `tavily_search_tool`, `browser_tool`, `wikipedia_tool`
    - persona/instructions: “You are a test agent. You must use tools when needed.”
  - `Test Agent — Gemini Tools`
    - provider: `gemini`
    - model: `models/gemini-1.5-flash-8b-latest`
    - tools: same as above
  - `Test Agent — HF ReAct`
    - provider: `huggingface`
    - model: `openai/gpt-oss-20b`
    - tools: same as above (ReAct execution)
  - `Test Agent — Anthropic Missing Key`
    - provider: `anthropic`
    - model: `claude-3-sonnet` (or similar)
    - tools: same as above
    - API key intentionally absent → graceful failure expected
  - `Test Agent — Ollama ReAct`
    - provider: `ollama`
    - model: `llama3.2`
    - tools: same as above

- Mark these rows in CSV as “is_platform_agent = true” and include clear names to simplify lookup.

---

## Test Matrix & Assertions

### 1) Prompt Contract & Agent Inputs (ReAct and Function‑Calling)
- File: `tests/providers/test_prompt_contracts.py`
- Cases:
  - ReAct providers (HF, Ollama):
    - Assert ReAct prompt contains `{tools}`, `{tool_names}`, and `MessagesPlaceholder("agent_scratchpad")`
    - Ensure runtime inputs include `agent_scratchpad=[]`
    - Call `/api/conversations/{id}/messages/stream` with “Hi, this is a test of your ReAct tool flow to determine tool execution.”
    - Expect: SSE stream delivers content chunks; no prompt variable/type errors
  - Function‑calling providers (OpenRouter GPT, Gemini):
    - Assert tool‑calling prompt uses `agent_scratchpad`
    - Initiate stream; verify at least one tool call event or tool_usage chunk is observed

### 2) Tools Execution (Function‑Calling vs ReAct)
- File: `tests/providers/test_tool_execution.py`
- Cases:
  - OpenRouter GPT: “What’s the weather in Halifax?” → must call `tavily_search_tool`, stream tool start/end, then final content
  - Gemini: similar tool‑use assertion
  - HF ReAct: same question; ReAct path must run `tavily_search_tool` via ReAct (no native tool_call), final content should reference search
  - Ollama ReAct: same assertion as HF

### 3) Streaming vs Invoke Fallback
- File: `tests/providers/test_streaming_fallbacks.py`
- Cases:
  - HF: if streaming not supported/detected → invoke fallback; chunkify response and end
  - Force adapter missing path (e.g., simulate unknown provider) → use LangChain bridge or invoke fallback; no server error

### 4) Capability‑Driven Routing
- File: `tests/providers/test_capability_routing.py`
- Cases:
  - OpenRouter model with `supports_function_calling=True` → function‑calling agent selected
  - OpenRouter non‑GPT model without tools → ReAct selected
  - Assertions: logs include selected agent type; prompts match expected type

### 5) Token Budget & Trimming
- File: `tests/providers/test_token_budget.py`
- Cases:
  - Create long conversation history (seeded messages)
  - Assert: trimming occurs before prompt assembly; no provider overflow errors; response still returned

### 6) Error Normalization & Missing Keys
- File: `tests/providers/test_error_paths.py`
- Cases:
  - Anthropic missing key: `/messages/stream` returns 4xx/5xx error body with normalized category; SSE error chunk if streaming path
  - Tool error (e.g., bad input): error categorized as `tool_error` and logged JSON‑serializably

### 7) Multi‑Tenant Inheritance & Governance
- File: `tests/providers/test_multi_tenant_inheritance.py`
- Cases:
  - Disable `tavily_search_tool` at ecosystem level → agent’s tools list excludes it; prompt/tool execution should not reference it
  - Different ecosystem with custom endpoint (e.g., OpenRouter proxy) → agent uses that endpoint; assert in logs

---

## Test Implementation Details

### Fixtures
- `auth_client` / `api_client`: authenticated FastAPI client with `X-Ecosystem-ID` header
- `seed_test_agents`: ensures test agents exist post‑reset (leveraging CSV import + seeding)
- `conversation_factory(agent_name)`: creates/returns conversation id for the named test agent

### Helpers
- `read_sse(response)`: parse SSE lines; yield JSON `data:` payloads
- `assert_tool_usage(stream, tool_name)`: assert a tool_usage/tool_call event exists
- `assert_no_prompt_errors(stream)`: fail if known prompt var/type error substring appears
- `chunkify(text)`: simulate fallback chunking logic for invoke paths (used in assertions)

### Sample test call pattern
```python
resp = client.post(f"/api/conversations/{cid}/messages/stream", json={"content": msg, "content_type": "text"}, headers={"X-Ecosystem-ID": "1", "Authorization": f"Bearer {token}"})
chunks = list(read_sse(resp))
assert_no_prompt_errors(chunks)
assert any(c.get("type") == "content" for c in chunks)
```

---

## Seeding Additions (CSV)
- Append the 5 “Test Agent — …” rows to `imports/laborforge/agents.csv` (or `imports/system/agents.csv` if that is the orchestrated source).
- Ensure tools are enabled for the admin ecosystem in `imports/laborforge/ecosystem_tools.csv` and agent‑tool mapping in `imports/laborforge/agents.csv` (or respective files used by seeding).
- Optionally add a `test_models.csv` to annotate test model ids per provider for dependency injection/validation in tests (read by a light utility in tests).

---

## Expected Failure/Pass Progression
- Initial failures:
  - ReAct prompt missing placeholders or agent_scratchpad type errors
  - No streaming fallback for HF
  - Capability routing not selecting function‑calling for eligible OpenRouter models
  - JSON logging errors (Enums), token overflow edge cases
- Final state:
  - All provider matrix cases pass; tools execute across both modes
  - Streaming or invoke fallback returns consistent SSE
  - Errors normalized; no crashes; multi‑tenant toggles respected

---

## CI Integration
- Mark provider matrix as `integration` tests; allow skipping via env flags
- Support selective provider runs via `PYTEST_PROVIDER_FILTER=openrouter,gemini`
- Daily cron job to run full matrix in CI with cached keys/quotas where possible

---

## Notes on LangChain Extensions
- Use RunnableGraph for explicit pre‑process (token trim) → agent → post‑process (tool/results) → output formatting
- Adopt LangSmith/LC callbacks in dev to visualize tool plans and timing
- Prefer official provider integrations (`langchain_huggingface`, `langchain_openai`, `langchain_anthropic`, etc.) to reduce drift 