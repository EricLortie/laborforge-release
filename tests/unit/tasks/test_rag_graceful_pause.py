from types import SimpleNamespace

from modules.tasks.rag_tasks import _is_graceful_rag_pause
from modules.services.threshold_monitor_service import ThresholdMonitorService


def test_rag_pause_classifier_treats_ecosystem_unavailable_as_graceful_pause() -> None:
    assert _is_graceful_rag_pause(
        "RAG system not ready: Ecosystem unavailable: workspace is temporarily unavailable"
    ) is True


def test_rag_pause_classifier_treats_provider_credit_issues_as_graceful_pause() -> None:
    assert _is_graceful_rag_pause(
        "Vector processing failed: Insufficient credits - payment required"
    ) is True


def test_threshold_monitor_ignores_graceful_task_blocks() -> None:
    service = ThresholdMonitorService(db=SimpleNamespace())
    task = SimpleNamespace(
        status="failed",
        error="RAG system not ready: Ecosystem unavailable: workspace is temporarily unavailable",
        last_error=None,
        result=None,
    )

    assert service._is_graceful_task_block(task) is True


def test_threshold_monitor_keeps_real_failures_actionable() -> None:
    service = ThresholdMonitorService(db=SimpleNamespace())
    task = SimpleNamespace(
        status="failed",
        error="Unhandled parser exception while processing content",
        last_error=None,
        result=None,
    )

    assert service._is_graceful_task_block(task) is False


def test_rag_pause_classifier_treats_platform_background_pause_as_graceful() -> None:
    assert _is_graceful_rag_pause(
        "Platform background processing is paused while the admin ecosystem recovers"
    ) is True


def test_threshold_monitor_ignores_platform_background_pause_messages() -> None:
    service = ThresholdMonitorService(db=SimpleNamespace())
    task = SimpleNamespace(
        status="failed",
        error="Platform background processing is paused because provider credits are exhausted",
        last_error=None,
        result=None,
    )

    assert service._is_graceful_task_block(task) is True
