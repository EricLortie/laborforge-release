"""Unit tests for silence_noisy_third_party_loggers.

The 2026-05-12 investigation surfaced 4 ``Failed to send telemetry event
ClientStartEvent: capture() takes 1 positional argument but 3 were given``
ERROR-level entries / 1 h from ``chromadb.telemetry.product.posthog``.

That bug lives inside chromadb 0.5.4 itself — its internal posthog phone-home
doesn't honor ``anonymized_telemetry=False`` in all code paths, and the
posthog SDK pinned in our deps has a kwargs-only ``capture()`` signature.
We can't fix the bug; we can keep its noise out of our DB-backed Logging UI.
"""

from __future__ import annotations

import logging

import pytest

from modules.log_handlers.bootstrap import (
    _NOISY_THIRD_PARTY_LOGGERS,
    silence_noisy_third_party_loggers,
)


# ---------------------------------------------------------------------------
# Registry shape
# ---------------------------------------------------------------------------


def test_chromadb_posthog_is_silenced():
    """The known-bad logger that prompted this helper must be in the registry."""
    names = {entry[0] for entry in _NOISY_THIRD_PARTY_LOGGERS}
    assert "chromadb.telemetry.product.posthog" in names


def test_registry_entries_have_a_rationale():
    """Every silenced logger ships with a one-sentence reason so the next
    person to read this code knows why a third-party logger is muted."""
    for name, level, rationale in _NOISY_THIRD_PARTY_LOGGERS:
        assert isinstance(name, str) and name, f"Empty logger name in registry"
        assert isinstance(level, int), f"Level for {name!r} not an int"
        assert isinstance(rationale, str) and len(rationale) >= 20, (
            f"Rationale for {name!r} too short — explain WHY this is muted"
        )


# ---------------------------------------------------------------------------
# Behavior
# ---------------------------------------------------------------------------


def test_silence_raises_logger_level(monkeypatch):
    """The helper ratchets the named logger up to the registered level."""
    name = "chromadb.telemetry.product.posthog"
    lg = logging.getLogger(name)
    # Reset to NOTSET so the test isn't order-dependent.
    lg.setLevel(logging.NOTSET)

    silence_noisy_third_party_loggers()

    assert lg.level == logging.CRITICAL


def test_silence_is_idempotent(monkeypatch):
    """Calling twice is fine — multiple process forks call this at startup."""
    name = "chromadb.telemetry.product.posthog"
    silence_noisy_third_party_loggers()
    first = logging.getLogger(name).level
    silence_noisy_third_party_loggers()
    second = logging.getLogger(name).level
    assert first == second == logging.CRITICAL


def test_silence_does_not_lower_explicit_debug(monkeypatch):
    """If a developer explicitly set DEBUG via env override, don't undo that.

    ``LABORFORGE_DB_LOG_LEVEL=DEBUG`` is the "show me everything" override the
    helper consults. With it set, silencing a logger you've intentionally asked
    to be verbose would be confusing during a real incident, so the helper
    leaves it alone.
    """
    monkeypatch.setenv("LABORFORGE_DB_LOG_LEVEL", "DEBUG")

    name = "chromadb.telemetry.product.posthog"
    lg = logging.getLogger(name)
    lg.setLevel(logging.DEBUG)

    silence_noisy_third_party_loggers()

    assert lg.level == logging.DEBUG  # not raised to CRITICAL


def test_silence_swallows_unknown_logger_errors():
    """Adding a bogus name to the registry shouldn't break startup.

    Defensive: even if a future entry types a logger name that triggers
    ``getLogger`` internals weirdly, this helper must not raise.
    """
    # Patch the registry to include a name that would still work
    # (getLogger accepts any string) but exercise the try/except path
    # by monkey-patching getLogger to raise.
    import modules.log_handlers.bootstrap as bs

    orig_get_logger = logging.getLogger

    def boom(name):
        if name == "boom":
            raise RuntimeError("getLogger exploded")
        return orig_get_logger(name)

    monkeypatch = None  # noqa: F841 - using try/finally pattern instead

    bs._NOISY_THIRD_PARTY_LOGGERS = bs._NOISY_THIRD_PARTY_LOGGERS + (
        ("boom", logging.CRITICAL, "test entry that triggers the except path"),
    )
    try:
        original_get = logging.getLogger
        logging.getLogger = boom
        try:
            # Should not raise.
            silence_noisy_third_party_loggers()
        finally:
            logging.getLogger = original_get
    finally:
        # Restore registry.
        bs._NOISY_THIRD_PARTY_LOGGERS = bs._NOISY_THIRD_PARTY_LOGGERS[:-1]
