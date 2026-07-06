"""
Unit tests for ActivityPub federation MCP tools.

Tests federation tools across multiple MCP servers:
- Analytics: collect_federation_analytics, get_actor_federation_stats
- Discovery: discover_federated_actors, lookup_remote_actor, get_federation_status, list_blocked_instances
- Admin: block_federation_instance, unblock_federation_instance, set_instance_trust_level,
         get_federation_overview, retry_failed_deliveries
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch


class TestAnalyticsFederationTools:
    """Tests for Analytics MCP Server federation tools."""

    def test_analytics_server_initialization(self):
        """Test that analytics server initializes correctly."""
        from modules.mcp_servers.analytics.server import AnalyticsServer

        server = AnalyticsServer({})
        assert server.SERVER_NAME is not None

    def test_federation_analytics_tool_registered(self):
        """Test that collect_federation_analytics tool is registered."""
        from modules.mcp_servers.analytics.server import AnalyticsServer

        server = AnalyticsServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "collect_federation_analytics" in tool_names, \
            "collect_federation_analytics tool not registered"

    def test_actor_federation_stats_tool_registered(self):
        """Test that get_actor_federation_stats tool is registered."""
        from modules.mcp_servers.analytics.server import AnalyticsServer

        server = AnalyticsServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "get_actor_federation_stats" in tool_names, \
            "get_actor_federation_stats tool not registered"

    @pytest.mark.asyncio
    async def test_collect_federation_analytics_schema(self):
        """Test collect_federation_analytics has correct input schema."""
        from modules.mcp_servers.analytics.server import AnalyticsServer

        server = AnalyticsServer({})
        tool = server._tool_definitions.get("collect_federation_analytics")

        assert tool is not None
        schema = tool.input_schema

        # Check optional params
        assert "time_period" in schema.get("properties", {})

    @pytest.mark.asyncio
    async def test_get_actor_federation_stats_schema(self):
        """Test get_actor_federation_stats has correct input schema."""
        from modules.mcp_servers.analytics.server import AnalyticsServer

        server = AnalyticsServer({})
        tool = server._tool_definitions.get("get_actor_federation_stats")

        assert tool is not None
        schema = tool.input_schema

        # Check required param
        assert "target_agent_id" in schema.get("properties", {})


class TestDiscoveryFederationTools:
    """Tests for Discovery MCP Server federation tools."""

    def test_discovery_server_initialization(self):
        """Test that discovery server initializes correctly."""
        from modules.mcp_servers.discovery.server import DiscoveryServer

        server = DiscoveryServer({})
        assert server.SERVER_NAME is not None

    def test_discover_federated_actors_registered(self):
        """Test that discover_federated_actors tool is registered."""
        from modules.mcp_servers.discovery.server import DiscoveryServer

        server = DiscoveryServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "discover_federated_actors" in tool_names, \
            "discover_federated_actors tool not registered"

    def test_lookup_remote_actor_registered(self):
        """Test that lookup_remote_actor tool is registered."""
        from modules.mcp_servers.discovery.server import DiscoveryServer

        server = DiscoveryServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "lookup_remote_actor" in tool_names, \
            "lookup_remote_actor tool not registered"

    def test_get_federation_status_registered(self):
        """Test that get_federation_status tool is registered."""
        from modules.mcp_servers.discovery.server import DiscoveryServer

        server = DiscoveryServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "get_federation_status" in tool_names, \
            "get_federation_status tool not registered"

    def test_list_blocked_instances_registered(self):
        """Test that list_blocked_instances tool is registered."""
        from modules.mcp_servers.discovery.server import DiscoveryServer

        server = DiscoveryServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "list_blocked_instances" in tool_names, \
            "list_blocked_instances tool not registered"

    @pytest.mark.asyncio
    async def test_lookup_remote_actor_invalid_handle(self):
        """Test lookup_remote_actor with invalid handle format."""
        from modules.mcp_servers.discovery.server import DiscoveryServer

        server = DiscoveryServer({})

        # Invalid format (no @ symbol) - use internal method
        result = await server._lookup_remote_actor(
            actor_handle="invalidhandle",
            ecosystem_id=1,
        )

        assert result["status"] == "error"
        # Should indicate invalid format

    @pytest.mark.asyncio
    async def test_discover_federated_actors_schema(self):
        """Test discover_federated_actors has correct input schema."""
        from modules.mcp_servers.discovery.server import DiscoveryServer

        server = DiscoveryServer({})
        tool = server._tool_definitions.get("discover_federated_actors")

        assert tool is not None
        schema = tool.input_schema

        # Check optional params
        assert "actor_type" in schema.get("properties", {})
        assert "limit" in schema.get("properties", {})


class TestDiscoveryContentSearch:
    """Tests for discovery content search visibility semantics."""

    @pytest.mark.asyncio
    async def test_search_content_includes_same_ecosystem_private_federation_content(self):
        from modules.mcp_servers.discovery.server import DiscoveryServer

        server = DiscoveryServer({})
        mock_db = MagicMock()

        agent = MagicMock()
        agent.ecosystem_id = 7

        content = MagicMock()
        content.id = 11
        content.slug = "smoke-doc"
        content.filename = "smoke-doc.md"
        content.path = "uploads/7/smoke-doc.md"
        content.category = "general"
        content.federated_access = "none"
        content.ecosystem_id = 7
        content.uploaded_at.isoformat.return_value = "2026-04-05T00:00:00+00:00"
        content.vector_processing_status = "queued"
        content.vector_processed_at = None

        eco = MagicMock()
        eco.slug = "test-eco"
        eco.name = "Test Ecosystem"

        cat = MagicMock()
        cat.slug = "general"
        cat.name = "General"

        agent_query = MagicMock()
        agent_query.filter.return_value.first.return_value = agent

        content_query = MagicMock()
        content_query.join.return_value = content_query
        content_query.outerjoin.return_value = content_query
        content_query.filter.return_value = content_query
        content_query.count.return_value = 1
        content_query.order_by.return_value.offset.return_value.limit.return_value.all.return_value = [
            (content, eco, cat)
        ]

        summary_query = MagicMock()
        summary_query.filter.return_value.order_by.return_value.all.return_value = []

        mock_db.query.side_effect = [agent_query, content_query, summary_query]

        with patch.object(server, "_get_db_session", return_value=mock_db):
            result = await server._search_content(
                query="smoke-doc",
                ecosystem_id=7,
                agent_id=99,
            )

        assert result["status"] == "success"
        assert result["total"] == 1
        assert result["results"][0]["id"] == 11
        assert result["results"][0]["is_ecosystem_member"] is True
        assert result["results"][0]["vector_processing_status"] == "queued"


class TestAdminFederationTools:
    """Tests for Admin MCP Server federation tools."""

    def test_admin_server_initialization(self):
        """Test that admin server initializes correctly."""
        from modules.mcp_servers.admin.server import AdminServer

        server = AdminServer({})
        assert server.SERVER_NAME is not None

    def test_admin_audit_tools_registered(self):
        """Admin server should expose privileged audit feed tools."""
        from modules.mcp_servers.admin.server import AdminServer

        server = AdminServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "get_audit_feed" in tool_names
        assert "get_audit_feed_scope" in tool_names
        assert "get_follow_graph_health" in tool_names


class TestSocialFederatedFeedTools:
    """Tests for public/social federated feed MCP tools."""

    def test_social_server_registers_public_platform_feed(self):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "get_public_platform_feed" in tool_names

    def test_social_server_registers_subscription_tools(self):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "get_actor_subscriptions" in tool_names
        assert "set_actor_subscription" in tool_names

    def test_block_federation_instance_registered(self):
        """Test that block_federation_instance tool is registered."""
        from modules.mcp_servers.admin.server import AdminServer

        server = AdminServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "block_federation_instance" in tool_names, \
            "block_federation_instance tool not registered"

    def test_unblock_federation_instance_registered(self):
        """Test that unblock_federation_instance tool is registered."""
        from modules.mcp_servers.admin.server import AdminServer

        server = AdminServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "unblock_federation_instance" in tool_names, \
            "unblock_federation_instance tool not registered"

    def test_set_instance_trust_level_registered(self):
        """Test that set_instance_trust_level tool is registered."""
        from modules.mcp_servers.admin.server import AdminServer

        server = AdminServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "set_instance_trust_level" in tool_names, \
            "set_instance_trust_level tool not registered"

    def test_get_federation_overview_registered(self):
        """Test that get_federation_overview tool is registered."""
        from modules.mcp_servers.admin.server import AdminServer

        server = AdminServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "get_federation_overview" in tool_names, \
            "get_federation_overview tool not registered"

    def test_retry_failed_deliveries_registered(self):
        """Test that retry_failed_deliveries tool is registered."""
        from modules.mcp_servers.admin.server import AdminServer

        server = AdminServer({})
        tool_names = list(server._tool_definitions.keys())

        assert "retry_failed_deliveries" in tool_names, \
            "retry_failed_deliveries tool not registered"

    @pytest.mark.asyncio
    async def test_block_federation_instance_schema(self):
        """Test block_federation_instance has correct input schema."""
        from modules.mcp_servers.admin.server import AdminServer

        server = AdminServer({})
        tool = server._tool_definitions.get("block_federation_instance")

        assert tool is not None
        schema = tool.input_schema

        # Check required params
        props = schema.get("properties", {})
        assert "instance_domain" in props
        assert "reason" in props

    @pytest.mark.asyncio
    async def test_unblock_federation_instance_schema(self):
        """Test unblock_federation_instance has correct input schema."""
        from modules.mcp_servers.admin.server import AdminServer

        server = AdminServer({})
        tool = server._tool_definitions.get("unblock_federation_instance")

        assert tool is not None
        schema = tool.input_schema

        # Check required params
        props = schema.get("properties", {})
        assert "instance_domain" in props

    @pytest.mark.asyncio
    async def test_set_instance_trust_level_schema(self):
        """Test set_instance_trust_level has correct input schema."""
        from modules.mcp_servers.admin.server import AdminServer

        server = AdminServer({})
        tool = server._tool_definitions.get("set_instance_trust_level")

        assert tool is not None
        schema = tool.input_schema

        # Check required params
        props = schema.get("properties", {})
        assert "instance_domain" in props
        assert "trust_level" in props

    @pytest.mark.asyncio
    async def test_retry_failed_deliveries_schema(self):
        """Test retry_failed_deliveries has correct input schema."""
        from modules.mcp_servers.admin.server import AdminServer

        server = AdminServer({})
        tool = server._tool_definitions.get("retry_failed_deliveries")

        assert tool is not None
        schema = tool.input_schema

        # Check optional params
        assert "max_retries" in schema.get("properties", {})


class TestFederationModels:
    """Tests for ActivityPub federation database models."""

    def test_activitypub_actor_model_exists(self):
        """Test ActivityPubActor model is properly defined."""
        from modules.models import ActivityPubActor

        # Check expected columns
        assert hasattr(ActivityPubActor, 'ap_id')
        assert hasattr(ActivityPubActor, 'actor_type')
        assert hasattr(ActivityPubActor, 'actor_id')
        assert hasattr(ActivityPubActor, 'preferred_username')
        assert hasattr(ActivityPubActor, 'public_key_pem')
        assert hasattr(ActivityPubActor, 'private_key_pem')
        assert hasattr(ActivityPubActor, 'inbox_url')
        assert hasattr(ActivityPubActor, 'outbox_url')
        assert hasattr(ActivityPubActor, 'federation_enabled')

    def test_activitypub_inbox_model_exists(self):
        """Test ActivityPubInbox model is properly defined."""
        from modules.models import ActivityPubInbox

        assert hasattr(ActivityPubInbox, 'activity_id')
        assert hasattr(ActivityPubInbox, 'activity_type')
        assert hasattr(ActivityPubInbox, 'activity_json')
        assert hasattr(ActivityPubInbox, 'status')
        assert hasattr(ActivityPubInbox, 'sender_actor_uri')

    def test_activitypub_outbox_model_exists(self):
        """Test ActivityPubOutbox model is properly defined."""
        from modules.models import ActivityPubOutbox

        assert hasattr(ActivityPubOutbox, 'activity_type')
        assert hasattr(ActivityPubOutbox, 'activity_json')
        assert hasattr(ActivityPubOutbox, 'sender_actor_id')

    def test_activitypub_follower_model_exists(self):
        """Test ActivityPubFollower model is properly defined."""
        from modules.models import ActivityPubFollower

        assert hasattr(ActivityPubFollower, 'follower_uri')
        assert hasattr(ActivityPubFollower, 'actor_id')
        assert hasattr(ActivityPubFollower, 'status')

    def test_federated_peer_model_exists(self):
        """Test FederatedPeer model is properly defined."""
        from modules.models import FederatedPeer

        assert hasattr(FederatedPeer, 'base_url')
        assert hasattr(FederatedPeer, 'trust_level')
        assert hasattr(FederatedPeer, 'instance_id')

    def test_reaction_has_remote_actor_uri(self):
        """Test Reaction model has remote_actor_uri for federation."""
        from modules.models import Reaction
        from sqlalchemy import inspect

        mapper = inspect(Reaction)
        columns = [c.key for c in mapper.columns]

        assert 'remote_actor_uri' in columns, \
            "Reaction model missing remote_actor_uri for AP federation"

    def test_comment_has_remote_fields(self):
        """Test Comment model has remote actor fields."""
        from modules.models import Comment
        from sqlalchemy import inspect

        mapper = inspect(Comment)
        columns = [c.key for c in mapper.columns]

        assert 'remote_actor_uri' in columns, \
            "Comment model missing remote_actor_uri"
        assert 'remote_actor_name' in columns, \
            "Comment model missing remote_actor_name"
        assert 'ap_id' in columns, \
            "Comment model missing ap_id"

    def test_social_post_has_share_count(self):
        """Test SocialPost model has share_count for AP boosts."""
        from modules.models import SocialPost
        from sqlalchemy import inspect

        mapper = inspect(SocialPost)
        columns = [c.key for c in mapper.columns]

        assert 'share_count' in columns, \
            "SocialPost model missing share_count for AP Announce"


class TestFederationServices:
    """Tests for ActivityPub service imports and structure."""

    def test_webfinger_service_import(self):
        """Test WebFingerService can be imported."""
        from modules.activitypub.webfinger import WebFingerService
        assert WebFingerService is not None

    def test_actor_service_import(self):
        """Test ActorService can be imported."""
        from modules.activitypub.actors import ActorService
        assert ActorService is not None

    def test_activity_service_import(self):
        """Test ActivityService can be imported."""
        from modules.activitypub.activities import ActivityService
        assert ActivityService is not None

    def test_delivery_service_import(self):
        """Test DeliveryService can be imported."""
        from modules.activitypub.delivery import DeliveryService
        assert DeliveryService is not None

    def test_signature_service_import(self):
        """Test SignatureService can be imported."""
        from modules.activitypub.signatures import SignatureService
        assert SignatureService is not None

    def test_inbox_processor_import(self):
        """Test InboxProcessor can be imported."""
        from modules.activitypub.inbox_processor import InboxProcessor
        assert InboxProcessor is not None

    def test_content_serializer_import(self):
        """Test ContentSerializer can be imported."""
        from modules.activitypub import ContentSerializer
        assert ContentSerializer is not None


class TestFederationConstants:
    """Tests for ActivityPub constants."""

    def test_activity_types_defined(self):
        """Test that common activity types are defined."""
        from modules.activitypub.constants import ActivityType

        assert hasattr(ActivityType, 'FOLLOW')
        assert hasattr(ActivityType, 'LIKE')
        assert hasattr(ActivityType, 'CREATE')
        assert hasattr(ActivityType, 'DELETE')
        assert hasattr(ActivityType, 'UNDO')
        assert hasattr(ActivityType, 'ANNOUNCE')
        assert hasattr(ActivityType, 'ACCEPT')
        assert hasattr(ActivityType, 'REJECT')

    def test_actor_types_defined(self):
        """Test that actor types are defined."""
        from modules.activitypub.constants import ActorType

        assert hasattr(ActorType, 'PERSON')
        assert hasattr(ActorType, 'SERVICE')
        assert hasattr(ActorType, 'APPLICATION')
        assert hasattr(ActorType, 'GROUP')

    def test_visibility_levels_defined(self):
        """Test that visibility levels are defined."""
        from modules.activitypub.constants import Visibility

        assert hasattr(Visibility, 'PUBLIC')
        assert hasattr(Visibility, 'UNLISTED')
        assert hasattr(Visibility, 'FOLLOWERS')
        assert hasattr(Visibility, 'DIRECT')

    def test_content_types_defined(self):
        """Test that content types are defined."""
        from modules.activitypub import AP_CONTENT_TYPE, WEBFINGER_CONTENT_TYPE

        assert "activity+json" in AP_CONTENT_TYPE
        assert "jrd+json" in WEBFINGER_CONTENT_TYPE


class TestFederationIntegrationPoints:
    """Tests for federation integration with other platform components."""

    def test_social_mcp_integration(self):
        """Test that Social MCP server has federation awareness."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        tool_names = list(server._tool_definitions.keys())

        # Social server should have tools for social activities
        assert "create_post" in tool_names or "create_social_post" in tool_names, \
            "Social server should support post creation"

    def test_analytics_tracks_federation(self):
        """Test that Analytics server can track federation metrics."""
        from modules.mcp_servers.analytics.server import AnalyticsServer

        server = AnalyticsServer({})
        tool_names = list(server._tool_definitions.keys())

        # Should have federation analytics tools
        assert "collect_federation_analytics" in tool_names
        assert "get_actor_federation_stats" in tool_names

    def test_admin_manages_federation(self):
        """Test that Admin server can manage federation."""
        from modules.mcp_servers.admin.server import AdminServer

        server = AdminServer({})
        tool_names = list(server._tool_definitions.keys())

        # Should have federation management tools
        expected_tools = [
            "block_federation_instance",
            "unblock_federation_instance",
            "set_instance_trust_level",
            "get_federation_overview",
            "retry_failed_deliveries",
        ]

        for tool in expected_tools:
            assert tool in tool_names, f"Admin server missing federation tool: {tool}"

    def test_discovery_discovers_federated(self):
        """Test that Discovery server can discover federated actors."""
        from modules.mcp_servers.discovery.server import DiscoveryServer

        server = DiscoveryServer({})
        tool_names = list(server._tool_definitions.keys())

        # Should have federation discovery tools
        expected_tools = [
            "discover_federated_actors",
            "lookup_remote_actor",
            "get_federation_status",
            "list_blocked_instances",
        ]

        for tool in expected_tools:
            assert tool in tool_names, f"Discovery server missing federation tool: {tool}"
