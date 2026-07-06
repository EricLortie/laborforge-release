"""Unit tests for the effort ("brain ladder") resolver."""

from modules.conversations.effort import (
    DEFAULT_EFFORT,
    EffortLevel,
    coerce_effort,
    effective_max_iterations,
    effort_from_metadata,
    reasoning_effort_param,
    resolve_effort,
)


def test_reasoning_effort_param():
    # Only big/galaxy request thinking; galaxy asks for more.
    assert reasoning_effort_param(resolve_effort("smooth")) is None
    assert reasoning_effort_param(resolve_effort("mid")) is None
    assert reasoning_effort_param(resolve_effort("big")) == "medium"
    assert reasoning_effort_param(resolve_effort("galaxy")) == "high"


def test_default_is_mid():
    assert DEFAULT_EFFORT is EffortLevel.MID


def test_coerce_defaults_to_mid_on_junk():
    assert coerce_effort(None) is EffortLevel.MID
    assert coerce_effort("") is EffortLevel.MID
    assert coerce_effort("bogus") is EffortLevel.MID
    assert coerce_effort(42) is EffortLevel.MID


def test_coerce_accepts_valid_and_is_case_insensitive():
    assert coerce_effort("smooth") is EffortLevel.SMOOTH
    assert coerce_effort("GALAXY") is EffortLevel.GALAXY
    assert coerce_effort(" Big ") is EffortLevel.BIG
    assert coerce_effort(EffortLevel.MID) is EffortLevel.MID


def test_ladder_profiles():
    smooth = resolve_effort("smooth")
    assert smooth.max_iterations == 6
    assert smooth.thinking is False
    assert smooth.strip_optional_instincts is True

    mid = resolve_effort("mid")
    assert mid.max_iterations is None  # use the configured default
    assert mid.thinking is None  # leave the model default alone
    assert mid.strip_optional_instincts is False

    big = resolve_effort("big")
    assert big.max_iterations == 50
    assert big.thinking is True
    assert big.strip_optional_instincts is False

    galaxy = resolve_effort("galaxy")
    assert galaxy.max_iterations == 100
    assert galaxy.thinking is True


def test_effort_from_metadata():
    assert effort_from_metadata({"effort": "big"}).level is EffortLevel.BIG
    assert effort_from_metadata({}).level is EffortLevel.MID
    assert effort_from_metadata(None).level is EffortLevel.MID
    assert effort_from_metadata({"effort": "nope"}).level is EffortLevel.MID


def test_mid_respects_tenant_config_default():
    mid = resolve_effort("mid")
    assert effective_max_iterations(mid, config_default=25) == 25
    assert effective_max_iterations(mid, config_default=40) == 40


def test_overrides_clamp_to_ceiling():
    galaxy = resolve_effort("galaxy")  # requests 100
    assert effective_max_iterations(galaxy, config_default=25, ceiling=60) == 60
    assert effective_max_iterations(galaxy, config_default=25, ceiling=None) == 100
    assert effective_max_iterations(galaxy, config_default=25, ceiling=200) == 100


def test_overrides_respect_floor():
    smooth = resolve_effort("smooth")  # requests 6
    assert effective_max_iterations(smooth, config_default=25) == 6
    assert effective_max_iterations(smooth, config_default=25, floor=10) == 10
