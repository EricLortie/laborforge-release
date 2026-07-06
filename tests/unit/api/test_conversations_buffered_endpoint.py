"""Regression tests for the buffered ``POST /conversations/{slug}/messages`` path.

This handler used to ``return agent_response`` directly with
``response_model=MessageResponseDTO``. Because ``MessageResponseDTO`` declares
``metadata: Optional[Dict[str, Any]]`` with ``from_attributes=True``, Pydantic
would read ``Message.metadata`` — which on any SQLAlchemy declarative subclass
is the ``Base.metadata`` registry (a ``MetaData`` instance), not the row's
``message_metadata`` JSONB column — and surface a ``ResponseValidationError``
("Input should be a valid dictionary, input: MetaData()").

The fix routes the assistant row through ``_build_message_response_dtos``,
which maps ``metadata=msg.message_metadata`` explicitly. These tests pin that
behaviour.
"""

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from modules.api import conversations as conversations_api
from modules.api.conversations import MessageCreateDTO, MessageResponseDTO


class _FakeQuery:
    def __init__(self, results, default=None):
        self._results = results
        self._default = default
        self._model = None

    def filter(self, *_args, **_kwargs):
        return self

    def order_by(self, *_args, **_kwargs):
        return self

    def first(self):
        if isinstance(self._results, list):
            return self._results[0] if self._results else self._default
        return self._results

    def all(self):
        if isinstance(self._results, list):
            return list(self._results)
        return [self._results] if self._results is not None else []


class _FakeDB:
    """Minimal Session shim keyed on model class.

    ``mapping[Model]`` defines the row(s) returned for ``db.query(Model)``;
    ``order_by(...).first()`` and ``.first()`` both consult the same value.
    """

    def __init__(self, mapping):
        self.mapping = mapping
        self.added = []
        self.committed = False

    def query(self, model):
        return _FakeQuery(self.mapping.get(model))

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.committed = True

    def refresh(self, obj):
        # Real ``Session.refresh`` populates server-side defaults (id,
        # created_at). The ``save_message`` test exercises a real
        # ``Message`` ORM instance and needs both to satisfy the DTO's
        # required fields. The buffered test doesn't trip this branch
        # because its assistant row is a pre-populated SimpleNamespace.
        if getattr(obj, "id", None) is None:
            obj.id = 12345
        if getattr(obj, "created_at", None) is None:
            obj.created_at = datetime.now(timezone.utc)


class _FakeExecutor:
    """Stand-in for ``ConversationGraphExecutor``.

    Yields a single ``{"type": "message", "content": ...}`` chunk so the
    handler's accumulator records a non-empty ``response_text``. The real
    executor would also persist the user + assistant rows; we skip that and
    let the test set up the assistant row directly via ``_FakeDB``.
    """

    def __init__(self, *_args, **_kwargs):
        pass

    async def execute_turn(self, *_args, **_kwargs):
        yield {"type": "message", "content": "ack"}


def _make_assistant_message():
    """A Message-shaped SimpleNamespace covering every field the DTO builder reads.

    Note ``message_metadata`` is a real ``dict`` — the bug was that the prior
    code path returned the ORM row, and Pydantic's ``from_attributes``
    serialiser would resolve ``msg.metadata`` to the SQLAlchemy declarative
    registry instead. SimpleNamespace doesn't have that pitfall, so this
    fixture's job is just to make sure the explicit DTO-builder path
    populates ``MessageResponseDTO.metadata`` from ``message_metadata``.
    """
    return SimpleNamespace(
        id=4242,
        conversation_id=777,
        sender="agent",
        sender_id=None,
        sender_type="agent",
        source_agent_id=44,
        target_agent_id=None,
        content="ack",
        content_type="text",
        role="assistant",
        tokens_used=12,
        model_used="claude-opus-4-7",
        provider_used="anthropic",
        response_time_ms=120,
        reasoning=None,
        confidence=None,
        tools_used=[],
        created_at=datetime.now(timezone.utc),
        tool_usage_details=None,
        reasoning_details=None,
        raw_response=None,
        display_hints=None,
        message_metadata={"agent_id": 44, "agent_name": "Test Agent"},
        artifacts=None,
    )


def _patch_handler_dependencies(monkeypatch, conversation, agent, assistant_msg, user_msg):
    """Wire up every collaborator ``add_message`` reaches for outside the DB.

    Keeps each patch on a single line so a future move/refactor surfaces one
    name at a time in the failure (instead of "import error in test fixture").
    """
    from modules.models import Agent, Message

    monkeypatch.setattr(
        conversations_api,
        "_get_conversation_by_slug",
        lambda *args, **kwargs: conversation,
    )
    monkeypatch.setattr(conversations_api, "run_tier0_gate", lambda **_kwargs: None)
    # ``ConversationGraphExecutor`` is imported inline inside the handler, so
    # the patch has to land on the source module — not on ``conversations_api``.
    from modules.conversations import graph_executor as graph_executor_module

    monkeypatch.setattr(
        graph_executor_module, "ConversationGraphExecutor", _FakeExecutor
    )
    monkeypatch.setattr(
        conversations_api,
        "can_user_continue_conversation",
        lambda *_args, **_kwargs: True,
    )
    # Mention parsing is non-fatal but noisy; short-circuit it to keep the
    # test focused on the buffered DTO path. Patched on the source module
    # because the handler does a local ``from ... import MentionParser``.
    from modules.services import mention_parser as mention_parser_module

    class _NoMentionParser:
        @staticmethod
        def parse_mentions(**_kwargs):
            return []

    monkeypatch.setattr(mention_parser_module, "MentionParser", _NoMentionParser)

    # Lifecycle validator lives in modules.agents.lifecycle and is imported
    # at call-time inside the handler; patching the source module is enough.
    from modules.agents import lifecycle as agent_lifecycle

    monkeypatch.setattr(agent_lifecycle, "validate_agent_execution", lambda **_: None)

    # Model-observability call is non-fatal but logs a warning if it raises.
    # Stub the service so the test stays quiet.
    monkeypatch.setattr(
        conversations_api,
        "get_model_discovery_service",
        lambda _db: SimpleNamespace(observe_model_use=lambda **_kwargs: None),
    )

    db_mapping = {
        Agent: agent,
        Message: [assistant_msg, user_msg],  # latest-first ordering shim
    }
    return _FakeDB(db_mapping)


@pytest.mark.asyncio
async def test_buffered_messages_returns_dto_with_dict_metadata(monkeypatch):
    """Regression: buffered endpoint must return a ``MessageResponseDTO`` whose
    ``metadata`` field is the row's JSON dict, never SQLAlchemy ``MetaData()``.
    """
    conversation = SimpleNamespace(
        id=777,
        slug="buffered-slug",
        ecosystem_id=1,
        status="active",
        agent_id=44,
        created_by_user_id=9,
        conversation_type="chat",
        message_count=0,
        updated_at=None,
        last_activity_at=None,
    )
    agent = SimpleNamespace(
        id=44,
        ecosystem_id=1,
        name="Test Agent",
        model="claude-opus-4-7",
        provider="anthropic",
        is_platform_agent=False,
        enabled=True,
        tools=[],
    )
    assistant_msg = _make_assistant_message()
    user_msg = SimpleNamespace(
        id=4241,
        conversation_id=777,
        role="user",
        sender="user",
        sender_id=9,
        sender_type="user",
        content="Hello",
        created_at=datetime.now(timezone.utc),
        message_metadata={},
    )
    user = SimpleNamespace(id=9, is_superuser=True)

    db = _patch_handler_dependencies(
        monkeypatch,
        conversation=conversation,
        agent=agent,
        assistant_msg=assistant_msg,
        user_msg=user_msg,
    )

    response = await conversations_api.add_message(
        slug="buffered-slug",
        message=MessageCreateDTO(content="Hello"),
        db=db,
        ecosystem_id=1,
        user=user,
    )

    assert isinstance(response, MessageResponseDTO), (
        "Handler should construct the DTO explicitly so Pydantic doesn't "
        "read ``Message.metadata`` (the SQLAlchemy declarative registry) "
        "via ``from_attributes``."
    )
    assert isinstance(response.metadata, dict)
    assert response.metadata == {"agent_id": 44, "agent_name": "Test Agent"}
    assert response.content == "ack"
    assert response.id == 4242
    assert response.role == "assistant"


def test_message_response_dto_from_orm_row_leaks_sqla_metadata():
    """Locks in the underlying Pydantic behaviour the buffered handler tripped on.

    If a future refactor reintroduces ``return agent_response`` (or any
    ``MessageResponseDTO.model_validate(orm_row)`` call) this assertion makes
    the failure mode obvious — Pydantic resolves ``.metadata`` to
    ``Base.metadata`` (a ``MetaData`` instance), not the row's JSONB column.
    """
    from sqlalchemy import MetaData

    from modules.models import Message

    orm_row = Message(
        conversation_id=777,
        sender="agent",
        sender_type="agent",
        content="ack",
        content_type="text",
        role="assistant",
        message_metadata={"agent_id": 44},
    )

    # ``Message.metadata`` is the SQLAlchemy declarative registry — confirm
    # before we exercise the Pydantic path so the assertion that follows
    # has a clear "this is the trap" anchor.
    assert isinstance(orm_row.metadata, MetaData)

    with pytest.raises(Exception) as excinfo:
        MessageResponseDTO.model_validate(orm_row)
    # Pydantic raises ValidationError; we don't import it to keep the test
    # resilient to pydantic v1/v2 differences. The error string carries the
    # diagnostic the original 500 surfaced in prod.
    assert "metadata" in str(excinfo.value).lower()


@pytest.mark.asyncio
async def test_save_message_returns_dto_with_dict_metadata(monkeypatch):
    """Regression: ``POST /messages/save`` had the same MetaData() leak as
    the buffered ``/messages`` path. The fix routes the persisted row
    through ``_build_message_response_dtos`` instead of returning the ORM
    row directly. This test exercises a real ``Message`` instance built by
    ``MessageBuilder.from_user`` (not a SimpleNamespace) so the SQLAlchemy
    ``.metadata`` trap is actually present on the row — proving the helper
    correctly reads ``message_metadata`` instead.
    """
    from modules.models import Agent, Message, User

    conversation = SimpleNamespace(
        id=778,
        slug="save-slug",
        ecosystem_id=1,
        status="active",
        agent_id=44,
        created_by_user_id=9,
        conversation_type="chat",
        message_count=0,
        updated_at=None,
        last_activity_at=None,
        # ``save_message`` auto-titles from the first user message when the
        # current title is still a system placeholder; a real Conversation row
        # always has ``title`` (no ``display_name`` column — the handler
        # hasattr-guards that one, so leaving it off keeps the guard covered).
        title="Conversation with Test Agent",
    )
    agent = SimpleNamespace(
        id=44,
        ecosystem_id=1,
        name="Test Agent",
        is_platform_agent=False,
        enabled=True,
    )
    # A real User row is needed so ``_build_message_response_dtos`` can
    # populate ``sender_info`` for the user-role message it just persisted.
    user_row = User(
        id=9,
        email="tester@example.org",
        username="tester",
        is_superuser=False,
    )
    user = SimpleNamespace(
        id=9,
        is_superuser=False,
        email="tester@example.org",
        username="tester",
    )

    monkeypatch.setattr(
        conversations_api,
        "_get_conversation_by_slug",
        lambda *args, **kwargs: conversation,
    )
    monkeypatch.setattr(
        conversations_api,
        "require_ecosystem_membership",
        lambda *_args, **_kwargs: None,
    )

    db = _FakeDB(
        {
            Agent: agent,
            User: user_row,
            # No pre-staged Message — ``save_message`` will db.add(...) its
            # own row built by MessageBuilder.from_user, and the helper
            # reads it directly from the function-local variable rather
            # than re-querying.
            Message: [],
        }
    )

    response = await conversations_api.save_message(
        slug="save-slug",
        message=MessageCreateDTO(content="Hello", metadata={"client_hint": "test"}),
        db=db,
        ecosystem_id=1,
        user=user,
    )

    # The persisted ``Message`` is a real ORM instance — confirm the .metadata
    # trap exists on it before validating the DTO came back clean.
    persisted = db.added[0]
    from sqlalchemy import MetaData

    assert isinstance(persisted.metadata, MetaData), (
        "Sanity check: a real Message ORM row exposes the SQLAlchemy "
        "declarative registry as ``.metadata``. If this ever stops being "
        "true, the bug class disappeared from under us and the regression "
        "test below is no longer load-bearing."
    )

    assert isinstance(response, MessageResponseDTO)
    assert isinstance(response.metadata, dict)
    # ``MessageBuilder.from_user`` mixes in ``user_id`` (legacy lookup path)
    # alongside the caller-supplied metadata. Both keys should survive.
    assert response.metadata.get("client_hint") == "test"
    assert response.metadata.get("user_id") == 9
    assert response.role == "user"
    assert response.content == "Hello"
