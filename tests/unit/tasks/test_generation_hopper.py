"""Unit tests for the generative work hopper gating + engine-appropriate sizing.

Covers the load-bearing pieces of Phase 1: the local image size clamp (so a CPU
engine actually completes), and the single-flight lock (so one engine is never
asked for two generations at once).
"""

from __future__ import annotations

import pytest

from modules.providers.image.openai_compatible_backend import _clamp_local_size
from modules.tasks.generation_gate import single_flight


# ---------------------------------------------------------------------------
# Engine-appropriate size clamp
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "size,expected",
    [
        ("1024x1024", "512x512"),   # square avatar/logo → halved
        ("1792x1024", "512x256"),   # wide cover → longest side capped, 64-aligned
        ("512x512", "512x512"),     # already within cap → unchanged
        ("256x256", "256x256"),     # small → unchanged
    ],
)
def test_clamp_local_size_caps_longest_side(monkeypatch, size, expected):
    monkeypatch.delenv("LF_LOCAL_MODELS_IMAGE_MAX_DIM", raising=False)
    assert _clamp_local_size(size) == expected


def test_clamp_local_size_env_override(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_MODELS_IMAGE_MAX_DIM", "256")
    assert _clamp_local_size("1024x1024") == "256x256"


def test_clamp_local_size_passes_through_unparseable(monkeypatch):
    monkeypatch.delenv("LF_LOCAL_MODELS_IMAGE_MAX_DIM", raising=False)
    assert _clamp_local_size("not-a-size") == "not-a-size"


def test_clamp_local_size_precedence_config_over_env(monkeypatch):
    # Per-ecosystem config (images.generation.max_dimension) wins over the env.
    import modules.providers.image.openai_compatible_backend as backend
    monkeypatch.setenv("LF_LOCAL_MODELS_IMAGE_MAX_DIM", "768")
    monkeypatch.setattr(backend, "_max_dim_from_config", lambda eco: 256)
    assert _clamp_local_size("1024x1024", 5) == "256x256"


def test_clamp_local_size_env_when_no_config(monkeypatch):
    import modules.providers.image.openai_compatible_backend as backend
    monkeypatch.setattr(backend, "_max_dim_from_config", lambda eco: None)
    monkeypatch.setenv("LF_LOCAL_MODELS_IMAGE_MAX_DIM", "768")
    assert _clamp_local_size("1024x1024", 5) == "768x768"


# ---------------------------------------------------------------------------
# Single-flight lock (against the real Redis the dev stack provides)
# ---------------------------------------------------------------------------


def test_interleave_image_work_fairness():
    from modules.tasks.image_generation_tasks import _interleave_image_work

    # Few branding, many avatars: branding is NOT stuck behind every avatar.
    work = _interleave_image_work(["B1"], ["A1", "A2", "A3"])
    assert [k for k, _ in work] == ["branding", "avatar", "avatar", "avatar"]

    # Multiple branding interleave round-robin.
    work2 = _interleave_image_work(["B1", "B2"], ["A1", "A2", "A3"])
    assert [k for k, _ in work2] == ["branding", "avatar", "branding", "avatar", "avatar"]

    # Empty branding → just avatars.
    assert [k for k, _ in _interleave_image_work([], ["A1", "A2"])] == ["avatar", "avatar"]


def test_single_flight_serializes_holders():
    key = "test_generation_hopper_lock"
    with single_flight(key) as first:
        assert first is True
        # A second acquisition while the first is held must be denied.
        with single_flight(key) as second:
            assert second is False
    # After the first releases, the lock is acquirable again.
    with single_flight(key) as third:
        assert third is True
