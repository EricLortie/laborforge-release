"""
Wiring tests for the LLM-call guardrail layer.

Where ``test_llm_guardrails.py`` verifies the guard logic in isolation,
this file verifies that every entry point in
:mod:`modules.providers.litellm_unified.LiteLLMUnifiedProvider` is wired
to the guardrail module — guard imports present, call sites at every
chokepoint, post-call cost recording at every chokepoint.

A passing unit test on the guard module itself does not prove a future
refactor will keep the wiring intact. These tests do, with a tight
surface that won't false-fire on internal renames.

Two complementary checks:

1. Source-level grep — counts ``_guard_check_llm_request(`` and
   ``_guard_record_llm_cost(`` call sites in ``litellm_unified.py``.
2. Module-attribute check — confirms the guard helpers are actually
   imported into the module namespace (catches accidental aliasing).
"""

from __future__ import annotations


def test_litellm_unified_imports_guard_module():
    """The chokepoint module must import the guard helpers by name."""
    import modules.providers.litellm_unified as m

    src = open(m.__file__, encoding="utf-8").read()
    assert "from modules.providers.llm_guardrails import" in src, (
        "litellm_unified must import the guardrail module"
    )
    # The actual names — alias-renaming is fine, but we check the canonical
    # forms used at the call sites.
    assert hasattr(m, "_guard_check_llm_request"), (
        "expected `_guard_check_llm_request` to be imported into "
        "litellm_unified namespace"
    )
    assert hasattr(m, "_guard_record_llm_cost"), (
        "expected `_guard_record_llm_cost` to be imported into "
        "litellm_unified namespace"
    )


def test_pre_flight_guard_called_at_every_text_entry_point():
    """Each text-call entry point (chat, acompletion, embeddings, chat_stream)
    must invoke the pre-flight guard before dispatching to litellm.
    """
    import modules.providers.litellm_unified as m

    src = open(m.__file__, encoding="utf-8").read()
    # Conservative lower bound: chat, acompletion, embeddings, chat_stream
    # = 4 distinct call sites. We allow ≥ 4 to accommodate future expansion.
    n = src.count("_guard_check_llm_request(")
    assert n >= 4, (
        f"expected ≥ 4 pre-flight guard call sites in litellm_unified, "
        f"found {n}. Wiring may have regressed; check chat / acompletion / "
        f"embeddings / chat_stream."
    )


def test_post_call_cost_recording_at_every_billable_entry_point():
    """Each billable entry point must record the actual post-response cost
    so the rolling-rate and per-conversation guards see real spend.
    """
    import modules.providers.litellm_unified as m

    src = open(m.__file__, encoding="utf-8").read()
    # chat (sync) + acompletion + embeddings + chat_stream + aimage_generation
    # = 5 distinct sites. Allow ≥ 4 (image-gen is best-effort).
    n = src.count("_guard_record_llm_cost(")
    assert n >= 4, (
        f"expected ≥ 4 post-call cost-recording sites in litellm_unified, "
        f"found {n}. Wiring may have regressed; rolling-rate guard will "
        f"underestimate spend."
    )


def test_diagnostics_bypass_also_calls_guard():
    """The one direct-litellm bypass in mcp_servers/diagnostics/server.py
    (vision analysis) must also call the guard so it can't sidestep the
    chokepoint.
    """
    src = open(
        "modules/mcp_servers/diagnostics/server.py", encoding="utf-8"
    ).read() if __import__("os").path.exists(
        "modules/mcp_servers/diagnostics/server.py"
    ) else open(
        "/app/modules/mcp_servers/diagnostics/server.py", encoding="utf-8"
    ).read()
    assert "from modules.providers.llm_guardrails" in src, (
        "diagnostics server's direct-litellm vision call must import "
        "the guardrail module"
    )
    assert "_vision_guard_check(" in src or "check_llm_request(" in src, (
        "diagnostics server must call the guard before its acompletion()"
    )
