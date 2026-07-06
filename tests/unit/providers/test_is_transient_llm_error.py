"""Unit tests for modules/providers/llm_errors.is_transient_llm_error.

The classifier draws the line between "retry — provider will be back" and
"abort — the request is fundamentally broken." Getting that line wrong is
how a 5-second ollama restart cascaded into 43 onboarding_aborted_no_output
events on 2026-05-12 — a transient APIConnectionError was treated as
"LLM can't generate" and killed every in-flight stage.
"""

from __future__ import annotations

import socket
from types import ModuleType
from unittest.mock import MagicMock

import pytest

from modules.providers.llm_errors import (
    LLMAuthenticationError,
    LLMBudgetError,
    LLMRateLimitedError,
    LLMTransientError,
    is_transient_llm_error,
)


# ---------------------------------------------------------------------------
# Platform-defined types
# ---------------------------------------------------------------------------


def test_llm_transient_error_is_transient():
    assert is_transient_llm_error(
        LLMTransientError(message="boom", provider="ollama", model="qwen2.5:14b")
    )


def test_llm_rate_limited_error_is_transient():
    assert is_transient_llm_error(
        LLMRateLimitedError(message="429", provider="openrouter", model="foo")
    )


def test_llm_authentication_error_is_NOT_transient():
    """Auth failures don't get retried — they need operator action."""
    assert not is_transient_llm_error(
        LLMAuthenticationError(message="bad key", provider="openrouter", model="foo")
    )


def test_llm_budget_error_is_NOT_transient():
    """Provider account out of credits — also operator action."""
    assert not is_transient_llm_error(
        LLMBudgetError(message="out of credits", provider="openrouter", model="foo")
    )


def test_llm_budget_error_with_transient_cause_is_NOT_transient():
    """The provider layer raises LLMBudgetError *from* litellm.APIError —
    and litellm.APIError's class name is on the transient pattern list.
    The cause-chain walk must not reclassify an exhausted account as
    retryable via its wrapper: this exact shape produced retry ladders in
    front of the degraded path during the June 2026 zero-credit launch."""
    try:
        try:
            raise TimeoutError("upstream read timed out")  # transient-shaped cause
        except TimeoutError as cause:
            raise LLMBudgetError(
                message=(
                    'LLM embeddings budget exhausted: litellm.APIError: APIError: '
                    'OpenrouterException - {"error":{"message":"Insufficient credits. '
                    'Add more using https://openrouter.ai/settings/credits","code":402}}'
                ),
                provider="openrouter",
                model="openrouter/test-embed",
            ) from cause
    except LLMBudgetError as exc:
        assert not is_transient_llm_error(exc)


def test_unwrapped_402_message_is_NOT_transient_even_on_transient_type():
    """A 402 / insufficient-credits message wins over a transient-shaped
    exception type. Raw litellm errors that bypass the provider wrapper
    carry the budget signal only in the message."""

    class ProviderConnectionError(ConnectionError):
        pass

    exc = ProviderConnectionError(
        '402 Payment Required: Insufficient credits. Add more using '
        'https://openrouter.ai/settings/credits'
    )
    assert not is_transient_llm_error(exc)


# ---------------------------------------------------------------------------
# Standard-library transients
# ---------------------------------------------------------------------------


def test_connection_error_is_transient():
    assert is_transient_llm_error(ConnectionError("ollama just died"))


def test_timeout_error_is_transient():
    assert is_transient_llm_error(TimeoutError("provider too slow"))


def test_connection_refused_oserror_is_transient():
    """ECONNREFUSED (111 on Linux) is the canonical 'service down' signal."""
    e = OSError(111, "Connection refused")
    assert is_transient_llm_error(e)


def test_connection_reset_oserror_is_transient():
    """ECONNRESET — mid-request the server hung up."""
    e = OSError(104, "Connection reset by peer")
    assert is_transient_llm_error(e)


def test_unrelated_oserror_is_NOT_transient():
    """FileNotFoundError is an OSError, but obviously not a retry case."""
    assert not is_transient_llm_error(FileNotFoundError("missing config"))


# ---------------------------------------------------------------------------
# Third-party string-name fallback
# ---------------------------------------------------------------------------


def _fake_exception(module: str, name: str, msg: str = "x"):
    """Create an exception type at runtime with a chosen __module__ + __name__."""
    cls = type(name, (Exception,), {"__module__": module})
    return cls(msg)


def test_litellm_api_connection_error_matched_by_name():
    """We don't import litellm; the string-name fallback catches it."""
    e = _fake_exception("litellm.exceptions", "APIConnectionError")
    assert is_transient_llm_error(e)


def test_litellm_timeout_matched_by_name():
    e = _fake_exception("litellm", "Timeout", "request took too long")
    assert is_transient_llm_error(e)


def test_litellm_service_unavailable_matched_by_name():
    e = _fake_exception("litellm.exceptions", "ServiceUnavailableError", "503")
    assert is_transient_llm_error(e)


def test_httpx_connect_error_matched_by_name():
    e = _fake_exception("httpx", "ConnectError", "couldn't reach host")
    assert is_transient_llm_error(e)


def test_anyio_end_of_stream_matched_by_name():
    """Observed during the 2026-05-12 ollama restart — mid-stream the
    sse/streamable connection died and surfaced as anyio.EndOfStream."""
    e = _fake_exception("anyio", "EndOfStream", "")
    assert is_transient_llm_error(e)


def test_unrelated_third_party_exception_is_NOT_transient():
    """ValueError from somewhere obscure isn't a network signal."""
    e = _fake_exception("some.lib", "InvalidValueError", "validation failed")
    assert not is_transient_llm_error(e)


# ---------------------------------------------------------------------------
# Wrapping / cause chains
# ---------------------------------------------------------------------------


def test_transient_caught_through_cause_chain():
    """A wrapper exception with transient `__cause__` is still transient."""
    underlying = LLMTransientError(message="ollama down", provider="ollama", model="qwen2.5:14b")
    try:
        try:
            raise underlying
        except LLMTransientError:
            raise RuntimeError("wrapped") from underlying
    except RuntimeError as wrapper:
        assert is_transient_llm_error(wrapper), (
            "Wrapper exception with transient cause should be classified transient"
        )


def test_transient_caught_through_context_chain():
    """`__context__` is the implicit during-handling chain; honor it too."""
    transient = ConnectionError("ollama dropped")
    try:
        try:
            raise transient
        except ConnectionError:
            # Bare `raise X` (no `from`) sets __context__ but not __cause__.
            raise RuntimeError("something else broke")
    except RuntimeError as wrapper:
        assert is_transient_llm_error(wrapper)


def test_non_transient_through_chain_returns_false():
    """A wrapper around a non-transient cause is not transient."""
    cause = LLMAuthenticationError(message="bad key", provider="openrouter", model="x")
    try:
        try:
            raise cause
        except LLMAuthenticationError:
            raise RuntimeError("wrapped") from cause
    except RuntimeError as wrapper:
        assert not is_transient_llm_error(wrapper)


# ---------------------------------------------------------------------------
# Defensive: shouldn't crash on weird inputs
# ---------------------------------------------------------------------------


def test_handles_self_referential_cause_chain_without_infinite_loop():
    """If __cause__ accidentally points back to self (defensive guard test)."""
    e = RuntimeError("loopy")
    e.__cause__ = e
    # Should return False (not transient) and not hang.
    assert not is_transient_llm_error(e)


def test_handles_bare_exception():
    assert not is_transient_llm_error(Exception("generic"))


def test_handles_value_error():
    assert not is_transient_llm_error(ValueError("invalid"))
