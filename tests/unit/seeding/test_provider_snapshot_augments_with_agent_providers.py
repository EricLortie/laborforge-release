"""Regression test: snapshot bootstrap pulls providers from agents too.

The May 2026 reset audit caught `providers.agent_model_catalog_missing` FAILs
for (brand, openrouter) and (social, openrouter). Both ecosystems list only
`elevenlabs` in `provider_configs` (voice provider only); their agents are
configured with `provider="openrouter"`. The previous enumeration in
`_seed_model_snapshots_from_catalog` walked only `eco.settings.provider_configs`,
so the LLM provider snapshots were never created and the integrity check fired.

The fix augments `provider_names` with the distinct providers from agents in
the ecosystem.

Source-level test is enough — the agent table query and the dedup logic are
the surface area we want to lock down. A behavioral test would need to spin
up a fake catalog + agents, which is brittle and slow.
"""

from __future__ import annotations

from pathlib import Path


_TARGET = (
    Path(__file__).resolve().parents[3]
    / "modules"
    / "seed_provider_models.py"
)


def _read_source() -> str:
    return _TARGET.read_text(encoding="utf-8")


def test_snapshot_bootstrap_queries_agent_providers():
    source = _read_source()

    bootstrap_idx = source.find("def _seed_model_snapshots_from_catalog")
    assert bootstrap_idx >= 0
    end_idx = source.find("\ndef ", bootstrap_idx + 1)
    body = source[bootstrap_idx:end_idx] if end_idx > bootstrap_idx else source[bootstrap_idx:]

    # The augmentation must query the agents table.
    assert "Agent.provider" in body, (
        "Snapshot bootstrap must read providers from the agents table "
        "to cover ecosystems whose agents use a provider not listed in "
        "their settings.provider_configs (e.g., brand/social using "
        "openrouter while only elevenlabs is configured for voice)."
    )
    assert "Agent.ecosystem_id == ecosystem_id" in body, (
        "The agent query must be scoped to the current ecosystem."
    )


def test_snapshot_bootstrap_dedups_with_existing_provider_names():
    """Augmentation must not double-add providers already in the list."""
    source = _read_source()

    bootstrap_idx = source.find("def _seed_model_snapshots_from_catalog")
    end_idx = source.find("\ndef ", bootstrap_idx + 1)
    body = source[bootstrap_idx:end_idx] if end_idx > bootstrap_idx else source[bootstrap_idx:]

    assert "if ap and ap not in provider_names" in body, (
        "Augmentation must dedup against the existing provider_names list "
        "so we don't re-process providers already enumerated from settings."
    )
