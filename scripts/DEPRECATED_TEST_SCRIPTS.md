# Deprecated Test Scripts

**Status:** DEPRECATED as of 2026-02-13
**Replacement:** Diagnostics MCP Server (`modules/mcp_servers/diagnostics/`)

## Overview

The `test_*.py` scripts in this directory are **deprecated** and scheduled for removal. These scripts were used during early development but have been superseded by:

1. **Diagnostics MCP Server** - Provides `test_run`, `test_list`, and `test_history` tools for chat-based test execution
2. **pytest test suite** - The authoritative test suite in `tests/` directory
3. **Launcher test menu** - Interactive test execution via `python installer/launcher.py`

## Migration Status

| Script | Status | Migration Target |
|--------|--------|------------------|
| test_export.py | Valuable | `tests/integration/export/` |
| test_file_storage_api.py | Valuable | `tests/integration/storage/` |
| All others | Abandoned | No migration needed |

## Deprecated Scripts (52 files)

Last active: August-September 2025

- test_agent_only.py
- test_agent_streaming.py
- test_browser_and_search_tools.py
- test_complete_seeding.py
- test_dashboard_snapshot.py
- test_data_retriever_vector_tools.py
- test_database_api.py
- test_db_provider_seeding.py
- test_duckduckgo_local.py
- test_ecosystem_api_keys.py
- test_ecosystem_seeding.py
- test_function_calling_fix.py
- test_gemini_integration.py
- test_generic_summarization.py
- test_installer_fixes.py
- test_langchain.py
- test_langchain_docker.py
- test_langchain_tools.py
- test_new_seeding.py
- test_ollama_connectivity.py
- test_phase1_improvements.py
- test_phase2_improvements.py
- test_phase3_week1.py
- test_phase3_week2.py
- test_phase3_week3.py
- test_rag_in_container.py
- test_real_tool_use.py
- test_real_web_tools.py
- test_simple_tool_use.py
- test_single_summarization.py
- test_startup_seeding.py
- test_streaming_metadata.py
- test_summary_after_fix.py
- test_summary_system_complete.py
- test_summary_workflow.py
- test_system_agent_api_keys.py
- test_tavily_integration.py
- test_tavily_search.py
- test_tool_config_system.py
- test_tool_functionality.py
- test_tool_import_system.py
- test_tool_registry.py
- test_tool_use.py
- test_user_seeding.py
- test_vector_provider_config.py
- test_vector_provider_public.py
- test_vector_tools_integration.py
- test_vector_tools_simple.py
- test_yaml_provider_importer.py
- test_yaml_system.py

## New Testing Approach

### Using Diagnostics MCP Server

```python
# Via MCP client or agent
tools = ["test_run", "test_list", "test_history"]

# List available tests
await diagnostics.test_list(category="unit")

# Run tests
await diagnostics.test_run(
    category="unit",
    marker="not slow",
    max_failures=5
)

# View history
await diagnostics.test_history(limit=10)
```

### Using pytest directly

```bash
# Run all unit tests
docker exec laborforge-dev-api-1 pytest tests/unit/ -v

# Run specific test file
docker exec laborforge-dev-api-1 pytest tests/unit/services/test_something.py -v

# Run with markers
docker exec laborforge-dev-api-1 pytest tests/ -m "not slow" -v
```

## Cleanup Schedule

These files will be deleted in a future release. If you need functionality from any of these scripts:

1. Check if equivalent tests exist in `tests/`
2. Use the Diagnostics MCP Server tools
3. Create a proper pytest test in `tests/` if needed

## Questions?

Contact the platform team or check `docs/plans/TESTING_MCP_CONSOLIDATION.md` for the full consolidation plan.

---

**2026-07-02:** The deletion promised above was executed. All deprecated
`test_*.py` scripts were removed; only the two "Valuable" scripts remain
(`test_export.py`, `test_file_storage_api.py`) pending migration to
`tests/integration/`.
