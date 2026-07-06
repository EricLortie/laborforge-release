"""Unit tests for launch convergence policy."""

from unittest.mock import MagicMock, patch

import pytest

from modules.launch.convergence_policy import (
    CONVERGENCE_PHASES,
    evaluate_launch_convergence,
    task_type_to_work_kind,
    _work_kind_allowed_for_phase,
)


@pytest.mark.parametrize(
    "phase,work_kind,allowed",
    [
        ("seed", "infra", True),
        ("seed", "rag", False),
        ("vectorize", "rag", True),
        ("vectorize", "summarize", False),
        ("onboard", "onboard", True),
        ("onboard", "summarize", False),
        ("summarize", "summarize", True),
        ("summarize", "autonomous", False),
        ("active", "autonomous", True),
    ],
)
def test_work_kind_phase_matrix(phase, work_kind, allowed):
    assert _work_kind_allowed_for_phase(phase, work_kind) is allowed


def test_task_type_mapping():
    assert task_type_to_work_kind("rag_document_processing") == "rag"
    assert task_type_to_work_kind("initial_behavioral_interview") == "onboard"
    assert task_type_to_work_kind("document_summarization_backfill") == "summarize"
    assert task_type_to_work_kind("provider_health_probe") == "infra"
    assert task_type_to_work_kind("job_schedule_runner") == "infra"
    assert task_type_to_work_kind("job_scheduled_work") == "autonomous"
    assert task_type_to_work_kind("agent_check_in") == "autonomous"


@patch("modules.seeding_gate.is_in_warmup_period", return_value=False)
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=False)
@patch("modules.launch.convergence_policy.get_platform_convergence_phase", return_value="summarize")
def test_job_schedule_runner_allowed_during_summarize_phase(_phase, _seed, _warmup):
    db = MagicMock()
    result = evaluate_launch_convergence(
        db,
        "autonomous",
        task_type="job_schedule_runner",
        ecosystem_id=1,
    )
    assert result.allowed is True
    assert result.deferred is False


@patch("modules.seeding_gate.is_in_warmup_period", return_value=False)
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=False)
@patch("modules.launch.convergence_policy.get_platform_convergence_phase", return_value="summarize")
def test_job_scheduled_work_deferred_during_summarize_phase(_phase, _seed, _warmup):
    db = MagicMock()
    result = evaluate_launch_convergence(
        db,
        "autonomous",
        task_type="job_scheduled_work",
        ecosystem_id=1,
    )
    assert result.allowed is False
    assert result.deferred is True
    assert "summarize" in (result.reason or "")


@patch("modules.seeding_gate.is_seeding_in_progress", return_value=False)
@patch("modules.launch.convergence_policy.get_platform_convergence_phase", return_value="vectorize")
def test_platform_summarize_deferred_in_vectorize(_phase, _seed):
    db = MagicMock()
    result = evaluate_launch_convergence(db, "summarize")
    assert result.allowed is False
    assert result.deferred is True
    assert "vectorize" in (result.reason or "")


@patch("modules.launch.convergence_policy.get_convergence_config", return_value={"defer_retry_seconds": 120})
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=False)
@patch("modules.seeding_gate.is_in_warmup_period", return_value=False)
@patch("modules.launch.convergence_policy.get_ecosystem_convergence_phase", return_value=None)
@patch("modules.launch.convergence_policy.get_platform_convergence_phase", return_value="active")
def test_create_scope_does_not_block_when_platform_active(_plat, _eco, _warmup, _seed, _cfg):
    db = MagicMock()
    with patch("modules.launch.convergence_policy.LoadStateService") as ls:
        ls.return_value.evaluate_task_policy.return_value = {"allowed": True}
        result = evaluate_launch_convergence(db, "summarize", ecosystem_id=99)
    assert result.allowed is True


def test_all_phases_defined():
    assert list(CONVERGENCE_PHASES) == [
        "seed",
        "vectorize",
        "onboard",
        "summarize",
        "active",
    ]


def test_interview_dispatch_metrics_count_failed_as_attempted():
    from modules.launch.convergence_policy import _interview_dispatch_metrics

    scheduled = MagicMock(status="scheduled")
    failed = MagicMock(status="failed")
    completed = MagicMock(status="completed")

    db = MagicMock()
    query = MagicMock()
    query.filter.return_value = query
    query.all.return_value = [scheduled, failed, completed]
    db.query.return_value = query

    metrics = _interview_dispatch_metrics(db)

    assert metrics["total"] == 3
    assert metrics["scheduled"] == 1
    assert metrics["attempted"] == 2
    assert metrics["dispatched"] == 1


def test_onboard_advance_when_all_interviews_attempted_even_if_failed():
    from modules.launch.convergence_policy import _should_advance_phase

    metrics = {
        "vector_pct": 100.0,
        "summary_pct": 10.0,
    }
    interview_metrics = {
        "total": 2,
        "scheduled": 0,
        "attempted": 2,
        "dispatched": 0,
    }
    config = {
        "vectorize_min_pct": 85,
        "onboard_phase_max_minutes": 180,
        "summarize_min_pct": 50,
        "summarize_phase_max_minutes": 240,
        "vectorize_phase_max_minutes": 120,
    }

    assert _should_advance_phase("onboard", metrics, interview_metrics, config, None) == "summarize"


def test_onboard_advance_when_no_interviews_required():
    from modules.launch.convergence_policy import _should_advance_phase

    metrics = {"vector_pct": 100.0, "summary_pct": 0.0}
    interview_metrics = {
        "total": 0,
        "scheduled": 0,
        "attempted": 0,
        "dispatched": 0,
    }
    config = {
        "vectorize_min_pct": 85,
        "onboard_phase_max_minutes": 180,
    }

    assert _should_advance_phase("onboard", metrics, interview_metrics, config, None) == "summarize"


def test_local_mode_shortens_convergence_timeouts():
    """Local mode floors the phase timeouts so a laptop/lean seed converges in
    minutes instead of freezing for hours on a content gate it can't meet."""
    from modules.launch.convergence_policy import (
        get_convergence_config,
        LOCAL_CONVERGENCE_TIMEOUTS,
        DEFAULT_CONVERGENCE_CONFIG,
    )

    db = MagicMock()
    with patch("modules.launch.convergence_policy.LoadStateService") as LS:
        LS.return_value.config_manager.get_resource_management_config.return_value = ({}, None, None)

        with patch("modules.launch.convergence_policy._local_convergence_mode", return_value=True):
            local_cfg = get_convergence_config(db)
        assert (
            local_cfg["summarize_phase_max_minutes"]
            == LOCAL_CONVERGENCE_TIMEOUTS["summarize_phase_max_minutes"]
        )
        assert (
            local_cfg["vectorize_phase_max_minutes"]
            == LOCAL_CONVERGENCE_TIMEOUTS["vectorize_phase_max_minutes"]
        )
        # Non-timeout knobs (the pct thresholds) keep their defaults.
        assert local_cfg["summarize_min_pct"] == DEFAULT_CONVERGENCE_CONFIG["summarize_min_pct"]

        with patch("modules.launch.convergence_policy._local_convergence_mode", return_value=False):
            prod_cfg = get_convergence_config(db)
        # Prod keeps the long, content-driven timeouts — untouched.
        assert (
            prod_cfg["summarize_phase_max_minutes"]
            == DEFAULT_CONVERGENCE_CONFIG["summarize_phase_max_minutes"]
        )


def test_explicit_operator_config_overrides_local_timeouts():
    """An operator's explicit convergence config wins even over the local floor."""
    from modules.launch.convergence_policy import get_convergence_config

    db = MagicMock()
    explicit = {"autonomy": {"load_state": {"convergence": {"summarize_phase_max_minutes": 33}}}}
    with patch("modules.launch.convergence_policy.LoadStateService") as LS:
        LS.return_value.config_manager.get_resource_management_config.return_value = (explicit, None, None)
        with patch("modules.launch.convergence_policy._local_convergence_mode", return_value=True):
            cfg = get_convergence_config(db)
    assert cfg["summarize_phase_max_minutes"] == 33


def test_vectorize_timeout_blocked_when_zero_progress():
    from modules.launch.convergence_policy import _should_advance_phase
    from datetime import datetime, timezone, timedelta

    metrics = {
        "seeded_docs": 2,
        "vector_ready_docs": 0,
        "vector_pct": 0.0,
    }
    config = {"vectorize_min_pct": 85, "vectorize_phase_max_minutes": 120}
    started = datetime.now(timezone.utc) - timedelta(minutes=130)

    assert _should_advance_phase("vectorize", metrics, {}, config, started) is None


def test_vectorize_timeout_allowed_with_partial_progress():
    from modules.launch.convergence_policy import _should_advance_phase
    from datetime import datetime, timezone, timedelta

    metrics = {
        "seeded_docs": 2,
        "vector_ready_docs": 1,
        "vector_pct": 50.0,
    }
    config = {"vectorize_min_pct": 85, "vectorize_phase_max_minutes": 120}
    started = datetime.now(timezone.utc) - timedelta(minutes=130)

    assert _should_advance_phase("vectorize", metrics, {}, config, started) == "onboard"


def test_local_convergence_mode_is_prod_safe_on_error():
    """Detection failure must resolve to False in prod so it can never shorten prod."""
    import os
    from unittest.mock import patch

    from modules.launch.convergence_policy import _local_convergence_mode

    db = MagicMock()
    with patch.dict(os.environ, {"LABORFORGE_ENV": "prod"}, clear=False):
        with patch("modules.local_models_overlay.is_local_mode_active", side_effect=RuntimeError("boom")):
            assert _local_convergence_mode(db) is False


def test_local_convergence_mode_non_prod_without_overlay():
    import os
    from unittest.mock import patch

    from modules.launch.convergence_policy import _local_convergence_mode

    db = MagicMock()
    with patch.dict(os.environ, {"LABORFORGE_ENV": "minimal"}, clear=False):
        with patch("modules.local_models_overlay.is_local_mode_active", return_value=False):
            assert _local_convergence_mode(db) is True
