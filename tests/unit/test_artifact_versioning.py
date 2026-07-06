"""
Unit Tests for Artifact Versioning and Registry

Tests the artifact registry system that enables schema evolution without
breaking old messages stored in the database.

Test Coverage:
- Version field presence in schemas
- Registry lookup and validation
- Error handling (unsupported types/versions)
- Graceful fallback mechanisms
- AgentResponse validation with artifacts
"""

import pytest
from pydantic import ValidationError

from modules.conversations.response_schemas import (
    AgentResponse,
    AgentResponseArtifact,
    TableArtifact,
    ChartArtifact,
    CodeArtifact,
    DisplayType,
    ChartType
)
from modules.conversations.artifact_registry import (
    load_artifact,
    load_agent_response,
    get_supported_artifact_types,
    is_artifact_supported,
    get_latest_version,
    try_load_artifact_with_fallback,
    ArtifactUnsupportedError,
    ArtifactValidationError,
    ARTIFACT_REGISTRY
)


# ============================================================================
# VERSION FIELD TESTS
# ============================================================================

def test_agent_response_has_schema_version():
    """Test that AgentResponse includes schema_version field"""
    response = AgentResponse(
        message="Test message"
    )
    assert hasattr(response, 'schema_version')
    assert response.schema_version == "1.0"


def test_artifact_has_version_field():
    """Test that all artifacts include version field"""
    artifact = AgentResponseArtifact(
        artifact_id="test-1",
        display_type=DisplayType.TABLE,
        title="Test",
        data={"headers": ["A"], "rows": [["1"]]}
    )
    assert hasattr(artifact, 'version')
    assert artifact.version == "1.0"


def test_version_field_in_serialization():
    """Test that version fields appear in serialized JSON"""
    response = AgentResponse(
        message="Test",
        artifacts=[
            AgentResponseArtifact(
                artifact_id="test-1",
                display_type=DisplayType.CODE,
                title="Code",
                data={"code": "print('hello')", "language": "python"}
            )
        ]
    )
    
    json_data = response.model_dump()
    assert "schema_version" in json_data
    assert json_data["schema_version"] == "1.0"
    assert "version" in json_data["artifacts"][0]
    assert json_data["artifacts"][0]["version"] == "1.0"


# ============================================================================
# REGISTRY LOOKUP TESTS
# ============================================================================

def test_load_table_artifact_v1():
    """Test loading a valid table artifact v1.0"""
    payload = {
        "artifact_id": "table-1",
        "display_type": "table",
        "version": "1.0",
        "title": "Test Table",
        "data": {
            "headers": ["Name", "Value"],
            "rows": [["A", "1"], ["B", "2"]],
            "sortable": True,
            "filterable": True
        }
    }
    
    artifact = load_artifact(payload)
    assert isinstance(artifact, TableArtifact)
    assert artifact.artifact_id == "table-1"
    assert artifact.version == "1.0"


def test_load_code_artifact_v1():
    """Test loading a valid code artifact v1.0"""
    payload = {
        "artifact_id": "code-1",
        "display_type": "code",
        "version": "1.0",
        "title": "Example Code",
        "data": {
            "code": "def hello():\n    print('world')",
            "language": "python",
            "line_numbers": True
        }
    }
    
    artifact = load_artifact(payload)
    assert isinstance(artifact, CodeArtifact)
    assert artifact.data.language == "python"


def test_load_artifact_defaults_to_v1():
    """Test that missing version defaults to 1.0 for backward compat"""
    payload = {
        "artifact_id": "table-old",
        "display_type": "table",
        # No version field (old message)
        "title": "Legacy Table",
        "data": {
            "headers": ["A"],
            "rows": [["1"]]
        }
    }
    
    artifact = load_artifact(payload)
    assert isinstance(artifact, TableArtifact)
    # Version should default to 1.0
    assert artifact.version == "1.0"


# ============================================================================
# ERROR HANDLING TESTS
# ============================================================================

def test_load_unsupported_artifact_type():
    """Test that loading an unsupported artifact type raises error"""
    payload = {
        "artifact_id": "unknown-1",
        "display_type": "quantum_visualization",  # Not in registry
        "version": "1.0",
        "title": "Unknown",
        "data": {}
    }
    
    with pytest.raises(ArtifactUnsupportedError) as exc_info:
        load_artifact(payload)
    
    assert "quantum_visualization" in str(exc_info.value)
    assert exc_info.value.display_type == "quantum_visualization"
    assert exc_info.value.version == "1.0"


def test_load_unsupported_artifact_version():
    """Test that loading an unsupported version raises error"""
    payload = {
        "artifact_id": "table-future",
        "display_type": "table",
        "version": "99.0",  # Future version not yet supported
        "title": "Future Table",
        "data": {"headers": [], "rows": []}
    }
    
    with pytest.raises(ArtifactUnsupportedError) as exc_info:
        load_artifact(payload)
    
    assert "99.0" in str(exc_info.value)


def test_load_artifact_with_invalid_data():
    """Test that invalid data structure raises validation error"""
    payload = {
        "artifact_id": "table-invalid",
        "display_type": "table",
        "version": "1.0",
        "title": "Broken Table",
        "data": {
            # Missing required fields (headers, rows)
            "foo": "bar"
        }
    }
    
    with pytest.raises(ArtifactValidationError) as exc_info:
        load_artifact(payload)
    
    assert "table" in str(exc_info.value)


def test_load_agent_response_with_invalid_artifact():
    """Test that loading response with invalid artifact handles gracefully"""
    payload = {
        "schema_version": "1.0",
        "message": "Here's your data",
        "artifacts": [
            # Valid artifact
            {
                "artifact_id": "good-1",
                "display_type": "code",
                "version": "1.0",
                "title": "Good Code",
                "data": {"code": "x = 1", "language": "python"}
            },
            # Invalid artifact (will be skipped)
            {
                "artifact_id": "bad-1",
                "display_type": "unknown_type",
                "version": "1.0",
                "title": "Bad",
                "data": {}
            }
        ]
    }
    
    response = load_agent_response(payload)
    
    # Response should be valid
    assert response.message == "Here's your data"
    # Only valid artifact should be included (graceful degradation)
    assert len(response.artifacts) == 1
    assert response.artifacts[0].artifact_id == "good-1"


# ============================================================================
# GRACEFUL FALLBACK TESTS
# ============================================================================

def test_try_load_with_fallback_success():
    """Test that fallback works when primary load succeeds"""
    payload = {
        "artifact_id": "table-1",
        "display_type": "table",
        "version": "1.0",
        "title": "Test",
        "data": {"headers": ["A"], "rows": [["1"]]}
    }
    
    artifact = try_load_artifact_with_fallback(payload)
    assert isinstance(artifact, TableArtifact)


def test_try_load_with_fallback_on_unsupported():
    """Test that fallback to base model works on unsupported type"""
    payload = {
        "artifact_id": "unknown-1",
        "display_type": "future_type",
        "version": "1.0",
        "title": "Future Artifact",
        "data": {"foo": "bar"}
    }
    
    # Should fall back to base AgentResponseArtifact
    artifact = try_load_artifact_with_fallback(payload, fallback_to_base=True)
    assert isinstance(artifact, AgentResponseArtifact)
    assert artifact.display_type == "future_type"
    assert artifact.artifact_id == "unknown-1"


def test_try_load_without_fallback_raises():
    """Test that fallback can be disabled to get strict validation"""
    payload = {
        "artifact_id": "unknown-1",
        "display_type": "unknown",
        "version": "1.0",
        "title": "Unknown",
        "data": {}
    }
    
    with pytest.raises(ArtifactUnsupportedError):
        try_load_artifact_with_fallback(payload, fallback_to_base=False)


# ============================================================================
# REGISTRY INTROSPECTION TESTS
# ============================================================================

def test_get_supported_artifact_types():
    """Test getting all supported artifact types"""
    supported = get_supported_artifact_types()
    
    assert "table" in supported
    assert "code" in supported
    assert "chart" in supported
    assert "card_list" in supported
    assert "tool_output" in supported
    assert "system_status" in supported
    
    # All should support at least v1.0
    for artifact_type, versions in supported.items():
        assert "1.0" in versions


def test_is_artifact_supported():
    """Test checking if specific artifact type/version is supported"""
    assert is_artifact_supported("table", "1.0") is True
    assert is_artifact_supported("code", "1.0") is True
    assert is_artifact_supported("unknown", "1.0") is False
    assert is_artifact_supported("table", "99.0") is False


def test_get_latest_version():
    """Test getting latest version for artifact type"""
    # Currently all artifacts are at 1.0
    assert get_latest_version("table") == "1.0"
    assert get_latest_version("code") == "1.0"
    assert get_latest_version("unknown") is None


# ============================================================================
# COMPLETE RESPONSE TESTS
# ============================================================================

def test_load_complete_agent_response():
    """Test loading a complete agent response with multiple artifacts"""
    payload = {
        "schema_version": "1.0",
        "message": "Here's your analysis",
        "artifacts": [
            {
                "artifact_id": "data-table",
                "display_type": "table",
                "version": "1.0",
                "title": "Data Summary",
                "data": {
                    "headers": ["Metric", "Value"],
                    "rows": [["Count", "42"], ["Avg", "3.14"]],
                    "sortable": True
                }
            },
            {
                "artifact_id": "code-example",
                "display_type": "code",
                "version": "1.0",
                "title": "Implementation",
                "data": {
                    "code": "result = process_data()",
                    "language": "python"
                }
            }
        ],
        "tools_used": ["analyze_data"],
        "confidence": 0.95
    }
    
    response = load_agent_response(payload)
    
    assert response.schema_version == "1.0"
    assert response.message == "Here's your analysis"
    assert len(response.artifacts) == 2
    assert response.tools_used == ["analyze_data"]
    assert response.confidence == 0.95
    
    # Check artifact types
    assert isinstance(response.artifacts[0], TableArtifact)
    assert isinstance(response.artifacts[1], CodeArtifact)


def test_agent_response_validates_unique_artifact_ids():
    """Test that duplicate artifact IDs are caught"""
    with pytest.raises(ValidationError) as exc_info:
        AgentResponse(
            message="Test",
            artifacts=[
                AgentResponseArtifact(
                    artifact_id="duplicate",
                    display_type=DisplayType.CODE,
                    title="First",
                    data={"code": "x=1", "language": "python"}
                ),
                AgentResponseArtifact(
                    artifact_id="duplicate",  # Duplicate!
                    display_type=DisplayType.CODE,
                    title="Second",
                    data={"code": "y=2", "language": "python"}
                )
            ]
        )
    
    assert "unique" in str(exc_info.value).lower()


# ============================================================================
# BACKWARD COMPATIBILITY TESTS
# ============================================================================

def test_old_message_without_version_still_works():
    """Test that old messages without version field still validate"""
    # Simulating an old message from database before versioning
    payload = {
        "artifact_id": "legacy-table",
        "display_type": "table",
        # No version field - old message
        "title": "Legacy Data",
        "data": {
            "headers": ["A", "B"],
            "rows": [["1", "2"]]
        }
    }
    
    # Should load with default version
    artifact = load_artifact(payload)
    assert isinstance(artifact, TableArtifact)
    assert artifact.version == "1.0"  # Default


def test_old_response_without_schema_version():
    """Test that old responses without schema_version work"""
    # Old message structure (no schema_version)
    payload = {
        # No schema_version field
        "message": "Old message",
        "artifacts": [],
        "tools_used": []
    }
    
    # Should validate with default
    response = AgentResponse.model_validate(payload)
    assert response.message == "Old message"
    assert response.schema_version == "1.0"  # Default


# ============================================================================
# EDGE CASES
# ============================================================================

def test_empty_artifacts_list():
    """Test response with no artifacts"""
    response = AgentResponse(message="Just text, no artifacts")
    assert len(response.artifacts) == 0
    assert response.message == "Just text, no artifacts"


def test_artifact_with_large_data():
    """Test that large data payloads work"""
    large_rows = [[f"item-{i}", f"value-{i}"] for i in range(1000)]
    
    artifact = TableArtifact(
        artifact_id="large-table",
        display_type=DisplayType.TABLE,
        title="Large Table",
        data=TableArtifact.TableData(
            headers=["Item", "Value"],
            rows=large_rows,
            sortable=True
        )
    )
    
    assert len(artifact.data.rows) == 1000


def test_artifact_id_validation():
    """Test that artifact IDs are validated"""
    # Too short
    with pytest.raises(ValidationError):
        AgentResponseArtifact(
            artifact_id="x",  # Too short (< 3 chars)
            display_type=DisplayType.CODE,
            title="Test",
            data={"code": "x=1", "language": "python"}
        )
    
    # Contains whitespace
    with pytest.raises(ValidationError):
        AgentResponseArtifact(
            artifact_id="bad id",  # Contains space
            display_type=DisplayType.CODE,
            title="Test",
            data={"code": "x=1", "language": "python"}
        )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


