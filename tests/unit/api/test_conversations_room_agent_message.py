from datetime import datetime, timezone
from types import SimpleNamespace

from modules.api import conversations as conversations_api
from modules.api.conversations import send_agent_message_to_room
from modules.models import Agent, Conversation, SocialRoom, UserEcosystemMembership


class _FakeQuery:
    def __init__(self, result):
        self._result = result

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        if isinstance(self._result, list):
            return self._result[0] if self._result else None
        return self._result

    def all(self):
        if isinstance(self._result, list):
            return self._result
        return [self._result] if self._result is not None else []


class _FakeDB:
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
        if getattr(obj, "id", None) is None:
            obj.id = 12345
        if getattr(obj, "created_at", None) is None:
            obj.created_at = datetime.now(timezone.utc)


def test_room_agent_message_is_write_only_non_llm(monkeypatch):
    # Ensure membership gate does not block the unit test.
    monkeypatch.setattr(
        conversations_api,
        "require_ecosystem_membership_or_superuser",
        lambda db, user, ecosystem_id: None,
    )

    # Guard against accidental introduction of graph execution in this endpoint.
    monkeypatch.setattr(
        conversations_api,
        "ConversationGraphExecutor",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("LLM executor should not be used")),
        raising=False,
    )

    conversation = SimpleNamespace(
        id=777,
        slug="room-slug",
        # ``MessageBuilder.from_agent`` reads conversation_type to thread
        # the right kind of row into Message.
        conversation_type="agent-task",
        message_count=4,
        updated_at=None,
        last_activity_at=None,
        last_assistant_message_at=None,
    )
    social_room = SimpleNamespace(
        conversation_id=777,
        owner_ecosystem_id=1,
        visibility_policy={"post": "ecosystem_members"},
        conversation=conversation,
    )
    agent = SimpleNamespace(id=44, ecosystem_id=1, is_platform_agent=False)
    # ``membership_allows_participation_action`` reads
    # ``effective_access_tier`` and ``membership_role`` (for role_config). A
    # member-tier membership with no role_config is enough to let the
    # default-action allow-list authorise social_post for this test.
    membership = SimpleNamespace(
        ecosystem_id=1,
        effective_access_tier="member",
        membership_role=None,
    )
    # is_superuser is consulted by the post-policy bypass at
    # api/conversations.py — non-superuser path is the realistic default
    # for this test's setup.
    user = SimpleNamespace(id=9, is_superuser=False)

    db = _FakeDB(
        {
            Conversation: conversation,
            SocialRoom: social_room,
            Agent: agent,
            UserEcosystemMembership: [membership],
        }
    )

    response = send_agent_message_to_room(
        slug="room-slug",
        content="Room status update",
        message_type="announcement",
        agent_id=44,
        db=db,
        ecosystem_id=1,
        user=user,
    )

    assert db.committed is True
    assert response.conversation_id == 777
    assert response.content == "Room status update"

    # Endpoint must only persist a room message record (no graph/LLM turn).
    persisted_message = db.added[0]
    assert persisted_message.message_metadata["social_room_message"] is True
    assert persisted_message.message_metadata["message_type"] == "announcement"
    # ``Conversation.message_count`` is auto-synced by a SQLAlchemy event
    # listener bound to Message INSERTs. ``_FakeDB.add`` doesn't fire
    # listeners, so we don't assert the increment here — it's covered by
    # the integration tests that exercise the real Session. We DO assert
    # that the endpoint left the counter alone (didn't manually mutate it),
    # which is the behaviour this unit test is actually scoped to.
    assert conversation.message_count == 4
