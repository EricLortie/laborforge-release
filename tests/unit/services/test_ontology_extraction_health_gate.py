"""Unit tests for the provider-health gate in ontology extraction.

Regression coverage for the "445 extractions, 0 entities" failure mode: the
hourly batch fired up to ~360 LLM calls straight into an open circuit breaker;
each fast-failed to "{}" and was recorded as a *completed* extraction with 0
entities, which the 24h dedup then treated as "already done" — silently
poisoning the backlog.

These tests exercise ``_extract_with_llm`` in isolation (no DB / no Redis):
the service is built via ``__new__`` and its collaborators are stubbed, so the
only thing under test is the gating/branching logic.
"""

from unittest.mock import MagicMock, patch

import pytest

from modules.services.ontology_extraction_service import (
    OntologyExtractionService,
    ProviderUnavailableError,
)

HEALTH_FN = "modules.services.provider_health_service.is_provider_healthy"


def _service():
    """Build a service instance without touching DB/Redis."""
    svc = OntologyExtractionService.__new__(OntologyExtractionService)
    svc.db = MagicMock()
    svc.ecosystem_id = 1
    svc.agent_id = None
    svc.ontology_service = MagicMock()
    svc.ontology_service.get_active_ontology.return_value = {
        "entity_types": [{"name": "Person", "properties": []}],
        "relationship_types": [],
        "extraction_config": {},
    }
    svc._resolve_provider_model = MagicMock(
        return_value=("openrouter", "deepseek/deepseek-v4-pro")
    )
    return svc


def test_raises_when_provider_unhealthy_and_does_not_call_llm():
    """Breaker open at pre-check -> raise, never spend the LLM call."""
    svc = _service()
    svc._call_llm = MagicMock(return_value='{"entities": [], "relationships": []}')
    with patch(HEALTH_FN, return_value=False):
        with pytest.raises(ProviderUnavailableError):
            svc._extract_with_llm("Studs Calvino works at the Club.")
    svc._call_llm.assert_not_called()


def test_raises_when_provider_trips_mid_extraction():
    """Healthy at pre-check but empty result + unhealthy after = mid-call trip."""
    svc = _service()
    svc._call_llm = MagicMock(return_value="{}")  # breaker fast-fail returns "{}"
    # pre-check healthy, post-check unhealthy
    with patch(HEALTH_FN, side_effect=[True, False]):
        with pytest.raises(ProviderUnavailableError):
            svc._extract_with_llm("some text with content")


def test_returns_entities_when_provider_healthy():
    """Happy path: healthy provider + valid JSON -> entities returned."""
    svc = _service()
    svc._call_llm = MagicMock(
        return_value=(
            '{"entities": [{"entity_type": "Person", "name": "Studs", '
            '"confidence": 0.9}], "relationships": []}'
        )
    )
    with patch(HEALTH_FN, return_value=True):
        out = svc._extract_with_llm("Studs Calvino")
    assert len(out["entities"]) == 1
    assert out["entities"][0]["name"] == "Studs"


def test_empty_result_while_healthy_is_genuine_not_skipped():
    """Empty LLM result while provider stays healthy is a real empty extraction,
    not a provider-unavailable skip (must NOT raise)."""
    svc = _service()
    svc._call_llm = MagicMock(return_value='{"entities": [], "relationships": []}')
    with patch(HEALTH_FN, return_value=True):
        out = svc._extract_with_llm("text with no recognizable entities")
    assert out == {"entities": [], "relationships": []}


def test_no_model_configured_returns_empty_without_raising():
    """No provider/model resolved -> empty result, no LLM call, no raise."""
    svc = _service()
    svc._resolve_provider_model = MagicMock(return_value=(None, None))
    svc._call_llm = MagicMock()
    out = svc._extract_with_llm("text")
    assert out == {"entities": [], "relationships": []}
    svc._call_llm.assert_not_called()


def test_no_active_ontology_returns_empty_without_resolving():
    """No active ontology schema -> empty, never even resolves provider."""
    svc = _service()
    svc.ontology_service.get_active_ontology.return_value = None
    svc._resolve_provider_model = MagicMock()
    out = svc._extract_with_llm("text")
    assert out == {"entities": [], "relationships": []}
    svc._resolve_provider_model.assert_not_called()
