"""Regression: ConversationResponse must serialize a Conversation ORM row.

GET /conversations (list_conversations) does ``ConversationResponse.model_validate(conv)``
on a SQLAlchemy ORM object. Without ``from_attributes=True`` that raised
"Input should be a valid dictionary or instance of ConversationResponse", which
broke the endpoint — and the public chat's history load (surfaced to users as
"There's a configuration issue") — on every call since 2026-06-19.
"""

from datetime import datetime, timezone
from types import SimpleNamespace

from modules.api.conversations import ConversationResponse


def _orm_like(**overrides):
    """An attribute-bag standing in for a Conversation ORM row (from_attributes reads attrs)."""
    base = dict(
        id=42,
        slug="my-conv",
        agent_id=1,
        ecosystem_id=1,
        title=None,
        status="active",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
        message_count=3,
        conversation_type="user-agent",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_model_validate_accepts_orm_object():
    """The core regression: validating an ORM object must not raise."""
    r = ConversationResponse.model_validate(_orm_like())
    assert r.id == 42
    # display_name is always populated even though the ORM has no display_name column.
    assert r.display_name == "Conversation #42"


def test_display_name_derives_from_title():
    r = ConversationResponse.model_validate(_orm_like(title="My Chat"))
    assert r.display_name == "My Chat"


def test_explicit_display_name_preserved():
    """Existing kwargs constructions (which pass display_name) keep their value."""
    r = ConversationResponse(
        id=1,
        agent_id=1,
        ecosystem_id=1,
        status="active",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
        message_count=0,
        display_name="Explicit",
    )
    assert r.display_name == "Explicit"
