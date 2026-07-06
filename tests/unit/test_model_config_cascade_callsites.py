"""Regression guard: every runtime reader of ``model_config.text_generation``
must tolerate the cascade ``{primary, fallbacks}`` shape, not just the legacy
flat ``{provider, model}`` shape.

Why this exists
---------------
``text_generation`` under an ecosystem's ``settings.model_config`` is
polymorphic. The admin ecosystem seeds it as a CASCADE
(``imports/packages/platform/ecosystems/admin/ecosystem.yaml``), and every
tenant cascades to admin, so the ``{primary, fallbacks}`` shape is the
platform steady state.

A raw ``model_config.get("text_generation", {}).get("provider")`` returns
``None`` on that shape. Several call sites used that raw read:

- Circuit-breaker pre-checks (``sub_agent_executor``, ``scheduler``, the two
  workflow nodes, ``agent_outreach_executor``) resolved ``provider=None`` so
  the ``if llm_provider:`` guard was False and the open-circuit check was
  SKIPPED -- agents/tasks/nodes then ran against providers whose breaker was
  open.
- ``inbound_communication_service`` reported ``no_llm_provider_configured``
  and refused to persist/reply to inbound mail.
- ``ecosystem_provider_fallback`` missed the primary provider when building
  the breaker fallback set.
- ``hierarchical_summarizer`` called a non-existent ``get_model_config``
  (AttributeError -> placeholder segment summaries).

The fix routes every read through the shape-tolerant normalizers
``resolve_text_generation_provider_model`` (agent_service) and
``CascadingConfig.get_default_model_config``. The behavioural tests pin those
normalizers on the cascade shape; the source-contract tests pin that each
call site actually uses them, so a future refactor cannot silently
reintroduce the flat read.

Source-contract tests read module text from the repo's ``modules/`` dir by
default; set ``LF_MODULES_ROOT`` to point at a worktree copy when validating
a fix before it lands on ``main``.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from modules.services.entity_management.agent_service import (
    resolve_text_generation_provider_model,
)


# ---------------------------------------------------------------------
# Behavioural: cascade-shaped model_config resolves non-None
# ---------------------------------------------------------------------


# The exact shape the admin ecosystem seeds and every tenant inherits.
CASCADE_TEXT_GENERATION = {
    "primary": {"provider": "openrouter", "model": "deepseek/deepseek-v4-pro"},
    "fallbacks": [
        {"provider": "openrouter", "model": "google/gemini-3.1-flash-lite"},
        {"provider": "openrouter", "model": "moonshotai/kimi-k2.6"},
    ],
}


class TestCascadeResolvesNonNone:
    """The literal bug: feed a cascade-shaped ``model_config`` and assert the
    provider/model resolve non-None where the raw ``.get('provider')`` did not."""

    def test_raw_flat_read_is_none_on_cascade(self):
        """Pin the failure mode the fix closes: the pre-fix flat read returned
        ``None`` on the cascade shape (this is *why* the breaker checks were
        silently skipped)."""
        model_config = {"text_generation": CASCADE_TEXT_GENERATION}
        text_gen = model_config.get("text_generation", {})
        assert text_gen.get("provider") is None
        assert text_gen.get("model") is None

    def test_resolver_recovers_primary_on_cascade(self):
        """The normalized read every call site now uses resolves the primary
        provider/model from the cascade shape."""
        model_config = {"text_generation": CASCADE_TEXT_GENERATION}
        text_gen = model_config.get("text_generation", {})
        provider, model = resolve_text_generation_provider_model(text_gen)
        assert provider == "openrouter"
        assert model == "deepseek/deepseek-v4-pro"

    def test_resolver_still_handles_flat_shape(self):
        """Backward compat: packages not yet migrated to the cascade form keep
        working through the same accessor."""
        text_gen = {"provider": "openrouter", "model": "anthropic/claude-sonnet-4.6"}
        provider, model = resolve_text_generation_provider_model(text_gen)
        assert provider == "openrouter"
        assert model == "anthropic/claude-sonnet-4.6"

    def test_get_default_model_config_unwraps_cascade(self):
        """The other normalizer (used by ``hierarchical_summarizer``) returns a
        normalized flat dict from the cascade shape, so the downstream
        ``.get('provider')`` / ``.get('model')`` reads resolve non-None."""
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        from modules.cascading_config import CascadingConfigManager
        from modules.constants import ADMIN_ECOSYSTEM_ID

        target_id = 42
        target_eco = SimpleNamespace(
            id=target_id,
            settings={"model_config": {"text_generation": CASCADE_TEXT_GENERATION}},
        )
        admin_eco = SimpleNamespace(id=ADMIN_ECOSYSTEM_ID, settings={})

        db = MagicMock()

        def _query_side_effect(_model):
            chain = MagicMock()

            def _filter_side_effect(*_args, **_kwargs):
                filter_chain = MagicMock()
                if not hasattr(_filter_side_effect, "_n"):
                    _filter_side_effect._n = 0
                _filter_side_effect._n += 1
                filter_chain.first.return_value = (
                    target_eco if _filter_side_effect._n == 1 else admin_eco
                )
                return filter_chain

            chain.filter.side_effect = _filter_side_effect
            return chain

        db.query.side_effect = _query_side_effect

        result = CascadingConfigManager(db).get_default_model_config(
            target_id, "text_generation"
        )
        assert result is not None
        assert result.get("provider") == "openrouter"
        assert result.get("model") == "deepseek/deepseek-v4-pro"


# ---------------------------------------------------------------------
# Source contract: each fixed call site must use the normalizer
# ---------------------------------------------------------------------


def _modules_root() -> Path:
    """Locate the repo ``modules/`` dir. Honors ``LF_MODULES_ROOT`` so a
    worktree copy can be validated before the fix reaches ``main``."""
    override = os.environ.get("LF_MODULES_ROOT")
    if override:
        return Path(override)
    # tests/unit/<this file> -> parents[2] == repo root.
    return Path(__file__).resolve().parents[2] / "modules"


def _read(relpath: str) -> str:
    return (_modules_root() / relpath).read_text(encoding="utf-8")


_RESOLVER = "resolve_text_generation_provider_model"

# The five HIGH circuit-breaker pre-check sites. Each held the identical
# raw read; each must now unpack the resolver over ``text_gen``.
CIRCUIT_BREAKER_SITES = [
    "conversations/sub_agent_executor.py",
    "scheduler/__init__.py",
    "workflows/nodes/multi_agent.py",
    "workflows/nodes/agents.py",
    "tasks/agent_outreach_executor.py",
]


@pytest.mark.parametrize("relpath", CIRCUIT_BREAKER_SITES)
def test_circuit_breaker_site_uses_resolver(relpath):
    src = _read(relpath)
    assert f"{_RESOLVER}(text_gen)" in src, (
        f"{relpath} must resolve provider/model via {_RESOLVER}(text_gen). "
        "A raw text_gen.get('provider') returns None on the cascade shape, "
        "making 'if llm_provider:' False and silently skipping the "
        "circuit-breaker pre-check."
    )
    assert 'llm_provider = text_gen.get("provider")' not in src, (
        f"{relpath} still contains the broken flat read "
        "(llm_provider = text_gen.get(\"provider\"))."
    )


def test_inbound_communication_service_uses_resolver():
    src = _read("services/inbound_communication_service.py")
    assert f"{_RESOLVER}(text_gen)" in src, (
        "inbound_communication_service must use the resolver; the flat read "
        "reported no_llm_provider_configured for every cascade-config "
        "ecosystem and refused to reply to inbound mail."
    )
    assert 'llm_provider = text_gen.get("provider")' not in src


def test_ecosystem_provider_fallback_uses_resolver():
    src = _read("services/ecosystem_provider_fallback.py")
    assert f"{_RESOLVER}(text_gen)" in src, (
        "ecosystem_provider_fallback must resolve the primary provider via "
        "the normalizer when building the breaker fallback set."
    )
    assert f"{_RESOLVER}(text_gen_fallback)" in src, (
        "the text_generation_fallback read must be normalized too."
    )
    assert 'if text_gen.get("provider"):' not in src


def test_hierarchical_summarizer_uses_existing_method():
    src = _read("content/hierarchical_summarizer.py")
    assert ".get_default_model_config(" in src, (
        "hierarchical_summarizer must call the real get_default_model_config; "
        "get_model_config does not exist on CascadingConfigManager and "
        "AttributeError'd every segment into a placeholder summary."
    )
    assert ".get_model_config(" not in src, (
        "the non-existent get_model_config call was reintroduced."
    )
