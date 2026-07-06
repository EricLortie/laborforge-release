"""Unit tests for the 4-step ProviderValidator."""

from __future__ import annotations

from typing import List, Mapping, Set

import pytest

from modules.comms.validation import (
    ProviderHealthState,
    ProviderValidator,
    ValidationContext,
)


class _FakeProvider:
    """Configurable fake satisfying the ValidatableProvider Protocol.

    Each behavior knob defaults to "pass"; tests flip individual ones to
    exercise misconfigured / unreachable / degraded paths.
    """

    def __init__(
        self,
        *,
        name: str = "fake",
        required: List[str] = None,
        capabilities: Set[str] = None,
        auth_ok: bool = True,
        auth_raises: bool = False,
        cap_results: Mapping[str, bool] = None,
        cap_raises: bool = False,
        webhook_ok: bool = True,
        webhook_raises: bool = False,
    ) -> None:
        self.name = name
        self._required = required or ["api_key"]
        self._caps = capabilities or {"messaging.send"}
        self._auth_ok = auth_ok
        self._auth_raises = auth_raises
        self._cap_results = cap_results
        self._cap_raises = cap_raises
        self._webhook_ok = webhook_ok
        self._webhook_raises = webhook_raises

    def required_secrets(self) -> List[str]:
        return list(self._required)

    def supported_capabilities(self) -> Set[str]:
        return set(self._caps)

    async def validate_auth(self) -> bool:
        if self._auth_raises:
            raise ConnectionError("simulated network failure")
        return self._auth_ok

    async def validate_capabilities(self) -> Mapping[str, bool]:
        if self._cap_raises:
            raise TimeoutError("simulated capability ping timeout")
        if self._cap_results is not None:
            return dict(self._cap_results)
        return {cap: True for cap in self._caps}

    async def validate_webhook_registration(self) -> bool:
        if self._webhook_raises:
            raise RuntimeError("simulated webhook fetch failure")
        return self._webhook_ok


def _ctx(secrets=None) -> ValidationContext:
    return ValidationContext(
        ecosystem_id=1,
        channel="email",
        provider_name="fake",
        secrets=secrets if secrets is not None else {"api_key": "real-key"},
    )


# ----- happy path ----------------------------------------------------------


@pytest.mark.asyncio
async def test_healthy_when_everything_passes():
    p = _FakeProvider()
    status = await ProviderValidator().validate(provider=p, context=_ctx())
    assert status.state == ProviderHealthState.HEALTHY
    assert status.available_capabilities == {"messaging.send"}
    assert status.last_error is None


# ----- secret-step failures ------------------------------------------------


@pytest.mark.asyncio
async def test_misconfigured_when_required_secret_missing():
    p = _FakeProvider(required=["api_key", "phone_number_id"])
    status = await ProviderValidator().validate(
        provider=p, context=_ctx(secrets={"api_key": "x"})  # phone_number_id absent
    )
    assert status.state == ProviderHealthState.MISCONFIGURED
    assert "phone_number_id" in status.last_error


@pytest.mark.asyncio
async def test_misconfigured_when_secret_is_blank():
    p = _FakeProvider(required=["api_key"])
    status = await ProviderValidator().validate(
        provider=p, context=_ctx(secrets={"api_key": ""})
    )
    assert status.state == ProviderHealthState.MISCONFIGURED


# ----- auth-step failures --------------------------------------------------


@pytest.mark.asyncio
async def test_misconfigured_when_auth_returns_false():
    p = _FakeProvider(auth_ok=False)
    status = await ProviderValidator().validate(provider=p, context=_ctx())
    assert status.state == ProviderHealthState.MISCONFIGURED
    assert "validate_auth returned False" in status.last_error


@pytest.mark.asyncio
async def test_unreachable_when_auth_raises():
    p = _FakeProvider(auth_raises=True)
    status = await ProviderValidator().validate(provider=p, context=_ctx())
    assert status.state == ProviderHealthState.UNREACHABLE
    assert "simulated network failure" in status.last_error


# ----- capability-step degradation ----------------------------------------


@pytest.mark.asyncio
async def test_degraded_when_some_capabilities_unavailable():
    p = _FakeProvider(
        capabilities={"messaging.send", "messaging.send_template"},
        cap_results={"messaging.send": True, "messaging.send_template": False},
    )
    status = await ProviderValidator().validate(provider=p, context=_ctx())
    assert status.state == ProviderHealthState.DEGRADED
    assert status.available_capabilities == {"messaging.send"}
    assert "messaging.send_template" in status.declared_capabilities


@pytest.mark.asyncio
async def test_unreachable_when_capabilities_step_raises():
    p = _FakeProvider(cap_raises=True)
    status = await ProviderValidator().validate(provider=p, context=_ctx())
    assert status.state == ProviderHealthState.UNREACHABLE


# ----- webhook step (only when capability declared) -----------------------


@pytest.mark.asyncio
async def test_webhook_drop_does_not_collapse_other_capabilities():
    p = _FakeProvider(
        capabilities={"messaging.send", "messaging.receive_webhook"},
        webhook_ok=False,
    )
    status = await ProviderValidator().validate(provider=p, context=_ctx())
    # Only the webhook capability drops; the rest stay → DEGRADED.
    assert status.state == ProviderHealthState.DEGRADED
    assert "messaging.receive_webhook" not in status.available_capabilities
    assert "messaging.send" in status.available_capabilities


@pytest.mark.asyncio
async def test_webhook_step_skipped_when_not_declared():
    # webhook_ok=False but the capability isn't declared → still healthy.
    p = _FakeProvider(capabilities={"messaging.send"}, webhook_ok=False)
    status = await ProviderValidator().validate(provider=p, context=_ctx())
    assert status.state == ProviderHealthState.HEALTHY
