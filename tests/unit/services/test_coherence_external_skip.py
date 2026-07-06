"""Identity-coherence skips external-provider conduit agents.

The prod/dev integration agents (provider='external') are tool conduits with no
persona; running persona-coherence against them is a category error that produced
a spurious "misaligned" integrity flag on prod-integration-agent. Hermetic.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import modules.services.agent_identity_coherence_service as coherence


def _report():
    return SimpleNamespace(status="aligned", aggregate_score=0.9,
                           aggregate_confidence=0.9, total_activity_samples=10)


def test_external_provider_agents_skipped(monkeypatch):
    ext = SimpleNamespace(id=1, slug="prod-integration-agent", provider="external",
                          is_active=True, ecosystem_id=1)
    persona = SimpleNamespace(id=2, slug="auditor", provider="openrouter",
                              is_active=True, ecosystem_id=1)
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = [ext, persona]

    seen = []

    def fake_eval(_db, *, agent_id, window_hours):
        seen.append(agent_id)
        return _report()

    monkeypatch.setattr(coherence, "evaluate_agent_coherence", fake_eval)
    out = coherence.evaluate_ecosystem_coherence(
        db, ecosystem_id=None, window_hours=24, min_samples_per_agent=1
    )
    assert seen == [2]   # external conduit (id=1) skipped; only the persona agent scored
    assert len(out) == 1


def test_null_provider_agent_not_skipped(monkeypatch):
    """A NULL provider must NOT be treated as external — it is a normal agent."""
    a = SimpleNamespace(id=3, slug="x", provider=None, is_active=True, ecosystem_id=1)
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = [a]
    seen = []

    def fake_eval(_db, *, agent_id, window_hours):
        seen.append(agent_id)
        return _report()

    monkeypatch.setattr(coherence, "evaluate_agent_coherence", fake_eval)
    coherence.evaluate_ecosystem_coherence(db, ecosystem_id=None, window_hours=24,
                                           min_samples_per_agent=1)
    assert seen == [3]
