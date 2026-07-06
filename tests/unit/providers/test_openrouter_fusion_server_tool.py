"""OpenRouter Fusion — Phase 2 (per-agent server tool).

Phase 2 keeps an agent's normal model but, for agents that hold the grant,
exposes Fusion as a server-side TOOL the model may call when a turn warrants
multi-model deliberation (cost-aware, opt-in). The grant lives migration-free in
``agent.capabilities`` (a JSONB list).

The wiring lives in ``graph_factory`` at the tool-bind site; the reusable,
provider/agent-gated logic lives in ``modules/providers/fusion.py`` and is what
these tests pin. The actual ChatLiteLLM → litellm → OpenRouter wire delivery is
verified in the full-stack test, not here, so the injection is FAIL-SAFE: any
error returns the original runnable and a normal chat turn is never broken.
"""

from __future__ import annotations

import pytest

from modules.providers.fusion import (
    FUSION_AGENT_CAPABILITY,
    FUSION_SERVER_TOOL_TYPE,
    agent_has_fusion_grant,
    fusion_server_tool,
    maybe_attach_fusion_tool,
)

FUSION = {"type": "openrouter:fusion"}
A_FUNCTION_TOOL = {"type": "function", "function": {"name": "x"}}


class _FakeBound:
    """Mimics a LangChain ``RunnableBinding``: has ``.kwargs`` and ``.bind()``."""

    def __init__(self, kwargs=None, bind_raises=False):
        self.kwargs = dict(kwargs or {})
        self._bind_raises = bind_raises

    def bind(self, **kw):
        if self._bind_raises:
            raise RuntimeError("bind boom")
        return _FakeBound({**self.kwargs, **kw})


class _FakeBare:
    """Mimics a bare chat model: has ``.bind()`` but no ``.kwargs`` yet."""

    def bind(self, **kw):
        return _FakeBound(kw)


class _FakeAgent:
    def __init__(self, capabilities):
        self.capabilities = capabilities


def test_fusion_server_tool_shape():
    assert fusion_server_tool() == FUSION
    assert FUSION_SERVER_TOOL_TYPE == "openrouter:fusion"


@pytest.mark.parametrize(
    "caps,expected",
    [
        (["multi_model_deliberation"], True),
        (["fusion"], True),
        (["openrouter:fusion"], True),
        (["  Fusion  "], True),                 # case/whitespace tolerant
        (["text_generation", "fusion"], True),  # among others
        (["text_generation"], False),
        ([], False),
        (None, False),
        ("fusion", False),                      # a string is not a capability list
        (123, False),
    ],
)
def test_agent_has_fusion_grant(caps, expected):
    assert agent_has_fusion_grant(_FakeAgent(caps)) is expected


def test_appends_to_existing_tools_for_granted_openrouter_agent():
    bound = _FakeBound({"tools": [A_FUNCTION_TOOL]})
    out = maybe_attach_fusion_tool(bound, provider="openrouter", agent=_FakeAgent(["fusion"]))
    assert out is not bound
    assert out.kwargs["tools"] == [A_FUNCTION_TOOL, FUSION]
    # original untouched
    assert bound.kwargs["tools"] == [A_FUNCTION_TOOL]


def test_adds_tools_to_bare_model():
    out = maybe_attach_fusion_tool(_FakeBare(), provider="openrouter", agent=_FakeAgent(["fusion"]))
    assert out.kwargs["tools"] == [FUSION]


def test_preserves_sibling_kwargs():
    bound = _FakeBound({"response_format": {"type": "json_object"}})
    out = maybe_attach_fusion_tool(bound, provider="openrouter", agent=_FakeAgent(["fusion"]))
    assert out.kwargs["response_format"] == {"type": "json_object"}
    assert out.kwargs["tools"] == [FUSION]


def test_idempotent_when_already_present():
    bound = _FakeBound({"tools": [FUSION]})
    out = maybe_attach_fusion_tool(bound, provider="openrouter", agent=_FakeAgent(["fusion"]))
    assert out is bound  # unchanged, same object


def test_noop_for_non_openrouter_provider():
    bound = _FakeBound({"tools": []})
    out = maybe_attach_fusion_tool(bound, provider="anthropic", agent=_FakeAgent(["fusion"]))
    assert out is bound


def test_noop_for_ungranted_agent():
    bound = _FakeBound({"tools": []})
    out = maybe_attach_fusion_tool(bound, provider="openrouter", agent=_FakeAgent(["text_generation"]))
    assert out is bound


def test_failsafe_returns_original_when_bind_raises():
    bound = _FakeBound({"tools": []}, bind_raises=True)
    out = maybe_attach_fusion_tool(bound, provider="openrouter", agent=_FakeAgent(["fusion"]))
    assert out is bound  # error swallowed; chat turn proceeds normally


def test_grant_token_matches_deliberation_capability():
    # The grant token must stay in lockstep with Phase 1's capability value.
    from modules.providers.capability_system import Capability

    assert FUSION_AGENT_CAPABILITY == Capability.DELIBERATION.value
