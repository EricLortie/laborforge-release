"""Unit tests for WorkflowService -- the LangGraphWorkflow entity service.

The service converges create / update / upsert-by-slug across the four
doors (Import / Seed / REST API / MCP) so a workflow row created via
the seeder is bit-identical to one created via the REST API.
"""

from unittest.mock import MagicMock, patch

import pytest

from modules.services.entity_management.types import EntityResult
from modules.services.entity_management.workflow_service import (
    ROW_FIELDS,
    WorkflowService,
)


# ---------------------------------------------------------------------------
# create
# ---------------------------------------------------------------------------


class TestWorkflowServiceCreate:
    @pytest.fixture
    def mock_db(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        return db

    def test_rejects_empty_name(self, mock_db):
        service = WorkflowService(mock_db, skip_versioning=True, skip_lifecycle_hooks=True)
        result = service.create(
            ecosystem_id=1,
            name="",
            reactflow_definition={"nodes": []},
            langgraph_definition={"nodes": []},
        )
        assert not result.success
        assert "name" in (result.error or "").lower()

    def test_rejects_missing_reactflow_definition(self, mock_db):
        service = WorkflowService(mock_db, skip_versioning=True, skip_lifecycle_hooks=True)
        result = service.create(
            ecosystem_id=1,
            name="My Workflow",
            reactflow_definition=None,
            langgraph_definition={"nodes": []},
        )
        assert not result.success

    def test_rejects_missing_langgraph_definition(self, mock_db):
        service = WorkflowService(mock_db, skip_versioning=True, skip_lifecycle_hooks=True)
        result = service.create(
            ecosystem_id=1,
            name="My Workflow",
            reactflow_definition={"nodes": []},
            langgraph_definition=None,
        )
        assert not result.success

    def test_slug_uniqueness_per_ecosystem(self, mock_db):
        existing = MagicMock()
        existing.id = 1
        mock_db.query.return_value.filter.return_value.first.return_value = existing

        service = WorkflowService(mock_db, skip_versioning=True, skip_lifecycle_hooks=True)
        result = service.create(
            ecosystem_id=1,
            name="My Workflow",
            slug="my-workflow",
            reactflow_definition={"nodes": []},
            langgraph_definition={"nodes": []},
        )
        assert not result.success
        assert "already exists" in (result.error or "")

    def test_derives_slug_from_name(self, mock_db):
        mock_db.query.return_value.filter.return_value.first.return_value = None
        service = WorkflowService(
            mock_db, skip_versioning=True, skip_lifecycle_hooks=True
        )
        result = service.create(
            ecosystem_id=1,
            name="My Cool Workflow",
            reactflow_definition={"nodes": []},
            langgraph_definition={"nodes": []},
        )
        assert result.success
        added = mock_db.add.call_args[0][0]
        assert added.slug == "my-cool-workflow"

    def test_passes_through_extra_fields(self, mock_db):
        mock_db.query.return_value.filter.return_value.first.return_value = None
        service = WorkflowService(
            mock_db, skip_versioning=True, skip_lifecycle_hooks=True
        )
        result = service.create(
            ecosystem_id=1,
            name="Sys Workflow",
            slug="sys-workflow",
            reactflow_definition={"nodes": []},
            langgraph_definition={"nodes": []},
            fields={
                "is_system": True,
                "is_public": True,
                "schedule_cron": "@daily",
                "circuit_breaker_enabled": True,
                "circuit_breaker_max_failures": 7,
                # Unknown key MUST be ignored so the service can't be
                # tricked into setting arbitrary columns from input.
                "garbage_field": "danger",
            },
        )
        assert result.success
        added = mock_db.add.call_args[0][0]
        assert added.is_system is True
        assert added.is_public is True
        assert added.schedule_cron == "@daily"
        assert added.circuit_breaker_enabled is True
        assert added.circuit_breaker_max_failures == 7
        assert not hasattr(added, "garbage_field") or getattr(added, "garbage_field", None) is None

    def test_extra_fields_cannot_override_core_kwargs(self, mock_db):
        # `name` is a core arg; passing it again in fields must NOT shadow.
        mock_db.query.return_value.filter.return_value.first.return_value = None
        service = WorkflowService(
            mock_db, skip_versioning=True, skip_lifecycle_hooks=True
        )
        result = service.create(
            ecosystem_id=1,
            name="Canonical Name",
            slug="canonical",
            reactflow_definition={"nodes": []},
            langgraph_definition={"nodes": []},
            fields={"name": "Sneaky Override"},
        )
        assert result.success
        added = mock_db.add.call_args[0][0]
        assert added.name == "Canonical Name"


# ---------------------------------------------------------------------------
# update
# ---------------------------------------------------------------------------


class TestWorkflowServiceUpdate:
    def test_missing_workflow_fails(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        service = WorkflowService(db, skip_versioning=True, skip_lifecycle_hooks=True)
        result = service.update(workflow_id=99, updates={"name": "x"})
        assert not result.success

    def test_system_workflow_blocked_by_default(self):
        workflow = MagicMock()
        workflow.is_system = True
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = workflow
        service = WorkflowService(db, skip_versioning=True, skip_lifecycle_hooks=True)
        result = service.update(workflow_id=1, updates={"name": "new"})
        assert not result.success
        assert "system" in (result.error or "").lower()

    def test_system_workflow_allowed_when_caller_opts_in(self):
        workflow = MagicMock()
        workflow.is_system = True
        workflow.id = 1
        workflow.name = "old"
        workflow.version = 1
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = workflow
        service = WorkflowService(db, skip_versioning=True, skip_lifecycle_hooks=True)
        result = service.update(
            workflow_id=1,
            updates={"name": "new"},
            allow_system=True,
        )
        assert result.success
        assert workflow.name == "new"

    def test_no_changes_returns_no_change_result(self):
        workflow = MagicMock()
        workflow.is_system = False
        workflow.id = 1
        workflow.name = "same"
        workflow.version = 1
        # Mock all updateable fields to equal what we're "updating" to.
        for field in ROW_FIELDS:
            setattr(workflow, field, "same")

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = workflow
        service = WorkflowService(db, skip_versioning=True, skip_lifecycle_hooks=True)
        result = service.update(workflow_id=1, updates={"name": "same"})
        assert result.success
        # Version should NOT bump if nothing changed.
        assert workflow.version == 1

    def test_bump_version_default(self):
        workflow = MagicMock()
        workflow.is_system = False
        workflow.id = 1
        workflow.name = "old"
        workflow.version = 3
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = workflow
        service = WorkflowService(db, skip_versioning=True, skip_lifecycle_hooks=True)
        result = service.update(workflow_id=1, updates={"name": "new"})
        assert result.success
        assert workflow.version == 4

    def test_bump_version_disabled(self):
        # The seeder calls with bump_version=False because its YAML
        # carries the explicit version field.
        workflow = MagicMock()
        workflow.is_system = False
        workflow.id = 1
        workflow.name = "old"
        workflow.version = 3
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = workflow
        service = WorkflowService(db, skip_versioning=True, skip_lifecycle_hooks=True)
        result = service.update(
            workflow_id=1,
            updates={"name": "new"},
            bump_version=False,
        )
        assert result.success
        assert workflow.version == 3


# ---------------------------------------------------------------------------
# upsert_by_slug
# ---------------------------------------------------------------------------


class TestWorkflowServiceUpsertBySlug:
    def test_creates_when_absent(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        service = WorkflowService(
            db, skip_versioning=True, skip_lifecycle_hooks=True
        )
        result = service.upsert_by_slug(
            ecosystem_id=1,
            slug="hello",
            name="Hello",
            reactflow_definition={"nodes": []},
            langgraph_definition={"nodes": []},
        )
        assert result.success
        # Exactly one workflow row added.
        assert db.add.call_count == 1

    def test_updates_when_present(self):
        existing = MagicMock()
        existing.id = 5
        existing.is_system = False
        existing.name = "old"
        existing.version = 2
        # Mock ROW_FIELDS so changed-detection sees old != new on `name`.
        for field in ROW_FIELDS:
            setattr(existing, field, "old")

        db = MagicMock()
        # Two calls to .first(): one in upsert_by_slug (lookup), one in update (lookup).
        db.query.return_value.filter.return_value.first.return_value = existing
        service = WorkflowService(
            db, skip_versioning=True, skip_lifecycle_hooks=True
        )
        result = service.upsert_by_slug(
            ecosystem_id=1,
            slug="hello",
            name="Hello",
            reactflow_definition={"nodes": []},
            langgraph_definition={"nodes": []},
        )
        assert result.success
        # No new row added; in-place update.
        db.add.assert_not_called()
        # Version NOT bumped because upsert_by_slug passes bump_version=False
        # (YAML carries its own version field).
        assert existing.version == 2
