"""Post-seed audit must not kick summarize while vectorization is pending."""

from unittest.mock import MagicMock, patch

from modules.launch.convergence_policy import ConvergenceResult, summarize_allowed_for_audit


@patch("modules.launch.convergence_policy.evaluate_launch_convergence")
@patch("modules.launch.convergence_policy._audit_metrics")
def test_summarize_allowed_false_when_vector_pending(mock_metrics, mock_eval):
    mock_eval.return_value = ConvergenceResult(allowed=True)
    mock_metrics.return_value = {"vector_pending_docs": 3}
    db = MagicMock()
    assert summarize_allowed_for_audit(db) is False


@patch("modules.launch.convergence_policy.evaluate_launch_convergence")
@patch("modules.launch.convergence_policy._audit_metrics")
def test_summarize_allowed_when_clear(mock_metrics, mock_eval):
    mock_eval.return_value = ConvergenceResult(allowed=True)
    mock_metrics.return_value = {"vector_pending_docs": 0}
    db = MagicMock()
    assert summarize_allowed_for_audit(db) is True


@patch("modules.seeding.post_seed_content_audit.time.sleep")
@patch("modules.seeding.post_seed_content_audit._kick_summary_bootstrap")
@patch("modules.seeding.post_seed_content_audit.collect_post_seed_content_audit")
@patch("modules.seeding.post_seed_content_audit.SessionLocal")
@patch("modules.launch.convergence_policy.summarize_allowed_for_audit", return_value=False)
def test_no_summary_kick_when_convergence_blocks(_allow, _session, _collect, _kick, _sleep):
    _collect.return_value = {
        "success": False,
        "totals": {
            "vector_pending_docs": 12,
            "summary_gap_docs": 5,
        },
    }
    _session.return_value = MagicMock()
    from modules.seeding.post_seed_content_audit import run_post_seed_content_audit

    run_post_seed_content_audit(
        wait_timeout_seconds=1,
        poll_interval_seconds=0,
    )
    _kick.assert_not_called()
