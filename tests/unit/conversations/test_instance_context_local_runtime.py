"""Unit tests for the local-runtime constraint section of build_instance_context.

The constraint mirrors the SMS-modality pattern (see
modules/conversations/modality_prompts.py:_SMS_RULES) — a short directive
that adapts the agent's *output style* without altering persona. It's
gated on the local-models overlay being active, NOT on LABORFORGE_ENV,
so it follows the actual model in use.
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from modules.conversations.instance_context import (
    build_instance_context,
    _LOCAL_RUNTIME_CONSTRAINT,
)


_MIN_CONFIG = {
    "instance": {"id": "lf-dev", "name": "LaborForge Dev", "type": "local"},
    "dev_only_features": [],
}


def _with_overlay(enabled: bool):
    """Patch local_models_overlay.is_enabled to a fixed value."""
    return patch(
        "modules.conversations.instance_context._local_models_overlay_active",
        return_value=enabled,
    )


# ---------------------------------------------------------------------------
# Gated on: overlay active
# ---------------------------------------------------------------------------


def test_constraint_emitted_when_overlay_active():
    with _with_overlay(True):
        out = build_instance_context(config=_MIN_CONFIG)
    assert "Runtime constraint" in out
    assert "host-local model" in out
    # Spot-check a few directives from the constant.
    assert "succinct and direct" in out
    assert "voice and persona" in out


def test_constraint_emitted_in_staging_when_overlay_active():
    """Overlay state, not env name, gates the constraint.

    Edge case: an operator running staging with local models for cost-
    controlled QA should still get the brevity guidance.
    """
    staging_cfg = {
        "instance": {"id": "lf-staging", "name": "Staging", "type": "staging"},
        "dev_only_features": [],
        "environment_differences": {"staging": {}},
    }
    # _env_from_config prefers LABORFORGE_ENV over the yaml instance.type, and
    # the test container ships LABORFORGE_ENV=local. Pin it to staging so the
    # function actually resolves to the staging branch this test is about;
    # otherwise env=local and the "staging environment" line never renders.
    with patch.dict(os.environ, {"LABORFORGE_ENV": "staging"}), _with_overlay(True):
        out = build_instance_context(config=staging_cfg)
    assert "Runtime constraint" in out
    assert "staging environment" in out  # both signals coexist


# ---------------------------------------------------------------------------
# Gated off: overlay inactive
# ---------------------------------------------------------------------------


def test_constraint_omitted_when_overlay_inactive():
    with _with_overlay(False):
        out = build_instance_context(config=_MIN_CONFIG)
    assert "Runtime constraint" not in out
    assert "host-local model" not in out


def test_constraint_omitted_in_prod_even_if_overlay_somehow_active():
    """Prod renders only disabled-capabilities text — no env-text path
    reaches the constraint block. Guards against accidental leakage of
    dev-mode guidance into a production prompt."""
    prod_cfg = {
        "instance": {"id": "lf-prod", "name": "Production", "type": "prod"},
        "environment_differences": {
            "prod": {"capabilities_disabled": [], "mcp_servers_disabled": []}
        },
    }
    # Pin LABORFORGE_ENV=prod: _env_from_config prefers it over yaml
    # instance.type, and the test container's ambient LABORFORGE_ENV=local
    # would otherwise route through the dev/local branch and emit the very
    # constraint this test asserts is suppressed in prod.
    with patch.dict(os.environ, {"LABORFORGE_ENV": "prod"}), _with_overlay(True):
        out = build_instance_context(config=prod_cfg)
    # In prod the function early-returns after rendering disabled caps —
    # the constraint block lives below the staging branch and isn't reached.
    assert "Runtime constraint" not in out


# ---------------------------------------------------------------------------
# Constant content sanity checks
# ---------------------------------------------------------------------------


def test_constraint_keeps_persona_explicit():
    """The platform owner's intent is that the constraint NOT compromise
    persona. This test pins the language in case future edits drift away
    from the contract."""
    assert "voice" in _LOCAL_RUNTIME_CONSTRAINT.lower()
    assert "persona" in _LOCAL_RUNTIME_CONSTRAINT.lower()


def test_constraint_is_short():
    """Keep the block compact — it's in the protected/stable prompt prefix
    and shouldn't eat much of a tight context window."""
    # ~80 tokens worth of text at ~4 chars/token = ~320 chars target.
    # Allow a generous ceiling so editorial tweaks don't break the test,
    # but flag anything that would balloon the section.
    assert len(_LOCAL_RUNTIME_CONSTRAINT) < 800, (
        f"Runtime constraint grew to {len(_LOCAL_RUNTIME_CONSTRAINT)} chars — "
        "this lives in every prompt for every local-mode agent, so keep it tight."
    )
