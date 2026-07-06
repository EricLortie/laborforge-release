"""Unit tests for the summary-bootstrap provider-health gate.

Regression coverage for the workflow-agent-call conversation churn: the summary
bootstrap fired every 10-15 min regardless of provider state, so during a
credit-out it manufactured thousands of stub `Workflow agent call: Summarizer`
conversations and poisoned draft reservations for zero summaries. The gate
skips the run when the provider is down — and fails OPEN so a gate bug can never
silently halt summarization.

The gate has two fail-open layers:
  1. The canonical account-wide circuit gate (``llm_backbone_blocked``), which
     treats the provider-level circuit as down on OPEN *and* HALF_OPEN.
  2. The per-ecosystem text_generation model health check
     (``is_provider_healthy``), which only treats OPEN as down.
Layer 1 closes the HALF_OPEN leak that let the 2026-06-13 summary storm slip
through the recurring recovery-probe windows.
"""

from unittest.mock import MagicMock, patch

from modules.tasks.summary_bootstrap_tasks import _summarization_provider_healthy

RESOLVER = "modules.providers.unified_model_resolver.get_unified_resolver"
HEALTH = "modules.services.provider_health_service.is_provider_healthy"
BACKBONE = "modules.tasks._llm_gate.llm_backbone_blocked"


def _resolver(provider="openrouter", model="deepseek/deepseek-v4-flash"):
    r = MagicMock()
    r.get_provider_for_capability.return_value = provider
    r.get_model_for_capability.return_value = model
    return r


def test_gate_blocks_when_provider_unhealthy():
    with patch(BACKBONE, return_value=(False, "")), \
            patch(RESOLVER, return_value=_resolver()), \
            patch(HEALTH, return_value=False):
        assert _summarization_provider_healthy(MagicMock(), None) is False


def test_gate_allows_when_provider_healthy():
    with patch(BACKBONE, return_value=(False, "")), \
            patch(RESOLVER, return_value=_resolver()), \
            patch(HEALTH, return_value=True):
        assert _summarization_provider_healthy(MagicMock(), 8) is True


def test_gate_blocks_when_account_circuit_half_open():
    # Layer 1: the canonical gate reports the account-wide circuit HALF_OPEN.
    # is_provider_healthy would call this healthy (it allows half_open), so the
    # gate must block here on the strength of layer 1 alone — and short-circuit
    # before ever resolving/consulting the per-model layer.
    with patch(BACKBONE, return_value=(True, "provider-level circuit HALF_OPEN for openrouter")), \
            patch(RESOLVER, return_value=_resolver()) as resolver, \
            patch(HEALTH, return_value=True) as health:
        assert _summarization_provider_healthy(MagicMock(), None) is False
        resolver.assert_not_called()
        health.assert_not_called()


def test_gate_fails_open_when_no_model_resolved():
    # Can't resolve a model -> don't block (downstream handles it); never even
    # consults provider health.
    with patch(BACKBONE, return_value=(False, "")), \
            patch(RESOLVER, return_value=_resolver(provider=None, model=None)), \
            patch(HEALTH, return_value=False) as health:
        assert _summarization_provider_healthy(MagicMock(), None) is True
        health.assert_not_called()


def test_gate_fails_open_on_resolver_error():
    with patch(BACKBONE, return_value=(False, "")), \
            patch(RESOLVER, side_effect=RuntimeError("resolver exploded")):
        assert _summarization_provider_healthy(MagicMock(), None) is True


def test_gate_fails_open_on_backbone_check_error():
    # Even the canonical layer must never wedge summarization: if the
    # account-wide check raises, the gate fails open (allows the run) rather
    # than halting the backfill.
    with patch(BACKBONE, side_effect=RuntimeError("circuit query exploded")):
        assert _summarization_provider_healthy(MagicMock(), None) is True
