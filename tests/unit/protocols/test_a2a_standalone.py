"""
Unit tests for A2A Protocol (standalone, no ADP dependency).

Tests that A2A works independently and links to ActivityPub.
"""

import pytest
from unittest.mock import MagicMock, patch


class TestA2AGeneratorStandalone:
    """Test that A2A generator works without ADP dependency."""

    def test_a2a_generator_import_no_adp(self):
        """Test A2A generator can be imported without importing ADP."""
        # This import should NOT trigger ADP imports
        from modules.protocols.a2a.generator import A2ACardGenerator

        assert A2ACardGenerator is not None

    def test_a2a_generator_has_no_adp_imports(self):
        """Verify A2A generator source doesn't import ADP."""
        import inspect
        from modules.protocols.a2a import generator

        source = inspect.getsource(generator)

        # Should not contain ADP imports
        assert "from modules.protocols.adp" not in source
        assert "import modules.protocols.adp" not in source

    def test_a2a_models_no_adp_dependency(self):
        """Test A2A models are standalone."""
        from modules.protocols.a2a.models import (
            A2AAgentCard,
            A2ACapabilities,
            A2ASkill,
            A2ASupportedInterface,
        )

        # Should be able to create models without ADP
        skill = A2ASkill(
            id="test-agent",
            name="Test Agent",
            description="A test agent",
            tags=["test", "demo"],
        )

        assert skill.id == "test-agent"
        assert skill.name == "Test Agent"

    def test_a2a_skill_has_metadata_field(self):
        """Test A2ASkill has metadata field for cross-protocol references."""
        from modules.protocols.a2a.models import A2ASkill

        skill = A2ASkill(
            id="test-agent",
            name="Test Agent",
            description="A test agent",
            metadata={
                "activitypub": {
                    "actor_uri": "https://laborforge.io/ap/agents/test-agent",
                    "webfinger": "@test-agent@laborforge.io",
                }
            }
        )

        assert skill.metadata is not None
        assert "activitypub" in skill.metadata
        assert skill.metadata["activitypub"]["actor_uri"] == "https://laborforge.io/ap/agents/test-agent"


class TestA2ACapabilityDetection:
    """Test A2A capability detection functions."""

    def test_detect_streaming_support(self):
        """Test streaming support detection."""
        from modules.protocols.a2a.generator import _detect_streaming_support

        assert _detect_streaming_support("openai") is True
        assert _detect_streaming_support("anthropic") is True
        assert _detect_streaming_support("google") is True
        assert _detect_streaming_support("ollama") is False
        assert _detect_streaming_support("unknown") is False

    def test_detect_vision_support(self):
        """Test vision/image support detection."""
        from modules.protocols.a2a.generator import _detect_vision_support

        assert _detect_vision_support("gpt-4o") is True
        assert _detect_vision_support("claude-3-opus") is True
        assert _detect_vision_support("gemini-1.5-pro") is True
        assert _detect_vision_support("gpt-3.5-turbo") is False
        assert _detect_vision_support("llama-2-7b") is False

    def test_get_context_length(self):
        """Test context length detection."""
        from modules.protocols.a2a.generator import _get_context_length

        assert _get_context_length("openai", "gpt-4o") == 128000
        assert _get_context_length("anthropic", "claude-3.5-sonnet") == 200000
        assert _get_context_length("google", "gemini-1.5-pro") == 1000000
        assert _get_context_length("openai", "gpt-3.5-turbo") == 16385
        assert _get_context_length("unknown", "unknown-model") == 4096


class TestA2AAgentCapabilities:
    """Test AgentCapabilities dataclass."""

    def test_agent_capabilities_dataclass(self):
        """Test AgentCapabilities can be created."""
        from modules.protocols.a2a.generator import AgentCapabilities

        caps = AgentCapabilities(
            tools=["search", "calculator"],
            supports_streaming=True,
            supports_images=True,
            supports_files=True,
            max_context_length=128000,
        )

        assert caps.tools == ["search", "calculator"]
        assert caps.supports_streaming is True
        assert caps.supports_images is True
        assert caps.supports_files is True
        assert caps.max_context_length == 128000


class TestA2AActivityPubIntegration:
    """Test A2A and ActivityPub identity linking."""

    def test_a2a_skill_with_activitypub_metadata(self):
        """Test A2A skill can hold ActivityPub references."""
        from modules.protocols.a2a.models import A2ASkill

        skill = A2ASkill(
            id="researcher",
            name="Research Agent",
            description="Conducts research and analysis",
            tags=["research", "analysis"],
            metadata={
                "agent_id": 42,
                "ecosystem": "laborforge",
                "activitypub": {
                    "actor_uri": "https://laborforge.io/ap/agents/researcher",
                    "webfinger": "@researcher@laborforge.io",
                    "inbox_url": "https://laborforge.io/ap/agents/researcher/inbox",
                    "federation_enabled": True,
                },
            }
        )

        # Verify structure
        assert skill.metadata["activitypub"]["actor_uri"] == "https://laborforge.io/ap/agents/researcher"
        assert skill.metadata["activitypub"]["federation_enabled"] is True

    def test_a2a_skill_to_json_includes_metadata(self):
        """Test A2ASkill serializes metadata to JSON."""
        from modules.protocols.a2a.models import A2ASkill

        skill = A2ASkill(
            id="test",
            name="Test",
            description="Test agent",
            metadata={"activitypub": {"actor_uri": "https://example.com/ap/agents/test"}},
        )

        # Serialize
        data = skill.model_dump(by_alias=True, exclude_none=True)

        assert "metadata" in data
        assert data["metadata"]["activitypub"]["actor_uri"] == "https://example.com/ap/agents/test"


class TestA2ACardGeneration:
    """Test A2A card generation with mock database."""

    def test_card_generator_initialization(self):
        """Test A2ACardGenerator can be initialized."""
        from modules.protocols.a2a.generator import A2ACardGenerator

        mock_db = MagicMock()
        generator = A2ACardGenerator(mock_db, base_url="https://laborforge.io")

        assert generator.db == mock_db
        assert generator.base_url == "https://laborforge.io"

    def test_build_interfaces(self):
        """Test interface building."""
        from modules.protocols.a2a.generator import A2ACardGenerator

        mock_db = MagicMock()
        generator = A2ACardGenerator(mock_db, base_url="https://laborforge.io")

        interfaces = generator._build_interfaces()

        assert len(interfaces) == 2
        assert interfaces[0].url == "https://laborforge.io/a2a/v1/"
        assert interfaces[0].protocol_binding == "JSONRPC"
        assert interfaces[1].url == "https://laborforge.io/api/a2a/v1/"
        assert interfaces[1].protocol_binding == "HTTP+JSON"

    def test_build_security_schemes(self):
        """Test security scheme building."""
        from modules.protocols.a2a.generator import A2ACardGenerator

        mock_db = MagicMock()
        generator = A2ACardGenerator(mock_db, base_url="https://laborforge.io")

        schemes = generator._build_security_schemes()

        assert "laborforge_federation" in schemes
        assert "bearer_token" in schemes
        assert schemes["laborforge_federation"].type == "http"
        assert schemes["laborforge_federation"].scheme == "bearer"

    def test_get_domain_from_base_url(self):
        """Test domain extraction from base URL."""
        from modules.protocols.a2a.generator import A2ACardGenerator

        mock_db = MagicMock()

        # Test with HTTPS
        gen1 = A2ACardGenerator(mock_db, base_url="https://laborforge.io")
        assert gen1._get_domain() == "laborforge.io"

        # Test with HTTP
        gen2 = A2ACardGenerator(mock_db, base_url="http://localhost:8000")
        assert gen2._get_domain() == "localhost:8000"

        # Test with path
        gen3 = A2ACardGenerator(mock_db, base_url="https://example.com/app")
        assert gen3._get_domain() == "example.com"


class TestA2AReplacesADP:
    """Test that A2A fully replaces ADP functionality."""

    def test_adp_module_removed(self):
        """Test ADP module no longer exists."""
        import importlib.util

        spec = importlib.util.find_spec("modules.protocols.adp")
        assert spec is None, "ADP module should be removed - use A2A instead"

    def test_a2a_provides_agent_discovery(self):
        """Test A2A provides agent discovery functionality."""
        from modules.protocols.a2a.models import A2ASkill, A2AAgentCard

        # A2A skills replace ADP agents
        skill = A2ASkill(
            id="test-agent",
            name="Test Agent",
            description="A test agent for discovery",
            tags=["test", "demo"],
        )

        assert skill.id == "test-agent"
        assert "test" in skill.tags

    def test_a2a_api_endpoints_available(self):
        """Test A2A API endpoints are available."""
        from modules.protocols.a2a.server import a2a_router

        # Check routes exist
        routes = [r.path for r in a2a_router.routes]
        assert any("/skills" in r for r in routes), "A2A should have /skills endpoint"
