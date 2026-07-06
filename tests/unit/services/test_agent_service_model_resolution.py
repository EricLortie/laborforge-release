"""Pin the regression: agent seeding must resolve provider/model from
the new PR #408 ``primary``/``fallbacks`` cascade shape AND from the
per-agent ``settings.model_config.text_generation`` override.

The bug this guards against
---------------------------
Before this fix, two call sites read text-generation config the same
broken way::

    text_gen_config.get("provider")  # flat-shape only
    text_gen_config.get("model")

PR #408 moved every ecosystem-level config — and every per-agent Tier 0
/ Tier 2 override — under a ``primary`` key with ``fallbacks`` siblings.
The direct flat-key lookup silently returned ``None`` from that day on.

Combined with the SEED-mode upsert at ``agent_service.upsert_by_slug``
preserving falsy values, ten admin agents (Curator, Ethicist, Ontologist,
Toolbox, Mem, Philosopher, Robopsychologist, Summarizer, Bot, Alpha)
stayed pinned to ``inclusionai/ling-2.6-flash`` — the exact model PR #408
was migrating away from. Live confirmed on the 2026-05-23 reset window:
``list_agents_using_model("inclusionai/ling-2.6-flash")`` returned 10
rows where it should have returned 0.

The fix exposes ``resolve_text_generation_provider_model`` from
``agent_service`` so the seeder, the create-path fallback, and any
future config reader can share one shape-tolerant accessor.
"""
from __future__ import annotations

import inspect

import pytest

from modules.services.entity_management.agent_service import (
    AgentService,
    resolve_text_generation_provider_model,
)


# ---------------------------------------------------------------------
# resolve_text_generation_provider_model
# ---------------------------------------------------------------------


def test_resolver_handles_new_primary_fallbacks_shape():
    """The new PR #408 cascade shape: read the primary, ignore fallbacks
    (the cascade resolution happens at runtime in
    ``unified_model_resolver``, the seeder only pins the primary)."""
    config = {
        "primary": {"provider": "openrouter", "model": "deepseek/deepseek-v4-pro"},
        "fallbacks": [
            {"provider": "openrouter", "model": "google/gemini-3.1-flash-lite"},
            {"provider": "openrouter", "model": "moonshotai/kimi-k2.6"},
        ],
    }
    provider, model = resolve_text_generation_provider_model(config)
    assert provider == "openrouter"
    assert model == "deepseek/deepseek-v4-pro"


def test_resolver_handles_legacy_flat_shape():
    """Backward compat with packages that haven't been migrated to the
    cascade form. The flat shape must keep working so the fix doesn't
    invalidate older packages mid-migration."""
    config = {"provider": "openrouter", "model": "anthropic/claude-sonnet-4.6"}
    provider, model = resolve_text_generation_provider_model(config)
    assert provider == "openrouter"
    assert model == "anthropic/claude-sonnet-4.6"


def test_resolver_returns_none_pair_for_missing_input():
    """Missing input → ``(None, None)`` so callers chain into the next
    priority source rather than crashing or silently coercing."""
    assert resolve_text_generation_provider_model(None) == (None, None)
    assert resolve_text_generation_provider_model({}) == (None, None)


def test_resolver_returns_none_pair_for_unparseable_input():
    """Defensive: a string or list under text_generation (operator typo)
    yields (None, None), not an exception."""
    assert resolve_text_generation_provider_model("openrouter/deepseek-v4-pro") == (None, None)  # type: ignore[arg-type]
    assert resolve_text_generation_provider_model(["openrouter", "deepseek"]) == (None, None)  # type: ignore[arg-type]


def test_resolver_primary_missing_provider_falls_through_to_none():
    """A primary dict that's missing provider OR model returns None for
    that field — caller chains into the next source rather than
    pinning a half-resolved pair."""
    provider, model = resolve_text_generation_provider_model({"primary": {"provider": "openrouter"}})
    assert provider == "openrouter"
    assert model is None

    provider, model = resolve_text_generation_provider_model({"primary": {"model": "deepseek/deepseek-v4-pro"}})
    assert provider is None
    assert model == "deepseek/deepseek-v4-pro"


def test_resolver_primary_wins_over_flat_when_both_present():
    """If both primary and flat shape are present (mid-migration noise),
    primary wins — that's the canonical post-PR-#408 form."""
    config = {
        "primary": {"provider": "openrouter", "model": "deepseek/deepseek-v4-pro"},
        "provider": "openrouter",
        "model": "inclusionai/ling-2.6-flash",  # legacy stale flat-shape value
    }
    provider, model = resolve_text_generation_provider_model(config)
    assert provider == "openrouter"
    assert model == "deepseek/deepseek-v4-pro"


# ---------------------------------------------------------------------
# Source contract: callers must use the helper (no flat-key regressions)
# ---------------------------------------------------------------------


def test_agent_service_create_uses_resolver_helper():
    """``AgentService.create`` must call ``resolve_text_generation_provider_model``
    when falling back to the ecosystem default — direct flat-key reads
    would re-introduce the silent-None bug for any post-PR-#408
    ecosystem."""
    src = inspect.getsource(AgentService.create)
    assert "resolve_text_generation_provider_model" in src, (
        "AgentService.create must use the shape-tolerant resolver; "
        "direct ``text_gen_config.get('provider')`` reads were the "
        "original bug."
    )


def test_yaml_seeder_uses_resolver_helper():
    """The yaml_seeder fallback must use the resolver too. Pinning the
    contract from outside the module so a future refactor can't drop
    the helper import."""
    import modules.yaml_seeder as yaml_seeder
    src = inspect.getsource(yaml_seeder)
    assert "resolve_text_generation_provider_model" in src, (
        "modules/yaml_seeder.py must import and use "
        "resolve_text_generation_provider_model for both the per-agent "
        "override and the ecosystem fallback. Without it, the new "
        "PR #408 primary/fallbacks shape is invisible to the seeder."
    )


def test_yaml_seeder_reads_per_agent_text_generation_override():
    """Per-agent Tier 0 / Tier 2 overrides live at
    ``settings.model_config.text_generation`` in each agent yaml. The
    seeder must read this layer between the top-level pin and the
    ecosystem fallback — that's the layer PR #408 introduced and the
    original seeder never sees."""
    import modules.yaml_seeder as yaml_seeder
    src = inspect.getsource(yaml_seeder)
    # The seeder must walk into the agent's own settings block, not
    # just the top-level keys.
    assert 'agent_data.get("settings")' in src, (
        "yaml_seeder must read agent_data['settings'] to find the "
        "per-agent text_generation override (PR #408 Tier 0/Tier 2 "
        "pins). Without this, only ecosystem defaults flow through."
    )
    assert '"model_config"' in src and '"text_generation"' in src, (
        "yaml_seeder must walk settings.model_config.text_generation "
        "for per-agent overrides."
    )
