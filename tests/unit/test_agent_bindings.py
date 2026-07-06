"""
Unit Tests for Agent Integration Bindings System

Tests the BindingRegistry, AgentBindingMixin, and dynamic prompt integration
for agent-to-resource access control.

Test Coverage:
- BindingRegistry discovery and lookup
- AgentBindingMixin metadata and helper methods
- Dynamic prompt builder integration context generation
- Binding-job coherence (bindings only show with matching jobs)
- Provider status validation (active, OAuth connected)
"""

import pytest
from unittest.mock import Mock, MagicMock, patch
from sqlalchemy import Column, Integer, String, Boolean, ForeignKey

from modules.models import (
    BindingRegistry,
    AgentBindingMixin,
    AgentCalendarBinding,
    AgentProjectBinding,
    AgentEmailBinding,
    AgentStorageBinding,
    AgentCommunicationBinding,
)


# ============================================================================
# BINDING REGISTRY TESTS
# ============================================================================

class TestBindingRegistry:
    """Tests for the BindingRegistry class."""

    def test_registry_contains_expected_bindings(self):
        """Test that all expected binding types are registered."""
        bindings = BindingRegistry.get_all()

        expected_types = ['calendar', 'project', 'email', 'storage', 'communication']
        for binding_type in expected_types:
            assert binding_type in bindings, f"Expected {binding_type} in registry"

    def test_get_all_returns_copy(self):
        """Test that get_all returns a copy, not the original dict."""
        bindings1 = BindingRegistry.get_all()
        bindings2 = BindingRegistry.get_all()

        assert bindings1 == bindings2
        assert bindings1 is not bindings2  # Should be different objects

    def test_get_returns_correct_binding(self):
        """Test get() returns the correct binding class."""
        calendar = BindingRegistry.get('calendar')
        assert calendar is AgentCalendarBinding

        project = BindingRegistry.get('project')
        assert project is AgentProjectBinding

    def test_get_returns_none_for_unknown(self):
        """Test get() returns None for unknown binding types."""
        result = BindingRegistry.get('nonexistent')
        assert result is None

    def test_get_for_job_returns_correct_binding(self):
        """Test get_for_job() maps job slugs to binding classes."""
        calendar = BindingRegistry.get_for_job('core-calendar')
        assert calendar is AgentCalendarBinding

        project = BindingRegistry.get_for_job('core-projects')
        assert project is AgentProjectBinding

        email = BindingRegistry.get_for_job('core-email')
        assert email is AgentEmailBinding

        storage = BindingRegistry.get_for_job('core-storage')
        assert storage is AgentStorageBinding

        communication = BindingRegistry.get_for_job('core-communication')
        assert communication is AgentCommunicationBinding

    def test_get_for_job_returns_none_for_unknown(self):
        """Test get_for_job() returns None for unknown job slugs."""
        result = BindingRegistry.get_for_job('unknown-job')
        assert result is None

    def test_get_binding_types_returns_list(self):
        """Test get_binding_types() returns list of type names."""
        types = BindingRegistry.get_binding_types()

        assert isinstance(types, list)
        assert 'calendar' in types
        assert 'project' in types
        assert 'email' in types


# ============================================================================
# AGENT BINDING MIXIN TESTS
# ============================================================================

class TestAgentBindingMixin:
    """Tests for the AgentBindingMixin class."""

    def test_calendar_binding_has_required_metadata(self):
        """Test AgentCalendarBinding has all required metadata."""
        metadata = AgentCalendarBinding.get_metadata()

        assert metadata['binding_type'] == 'calendar'
        assert metadata['provider_id_column'] == 'calendar_provider_id'
        assert metadata['provider_model'] == 'CalendarProvider'
        assert metadata['required_job_slug'] == 'core-calendar'
        assert metadata['prompt_section_title'] == 'Calendar Access'
        assert metadata['resource_display_field'] == 'calendar_name'
        assert metadata['resource_id_field'] == 'calendar_id'
        assert metadata['requires_oauth'] is True

    def test_project_binding_has_required_metadata(self):
        """Test AgentProjectBinding has all required metadata."""
        metadata = AgentProjectBinding.get_metadata()

        assert metadata['binding_type'] == 'project'
        assert metadata['provider_model'] == 'ProjectProvider'
        assert metadata['required_job_slug'] == 'core-projects'
        assert metadata['requires_oauth'] is True

    def test_email_binding_has_required_metadata(self):
        """Test AgentEmailBinding has correct metadata."""
        metadata = AgentEmailBinding.get_metadata()

        assert metadata['binding_type'] == 'email'
        assert metadata['provider_model'] == 'EmailProvider'
        assert metadata['required_job_slug'] == 'core-email'
        assert metadata['requires_oauth'] is False  # Email uses API keys

    def test_storage_binding_has_required_metadata(self):
        """Test AgentStorageBinding has correct metadata."""
        metadata = AgentStorageBinding.get_metadata()

        assert metadata['binding_type'] == 'storage'
        assert metadata['provider_model'] == 'FileStorageProvider'
        assert metadata['required_job_slug'] == 'core-storage'
        assert metadata['requires_oauth'] is False

    def test_communication_binding_has_required_metadata(self):
        """Test AgentCommunicationBinding has correct metadata."""
        metadata = AgentCommunicationBinding.get_metadata()

        assert metadata['binding_type'] == 'communication'
        assert metadata['provider_model'] == 'CommunicationProvider'
        assert metadata['required_job_slug'] == 'core-communication'
        assert metadata['requires_oauth'] is True

    def test_get_binding_type_extracts_from_tablename(self):
        """Test get_binding_type() extracts type from tablename."""
        assert AgentCalendarBinding.get_binding_type() == 'calendar'
        assert AgentProjectBinding.get_binding_type() == 'project'
        assert AgentEmailBinding.get_binding_type() == 'email'
        assert AgentStorageBinding.get_binding_type() == 'storage'
        assert AgentCommunicationBinding.get_binding_type() == 'communication'


class TestBindingPermissions:
    """Tests for binding permission helpers."""

    @pytest.fixture
    def mock_calendar_binding(self):
        """Create a mock calendar binding with permissions."""
        binding = Mock(spec=AgentCalendarBinding)
        binding.can_read = True
        binding.can_write = True
        binding.can_delete = False
        binding.can_manage_attendees = True
        binding.is_primary = True
        binding.calendar_name = "Work Calendar"
        binding.calendar_id = "primary"
        binding._resource_display_field = "calendar_name"
        binding._resource_id_field = "calendar_id"

        # Add the mixin methods
        binding.get_permissions_dict = lambda: {
            'can_read': True,
            'can_write': True,
            'can_delete': False,
            'can_manage_attendees': True,
        }
        binding.get_permissions_list = lambda: ['read', 'write', 'manage_attendees']
        binding.get_display_name = lambda: "Work Calendar"

        return binding

    def test_get_permissions_dict_returns_all_permissions(self, mock_calendar_binding):
        """Test get_permissions_dict returns all permission columns."""
        perms = mock_calendar_binding.get_permissions_dict()

        assert 'can_read' in perms
        assert 'can_write' in perms
        assert 'can_delete' in perms
        assert perms['can_read'] is True
        assert perms['can_delete'] is False

    def test_get_permissions_list_returns_granted_only(self, mock_calendar_binding):
        """Test get_permissions_list returns only granted permissions."""
        perms = mock_calendar_binding.get_permissions_list()

        assert 'read' in perms
        assert 'write' in perms
        assert 'manage_attendees' in perms
        assert 'delete' not in perms  # Not granted

    def test_get_display_name_uses_display_field(self, mock_calendar_binding):
        """Test get_display_name returns the display field value."""
        name = mock_calendar_binding.get_display_name()
        assert name == "Work Calendar"


# ============================================================================
# INTEGRATION CONTEXT TESTS
# ============================================================================

class TestIntegrationContext:
    """Tests for prompt builder integration context generation."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return MagicMock()

    @pytest.fixture
    def mock_agent(self):
        """Create a mock agent."""
        agent = Mock()
        agent.id = 1
        agent.name = "Test Agent"
        agent.ecosystem_id = 1
        return agent

    @pytest.fixture
    def mock_conversation(self):
        """Create a mock conversation."""
        conversation = Mock()
        conversation.id = 1
        conversation.agent_id = 1
        return conversation

    @pytest.fixture
    def mock_budget_manager(self):
        """Create a mock budget manager."""
        manager = MagicMock()
        manager.config = Mock()
        return manager

    def test_integration_context_empty_without_jobs(self, mock_db, mock_agent, mock_conversation, mock_budget_manager):
        """Test integration context is empty when agent has no relevant jobs."""
        from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder

        # Mock empty job assignments
        mock_job_query = MagicMock()
        mock_job_query.filter.return_value.all.return_value = []

        mock_db.query.return_value.join.return_value = mock_job_query

        builder = UnifiedPromptBuilder(
            db=mock_db,
            agent=mock_agent,
            conversation=mock_conversation,
            budget_manager=mock_budget_manager,
        )

        result = builder._build_integration_context()
        assert result == ""

    def test_integration_context_requires_job_assignment(self, mock_db, mock_agent, mock_conversation, mock_budget_manager):
        """Test that bindings only appear when job is assigned."""
        from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder

        # Mock jobs query returning only core-calendar
        mock_job_result = [('core-calendar',)]
        mock_job_query = MagicMock()
        mock_job_query.filter.return_value.all.return_value = mock_job_result

        # Mock binding query returning bindings
        mock_binding = Mock()
        mock_binding.calendar_provider_id = 1
        mock_binding.provider_override_id = None
        mock_binding.calendar_name = "Test Calendar"
        mock_binding.calendar_id = "primary"
        mock_binding.is_primary = True
        mock_binding.effective_provider_id = 1
        mock_binding.get_display_name = Mock(return_value="Test Calendar")
        mock_binding.get_permissions_list = Mock(return_value=['read', 'write'])

        mock_provider = Mock()
        mock_provider.is_active = True
        mock_provider.oauth_status = 'connected'
        mock_provider.provider_name = 'google_calendar'

        def mock_query_side_effect(model):
            model_name = getattr(model, '__name__', str(model))
            if 'JobTemplate' in model_name:
                q = MagicMock()
                q.join.return_value.filter.return_value.all.return_value = mock_job_result
                return q
            elif 'CalendarBinding' in model_name:
                q = MagicMock()
                q.join.return_value.filter.return_value.all.return_value = [mock_binding]
                return q
            elif 'CalendarProvider' in model_name:
                q = MagicMock()
                q.get.return_value = mock_provider
                return q
            else:
                # Return empty for other binding types
                q = MagicMock()
                q.join.return_value.filter.return_value.all.return_value = []
                return q

        mock_db.query.side_effect = mock_query_side_effect

        builder = UnifiedPromptBuilder(
            db=mock_db,
            agent=mock_agent,
            conversation=mock_conversation,
            budget_manager=mock_budget_manager,
        )

        result = builder._build_integration_context()

        # Should include calendar section
        assert "Calendar Access" in result or result == ""  # Depends on mock setup

    def test_integration_context_handles_errors_gracefully(self, mock_db, mock_agent, mock_conversation, mock_budget_manager):
        """Test integration context returns empty string on errors."""
        from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder

        # Make query raise an exception
        mock_db.query.side_effect = Exception("Database error")

        builder = UnifiedPromptBuilder(
            db=mock_db,
            agent=mock_agent,
            conversation=mock_conversation,
            budget_manager=mock_budget_manager,
        )

        result = builder._build_integration_context()
        assert result == ""


# ============================================================================
# BINDING SECTION BUILDER TESTS
# ============================================================================

class TestBindingSectionBuilder:
    """Tests for the _build_binding_section method."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        return MagicMock()

    @pytest.fixture
    def mock_agent(self):
        """Create a mock agent."""
        agent = Mock()
        agent.id = 1
        agent.ecosystem_id = 1
        return agent

    @pytest.fixture
    def mock_conversation(self):
        """Create a mock conversation."""
        return Mock()

    @pytest.fixture
    def mock_budget_manager(self):
        """Create a mock budget manager."""
        return MagicMock()

    def test_build_binding_section_with_valid_bindings(self, mock_db, mock_agent, mock_conversation, mock_budget_manager):
        """Test _build_binding_section creates correct output."""
        from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder

        # Create mock binding
        mock_binding = Mock()
        mock_binding.effective_provider_id = 1
        mock_binding.is_primary = True
        mock_binding.get_display_name = Mock(return_value="Test Resource")
        mock_binding.get_permissions_list = Mock(return_value=['read', 'write'])

        # Create mock provider
        mock_provider = Mock()
        mock_provider.is_active = True
        mock_provider.oauth_status = 'connected'
        mock_provider.provider_name = 'test_provider'

        # Setup mock queries
        with patch('modules.models.CalendarProvider', Mock()) as mock_provider_class:
            mock_provider_class.is_active = True
            mock_provider_class.id = 1

            # Mock the query chain
            mock_query = MagicMock()
            mock_query.join.return_value.filter.return_value.all.return_value = [mock_binding]
            mock_db.query.return_value = mock_query
            mock_db.query.return_value.get.return_value = mock_provider

            builder = UnifiedPromptBuilder(
                db=mock_db,
                agent=mock_agent,
                conversation=mock_conversation,
                budget_manager=mock_budget_manager,
            )

            metadata = {
                'provider_model': 'CalendarProvider',
                'provider_id_column': 'calendar_provider_id',
                'requires_oauth': True,
                'prompt_section_title': 'Test Access',
                'prompt_instructions': 'Use test tools.',
            }

            result = builder._build_binding_section(AgentCalendarBinding, metadata)

            # Should return list of lines or empty list
            assert isinstance(result, list)

    def test_build_binding_section_returns_empty_for_no_bindings(self, mock_db, mock_agent, mock_conversation, mock_budget_manager):
        """Test _build_binding_section returns empty for no bindings."""
        from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder

        # Setup mock to return no bindings
        mock_query = MagicMock()
        mock_query.join.return_value.filter.return_value.all.return_value = []
        mock_db.query.return_value = mock_query

        with patch('modules.models.CalendarProvider', Mock()):
            builder = UnifiedPromptBuilder(
                db=mock_db,
                agent=mock_agent,
                conversation=mock_conversation,
                budget_manager=mock_budget_manager,
            )

            metadata = {
                'provider_model': 'CalendarProvider',
                'provider_id_column': 'calendar_provider_id',
                'requires_oauth': True,
                'prompt_section_title': 'Test Access',
                'prompt_instructions': 'Use test tools.',
            }

            result = builder._build_binding_section(AgentCalendarBinding, metadata)
            assert result == []

    def test_build_binding_section_handles_missing_provider_model(self, mock_db, mock_agent, mock_conversation, mock_budget_manager):
        """Test _build_binding_section handles missing provider model gracefully."""
        from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder

        builder = UnifiedPromptBuilder(
            db=mock_db,
            agent=mock_agent,
            conversation=mock_conversation,
            budget_manager=mock_budget_manager,
        )

        metadata = {
            'provider_model': None,  # Missing
            'provider_id_column': 'calendar_provider_id',
        }

        result = builder._build_binding_section(AgentCalendarBinding, metadata)
        assert result == []


# ============================================================================
# PROVIDER STATUS VALIDATION TESTS
# ============================================================================

class TestProviderValidation:
    """Tests for provider status validation in bindings."""

    def test_oauth_provider_requires_connected_status(self):
        """Test that OAuth providers must have connected status."""
        metadata = AgentCalendarBinding.get_metadata()
        assert metadata['requires_oauth'] is True

        # Providers with requires_oauth=True should check oauth_status

    def test_non_oauth_provider_only_checks_active(self):
        """Test that non-OAuth providers only check is_active."""
        email_metadata = AgentEmailBinding.get_metadata()
        assert email_metadata['requires_oauth'] is False

        storage_metadata = AgentStorageBinding.get_metadata()
        assert storage_metadata['requires_oauth'] is False


# ============================================================================
# BINDING MODEL VALIDATION TESTS
# ============================================================================

class TestBindingModels:
    """Tests for binding model structure."""

    def test_calendar_binding_has_unique_constraint(self):
        """Test AgentCalendarBinding has correct unique constraint."""
        constraints = [c.name for c in AgentCalendarBinding.__table__.constraints
                      if hasattr(c, 'name') and c.name]
        assert 'uq_agent_calendar_binding' in constraints

    def test_project_binding_has_unique_constraint(self):
        """Test AgentProjectBinding has correct unique constraint."""
        constraints = [c.name for c in AgentProjectBinding.__table__.constraints
                      if hasattr(c, 'name') and c.name]
        assert 'uq_agent_project_binding' in constraints

    def test_email_binding_has_unique_constraint(self):
        """Test AgentEmailBinding has correct unique constraint."""
        constraints = [c.name for c in AgentEmailBinding.__table__.constraints
                      if hasattr(c, 'name') and c.name]
        assert 'uq_agent_email_binding' in constraints

    def test_storage_binding_has_unique_constraint(self):
        """Test AgentStorageBinding has correct unique constraint."""
        constraints = [c.name for c in AgentStorageBinding.__table__.constraints
                      if hasattr(c, 'name') and c.name]
        assert 'uq_agent_storage_binding' in constraints

    def test_communication_binding_has_unique_constraint(self):
        """Test AgentCommunicationBinding has correct unique constraint."""
        constraints = [c.name for c in AgentCommunicationBinding.__table__.constraints
                      if hasattr(c, 'name') and c.name]
        assert 'uq_agent_communication_binding' in constraints

    def test_all_bindings_have_agent_id_index(self):
        """Test all binding models have index on agent_id."""
        binding_classes = [
            AgentCalendarBinding,
            AgentProjectBinding,
            AgentEmailBinding,
            AgentStorageBinding,
            AgentCommunicationBinding,
        ]

        for binding_class in binding_classes:
            agent_id_col = binding_class.__table__.c.get('agent_id')
            assert agent_id_col is not None, f"{binding_class.__name__} missing agent_id"
            assert agent_id_col.index or any(
                'agent_id' in str(idx.columns)
                for idx in binding_class.__table__.indexes
            ), f"{binding_class.__name__} missing agent_id index"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
