"""Drift detector for per-module DEFAULT_* fallback constants.

Several modules keep a module-level ``_DEFAULT_*`` constant that acts as
the last-resort fallback when cascading_config is unreachable
(DB down, tests, module init paths). The authoritative value of those
constants lives in the corresponding ``CascadingConfigManager.get_X_config``
method's default dict.

If the two drift — operator changes the cascading_config default but
forgets the module constant, or vice versa — behavior diverges silently
between the happy path and the fallback path.

These tests assert each pair is kept in sync. When the cascading_config
default is updated, this test will fail and force the module constant
to be updated to match (or vice versa). One source of truth, enforced.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from modules.cascading_config import CascadingConfigManager


def _get_admin_config(method_name: str):
    """Resolve the named ``get_X_config(ecosystem_id=1)`` method without DB.

    We need the *defaults* the method returns when no admin or ecosystem
    config overrides exist. The methods take a real db session but only
    use it for `query(Ecosystem)` calls; we mock the session so the
    method falls through to its hardcoded default block.
    """
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    db.query.return_value.filter.return_value.all.return_value = []
    mgr = CascadingConfigManager(db)
    method = getattr(mgr, method_name)
    result = method(1)
    # Some legacy methods return (dict, source, inherited); unwrap.
    if isinstance(result, tuple) and result and isinstance(result[0], dict):
        return result[0]
    return result


# -----------------------------------------------------------------------------
# memory_store: DEFAULT_HIT_RATE_THRESHOLD
# -----------------------------------------------------------------------------

def test_hit_rate_threshold_matches_cascading_config_default():
    from modules.conversations.memory_store import DEFAULT_HIT_RATE_THRESHOLD

    cfg = _get_admin_config("get_agent_memory_config")
    assert cfg["limits"]["hit_rate_threshold"] == DEFAULT_HIT_RATE_THRESHOLD, (
        "modules.conversations.memory_store.DEFAULT_HIT_RATE_THRESHOLD must "
        "match cascading_config get_agent_memory_config -> limits.hit_rate_threshold"
    )


# -----------------------------------------------------------------------------
# hierarchical_retrieval_service: _DEFAULT_HIERARCHICAL_RECALL_THRESHOLD
# -----------------------------------------------------------------------------

def test_hierarchical_recall_threshold_matches_cascading_config_default():
    from modules.services.hierarchical_retrieval_service import (
        _DEFAULT_HIERARCHICAL_RECALL_THRESHOLD,
    )

    cfg = _get_admin_config("get_rag_capabilities_config")
    assert cfg["hierarchical_retrieval"]["recall_similarity_threshold"] == _DEFAULT_HIERARCHICAL_RECALL_THRESHOLD, (
        "hierarchical_retrieval_service._DEFAULT_HIERARCHICAL_RECALL_THRESHOLD must "
        "match get_rag_capabilities_config -> hierarchical_retrieval.recall_similarity_threshold"
    )


# -----------------------------------------------------------------------------
# graph_executor: DEFAULT_CONSECUTIVE_ERROR_THRESHOLD
# -----------------------------------------------------------------------------

def test_consecutive_error_threshold_matches_cascading_config_default():
    from modules.conversations.graph_executor import DEFAULT_CONSECUTIVE_ERROR_THRESHOLD

    cfg = _get_admin_config("get_circuit_breaker_config")
    assert cfg["llm_provider"]["consecutive_error_threshold"] == DEFAULT_CONSECUTIVE_ERROR_THRESHOLD, (
        "graph_executor.DEFAULT_CONSECUTIVE_ERROR_THRESHOLD must match "
        "get_circuit_breaker_config -> llm_provider.consecutive_error_threshold"
    )


# -----------------------------------------------------------------------------
# tool_circuit_breaker: DEFAULT_FAILURE_THRESHOLD / DEFAULT_RECOVERY_*
# -----------------------------------------------------------------------------

def test_mcp_tool_breaker_defaults_match_cascading_config():
    from modules.mcp.tool_circuit_breaker import ToolCircuitBreakerService

    cfg = _get_admin_config("get_circuit_breaker_config")
    mcp = cfg["mcp_tool"]

    assert mcp["failure_threshold"] == ToolCircuitBreakerService.DEFAULT_FAILURE_THRESHOLD
    assert mcp["recovery_timeout_seconds"] == ToolCircuitBreakerService.DEFAULT_RECOVERY_TIMEOUT_SECONDS
    assert mcp["recovery_success_threshold"] == ToolCircuitBreakerService.DEFAULT_RECOVERY_SUCCESS_THRESHOLD


# -----------------------------------------------------------------------------
# curator/enqueue: _DEFAULT_DEBOUNCE_SECONDS / _DEFAULT_ENQUEUE_CACHE_*
# -----------------------------------------------------------------------------

def test_curator_runtime_defaults_match_cascading_config():
    from modules.curator.enqueue import (
        _DEFAULT_DEBOUNCE_SECONDS,
        _DEFAULT_ENQUEUE_CACHE_MAX_ENTRIES,
        _DEFAULT_ENQUEUE_CACHE_TTL_SECONDS,
    )

    cfg = _get_admin_config("get_curator_runtime_config")
    assert cfg["debounce_seconds"] == _DEFAULT_DEBOUNCE_SECONDS
    assert cfg["enqueue_cache_max_entries"] == _DEFAULT_ENQUEUE_CACHE_MAX_ENTRIES
    assert cfg["enqueue_cache_ttl_seconds"] == _DEFAULT_ENQUEUE_CACHE_TTL_SECONDS


# -----------------------------------------------------------------------------
# seeding_gate: _DEFAULT_SEEDING_GATE_MAX_DURATION_SECONDS / _DEFAULT_WARMUP_PERIOD_SECONDS
# -----------------------------------------------------------------------------

def test_seeding_gate_defaults_match_cascading_config():
    from modules.seeding_gate import (
        _DEFAULT_SEEDING_GATE_MAX_DURATION_SECONDS,
        _DEFAULT_WARMUP_PERIOD_SECONDS,
    )

    cfg = _get_admin_config("get_seeding_gate_config")
    assert cfg["max_duration_seconds"] == _DEFAULT_SEEDING_GATE_MAX_DURATION_SECONDS
    assert cfg["warmup_seconds"] == _DEFAULT_WARMUP_PERIOD_SECONDS


# -----------------------------------------------------------------------------
# task_recovery: module-level constants vs cascading_config
# -----------------------------------------------------------------------------

def test_task_recovery_defaults_match_cascading_config():
    from modules.tasks.task_recovery import (
        ANALYSIS_COOLDOWN_MINUTES,
        CONVERSATION_TASK_TIMEOUT,
        DEFAULT_TASK_TIMEOUT,
        JOB_SCHEDULED_WORK_TIMEOUT,
        MAX_TASKS_PER_RUN,
        MIN_STUCK_TASKS_FOR_ANALYSIS,
        SCHEDULED_TASK_STUCK_THRESHOLD,
        WORKFLOW_TASK_TIMEOUT,
    )

    cfg = _get_admin_config("get_task_recovery_config")
    assert cfg["default_timeout_seconds"] == DEFAULT_TASK_TIMEOUT
    assert cfg["scheduled_work_timeout_seconds"] == JOB_SCHEDULED_WORK_TIMEOUT
    assert cfg["conversation_timeout_seconds"] == CONVERSATION_TASK_TIMEOUT
    assert cfg["workflow_timeout_seconds"] == WORKFLOW_TASK_TIMEOUT
    assert cfg["stuck_threshold_seconds"] == SCHEDULED_TASK_STUCK_THRESHOLD
    assert cfg["min_stuck_for_analysis"] == MIN_STUCK_TASKS_FOR_ANALYSIS
    assert cfg["analysis_cooldown_minutes"] == ANALYSIS_COOLDOWN_MINUTES
    assert cfg["max_per_run"] == MAX_TASKS_PER_RUN


# -----------------------------------------------------------------------------
# memory_store.find_similar_memories signature fallbacks (hardcoded in body)
# -----------------------------------------------------------------------------

def test_find_similar_memories_inline_fallbacks_match_cascading_config():
    """The Optional-None resolver block in `find_similar_memories` has
    inline fallback literals (0.85 / 30 / 50) that activate when both the
    caller didn't pass a value AND cascading_config lookup failed. Those
    fallbacks must match the cascading_config defaults — otherwise an
    operator who tunes the config and a fallback path read different
    values."""
    cfg = _get_admin_config("get_agent_memory_config")
    limits = cfg["limits"]

    # These values are hardcoded inside find_similar_memories' Optional-resolver
    # block. Bump this list whenever you change the inline fallback.
    inline_fallbacks = {
        "similarity_threshold": 0.85,
        "similar_search_days_window": 30,
        "similar_search_max_results": 50,
    }
    for key, expected in inline_fallbacks.items():
        assert limits[key] == expected, (
            f"find_similar_memories inline fallback for `{key}` is {expected} "
            f"but cascading_config defaults it to {limits[key]}. "
            f"Update one to match the other."
        )
