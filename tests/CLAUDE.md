# Tests - CLAUDE.md

Test suite organization for LaborForge platform.

## Quick Reference

```bash
# Run all tests (via Docker - required)
docker exec laborforge-dev-api-1 pytest tests/ -v

# Unit tests only
docker exec laborforge-dev-api-1 pytest tests/unit/ -v --tb=short

# Integration tests
docker exec laborforge-dev-api-1 pytest tests/integration/ -v --tb=short

# Specific test file
docker exec laborforge-dev-api-1 pytest tests/unit/agents/test_agent_model_unit.py -v

# With coverage
docker exec laborforge-dev-api-1 pytest tests/ --cov=modules --cov-report=html
```

## Directory Structure

```
tests/
├── unit/              # Isolated tests, no external dependencies
│   ├── agents/        # Agent model tests
│   ├── api/           # API endpoint tests
│   ├── analytics/     # Analytics tests
│   ├── conversations/ # Conversation engine tests
│   ├── memory/        # Memory system tests
│   ├── mcp/           # MCP tests
│   ├── providers/     # Provider tests
│   └── ...
├── integration/       # Component integration (with DB)
│   ├── agents/
│   ├── conversations/
│   ├── ecosystems/
│   └── ...
├── performance/       # Load and performance
│   ├── load/
│   ├── memory/
│   ├── storage/
│   └── streaming/
├── e2e/              # Full application workflows
│   ├── admin_workflows/
│   ├── user_workflows/
│   └── browser/
├── security/         # Security-specific tests
└── resilience/       # Adversarial/failure-classification tests
```

## Test Categories

| Category | Flag | Purpose |
|----------|------|---------|
| Unit | `-m unit` or `tests/unit/` | Fast, isolated, no DB |
| Integration | `-m integration` or `tests/integration/` | With DB, component interaction |
| E2E | `tests/e2e/` | Full workflows |
| Performance | `tests/performance/` | Load, memory, streaming |

## Naming Conventions

- **Test files**: `test_*.py` or `*_test.py`
- **Test functions**: `test_*` or `def test_*()`
- **Fixtures**: `conftest.py` in each directory

## Fixtures

`tests/conftest.py` (root) does NOT define per-test data fixtures. It provides:
- Schema-isolated `DATABASE_URL` setup (`PYTEST_DB_MODE=schema` default; `shared` to run against the live seeded DB)
- `_bootstrap_postgres_schema` - autouse session fixture that creates ORM tables in the isolated schema
- `fake_llm` - deterministic LLM stand-in (re-exported from `tests/_fakes/llm.py`)
- Safety gates that skip `requires_network` / `requires_llm` / `requires_docker` / `requires_running_api` / `requires_seeded_db` tests unless enabled via env

Data fixtures live in per-directory conftests:
- `tests/unit/conftest.py`: `client` (session-scoped TestClient), `temp_db`, `mock_ecosystem`, `mock_user`, `mock_agent`
- `tests/integration/conftest.py`: `database_session`, `test_ecosystem`, `test_user`, `client` (authenticated), `api_client`, `anonymous_client`, `agent_payload`, `track_agent`
- `tests/security/conftest.py`: `db` (function-scoped session)

## Running via Launcher

```bash
python installer/launcher.py
# Menu 6: Tests
```

### Post-seed RC gate (fast, non-destructive)

```bash
# Recommended — post-seed DB + MCP contract + tool discovery/reads
./cli/laborforge tools run smoke

# Or explicitly:
docker exec -e PYTEST_DB_MODE=shared laborforge-dev-api-1 \\
  pytest tests/integration/system/test_reset_smoke.py -v
docker exec -e SMOKE_ECOSYSTEM_ID=1 -e SMOKE_SUITE=core laborforge-dev-api-1 \\
  python tests/smoke_test_tool_integration.py
```

Default `pytest` uses schema isolation; `test_reset_smoke` requires
`PYTEST_DB_MODE=shared` (or `lf tools run smoke` with `suite=core`).

### Fresh-install gate (destructive — wipes dev volumes)

```bash
# Reset path only (default): wipe + lf reset --profile minimal + assertions + core smoke
./cli/laborforge tools run fresh-install confirm=true

# Windows PowerShell (JSON --args strips quotes; use key=value instead):
./cli/laborforge tools run fresh-install confirm=true path=reset profile=minimal

# Bootstrap wizard API path (empty DB → POST /api/setup/bootstrap)
./cli/laborforge tools run fresh-install confirm=true path=bootstrap

# Exercise both install paths (long — two full installs)
./cli/laborforge tools run fresh-install --args '{"confirm":true,"path":"both"}'

# Skip core smoke for a faster install-only check
./cli/laborforge tools run fresh-install --args '{"confirm":true,"run_core_smoke":false}'
```

Assertions run in-container via `tests/integration/system/test_fresh_install_smoke.py`
(only when `FRESH_INSTALL_GATE=1`, set by the tool).

**Console:** LaborForge Console → **Setup** tab mirrors the same profiles
(`local_ollama` default) with Ollama preflight and optional post-reset core smoke.

Results saved to: `logs/test_results/YYYYMMDD_HHMMSS_*/`

## Writing Tests

```python
# Unit test example
def test_agent_creation():
    agent = Agent(name="Test", slug="test")
    assert agent.slug == "test"

# Integration test example (with fixtures)
def test_agent_api(client, ecosystem, user):
    response = client.post("/api/agents", json={...})
    assert response.status_code == 201

# Async test
@pytest.mark.asyncio
async def test_async_function():
    result = await some_async_function()
    assert result is not None
```

## Markers

```python
@pytest.mark.unit
@pytest.mark.integration
@pytest.mark.slow          # Long-running tests
@pytest.mark.asyncio       # Async tests
@pytest.mark.skip          # Skip test
@pytest.mark.xfail         # Expected failure
```

## Coverage

```bash
# Generate HTML report
docker exec laborforge-dev-api-1 pytest tests/ --cov=modules --cov-report=html

# Report location: htmlcov/index.html
```

## Gotchas

1. **Always run via Docker** - Direct execution misses dependencies
2. **Database isolation** - Each test gets rolled back
3. **Fixture ordering** - Ecosystem before agent before conversation
4. **Async tests need marker** - `@pytest.mark.asyncio`
