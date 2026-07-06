"""Bootstrap tasks defer via evaluate_launch_convergence (policy-level)."""

from unittest.mock import MagicMock, patch

from modules.launch.convergence_policy import ConvergenceResult, evaluate_launch_convergence


@patch("modules.launch.convergence_policy.get_convergence_config", return_value={"defer_retry_seconds": 120})
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=False)
@patch("modules.launch.convergence_policy.get_platform_convergence_phase", return_value="vectorize")
def test_summarize_work_kind_deferred_in_vectorize(_phase, _seed, _cfg):
    result = evaluate_launch_convergence(MagicMock(), "summarize")
    assert result.allowed is False
    assert result.deferred is True


@patch("modules.launch.convergence_policy.get_convergence_config", return_value={"defer_retry_seconds": 120})
@patch("modules.seeding_gate.is_seeding_in_progress", return_value=False)
@patch("modules.launch.convergence_policy.get_platform_convergence_phase", return_value="vectorize")
def test_rag_work_kind_allowed_in_vectorize(_phase, _seed, _cfg):
    result = evaluate_launch_convergence(MagicMock(), "rag")
    assert result.allowed is True
