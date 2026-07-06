"""
Integration tests for Contextual Artifacts Service.

Tests the podcast mode feature where the Curator agent surfaces
relevant content during conversations.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone


class TestContextualArtifactsService:
    """Tests for the ContextualArtifactsService class."""
    
    @pytest.fixture
    def mock_db(self):
        """Create mock database session."""
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.add = MagicMock()
        db.commit = MagicMock()
        db.flush = MagicMock()
        db.refresh = MagicMock()
        return db
    
    @pytest.fixture
    def mock_curator_agent(self):
        """Create mock Curator agent."""
        agent = MagicMock()
        agent.id = 1
        agent.slug = "curator"
        agent.name = "Curator"
        agent.ecosystem_id = 1
        agent.enabled = True
        return agent
    
    @pytest.fixture
    def service(self, mock_db):
        """Create service instance."""
        from modules.services.contextual_artifacts_service import ContextualArtifactsService
        return ContextualArtifactsService(mock_db, ecosystem_id=1)
    
    def test_artifact_types_defined(self):
        """Test that all artifact types are properly defined."""
        from modules.services.contextual_artifacts_service import ContextualArtifactType
        
        assert ContextualArtifactType.DEFINITION.value == "definition"
        assert ContextualArtifactType.CONTENT_LINK.value == "content_link"
        assert ContextualArtifactType.REFERENCE.value == "reference"
        assert ContextualArtifactType.KEYWORD_MATCH.value == "keyword_match"
        assert ContextualArtifactType.RELATED_TOPIC.value == "related_topic"
    
    def test_contextual_artifact_to_dict(self):
        """Test ContextualArtifact dataclass serialization."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="test_1",
            display_type="definition",
            title="Test Definition",
            content="This is a test definition.",
            source="Test Source",
            relevance_score=0.85,
            timestamp=datetime.now(timezone.utc).isoformat()
        )
        
        result = artifact.to_dict()
        
        assert result["artifact_id"] == "test_1"
        assert result["display_type"] == "definition"
        assert result["title"] == "Test Definition"
        assert result["content"] == "This is a test definition."
        assert result["relevance_score"] == 0.85
        assert result["metadata"] == {}  # Default empty dict
    
    def test_get_curator_agent_not_found(self, service, mock_db):
        """Test behavior when Curator agent is not found."""
        mock_db.query.return_value.filter.return_value.first.return_value = None
        
        result = service._get_curator_agent()
        
        assert result is None
    
    def test_get_curator_agent_found_in_ecosystem(self, service, mock_db, mock_curator_agent):
        """Test finding Curator agent in current ecosystem."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_curator_agent
        
        result = service._get_curator_agent()
        
        assert result is not None
        assert result.slug == "curator"
    
    def test_build_curator_prompt(self, service):
        """Test curator prompt construction."""
        prompt = service._build_curator_prompt(
            message_content="What is machine learning?",
            conversation_context=["Previous message about AI"],
            max_artifacts=5,
            min_relevance=0.65
        )
        
        assert "What is machine learning?" in prompt
        assert "Previous message about AI" in prompt
        assert "5" in prompt  # max_artifacts
        assert "0.65" in prompt  # min_relevance
        assert "JSON" in prompt  # Expects JSON output
    
    def test_parse_curator_response_valid_json(self, service):
        """Test parsing valid JSON response from Curator."""
        response = '''
        {
            "keywords": ["machine learning", "AI"],
            "artifacts": [
                {
                    "artifact_id": "def_1",
                    "display_type": "definition",
                    "title": "Machine Learning",
                    "content": "A subset of AI that learns from data.",
                    "relevance_score": 0.9
                }
            ]
        }
        '''
        
        result = service._parse_curator_response(response)
        
        assert len(result["keywords"]) == 2
        assert "machine learning" in result["keywords"]
        assert len(result["artifacts"]) == 1
        assert result["artifacts"][0]["title"] == "Machine Learning"
    
    def test_parse_curator_response_embedded_json(self, service):
        """Test parsing JSON embedded in text response."""
        response = '''
        Here are the relevant artifacts:
        
        {
            "keywords": ["quantum", "physics"],
            "artifacts": []
        }
        
        Let me know if you need more.
        '''
        
        result = service._parse_curator_response(response)
        
        assert len(result["keywords"]) == 2
        assert "quantum" in result["keywords"]
    
    def test_parse_curator_response_invalid_json(self, service):
        """Test handling of invalid JSON response."""
        response = "This is not JSON at all"
        
        result = service._parse_curator_response(response)
        
        assert result["keywords"] == []
        assert result["artifacts"] == []
    
    @pytest.mark.asyncio
    async def test_fallback_search_returns_dict(self, service, mock_db):
        """Test fallback search returns proper dict structure."""
        # Mock VectorSearchService to return empty results
        with patch("modules.vector_search.VectorSearchService") as mock_vs:
            mock_instance = MagicMock()
            mock_instance.search.return_value = MagicMock(results=[])
            mock_vs.return_value = mock_instance
            
            result = await service._fallback_search(
                message_content="Test message",
                max_artifacts=5,
                min_relevance=0.65,
                agent_id=None
            )
        
        assert "keywords" in result
        assert "artifacts" in result
        assert isinstance(result["artifacts"], list)
    
    @pytest.mark.asyncio
    async def test_get_contextual_artifacts_no_curator(self, service, mock_db):
        """Test fallback when Curator agent not available."""
        mock_db.query.return_value.filter.return_value.first.return_value = None
        
        with patch.object(service, '_fallback_search', new_callable=AsyncMock) as mock_fallback:
            mock_fallback.return_value = {"keywords": [], "artifacts": []}
            
            result = await service.get_contextual_artifacts(
                message_content="Test message",
                max_artifacts=5
            )
            
            mock_fallback.assert_called_once()
            assert result["artifacts"] == []


class TestContextualArtifactsAPI:
    """Tests for the Contextual Artifacts API endpoints."""
    
    @pytest.fixture
    def client(self):
        """Create test client."""
        try:
            from fastapi.testclient import TestClient
            from runtime.api import app
            return TestClient(app)
        except ImportError:
            pytest.skip("FastAPI test client not available")
    
    @pytest.fixture
    def auth_headers(self):
        """Create mock auth headers."""
        return {
            "X-Ecosystem-ID": "1",
            "Authorization": "Bearer test_token"
        }
    
    def test_get_artifact_types(self, client):
        """Test GET /api/contextual-artifacts/types endpoint."""
        response = client.get("/api/contextual-artifacts/types")
        
        # May return 401 without auth, but endpoint should exist
        assert response.status_code in [200, 401, 403]
    
    @pytest.mark.asyncio
    async def test_analyze_endpoint_schema(self):
        """Test the analyze endpoint request/response schema."""
        from modules.api.contextual_artifacts import (
            ContextualArtifactsRequest,
            ContextualArtifactsResponse,
            ContextualArtifact
        )
        
        # Test request validation
        request = ContextualArtifactsRequest(
            message_content="Test message about AI and machine learning",
            max_artifacts=5,
            min_relevance=0.65
        )
        
        assert request.message_content == "Test message about AI and machine learning"
        assert request.max_artifacts == 5
        assert request.min_relevance == 0.65
        
        # Test response construction
        artifact = ContextualArtifact(
            artifact_id="test_1",
            display_type="definition",
            title="Test",
            content="Test content"
        )
        
        response = ContextualArtifactsResponse(
            success=True,
            artifacts=[artifact],
            keywords_extracted=["AI", "machine learning"],
            message="Found 1 artifact"
        )
        
        assert response.success is True
        assert len(response.artifacts) == 1
        assert len(response.keywords_extracted) == 2


class TestCuratorAgentIntegration:
    """Tests for Curator agent integration with platform systems."""
    
    @pytest.fixture
    def mock_db(self):
        """Create mock database session."""
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.add = MagicMock()
        db.commit = MagicMock()
        db.flush = MagicMock()
        db.refresh = MagicMock()
        return db
    
    @pytest.fixture
    def service(self, mock_db):
        """Create service instance."""
        from modules.services.contextual_artifacts_service import ContextualArtifactsService
        return ContextualArtifactsService(mock_db, ecosystem_id=1)
    
    def test_log_entry_creation(self):
        """Test that log entries are created for Curator analysis."""
        from modules.services.contextual_artifacts_service import _create_log_entry
        
        mock_db = MagicMock()
        mock_db.add = MagicMock()
        mock_db.commit = MagicMock()
        
        _create_log_entry(
            db=mock_db,
            level=20,  # INFO
            message="Test log entry",
            category="curator",
            ecosystem_id=1,
            agent_id=1,
            operation_name="curator_analysis"
        )
        
        # Verify add was called
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_quota_check_allowed(self, service):
        """Test quota check returns allowed when quota is available."""
        with patch("modules.services.contextual_artifacts_service.QuotaManager") as mock_qm:
            mock_instance = MagicMock()
            mock_result = MagicMock()
            mock_result.allowed = True
            mock_result.reason = None
            mock_result.remaining_quota = 100
            mock_instance.check_action_allowed_sync.return_value = mock_result
            mock_qm.return_value = mock_instance
            
            result = await service._check_curator_quota(curator_id=1)
            
            assert result["allowed"] is True
            assert result["remaining_quota"] == 100
    
    @pytest.mark.asyncio
    async def test_quota_check_denied(self, service):
        """Test quota check returns denied when quota exhausted."""
        with patch("modules.services.contextual_artifacts_service.QuotaManager") as mock_qm:
            mock_instance = MagicMock()
            mock_result = MagicMock()
            mock_result.allowed = False
            mock_result.reason = "Insufficient action points"
            mock_result.remaining_quota = 0
            mock_instance.check_action_allowed_sync.return_value = mock_result
            mock_qm.return_value = mock_instance
            
            result = await service._check_curator_quota(curator_id=1)
            
            assert result["allowed"] is False
            assert result["reason"] == "Insufficient action points"
    
    @pytest.mark.asyncio
    async def test_action_points_deduction(self, service):
        """Test action points are deducted after Curator analysis."""
        with patch("modules.services.contextual_artifacts_service.QuotaManager") as mock_qm:
            mock_instance = MagicMock()
            mock_qm.return_value = mock_instance
            
            await service._track_curator_action_points(
                curator_id=1,
                duration_ms=1500  # Should deduct 3 points (1500 // 500)
            )
            
            mock_instance.deduct_action_points.assert_called_once()
            call_args = mock_instance.deduct_action_points.call_args
            assert call_args.kwargs["cost"] == 3
    
    def test_timeline_event_emission(self):
        """Test that timeline events are emitted for Curator analysis."""
        from modules.services.contextual_artifacts_service import _emit_curator_timeline_event
        
        mock_db = MagicMock()
        
        with patch("modules.services.contextual_artifacts_service.emit_timeline_event") as mock_emit:
            mock_event = MagicMock()
            mock_event.event_id = "test_event_id"
            mock_emit.return_value = mock_event
            
            result = _emit_curator_timeline_event(
                db=mock_db,
                ecosystem_id=1,
                agent_id=1,
                conversation_id=123,
                event_type="curator_analysis",
                title="Contextual Analysis",
                summary="Test summary",
                metadata={"artifacts_count": 3}
            )
            
            assert result == "test_event_id"
            mock_emit.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_monitoring_event_emission(self):
        """Test that monitoring events are emitted for Curator analysis."""
        from modules.services.contextual_artifacts_service import _emit_monitoring_event
        
        with patch("modules.services.contextual_artifacts_service.emit_agent_event", new_callable=AsyncMock) as mock_emit:
            await _emit_monitoring_event(
                event_type="curator_analysis",
                ecosystem_id=1,
                agent_id=1,
                conversation_id=123,
                duration_ms=500,
                artifacts_count=3,
                keywords_count=5
            )
            
            mock_emit.assert_called_once()


class TestContextualArtifactTypes:
    """Tests for different artifact type rendering."""
    
    def test_definition_artifact_structure(self):
        """Test definition artifact has correct structure."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="def_1",
            display_type="definition",
            title="Definition: Machine Learning",
            content="Machine learning is a subset of artificial intelligence...",
            source="Ecosystem Knowledge",
            relevance_score=0.9
        )
        
        data = artifact.to_dict()
        assert data["display_type"] == "definition"
        assert data["title"].startswith("Definition:")
    
    def test_content_link_artifact_structure(self):
        """Test content link artifact has correct structure."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="content_1",
            display_type="content_link",
            title="Related Article",
            content="Preview of the article content...",
            source="Ecosystem Content",
            source_url="/content/article-slug",
            relevance_score=0.75
        )
        
        data = artifact.to_dict()
        assert data["display_type"] == "content_link"
        assert data["source_url"] == "/content/article-slug"
    
    def test_keyword_match_artifact_structure(self):
        """Test keyword match artifact has correct structure."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="match_1",
            display_type="keyword_match",
            title="Related: Document Title",
            content="Content snippet with matched keywords...",
            source="Vector Search",
            relevance_score=0.82,
            metadata={
                "matched_keywords": ["machine learning", "AI"],
                "document_id": 123
            }
        )
        
        data = artifact.to_dict()
        assert data["display_type"] == "keyword_match"
        assert "matched_keywords" in data["metadata"]


class TestAppEntityArtifactTypes:
    """Tests for app entity artifact types (agent, ecosystem, conversation, etc.)."""
    
    def test_agent_artifact_structure(self):
        """Test agent artifact has correct structure with data field."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="agent_1",
            display_type="agent",
            title="Data Analyst",
            content="An agent specialized in data analysis and visualization.",
            source="Agent Directory",
            source_url="/agents/data-analyst",
            relevance_score=0.88,
            metadata={
                "data": {
                    "agent_id": 5,
                    "agent_name": "Data Analyst",
                    "agent_slug": "data-analyst",
                    "persona": "Expert in data analysis",
                    "capabilities": ["data_analysis", "visualization"],
                    "ecosystem_name": "Analytics",
                    "is_platform_agent": False,
                    "is_available": True
                },
                "source_type": "agent",
                "source_id": 5,
                "access_level": "public"
            }
        )
        
        data = artifact.to_dict()
        assert data["display_type"] == "agent"
        assert data["metadata"]["data"]["agent_id"] == 5
        assert data["metadata"]["data"]["agent_slug"] == "data-analyst"
        assert data["metadata"]["access_level"] == "public"
    
    def test_ecosystem_artifact_structure(self):
        """Test ecosystem artifact has correct structure with data field."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="eco_1",
            display_type="ecosystem",
            title="Research Lab",
            content="A collaborative ecosystem for research teams.",
            source="Ecosystem Directory",
            source_url="/ecosystem/research-lab",
            relevance_score=0.85,
            metadata={
                "data": {
                    "ecosystem_id": 10,
                    "ecosystem_name": "Research Lab",
                    "ecosystem_slug": "research-lab",
                    "description": "Collaborative research environment",
                    "member_count": 25,
                    "agent_count": 8,
                    "is_public": True
                },
                "source_type": "ecosystem",
                "source_id": 10,
                "access_level": "public"
            }
        )
        
        data = artifact.to_dict()
        assert data["display_type"] == "ecosystem"
        assert data["metadata"]["data"]["ecosystem_id"] == 10
        assert data["metadata"]["data"]["member_count"] == 25
    
    def test_conversation_artifact_structure(self):
        """Test conversation artifact has correct structure with data field."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="conv_1",
            display_type="conversation",
            title="Discussion on Neural Networks",
            content="A previous conversation about neural network architectures...",
            source="Conversation History",
            source_url="/conversations/123",
            relevance_score=0.78,
            metadata={
                "data": {
                    "conversation_id": 123,
                    "title": "Discussion on Neural Networks",
                    "agent_name": "ML Expert",
                    "message_count": 15,
                    "last_message_preview": "The transformer architecture...",
                    "created_at": "2024-01-15T10:30:00Z",
                    "status": "active"
                },
                "source_type": "conversation",
                "source_id": 123,
                "access_level": "authenticated"
            }
        )
        
        data = artifact.to_dict()
        assert data["display_type"] == "conversation"
        assert data["metadata"]["data"]["conversation_id"] == 123
        assert data["metadata"]["data"]["message_count"] == 15
        assert data["metadata"]["access_level"] == "authenticated"
    
    def test_task_artifact_structure(self):
        """Test task artifact has correct structure with data field."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="task_1",
            display_type="task",
            title="Analyze Dataset",
            content="Task to analyze the customer feedback dataset.",
            source="Task Manager",
            source_url="/tasks/task-456",
            relevance_score=0.72,
            metadata={
                "data": {
                    "task_id": "task-456",
                    "title": "Analyze Dataset",
                    "description": "Analyze customer feedback for insights",
                    "status": "in_progress",
                    "priority": "high",
                    "agent_name": "Data Analyst",
                    "progress": 45
                },
                "source_type": "task",
                "access_level": "ecosystem"
            }
        )
        
        data = artifact.to_dict()
        assert data["display_type"] == "task"
        assert data["metadata"]["data"]["task_id"] == "task-456"
        assert data["metadata"]["data"]["status"] == "in_progress"
        assert data["metadata"]["data"]["priority"] == "high"
    
    def test_document_ref_artifact_structure(self):
        """Test document_ref artifact has correct structure."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="doc_1",
            display_type="document_ref",
            title="Machine Learning Fundamentals.pdf",
            content="A comprehensive guide to machine learning basics...",
            source="Document Library",
            source_url="/documents/789",
            relevance_score=0.91,
            metadata={
                "data": {
                    "document_id": 789,
                    "title": "Machine Learning Fundamentals.pdf",
                    "content_preview": "This guide covers the basics...",
                    "document_type": "pdf",
                    "file_size": "2.5 MB",
                    "page_count": 45,
                    "vectorized": True,
                    "chunk_count": 120
                },
                "source_type": "document",
                "source_id": 789,
                "access_level": "authenticated"
            }
        )
        
        data = artifact.to_dict()
        assert data["display_type"] == "document_ref"
        assert data["metadata"]["data"]["document_id"] == 789
        assert data["metadata"]["data"]["vectorized"] is True
    
    def test_quick_action_artifact_structure(self):
        """Test quick_action artifact has correct structure."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="action_1",
            display_type="quick_action",
            title="Start New Analysis",
            content="Begin a new data analysis with the Data Analyst agent.",
            source="Suggested Actions",
            relevance_score=0.8,
            metadata={
                "data": {
                    "action_label": "Start Analysis",
                    "action_description": "Begin a new data analysis session",
                    "action_type": "navigate",
                    "action_url": "/agents/data-analyst/chat",
                    "icon": "analytics",
                    "confirmation_required": False
                },
                "source_type": "external",
                "access_level": "public"
            }
        )
        
        data = artifact.to_dict()
        assert data["display_type"] == "quick_action"
        assert data["metadata"]["data"]["action_type"] == "navigate"
        assert data["metadata"]["data"]["confirmation_required"] is False
    
    def test_analytics_artifact_structure(self):
        """Test analytics artifact has correct structure."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="analytics_1",
            display_type="analytics",
            title="Conversation Volume",
            content="Average daily conversations have increased 15% this week.",
            source="Platform Analytics",
            relevance_score=0.75,
            metadata={
                "data": {
                    "metric_name": "Daily Conversations",
                    "current_value": 150,
                    "previous_value": 130,
                    "change_percent": 15.4,
                    "trend": "up",
                    "timeframe": "Last 7 days"
                },
                "source_type": "external",
                "access_level": "ecosystem"
            }
        )
        
        data = artifact.to_dict()
        assert data["display_type"] == "analytics"
        assert data["metadata"]["data"]["trend"] == "up"
        assert data["metadata"]["data"]["change_percent"] == 15.4
    
    def test_memory_artifact_structure(self):
        """Test memory artifact has correct structure."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="memory_1",
            display_type="memory",
            title="User Preference: Dark Mode",
            content="User prefers dark mode interface and concise responses.",
            source="Agent Memory",
            relevance_score=0.7,
            metadata={
                "data": {
                    "memory_id": 456,
                    "memory_content": "User prefers dark mode and concise responses",
                    "memory_category": "preferences",
                    "agent_name": "Assistant",
                    "importance": 7,
                    "created_at": "2024-01-10T15:00:00Z"
                },
                "source_type": "memory",
                "source_id": 456,
                "access_level": "private"
            }
        )
        
        data = artifact.to_dict()
        assert data["display_type"] == "memory"
        assert data["metadata"]["data"]["memory_category"] == "preferences"
        assert data["metadata"]["access_level"] == "private"
    
    def test_all_artifact_types_are_valid(self):
        """Test that all defined artifact types can be created."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        # All supported artifact types from the frontend types
        artifact_types = [
            # Knowledge artifacts
            "definition",
            "content_link",
            "reference",
            "keyword_match",
            "related_topic",
            # App entity artifacts
            "agent",
            "ecosystem",
            "conversation",
            "document_ref",
            "summary",
            "memory",
            "task",
            "workflow",
            "social_post",
            "analytics",
            "quick_action"
        ]
        
        for artifact_type in artifact_types:
            artifact = ContextualArtifact(
                artifact_id=f"test_{artifact_type}",
                display_type=artifact_type,
                title=f"Test {artifact_type}",
                content="Test content",
                source="Test",
                relevance_score=0.8
            )
            data = artifact.to_dict()
            assert data["display_type"] == artifact_type, f"Failed for type: {artifact_type}"


class TestAccessLevelFiltering:
    """Tests for access level filtering of artifacts."""
    
    def test_public_access_level(self):
        """Test public access level is correctly set."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="public_1",
            display_type="agent",
            title="Public Agent",
            content="Publicly accessible agent",
            source="Agent Directory",
            relevance_score=0.9,
            metadata={"access_level": "public"}
        )
        
        data = artifact.to_dict()
        assert data["metadata"]["access_level"] == "public"
    
    def test_ecosystem_access_level(self):
        """Test ecosystem access level is correctly set."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="eco_1",
            display_type="conversation",
            title="Ecosystem Conversation",
            content="Accessible to ecosystem members only",
            source="Conversations",
            relevance_score=0.85,
            metadata={"access_level": "ecosystem"}
        )
        
        data = artifact.to_dict()
        assert data["metadata"]["access_level"] == "ecosystem"
    
    def test_private_access_level(self):
        """Test private access level is correctly set."""
        from modules.services.contextual_artifacts_service import ContextualArtifact
        
        artifact = ContextualArtifact(
            artifact_id="private_1",
            display_type="memory",
            title="Private Memory",
            content="Private agent memory",
            source="Agent Memory",
            relevance_score=0.75,
            metadata={"access_level": "private"}
        )
        
        data = artifact.to_dict()
        assert data["metadata"]["access_level"] == "private"
