"""Unit tests for the messaging-provider factory.

Verifies registration + the get_messaging_provider lookup against a
mocked DB session, covering the three CommsProviderInstance state
transitions the factory cares about.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from modules.messaging_providers import (
    BaseMessagingProvider,
    MessagingProviderFactory,
    get_messaging_provider,
)
from modules.messaging_providers.base import MessageChannel


def test_registered_providers_include_phase1_set():
    registered = MessagingProviderFactory.get_registered()
    assert "twilio_whatsapp" in registered
    assert "telegram" in registered


def test_get_provider_class_unknown_raises_with_helpful_list():
    with pytest.raises(ValueError, match="not registered"):
        MessagingProviderFactory.get_provider_class("nonexistent_provider")


# ----- get_messaging_provider lookup --------------------------------------


def _mock_db(instance) -> MagicMock:
    db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.first.return_value = instance
    db.query.return_value = chain
    return db


def _instance(state="healthy", config=None):
    inst = MagicMock()
    inst.state = state
    inst.config = config or {
        "telegram_bot_token": "fake-token",
    }
    inst.enabled = True
    return inst


def test_get_provider_returns_configured_instance():
    db = _mock_db(_instance(state="healthy"))
    provider = get_messaging_provider(name="telegram", ecosystem_id=1, db=db)
    assert isinstance(provider, BaseMessagingProvider)
    assert provider.channel == MessageChannel.TELEGRAM.value


def test_get_provider_missing_row_raises_value_error():
    db = _mock_db(None)
    with pytest.raises(ValueError, match="No enabled CommsProviderInstance"):
        get_messaging_provider(name="telegram", ecosystem_id=1, db=db)


@pytest.mark.parametrize("bad_state", ["misconfigured", "unreachable"])
def test_get_provider_refuses_unhealthy_states(bad_state):
    db = _mock_db(_instance(state=bad_state))
    with pytest.raises(RuntimeError, match=bad_state):
        get_messaging_provider(name="telegram", ecosystem_id=1, db=db)
