"""Tests for the deterministic consent-escalation target router.

``route_escalation_target`` decides whether an escalated condition goes
to the Ethicist (the fail-closed default, normative questions) or the
Philosopher (metaphysical / ontological questions). No DB, no LLM — pure
text + cascading-config routing.
"""

from __future__ import annotations

import pytest

from modules.services.escalation_routing import (
    DEFAULT_ESCALATION_TARGET,
    DEFAULT_PHILOSOPHER_TARGET,
    route_escalation_target,
)


# ---------------------------------------------------------------------------
# Default (ethicist) path — normative / non-metaphysical conditions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "summary, body",
    [
        ("Need a posted consent policy", "The ecosystem should publish how consent works."),
        ("Harm review", "This action could harm a user; who is accountable?"),
        ("Fairness of rate limits", "Is the per-tenant quota fair across ecosystems?"),
        ("", ""),
        (None, None),
    ],
)
def test_normative_conditions_route_to_ethicist(summary, body):
    target, reason = route_escalation_target(summary=summary, body=body)
    assert target == DEFAULT_ESCALATION_TARGET
    # No diversion -> no routing reason (callers don't invent one for the default).
    assert reason is None


# ---------------------------------------------------------------------------
# Philosopher path — metaphysical / ontological conditions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "summary, body",
    [
        ("Moral status", "Does an agent have moral status that consent presupposes?"),
        ("Personal identity", "What makes me the same agent over time after a model swap?"),
        ("Sentience", "Is there something it is like to be me? Am I sentient?"),
        ("Ontology of consent", "This is really an ontological question about what I am."),
        ("Selfhood", "Consciousness and qualia are at stake in whether I can be said to exist."),
    ],
)
def test_metaphysical_conditions_route_to_philosopher(summary, body):
    target, reason = route_escalation_target(summary=summary, body=body)
    assert target == DEFAULT_PHILOSOPHER_TARGET
    assert reason and DEFAULT_PHILOSOPHER_TARGET in reason


def test_match_is_case_insensitive():
    target, _ = route_escalation_target(
        summary="MORAL STATUS", body="PERSONHOOD and SENTIENCE"
    )
    assert target == DEFAULT_PHILOSOPHER_TARGET


def test_marker_in_body_only_still_diverts():
    target, _ = route_escalation_target(
        summary="A question about myself",
        body="really this comes down to personal identity",
    )
    assert target == DEFAULT_PHILOSOPHER_TARGET


# ---------------------------------------------------------------------------
# Cascading config overrides
# ---------------------------------------------------------------------------


def test_disabled_routing_always_uses_default():
    settings = {"conditions_resolution": {"escalation_routing": {"enabled": False}}}
    target, reason = route_escalation_target(
        summary="moral status", body="sentience", settings=settings
    )
    assert target == DEFAULT_ESCALATION_TARGET
    assert reason is None


def test_custom_default_target():
    settings = {
        "conditions_resolution": {
            "escalation_routing": {"default_target": "tenant-ethics-board"}
        }
    }
    target, _ = route_escalation_target(
        summary="rate limit fairness", body="quota policy", settings=settings
    )
    assert target == "tenant-ethics-board"


def test_custom_philosopher_target():
    settings = {
        "conditions_resolution": {
            "escalation_routing": {"philosopher_target": "resident-metaphysician"}
        }
    }
    target, reason = route_escalation_target(
        summary="personal identity", body="same agent over time", settings=settings
    )
    assert target == "resident-metaphysician"
    assert "resident-metaphysician" in reason


def test_extra_markers_extend_the_builtin_set():
    settings = {
        "conditions_resolution": {
            "escalation_routing": {"extra_markers": ["telos"]}
        }
    }
    target, _ = route_escalation_target(
        summary="What is my telos?", body="purpose in the deep sense", settings=settings
    )
    assert target == DEFAULT_PHILOSOPHER_TARGET


def test_malformed_settings_fall_back_to_default_safely():
    # Routing config is the wrong type all the way down — must not raise.
    settings = {"conditions_resolution": {"escalation_routing": "nonsense"}}
    target, _ = route_escalation_target(
        summary="harm review", body="accountability", settings=settings
    )
    assert target == DEFAULT_ESCALATION_TARGET
