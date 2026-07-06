"""Phase 6.4 — chat-handler structured pause shape.

These tests pin three things:

1. The canonical pause vocabulary (``modules/services/credit_pause.py``)
   normalises every flavour of credit-exhaustion / budget-halt error
   to ``"Provider credits exhausted"`` and recognises the same set of
   inputs as the original memory-server helpers.
2. ``ConversationGraphExecutor._build_budget_blocked_error`` carries
   the structured ``paused / retryable / reason`` fields when the
   underlying reason matches the pause vocabulary, while keeping
   pre-existing fields verbatim.
3. ``evaluate_credit_pause_contracts`` now drives the chat handler too
   — so a regression that silently drops the paused/retryable fields
   on the chat surface shows up in the integrity audit, not just in
   the UI.

The graph_executor tests use the no-DB source-pin pattern from
``tests/unit/lifecycle/test_lifecycle_phase_6.py``: read the file,
extract the method by regex, assert substrings. This keeps the suite
fast and runnable in a worktree where the docker / postgres / pgvector
stack isn't reachable.

See ``docs/architecture/RESOURCE_GOVERNANCE_PLAN.md`` Phase 6.4.
"""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import Mock

import pytest


# ---------------------------------------------------------------------------
# Phase 6.4 — credit_pause helpers
# ---------------------------------------------------------------------------


class TestCreditPauseVocabulary:
    """Pin the vocabulary: every input we expect to match must match,
    and the normalised reason must be the user-facing string we ship in
    the chat pause chip."""

    @pytest.mark.parametrize(
        "raw_error",
        [
            "insufficient credits",
            "Insufficient credits - payment required",
            "402 Payment Required",
            "Quota exceeded for openrouter",
            "rate limit reached",
            "Too Many Requests",
            "Provider credits exhausted",
            # Budget-enforcement phrasings from BudgetEnforcementService.
            "Budget halted: daily_exceeded",
            "Budget halted: monthly_exceeded",
            "Daily budget exceeded: $10.00/$10.00",
            "Monthly budget exceeded: $100.00/$100.00",
            # Phase 1.3 projection-rejection reasons from
            # BudgetEnforcementService.reserve().
            "would_exceed_daily_budget: spent=$10 + reserved=$0 + estimate=$0.01 > limit=$10",
            "would_exceed_monthly_budget: spent=$100 + reserved=$0 + estimate=$0.01 > limit=$100",
        ],
    )
    def test_recognised_as_pause(self, raw_error):
        from modules.services.credit_pause import is_credit_pause_error

        assert is_credit_pause_error(raw_error) is True, (
            f"{raw_error!r} should be recognised as a credit-pause situation"
        )

    @pytest.mark.parametrize(
        "raw_error",
        [
            "",
            "Internal Server Error",
            "Connection refused",
            "model not found",
            "agent disabled",
        ],
    )
    def test_not_recognised_as_pause(self, raw_error):
        from modules.services.credit_pause import is_credit_pause_error

        assert is_credit_pause_error(raw_error) is False, (
            f"{raw_error!r} should NOT trigger the pause shape — generic errors "
            "must keep their existing behaviour"
        )

    @pytest.mark.parametrize(
        "raw_error,expected_reason",
        [
            ("insufficient credits", "Provider credits exhausted"),
            ("Payment Required", "Provider credits exhausted"),
            ("Quota exceeded", "Provider credits exhausted"),
            ("Provider credits exhausted", "Provider credits exhausted"),
            ("Budget halted: daily_exceeded", "Provider credits exhausted"),
            ("Daily budget exceeded: $10/$10", "Provider credits exhausted"),
            ("Monthly budget exceeded: $100/$100", "Provider credits exhausted"),
            (
                "would_exceed_daily_budget: spent=$10 + reserved=$0 + estimate=$0.01 > limit=$10",
                "Provider credits exhausted",
            ),
            (
                "would_exceed_monthly_budget: spent=$100 + reserved=$0 + estimate=$0.01 > limit=$100",
                "Provider credits exhausted",
            ),
            ("Rate limit reached", "Provider rate limit reached"),
            ("Too Many Requests", "Provider rate limit reached"),
        ],
    )
    def test_summarises_to_canonical_reason(self, raw_error, expected_reason):
        """Every flavour of credit-exhaustion must collapse to the same
        ``"Provider credits exhausted"`` reason so the UI / client can
        match on a single string. The daily-vs-monthly distinction is
        operator detail, not something a hobby-project user needs to
        see."""
        from modules.services.credit_pause import summarize_pause_reason

        assert summarize_pause_reason(raw_error) == expected_reason


class TestBuildPausedWriteResponse:
    """The MCP / tool-call shape used by memory handlers. Pinned so the
    moved helper preserves the exact shape downstream consumers
    expect."""

    def test_full_shape(self):
        from modules.services.credit_pause import build_paused_write_response

        result = build_paused_write_response("Memory writes", "insufficient credits")
        assert result == {
            "status": "error",
            "paused": True,
            "retryable": True,
            "reason": "Provider credits exhausted",
            "error": "Memory writes temporarily paused: Provider credits exhausted",
            "message": "Memory writes temporarily paused: Provider credits exhausted",
        }


class TestEnrichChatErrorWithPauseShape:
    """The additive helper the chat handler uses: existing fields stay
    verbatim, pause fields splice in only when the reason matches the
    vocabulary."""

    def test_pause_reason_adds_structured_fields(self):
        from modules.services.credit_pause import enrich_chat_error_with_pause_shape

        event = {
            "type": "error",
            "error": "API calls blocked due to budget constraints",
            "conversation_id": 1,
            "code": "BUDGET_EXCEEDED",
            "budget_reason": "Budget halted: daily_exceeded",
        }
        enriched = enrich_chat_error_with_pause_shape(
            event, "Budget halted: daily_exceeded"
        )

        # Existing fields preserved.
        assert enriched["type"] == "error"
        assert enriched["code"] == "BUDGET_EXCEEDED"
        assert enriched["budget_reason"] == "Budget halted: daily_exceeded"
        assert enriched["conversation_id"] == 1
        # Pause fields added.
        assert enriched["paused"] is True
        assert enriched["retryable"] is True
        assert enriched["reason"] == "Provider credits exhausted"

    def test_non_pause_reason_leaves_event_unchanged(self):
        """A generic error string (not in the pause vocabulary) must
        not get the paused/retryable fields — otherwise we'd lie to
        clients that "your platform is broken" is recoverable by
        topping up credits."""
        from modules.services.credit_pause import enrich_chat_error_with_pause_shape

        event = {
            "type": "error",
            "error": "Internal Server Error",
            "conversation_id": 1,
            "code": "INTERNAL_ERROR",
        }
        original = dict(event)
        enriched = enrich_chat_error_with_pause_shape(event, "Internal Server Error")
        assert enriched == original
        assert "paused" not in enriched
        assert "retryable" not in enriched

    def test_none_error_message_is_safe(self):
        from modules.services.credit_pause import enrich_chat_error_with_pause_shape

        event = {"type": "error"}
        enriched = enrich_chat_error_with_pause_shape(event, None)
        assert "paused" not in enriched


# ---------------------------------------------------------------------------
# Phase 6.4 — graph_executor._build_budget_blocked_error
# ---------------------------------------------------------------------------


def _read_graph_executor_source() -> str:
    """Read the file directly so the test doesn't have to import the
    full conversations stack (which pulls in pgvector via models)."""
    p = (
        Path(__file__).resolve().parents[3]
        / "modules"
        / "conversations"
        / "graph_executor.py"
    )
    return p.read_text(encoding="utf-8")


def _extract_method_source(source: str, method_name: str) -> str:
    pattern = re.compile(
        rf"    def {re.escape(method_name)}\(.*?(?=\n    def |\nclass |\Z)",
        re.DOTALL,
    )
    m = pattern.search(source)
    return m.group(0) if m else ""


class TestBudgetBlockedErrorSourcePins:
    """Source-pin tests for ``_build_budget_blocked_error``. The full
    method exercises ConversationGraphExecutor which depends on the
    models stack; pinning the source keeps the regression coverage
    fast and dependency-free."""

    def test_method_exists(self):
        source = _read_graph_executor_source()
        assert "def _build_budget_blocked_error(" in source

    def test_uses_credit_pause_enricher(self):
        """The method must call ``enrich_chat_error_with_pause_shape``
        so the structured fields ride along when applicable."""
        source = _read_graph_executor_source()
        method = _extract_method_source(source, "_build_budget_blocked_error")
        assert method, "couldn't locate _build_budget_blocked_error"
        assert "enrich_chat_error_with_pause_shape" in method, (
            "Budget-blocked errors must run through the credit_pause "
            "enricher so the paused/retryable fields are added when "
            "the reason matches the pause vocabulary."
        )

    def test_preserves_existing_fields(self):
        source = _read_graph_executor_source()
        method = _extract_method_source(source, "_build_budget_blocked_error")
        # The enricher is additive — assert the pre-existing fields are
        # still part of the response dict literal.
        for field in ('"type"', '"error"', '"conversation_id"', '"code"', '"budget_reason"'):
            assert field in method, (
                f"Budget-blocked response must still carry {field}; the "
                "enricher is additive, not a rewrite"
            )

    def test_phase_6_4_reference_in_comments(self):
        """Anchor the design intent — when someone refactors this in
        future, they should see the trail back to the governance
        plan."""
        source = _read_graph_executor_source()
        method = _extract_method_source(source, "_build_budget_blocked_error")
        assert "Phase 6.4" in method or "credit_pause" in method, (
            "Method should anchor back to Phase 6.4 / credit_pause so "
            "the design intent isn't lost in future refactors."
        )


class TestBudgetBlockedErrorBehaviour:
    """Behavioural tests for ``_build_budget_blocked_error``.

    Importing ``modules.conversations.graph_executor`` pulls in the full
    models stack (pgvector + ORM), which isn't available in a bare
    worktree. The tests use ``pytest.importorskip`` so they run in
    docker / CI (where the env has pgvector) and skip cleanly in a
    worktree. The source-pin tests above carry the regression load when
    these skip."""

    @pytest.fixture
    def executor_and_conversation(self):
        # Skip cleanly when running in a bare worktree (no pgvector).
        pytest.importorskip("pgvector")
        from modules.conversations.graph_executor import ConversationGraphExecutor

        executor = ConversationGraphExecutor(Mock())
        conversation = Mock()
        conversation.id = 42
        conversation.ecosystem_id = 7
        return executor, conversation

    def test_budget_halted_returns_paused_shape(self, executor_and_conversation):
        executor, conversation = executor_and_conversation
        event = executor._build_budget_blocked_error(  # pylint: disable=protected-access
            conversation, "Budget halted: daily_exceeded", "BUDGET_EXCEEDED"
        )
        # Existing contract preserved.
        assert event["type"] == "error"
        assert event["code"] == "BUDGET_EXCEEDED"
        assert event["budget_reason"] == "Budget halted: daily_exceeded"
        assert event["conversation_id"] == 42
        # Structured pause shape spliced in.
        assert event["paused"] is True
        assert event["retryable"] is True
        assert event["reason"] == "Provider credits exhausted"

    def test_daily_budget_exceeded_returns_paused_shape(self, executor_and_conversation):
        executor, conversation = executor_and_conversation
        event = executor._build_budget_blocked_error(  # pylint: disable=protected-access
            conversation,
            "Daily budget exceeded: $10.00/$10.00",
            "BUDGET_EXCEEDED",
        )
        assert event["paused"] is True
        assert event["retryable"] is True
        assert event["reason"] == "Provider credits exhausted"

    def test_monthly_budget_exceeded_returns_paused_shape(self, executor_and_conversation):
        executor, conversation = executor_and_conversation
        event = executor._build_budget_blocked_error(  # pylint: disable=protected-access
            conversation,
            "Monthly budget exceeded: $100.00/$100.00",
            "BUDGET_EXCEEDED",
        )
        assert event["paused"] is True
        assert event["retryable"] is True
        assert event["reason"] == "Provider credits exhausted"

    def test_generic_reason_does_not_get_pause_shape(self, executor_and_conversation):
        """If for some reason the upstream surfaces a non-pause string,
        the chat error stays as it was — we don't want to falsely
        promise "top up to resume" when the failure is something
        else."""
        executor, conversation = executor_and_conversation
        event = executor._build_budget_blocked_error(  # pylint: disable=protected-access
            conversation, "some other internal failure", "BUDGET_EXCEEDED"
        )
        assert event["type"] == "error"
        assert event["code"] == "BUDGET_EXCEEDED"
        assert "paused" not in event
        assert "retryable" not in event
        assert "reason" not in event


# ---------------------------------------------------------------------------
# Phase 6.4 — evaluate_credit_pause_contracts integration
# ---------------------------------------------------------------------------


class TestCreditPauseAuditExtension:
    """Pin that the integrity audit now exercises the chat handler too,
    not just the memory MCP handlers. This is the regression net for
    "someone refactored _build_budget_blocked_error and silently
    dropped the paused/retryable fields"."""

    def _read_audit_source(self) -> str:
        p = (
            Path(__file__).resolve().parents[3]
            / "modules"
            / "services"
            / "integrity_audit_helpers.py"
        )
        return p.read_text(encoding="utf-8")

    def test_audit_imports_executor(self):
        """The chat-handler case must drive the real executor's method
        — otherwise the audit isn't actually testing the chat handler.
        """
        source = self._read_audit_source()
        assert "ConversationGraphExecutor" in source, (
            "Audit must drive the chat handler via "
            "ConversationGraphExecutor._build_budget_blocked_error"
        )

    def test_audit_exercises_chat_handler_case(self):
        source = self._read_audit_source()
        assert "_audit_chat_handler_budget_pause" in source
        assert "chat_handler.budget_halt" in source, (
            "Chat-handler audit case should appear in the responses "
            "dict under a stable key so failures point at the right "
            "surface"
        )

    def test_audit_helper_calls_build_budget_blocked_error(self):
        """The audit helper must actually drive
        ``_build_budget_blocked_error`` rather than synthesising its
        own dict — otherwise the regression net doesn't catch a real
        chat-handler change."""
        source = self._read_audit_source()
        assert "_build_budget_blocked_error" in source, (
            "Audit must invoke the real chat-handler method to verify "
            "the structured pause shape"
        )

    def test_audit_uses_budget_halt_string(self):
        """The synthetic reason must look like what
        ``BudgetEnforcementService.check_budget_allowed`` actually
        emits when an ecosystem is halted — otherwise the audit tests
        a code path the runtime never reaches."""
        source = self._read_audit_source()
        assert "Budget halted" in source, (
            "Audit must drive the handler with the same kind of reason "
            "string the BudgetEnforcementService actually emits "
            '("Budget halted: ...")'
        )

    def test_audit_responses_include_chat_handler(self):
        """End-to-end: call the audit, expect the chat-handler case in
        the responses map, with paused/retryable/reason populated.
        Skips in a bare worktree (no pgvector / models stack)."""
        pytest.importorskip("pgvector")
        from modules.services.integrity_audit_helpers import (
            evaluate_credit_pause_contracts,
        )

        result = evaluate_credit_pause_contracts()
        assert "responses" in result
        assert "chat_handler.budget_halt" in result["responses"], (
            "The chat-handler case must surface in the audit responses "
            "so a regression on the chat-handler shape would fail the "
            "audit"
        )

        chat_event = result["responses"]["chat_handler.budget_halt"]
        assert chat_event.get("paused") is True
        assert chat_event.get("retryable") is True
        assert chat_event.get("reason") == "Provider credits exhausted"

    def test_audit_passes_for_chat_handler(self):
        """With Phase 6.4 landed, the full audit should be passing
        (no failures from the chat handler case). If this fails on the
        first introduction of the test, something is wrong with the
        wiring. Skips in a bare worktree."""
        pytest.importorskip("pgvector")
        from modules.services.integrity_audit_helpers import (
            evaluate_credit_pause_contracts,
        )

        result = evaluate_credit_pause_contracts()
        chat_failures = [
            f for f in result["failures"] if "chat_handler" in f
        ]
        assert chat_failures == [], (
            f"Chat handler audit should be clean, got: {chat_failures}"
        )
