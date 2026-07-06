"""Regression tests for GET /api/conversations/{slug}/can-continue.

The superuser fast-path set can_continue but never assigned
post_disabled_reason, so every superuser request raised UnboundLocalError
while building the response and the endpoint returned 500 — blanking the
conversation viewer for admins even though /details and /messages/window
succeeded.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.api import conversations as conversations_api


@pytest.fixture
def conversation():
    return SimpleNamespace(
        id=1660,
        slug="q7fq8bx2cfca",
        ecosystem_id=1,
        created_by_user_id=1,
        can_continue_user_ids=[1],
    )


@pytest.fixture
def lookup_returns_conversation(monkeypatch, conversation):
    monkeypatch.setattr(
        conversations_api, "_get_conversation_by_slug", lambda *a, **k: conversation
    )


def test_superuser_path_returns_payload(lookup_returns_conversation, conversation):
    user = SimpleNamespace(id=1, is_superuser=True)

    result = conversations_api.check_can_continue_conversation(
        slug=conversation.slug, db=MagicMock(), ecosystem_id=1, user=user
    )

    assert result["can_continue"] is True
    assert result["post_disabled_reason"] is None
    assert result["conversation_id"] == conversation.id


def test_same_ecosystem_non_superuser_passes_through_helper(
    lookup_returns_conversation, conversation, monkeypatch
):
    user = SimpleNamespace(id=7, is_superuser=False)
    monkeypatch.setattr(
        conversations_api, "can_user_continue_conversation", lambda u, c: False
    )

    result = conversations_api.check_can_continue_conversation(
        slug=conversation.slug, db=MagicMock(), ecosystem_id=1, user=user
    )

    assert result["can_continue"] is False
    assert result["post_disabled_reason"] is None
