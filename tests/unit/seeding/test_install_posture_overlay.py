"""Unit tests for the install-posture overlay — the "who is this install for?"
axis (solo | team | community).

Covers the pure settings transform (marker + feature-flag defaults per
posture), the human-user seed gate, and env parsing. The DB-writing
apply_post_seed mirrors creation_gates_overlay (same flag_modified/flush
pattern) and is exercised by the seeder integration path; here we lock the
decision logic that determines what a clone ships.
"""

from __future__ import annotations

import pytest

from modules.seeding import install_posture_overlay as ipo


# --- get_install_posture / env parsing --------------------------------------

def test_unset_posture_is_none(monkeypatch):
    monkeypatch.delenv("LF_INSTALL_POSTURE", raising=False)
    assert ipo.get_install_posture() is None


@pytest.mark.parametrize("val,expected", [
    ("solo", "solo"), ("team", "team"), ("community", "community"),
    ("autonomous", "autonomous"), ("TEAM", "team"), ("  Autonomous  ", "autonomous"),
])
def test_valid_postures(monkeypatch, val, expected):
    monkeypatch.setenv("LF_INSTALL_POSTURE", val)
    assert ipo.get_install_posture() == expected


def test_invalid_posture_is_none(monkeypatch):
    monkeypatch.setenv("LF_INSTALL_POSTURE", "enterprise")
    assert ipo.get_install_posture() is None


# --- human-seeding gate (the PII decision) ----------------------------------

@pytest.mark.parametrize("posture,seeds", [
    (None, True), ("solo", True), ("team", False), ("community", False), ("autonomous", False),
])
def test_human_seed_gate(posture, seeds):
    assert ipo.install_posture_seeds_humans(posture) is seeds


# --- apply_to_settings: marker + feature flags ------------------------------

def test_solo_writes_marker_but_no_flag_changes():
    # solo records an explicit marker (better than null in the audit) but leaves
    # every feature flag exactly as the seed set it — behaviorally the baseline.
    base = {"feature_flags": {"registration": {"public_signup_enabled": False}}}
    out = ipo.apply_to_settings(base, "solo")
    assert out["install_posture"] == "solo"
    assert out["feature_flags"] == base["feature_flags"]  # flags untouched
    # unset (None) is a true no-op — no marker, no changes.
    assert ipo.apply_to_settings(base, None) == base


def test_team_marker_and_flags():
    out = ipo.apply_to_settings({}, "team")
    assert out["install_posture"] == "team"
    ff = out["feature_flags"]
    assert ff["registration"]["public_signup_enabled"] is False
    assert ff["user_management"]["admin_can_create_users"] is True
    # team explicitly CLOSES ecosystem creation (members join, they don't spawn
    # whole ecosystems).
    assert ff["ecosystem_management"]["creation_enabled"] is False


def test_community_opens_registration_and_creation():
    out = ipo.apply_to_settings({}, "community")
    assert out["install_posture"] == "community"
    ff = out["feature_flags"]
    assert ff["registration"]["public_signup_enabled"] is True
    assert ff["ecosystem_management"]["creation_enabled"] is True


def test_autonomous_closes_everything_human():
    # Agents are the population; humans observe. Every human door is closed.
    out = ipo.apply_to_settings({}, "autonomous")
    assert out["install_posture"] == "autonomous"
    ff = out["feature_flags"]
    assert ff["registration"]["public_signup_enabled"] is False
    assert ff["user_management"]["admin_can_create_users"] is False
    assert ff["ecosystem_management"]["creation_enabled"] is False
    # and autonomous does not seed the maintainer's people
    assert ipo.install_posture_seeds_humans("autonomous") is False


def test_apply_preserves_unrelated_settings():
    base = {"theme": {"preset": "forge"}, "feature_flags": {"agent_management": {"creation_enabled": False}}}
    out = ipo.apply_to_settings(base, "community")
    # untouched keys survive
    assert out["theme"] == {"preset": "forge"}
    # pre-existing unrelated flag survives alongside the new ones
    assert out["feature_flags"]["agent_management"]["creation_enabled"] is False
    assert out["feature_flags"]["registration"]["public_signup_enabled"] is True


def test_apply_is_pure_no_mutation():
    base = {"feature_flags": {"registration": {"public_signup_enabled": False}}}
    snapshot = {"feature_flags": {"registration": {"public_signup_enabled": False}}}
    ipo.apply_to_settings(base, "community")
    assert base == snapshot  # input dict untouched
