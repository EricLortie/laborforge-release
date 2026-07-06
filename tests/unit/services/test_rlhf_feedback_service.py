"""
Unit tests for RLHFFeedbackService.

Tests cover:
- Feedback validation (reaction types, message roles)
- Add/remove feedback operations
- Feedback metadata building
- Issue category handling
- User feedback retrieval
- Analytics aggregation
- Training data export
"""

import pytest
from unittest.mock import Mock, MagicMock, patch, AsyncMock
from datetime import datetime, timezone, timedelta

from modules.services.rlhf_feedback_service import (
    RLHFFeedbackService,
    FeedbackResult,
    FeedbackAnalytics,
    TrainingExample,
    FeedbackType,
    RLHF_REACTION_TYPES,
    RLHF_ISSUE_CATEGORIES,
    ISSUE_SEVERITY,
    FEEDBACK_VERSION,
    get_rlhf_types,
)


class TestRLHFConstants:
    """Test suite for RLHF constants and enums."""

    def test_rlhf_reaction_types_contains_expected_types(self):
        """Test that all expected reaction types are defined."""
        assert "helpful" in RLHF_REACTION_TYPES
        assert "not_helpful" in RLHF_REACTION_TYPES
        assert "accurate" in RLHF_REACTION_TYPES
        assert "inaccurate" in RLHF_REACTION_TYPES
        assert len(RLHF_REACTION_TYPES) == 4

    def test_rlhf_issue_categories_contains_expected_categories(self):
        """Test that all expected issue categories are defined."""
        expected = {
            "hallucination",
            "off_topic",
            "harmful",
            "verbose",
            "incomplete",
            "wrong_format",
            "outdated",
            "confused_context",
        }
        assert RLHF_ISSUE_CATEGORIES == expected

    def test_issue_severity_mapping_complete(self):
        """Test that all issue categories have severity mapping."""
        for category in RLHF_ISSUE_CATEGORIES:
            assert category in ISSUE_SEVERITY
            assert ISSUE_SEVERITY[category] in {"low", "medium", "high", "critical"}

    def test_feedback_type_enum_matches_reaction_types(self):
        """Test that FeedbackType enum values match RLHF_REACTION_TYPES."""
        assert FeedbackType.HELPFUL.value == "helpful"
        assert FeedbackType.NOT_HELPFUL.value == "not_helpful"
        assert FeedbackType.ACCURATE.value == "accurate"
        assert FeedbackType.INACCURATE.value == "inaccurate"


class TestGetRLHFTypes:
    """Test suite for get_rlhf_types helper function."""

    def test_returns_reaction_types(self):
        """Test that get_rlhf_types returns all reaction types."""
        result = get_rlhf_types()
        assert "reaction_types" in result
        assert len(result["reaction_types"]) == 4

        slugs = {r["slug"] for r in result["reaction_types"]}
        assert slugs == {"helpful", "not_helpful", "accurate", "inaccurate"}

    def test_returns_issue_categories(self):
        """Test that get_rlhf_types returns all issue categories."""
        result = get_rlhf_types()
        assert "issue_categories" in result
        assert len(result["issue_categories"]) == 8

        slugs = {c["slug"] for c in result["issue_categories"]}
        assert slugs == RLHF_ISSUE_CATEGORIES

    def test_reaction_types_have_required_fields(self):
        """Test that reaction types have all required fields."""
        result = get_rlhf_types()
        for reaction_type in result["reaction_types"]:
            assert "slug" in reaction_type
            assert "label" in reaction_type
            assert "icon" in reaction_type
            assert "is_positive" in reaction_type
            assert "category" in reaction_type

    def test_issue_categories_have_severity(self):
        """Test that issue categories have severity fields."""
        result = get_rlhf_types()
        for category in result["issue_categories"]:
            assert "slug" in category
            assert "label" in category
            assert "severity" in category


class TestRLHFFeedbackServiceValidation:
    """Test suite for RLHF feedback validation."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.commit = Mock()
        db.rollback = Mock()
        db.query = Mock()
        return db

    @pytest.fixture
    def service(self, mock_db):
        """Create an RLHFFeedbackService instance."""
        return RLHFFeedbackService(mock_db, ecosystem_id=1)

    @pytest.fixture
    def mock_assistant_message(self):
        """Create a mock assistant message."""
        message = Mock()
        message.id = 123
        message.role = "assistant"
        message.content = "Hello, I can help you with that."
        message.conversation_id = 1
        message.model_used = "gpt-4"
        message.provider_used = "openai"
        message.created_at = datetime.now(timezone.utc)
        return message

    @pytest.fixture
    def mock_user_message(self):
        """Create a mock user message."""
        message = Mock()
        message.id = 122
        message.role = "user"
        message.content = "Can you help me?"
        message.conversation_id = 1
        message.created_at = datetime.now(timezone.utc)
        return message

    def test_validate_message_returns_message_for_assistant(
        self, service, mock_db, mock_assistant_message
    ):
        """Test that validation passes for assistant messages."""
        mock_db.query().filter().first.return_value = mock_assistant_message

        result = service._validate_message(mock_assistant_message.id)

        assert result is not None
        assert result.role == "assistant"

    def test_validate_message_returns_none_for_user_message(
        self, service, mock_db, mock_user_message
    ):
        """Test that validation fails for user messages."""
        mock_db.query().filter().first.return_value = mock_user_message

        result = service._validate_message(mock_user_message.id)

        assert result is None

    def test_validate_message_returns_none_for_nonexistent(self, service, mock_db):
        """Test that validation fails for nonexistent messages."""
        mock_db.query().filter().first.return_value = None

        result = service._validate_message(999)

        assert result is None


class TestBuildFeedbackMetadata:
    """Test suite for feedback metadata building."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.query().filter().scalar.return_value = 5  # Conversation turn
        return db

    @pytest.fixture
    def service(self, mock_db):
        """Create an RLHFFeedbackService instance."""
        return RLHFFeedbackService(mock_db, ecosystem_id=1)

    @pytest.fixture
    def mock_message(self):
        """Create a mock message for metadata building."""
        message = Mock()
        message.id = 123
        message.conversation_id = 1
        message.model_used = "gpt-4o"
        message.provider_used = "openai"
        message.created_at = datetime.now(timezone.utc)
        return message

    def test_build_metadata_includes_version(self, service, mock_message):
        """Test that metadata includes feedback version."""
        metadata = service._build_feedback_metadata(mock_message)

        assert "feedback_version" in metadata
        assert metadata["feedback_version"] == FEEDBACK_VERSION

    def test_build_metadata_includes_model_info(self, service, mock_message):
        """Test that metadata includes model information."""
        metadata = service._build_feedback_metadata(mock_message)

        assert metadata["model_used"] == "gpt-4o"
        assert metadata["provider_used"] == "openai"

    def test_build_metadata_includes_conversation_turn(self, service, mock_message):
        """Test that metadata includes conversation turn."""
        metadata = service._build_feedback_metadata(mock_message)

        assert "conversation_turn" in metadata
        assert metadata["conversation_turn"] == 5

    def test_build_metadata_with_issue_categories(self, service, mock_message):
        """Test that metadata includes valid issue categories."""
        categories = ["hallucination", "verbose"]
        metadata = service._build_feedback_metadata(
            mock_message, issue_categories=categories
        )

        assert "issue_categories" in metadata
        assert metadata["issue_categories"] == categories
        assert "issue_severities" in metadata
        assert metadata["issue_severities"]["hallucination"] == "high"
        assert metadata["issue_severities"]["verbose"] == "low"

    def test_build_metadata_filters_invalid_categories(self, service, mock_message):
        """Test that invalid issue categories are filtered out."""
        categories = ["hallucination", "invalid_category", "verbose"]
        metadata = service._build_feedback_metadata(
            mock_message, issue_categories=categories
        )

        assert "issue_categories" in metadata
        assert metadata["issue_categories"] == ["hallucination", "verbose"]
        assert "invalid_category" not in metadata["issue_categories"]

    def test_build_metadata_with_feedback_text(self, service, mock_message):
        """Test that metadata includes feedback text."""
        feedback_text = "The response was helpful but too verbose."
        metadata = service._build_feedback_metadata(
            mock_message, feedback_text=feedback_text
        )

        assert metadata["feedback_text"] == feedback_text

    def test_build_metadata_truncates_long_feedback_text(self, service, mock_message):
        """Test that long feedback text is truncated."""
        long_text = "x" * 3000
        metadata = service._build_feedback_metadata(
            mock_message, feedback_text=long_text
        )

        assert len(metadata["feedback_text"]) == 2000


class TestAddFeedback:
    """Test suite for add_feedback operation."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.commit = Mock()
        db.rollback = Mock()
        db.query = Mock()
        return db

    @pytest.fixture
    def mock_reaction_service(self):
        """Create a mock ReactionService."""
        service = Mock()
        service.add_reaction = AsyncMock()
        return service

    @pytest.fixture
    def service(self, mock_db, mock_reaction_service):
        """Create an RLHFFeedbackService instance with mocked reaction service."""
        svc = RLHFFeedbackService(mock_db, ecosystem_id=1)
        svc.reaction_service = mock_reaction_service
        return svc

    @pytest.fixture
    def mock_assistant_message(self):
        """Create a mock assistant message."""
        message = Mock()
        message.id = 123
        message.role = "assistant"
        message.content = "Hello!"
        message.conversation_id = 1
        message.model_used = "gpt-4"
        message.provider_used = "openai"
        message.created_at = datetime.now(timezone.utc)
        return message

    @pytest.mark.asyncio
    async def test_add_feedback_invalid_reaction_type(self, service):
        """Test that invalid reaction types are rejected."""
        result = await service.add_feedback(
            message_id=123,
            reaction_type="invalid_type",
            reactor_user_id=1,
        )

        assert result.success is False
        assert "Invalid reaction_type" in result.error

    @pytest.mark.asyncio
    async def test_add_feedback_requires_reactor(self, service):
        """Test that either user or agent reactor is required."""
        result = await service.add_feedback(
            message_id=123,
            reaction_type="helpful",
        )

        assert result.success is False
        assert "reactor_user_id or reactor_agent_id required" in result.error

    @pytest.mark.asyncio
    async def test_add_feedback_rejects_both_reactors(self, service):
        """Test that only one reactor type is allowed."""
        result = await service.add_feedback(
            message_id=123,
            reaction_type="helpful",
            reactor_user_id=1,
            reactor_agent_id=2,
        )

        assert result.success is False
        assert "Only one of" in result.error

    @pytest.mark.asyncio
    async def test_add_feedback_validates_message(
        self, service, mock_db, mock_assistant_message, mock_reaction_service
    ):
        """Test that message validation is performed."""
        # Setup: message not found
        mock_db.query().filter().first.return_value = None

        result = await service.add_feedback(
            message_id=999,
            reaction_type="helpful",
            reactor_user_id=1,
        )

        assert result.success is False
        assert "not found" in result.error

    @pytest.mark.asyncio
    async def test_add_feedback_success(
        self, service, mock_db, mock_assistant_message, mock_reaction_service
    ):
        """Test successful feedback addition."""
        # Setup: valid message
        mock_db.query().filter().first.side_effect = [
            mock_assistant_message,  # First call: _validate_message
            Mock(id=1, feedback_metadata=None),  # Second call: reaction lookup
        ]
        mock_db.query().filter().scalar.return_value = 3  # Conversation turn

        mock_reaction_service.add_reaction.return_value = Mock(
            success=True,
            reaction_id=100,
            is_new=True,
            is_update=False,
            reaction_counts={"helpful": 1},
        )

        result = await service.add_feedback(
            message_id=123,
            reaction_type="helpful",
            reactor_user_id=1,
        )

        assert result.success is True
        assert result.reaction_id == 100
        assert result.reaction_type == "helpful"
        assert result.is_new is True


class TestRemoveFeedback:
    """Test suite for remove_feedback operation."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return Mock()

    @pytest.fixture
    def mock_reaction_service(self):
        """Create a mock ReactionService."""
        service = Mock()
        service.remove_reaction = AsyncMock()
        return service

    @pytest.fixture
    def service(self, mock_db, mock_reaction_service):
        """Create an RLHFFeedbackService instance."""
        svc = RLHFFeedbackService(mock_db, ecosystem_id=1)
        svc.reaction_service = mock_reaction_service
        return svc

    @pytest.mark.asyncio
    async def test_remove_feedback_success(self, service, mock_reaction_service):
        """Test successful feedback removal."""
        mock_reaction_service.remove_reaction.return_value = Mock(
            success=True,
            reaction_counts={"helpful": 0},
            error=None,
        )

        result = await service.remove_feedback(
            message_id=123,
            reactor_user_id=1,
        )

        assert result.success is True
        assert result.message_id == 123

    @pytest.mark.asyncio
    async def test_remove_feedback_failure(self, service, mock_reaction_service):
        """Test feedback removal failure."""
        mock_reaction_service.remove_reaction.return_value = Mock(
            success=False,
            reaction_counts=None,
            error="Reaction not found",
        )

        result = await service.remove_feedback(
            message_id=123,
            reactor_user_id=1,
        )

        assert result.success is False
        assert result.error == "Reaction not found"


class TestGetMessageFeedback:
    """Test suite for get_message_feedback operation."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return Mock()

    @pytest.fixture
    def mock_reaction_service(self):
        """Create a mock ReactionService."""
        service = Mock()
        return service

    @pytest.fixture
    def service(self, mock_db, mock_reaction_service):
        """Create an RLHFFeedbackService instance."""
        svc = RLHFFeedbackService(mock_db, ecosystem_id=1)
        svc.reaction_service = mock_reaction_service
        return svc

    def test_get_message_feedback_filters_rlhf_types(
        self, service, mock_reaction_service
    ):
        """Test that only RLHF reaction types are returned."""
        # Create mock reactions including non-RLHF types
        reactions = [
            Mock(
                id=1,
                reaction_type="helpful",
                reactor_type="user",
                reactor_id=1,
                feedback_metadata=None,
                created_at=datetime.now(timezone.utc),
            ),
            Mock(
                id=2,
                reaction_type="like",  # Non-RLHF type
                reactor_type="user",
                reactor_id=2,
                feedback_metadata=None,
                created_at=datetime.now(timezone.utc),
            ),
            Mock(
                id=3,
                reaction_type="not_helpful",
                reactor_type="user",
                reactor_id=3,
                feedback_metadata={"issue_categories": ["verbose"]},
                created_at=datetime.now(timezone.utc),
            ),
        ]
        mock_reaction_service.get_reactions.return_value = reactions

        result = service.get_message_feedback(123)

        assert len(result) == 2  # Only RLHF types
        assert all(r["reaction_type"] in RLHF_REACTION_TYPES for r in result)

    def test_get_message_feedback_includes_is_positive(
        self, service, mock_reaction_service
    ):
        """Test that is_positive field is computed correctly."""
        reactions = [
            Mock(
                id=1,
                reaction_type="helpful",
                reactor_type="user",
                reactor_id=1,
                feedback_metadata=None,
                created_at=datetime.now(timezone.utc),
            ),
            Mock(
                id=2,
                reaction_type="not_helpful",
                reactor_type="user",
                reactor_id=2,
                feedback_metadata=None,
                created_at=datetime.now(timezone.utc),
            ),
        ]
        mock_reaction_service.get_reactions.return_value = reactions

        result = service.get_message_feedback(123)

        helpful_feedback = next(r for r in result if r["reaction_type"] == "helpful")
        not_helpful_feedback = next(
            r for r in result if r["reaction_type"] == "not_helpful"
        )

        assert helpful_feedback["is_positive"] is True
        assert not_helpful_feedback["is_positive"] is False


class TestGetUserFeedback:
    """Test suite for get_user_feedback operation."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return Mock()

    @pytest.fixture
    def mock_reaction_service(self):
        """Create a mock ReactionService."""
        return Mock()

    @pytest.fixture
    def service(self, mock_db, mock_reaction_service):
        """Create an RLHFFeedbackService instance."""
        svc = RLHFFeedbackService(mock_db, ecosystem_id=1)
        svc.reaction_service = mock_reaction_service
        return svc

    def test_get_user_feedback_returns_none_when_no_feedback(
        self, service, mock_reaction_service
    ):
        """Test that None is returned when user has no feedback."""
        mock_reaction_service.get_reactor_reaction.return_value = None

        result = service.get_user_feedback(message_id=123, user_id=1)

        assert result is None

    def test_get_user_feedback_returns_none_for_non_rlhf_type(
        self, service, mock_reaction_service
    ):
        """Test that None is returned for non-RLHF reaction types."""
        mock_reaction_service.get_reactor_reaction.return_value = "like"

        result = service.get_user_feedback(message_id=123, user_id=1)

        assert result is None

    def test_get_user_feedback_returns_details(
        self, service, mock_db, mock_reaction_service
    ):
        """Test that feedback details are returned correctly."""
        mock_reaction_service.get_reactor_reaction.return_value = "helpful"

        mock_reaction = Mock(
            reaction_type="helpful",
            feedback_metadata={"feedback_text": "Great response!"},
            created_at=datetime.now(timezone.utc),
        )
        mock_db.query().filter().first.return_value = mock_reaction

        result = service.get_user_feedback(message_id=123, user_id=1)

        assert result is not None
        assert result["reaction_type"] == "helpful"
        assert result["is_positive"] is True
        assert result["feedback_metadata"]["feedback_text"] == "Great response!"


class TestFeedbackAnalytics:
    """Test suite for get_feedback_analytics operation."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session with proper query chain."""
        db = Mock()
        # Create a proper query chain
        mock_query = Mock()
        mock_filter = Mock()
        mock_query.filter.return_value = mock_filter
        mock_filter.filter.return_value = mock_filter  # Allow chaining multiple filters
        mock_filter.all.return_value = []
        db.query.return_value = mock_query
        return db

    @pytest.fixture
    def service(self, mock_db):
        """Create an RLHFFeedbackService instance."""
        return RLHFFeedbackService(mock_db, ecosystem_id=1)

    def test_analytics_empty_when_no_feedback(self, service, mock_db):
        """Test that empty analytics are returned when no feedback exists."""
        # Query chain already returns empty list by default

        analytics = service.get_feedback_analytics()

        assert analytics.total_feedback == 0
        assert analytics.positive_count == 0
        assert analytics.negative_count == 0
        assert analytics.positive_rate == 0.0

    def test_analytics_counts_positive_negative(self, service, mock_db):
        """Test that positive and negative feedback are counted correctly."""
        reactions = [
            Mock(reaction_type="helpful", feedback_metadata=None, created_at=None),
            Mock(reaction_type="accurate", feedback_metadata=None, created_at=None),
            Mock(reaction_type="not_helpful", feedback_metadata=None, created_at=None),
        ]
        # Update the mock to return reactions
        mock_db.query.return_value.filter.return_value.filter.return_value.all.return_value = reactions

        analytics = service.get_feedback_analytics()

        assert analytics.total_feedback == 3
        assert analytics.positive_count == 2
        assert analytics.negative_count == 1
        assert analytics.positive_rate == pytest.approx(0.6667, rel=0.01)

    def test_analytics_aggregates_issue_categories(self, service, mock_db):
        """Test that issue categories are aggregated."""
        reactions = [
            Mock(
                reaction_type="not_helpful",
                feedback_metadata={"issue_categories": ["verbose", "hallucination"]},
                created_at=None,
            ),
            Mock(
                reaction_type="not_helpful",
                feedback_metadata={"issue_categories": ["verbose"]},
                created_at=None,
            ),
        ]
        # Update the mock to return reactions
        mock_db.query.return_value.filter.return_value.filter.return_value.all.return_value = reactions

        analytics = service.get_feedback_analytics()

        assert analytics.issue_distribution["verbose"] == 2
        assert analytics.issue_distribution["hallucination"] == 1


class TestFeedbackDataclasses:
    """Test suite for feedback dataclasses."""

    def test_feedback_result_defaults(self):
        """Test FeedbackResult default values."""
        result = FeedbackResult(success=True)

        assert result.success is True
        assert result.reaction_id is None
        assert result.message_id is None
        assert result.is_new is False
        assert result.is_update is False

    def test_feedback_result_with_values(self):
        """Test FeedbackResult with all values."""
        result = FeedbackResult(
            success=True,
            reaction_id=100,
            message_id=123,
            reaction_type="helpful",
            is_new=True,
            feedback_metadata={"feedback_version": "1.0"},
        )

        assert result.success is True
        assert result.reaction_id == 100
        assert result.message_id == 123
        assert result.reaction_type == "helpful"
        assert result.is_new is True

    def test_training_example_defaults(self):
        """Test TrainingExample default values."""
        example = TrainingExample(
            message_id=123,
            conversation_id=1,
            ecosystem_id=1,
            prompt="Hello",
            response="Hi there!",
            feedback_type="helpful",
            is_positive=True,
        )

        assert example.issue_categories == []
        assert example.feedback_text is None
        assert example.reactor_type == "user"

    def test_feedback_analytics_defaults(self):
        """Test FeedbackAnalytics default values."""
        analytics = FeedbackAnalytics()

        assert analytics.total_feedback == 0
        assert analytics.positive_count == 0
        assert analytics.negative_count == 0
        assert analytics.positive_rate == 0.0
        assert analytics.issue_distribution == {}
        assert analytics.model_performance == {}
        assert analytics.feedback_by_date == {}
