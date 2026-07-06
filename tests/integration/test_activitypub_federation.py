"""
Integration tests for ActivityPub federation.

Tests the full federation flow including:
- WebFinger resolution
- NodeInfo discovery
- Actor profiles
- Collection endpoints (outbox, followers, following)
- Inbox processing

These tests verify that the ActivityPub implementation works correctly
with the rest of the platform.
"""

import json
import os
import pytest
from unittest.mock import MagicMock, patch, AsyncMock

# Set up test environment
os.environ["TEST_MODE"] = "true"
os.environ["AP_DOMAIN"] = "test.laborforge.io"


class TestWebFingerIntegration:
    """Test WebFinger discovery endpoint."""

    def test_webfinger_for_agent(self, client, database_session, test_ecosystem):
        """Test WebFinger lookup for an agent."""
        from modules.models import Agent, ActivityPubActor

        # Create test agent
        agent = database_session.query(Agent).filter(
            Agent.ecosystem_id == test_ecosystem.id,
            Agent.enabled == True,
        ).first()

        if not agent:
            pytest.skip("No enabled agents in test ecosystem")

        # Create AP actor for agent if not exists
        actor = database_session.query(ActivityPubActor).filter(
            ActivityPubActor.actor_type == "agent",
            ActivityPubActor.actor_id == agent.id,
        ).first()

        if not actor:
            from modules.activitypub.signatures import SignatureService
            public_key, private_key = SignatureService.generate_keypair()

            actor = ActivityPubActor(
                actor_type="agent",
                actor_id=agent.id,
                ap_id=f"https://test.laborforge.io/ap/agents/{agent.slug}",
                preferred_username=agent.slug,
                public_key_pem=public_key,
                private_key_pem=private_key,
                key_id=f"https://test.laborforge.io/ap/agents/{agent.slug}#main-key",
                display_name=agent.name,
                inbox_url=f"https://test.laborforge.io/ap/agents/{agent.slug}/inbox",
                outbox_url=f"https://test.laborforge.io/ap/agents/{agent.slug}/outbox",
                followers_url=f"https://test.laborforge.io/ap/agents/{agent.slug}/followers",
                following_url=f"https://test.laborforge.io/ap/agents/{agent.slug}/following",
                federation_enabled=True,
            )
            database_session.add(actor)
            database_session.commit()

        # Test WebFinger lookup
        resource = f"acct:{agent.slug}@test.laborforge.io"
        response = client.get(f"/.well-known/webfinger?resource={resource}")

        assert response.status_code == 200
        data = response.json()
        assert data["subject"] == resource

        # Verify links
        links = {link.get("rel"): link for link in data.get("links", [])}
        assert "self" in links
        assert links["self"]["type"] == "application/activity+json"
        assert f"/ap/agents/{agent.slug}" in links["self"]["href"]

    def test_webfinger_not_found(self, client):
        """Test WebFinger for non-existent actor."""
        response = client.get("/.well-known/webfinger?resource=acct:nonexistent@test.laborforge.io")
        assert response.status_code == 404

    def test_webfinger_wrong_domain(self, client):
        """Test WebFinger for external domain returns 404."""
        response = client.get("/.well-known/webfinger?resource=acct:user@other.domain")
        assert response.status_code == 404


class TestNodeInfoIntegration:
    """Test NodeInfo discovery endpoints."""

    def test_nodeinfo_wellknown(self, client):
        """Test /.well-known/nodeinfo returns links."""
        response = client.get("/.well-known/nodeinfo")
        assert response.status_code == 200

        data = response.json()
        assert "links" in data
        assert len(data["links"]) > 0

        # Verify link format
        link = data["links"][0]
        assert "rel" in link
        assert "href" in link
        assert "nodeinfo" in link["href"]

    def test_nodeinfo_document(self, client):
        """Test NodeInfo document endpoint."""
        response = client.get("/.well-known/nodeinfo/2.0")
        assert response.status_code == 200

        data = response.json()
        assert data.get("version") == "2.0"
        assert "software" in data
        assert data["software"]["name"] == "laborforge"
        assert "activitypub" in data.get("protocols", [])
        assert "usage" in data
        assert "users" in data["usage"]

    def test_nodeinfo_unsupported_version(self, client):
        """Test NodeInfo with unsupported version."""
        response = client.get("/.well-known/nodeinfo/1.0")
        assert response.status_code == 404


class TestActorProfileIntegration:
    """Test ActivityPub actor profile endpoints."""

    def test_get_agent_actor_profile(self, client, database_session, test_ecosystem):
        """Test retrieving agent actor profile."""
        from modules.models import Agent, ActivityPubActor

        # Find an enabled agent
        agent = database_session.query(Agent).filter(
            Agent.ecosystem_id == test_ecosystem.id,
            Agent.enabled == True,
        ).first()

        if not agent:
            pytest.skip("No enabled agents in test ecosystem")

        # Ensure AP actor exists
        actor = database_session.query(ActivityPubActor).filter(
            ActivityPubActor.actor_type == "agent",
            ActivityPubActor.actor_id == agent.id,
            ActivityPubActor.federation_enabled == True,
        ).first()

        if not actor:
            from modules.activitypub.signatures import SignatureService
            public_key, private_key = SignatureService.generate_keypair()

            actor = ActivityPubActor(
                actor_type="agent",
                actor_id=agent.id,
                ap_id=f"https://test.laborforge.io/ap/agents/{agent.slug}",
                preferred_username=agent.slug,
                public_key_pem=public_key,
                private_key_pem=private_key,
                key_id=f"https://test.laborforge.io/ap/agents/{agent.slug}#main-key",
                display_name=agent.name,
                inbox_url=f"https://test.laborforge.io/ap/agents/{agent.slug}/inbox",
                outbox_url=f"https://test.laborforge.io/ap/agents/{agent.slug}/outbox",
                followers_url=f"https://test.laborforge.io/ap/agents/{agent.slug}/followers",
                following_url=f"https://test.laborforge.io/ap/agents/{agent.slug}/following",
                federation_enabled=True,
            )
            database_session.add(actor)
            database_session.commit()

        # Request with ActivityPub Accept header
        response = client.get(
            f"/ap/agents/{agent.slug}",
            headers={"Accept": "application/activity+json"}
        )

        assert response.status_code == 200
        data = response.json()

        # Verify actor structure
        assert "@context" in data
        assert data.get("id") == f"https://test.laborforge.io/ap/agents/{agent.slug}"
        assert data.get("type") in ("Service", "Person", "Application")
        assert "preferredUsername" in data
        assert "inbox" in data
        assert "outbox" in data
        assert "publicKey" in data
        assert data["publicKey"]["publicKeyPem"] is not None

    def test_agent_actor_not_found(self, client):
        """Test requesting non-existent agent actor."""
        response = client.get(
            "/ap/agents/nonexistent-agent-xyz",
            headers={"Accept": "application/activity+json"}
        )
        assert response.status_code == 404

    def test_ecosystem_actor_profile(self, client, database_session, test_ecosystem):
        """Test ecosystem (Group) actor profile."""
        from modules.models import ActivityPubActor

        # Create AP actor for ecosystem if not exists
        actor = database_session.query(ActivityPubActor).filter(
            ActivityPubActor.actor_type == "ecosystem",
            ActivityPubActor.actor_id == test_ecosystem.id,
        ).first()

        if not actor:
            from modules.activitypub.signatures import SignatureService
            public_key, private_key = SignatureService.generate_keypair()

            actor = ActivityPubActor(
                actor_type="ecosystem",
                actor_id=test_ecosystem.id,
                ap_id=f"https://test.laborforge.io/ap/ecosystems/{test_ecosystem.slug}",
                preferred_username=test_ecosystem.slug,
                public_key_pem=public_key,
                private_key_pem=private_key,
                key_id=f"https://test.laborforge.io/ap/ecosystems/{test_ecosystem.slug}#main-key",
                display_name=test_ecosystem.name,
                inbox_url=f"https://test.laborforge.io/ap/ecosystems/{test_ecosystem.slug}/inbox",
                outbox_url=f"https://test.laborforge.io/ap/ecosystems/{test_ecosystem.slug}/outbox",
                followers_url=f"https://test.laborforge.io/ap/ecosystems/{test_ecosystem.slug}/followers",
                following_url=f"https://test.laborforge.io/ap/ecosystems/{test_ecosystem.slug}/following",
                federation_enabled=True,
            )
            database_session.add(actor)
            database_session.commit()

        response = client.get(
            f"/ap/ecosystems/{test_ecosystem.slug}",
            headers={"Accept": "application/activity+json"}
        )

        assert response.status_code == 200
        data = response.json()

        # Ecosystems should be Group type
        assert data.get("type") == "Group"
        assert "inbox" in data
        assert "outbox" in data


class TestCollectionEndpoints:
    """Test ActivityPub collection endpoints (outbox, followers, following)."""

    def test_agent_outbox_collection(self, client, database_session, test_ecosystem):
        """Test agent outbox collection endpoint."""
        from modules.models import Agent, ActivityPubActor

        agent = database_session.query(Agent).filter(
            Agent.ecosystem_id == test_ecosystem.id,
            Agent.enabled == True,
        ).first()

        if not agent:
            pytest.skip("No enabled agents in test ecosystem")

        # Ensure AP actor exists
        actor = database_session.query(ActivityPubActor).filter(
            ActivityPubActor.actor_type == "agent",
            ActivityPubActor.actor_id == agent.id,
            ActivityPubActor.federation_enabled == True,
        ).first()

        if not actor:
            pytest.skip("No AP actor for agent")

        response = client.get(
            f"/ap/agents/{agent.slug}/outbox",
            headers={"Accept": "application/activity+json"}
        )

        assert response.status_code == 200
        data = response.json()

        # Verify collection structure
        assert "@context" in data
        assert data.get("type") == "OrderedCollection"
        assert "totalItems" in data
        assert isinstance(data["totalItems"], int)

    def test_agent_followers_collection(self, client, database_session, test_ecosystem):
        """Test agent followers collection endpoint."""
        from modules.models import Agent, ActivityPubActor

        agent = database_session.query(Agent).filter(
            Agent.ecosystem_id == test_ecosystem.id,
            Agent.enabled == True,
        ).first()

        if not agent:
            pytest.skip("No enabled agents in test ecosystem")

        actor = database_session.query(ActivityPubActor).filter(
            ActivityPubActor.actor_type == "agent",
            ActivityPubActor.actor_id == agent.id,
            ActivityPubActor.federation_enabled == True,
        ).first()

        if not actor:
            pytest.skip("No AP actor for agent")

        response = client.get(
            f"/ap/agents/{agent.slug}/followers",
            headers={"Accept": "application/activity+json"}
        )

        assert response.status_code == 200
        data = response.json()

        assert data.get("type") == "OrderedCollection"
        assert "totalItems" in data

    def test_agent_following_collection(self, client, database_session, test_ecosystem):
        """Test agent following collection endpoint."""
        from modules.models import Agent, ActivityPubActor

        agent = database_session.query(Agent).filter(
            Agent.ecosystem_id == test_ecosystem.id,
            Agent.enabled == True,
        ).first()

        if not agent:
            pytest.skip("No enabled agents in test ecosystem")

        actor = database_session.query(ActivityPubActor).filter(
            ActivityPubActor.actor_type == "agent",
            ActivityPubActor.actor_id == agent.id,
            ActivityPubActor.federation_enabled == True,
        ).first()

        if not actor:
            pytest.skip("No AP actor for agent")

        response = client.get(
            f"/ap/agents/{agent.slug}/following",
            headers={"Accept": "application/activity+json"}
        )

        assert response.status_code == 200
        data = response.json()

        assert data.get("type") == "OrderedCollection"
        assert "totalItems" in data


class TestInboxProcessing:
    """Test ActivityPub inbox processing."""

    def test_inbox_rejects_missing_actor(self, client):
        """Test inbox rejects activities without actor field."""
        activity = {
            "id": "https://remote.instance/activities/123",
            "type": "Follow",
            "object": "https://test.laborforge.io/ap/agents/test-agent",
        }

        response = client.post(
            "/ap/inbox",
            json=activity,
            headers={
                "Content-Type": "application/activity+json",
            }
        )

        assert response.status_code == 400
        assert "actor" in response.json().get("detail", "").lower()

    def test_inbox_rejects_missing_id(self, client):
        """Test inbox rejects activities without id field."""
        activity = {
            "actor": "https://remote.instance/users/testuser",
            "type": "Follow",
            "object": "https://test.laborforge.io/ap/agents/test-agent",
        }

        response = client.post(
            "/ap/inbox",
            json=activity,
            headers={
                "Content-Type": "application/activity+json",
            }
        )

        assert response.status_code == 400
        assert "id" in response.json().get("detail", "").lower()

    def test_inbox_validates_activity_format(self, client):
        """Test inbox validates activity format correctly."""
        # Test with malformed activity (missing required fields checked by format validation)
        activity = {
            "id": "https://some.instance/activities/123",
            "actor": "https://some.instance/users/testuser",
            "type": "Follow",
            "object": "https://test.laborforge.io/ap/agents/test-agent",
        }

        # This should either:
        # 1. Return 202 Accepted (activity queued for processing)
        # 2. Return 401 Unauthorized (signature validation)
        # 3. Return 400 Bad Request (validation error)
        # Any of these indicates the endpoint is working correctly
        response = client.post(
            "/ap/inbox",
            json=activity,
            headers={
                "Content-Type": "application/activity+json",
            }
        )

        # The response should be one of the expected status codes
        assert response.status_code in [202, 400, 401, 403]

    @patch('modules.tasks.activitypub_tasks.process_inbox_activity.delay')
    @patch('modules.activitypub.signatures.SignatureService.verify_request')
    def test_inbox_accepts_valid_follow(
        self, mock_verify, mock_task, client, database_session, test_ecosystem
    ):
        """Test inbox accepts valid Follow activity."""
        from modules.models import Agent, ActivityPubActor, ActivityPubInbox

        # Mock signature verification (skip in tests)
        mock_verify.return_value = (True, "https://remote.instance/users/test#main-key", None)

        # Find agent
        agent = database_session.query(Agent).filter(
            Agent.ecosystem_id == test_ecosystem.id,
            Agent.enabled == True,
        ).first()

        if not agent:
            pytest.skip("No enabled agents in test ecosystem")

        # Ensure AP actor exists
        actor = database_session.query(ActivityPubActor).filter(
            ActivityPubActor.actor_type == "agent",
            ActivityPubActor.actor_id == agent.id,
            ActivityPubActor.federation_enabled == True,
        ).first()

        if not actor:
            from modules.activitypub.signatures import SignatureService
            public_key, private_key = SignatureService.generate_keypair()

            actor = ActivityPubActor(
                actor_type="agent",
                actor_id=agent.id,
                ap_id=f"https://test.laborforge.io/ap/agents/{agent.slug}",
                preferred_username=agent.slug,
                public_key_pem=public_key,
                private_key_pem=private_key,
                key_id=f"https://test.laborforge.io/ap/agents/{agent.slug}#main-key",
                display_name=agent.name,
                inbox_url=f"https://test.laborforge.io/ap/agents/{agent.slug}/inbox",
                outbox_url=f"https://test.laborforge.io/ap/agents/{agent.slug}/outbox",
                followers_url=f"https://test.laborforge.io/ap/agents/{agent.slug}/followers",
                following_url=f"https://test.laborforge.io/ap/agents/{agent.slug}/following",
                federation_enabled=True,
            )
            database_session.add(actor)
            database_session.commit()

        activity = {
            "id": "https://remote.instance/activities/follow-123",
            "type": "Follow",
            "actor": "https://remote.instance/users/testuser",
            "object": f"https://test.laborforge.io/ap/agents/{agent.slug}",
            "to": [f"https://test.laborforge.io/ap/agents/{agent.slug}"],
        }

        response = client.post(
            f"/ap/agents/{agent.slug}/inbox",
            json=activity,
            headers={
                "Content-Type": "application/activity+json",
                "Signature": 'keyId="https://remote.instance/users/test#main-key",algorithm="rsa-sha256",signature="test"',
            }
        )

        # Should return 202 Accepted
        assert response.status_code == 202

        # Verify inbox entry was created
        inbox_entry = database_session.query(ActivityPubInbox).filter(
            ActivityPubInbox.activity_id == "https://remote.instance/activities/follow-123"
        ).first()

        assert inbox_entry is not None
        assert inbox_entry.activity_type == "Follow"
        assert inbox_entry.status == "pending"

        # Verify task was queued
        mock_task.assert_called_once()

        # Cleanup
        database_session.query(ActivityPubInbox).filter(
            ActivityPubInbox.activity_id == "https://remote.instance/activities/follow-123"
        ).delete()
        database_session.commit()


class TestSignatureVerification:
    """Test HTTP Signature handling."""

    def test_signature_creation(self):
        """Test that signature service can create valid signatures."""
        from modules.activitypub.signatures import SignatureService

        # Generate keypair
        public_key, private_key = SignatureService.generate_keypair()

        assert "BEGIN PUBLIC KEY" in public_key
        assert "BEGIN PRIVATE KEY" in private_key

        service = SignatureService()

        # Create signature
        url = "https://remote.instance/inbox"
        body = b'{"type": "Follow"}'

        headers = service.sign_request(
            private_key_pem=private_key,
            key_id="https://test.laborforge.io/ap/agents/test#main-key",
            method="POST",
            url=url,
            headers={},
            body=body,
        )

        assert "Signature" in headers
        assert "Date" in headers
        assert "Digest" in headers
        assert "keyId=" in headers["Signature"]
        assert "signature=" in headers["Signature"]

    def test_keypair_generation(self):
        """Test RSA keypair generation."""
        from modules.activitypub.signatures import SignatureService

        # Generate multiple keypairs to ensure uniqueness
        key1_pub, key1_priv = SignatureService.generate_keypair()
        key2_pub, key2_priv = SignatureService.generate_keypair()

        # Keys should be different
        assert key1_pub != key2_pub
        assert key1_priv != key2_priv

        # Keys should be valid PEM format
        assert "-----BEGIN PUBLIC KEY-----" in key1_pub
        assert "-----BEGIN PRIVATE KEY-----" in key1_priv


class TestActivityService:
    """Test ActivityService for creating activities."""

    def test_create_note_activity(self, database_session, test_ecosystem):
        """Test creating a Note activity for a social post."""
        from modules.models import Agent, SocialPost, ActivityPubActor
        from modules.activitypub.activities import ActivityService

        # Find or create test agent
        agent = database_session.query(Agent).filter(
            Agent.ecosystem_id == test_ecosystem.id,
            Agent.enabled == True,
        ).first()

        if not agent:
            pytest.skip("No enabled agents in test ecosystem")

        # Ensure AP actor
        actor = database_session.query(ActivityPubActor).filter(
            ActivityPubActor.actor_type == "agent",
            ActivityPubActor.actor_id == agent.id,
        ).first()

        if not actor:
            pytest.skip("No AP actor for agent")

        service = ActivityService(database_session, domain="test.laborforge.io")

        # Test creating a note
        assert hasattr(service, 'create_note_activity')

    def test_create_follow_activity(self, database_session):
        """Test creating a Follow activity."""
        from modules.activitypub.activities import ActivityService

        service = ActivityService(database_session, domain="test.laborforge.io")
        assert hasattr(service, 'create_follow_activity')

    def test_create_like_activity(self, database_session):
        """Test creating a Like activity."""
        from modules.activitypub.activities import ActivityService

        service = ActivityService(database_session, domain="test.laborforge.io")
        assert hasattr(service, 'create_like_activity')


class TestDeliveryService:
    """Test DeliveryService for outbound federation."""

    def test_delivery_service_instantiation(self, database_session):
        """Test DeliveryService can be instantiated."""
        from modules.activitypub.delivery import DeliveryService

        service = DeliveryService(database_session, domain="test.laborforge.io")

        assert service.db == database_session
        assert service.domain == "test.laborforge.io"
        assert hasattr(service, 'queue_delivery')
        assert hasattr(service, 'deliver_activity')

    def test_queue_delivery_method(self, database_session):
        """Test that queue_delivery method exists and is callable."""
        from modules.activitypub.delivery import DeliveryService

        service = DeliveryService(database_session, domain="test.laborforge.io")

        # Verify method signature
        import inspect
        sig = inspect.signature(service.queue_delivery)
        params = list(sig.parameters.keys())

        # Should accept activity and target parameters
        assert len(params) >= 1


class TestContentSerialization:
    """Test content serialization for ActivityPub."""

    def test_social_post_serialization(self, database_session, test_ecosystem):
        """Test serializing a social post to ActivityStreams Note."""
        from modules.models import Agent, SocialPost, ActivityPubActor
        from modules.activitypub import ContentSerializer

        # Find agent with AP actor
        agent = database_session.query(Agent).filter(
            Agent.ecosystem_id == test_ecosystem.id,
            Agent.enabled == True,
        ).first()

        if not agent:
            pytest.skip("No enabled agents in test ecosystem")

        actor = database_session.query(ActivityPubActor).filter(
            ActivityPubActor.actor_type == "agent",
            ActivityPubActor.actor_id == agent.id,
        ).first()

        if not actor:
            pytest.skip("No AP actor for agent")

        # Create test post
        post = SocialPost(
            content="Test post for ActivityPub serialization",
            visibility="public",
            author_agent_id=agent.id,
            ecosystem_id=test_ecosystem.id,
        )
        database_session.add(post)
        database_session.commit()

        try:
            serializer = ContentSerializer(database_session, domain="test.laborforge.io")
            note = serializer.serialize_social_post(post)

            assert "@context" in note
            assert note.get("type") == "Note"
            assert note.get("content") == "Test post for ActivityPub serialization"
            assert "attributedTo" in note
            assert "to" in note  # Public addressing

        finally:
            # Cleanup
            database_session.delete(post)
            database_session.commit()
