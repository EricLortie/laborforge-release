"""Unit tests for default-boot operating modes — Capability A / B-2.

Covers the pure helpers: the ``is_mode_allowed_for_agent`` semantics change (a
config-only ``mode_policy`` dict is not a restriction) and ``default_mode_for_agent``.
The resolver fallback wiring (``resolve_operating_mode`` → default) and the
graph_factory default-aware pin gate are exercised end-to-end by the stack
integration test (they import ``modules.models`` for the DB lookup).
"""
from types import SimpleNamespace

from modules.conversations.operating_mode_resolver import (
    default_mode_for_agent,
    is_mode_allowed_for_agent,
    is_mode_pinned,
)


def _agent(policy="__unset__"):
    settings = {} if policy == "__unset__" else {"mode_policy": policy}
    return SimpleNamespace(id=1, ecosystem_id=1, settings=settings)


# --- is_mode_allowed_for_agent: the B-2 semantics change ---

def test_config_only_dict_is_not_a_restriction():
    # a dict carrying default / pinned but no allowlist permits any mode
    assert is_mode_allowed_for_agent(_agent({"default": "respond"}), "investigate") is True
    assert is_mode_allowed_for_agent(_agent({"pinned": ["respond"]}), "anything") is True


def test_allowlist_still_gates():
    a = _agent({"allowlist": ["investigate"]})
    assert is_mode_allowed_for_agent(a, "investigate") is True
    assert is_mode_allowed_for_agent(a, "respond") is False


def test_deny_allow_and_unset_unchanged():
    assert is_mode_allowed_for_agent(_agent("deny"), "x") is False
    assert is_mode_allowed_for_agent(_agent("allow"), "x") is True
    assert is_mode_allowed_for_agent(_agent(), "x") is True  # no policy set


# --- default_mode_for_agent ---

def test_default_returned_when_set_and_allowed():
    assert default_mode_for_agent(_agent({"default": "respond"})) == "respond"


def test_default_none_when_unset_or_non_dict():
    assert default_mode_for_agent(_agent({"pinned": ["x"]})) is None  # dict, no default
    assert default_mode_for_agent(_agent()) is None                   # no policy
    assert default_mode_for_agent(_agent("allow")) is None            # string policy


def test_default_ignored_when_contradicts_allowlist():
    # a default outside the allowlist is ignored, never silently forced
    a = _agent({"allowlist": ["investigate"], "default": "respond"})
    assert default_mode_for_agent(a) is None


def test_default_honored_with_consistent_allowlist():
    a = _agent({"allowlist": ["respond"], "default": "respond"})
    assert default_mode_for_agent(a) == "respond"


def test_blank_default_is_none():
    assert default_mode_for_agent(_agent({"default": "   "})) is None
    assert default_mode_for_agent(_agent({"default": 123})) is None  # non-string


# --- the customer-facing contract: a pinned default ---

def test_pinned_default_contract():
    """'boots into respond, pinned' — the default resolves AND is pinned."""
    a = _agent({"default": "respond", "pinned": ["respond"]})
    assert default_mode_for_agent(a) == "respond"        # boots into it
    assert is_mode_pinned(a, {}, "respond") is True       # and cannot self-exit
    # a non-default, non-pinned mode is neither defaulted nor pinned
    assert is_mode_pinned(a, {}, "investigate") is False
