"""Unit tests for the LLM-backbone gate on the Summarizer worker tasks.

Regression coverage for the 2026-06-13 prod cost incident: the Summarizer agent
made 2,786 LLM calls / 21.8M input tokens (~41% of the run's spend, 83% of all
input tokens) into a flapping/open provider circuit, with 29% of its output
messages returning "[ALL PROVIDERS FAILED] Tried 3 attempt(s)...". The
``summarize_document`` / ``summarize_conversation`` Celery tasks drive that
workflow and previously had NO provider-health gate of their own — only the
bootstrap dispatcher did, and (a) that fires once per cycle while the worker
tasks fan out later on a stagger, and (b) the worker tasks are also reachable
from non-bootstrap triggers (inactivity, API, on-demand processing).

These tasks now consult the canonical account-wide circuit gate
(``skip_if_backbone_down``) at their own execution time and no-op cheaply when
the backbone is account-down, instead of fanning a large prompt across the
3-provider retry chain for a guaranteed failure. The next idempotent bootstrap
tick re-queues the work once the circuit closes.
"""

from unittest.mock import MagicMock, patch

import pytest

from modules.tasks.summary_tasks import summarize_conversation, summarize_document

# The tasks import ``skip_if_backbone_down`` from here at call time, and that
# helper calls ``llm_backbone_blocked`` internally. Patching the low-level check
# exercises the REAL ``skip_if_backbone_down`` dict-building + the task wiring,
# while bypassing the helper's 15s process-local cache and any DB access.
BACKBONE = "modules.tasks._llm_gate.llm_backbone_blocked"

# ``asyncio.run`` is the single entry into all the expensive work (workflow
# trigger + multi-turn Summarizer LLM loop). Asserting it is never reached
# proves the gate short-circuited before any provider call.
ASYNCIO_RUN = "modules.tasks.summary_tasks.asyncio.run"

_EXPECTED_SKIP = {"skipped": True, "reason": "llm_backbone_down"}


def _call(task, **kwargs):
    """Invoke a bound Celery task's function directly.

    ``__wrapped__`` is already bound to the task instance (Celery injects
    ``self``), so we pass only the task kwargs. The gate short-circuits before
    ``self`` is used, so the real task instance is fine.
    """
    return task.__wrapped__(**kwargs)


@pytest.mark.unit
def test_summarize_document_skips_when_backbone_down():
    reason = "provider-level circuit OPEN for openrouter: insufficient credits"
    with patch(BACKBONE, return_value=(True, reason)), patch(ASYNCIO_RUN) as run:
        result = _call(summarize_document, content_id=1, ecosystem_id=2)

    assert result == {**_EXPECTED_SKIP, "detail": reason}
    run.assert_not_called()


@pytest.mark.unit
def test_summarize_conversation_skips_when_backbone_down():
    # HALF_OPEN is treated as down too: this is exactly the leak the softer
    # bootstrap gate (is_provider_healthy) has — it allows half_open, so the
    # storm slipped through the recurring recovery-probe windows.
    reason = "provider-level circuit HALF_OPEN for openrouter: rate limited"
    with patch(BACKBONE, return_value=(True, reason)), patch(ASYNCIO_RUN) as run:
        result = _call(summarize_conversation, conversation_id=1, ecosystem_id=2)

    assert result == {**_EXPECTED_SKIP, "detail": reason}
    run.assert_not_called()


@pytest.mark.unit
def test_summarize_conversation_proceeds_when_backbone_healthy():
    """Healthy backbone -> the gate is transparent; the task moves on to its
    seeding/dedupe logic and never returns the backbone-down sentinel."""
    claim = MagicMock()
    claim.should_queue = False  # dedupe gate returns early, before asyncio.run
    claim.message = "already_queued"
    claim.summary_id = 42

    sess = MagicMock()
    # No operational-prefix conversation row -> falls through to the reservation.
    sess.query.return_value.filter.return_value.first.return_value = None

    with patch(BACKBONE, return_value=(False, "")), patch(
        "modules.seeding_gate.is_seeding_in_progress", return_value=False
    ) as seeding, patch(
        "modules.database.SessionLocal", return_value=sess
    ), patch(
        "modules.services.summary_dedupe_service.begin_summarization_work",
        return_value=claim,
    ) as begin, patch(ASYNCIO_RUN) as run:
        result = _call(summarize_conversation, conversation_id=7, ecosystem_id=3)

    # Got past the backbone gate into the real dispatch logic...
    seeding.assert_called_once()
    begin.assert_called_once()
    # ...and returned via the dedupe path, not the backbone-down sentinel.
    assert result.get("reason") != "llm_backbone_down"
    assert result == {
        "success": True,
        "skipped": True,
        "reason": "already_queued",
        "summary_id": 42,
    }
    run.assert_not_called()
