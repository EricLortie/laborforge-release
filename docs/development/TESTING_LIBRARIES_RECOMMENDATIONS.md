# Testing Libraries Recommendations (Late 2025)

## Overview

This document recommends testing libraries for LaborForge that integrate well with LangSmith and align with our tech stack:
- **Backend**: FastAPI (Python 3.11+)
- **Frontend**: React + TypeScript + Vite + Material-UI
- **Observability**: LangSmith (already integrated)
- **Multi-Tenancy**: Ecosystem-scoped resources with `X-Ecosystem-ID` header

**⚠️ Critical**: All testing must support **multi-tenancy** and **ecosystem isolation**. Tests must:
- Create and manage test ecosystems
- Use `X-Ecosystem-ID` headers for API calls
- Filter LangSmith traces/evaluations by ecosystem
- Test cross-ecosystem isolation
- Mock ecosystem context in frontend tests

---

## Backend Testing Stack

### Core Testing Framework ✅ (Already Installed)

**pytest** (`^7.4.0`) + **pytest-asyncio** (`^0.21.0`)
- **Status**: Already in `pyproject.toml`
- **Why**: Industry standard, excellent async support, rich plugin ecosystem
- **Use for**: All backend tests (unit, integration, API)

### Recommended Additions

#### 1. **pytest-httpx** - HTTP Client Mocking
```toml
pytest-httpx = "^0.30.0"
```
- **Purpose**: Mock external HTTP calls (LLM APIs, webhooks, etc.)
- **Why**: Fast, async-compatible, integrates with pytest fixtures
- **Alternative**: `responses` (older, sync-only)

#### 2. **pytest-cov** - Coverage Reporting
```toml
pytest-cov = "^5.0.0"
```
- **Purpose**: Generate code coverage reports
- **Why**: Essential for CI/CD, identifies untested code
- **Usage**: `pytest --cov=modules --cov-report=html`

#### 3. **pytest-mock** - Advanced Mocking
```toml
pytest-mock = "^3.14.0"
```
- **Purpose**: Enhanced mocking capabilities
- **Why**: Better than `unittest.mock`, cleaner syntax
- **Use for**: Mocking providers, LangGraph, database calls

#### 4. **pytest-timeout** - Prevent Hanging Tests
```toml
pytest-timeout = "^2.3.1"
```
- **Purpose**: Auto-fail tests that hang (especially LLM calls)
- **Why**: Critical for integration tests with real LLM providers
- **Usage**: `@pytest.mark.timeout(30)` decorator

#### 5. **httpx** - Async HTTP Client (for API tests)
```toml
httpx = "^0.28.0"  # Already installed
```
- **Status**: Already in dependencies
- **Use for**: API integration tests (better than TestClient for external APIs)

---

## Frontend Testing Stack

### Core Testing Framework ⭐ (Recommended)

**Vitest** (`^2.1.0`)
- **Why**: Built for Vite, Jest-compatible API, fast (ESM-native), excellent TypeScript support
- **Status**: Not yet installed
- **Setup**: Minimal config needed (Vite plugin)

```json
{
  "devDependencies": {
    "vitest": "^2.1.0",
    "@vitest/ui": "^2.1.0",
    "@vitest/coverage-v8": "^2.1.0"
  }
}
```

**Alternative**: Jest (older, slower, needs Babel config)
- **Not recommended** for Vite projects in 2025

### Component Testing ⭐ (Recommended)

**React Testing Library** (`@testing-library/react` `^16.0.0`)
- **Why**: Industry standard, user-centric testing, excellent accessibility testing
- **Philosophy**: Test behavior, not implementation
- **Status**: Not yet installed

```json
{
  "devDependencies": {
    "@testing-library/react": "^16.0.0",
    "@testing-library/jest-dom": "^6.6.0",
    "@testing-library/user-event": "^14.5.2"
  }
}
```

### E2E Testing ⭐ (Recommended)

**Playwright** (`^1.48.0`)
- **Why**: Fast, reliable, modern API, excellent debugging, multi-browser support
- **Status**: Not yet installed
- **Use for**: Full user workflows, agent conversations, multi-step interactions

```json
{
  "devDependencies": {
    "@playwright/test": "^1.48.0"
  }
}
```

**Alternative**: Cypress (`^13.0.0`)
- **Why consider**: Better DevEx, time-travel debugging, simpler setup
- **Why not**: Slower, less reliable in CI, Chrome-only (without Enterprise)

**Recommendation**: **Playwright** for 2025 (better CI/CD, multi-browser, faster)

---

## Multi-Tenancy & Ecosystem Testing Support ⭐

### Backend: Ecosystem-Scoped Testing

All backend tests must handle ecosystem isolation. Here's how:

#### 1. **Ecosystem Fixtures** (pytest)

```python
# tests/conftest.py or tests/integration/conftest.py
import pytest
from sqlalchemy.orm import Session
from modules.database import SessionLocal
from modules.models import Ecosystem, User, UserEcosystemMembership

@pytest.fixture
def db():
    """Database session fixture."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

@pytest.fixture
def test_ecosystem(db: Session):
    """Create a test ecosystem."""
    ecosystem = Ecosystem(
        name="Test Ecosystem",
        slug="test-ecosystem",
        description="Test ecosystem for testing",
        is_active=True
    )
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)
    yield ecosystem
    # Cleanup
    db.delete(ecosystem)
    db.commit()

@pytest.fixture
def test_user(db: Session, test_ecosystem: Ecosystem):
    """Create a test user with ecosystem membership."""
    user = User(
        email="test@example.com",
        hashed_password="$2b$12$...",  # "password"
        is_active=True
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    
    # Add ecosystem membership
    membership = UserEcosystemMembership(
        user_id=user.id,
        ecosystem_id=test_ecosystem.id,
        role="admin"
    )
    db.add(membership)
    db.commit()
    
    yield user
    # Cleanup handled by cascade

@pytest.fixture
def api_client_with_ecosystem(test_ecosystem: Ecosystem):
    """API client with X-Ecosystem-ID header."""
    from fastapi.testclient import TestClient
    from runtime.api import app
    
    client = TestClient(app)
    client.headers = {"X-Ecosystem-ID": str(test_ecosystem.id)}
    return client
```

#### 2. **Ecosystem-Scoped Test Client**

```python
# tests/fixtures/api_client.py
import pytest
from fastapi.testclient import TestClient
from runtime.api import app

@pytest.fixture
def client(test_ecosystem):
    """API client with ecosystem header."""
    client = TestClient(app)
    client.headers = {"X-Ecosystem-ID": str(test_ecosystem.id)}
    return client

# Usage in tests
def test_agent_creation(client, test_ecosystem):
    """Test agent creation with ecosystem isolation."""
    response = client.post("/api/agents", json={
        "name": "Test Agent",
        "ecosystem_id": test_ecosystem.id  # Should match header
    })
    assert response.status_code == 200
    assert response.json()["ecosystem_id"] == test_ecosystem.id
```

#### 3. **Cross-Ecosystem Isolation Tests**

```python
@pytest.mark.integration
def test_ecosystem_isolation(client, test_ecosystem, db: Session):
    """Test that ecosystems cannot access each other's resources."""
    # Create ecosystem 1
    ecosystem1 = Ecosystem(name="Ecosystem 1", slug="eco1")
    db.add(ecosystem1)
    db.commit()
    
    # Create ecosystem 2
    ecosystem2 = Ecosystem(name="Ecosystem 2", slug="eco2")
    db.add(ecosystem2)
    db.commit()
    
    # Create agent in ecosystem 1
    agent1 = Agent(name="Agent 1", ecosystem_id=ecosystem1.id)
    db.add(agent1)
    db.commit()
    
    # Try to access agent1 from ecosystem2
    client.headers = {"X-Ecosystem-ID": str(ecosystem2.id)}
    response = client.get(f"/api/agents/{agent1.id}")
    assert response.status_code == 404  # Should not be accessible
```

### Frontend: Ecosystem Context Mocking

#### 1. **Ecosystem Provider Mock** (Vitest)

```typescript
// frontend/tests/setup.ts
import { vi } from 'vitest'
import { render } from '@testing-library/react'
import { EcosystemProvider } from '@/components/EcosystemProvider'

// Mock ecosystem context
export const mockEcosystem = {
  id: 1,
  name: 'Test Ecosystem',
  slug: 'test-ecosystem',
}

export const mockEcosystemContext = {
  currentEcosystem: mockEcosystem,
  ecosystems: [mockEcosystem],
  switchEcosystem: vi.fn(),
  isLoading: false,
}

// Wrapper with ecosystem context
export const renderWithEcosystem = (ui: React.ReactElement) => {
  return render(
    <EcosystemProvider value={mockEcosystemContext}>
      {ui}
    </EcosystemProvider>
  )
}
```

#### 2. **API Client Mock** (MSW - Mock Service Worker)

```typescript
// frontend/tests/mocks/handlers.ts
import { http, HttpResponse } from 'msw'

export const handlers = [
  // Mock API with ecosystem header validation
  http.get('/api/agents', ({ request }) => {
    const ecosystemId = request.headers.get('X-Ecosystem-ID')
    
    if (!ecosystemId) {
      return HttpResponse.json({ error: 'Missing X-Ecosystem-ID' }, { status: 400 })
    }
    
    // Return ecosystem-scoped agents
    return HttpResponse.json([
      { id: 1, name: 'Agent 1', ecosystem_id: parseInt(ecosystemId) },
    ])
  }),
]
```

#### 3. **Ecosystem-Scoped Component Tests**

```typescript
// frontend/tests/unit/components/AgentCard.test.tsx
import { describe, it, expect } from 'vitest'
import { renderWithEcosystem } from '@/tests/setup'
import { AgentCard } from '@/components/AgentCard'

describe('AgentCard', () => {
  it('renders agent scoped to current ecosystem', () => {
    const agent = { id: 1, name: 'Test Agent', ecosystem_id: 1 }
    const { getByText } = renderWithEcosystem(<AgentCard agent={agent} />)
    
    expect(getByText('Test Agent')).toBeInTheDocument()
  })
  
  it('hides agent from different ecosystem', () => {
    const agent = { id: 2, name: 'Other Agent', ecosystem_id: 2 }
    const { queryByText } = renderWithEcosystem(<AgentCard agent={agent} />)
    
    // Should not render agents from other ecosystems
    expect(queryByText('Other Agent')).not.toBeInTheDocument()
  })
})
```

### E2E: Ecosystem Selection & Isolation (Playwright)

```typescript
// frontend/tests/e2e/ecosystems/isolation.spec.ts
import { test, expect } from '@playwright/test'

test('ecosystem isolation in E2E', async ({ page }) => {
  // Login
  await page.goto('/login')
  await page.fill('[name="email"]', 'test@example.com')
  await page.fill('[name="password"]', 'password')
  await page.click('button[type="submit"]')
  
  // Select ecosystem 1
  await page.selectOption('[data-testid="ecosystem-selector"]', '1')
  await page.waitForURL('**/agents')
  
  // Create agent in ecosystem 1
  await page.click('[data-testid="new-agent-button"]')
  await page.fill('[name="name"]', 'Ecosystem 1 Agent')
  await page.click('button[type="submit"]')
  
  const agentId = await page.locator('[data-testid="agent-id"]').textContent()
  
  // Switch to ecosystem 2
  await page.selectOption('[data-testid="ecosystem-selector"]', '2')
  await page.waitForURL('**/agents')
  
  // Try to access agent from ecosystem 1 (should fail)
  await page.goto(`/agents/${agentId}`)
  await expect(page.locator('[data-testid="not-found"]')).toBeVisible()
})
```

---

## LangSmith Integration for Testing

### LangSmith Evaluation API ⭐ (New in 2025)

**langsmith** SDK (`^0.1.150`)
- **Status**: Already installed (via LangChain)
- **Use for**: 
  - Test dataset creation
  - Agent output evaluation
  - Regression testing across model versions
  - A/B testing agent configurations

### Key LangSmith Testing Features

#### 1. **Ecosystem-Scoped Test Datasets** ⭐

```python
from langsmith import Client

client = Client()

# Create test dataset per ecosystem
def create_ecosystem_dataset(ecosystem_id: int, ecosystem_name: str):
    """Create LangSmith dataset scoped to ecosystem."""
    dataset = client.create_dataset(
        dataset_name=f"ecosystem_{ecosystem_id}_conversations",
        description=f"Test conversations for {ecosystem_name}",
        metadata={"ecosystem_id": ecosystem_id, "ecosystem_name": ecosystem_name}
    )
    return dataset

# Add test cases with ecosystem context
client.create_examples(
    inputs=[
        {
            "messages": [{"role": "user", "content": "Hello"}],
            "ecosystem_id": 1,  # Include ecosystem context
        },
    ],
    outputs=[
        {"expected": "greeting_response"},
    ],
    dataset_id=dataset.id,
)
```

#### 2. **Ecosystem-Filtered Evaluations** ⭐

```python
from langsmith import evaluate

def agent_evaluator(run, example):
    """Evaluate agent responses with ecosystem context."""
    ecosystem_id = example.inputs.get("ecosystem_id")
    
    return {
        "response_quality": score_response(run.outputs["response"]),
        "ecosystem_id": ecosystem_id,
        "token_count": run.outputs.get("token_count", 0),
    }

# Run evaluation for specific ecosystem
results = evaluate(
    lambda inputs: call_agent(
        inputs["messages"],
        ecosystem_id=inputs["ecosystem_id"]
    ),
    data=f"ecosystem_{ecosystem_id}_conversations",  # Ecosystem-specific dataset
    evaluators=[agent_evaluator],
    experiment_prefix=f"ecosystem-{ecosystem_id}-agent-v2",
    metadata={"ecosystem_id": ecosystem_id},  # Tag for filtering
)
```

#### 3. **Filtering Traces by Ecosystem** ⭐

```python
from langsmith import Client

client = Client()

# Filter traces by ecosystem
def get_ecosystem_traces(ecosystem_id: int, project_name: str = "laborforge-dev"):
    """Get LangSmith traces for specific ecosystem."""
    runs = client.list_runs(
        project_name=project_name,
        filter=f'eq(metadata.ecosystem_id, {ecosystem_id})',
        limit=100
    )
    return runs

# Compare performance across ecosystems
def compare_ecosystem_performance(ecosystem_ids: list[int]):
    """Compare agent performance across ecosystems."""
    results = {}
    for eco_id in ecosystem_ids:
        traces = get_ecosystem_traces(eco_id)
        results[eco_id] = {
            "avg_latency": calculate_avg_latency(traces),
            "avg_tokens": calculate_avg_tokens(traces),
            "error_rate": calculate_error_rate(traces),
        }
    return results
```

#### 4. **Integration with pytest** (Ecosystem-Scoped)
```python
from langsmith import Client

client = Client()

# Create test dataset
dataset = client.create_dataset(
    dataset_name="agent_conversations",
    description="Test conversations for agents"
)

# Add test cases
client.create_examples(
    inputs=[
        {"messages": [{"role": "user", "content": "Hello"}]},
        {"messages": [{"role": "user", "content": "What can you do?"}]},
    ],
    outputs=[
        {"expected": "greeting_response"},
        {"expected": "capability_list"},
    ],
    dataset_id=dataset.id,
)
```

#### 2. **Evaluation Runs**
```python
from langsmith import evaluate

def agent_evaluator(run, example):
    """Evaluate agent responses."""
    return {
        "response_quality": score_response(run.outputs["response"]),
        "token_count": run.outputs.get("token_count", 0),
        "latency": run.outputs.get("latency", 0),
    }

# Run evaluation
results = evaluate(
    lambda inputs: call_agent(inputs["messages"]),
    data=dataset.name,
    evaluators=[agent_evaluator],
    experiment_prefix="agent-v2-test",
)
```

#### 3. **Integration with pytest**
```python
import pytest
from langsmith import Client

@pytest.fixture
def langsmith_client():
    return Client()

@pytest.mark.integration
@pytest.mark.langsmith
def test_agent_response_quality(langsmith_client, agent_id):
    """Test agent responses against LangSmith dataset."""
    dataset = langsmith_client.read_dataset(dataset_name="agent_conversations")
    
    for example in dataset.examples:
        response = call_agent(example.inputs["messages"])
        
        # Log to LangSmith
        langsmith_client.create_run(
            name="agent_test",
            run_type="chain",
            inputs=example.inputs,
            outputs={"response": response},
            reference_example_id=example.id,
        )
        
        # Assert quality metrics
        assert response is not None
        assert len(response) > 0
```

#### 4. **CI/CD Integration**
```yaml
# .github/workflows/test.yml
- name: Run LangSmith Evaluations
  env:
    LANGSMITH_API_KEY: ${{ secrets.LANGSMITH_API_KEY }}
  run: |
    pytest tests/integration/agents/ -m langsmith
```

---

## Recommended Testing Structure (Multi-Tenant)

### Backend (`tests/`)

```
tests/
├── conftest.py             # Global fixtures (ecosystem fixtures)
├── unit/                   # Fast, mocked, isolated
│   ├── providers/         # Provider unit tests (ecosystem-scoped)
│   ├── services/          # Service layer tests (ecosystem-scoped)
│   └── api/               # API endpoint tests (with X-Ecosystem-ID)
├── integration/           # Real database, real providers
│   ├── agents/            # Agent execution tests (ecosystem-scoped)
│   ├── conversations/     # Conversation flow tests (ecosystem-scoped)
│   ├── ecosystems/        # Ecosystem isolation tests ⭐
│   │   ├── test_isolation.py  # Cross-ecosystem access tests
│   │   └── test_membership.py # User membership tests
│   └── langsmith/         # LangSmith evaluation tests (per-ecosystem)
├── e2e/                   # Full stack tests
│   ├── workflows/         # Complete user workflows
│   └── ecosystems/        # E2E ecosystem tests ⭐
└── performance/           # Load/performance tests
    └── stress/            # Stress testing (multi-tenant)
```

### Frontend (`frontend/tests/`)

```
frontend/tests/
├── setup.ts                # Test setup (ecosystem mocks) ⭐
├── mocks/                  # MSW handlers (ecosystem-aware) ⭐
│   └── handlers.ts         # API mocks with X-Ecosystem-ID
├── unit/                   # Component unit tests (Vitest)
│   ├── components/         # Component tests (with ecosystem context)
│   └── utils/              # Utility function tests
├── integration/           # Component integration (Vitest + RTL)
│   ├── pages/              # Page-level tests (ecosystem-scoped)
│   └── ecosystems/        # Ecosystem context tests ⭐
└── e2e/                    # E2E tests (Playwright)
    ├── workflows/          # User workflows (ecosystem-scoped)
    ├── agents/             # Agent interaction flows (ecosystem-scoped)
    └── ecosystems/         # E2E ecosystem isolation tests ⭐
```

---

## Testing Strategy

### 1. **Unit Tests** (Fast, CI-first)
- **Backend**: pytest + pytest-mock
- **Frontend**: Vitest + React Testing Library
- **Target**: 70%+ coverage
- **Run**: Every commit, <30s total

### 2. **Integration Tests** (Moderate speed)
- **Backend**: pytest + real database (test DB)
- **Frontend**: Vitest + React Testing Library + MSW (mock API)
- **Target**: Critical paths covered
- **Run**: Pre-merge, <5min total

### 3. **E2E Tests** (Slower, comprehensive)
- **Both**: Playwright
- **Target**: Key user journeys
- **Run**: Pre-release, nightly, <15min total

### 4. **LangSmith Evaluations** (Agent quality)
- **Purpose**: Test agent outputs, track regressions
- **Frequency**: Weekly, pre-release
- **Metrics**: Response quality, token usage, latency

---

## Installation Commands

### Backend

```bash
# Add to pyproject.toml [tool.poetry.group.dev.dependencies]
docker exec -it api-1 poetry add --group dev \
  pytest-httpx \
  pytest-cov \
  pytest-mock \
  pytest-timeout
```

### Frontend

```bash
# Install testing dependencies
docker exec -it frontend-1 npm install -D \
  vitest@^2.1.0 \
  @vitest/ui@^2.1.0 \
  @vitest/coverage-v8@^2.1.0 \
  @testing-library/react@^16.0.0 \
  @testing-library/jest-dom@^6.6.0 \
  @testing-library/user-event@^14.5.2 \
  @playwright/test@^1.48.0 \
  msw@^2.3.0  # Mock Service Worker for API mocking
```

---

## Configuration Files

### Backend: `pytest.ini` (Update)

```ini
[tool:pytest]
# ... existing config ...

# Add markers
markers =
    # ... existing markers ...
    langsmith: Tests that use LangSmith evaluation
    slow: Slow running tests (>5s)
    fast: Fast running tests (<1s)

# Coverage
addopts =
    # ... existing ...
    --cov=modules
    --cov-report=term-missing
    --cov-report=html
    --cov-fail-under=70

# Timeouts
timeout = 300
timeout_method = thread
```

### Frontend: `vitest.config.ts` (New)

```typescript
import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: ['./tests/setup.ts'],
    coverage: {
      provider: 'v8',
      reporter: ['text', 'json', 'html'],
      exclude: [
        'node_modules/',
        'tests/',
        '**/*.d.ts',
        '**/*.config.*',
      ],
    },
  },
})
```

### Frontend: `playwright.config.ts` (New)

```typescript
import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? 1 : undefined,
  reporter: 'html',
  use: {
    baseURL: 'http://localhost:3000',
    trace: 'on-first-retry',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  webServer: {
    command: 'npm run dev',
    url: 'http://localhost:3000',
    reuseExistingServer: !process.env.CI,
  },
})
```

---

## Example Test Files

### Backend: `tests/integration/agents/test_agent_langsmith.py`

```python
import pytest
from langsmith import Client
from modules.api.agents import create_agent_conversation

@pytest.mark.integration
@pytest.mark.langsmith
def test_agent_responses_against_dataset(langsmith_client: Client, test_agent_id: int):
    """Test agent responses using LangSmith dataset."""
    dataset = langsmith_client.read_dataset(dataset_name="agent_conversations")
    
    for example in dataset.examples:
        # Call agent
        response = create_agent_conversation(
            agent_id=test_agent_id,
            messages=example.inputs["messages"]
        )
        
        # Log to LangSmith
        langsmith_client.create_run(
            name="agent_integration_test",
            run_type="chain",
            inputs=example.inputs,
            outputs={"response": response},
            reference_example_id=example.id,
        )
        
        # Basic assertions
        assert response is not None
        assert len(response) > 0
```

### Frontend: `frontend/tests/unit/components/AgentCard.test.tsx` (Ecosystem-Scoped)

```typescript
import { describe, it, expect } from 'vitest'
import { renderWithEcosystem, mockEcosystem } from '@/tests/setup'
import { AgentCard } from '@/components/AgentCard'

describe('AgentCard', () => {
  it('renders agent from current ecosystem', () => {
    const agent = {
      id: 1,
      name: 'Test Agent',
      description: 'Test',
      ecosystem_id: mockEcosystem.id,  // Same ecosystem
    }
    const { getByText } = renderWithEcosystem(<AgentCard agent={agent} />)
    expect(getByText('Test Agent')).toBeInTheDocument()
  })
  
  it('does not render agent from different ecosystem', () => {
    const agent = {
      id: 2,
      name: 'Other Ecosystem Agent',
      ecosystem_id: 999,  // Different ecosystem
    }
    const { queryByText } = renderWithEcosystem(<AgentCard agent={agent} />)
    expect(queryByText('Other Ecosystem Agent')).not.toBeInTheDocument()
  })
})
```

### Frontend: `frontend/tests/e2e/agents/chat.spec.ts` (Ecosystem-Scoped)

```typescript
import { test, expect } from '@playwright/test'

test('user can chat with agent in ecosystem', async ({ page }) => {
  // Login
  await page.goto('/login')
  await page.fill('[name="email"]', 'test@example.com')
  await page.fill('[name="password"]', 'password')
  await page.click('button[type="submit"]')
  
  // Select ecosystem
  await page.selectOption('[data-testid="ecosystem-selector"]', '1')
  await page.waitForURL('**/chat')
  
  // Select agent (scoped to ecosystem)
  await page.click('[data-testid="agent-selector"]')
  await page.click('text=Test Agent')
  
  // Send message
  await page.fill('[data-testid="message-input"]', 'Hello')
  await page.click('[data-testid="send-button"]')
  
  // Wait for response
  await expect(page.locator('[data-testid="message-list"]')).toContainText('Hello')
  await expect(page.locator('[data-testid="message-list"]')).toContainText('assistant')
  
  // Verify ecosystem header is sent
  const request = await page.waitForRequest('**/api/conversations/**/messages')
  expect(request.headers()['x-ecosystem-id']).toBe('1')
})

test('cannot access agent from different ecosystem', async ({ page }) => {
  // Login and select ecosystem 1
  await page.goto('/login')
  await page.fill('[name="email"]', 'test@example.com')
  await page.fill('[name="password"]', 'password')
  await page.click('button[type="submit"]')
  await page.selectOption('[data-testid="ecosystem-selector"]', '1')
  
  // Get agent ID from ecosystem 1
  const agentId = await page.locator('[data-testid="agent-1"]').getAttribute('data-agent-id')
  
  // Switch to ecosystem 2
  await page.selectOption('[data-testid="ecosystem-selector"]', '2')
  
  // Try to access agent from ecosystem 1 (should fail)
  await page.goto(`/chat?agent_id=${agentId}`)
  await expect(page.locator('[data-testid="not-found"]')).toBeVisible()
})
```

---

## CI/CD Integration

### GitHub Actions Example

```yaml
name: Tests

on: [push, pull_request]

jobs:
  backend-tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Run backend tests
        run: |
          docker exec -it api-1 pytest tests/unit tests/integration -v
  
  frontend-tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Run frontend tests
        run: |
          docker exec -it frontend-1 npm run test
  
  langsmith-evaluations:
    runs-on: ubuntu-latest
    env:
      LANGSMITH_API_KEY: ${{ secrets.LANGSMITH_API_KEY }}
    steps:
      - uses: actions/checkout@v4
      - name: Run LangSmith evaluations
        run: |
          docker exec -it api-1 pytest tests/integration/langsmith -m langsmith
  
  e2e-tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Install Playwright
        run: docker exec -it frontend-1 npx playwright install --with-deps
      - name: Run E2E tests
        run: docker exec -it frontend-1 npm run test:e2e
```

---

## LangSmith Best Practices for Testing (Multi-Tenant)

### 1. **Create Ecosystem-Scoped Test Datasets** ⭐
- **One dataset per ecosystem**: `ecosystem_{id}_conversations`
- Organize by ecosystem → agent type → use case
- Include ecosystem context in inputs: `{"ecosystem_id": 1, "messages": [...]}`
- Version datasets for regression testing per ecosystem

### 2. **Use Ecosystem-Scoped Projects** ⭐
- **Per-ecosystem projects**: `ecosystem-{id}` or `laborforge-ecosystem-{id}`
- Filter traces by ecosystem: `metadata.ecosystem_id == {id}`
- Compare performance across ecosystems
- Track costs per ecosystem

### 3. **Use Evaluators with Ecosystem Context** ⭐
- Custom evaluators include ecosystem ID in metrics
- Built-in evaluators for general quality (correctness, relevance)
- Track token usage and latency per ecosystem
- Compare metrics across ecosystems

### 4. **Compare Versions Per Ecosystem** ⭐
- Run evaluations before/after model changes per ecosystem
- Track improvements or regressions per ecosystem
- Use LangSmith's comparison views filtered by ecosystem
- Alert on ecosystem-specific regressions

### 5. **Automate Ecosystem-Scoped Evaluations** ⭐
- Run in CI/CD pipeline per ecosystem
- Alert on regressions per ecosystem
- Generate reports per ecosystem
- Compare ecosystem performance in aggregate reports

---

## Summary

### Backend Testing Stack
- ✅ **pytest** + **pytest-asyncio** (already installed)
- ⭐ **pytest-httpx** (HTTP mocking)
- ⭐ **pytest-cov** (coverage)
- ⭐ **pytest-mock** (advanced mocking)
- ⭐ **pytest-timeout** (prevent hangs)
- ⭐ **langsmith** SDK (evaluations)
- ⭐ **Ecosystem fixtures** (multi-tenancy support)

### Frontend Testing Stack
- ⭐ **Vitest** (test runner)
- ⭐ **React Testing Library** (component testing)
- ⭐ **Playwright** (E2E testing)
- ⭐ **MSW** (API mocking with ecosystem headers)
- ⭐ **Ecosystem context mocks** (multi-tenancy support)

### LangSmith Integration (Multi-Tenant)
- ⭐ **Ecosystem-scoped test datasets** (`ecosystem_{id}_conversations`)
- ⭐ **Per-ecosystem projects** (`ecosystem-{id}`)
- ⭐ **Ecosystem-filtered evaluations** (metadata + tags)
- ⭐ **Cross-ecosystem comparison** (performance metrics)
- ⭐ **CI/CD integration** (automated per-ecosystem evaluations)

### Multi-Tenancy Support ✅
- ✅ **Backend**: Ecosystem fixtures, `X-Ecosystem-ID` headers, isolation tests
- ✅ **Frontend**: Ecosystem context mocks, MSW ecosystem-aware handlers
- ✅ **E2E**: Ecosystem selection, isolation tests, cross-ecosystem validation
- ✅ **LangSmith**: Per-ecosystem projects, filtered traces, ecosystem metadata

---

## Next Steps

1. **Install backend testing additions** (pytest plugins)
2. **Set up Vitest** for frontend
3. **Install React Testing Library** and **Playwright**
4. **Create LangSmith test datasets** for key agent workflows
5. **Write example tests** for each category
6. **Set up CI/CD** to run tests automatically

---

## References

- **Vitest**: https://vitest.dev/
- **React Testing Library**: https://testing-library.com/react
- **Playwright**: https://playwright.dev/
- **LangSmith Evaluations**: https://docs.smith.langchain.com/evaluation
- **pytest**: https://docs.pytest.org/

---

**Last Updated**: 2025-01-XX
**Status**: Recommendations for implementation
