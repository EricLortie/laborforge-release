"""Unit tests for the AEP L2 agent-review executor.

Pure-Python: DB mocked, the gate service and LLM invocation patched. The
invariant under test everywhere: review failure moves toward MORE
oversight (escalation/denial), never silent approval — the inverse of the
legacy task_approval_service posture.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.services.approval_gate_service import ApprovalOutcome
from modules.services.oversight_policy_service import (
    OVERSIGHT_LEVEL_RANKS,
    OversightDecision,
)
from modules.services.oversight_review_service import (
    DEFAULT_REVIEWER_SLUGS,
    _parse_verdict,
    _redact_args,
    resolve_reviewer,
    run_agent_review,
)

MOD = "modules.services.oversight_review_service"


def _decision():
    return OversightDecision(
        level="agent_review",
        rank=OVERSIGHT_LEVEL_RANKS["agent_review"],
        enforcement="enforced",
        capability="admin.diagnostics",
        source="policy:admin.*",
        reason="gated for review",
    )


def _outcome(allowed, status, reason=None, request_id="req1"):
    return ApprovalOutcome(
        allowed=allowed, status=status, request_id=request_id,
        reason=reason, approver_user_id=None, decided_at_iso=None,
    )


def _reviewer(slug="guard", agent_id=99):
    return SimpleNamespace(
        id=agent_id, slug=slug, ecosystem_id=1,
        persona="Watchful reviewer.", instructions="Be strict.",
        provider="prov", model="some/model",
    )


# ---------------------------------------------------------------------------
# Verdict parsing — strict, never substring-guessing
# ---------------------------------------------------------------------------


class TestParseVerdict:
    def test_approved(self):
        assert _parse_verdict("APPROVED\nLooks safe.") == ("approved", "Looks safe.")

    def test_denied(self):
        verdict, reason = _parse_verdict("DENIED\nOut of scope.")
        assert verdict == "denied" and reason == "Out of scope."

    def test_rejected_synonym(self):
        assert _parse_verdict("REJECTED — too risky")[0] == "denied"

    def test_decorated_first_line(self):
        assert _parse_verdict("**APPROVED**\nfine")[0] == "approved"

    def test_cannot_approve_is_not_approval(self):
        # The legacy parser's failure mode: substring "approve" in a refusal.
        verdict, _ = _parse_verdict("I cannot approve this action because...")
        assert verdict is None

    def test_garbage_is_unclear(self):
        assert _parse_verdict("As an AI, my analysis is nuanced...") == (None, None)

    def test_empty_is_unclear(self):
        assert _parse_verdict("") == (None, None)
        assert _parse_verdict(None) == (None, None)

    def test_reason_truncated(self):
        verdict, reason = _parse_verdict("DENIED\n" + "x" * 2000)
        assert verdict == "denied" and len(reason) <= 500


# ---------------------------------------------------------------------------
# Reviewer resolution — tenant first, admin cascade, never self
# ---------------------------------------------------------------------------


class TestResolveReviewer:
    def _db(self, results):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = results
        return db

    def test_tenant_reviewer_wins(self):
        tenant_guard = _reviewer("guard", 50)
        db = self._db([tenant_guard])
        found = resolve_reviewer(
            db, ecosystem_id=7, acting_agent_id=3, reviewer_slugs=["guard"],
        )
        assert found is tenant_guard

    def test_admin_fallback(self):
        admin_guard = _reviewer("guard", 60)
        db = self._db([None, admin_guard])  # tenant miss, admin hit
        found = resolve_reviewer(
            db, ecosystem_id=7, acting_agent_id=3, reviewer_slugs=["guard"],
        )
        assert found is admin_guard

    def test_self_review_excluded(self):
        me = _reviewer("guard", 3)
        next_reviewer = _reviewer("ethicist", 4)
        db = self._db([me, None, next_reviewer])
        found = resolve_reviewer(
            db, ecosystem_id=7, acting_agent_id=3,
            reviewer_slugs=["guard", "ethicist"],
        )
        assert found is next_reviewer

    def test_none_available(self):
        db = self._db([None] * 8)
        assert resolve_reviewer(
            db, ecosystem_id=7, acting_agent_id=3,
            reviewer_slugs=list(DEFAULT_REVIEWER_SLUGS),
        ) is None


# ---------------------------------------------------------------------------
# run_agent_review — flow
# ---------------------------------------------------------------------------


def _gate_mock(await_outcome):
    gate = MagicMock()
    gate.create_request.return_value = SimpleNamespace(request_id="req1")
    gate.record_decision.return_value = SimpleNamespace(request_id="req1")
    gate.await_decision = AsyncMock(return_value=await_outcome)
    return gate


def _run(**patches):
    """Run run_agent_review with standard patches; returns coroutine."""
    db = MagicMock()
    return run_agent_review(
        db,
        ecosystem_id=7,
        acting_agent_id=3,
        tool_name="risky_tool",
        server_name="some-server",
        tool_args={"x": 1},
        conversation_id=None,
        decision=_decision(),
    )


class TestRunAgentReview:
    @pytest.mark.asyncio
    async def test_approved_path(self):
        gate = _gate_mock(_outcome(True, "approved", "Looks fine"))
        with patch(f"{MOD}.ApprovalGateService", return_value=gate), \
             patch(f"{MOD}.resolve_reviewer", return_value=_reviewer()), \
             patch(f"{MOD}._reviewer_slugs", return_value=["guard"]), \
             patch(f"{MOD}._invoke_reviewer", new=AsyncMock(return_value="APPROVED\nLooks fine")), \
             patch("modules.tasks._llm_gate.llm_backbone_blocked", return_value=(False, "")):
            outcome = await _run()
        assert outcome.allowed
        # Verdict landed on the gate row attributed to the reviewer agent.
        _, kwargs = gate.record_decision.call_args
        assert kwargs["decision"] == "approved"
        assert kwargs["decision_source"] == "agent:guard"
        # No human notification on the agent path.
        _, ckwargs = gate.create_request.call_args
        assert ckwargs["dispatch_notification"] is False

    @pytest.mark.asyncio
    async def test_denied_path(self):
        gate = _gate_mock(_outcome(False, "denied", "Out of scope"))
        with patch(f"{MOD}.ApprovalGateService", return_value=gate), \
             patch(f"{MOD}.resolve_reviewer", return_value=_reviewer("ethicist")), \
             patch(f"{MOD}._reviewer_slugs", return_value=["ethicist"]), \
             patch(f"{MOD}._invoke_reviewer", new=AsyncMock(return_value="DENIED\nOut of scope")), \
             patch("modules.tasks._llm_gate.llm_backbone_blocked", return_value=(False, "")):
            outcome = await _run()
        assert not outcome.allowed
        assert gate.record_decision.call_args.kwargs["decision_source"] == "agent:ethicist"

    @pytest.mark.asyncio
    async def test_unclear_verdict_escalates_to_human(self):
        gate = _gate_mock(_outcome(False, "timed_out"))
        with patch(f"{MOD}.ApprovalGateService", return_value=gate), \
             patch(f"{MOD}.resolve_reviewer", return_value=_reviewer()), \
             patch(f"{MOD}._reviewer_slugs", return_value=["guard"]), \
             patch(f"{MOD}._invoke_reviewer", new=AsyncMock(return_value="It depends...")), \
             patch("modules.tasks._llm_gate.llm_backbone_blocked", return_value=(False, "")):
            outcome = await _run()
        assert not outcome.allowed
        gate.record_decision.assert_not_called()
        # Escalation notifies humans.
        _, ckwargs = gate.create_request.call_args
        assert ckwargs["dispatch_notification"] is True
        assert "escalated_to_human" in ckwargs["tags"]

    @pytest.mark.asyncio
    async def test_no_reviewer_escalates(self):
        gate = _gate_mock(_outcome(False, "timed_out"))
        with patch(f"{MOD}.ApprovalGateService", return_value=gate), \
             patch(f"{MOD}.resolve_reviewer", return_value=None), \
             patch(f"{MOD}._reviewer_slugs", return_value=["guard"]), \
             patch(f"{MOD}._invoke_reviewer", new=AsyncMock()) as invoke, \
             patch("modules.tasks._llm_gate.llm_backbone_blocked", return_value=(False, "")):
            outcome = await _run()
        assert not outcome.allowed
        invoke.assert_not_called()
        assert gate.create_request.call_args.kwargs["dispatch_notification"] is True

    @pytest.mark.asyncio
    async def test_backbone_down_escalates_without_llm(self):
        gate = _gate_mock(_outcome(False, "timed_out"))
        with patch(f"{MOD}.ApprovalGateService", return_value=gate), \
             patch(f"{MOD}.resolve_reviewer") as resolver, \
             patch(f"{MOD}._invoke_reviewer", new=AsyncMock()) as invoke, \
             patch("modules.tasks._llm_gate.llm_backbone_blocked", return_value=(True, "circuit OPEN")):
            outcome = await _run()
        assert not outcome.allowed
        invoke.assert_not_called()
        resolver.assert_not_called()  # don't even resolve when backbone is down

    @pytest.mark.asyncio
    async def test_internal_error_fails_closed(self):
        with patch(f"{MOD}.ApprovalGateService", side_effect=RuntimeError("boom")):
            outcome = await _run()
        assert not outcome.allowed
        assert outcome.status == "errored"
        assert "request_approval" in (outcome.reason or "")


# ---------------------------------------------------------------------------
# apply_oversight routing (dispatch integration)
# ---------------------------------------------------------------------------


class TestApplyOversight:
    def _decision(self, level, enforcement):
        return OversightDecision(
            level=level, rank=OVERSIGHT_LEVEL_RANKS[level],
            enforcement=enforcement, capability="admin.x",
            source="policy:admin.*", reason="r",
        )

    @pytest.mark.asyncio
    async def test_log_only_agent_review_proceeds_without_review(self):
        from modules.services.oversight_dispatch import apply_oversight

        with patch(f"{MOD}.run_agent_review", new=AsyncMock()) as review:
            error = await apply_oversight(
                MagicMock(), self._decision("agent_review", "log_only"),
                tool_name="t", server_name="s", agent_id=3, ecosystem_id=7,
            )
        assert error is None
        review.assert_not_called()

    @pytest.mark.asyncio
    async def test_enforced_agent_review_approved_proceeds(self):
        from modules.services.oversight_dispatch import apply_oversight

        with patch(
            f"{MOD}.run_agent_review",
            new=AsyncMock(return_value=_outcome(True, "approved")),
        ):
            error = await apply_oversight(
                MagicMock(), self._decision("agent_review", "enforced"),
                tool_name="t", server_name="s", agent_id=3, ecosystem_id=7,
            )
        assert error is None

    @pytest.mark.asyncio
    async def test_enforced_agent_review_denied_blocks_with_reason(self):
        from modules.services.oversight_dispatch import apply_oversight

        with patch(
            f"{MOD}.run_agent_review",
            new=AsyncMock(return_value=_outcome(False, "denied", "Too risky")),
        ):
            error = await apply_oversight(
                MagicMock(), self._decision("agent_review", "enforced"),
                tool_name="t", server_name="s", agent_id=3, ecosystem_id=7,
            )
        assert error is not None
        assert error["oversight"]["review"]["status"] == "denied"
        assert "Too risky" in error["next_steps"]

    @pytest.mark.asyncio
    async def test_enforced_human_approval_still_blocks_flat(self):
        from modules.services.oversight_dispatch import apply_oversight

        error = await apply_oversight(
            MagicMock(), self._decision("human_approval", "enforced"),
            tool_name="t", server_name="s", agent_id=3, ecosystem_id=7,
        )
        assert error is not None
        assert error["oversight"]["level"] == "human_approval"

    @pytest.mark.asyncio
    async def test_autonomous_proceeds(self):
        from modules.services.oversight_dispatch import apply_oversight

        error = await apply_oversight(
            MagicMock(), self._decision("autonomous", "enforced"),
            tool_name="t", server_name="s", agent_id=3, ecosystem_id=7,
        )
        assert error is None


# ---------------------------------------------------------------------------
# Arg redaction
# ---------------------------------------------------------------------------


class TestRedactArgs:
    def test_long_values_truncated(self):
        out = _redact_args({"body": "x" * 5000, "n": 7})
        assert len(out["body"]) < 300
        assert out["n"] == 7

    def test_non_dict_safe(self):
        assert _redact_args(None) == {}
        assert _redact_args("nope") == {}
