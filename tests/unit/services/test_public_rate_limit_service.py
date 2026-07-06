"""Unit tests for PublicRateLimitService peek vs consume and identifier normalization."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from modules.permissions.access_policy import AccessPolicyChecker
from modules.services.public_rate_limit_service import (
    LimitStatus,
    PublicRateLimitService,
    canonicalize_legacy_identifier,
    derive_rate_limit_trigger,
    legacy_identifier_variants,
    normalize_identifier,
)


class TestIdentifierNormalization:
    def test_normalize_user(self) -> None:
        user = SimpleNamespace(id=42)
        ident, typ = normalize_identifier(user=user)
        assert ident == "user_42"
        assert typ == "user"

    def test_normalize_ip(self) -> None:
        ident, typ = normalize_identifier(ip_address="203.0.113.5")
        assert ident == "ip_203.0.113.5"
        assert typ == "ip"

    def test_canonicalize_legacy_numeric_user(self) -> None:
        ident, typ = canonicalize_legacy_identifier("42", "user")
        assert ident == "user_42"
        assert typ == "user"

    def test_canonicalize_legacy_raw_ip(self) -> None:
        ident, typ = canonicalize_legacy_identifier("192.168.1.1")
        assert ident == "ip_192.168.1.1"
        assert typ == "ip"

    def test_legacy_variants_include_canonical_and_raw(self) -> None:
        variants = legacy_identifier_variants("user_5", "user")
        assert "user_5" in variants
        assert "5" in variants


class TestDeriveRateLimitTrigger:
    def test_session_hud(self) -> None:
        assert (
            derive_rate_limit_trigger(
                "/api/public/session-hud",
                resource_type="agent_chat",
                interaction_type="chat",
            )
            == "session_hud"
        )

    def test_discover_agent_view(self) -> None:
        assert (
            derive_rate_limit_trigger(
                "/api/public/agents/foo",
                resource_type="agent",
                interaction_type="view",
                method="GET",
            )
            == "discover_agent_view"
        )

    def test_public_message_send(self) -> None:
        assert (
            derive_rate_limit_trigger(
                "/api/public/chat/conversations/1/messages",
                resource_type="agent_chat",
                interaction_type="chat",
                method="POST",
            )
            == "public_message_send"
        )

    def test_public_chat_create(self) -> None:
        assert (
            derive_rate_limit_trigger(
                "/api/public/chat/agents/1/conversations",
                resource_type="agent_chat",
                interaction_type="chat",
                method="POST",
            )
            == "public_chat_create"
        )


class TestPeekDoesNotIncrement:
    def test_peek_without_window_returns_within_limit(self) -> None:
        db = MagicMock()
        svc = PublicRateLimitService(db)
        with patch.object(svc, "_active_window", return_value=None):
            status = svc.peek_limit(
                identifier="user_1",
                identifier_type="user",
                resource_type="agent_chat",
                resource_id=10,
                limit_hour=20,
            )
        assert status.within_limit is True
        assert status.interaction_count_hour == 0
        db.commit.assert_not_called()

    def test_peek_reads_existing_count_without_commit(self) -> None:
        db = MagicMock()
        svc = PublicRateLimitService(db)
        now = datetime.now(timezone.utc)
        hourly = SimpleNamespace(
            interaction_count=7,
            window_end=now + timedelta(minutes=30),
            identifier="user_1",
            identifier_type="user",
        )
        with patch.object(svc, "_active_window", return_value=hourly):
            status = svc.peek_limit(
                identifier="user_1",
                identifier_type="user",
                resource_type="agent_chat",
                resource_id=10,
                limit_hour=20,
            )
        assert status.interaction_count_hour == 7
        assert status.remaining_hour == 13
        db.commit.assert_not_called()


class TestConsumeIncrements:
    def test_consume_increments_and_writes_event(self) -> None:
        db = MagicMock()
        svc = PublicRateLimitService(db)
        now = datetime.now(timezone.utc)
        hourly = SimpleNamespace(
            interaction_count=3,
            window_end=now + timedelta(minutes=30),
            identifier="ip_10.0.0.1",
            identifier_type="ip",
        )

        peek_before = LimitStatus(
            within_limit=True,
            remaining_hour=17,
            remaining_day=None,
            interaction_count_hour=3,
            interaction_count_day=0,
            limit_hour=20,
            limit_day=None,
            window_end_hour=hourly.window_end,
            window_end_day=None,
            depleted=False,
            identifier="ip_10.0.0.1",
            identifier_type="ip",
        )
        peek_after = LimitStatus(
            within_limit=True,
            remaining_hour=16,
            remaining_day=None,
            interaction_count_hour=4,
            interaction_count_day=0,
            limit_hour=20,
            limit_day=None,
            window_end_hour=hourly.window_end,
            window_end_day=None,
            depleted=False,
            identifier="ip_10.0.0.1",
            identifier_type="ip",
        )

        with patch.object(svc, "peek_limit", side_effect=[peek_before, peek_after]), patch.object(
            svc, "_get_or_create_window", return_value=hourly
        ), patch.object(svc, "_write_event") as write_event:
            status = svc.consume_limit(
                identifier="ip_10.0.0.1",
                identifier_type="ip",
                resource_type="agent_chat",
                resource_id=10,
                limit_hour=20,
                trigger="public_message_send",
            )

        assert status.interaction_count_hour == 4
        assert hourly.interaction_count == 4
        write_event.assert_called_once()
        db.commit.assert_called_once()


class TestAccessPolicyPeekOnly:
    def test_check_rate_limit_uses_peek_not_consume(self) -> None:
        db = MagicMock()
        checker = AccessPolicyChecker(db)
        with patch("modules.permissions.access_policy.PublicRateLimitService") as mock_cls:
            mock_svc = mock_cls.return_value
            mock_svc.peek_limit.return_value = LimitStatus(
                within_limit=True,
                remaining_hour=19,
                remaining_day=None,
                interaction_count_hour=1,
                interaction_count_day=0,
                limit_hour=20,
                limit_day=None,
                window_end_hour=None,
                window_end_day=None,
                depleted=False,
                identifier="user_1",
                identifier_type="user",
            )
            within, remaining, _reset = checker._check_rate_limit(
                "user_1",
                "agent_chat",
                10,
                limit=20,
                identifier_type="user",
            )
        assert within is True
        assert remaining == 19
        mock_svc.peek_limit.assert_called_once()
        assert not mock_svc.consume_limit.called

    def test_can_access_rate_limited_agent_peeks_without_consume(self) -> None:
        from modules.models import Agent, Ecosystem

        db = MagicMock()
        checker = AccessPolicyChecker(db)
        ecosystem = Ecosystem(
            id=1,
            name="Test",
            slug="test",
            listed=True,
            access_level="public",
            is_active=True,
        )
        agent = Agent(
            id=10,
            slug="agent",
            name="Agent",
            ecosystem_id=1,
            listed=True,
            access_level="public",
            chat_policy="rate_limited",
            chat_rate_limits={"per_hour": 20, "per_day": 200},
            enabled=True,
        )
        agent.ecosystem = ecosystem

        status = LimitStatus(
            within_limit=True,
            remaining_hour=19,
            remaining_day=199,
            interaction_count_hour=1,
            interaction_count_day=0,
            limit_hour=20,
            limit_day=200,
            window_end_hour=None,
            window_end_day=None,
            depleted=False,
            identifier="ip_127.0.0.1",
            identifier_type="ip",
        )

        with patch("modules.permissions.access_policy.PublicRateLimitService") as mock_cls:
            mock_svc = mock_cls.return_value
            mock_svc.peek_limit.return_value = status
            for _ in range(5):
                perms = checker.can_access(agent, None, "127.0.0.1")
                checker.build_public_agent_payload(agent, None, "127.0.0.1", perms=perms)

        assert mock_svc.peek_limit.call_count >= 5
        assert not mock_svc.consume_limit.called
