"""Tests for the per-invocation REQUEST override tier in UnifiedModelResolver.

Pins the Phase-4 model/provider polish behavior: a caller (a job's tier, the
workflow agent-call node, conversation_rules) may recommend a (provider, model)
for one specific call via ``ModelResolutionScope.requested_provider/model``. The
recommendation is honored only when the agent's ``model_override_policy`` allows
it, and it sits ABOVE the agent's own configured model.

Two layers are pinned here:
    1. ``_agent_allows_override`` — the policy gate. Default: system/worker
       agents allow (the batch fleet can be steered to a cheap tier), branded
       agents deny (their model is part of their identity). Explicit
       ``allow``/``deny``/``allowlist:`` override the default. Fail-closed.
    2. ``_request_override`` — requires BOTH fields and a passing gate, else
       ``None`` (resolution falls through to the normal hierarchy).

The override is inert for every existing caller because ``requested_provider``
and ``requested_model`` default to ``None``; nothing changes until a carrier
populates them.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from modules.providers.unified_model_resolver import (
    ModelResolutionScope,
    UnifiedModelResolver,
)

# Reuse the session-patch helper shape from the embedding-isolation suite.
from tests.unit.providers.test_unified_resolver_embedding_isolation import (
    _patch_session,
)


def _agent(*, is_system: bool = False, policy=None):
    """Build a stub agent with the given system flag and override policy."""
    agent = MagicMock()
    agent.id = 7
    agent.is_platform_agent = is_system
    agent.settings = {} if policy is None else {"model_override_policy": policy}
    return agent


FLASH = ("openrouter", "deepseek/deepseek-v4-flash")


# --------------------------------------------------------------------------- #
# _agent_allows_override — the policy gate
# --------------------------------------------------------------------------- #

def test_system_agent_allows_override_by_default():
    """A system/worker agent with no explicit policy allows overrides — the
    ambient fleet can be steered to a cheaper tier per task."""
    resolver = UnifiedModelResolver()
    with _patch_session(_agent(is_system=True)):
        assert resolver._agent_allows_override(7, *FLASH) is True


def test_branded_agent_denies_override_by_default():
    """A non-system (branded/user-facing) agent with no explicit policy denies
    overrides — its configured model is part of its identity."""
    resolver = UnifiedModelResolver()
    with _patch_session(_agent(is_system=False)):
        assert resolver._agent_allows_override(7, *FLASH) is False


def test_explicit_allow_beats_branded_default():
    """An explicit ``allow`` lets a branded agent accept overrides."""
    resolver = UnifiedModelResolver()
    with _patch_session(_agent(is_system=False, policy="allow")):
        assert resolver._agent_allows_override(7, *FLASH) is True


def test_explicit_deny_beats_system_default():
    """An explicit ``deny`` pins even a system agent to its configured model."""
    resolver = UnifiedModelResolver()
    with _patch_session(_agent(is_system=True, policy="deny")):
        assert resolver._agent_allows_override(7, *FLASH) is False


def test_allowlist_honors_listed_model():
    resolver = UnifiedModelResolver()
    policy = "allowlist:deepseek/deepseek-v4-flash,deepseek/deepseek-v4-pro"
    with _patch_session(_agent(policy=policy)):
        assert resolver._agent_allows_override(7, *FLASH) is True


def test_allowlist_rejects_unlisted_model():
    resolver = UnifiedModelResolver()
    with _patch_session(_agent(policy="allowlist:anthropic/claude-sonnet-4.6")):
        assert resolver._agent_allows_override(7, *FLASH) is False


def test_allowlist_matches_provider_qualified_form():
    """An entry written as ``provider/model`` matches too."""
    resolver = UnifiedModelResolver()
    with _patch_session(_agent(policy="allowlist:openrouter/deepseek/deepseek-v4-flash")):
        assert resolver._agent_allows_override(7, *FLASH) is True


def test_no_agent_context_allows():
    """A system/background call with no agent_id has no branded identity to
    protect — the caller's recommendation is honored."""
    resolver = UnifiedModelResolver()
    # No session patch needed — the agent_id=None branch returns before any DB.
    assert resolver._agent_allows_override(None, *FLASH) is True


def test_missing_agent_allows():
    """If the agent row can't be found, default to allowing (no identity to
    protect); the override still has to pass _request_override's both-set gate."""
    resolver = UnifiedModelResolver()
    with _patch_session(None):
        assert resolver._agent_allows_override(7, *FLASH) is True


# --------------------------------------------------------------------------- #
# _request_override — the both-fields-plus-gate wrapper
# --------------------------------------------------------------------------- #

def test_request_override_returns_pair_when_allowed():
    resolver = UnifiedModelResolver()
    scope = ModelResolutionScope(
        ecosystem_id=1,
        agent_id=7,
        requested_provider=FLASH[0],
        requested_model=FLASH[1],
    )
    with _patch_session(_agent(is_system=True)):
        assert resolver._request_override(scope) == FLASH


def test_request_override_none_when_partial():
    """Only one of provider/model set → no override (incomplete recommendation)."""
    resolver = UnifiedModelResolver()
    scope = ModelResolutionScope(
        ecosystem_id=1, agent_id=7, requested_model=FLASH[1]
    )
    # Gate is never consulted for a partial recommendation.
    assert resolver._request_override(scope) is None


def test_request_override_none_when_policy_denies():
    resolver = UnifiedModelResolver()
    scope = ModelResolutionScope(
        ecosystem_id=1,
        agent_id=7,
        requested_provider=FLASH[0],
        requested_model=FLASH[1],
    )
    with _patch_session(_agent(is_system=False)):  # branded → deny by default
        assert resolver._request_override(scope) is None


def test_request_override_none_when_unset():
    """The default scope carries no recommendation — every existing caller hits
    this path, so the override is inert until a carrier populates the fields."""
    resolver = UnifiedModelResolver()
    scope = ModelResolutionScope(ecosystem_id=1, agent_id=7)
    assert resolver._request_override(scope) is None


# --------------------------------------------------------------------------- #
# Primitive wiring — the override must fire inside _resolve_provider /
# _resolve_native_model so EVERY entry point (resolve_model AND the
# get_*_for_capability compat methods graph_factory uses) honors it.
# STEP-0 short-circuits before any ecosystem/agent config lookup.
# --------------------------------------------------------------------------- #

from unittest.mock import patch  # noqa: E402


def _override_scope(agent_id=7):
    return ModelResolutionScope(
        ecosystem_id=1,
        agent_id=agent_id,
        requested_provider=FLASH[0],
        requested_model=FLASH[1],
    )


def test_resolve_provider_applies_override_when_allowed():
    resolver = UnifiedModelResolver()
    with _patch_session(_agent(is_system=True)):
        assert resolver._resolve_provider(_override_scope()) == FLASH[0]


def test_resolve_native_model_applies_override_when_allowed():
    resolver = UnifiedModelResolver()
    with _patch_session(_agent(is_system=True)):
        assert resolver._resolve_native_model(_override_scope(), FLASH[0]) == FLASH[1]


def test_resolve_provider_ignores_override_when_denied():
    """Declined override → STEP 0 is skipped and normal resolution proceeds.
    We stub the agent-provider tier to prove the requested provider was NOT
    used."""
    resolver = UnifiedModelResolver()
    with _patch_session(_agent(is_system=False)), patch.object(
        resolver, "_get_agent_provider", return_value="agent-chosen-provider"
    ):
        assert resolver._resolve_provider(_override_scope()) == "agent-chosen-provider"


def test_get_model_for_capability_threads_override():
    """The compat method graph_factory calls must carry the recommendation
    through to the override (the whole point of Phase 4b)."""
    resolver = UnifiedModelResolver()
    with _patch_session(_agent(is_system=True)):
        model = resolver.get_model_for_capability(
            ecosystem_id=1,
            agent_id=7,
            requested_provider=FLASH[0],
            requested_model=FLASH[1],
        )
    assert model == FLASH[1]


def test_get_provider_for_capability_threads_override():
    resolver = UnifiedModelResolver()
    with _patch_session(_agent(is_system=True)):
        provider = resolver.get_provider_for_capability(
            ecosystem_id=1,
            agent_id=7,
            requested_provider=FLASH[0],
            requested_model=FLASH[1],
        )
    assert provider == FLASH[0]


def test_compat_methods_unchanged_without_request():
    """Sanity: with no recommendation the compat methods don't even consult the
    gate — _request_override returns None before any DB. (Pins inertness for the
    existing graph_factory call site that passes no requested_*.)"""
    resolver = UnifiedModelResolver()
    scope = ModelResolutionScope(ecosystem_id=1, agent_id=7)
    # No session patch: if the gate were consulted it would hit a real DB and
    # error; returning None proves the short-circuit.
    assert resolver._request_override(scope) is None


# --------------------------------------------------------------------------- #
# resolve_tier_override — a job/caller "model tier" maps to a capability, whose
# model is resolved from cascading config, then gated by the agent's policy.
# Tiers never name a model directly (Phase 5 carrier).
# --------------------------------------------------------------------------- #

def _tier_resolver(provider, model):
    """A resolver whose capability resolution returns a fixed (provider, model),
    standing in for the cascading-config lookup."""
    resolver = UnifiedModelResolver()
    resolver.get_provider_for_capability = lambda *a, **k: provider
    resolver.get_model_for_capability = lambda *a, **k: model
    return resolver


def test_tier_none_or_unknown_is_no_override():
    resolver = UnifiedModelResolver()
    assert resolver.resolve_tier_override(1, 7, None) is None
    assert resolver.resolve_tier_override(1, 7, "turbo") is None  # unknown tier


def test_tier_background_resolves_and_gates_allowed():
    resolver = _tier_resolver(*FLASH)
    with _patch_session(_agent(is_system=True)):
        assert resolver.resolve_tier_override(1, 7, "background") == FLASH


def test_tier_economy_alias_maps_to_same_capability():
    resolver = _tier_resolver(*FLASH)
    with _patch_session(_agent(is_system=True)):
        assert resolver.resolve_tier_override(1, 7, "economy") == FLASH


def test_tier_frontier_unconfigured_fails_closed():
    """The frontier/reasoning tier has no seeded model by default — it must fail
    closed (no override), never error or invent a model."""
    resolver = _tier_resolver(None, None)
    with _patch_session(_agent(is_system=True)):
        assert resolver.resolve_tier_override(1, 7, "frontier") is None


def test_tier_applies_to_branded_agent_by_default():
    """A job-authored tier is a deliberate operator routing decision, so it
    applies to a branded agent that hasn't pinned its model — this is how cost
    tiers reach ecosystem agents' scheduled work. (Contrast the general REQUEST
    override, which denies branded-by-default — see
    test_branded_agent_denies_override_by_default.)"""
    resolver = _tier_resolver(*FLASH)
    with _patch_session(_agent(is_system=False)):
        assert resolver.resolve_tier_override(1, 7, "background") == FLASH


def test_tier_declined_only_when_model_explicitly_pinned():
    """An explicit deny still pins the agent's model even against a job tier."""
    resolver = _tier_resolver(*FLASH)
    with _patch_session(_agent(is_system=False, policy="deny")):
        assert resolver.resolve_tier_override(1, 7, "background") is None


def test_tier_is_case_and_whitespace_insensitive():
    resolver = _tier_resolver(*FLASH)
    with _patch_session(_agent(is_system=True)):
        assert resolver.resolve_tier_override(1, 7, "  Background ") == FLASH
