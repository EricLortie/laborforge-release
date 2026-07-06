"""Unit tests for the universal communication webhook handler.

Focus: protocol-level handshakes (Discord PING, Slack url_verification)
that must short-circuit before the general inbound-dispatch path. The
underlying InboundCommunicationService integration is covered elsewhere;
these tests pin the handshake shortcuts only.

B-1 (the Discord PING/PONG bug) is documented in
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`` §"Bugs and slop".
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_provider_row(provider_name: str, eco_id: int = 1):
    """Return a MagicMock shaped like a CommunicationProvider row."""
    p = MagicMock()
    p.id = 42
    p.ecosystem_id = eco_id
    p.provider_name = provider_name
    p.is_active = True
    p.provider_config = {}
    return p


def _build_test_client(
    provider_name: str,
    sig_valid: bool = True,
    parse_returns=None,
):
    """Mount the comm-webhooks router with a single mocked provider row.

    Returns ``(TestClient, fake_communication_client, patcher)`` —
    callers MUST ``patcher.stop()`` to undo the module-level patch
    once they're done asserting (use try/finally).
    """
    from modules.api.communication_webhooks import router
    from modules.database import get_db

    app = FastAPI()
    app.include_router(router, prefix="/api")

    def _fake_get_db():
        db = MagicMock()
        provider = _make_provider_row(provider_name)
        chained = MagicMock()
        chained.filter.return_value = chained
        chained.all.return_value = [provider]
        db.query.return_value = chained
        yield db

    app.dependency_overrides[get_db] = _fake_get_db

    fake_client = MagicMock()
    fake_client.verify_webhook_signature.return_value = sig_valid
    fake_client.parse_inbound_event.return_value = parse_returns

    patcher = patch(
        "modules.api.communication_webhooks.get_communication_client",
        return_value=fake_client,
    )
    patcher.start()
    return TestClient(app), fake_client, patcher


# ---------------------------------------------------------------------------
# Discord PING / PONG  (B-1)
# ---------------------------------------------------------------------------


def test_discord_ping_returns_pong_after_sig_verify():
    """B-1: Discord interaction type 1 (PING) must return ``{"type": 1}``.

    Before the fix, the handler returned ``{"status": "ignored"}`` after
    ``parse_inbound_event`` returned ``None`` for PING — Discord's
    developer portal rejects that during Interactions URL validation,
    blocking any bot install. The PONG must come after signature
    verification (Discord signs PING requests too) but BEFORE
    ``parse_inbound_event``.
    """
    client, fake_client, patcher = _build_test_client("discord")
    try:
        response = client.post(
            "/api/webhooks/communication/1/discord",
            json={"type": 1},
        )
    finally:
        patcher.stop()

    assert response.status_code == 200
    assert response.json() == {"type": 1}
    # Sig check still gates the PING shortcut
    assert fake_client.verify_webhook_signature.called
    # parse_inbound_event must NOT be called — the PING shortcut runs first
    fake_client.parse_inbound_event.assert_not_called()


def test_discord_ping_rejected_with_bad_signature():
    """PING with invalid signature must still 403 — sig check gates everything.

    Discord signs PING requests with the application's Ed25519 key.
    Even though our response would be a static ``{"type": 1}``, we must
    not respond to forged PINGs — that would allow an attacker to assert
    URL liveness on behalf of an app whose key they don't hold.
    """
    client, _, patcher = _build_test_client("discord", sig_valid=False)
    try:
        response = client.post(
            "/api/webhooks/communication/1/discord",
            json={"type": 1},
        )
    finally:
        patcher.stop()

    assert response.status_code == 403


def test_discord_non_ping_event_flows_through_to_parse():
    """Non-PING Discord events still dispatch to ``parse_inbound_event``.

    Regression: the PING shortcut must not swallow real interaction
    types (slash command = 2, message component = 3, etc.).
    """
    client, fake_client, patcher = _build_test_client(
        "discord", parse_returns=None
    )
    try:
        response = client.post(
            "/api/webhooks/communication/1/discord",
            json={
                "type": 2,
                "id": "interaction-id",
                "channel_id": "c1",
                "data": {"name": "ping"},
            },
        )
    finally:
        patcher.stop()

    # Not the PING shortcut
    assert response.json() != {"type": 1}
    fake_client.parse_inbound_event.assert_called_once()


# ---------------------------------------------------------------------------
# Slack URL verification  (regression)
# ---------------------------------------------------------------------------


def test_slack_url_verification_still_works():
    """Regression: Slack ``url_verification`` handshake unaffected by B-1 fix.

    Slack sends ``{"type": "url_verification", "challenge": "..."}``
    during Events API endpoint validation. Response must echo the
    challenge string. This branch sits next to the new Discord PING
    branch — verify neither shadows the other.
    """
    client, _, patcher = _build_test_client("slack")
    try:
        response = client.post(
            "/api/webhooks/communication/1/slack",
            json={"type": "url_verification", "challenge": "abc-xyz-123"},
        )
    finally:
        patcher.stop()

    assert response.status_code == 200
    assert response.json() == {"challenge": "abc-xyz-123"}


def test_slack_ping_shape_does_not_match_discord_branch():
    """A Slack payload with ``"type": 1`` (hypothetical) must NOT trigger
    the Discord PONG response — the provider-name gate is required.
    """
    client, fake_client, patcher = _build_test_client("slack")
    try:
        response = client.post(
            "/api/webhooks/communication/1/slack",
            json={"type": 1},
        )
    finally:
        patcher.stop()

    # Discord PONG must be Discord-gated; Slack falls through to normal flow
    assert response.json() != {"type": 1}


# ---------------------------------------------------------------------------
# Discord interaction defer (B-6)
# ---------------------------------------------------------------------------


def _build_inbound_for_interaction(interaction_type: int = 2):
    """Construct an InboundCommunicationMessage shaped like the Discord
    parser's output for an interaction event."""
    from modules.communication_providers.base import InboundCommunicationMessage

    return InboundCommunicationMessage(
        provider_name="discord",
        channel_id="discord-channel-1",
        text="/ping" if interaction_type == 2 else "[component:btn]",
        message_id="interaction-id-7",
        sender_id="user-12",
        sender_name="alice",
        channel_type="channel",
        thread_id=None,
        is_direct=False,
        is_thread=False,
        is_bot=False,
        mentions_bot=True,
        workspace_id="guild-9",
        metadata={
            "interaction_type": interaction_type,
            "application_id": "app-id-123",
            "interaction_token": "int-token-xyz",
            "command_name": "ping",
        },
    )


def test_discord_slash_command_returns_deferred_ack_immediately():
    """B-6: Discord interaction type 2 (APPLICATION_COMMAND) must return
    ``{"type": 5}`` (DEFERRED_CHANNEL_MESSAGE_WITH_SOURCE) before the
    agent's reply is generated.

    Without this defer, the synchronous LLM call exceeds Discord's 3s
    interaction-ack window and the user sees "This interaction failed."
    """
    inbound = _build_inbound_for_interaction(interaction_type=2)
    client, fake_client, patcher = _build_test_client(
        "discord", parse_returns=inbound
    )
    bg_patcher = patch(
        "modules.api.communication_webhooks._process_inbound_in_background"
    )
    bg_mock = bg_patcher.start()
    try:
        response = client.post(
            "/api/webhooks/communication/1/discord",
            json={
                "type": 2,
                "id": "interaction-id-7",
                "channel_id": "discord-channel-1",
                "application_id": "app-id-123",
                "token": "int-token-xyz",
                "data": {"name": "ping"},
            },
        )
    finally:
        bg_patcher.stop()
        patcher.stop()

    assert response.status_code == 200
    assert response.json() == {"type": 5}
    # Background task ran (TestClient awaits BackgroundTasks before returning)
    bg_mock.assert_called_once()
    kwargs = bg_mock.call_args.kwargs
    assert kwargs["provider_id"] == 42
    assert kwargs["ecosystem_id"] == 1
    assert kwargs["inbound"] is inbound


def test_discord_component_interaction_also_defers():
    """Interaction type 3 (MESSAGE_COMPONENT — button/select clicks) has
    the same 3s ack window and gets the same defer treatment."""
    inbound = _build_inbound_for_interaction(interaction_type=3)
    client, fake_client, patcher = _build_test_client(
        "discord", parse_returns=inbound
    )
    bg_patcher = patch(
        "modules.api.communication_webhooks._process_inbound_in_background"
    )
    bg_mock = bg_patcher.start()
    try:
        response = client.post(
            "/api/webhooks/communication/1/discord",
            json={
                "type": 3,
                "id": "interaction-id-8",
                "channel_id": "discord-channel-1",
                "application_id": "app-id-123",
                "token": "int-token-xyz",
                "data": {"custom_id": "btn:approve"},
            },
        )
    finally:
        bg_patcher.stop()
        patcher.stop()

    assert response.json() == {"type": 5}
    bg_mock.assert_called_once()


def test_discord_modal_submit_also_defers():
    """Interaction type 5 (MODAL_SUBMIT) — same defer treatment."""
    inbound = _build_inbound_for_interaction(interaction_type=5)
    client, fake_client, patcher = _build_test_client(
        "discord", parse_returns=inbound
    )
    bg_patcher = patch(
        "modules.api.communication_webhooks._process_inbound_in_background"
    )
    bg_mock = bg_patcher.start()
    try:
        response = client.post(
            "/api/webhooks/communication/1/discord",
            json={
                "type": 5,
                "id": "interaction-id-9",
                "channel_id": "discord-channel-1",
                "application_id": "app-id-123",
                "token": "int-token-xyz",
                "data": {"custom_id": "modal:profile"},
            },
        )
    finally:
        bg_patcher.stop()
        patcher.stop()

    assert response.json() == {"type": 5}
    bg_mock.assert_called_once()


def test_discord_autocomplete_does_not_defer():
    """Interaction type 4 (AUTOCOMPLETE) needs a synchronous choices
    list, not a deferred message. We don't produce autocomplete responses
    today; the call falls through to ``parse_inbound_event``, which
    returns None for type 4, so the handler responds with the standard
    ``{"status": "ignored"}``."""
    client, fake_client, patcher = _build_test_client(
        "discord", parse_returns=None  # parser returns None for autocomplete
    )
    bg_patcher = patch(
        "modules.api.communication_webhooks._process_inbound_in_background"
    )
    bg_mock = bg_patcher.start()
    try:
        response = client.post(
            "/api/webhooks/communication/1/discord",
            json={
                "type": 4,
                "id": "interaction-id-a",
                "channel_id": "discord-channel-1",
                "application_id": "app-id-123",
                "token": "int-token-xyz",
                "data": {"name": "autocomplete", "options": []},
            },
        )
    finally:
        bg_patcher.stop()
        patcher.stop()

    # NOT the defer shape, NOT the PING shape — the standard ignored path.
    assert response.json() == {"status": "ignored"}
    bg_mock.assert_not_called()


def test_discord_interaction_acks_even_when_parser_declines():
    """If the parser surfaces ``None`` for a deferrable interaction type
    (e.g., payload missing required identifiers), the handler still
    returns ``{"type": 5}`` so Discord doesn't show the user a failure,
    but it skips the background dispatch."""
    client, fake_client, patcher = _build_test_client(
        "discord", parse_returns=None
    )
    bg_patcher = patch(
        "modules.api.communication_webhooks._process_inbound_in_background"
    )
    bg_mock = bg_patcher.start()
    try:
        response = client.post(
            "/api/webhooks/communication/1/discord",
            json={"type": 2, "id": "interaction-id-b"},  # missing channel_id
        )
    finally:
        bg_patcher.stop()
        patcher.stop()

    assert response.json() == {"type": 5}
    bg_mock.assert_not_called()


def test_non_discord_provider_does_not_defer_on_type_2():
    """The defer branch is provider-gated. A Slack payload with
    ``"type": 2`` (hypothetical) must not be deferred — it follows the
    normal inbound-dispatch path. With ``parse_returns=None`` the
    handler short-circuits to ``{"status": "ignored"}`` before touching
    ``InboundCommunicationService`` (which would otherwise need an
    AsyncMock for the await)."""
    client, fake_client, patcher = _build_test_client(
        "slack", parse_returns=None
    )
    bg_patcher = patch(
        "modules.api.communication_webhooks._process_inbound_in_background"
    )
    bg_mock = bg_patcher.start()
    try:
        response = client.post(
            "/api/webhooks/communication/1/slack",
            json={"type": 2},
        )
    finally:
        bg_patcher.stop()
        patcher.stop()

    # Not the defer shape, not the PING shape — standard ignored path.
    assert response.json() == {"status": "ignored"}
    bg_mock.assert_not_called()


# ---------------------------------------------------------------------------
# Multi-provider selection ordering (D-1)
# ---------------------------------------------------------------------------


def _provider_row(id: int, *, is_default: bool = False, workspace_id=None, provider_name: str = "discord"):
    p = MagicMock()
    p.id = id
    p.is_default = is_default
    p.provider_name = provider_name
    p.provider_config = {"workspace_id": workspace_id} if workspace_id else {}
    return p


def test_select_provider_workspace_match_prefers_default_over_id_order():
    """D-1: when two providers both match the inbound workspace_id, the
    ``is_default=True`` one wins regardless of DB insertion order. Before
    this fix the loop iterated in whatever order the DB returned, so a
    non-default provider inserted first could shadow the default one."""
    from modules.api.communication_webhooks import _select_provider_for_payload

    non_default_first = _provider_row(id=10, is_default=False, workspace_id="W1")
    default_later = _provider_row(id=20, is_default=True, workspace_id="W1")

    selected = _select_provider_for_payload(
        [non_default_first, default_later],
        payload={"workspace_id": "W1"},
        body=b"",
        headers={},
        ecosystem_id=1,
        db=MagicMock(),
    )

    assert selected is default_later


def test_select_provider_signature_fallback_prefers_default():
    """When workspace_id doesn't disambiguate (no match), the
    signature-verification fallback iterates in (is_default desc, id asc)
    order. The default provider is checked first, so its valid signature
    wins over a same-payload-accepting non-default provider."""
    from modules.api.communication_webhooks import _select_provider_for_payload

    non_default = _provider_row(id=10, is_default=False)
    default = _provider_row(id=20, is_default=True)

    # Patch get_communication_client so both providers' clients accept
    # the signature — without ordering, the iteration order would
    # determine which wins.
    def _make_client_returning_sig_ok(provider_name, ecosystem_id, db, provider_id):
        client = MagicMock()
        client.verify_webhook_signature.return_value = True
        return client

    with patch(
        "modules.api.communication_webhooks.get_communication_client",
        side_effect=_make_client_returning_sig_ok,
    ):
        selected = _select_provider_for_payload(
            [non_default, default],
            payload={},
            body=b"",
            headers={},
            ecosystem_id=1,
            db=MagicMock(),
        )

    assert selected is default


def test_select_provider_signature_fallback_breaks_ties_by_id_ascending():
    """Two providers both ``is_default=False`` (or both True) tie on the
    primary sort key; the secondary key is lowest id."""
    from modules.api.communication_webhooks import _select_provider_for_payload

    high_id = _provider_row(id=99, is_default=False)
    low_id = _provider_row(id=5, is_default=False)

    def _make_client_returning_sig_ok(provider_name, ecosystem_id, db, provider_id):
        client = MagicMock()
        client.verify_webhook_signature.return_value = True
        return client

    with patch(
        "modules.api.communication_webhooks.get_communication_client",
        side_effect=_make_client_returning_sig_ok,
    ):
        selected = _select_provider_for_payload(
            # Pass in DB-insertion order (high_id first); ordering must override.
            [high_id, low_id],
            payload={},
            body=b"",
            headers={},
            ecosystem_id=1,
            db=MagicMock(),
        )

    assert selected is low_id


def test_select_provider_single_match_short_circuits():
    """One provider returns immediately, no ordering needed."""
    from modules.api.communication_webhooks import _select_provider_for_payload

    only = _provider_row(id=42)
    selected = _select_provider_for_payload(
        [only],
        payload={"workspace_id": "W1"},
        body=b"",
        headers={},
        ecosystem_id=1,
        db=MagicMock(),
    )
    assert selected is only
