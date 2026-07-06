"""Unit tests for the Diffusers local image backend (second local provider)."""

from __future__ import annotations

import pytest

from modules.providers.image.diffusers_backend import (
    DEFAULT_DIFFUSERS_ENDPOINT,
    DiffusersBackend,
)
from modules.providers.image.factory import _REGISTRY, get_image_backend


class _Spec:
    def __init__(self, overrides=None):
        self.overrides = overrides or {}


def test_registered_under_diffusers_key():
    assert _REGISTRY.get("diffusers") is DiffusersBackend


def test_factory_resolves_diffusers_backend():
    backend = get_image_backend(
        provider_name="diffusers", ecosystem_id=1, call_spec=_Spec(), model_name="sd"
    )
    assert isinstance(backend, DiffusersBackend)


def test_endpoint_prefers_call_spec_override():
    b = DiffusersBackend(
        ecosystem_id=1,
        call_spec=_Spec({"api_base": "http://custom-diffusers:9000/"}),
        provider_name="diffusers",
        model_name="sd",
    )
    assert b._resolve_endpoint() == "http://custom-diffusers:9000"


def test_endpoint_falls_back_to_default(monkeypatch):
    monkeypatch.delenv("LF_DIFFUSERS_ENDPOINT", raising=False)
    # ecosystem_id=None makes the credential lookup a no-op (soft) → env → default.
    b = DiffusersBackend(
        ecosystem_id=None, call_spec=_Spec(), provider_name="diffusers", model_name="sd"
    )
    assert b._resolve_endpoint() == DEFAULT_DIFFUSERS_ENDPOINT


def test_endpoint_env_override(monkeypatch):
    monkeypatch.setenv("LF_DIFFUSERS_ENDPOINT", "http://host.docker.internal:18081")
    b = DiffusersBackend(
        ecosystem_id=None, call_spec=_Spec(), provider_name="diffusers", model_name="sd"
    )
    assert b._resolve_endpoint() == "http://host.docker.internal:18081"


@pytest.mark.asyncio
async def test_test_mode_returns_stub(monkeypatch):
    monkeypatch.setenv("TEST_MODE", "true")
    b = DiffusersBackend(
        ecosystem_id=1,
        call_spec=_Spec({"api_base": "http://diffusers:8000"}),
        provider_name="diffusers",
        model_name="sd",
    )
    result = await b.generate(prompt="a red apple", size="1024x1024")
    assert result.image_bytes  # stub PNG bytes
    assert result.provider_name == "diffusers"
    assert result.model_name == "sd"
    assert result.litellm_model == "diffusers/sd"
    assert result.cost_usd == 0.0
    assert result.extra.get("stub") is True
