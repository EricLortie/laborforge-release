"""Unit tests for build_resume_cost_tags (Capability B / B1c)."""

from modules.conversations.resume_instrumentation import build_resume_cost_tags


class _Conv:
    def __init__(self, consecutive=0, last_error=None):
        self.consecutive_errors = consecutive
        self.last_execution_error = last_error


def test_clean_turn_returns_none():
    assert build_resume_cost_tags(_Conv(0), {}) is None
    assert build_resume_cost_tags(None, {}) is None


def test_resuming_basic_tags():
    tags = build_resume_cost_tags(_Conv(2, "rate_limited: 429 Too Many Requests"), {})
    assert tags == {
        "resume_attempt": 2,
        "resumed_after_error": "rate_limited: 429 Too Many Requests",
    }


def test_resuming_with_scheduled_task_id():
    tags = build_resume_cost_tags(_Conv(1, "transient: reset"), {"task_id": 777})
    assert tags["original_task_id"] == 777
    assert tags["resume_attempt"] == 1


def test_resuming_picks_alternate_task_keys():
    assert build_resume_cost_tags(_Conv(1, "x"), {"task_execution_id": 9})["original_task_id"] == 9
    assert build_resume_cost_tags(_Conv(1, "x"), {"job_install_id": 3})["original_task_id"] == 3


def test_long_error_is_truncated():
    tags = build_resume_cost_tags(_Conv(1, "z" * 500), {})
    assert len(tags["resumed_after_error"]) == 200


def test_non_int_consecutive_is_safe():
    # Defensive: a junk value must not raise; treated as not-resuming.
    assert build_resume_cost_tags(_Conv("oops"), {}) is None
