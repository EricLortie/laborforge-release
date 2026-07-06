"""Regression test: the local image engine (openai_compatible) is a recognized
provider so its seed-time credential write succeeds.

The local-models overlay's ``ensure_local_image_provider_credential()`` calls
``ecosystem_api_keys.set_api_key("openai_compatible", ...)`` at seed time —
BEFORE the admin ecosystem's ``provider_configs`` are populated. That call gates
on ``provider_registry.is_provider_available()``, which checks the hardcoded
``_ENTRYPOINTS`` allowlist first. Without ``openai_compatible`` in that allowlist
the write failed with "Provider openai_compatible is not supported" and local
image generation could not resolve its endpoint — the exact failure mode that
``ollama`` was already registered to avoid.
"""

from __future__ import annotations

import importlib

from modules.providers.registry import _ENTRYPOINTS, is_provider_available


def test_openai_compatible_in_entrypoints_allowlist():
    # Membership in _ENTRYPOINTS is what makes is_provider_available() short-
    # circuit True before provider_configs exist (the seed-time window).
    assert "openai_compatible" in _ENTRYPOINTS


def test_openai_compatible_is_available_at_seed_time():
    # No DB / provider_configs needed — must be True purely via the allowlist.
    assert is_provider_available("openai_compatible") is True


def test_openai_compatible_entrypoint_is_importable():
    # The entrypoint must resolve to a real client class (openai-compatible
    # engines speak the OpenAI protocol, so the OpenAI client serves them).
    module_path, _, cls_name = _ENTRYPOINTS["openai_compatible"].partition(":")
    mod = importlib.import_module(module_path)
    assert hasattr(mod, cls_name), f"{module_path} has no {cls_name}"


def test_ollama_still_available_unchanged():
    # Guard the sibling precedent this fix mirrors.
    assert is_provider_available("ollama") is True
