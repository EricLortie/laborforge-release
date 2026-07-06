"""
Tests for workflow schema validation with Pydantic.

Tests cover:
- ReactFlowPosition - Position validation
- ReactFlowNodeData - Node data validation
- ReactFlowNode - Full node validation
- ReactFlowEdge - Edge validation
- ReactFlowDefinition - Full workflow validation with edge references
- WorkflowSchemaValidator - JSON validation helper
"""

import pytest
from pydantic import ValidationError


class TestReactFlowPosition:
    """Tests for ReactFlowPosition schema."""

    def test_valid_position(self):
        """Test creating a valid position."""
        from modules.schemas.workflow_schemas import ReactFlowPosition

        pos = ReactFlowPosition(x=100, y=200)

        assert pos.x == 100
        assert pos.y == 200

    def test_position_with_floats(self):
        """Test position accepts float values."""
        from modules.schemas.workflow_schemas import ReactFlowPosition

        pos = ReactFlowPosition(x=100.5, y=200.75)

        assert pos.x == 100.5
        assert pos.y == 200.75

    def test_position_with_negative_values(self):
        """Test position accepts negative values."""
        from modules.schemas.workflow_schemas import ReactFlowPosition

        pos = ReactFlowPosition(x=-50, y=-100)

        assert pos.x == -50
        assert pos.y == -100


class TestReactFlowNodeData:
    """Tests for ReactFlowNodeData schema."""

    def test_minimal_node_data(self):
        """Test creating node data with just label."""
        from modules.schemas.workflow_schemas import ReactFlowNodeData

        data = ReactFlowNodeData(label="Test Node")

        assert data.label == "Test Node"
        assert data.config is None

    def test_node_data_with_config(self):
        """Test creating node data with config."""
        from modules.schemas.workflow_schemas import ReactFlowNodeData

        data = ReactFlowNodeData(
            label="Agent Node",
            config={"agent_id": 1, "timeout": 30}
        )

        assert data.label == "Agent Node"
        assert data.config == {"agent_id": 1, "timeout": 30}


class TestReactFlowNode:
    """Tests for ReactFlowNode schema."""

    def test_valid_node(self):
        """Test creating a valid node."""
        from modules.schemas.workflow_schemas import (
            ReactFlowNode, ReactFlowPosition, ReactFlowNodeData
        )

        node = ReactFlowNode(
            id="node1",
            type="agent",
            position=ReactFlowPosition(x=100, y=100),
            data=ReactFlowNodeData(label="Test Agent"),
        )

        assert node.id == "node1"
        assert node.type == "agent"
        assert node.position.x == 100
        assert node.data.label == "Test Agent"

    def test_node_with_all_fields(self):
        """Test creating a node with all optional fields."""
        from modules.schemas.workflow_schemas import (
            ReactFlowNode, ReactFlowPosition, ReactFlowNodeData
        )

        node = ReactFlowNode(
            id="node1",
            type="conditional",
            position=ReactFlowPosition(x=100, y=100),
            data=ReactFlowNodeData(label="Decision", config={"condition": "true"}),
            width=200,
            height=100,
            selected=True,
            dragging=False,
        )

        assert node.width == 200
        assert node.height == 100
        assert node.selected is True
        assert node.dragging is False


class TestReactFlowEdge:
    """Tests for ReactFlowEdge schema."""

    def test_valid_edge(self):
        """Test creating a valid edge."""
        from modules.schemas.workflow_schemas import ReactFlowEdge

        edge = ReactFlowEdge(
            id="edge1",
            source="node1",
            target="node2",
        )

        assert edge.id == "edge1"
        assert edge.source == "node1"
        assert edge.target == "node2"

    def test_edge_with_handles(self):
        """Test creating an edge with handle specifications."""
        from modules.schemas.workflow_schemas import ReactFlowEdge

        edge = ReactFlowEdge(
            id="edge1",
            source="node1",
            target="node2",
            sourceHandle="output-1",
            targetHandle="input-1",
        )

        assert edge.sourceHandle == "output-1"
        assert edge.targetHandle == "input-1"

    def test_edge_with_all_fields(self):
        """Test creating an edge with all optional fields."""
        from modules.schemas.workflow_schemas import ReactFlowEdge

        edge = ReactFlowEdge(
            id="edge1",
            source="node1",
            target="node2",
            sourceHandle="out",
            targetHandle="in",
            label="Success",
            type="smoothstep",
            animated=True,
            data={"condition": "success"},
        )

        assert edge.label == "Success"
        assert edge.type == "smoothstep"
        assert edge.animated is True
        assert edge.data == {"condition": "success"}


class TestReactFlowDefinition:
    """Tests for ReactFlowDefinition schema with validation."""

    def test_valid_definition(self):
        """Test creating a valid workflow definition."""
        from modules.schemas.workflow_schemas import (
            ReactFlowDefinition, ReactFlowNode, ReactFlowEdge,
            ReactFlowPosition, ReactFlowNodeData
        )

        node1 = ReactFlowNode(
            id="node1",
            type="start",
            position=ReactFlowPosition(x=0, y=0),
            data=ReactFlowNodeData(label="Start"),
        )
        node2 = ReactFlowNode(
            id="node2",
            type="agent",
            position=ReactFlowPosition(x=100, y=100),
            data=ReactFlowNodeData(label="Process"),
        )
        edge = ReactFlowEdge(id="edge1", source="node1", target="node2")

        workflow = ReactFlowDefinition(nodes=[node1, node2], edges=[edge])

        assert len(workflow.nodes) == 2
        assert len(workflow.edges) == 1

    def test_definition_rejects_invalid_edge_source(self):
        """Test that definition rejects edges with non-existent source nodes."""
        from modules.schemas.workflow_schemas import (
            ReactFlowDefinition, ReactFlowNode, ReactFlowEdge,
            ReactFlowPosition, ReactFlowNodeData
        )

        node1 = ReactFlowNode(
            id="node1",
            type="start",
            position=ReactFlowPosition(x=0, y=0),
            data=ReactFlowNodeData(label="Start"),
        )
        # Edge references non-existent source "invalid_node"
        edge = ReactFlowEdge(id="edge1", source="invalid_node", target="node1")

        with pytest.raises(ValidationError) as exc_info:
            ReactFlowDefinition(nodes=[node1], edges=[edge])

        assert "source node" in str(exc_info.value).lower()

    def test_definition_rejects_invalid_edge_target(self):
        """Test that definition rejects edges with non-existent target nodes."""
        from modules.schemas.workflow_schemas import (
            ReactFlowDefinition, ReactFlowNode, ReactFlowEdge,
            ReactFlowPosition, ReactFlowNodeData
        )

        node1 = ReactFlowNode(
            id="node1",
            type="start",
            position=ReactFlowPosition(x=0, y=0),
            data=ReactFlowNodeData(label="Start"),
        )
        # Edge references non-existent target "invalid_node"
        edge = ReactFlowEdge(id="edge1", source="node1", target="invalid_node")

        with pytest.raises(ValidationError) as exc_info:
            ReactFlowDefinition(nodes=[node1], edges=[edge])

        assert "target node" in str(exc_info.value).lower()

    def test_definition_allows_empty_edges(self):
        """Test that definition allows workflows with no edges."""
        from modules.schemas.workflow_schemas import (
            ReactFlowDefinition, ReactFlowNode,
            ReactFlowPosition, ReactFlowNodeData
        )

        node1 = ReactFlowNode(
            id="node1",
            type="standalone",
            position=ReactFlowPosition(x=0, y=0),
            data=ReactFlowNodeData(label="Single Node"),
        )

        workflow = ReactFlowDefinition(nodes=[node1], edges=[])

        assert len(workflow.nodes) == 1
        assert len(workflow.edges) == 0


class TestWorkflowSchemaValidator:
    """Tests for WorkflowSchemaValidator helper class."""

    def test_validate_valid_definition(self):
        """Test validating valid workflow definition."""
        from modules.schemas.workflow_schemas import WorkflowSchemaValidator

        workflow_json = {
            "nodes": [
                {
                    "id": "node1",
                    "type": "start",
                    "position": {"x": 0, "y": 0},
                    "data": {"label": "Start"},
                },
                {
                    "id": "node2",
                    "type": "end",
                    "position": {"x": 200, "y": 0},
                    "data": {"label": "End"},
                },
            ],
            "edges": [
                {"id": "edge1", "source": "node1", "target": "node2"},
            ],
        }

        is_valid, errors, parsed = WorkflowSchemaValidator.validate_definition(workflow_json)

        assert is_valid is True
        assert errors == []
        assert parsed is not None

    def test_validate_invalid_definition_missing_nodes(self):
        """Test validating definition with missing nodes."""
        from modules.schemas.workflow_schemas import WorkflowSchemaValidator

        workflow_json = {
            "edges": [{"id": "edge1", "source": "n1", "target": "n2"}],
        }

        is_valid, errors, parsed = WorkflowSchemaValidator.validate_definition(workflow_json)

        assert is_valid is False
        assert len(errors) > 0

    def test_validate_invalid_edge_reference(self):
        """Test validating definition with invalid edge references."""
        from modules.schemas.workflow_schemas import WorkflowSchemaValidator

        workflow_json = {
            "nodes": [
                {
                    "id": "node1",
                    "type": "start",
                    "position": {"x": 0, "y": 0},
                    "data": {"label": "Start"},
                },
            ],
            "edges": [
                {"id": "edge1", "source": "node1", "target": "nonexistent"},
            ],
        }

        is_valid, errors, parsed = WorkflowSchemaValidator.validate_definition(workflow_json)

        assert is_valid is False
        assert len(errors) > 0
        assert any("target" in str(e).lower() for e in errors)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
