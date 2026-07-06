"""Regression test: ``agents.identity_coherence`` integrity check is wired.

We assert:

1. The platform integrity service registers the new check by check_key.
2. The dispatch list calls ``_check_agent_identity_coherence`` from the
   ``run_full_check`` orchestration.
3. The check is in the ``overrideable_keys`` set so seed finalization
   without LLM credits doesn't trip the gate.

Source-level test because the integrity service's class is built with
mixin-style monkey-patching that's awkward to spin up in isolation, and
the *wiring* is what we want to lock down — the scorer behavior is
covered by ``test_agent_identity_coherence_service.py``.
"""

from __future__ import annotations

from pathlib import Path


_INTEGRITY = (
    Path(__file__).resolve().parents[3]
    / "modules"
    / "services"
    / "platform_integrity_service.py"
)


def _read_source() -> str:
    return _INTEGRITY.read_text(encoding="utf-8")


def test_integrity_check_impl_function_exists():
    source = _read_source()
    assert "def _check_agent_identity_coherence_impl(" in source, (
        "The integrity impl function must exist; without it the dispatch "
        "lambda below has nothing to call."
    )


def test_integrity_check_dispatched_from_run_full_check():
    """The orchestration loop in run_full_check (the dispatch list of
    `_safe_check` calls) must include the new check."""
    source = _read_source()
    assert "_safe_check(\"agent_identity_coherence\"" in source, (
        "agents.identity_coherence must be dispatched alongside the other "
        "agent checks in run_full_check, otherwise the integrity report "
        "won't include it."
    )


def test_integrity_check_monkey_patched_on_service():
    source = _read_source()
    assert "PlatformIntegrityService._check_agent_identity_coherence = " in source, (
        "The dispatch lambda calls self._check_agent_identity_coherence; "
        "the monkey-patch wiring it to _check_agent_identity_coherence_impl "
        "must remain."
    )


def test_integrity_check_is_overrideable_during_seed_finalization():
    """The check depends on persona scorer output which depends on LLM
    activity. During fresh seed without provider credits the scorer
    can't populate scores. The overrideable_keys list lets the seed
    normalize this from fail/warn to info, the same way
    agents.health_metrics is treated."""
    source = _read_source()
    # The constant lives inside _normalize_for_seed_finalization. Find the
    # set literal and check our key is in it.
    idx = source.find("overrideable_keys = {")
    assert idx >= 0
    block_end = source.find("}", idx)
    block = source[idx:block_end]
    assert '"agents.identity_coherence"' in block, (
        "Without seed-finalization demotion, this check will fail every "
        "fresh reset before any LLM activity has happened — same broken "
        "behavior agents.health_metrics had before it was made overrideable."
    )
