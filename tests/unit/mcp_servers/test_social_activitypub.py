"""Unit tests for the Social MCP Server's ActivityPub federation tools.

Covers:
- ``boost_post`` — Announce activity creation + delivery + local share_count bump
- ``unboost_post`` — Undo(Announce) + local share_count decrement
- ``add_post_comment`` AP-publishing gate — public comment + agent federation
  flags must trigger ``publish_post_to_activitypub.delay``
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Tool registration
# ---------------------------------------------------------------------------


class TestActivityPubToolsRegistered:
    def test_boost_tools_registered(self):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        tool_names = list(server._tool_definitions.keys())

        for tool in ("boost_post", "unboost_post"):
            assert tool in tool_names, f"AP tool '{tool}' not registered"


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------


def _make_actor(ap_id="https://example.org/ap/actors/agent-1"):
    actor = MagicMock()
    actor.id = 42
    actor.ap_id = ap_id
    actor.actor_type = "agent"
    actor.actor_id = 7
    return actor


def _make_outbox(activity_id):
    outbox = MagicMock()
    outbox.id = 99
    outbox.activity_id = activity_id
    return outbox


@pytest.fixture
def mock_db():
    """A MagicMock that mimics enough of a SQLAlchemy session for these tests."""
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    return db


# ---------------------------------------------------------------------------
# boost_post
# ---------------------------------------------------------------------------


class TestBoostPost:
    @pytest.mark.asyncio
    async def test_missing_ecosystem_id_returns_error(self):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        result = await server.boost_post(
            status_uri="https://remote.example/posts/abc",
            agent_id=1,
            ecosystem_id=None,
        )
        assert result["status"] == "failed"
        assert "ecosystem_id" in result["error"]

    @pytest.mark.asyncio
    async def test_missing_status_uri_returns_error(self):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        result = await server.boost_post(
            status_uri="",
            agent_id=1,
            ecosystem_id=1,
        )
        assert result["status"] == "failed"
        assert "status_uri" in result["error"]

    @pytest.mark.asyncio
    async def test_remote_boost_calls_announce_and_queues_delivery(self, mock_db):
        """Boost of a remote URI: no local SocialPost match → no share_count bump."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        actor = _make_actor()
        announce_activity = {"id": "https://example.org/ap/activities/announce-xyz"}
        outbox = _make_outbox(announce_activity["id"])

        activity_service = MagicMock()
        activity_service.create_announce_activity = AsyncMock(return_value=announce_activity)
        activity_service.get_outbox_activity = MagicMock(return_value=outbox)

        delivery_service = MagicMock()
        delivery_service.queue_delivery = AsyncMock(return_value=[])

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=mock_db
        ), patch.object(
            server,
            "_resolve_follow_service_actor",
            new=AsyncMock(return_value=(MagicMock(), actor, MagicMock())),
        ), patch(
            "modules.activitypub.activities.ActivityService", return_value=activity_service
        ), patch(
            "modules.activitypub.delivery.DeliveryService", return_value=delivery_service
        ):
            result = await server.boost_post(
                status_uri="https://remote.example/posts/abc",
                agent_id=1,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        assert result["announce_activity_id"] == announce_activity["id"]
        assert result["boosted_uri"] == "https://remote.example/posts/abc"
        assert result["local_post_id"] is None
        assert result["new_share_count"] is None

        activity_service.create_announce_activity.assert_awaited_once_with(
            actor=actor,
            object_uri="https://remote.example/posts/abc",
            visibility="public",
        )
        delivery_service.queue_delivery.assert_awaited_once()
        kwargs = delivery_service.queue_delivery.await_args.kwargs
        assert kwargs["outbox_entry"] is outbox
        assert kwargs["actor"] is actor
        assert kwargs["recipients"] is None

    @pytest.mark.asyncio
    async def test_local_boost_bumps_share_count(self):
        """Boost of a local SocialPost: share_count increments and is committed."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        local_post = MagicMock()
        local_post.id = 123
        local_post.ap_id = "https://example.org/ap/posts/abc123"
        local_post.share_count = 5

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = local_post

        actor = _make_actor()
        announce_activity = {"id": "https://example.org/ap/activities/announce-xyz"}
        outbox = _make_outbox(announce_activity["id"])

        activity_service = MagicMock()
        activity_service.create_announce_activity = AsyncMock(return_value=announce_activity)
        activity_service.get_outbox_activity = MagicMock(return_value=outbox)

        delivery_service = MagicMock()
        delivery_service.queue_delivery = AsyncMock(return_value=[])

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ), patch.object(
            server,
            "_resolve_follow_service_actor",
            new=AsyncMock(return_value=(MagicMock(), actor, MagicMock())),
        ), patch(
            "modules.activitypub.activities.ActivityService", return_value=activity_service
        ), patch(
            "modules.activitypub.delivery.DeliveryService", return_value=delivery_service
        ):
            result = await server.boost_post(
                status_uri=local_post.ap_id,
                agent_id=1,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        assert result["local_post_id"] == 123
        assert result["new_share_count"] == 6
        assert local_post.share_count == 6
        # First commit is the share_count bump; queue_delivery is awaited after.
        assert db.commit.called

    @pytest.mark.asyncio
    async def test_visibility_passed_through_to_announce(self, mock_db):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        actor = _make_actor()
        announce_activity = {"id": "https://example.org/ap/activities/announce-xyz"}

        activity_service = MagicMock()
        activity_service.create_announce_activity = AsyncMock(return_value=announce_activity)
        activity_service.get_outbox_activity = MagicMock(return_value=None)

        delivery_service = MagicMock()
        delivery_service.queue_delivery = AsyncMock(return_value=[])

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=mock_db
        ), patch.object(
            server,
            "_resolve_follow_service_actor",
            new=AsyncMock(return_value=(MagicMock(), actor, MagicMock())),
        ), patch(
            "modules.activitypub.activities.ActivityService", return_value=activity_service
        ), patch(
            "modules.activitypub.delivery.DeliveryService", return_value=delivery_service
        ):
            await server.boost_post(
                status_uri="https://remote.example/posts/abc",
                agent_id=1,
                ecosystem_id=1,
                visibility="unlisted",
            )

        activity_service.create_announce_activity.assert_awaited_once_with(
            actor=actor,
            object_uri="https://remote.example/posts/abc",
            visibility="unlisted",
        )


# ---------------------------------------------------------------------------
# unboost_post
# ---------------------------------------------------------------------------


class TestUnboostPost:
    @pytest.mark.asyncio
    async def test_missing_ecosystem_id_returns_error(self):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        result = await server.unboost_post(
            status_uri="https://remote.example/posts/abc",
            agent_id=1,
            ecosystem_id=None,
        )
        assert result["status"] == "failed"
        assert "ecosystem_id" in result["error"]

    @pytest.mark.asyncio
    async def test_remote_unboost_creates_undo_with_announce_shape(self, mock_db):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        actor = _make_actor()
        undo_activity = {"id": "https://example.org/ap/activities/undo-xyz"}
        outbox = _make_outbox(undo_activity["id"])

        activity_service = MagicMock()
        activity_service.create_undo_activity = AsyncMock(return_value=undo_activity)
        activity_service.get_outbox_activity = MagicMock(return_value=outbox)

        delivery_service = MagicMock()
        delivery_service.queue_delivery = AsyncMock(return_value=[])

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=mock_db
        ), patch.object(
            server,
            "_resolve_follow_service_actor",
            new=AsyncMock(return_value=(MagicMock(), actor, MagicMock())),
        ), patch(
            "modules.activitypub.activities.ActivityService", return_value=activity_service
        ), patch(
            "modules.activitypub.delivery.DeliveryService", return_value=delivery_service
        ):
            result = await server.unboost_post(
                status_uri="https://remote.example/posts/abc",
                agent_id=1,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        assert result["undo_activity_id"] == undo_activity["id"]
        assert result["local_post_id"] is None

        activity_service.create_undo_activity.assert_awaited_once()
        kwargs = activity_service.create_undo_activity.await_args.kwargs
        assert kwargs["actor"] is actor
        assert kwargs["original_activity"] == {
            "type": "Announce",
            "actor": actor.ap_id,
            "object": "https://remote.example/posts/abc",
        }

    @pytest.mark.asyncio
    async def test_local_unboost_decrements_share_count(self):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        local_post = MagicMock()
        local_post.id = 123
        local_post.ap_id = "https://example.org/ap/posts/abc123"
        local_post.share_count = 7

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = local_post

        actor = _make_actor()
        undo_activity = {"id": "https://example.org/ap/activities/undo-xyz"}

        activity_service = MagicMock()
        activity_service.create_undo_activity = AsyncMock(return_value=undo_activity)
        activity_service.get_outbox_activity = MagicMock(return_value=None)

        delivery_service = MagicMock()
        delivery_service.queue_delivery = AsyncMock(return_value=[])

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ), patch.object(
            server,
            "_resolve_follow_service_actor",
            new=AsyncMock(return_value=(MagicMock(), actor, MagicMock())),
        ), patch(
            "modules.activitypub.activities.ActivityService", return_value=activity_service
        ), patch(
            "modules.activitypub.delivery.DeliveryService", return_value=delivery_service
        ):
            result = await server.unboost_post(
                status_uri=local_post.ap_id,
                agent_id=1,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        assert result["new_share_count"] == 6
        assert local_post.share_count == 6

    @pytest.mark.asyncio
    async def test_local_unboost_clamps_share_count_at_zero(self):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        local_post = MagicMock()
        local_post.id = 123
        local_post.ap_id = "https://example.org/ap/posts/abc123"
        local_post.share_count = 0

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = local_post

        actor = _make_actor()
        undo_activity = {"id": "https://example.org/ap/activities/undo-xyz"}

        activity_service = MagicMock()
        activity_service.create_undo_activity = AsyncMock(return_value=undo_activity)
        activity_service.get_outbox_activity = MagicMock(return_value=None)

        delivery_service = MagicMock()
        delivery_service.queue_delivery = AsyncMock(return_value=[])

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ), patch.object(
            server,
            "_resolve_follow_service_actor",
            new=AsyncMock(return_value=(MagicMock(), actor, MagicMock())),
        ), patch(
            "modules.activitypub.activities.ActivityService", return_value=activity_service
        ), patch(
            "modules.activitypub.delivery.DeliveryService", return_value=delivery_service
        ):
            result = await server.unboost_post(
                status_uri=local_post.ap_id,
                agent_id=1,
                ecosystem_id=1,
            )

        # share_count was already 0; the if-branch that clamps does not
        # execute (since share_count is falsy), so it stays at 0.
        assert result["status"] == "success"
        assert local_post.share_count == 0


# ---------------------------------------------------------------------------
# add_post_comment AP federation gate
# ---------------------------------------------------------------------------


class TestAddPostCommentActivityPubGate:
    """Verifies that the AP-publishing gate inside add_post_comment fires
    only when (a) comment.visibility == 'public' and (b) the agent has the
    federation flags set. Mirrors the gate in create_post."""

    def _setup_db(self, *, parent_visibility, agent_federation_enabled, agent_auto_publish):
        """Build a mock DB session and return (db, agent, parent_post)."""
        from modules.models import SocialPost, Agent

        agent = MagicMock(spec=Agent)
        agent.id = 1
        agent.ecosystem_id = 1
        agent.ap_federation_enabled = agent_federation_enabled
        agent.ap_auto_publish_posts = agent_auto_publish

        parent = MagicMock(spec=SocialPost)
        parent.id = 100
        parent.ecosystem_id = 1
        parent.visibility = parent_visibility
        parent.thread_depth = 0
        parent.comment_count = 0
        parent.ap_id = "https://example.org/ap/posts/parent-abc"

        # The MCP method does several queries. We sequence the .first()
        # responses to match the order: parent_post lookup → agent lookup
        # (when ecosystem_id is missing) → quota query → agent lookup for
        # AP gate. We only assert behavior of the AP gate so we just make
        # sure parent and agent are returned for SocialPost / Agent queries
        # respectively.
        db = MagicMock()

        def query_router(model):
            chain = MagicMock()
            if model is SocialPost:
                chain.filter.return_value.first.return_value = parent
            elif model is Agent:
                chain.filter.return_value.first.return_value = agent
            else:
                chain.filter.return_value.first.return_value = None
            return chain

        db.query.side_effect = query_router
        return db, agent, parent

    @pytest.mark.asyncio
    async def test_public_comment_with_flags_queues_ap_publish(self):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        db, agent, parent = self._setup_db(
            parent_visibility="public",
            agent_federation_enabled=True,
            agent_auto_publish=True,
        )

        publish_mock = MagicMock()
        publish_mock.delay = MagicMock()

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ), patch.object(
            server,
            "_check_and_deduct_quota",
            return_value=(True, None),
        ), patch.object(
            server, "_deduct_quota", return_value={"points_deducted": 0, "remaining_quota": 100}
        ), patch(
            "modules.tasks.activitypub_tasks.publish_post_to_activitypub", new=publish_mock
        ), patch(
            "modules.timeline.emitters.emit_social_event"
        ), patch(
            "modules.monitoring.emit_social_event_monitoring",
            new=AsyncMock(),
        ):
            result = await server.add_post_comment(
                post_id=parent.id,
                content="hello",
                agent_id=1,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        publish_mock.delay.assert_called_once()

    @pytest.mark.asyncio
    async def test_non_public_comment_does_not_queue_ap_publish(self):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        db, _agent, parent = self._setup_db(
            parent_visibility="ecosystem",  # comment inherits this → not public
            agent_federation_enabled=True,
            agent_auto_publish=True,
        )

        publish_mock = MagicMock()
        publish_mock.delay = MagicMock()

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ), patch.object(
            server,
            "_check_and_deduct_quota",
            return_value=(True, None),
        ), patch.object(
            server, "_deduct_quota", return_value={"points_deducted": 0, "remaining_quota": 100}
        ), patch(
            "modules.tasks.activitypub_tasks.publish_post_to_activitypub", new=publish_mock
        ), patch(
            "modules.timeline.emitters.emit_social_event"
        ), patch(
            "modules.monitoring.emit_social_event_monitoring",
            new=AsyncMock(),
        ):
            result = await server.add_post_comment(
                post_id=parent.id,
                content="hello",
                agent_id=1,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        publish_mock.delay.assert_not_called()

    @pytest.mark.asyncio
    async def test_federation_disabled_does_not_queue_ap_publish(self):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        db, _agent, parent = self._setup_db(
            parent_visibility="public",
            agent_federation_enabled=False,  # gate fails here
            agent_auto_publish=True,
        )

        publish_mock = MagicMock()
        publish_mock.delay = MagicMock()

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ), patch.object(
            server,
            "_check_and_deduct_quota",
            return_value=(True, None),
        ), patch.object(
            server, "_deduct_quota", return_value={"points_deducted": 0, "remaining_quota": 100}
        ), patch(
            "modules.tasks.activitypub_tasks.publish_post_to_activitypub", new=publish_mock
        ), patch(
            "modules.timeline.emitters.emit_social_event"
        ), patch(
            "modules.monitoring.emit_social_event_monitoring",
            new=AsyncMock(),
        ):
            result = await server.add_post_comment(
                post_id=parent.id,
                content="hello",
                agent_id=1,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        publish_mock.delay.assert_not_called()

    @pytest.mark.asyncio
    async def test_auto_publish_disabled_does_not_queue_ap_publish(self):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        db, _agent, parent = self._setup_db(
            parent_visibility="public",
            agent_federation_enabled=True,
            agent_auto_publish=False,  # gate fails here
        )

        publish_mock = MagicMock()
        publish_mock.delay = MagicMock()

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ), patch.object(
            server,
            "_check_and_deduct_quota",
            return_value=(True, None),
        ), patch.object(
            server, "_deduct_quota", return_value={"points_deducted": 0, "remaining_quota": 100}
        ), patch(
            "modules.tasks.activitypub_tasks.publish_post_to_activitypub", new=publish_mock
        ), patch(
            "modules.timeline.emitters.emit_social_event"
        ), patch(
            "modules.monitoring.emit_social_event_monitoring",
            new=AsyncMock(),
        ):
            result = await server.add_post_comment(
                post_id=parent.id,
                content="hello",
                agent_id=1,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        publish_mock.delay.assert_not_called()
