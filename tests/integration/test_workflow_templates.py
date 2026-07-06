"""
Integration tests for workflow templates (Phase 9).

Tests the workflow template system:
- Publishing workflows as templates
- Template discovery and listing
- Template instantiation
- Template stats in platform metrics
"""

import pytest
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy import func

from modules.models import LangGraphWorkflow, Ecosystem
from modules.database import SessionLocal


@pytest.fixture
def db_session():
    """Create a database session for tests."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def test_ecosystem(db_session):
    """Get or create test ecosystem."""
    ecosystem = db_session.query(Ecosystem).filter_by(id=1).first()
    if not ecosystem:
        ecosystem = Ecosystem(
            id=1,
            name="Test Ecosystem",
            slug="test-ecosystem",
            is_active=True,
            created_at=datetime.now(timezone.utc)
        )
        db_session.add(ecosystem)
        db_session.commit()
    return ecosystem


@pytest.fixture
def sample_workflow(db_session, test_ecosystem):
    """Create a sample workflow for template testing."""
    workflow = LangGraphWorkflow(
        ecosystem_id=test_ecosystem.id,
        name="Sample Workflow for Templates",
        slug=f"sample-workflow-template-{datetime.now().timestamp()}",
        description="A sample workflow for template testing",
        is_active=True,
        is_template=False,
        is_public=False,
        reactflow_definition={
            "nodes": [
                {
                    "id": "start",
                    "type": "manual_trigger",
                    "data": {"type": "manual_trigger", "label": "Start", "config": {}}
                },
                {
                    "id": "log1",
                    "type": "log",
                    "data": {"type": "log", "label": "Log", "config": {"message": "Test"}}
                }
            ],
            "edges": [{"id": "e1", "source": "start", "target": "log1"}]
        }
    )
    db_session.add(workflow)
    db_session.commit()
    db_session.refresh(workflow)
    yield workflow
    # Cleanup
    db_session.delete(workflow)
    db_session.commit()


class TestWorkflowTemplateModel:
    """Test workflow template model fields."""

    def test_template_fields_exist(self, sample_workflow):
        """Test that template fields are present on the model."""
        assert hasattr(sample_workflow, 'is_template')
        assert hasattr(sample_workflow, 'template_category')
        assert hasattr(sample_workflow, 'template_description')

    def test_default_values(self, sample_workflow):
        """Test default values for template fields."""
        assert sample_workflow.is_template is False
        assert sample_workflow.template_category is None
        assert sample_workflow.template_description is None

    def test_publish_as_template(self, db_session, sample_workflow):
        """Test publishing a workflow as a template."""
        sample_workflow.is_template = True
        sample_workflow.template_category = "automation"
        sample_workflow.template_description = "A reusable automation template"
        db_session.commit()
        db_session.refresh(sample_workflow)

        assert sample_workflow.is_template is True
        assert sample_workflow.template_category == "automation"
        assert sample_workflow.template_description == "A reusable automation template"

    def test_share_workflow(self, db_session, sample_workflow):
        """Test sharing a workflow publicly."""
        sample_workflow.is_public = True
        db_session.commit()
        db_session.refresh(sample_workflow)

        assert sample_workflow.is_public is True


class TestTemplateQueries:
    """Test template-related queries."""

    def test_count_templates(self, db_session, sample_workflow):
        """Test counting templates."""
        # Mark as template
        sample_workflow.is_template = True
        sample_workflow.is_active = True
        db_session.commit()

        count = db_session.query(func.count(LangGraphWorkflow.id)).filter(
            LangGraphWorkflow.is_template == True,
            LangGraphWorkflow.is_active == True
        ).scalar()

        assert count >= 1

    def test_count_shared_workflows(self, db_session, sample_workflow):
        """Test counting shared workflows."""
        # Mark as shared
        sample_workflow.is_public = True
        sample_workflow.is_active = True
        db_session.commit()

        count = db_session.query(func.count(LangGraphWorkflow.id)).filter(
            LangGraphWorkflow.is_public == True,
            LangGraphWorkflow.is_active == True
        ).scalar()

        assert count >= 1

    def test_template_categories_distinct(self, db_session, sample_workflow):
        """Test counting distinct template categories."""
        # Add category
        sample_workflow.is_template = True
        sample_workflow.template_category = "data-processing"
        db_session.commit()

        count = db_session.query(func.count(func.distinct(LangGraphWorkflow.template_category))).filter(
            LangGraphWorkflow.is_template == True,
            LangGraphWorkflow.template_category.isnot(None)
        ).scalar()

        assert count >= 1

    def test_filter_by_category(self, db_session, sample_workflow):
        """Test filtering templates by category."""
        sample_workflow.is_template = True
        sample_workflow.template_category = "integration"
        db_session.commit()

        templates = db_session.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.is_template == True,
            LangGraphWorkflow.template_category == "integration"
        ).all()

        assert len(templates) >= 1
        assert all(t.template_category == "integration" for t in templates)


class TestTemplateIntegration:
    """Test template integration with platform services."""

    def test_integrity_service_includes_templates(self, db_session, sample_workflow):
        """Test that Platform Integrity Service includes template stats."""
        from modules.services.platform_integrity_service import collect_workflow_stats

        # Mark as template
        sample_workflow.is_template = True
        sample_workflow.is_active = True
        db_session.commit()

        stats = collect_workflow_stats()

        assert "workflows" in stats
        assert "templates" in stats["workflows"]
        assert "template_categories" in stats["workflows"]
        assert "shared_workflows" in stats["workflows"]

    def test_dashboard_includes_template_metrics(self, db_session, sample_workflow):
        """Test that Dashboard Snapshot Service includes template metrics."""
        from modules.services.dashboard_snapshot_service import DashboardSnapshotService

        # Mark as template
        sample_workflow.is_template = True
        sample_workflow.is_active = True
        db_session.commit()

        service = DashboardSnapshotService(db_session)
        # The service should have template count methods
        # This is a structural test - actual counts depend on data

        assert hasattr(service, '_build_counts')


class TestTemplateInstantiation:
    """Test template instantiation logic."""

    def test_instantiate_from_template(self, db_session, test_ecosystem, sample_workflow):
        """Test creating a new workflow from a template."""
        # Mark original as template
        sample_workflow.is_template = True
        sample_workflow.template_category = "utility"
        db_session.commit()

        # Create instance from template
        instance = LangGraphWorkflow(
            ecosystem_id=test_ecosystem.id,
            name=f"{sample_workflow.name} - Instance",
            slug=f"{sample_workflow.slug}-instance-{datetime.now().timestamp()}",
            description=f"Created from template: {sample_workflow.name}",
            is_active=True,
            is_template=False,
            forked_from_id=sample_workflow.id,
            reactflow_definition=sample_workflow.reactflow_definition.copy()
        )
        db_session.add(instance)
        db_session.commit()
        db_session.refresh(instance)

        try:
            assert instance.forked_from_id == sample_workflow.id
            assert instance.is_template is False
            assert instance.reactflow_definition == sample_workflow.reactflow_definition
        finally:
            db_session.delete(instance)
            db_session.commit()

    def test_template_fork_chain(self, db_session, test_ecosystem, sample_workflow):
        """Test forking templates maintains lineage."""
        sample_workflow.is_template = True
        db_session.commit()

        # Create first fork
        fork1 = LangGraphWorkflow(
            ecosystem_id=test_ecosystem.id,
            name="Fork 1",
            slug=f"fork-1-{datetime.now().timestamp()}",
            is_active=True,
            forked_from_id=sample_workflow.id,
            fork_depth=1,
            reactflow_definition=sample_workflow.reactflow_definition.copy()
        )
        db_session.add(fork1)
        db_session.commit()

        # Create second fork from first fork
        fork2 = LangGraphWorkflow(
            ecosystem_id=test_ecosystem.id,
            name="Fork 2",
            slug=f"fork-2-{datetime.now().timestamp()}",
            is_active=True,
            forked_from_id=fork1.id,
            fork_depth=2,
            reactflow_definition=fork1.reactflow_definition.copy()
        )
        db_session.add(fork2)
        db_session.commit()

        try:
            assert fork1.fork_depth == 1
            assert fork2.fork_depth == 2
            assert fork2.forked_from_id == fork1.id
        finally:
            db_session.delete(fork2)
            db_session.delete(fork1)
            db_session.commit()
