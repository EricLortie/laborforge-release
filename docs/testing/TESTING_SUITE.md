# LaborForge Testing Suite

This document describes the end‑to‑end testing setup for LaborForge: what exists today, how to run it (Docker‑first), how tests are structured and gated, and what's next on the roadmap.

## 1) Goals and principles
- Keep tests runnable anywhere, but default to a Docker‑first workflow.
- Prefer in‑container execution to eliminate host tooling drift.
- Make provider and network dependencies explicit and opt‑in.
- Ensure tests explicitly indicate when they bypass real LLMs (TEST_MODE) and verify stubbed behavior.
- Use markers to shard and parallelize by capability (conversations, streaming, tools, debates, auth, tenants, analytics).
- **NEW**: Integrate testing with frontend for real-time test execution and results visualization.
- **NEW**: Leverage existing logging infrastructure for test output and debugging.

## 2) Directory layout and important files
- `tests/`
  - `auth/` – auth endpoints, JWT refresh
  - `ecosystems/` – invite, membership flows
  - `tenants/` – RBAC and tenant admin checks
  - `frontend/` – frontend flows (smoke/scripts)
  - Feature suites at the root (e.g. `test_chat.py`, `test_conversations.py`, `test_tools_and_retrieve.py`, etc.)
  - New: `conversations/test_conversation_matrix.py` – parametrized provider/model × tools matrix and streaming variant
- `pytest.ini` – markers, default addopts, legacy exclusions
- `tests/conftest.py`
  - Session‑scoped FastAPI TestClient
  - Superuser login and default `X‑Ecosystem‑ID` header
  - `DATABASE_URL` env override (sqlite file for tests)
  - `TEST_MODE` env enabling offline/stub behavior
- `modules/api/conversations.py`
  - In `TEST_MODE`, returns a local stubbed assistant reply for `POST /api/conversations/{id}/messages`
  - Streaming endpoint continues to stream; in TEST_MODE tests detect stubbed content
- `modules/langchain_agents.py`
  - Safe import of `ChatOpenAI` with a TEST_MODE fallback (prevents hard import failures)
- `modules/api/agents.py`
  - Unique slug generation and clean `ecosystem_id` handling
- `modules/api/tools.py`
  - Normalized registry listing (200 even when empty)

## 3) How to run (Docker‑first)
Most suites should be run inside the API container.

- Build and start the API service
```sh
# from repo root (sh)
docker compose -f docker/docker-compose.yml build api
docker compose -f docker/docker-compose.yml up -d api
```

- Run tests in the container
```sh
# list tests
docker exec -w /app laborforge_api sh -lc "pytest --collect-only -q | sed -n '1,200p' | cat"

# full run (be mindful of external providers; see TEST_MODE below)
docker exec -w /app laborforge_api sh -lc "pytest -q"

# run by markers
docker exec -w /app laborforge_api sh -lc "pytest -q -m conversations"
docker exec -w /app laborforge_api sh -lc "pytest -q -m streaming"
docker exec -w /app laborforge_api sh -lc "pytest -q -m tools"

# run a file or a test node
docker exec -w /app laborforge_api sh -lc "pytest -q tests/test_chat.py::test_chat_endpoint_validation_and_echo"
```

PowerShell (Windows host) uses the same container commands; avoid `&&` chaining.

## 4) Environment and TEST_MODE
- `TEST_MODE=true` (set in `tests/conftest.py`) enables:
  - Stubbed agent responses for `POST /api/conversations/{id}/messages`.
  - Safe import fallback for provider clients used by LangChain.
  - Matrix tests skip providers that require real external keys (OpenAI, Anthropic, Gemini, OpenRouter, HuggingFace) unless keys are configured.
- Tests explicitly assert stub usage:
  - Non‑streaming: verify content begins with `[stub] ...` when `TEST_MODE=true`.
  - Streaming: detect `[stub]` appearing in streamed lines.
- To run with real providers:
  - Unset `TEST_MODE` (or set `TEST_MODE=false`).
  - Provide provider API keys via the Settings API or environment, and ensure outbound access.

## 5) Current coverage (done)
- Harness and tenancy
  - Superuser auth + `X‑Ecosystem‑ID` defaults for TestClient.
  - SQLite file DB in tests with automatic init.
- Agents and conversations
  - Agents API: create/update/delete; slug uniqueness; ecosystem scoping.
  - Conversations API: create; message post (stubbed in TEST_MODE); streaming endpoint present.
  - New conversation matrix tests cover:
    - Providers/models × tool sets (empty, `tavily_search_tool`) – providers requiring keys are skipped in TEST_MODE.
    - Streaming variant for select providers with stub detection.
- Tools
  - Registry endpoint returns 200 and normalized results (empty acceptable); smoke test for tool testing endpoint.
- Chat tests
  - Legacy `/api/agents/{id}/chat` removed; now uses `/api/conversations` flow.

## 6) PHASED ROADMAP: What's Next

### **Phase 1: Backend Testing Foundation (Weeks 1-2)**
**Priority: High - Complete core backend test coverage**

#### **6.1 RBAC and Tenancy Expansion**
- [ ] **Expand tenant test suites** to cover per-ecosystem membership
- [ ] **Add admin-only mutation tests** for ecosystem management
- [ ] **Implement forbidden access checks** for cross-ecosystem operations
- [ ] **Add role-based permission tests** for different user types

#### **6.2 Streaming Coverage Enhancement**
- [ ] **Activate streaming subset** (already implemented in matrix tests)
- [ ] **Add chunk type assertions** for SSE metadata patterns
- [ ] **Implement streaming performance tests** with latency budgets
- [ ] **Add streaming error handling tests** for network failures

#### **6.3 Tool Usage E2E Testing**
- [ ] **Seed/enable tools per ecosystem** using existing import system
- [ ] **Assert tool usage via SSE metadata** during streaming conversations
- [ ] **Exercise `/api/tools/test/{tool_id}`** with authenticated calls
- [ ] **Validate structured tool responses** and error handling
- [ ] **Test tool fallback mechanisms** when tools are unavailable

**Status Update (2025-11-01):** The Settings ▸ Tests tab now surfaces run controls for every suite, including an in-app execution history feed powered by the new `/api/tests/executions` endpoint. Superusers can trigger suites directly from the UI, monitor active runs, cancel executions, and drill into stored results without leaving the page.

**New Smoke Suites (Seeded via `/imports/tests`):**
- `tenant-smoke-*` (category `tenant`): validates agent inventory and isolation per ecosystem.
- `workflow-smoke-agent-self-assessment` (category `workflow`): ensures LangGraph self-assessment workflow definitions exist and remain structured.
- `langsmith-dataset-access` (category `langsmith`): checks LangSmith connectivity and dataset availability, skipping gracefully when credentials are absent.
  - Requires `LANGSMITH_API_KEY`; when missing, the suite records a skipped execution with context.
  - Automatically skips if the LangSmith SDK is not installed in the container.

### **Phase 2: Advanced Feature Testing (Weeks 3-4)**
**Priority: Medium - Complete feature-specific test suites**

#### **6.4 Debates Feature Testing**
- [ ] **Unskip post-boot debate test** in `tests/scheduler/test_debate_postboot.py`
- [ ] **Add orchestration loop tests** for speaker order and round rollover
- [ ] **Test `next-turn` task scheduling** and concurrency guards
- [ ] **Implement auto-judge scheduling tests** on debate close
- [ ] **Add debate state transition tests** (draft → active → closed → judged)

#### **6.5 Analytics Testing**
- [ ] **Test recent debates endpoints** that feed Admin Analytics
- [ ] **Add per-debate summary endpoint tests**
- [ ] **Implement analytics data validation** for conversation metrics
- [ ] **Test ecosystem-level analytics aggregation**
- [ ] **Add performance tests** for analytics queries

#### **6.6 Provider Integration Testing**
- [ ] **Test provider fallback mechanisms** when primary providers fail
- [ ] **Add rate limiting tests** for external API calls
- [ ] **Implement provider capability detection tests**
- [ ] **Test dynamic pricing integration** with real provider responses

### **Phase 3: Frontend Integration & Test Execution UI (Weeks 5-6)**
**Priority: High - Bridge testing and frontend for developer experience**

#### **6.7 Backend Test API Implementation**
- [ ] **Create `/api/tests/catalog` endpoint** to replace missing backend API
- [ ] **Implement test discovery service** that scans test files and markers
- [ ] **Add test execution endpoint** `/api/tests/run/{test_id}` for individual tests
- [ ] **Create test suite execution** `/api/tests/run-suite/{marker}` for grouped tests
- [ ] **Add test status tracking** with real-time progress updates

#### **6.8 Frontend Test Management Components**
- [ ] **Enhance Settings Tests tab** with executable test buttons
- [ ] **Add test execution panel** showing real-time progress
- [ ] **Implement test results viewer** with pass/fail details
- [ ] **Create test history tracking** for regression analysis
- [ ] **Add test filtering and search** by markers, status, and name

#### **6.9 Test Output Integration with Logging**
- [ ] **Route test output to existing `/logging` endpoint**
- [ ] **Enhance LoggingDashboard** to show test execution logs
- [ ] **Add test-specific log formatting** with clear pass/fail indicators
- [ ] **Implement test log persistence** for debugging and analysis
- [ ] **Add real-time test log streaming** to frontend components

### **Phase 4: CI/CD & Performance Testing (Weeks 7-8)**
**Priority: Medium - Production readiness and performance validation**

#### **6.10 CI Pipeline Implementation**
- [ ] **Shard tests by markers** for parallel execution
- [ ] **Run offline suites by default** (TEST_MODE=true)
- [ ] **Add opt-in external LLM job** for key-backed providers
- [ ] **Generate JUnit XML reports** for CI integration
- [ ] **Add coverage reports** with threshold enforcement

#### **6.11 Performance & Load Testing**
- [ ] **Implement latency budgets** for key endpoints
- [ ] **Add load testing** for concurrent user scenarios
- [ ] **Create performance regression guards** in CI
- [ ] **Test database query performance** under load
- [ ] **Add memory usage monitoring** for long-running tests

#### **6.12 Advanced Test Orchestration**
- [ ] **Provider-aware test orchestration** that automatically chooses viable paths
- [ ] **Deterministic stub libraries** for consistent behavioral testing
- [ ] **Test data factories** for generating realistic test scenarios
- [ ] **Parallel test execution** with proper isolation

### **Phase 5: End-to-End & User Experience (Weeks 9-10)**
**Priority: Low - Complete user journey testing**

#### **6.13 Frontend E2E Testing**
- [ ] **Implement Playwright/Cypress suite** for critical user flows
- [ ] **Test admin settings workflows** end-to-end
- [ ] **Add debate viewer testing** for complete debate lifecycle
- [ ] **Test onboarding flows** for new users and ecosystems
- [ ] **Add accessibility testing** for UI components

#### **6.14 User Journey Testing**
- [ ] **Test complete agent creation** to conversation flow
- [ ] **Validate tool integration** in real user scenarios
- [ ] **Test multi-ecosystem interactions** and permissions
- [ ] **Add stress testing** for concurrent ecosystem operations

## 7) How to extend tests
- New feature test checklist
  1. Pick or add a marker in `pytest.ini` (e.g., `@pytest.mark.debates`).
  2. Add or update fixtures in `tests/conftest.py` if the feature needs headers, seeds, or env.
  3. For provider paths, include a conditional skip or stub expectations under `TEST_MODE` and document it in assertions/comments.
  4. Prefer API‑level tests (FastAPI TestClient) for backend behavior; unit tests for pure utility modules.
  5. Include a minimal streaming test if the feature emits streams.
  6. **NEW**: Add frontend integration tests if the feature has UI components.
  7. **NEW**: Include logging assertions to verify proper audit trail.

- Running a new suite in container
```sh
docker exec -w /app laborforge_api sh -lc "pytest -q -m debates"
```

## 8) Sample commands (verifiable)
- Conversation matrix (non‑streaming) subset:
```sh
docker exec -w /app laborforge_api sh -lc "pytest -q tests/conversations/test_conversation_matrix.py -k test_conversation_roundtrip_matrix | sed -n '1,160p' | cat"
```
- Streaming matrix subset:
```sh
docker exec -w /app laborforge_api sh -lc "pytest -q tests/conversations/test_conversation_matrix.py -k test_conversation_stream_matrix | sed -n '1,120p' | cat"
```

## 9) Frontend Integration Architecture

### **9.1 Test Execution Flow**
```
Frontend Test Button → Backend Test API → Pytest Execution → Real-time Logging → Frontend Results Display
```

### **9.2 Logging Integration Points**
- **Test Execution Logs**: Route pytest output to existing logging system
- **Test Results**: Store pass/fail status with detailed error information
- **Performance Metrics**: Track test execution time and resource usage
- **Debug Information**: Capture test environment and configuration details

### **9.3 Test Management Features**
- **Test Discovery**: Automatic scanning of test files and marker organization
- **Execution Control**: Run individual tests, suites, or full test runs
- **Result History**: Track test performance over time for regression detection
- **Integration**: Seamless integration with existing Settings and Logging pages

## 10) Future work
- Provider‑aware test orchestration
  - Matrix that automatically chooses a viable path (stub/local/external) based on configured keys and rate limits.
- Deterministic paraphrase/stub libraries
  - Provide deterministic fixtures for paraphrase/classification so that certain behavioral tests do not depend on LLM temperature.
- Load/perf microbenchmarks
  - Basic latency budgets for key endpoints; guardrails in CI for regressions.
- Frontend e2e (select flows)
  - Minimal Playwright/Cypress suite targeting admin settings, tests tab, and debate viewer.
- **NEW**: AI-powered test generation
  - Use LLMs to automatically generate test cases based on code changes
  - Intelligent test prioritization based on risk assessment
- **NEW**: Test environment management
  - Automated test data setup and teardown
  - Environment-specific test configurations
  - Test isolation and parallel execution

---

For deployment/testing quickstart, see also: `docs/TESTING_AND_DEPLOYMENT.md`. This file serves as the canonical testing reference and will be updated as the roadmap advances. 