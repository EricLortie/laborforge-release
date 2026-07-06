"""Unit tests for build_recovery_context (Capability B / B1b — resume-after-bug)."""

from modules.conversations.recovery_context import build_recovery_context


class _Conv:
    def __init__(self, consecutive=0, last_error=None, cid=42):
        self.consecutive_errors = consecutive
        self.last_execution_error = last_error
        self.id = cid


def test_recovery_context_clean_conversation():
    ctx = build_recovery_context(_Conv(consecutive=0), db=None)
    assert ctx["success"] is True
    assert ctx["resuming"] is False
    assert ctx["consecutive_errors"] == 0
    assert ctx["last_error"] is None
    assert "proceed normally" in ctx["guidance"].lower()
    # No db → health probe skipped, defaults healthy
    assert ctx["backbone_healthy"] is True
    assert ctx["backbone_status"] is None


def test_recovery_context_resuming_after_error():
    ctx = build_recovery_context(
        _Conv(consecutive=1, last_error="rate_limited: 429 Too Many Requests"), db=None
    )
    assert ctx["resuming"] is True
    assert ctx["consecutive_errors"] == 1
    assert ctx["last_error"] == "rate_limited: 429 Too Many Requests"
    assert "resuming" in ctx["guidance"].lower()
    assert ctx["conversation_id"] == 42


def test_recovery_context_repeated_failures():
    ctx = build_recovery_context(_Conv(consecutive=4, last_error="transient: reset"), db=None)
    assert ctx["resuming"] is True
    assert ctx["consecutive_errors"] == 4


def test_recovery_context_handles_none_conversation():
    ctx = build_recovery_context(None, db=None)
    assert ctx["success"] is True
    assert ctx["resuming"] is False
    assert ctx["consecutive_errors"] == 0
    assert ctx["conversation_id"] is None


def test_recovery_context_backbone_probe_is_failsafe_with_db():
    # With a db present the lazy llm_backbone_blocked probe runs; on any failure
    # it must fail safe (healthy) rather than raise. Key is always a bool.
    ctx = build_recovery_context(_Conv(consecutive=1, last_error="x"), db=object())
    assert isinstance(ctx["backbone_healthy"], bool)


def test_recovery_context_is_json_serialisable():
    import json

    ctx = build_recovery_context(_Conv(consecutive=2, last_error="auth: bad key"), db=None)
    # Round-trips cleanly (the tool dumps this to the agent).
    assert json.loads(json.dumps(ctx))["consecutive_errors"] == 2
