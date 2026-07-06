"""
Unit tests for ActivityPub InboxProcessor.

Tests the basic structure and model fields for ActivityPub federation.
"""

import pytest
from unittest.mock import MagicMock


class TestInboxProcessorImport:
    """Test that InboxProcessor can be imported and instantiated."""

    def test_import_inbox_processor(self):
        """Test that InboxProcessor can be imported."""
        from modules.activitypub.inbox_processor import InboxProcessor
        assert InboxProcessor is not None

    def test_instantiate_inbox_processor(self):
        """Test that InboxProcessor can be instantiated with mock db."""
        from modules.activitypub.inbox_processor import InboxProcessor

        mock_db = MagicMock()
        processor = InboxProcessor(mock_db, domain="test.laborforge.io")

        assert processor.db == mock_db
        assert processor.domain == "test.laborforge.io"

    def test_processor_has_required_handlers(self):
        """Test that InboxProcessor has all required handler methods."""
        from modules.activitypub.inbox_processor import InboxProcessor

        mock_db = MagicMock()
        processor = InboxProcessor(mock_db, domain="test.laborforge.io")

        # Check for existence of handler methods
        assert hasattr(processor, 'process_activity')
        assert hasattr(processor, 'handle_follow')
        assert hasattr(processor, 'handle_like')
        assert hasattr(processor, 'handle_announce')
        assert hasattr(processor, 'handle_create')
        assert hasattr(processor, 'handle_update')
        assert hasattr(processor, 'handle_delete')
        assert hasattr(processor, 'handle_undo')
        assert hasattr(processor, 'handle_accept')
        assert hasattr(processor, 'handle_reject')


class TestActivityConstants:
    """Test ActivityPub constants."""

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

    def test_visibility_levels_defined(self):
        """Test that visibility levels are defined."""
        from modules.activitypub.constants import Visibility

        assert hasattr(Visibility, 'PUBLIC')
        assert hasattr(Visibility, 'UNLISTED')
        assert hasattr(Visibility, 'FOLLOWERS')
        assert hasattr(Visibility, 'DIRECT')

    def test_activity_context_defined(self):
        """Test that ActivityPub context is defined."""
        from modules.activitypub.constants import ACTIVITY_CONTEXT

        assert ACTIVITY_CONTEXT is not None
        assert "https://www.w3.org/ns/activitystreams" in str(ACTIVITY_CONTEXT)


class TestActivityPubModels:
    """Test ActivityPub model fields."""

    def test_reaction_has_remote_actor_uri(self):
        """Test that Reaction model has remote_actor_uri field."""
        from modules.models import Reaction
        from sqlalchemy import inspect

        mapper = inspect(Reaction)
        columns = [c.key for c in mapper.columns]
        assert 'remote_actor_uri' in columns

    def test_comment_has_remote_fields(self):
        """Test that Comment model has remote actor fields."""
        from modules.models import Comment
        from sqlalchemy import inspect

        mapper = inspect(Comment)
        columns = [c.key for c in mapper.columns]
        assert 'remote_actor_uri' in columns
        assert 'remote_actor_name' in columns
        assert 'ap_id' in columns

    def test_social_post_has_share_count(self):
        """Test that SocialPost model has share_count field."""
        from modules.models import SocialPost
        from sqlalchemy import inspect

        mapper = inspect(SocialPost)
        columns = [c.key for c in mapper.columns]
        assert 'share_count' in columns

    def test_activitypub_actor_model_exists(self):
        """Test that ActivityPubActor model exists."""
        from modules.models import ActivityPubActor
        from sqlalchemy import inspect

        mapper = inspect(ActivityPubActor)
        columns = [c.key for c in mapper.columns]
        assert 'ap_id' in columns
        assert 'actor_id' in columns  # References the entity (agent, user, ecosystem)
        assert 'private_key_pem' in columns

    def test_activitypub_inbox_model_exists(self):
        """Test that ActivityPubInbox model exists."""
        from modules.models import ActivityPubInbox
        from sqlalchemy import inspect

        mapper = inspect(ActivityPubInbox)
        columns = [c.key for c in mapper.columns]
        assert 'activity_type' in columns
        assert 'activity_json' in columns
        assert 'status' in columns

    def test_activitypub_outbox_model_exists(self):
        """Test that ActivityPubOutbox model exists."""
        from modules.models import ActivityPubOutbox
        from sqlalchemy import inspect

        mapper = inspect(ActivityPubOutbox)
        columns = [c.key for c in mapper.columns]
        assert 'activity_type' in columns
        assert 'activity_json' in columns

    def test_activitypub_follower_model_exists(self):
        """Test that ActivityPubFollower model exists."""
        from modules.models import ActivityPubFollower
        from sqlalchemy import inspect

        mapper = inspect(ActivityPubFollower)
        columns = [c.key for c in mapper.columns]
        assert 'follower_uri' in columns
        assert 'status' in columns

    def test_activitypub_following_has_notify_new_posts(self):
        """Remote follows should support notification preferences too."""
        from modules.models import ActivityPubFollowing
        from sqlalchemy import inspect

        mapper = inspect(ActivityPubFollowing)
        columns = [c.key for c in mapper.columns]
        assert 'notify_new_posts' in columns

    def test_activitypub_remote_post_model_exists(self):
        """Federated remote posts should have a dedicated cache model."""
        from modules.models import ActivityPubRemotePost
        from sqlalchemy import inspect

        mapper = inspect(ActivityPubRemotePost)
        columns = [c.key for c in mapper.columns]
        assert 'ap_id' in columns
        assert 'remote_actor_uri' in columns
        assert 'visibility' in columns
        assert 'received_for_actor_ids' in columns
        assert 'trust_state' in columns

    def test_activitypub_actor_subscription_model_exists(self):
        """Scoped actor subscriptions should have a dedicated model."""
        from modules.models import ActivityPubActorSubscription
        from sqlalchemy import inspect

        mapper = inspect(ActivityPubActorSubscription)
        columns = [c.key for c in mapper.columns]
        assert 'subscriber_actor_id' in columns
        assert 'subscription_key' in columns
        assert 'target_kind' in columns
        assert 'delivery_channels' in columns
        assert 'subscription_metadata' in columns


class TestActivityService:
    """Test ActivityService import and structure."""

    def test_import_activity_service(self):
        """Test that ActivityService can be imported."""
        from modules.activitypub.activities import ActivityService
        assert ActivityService is not None

    def test_activity_service_has_create_methods(self):
        """Test that ActivityService has creation methods."""
        from modules.activitypub.activities import ActivityService

        mock_db = MagicMock()
        service = ActivityService(mock_db, domain="test.laborforge.io")

        assert hasattr(service, 'create_note_activity')
        assert hasattr(service, 'create_like_activity')
        assert hasattr(service, 'create_follow_activity')
        assert hasattr(service, 'create_accept_activity')
        assert hasattr(service, 'create_undo_activity')
        assert hasattr(service, 'create_announce_activity')


class TestDeliveryService:
    """Test DeliveryService import and structure."""

    def test_import_delivery_service(self):
        """Test that DeliveryService can be imported."""
        from modules.activitypub.delivery import DeliveryService
        assert DeliveryService is not None

    def test_delivery_service_has_delivery_methods(self):
        """Test that DeliveryService has delivery methods."""
        from modules.activitypub.delivery import DeliveryService

        mock_db = MagicMock()
        service = DeliveryService(mock_db, domain="test.laborforge.io")

        assert hasattr(service, 'queue_delivery')
        assert hasattr(service, 'deliver_activity')
