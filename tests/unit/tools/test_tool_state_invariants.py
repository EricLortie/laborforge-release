"""Resolver invariants -- the algebra EffectiveToolState must always satisfy, so
the toolbox / prompt / awareness-audit that all read from it can't quietly drift
apart. Pure (no DB); the live sweep is scripts/maintenance/audit_tool_awareness.py.
"""
import pytest

from modules.tools.tool_state_resolver import EffectiveToolState, tool_base_name


# (granted, available) combinations spanning disjoint / overlap / subset / empty.
CASES = [
    (set(), set()),
    ({"a", "b"}, set()),
    (set(), {"a", "b"}),
    ({"a", "b", "c"}, {"b", "c", "d"}),
    ({"a"}, {"a"}),
    ({"a", "b"}, {"a", "b"}),
]


def _state(granted, available, fallback=False):
    return EffectiveToolState(
        granted=set(granted), available=set(available), fallback_to_all=fallback
    )


@pytest.mark.parametrize("granted,available", CASES)
def test_usable_is_granted_intersect_available(granted, available):
    assert _state(granted, available).usable == (granted & available)


@pytest.mark.parametrize("granted,available", CASES)
def test_granted_unavailable_is_granted_minus_available(granted, available):
    assert _state(granted, available).granted_unavailable == (granted - available)


@pytest.mark.parametrize("granted,available", CASES)
def test_usable_and_unavailable_partition_granted(granted, available):
    s = _state(granted, available)
    # every granted tool is exactly one of usable / granted_unavailable.
    assert s.usable.isdisjoint(s.granted_unavailable)
    assert (s.usable | s.granted_unavailable) == set(granted)


@pytest.mark.parametrize("granted,available", CASES)
def test_usable_within_granted_and_available(granted, available):
    s = _state(granted, available)
    assert s.usable <= granted
    assert s.usable <= available


@pytest.mark.parametrize("granted,available", CASES)
def test_fallback_yields_available_and_no_unavailable(granted, available):
    # fallback_to_all = the agent may use anything discoverable; nothing is
    # "granted but unavailable" because the grant is no longer the constraint.
    s = _state(granted, available, fallback=True)
    assert s.usable == set(available)
    assert s.granted_unavailable == set()


def test_is_usable_matches_membership_and_normalizes_namespace():
    s = _state({"a", "b"}, {"a"})  # usable = {a}; granted_unavailable = {b}
    assert s.is_usable("a") is True
    assert s.is_usable("social::a") is True   # namespaced -> base "a"
    assert s.is_usable("social.a") is True
    assert s.is_usable("b") is False          # granted but unavailable
    assert s.is_usable("zzz") is False        # not granted at all


def test_filter_usable_keeps_only_usable_tools():
    s = _state({"a", "b"}, {"a"})
    tools = [{"name": "a"}, {"name": "b"}, {"name": "ns::a"}, {"name": "c"}]
    kept = {t["name"] for t in s.filter_usable(tools)}
    assert kept == {"a", "ns::a"}  # b unavailable, c not granted


def test_tool_base_name_strips_one_namespace_and_is_idempotent():
    assert tool_base_name("social::send") == "send"
    assert tool_base_name("social.send") == "send"
    assert tool_base_name("send") == "send"
    assert tool_base_name(tool_base_name("a::b")) == "b"
    assert tool_base_name("  spaced  ") == "spaced"
