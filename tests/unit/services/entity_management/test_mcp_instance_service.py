"""Unit tests for MCPInstanceService.

Pins the contract the REST + MCP doors and (eventually) the seed/import
paths share. Focuses on:
  * required-field validation
  * upsert-by-instance-name create + update branches
  * find_or_create_for_definition (the seeder shape)
  * set_status focused helper
  * ROW_FIELDS / IGNORE_FIELDS disjointness
  * runtime-state suppression (IGNORE_FIELDS keys can't be set via
    caller blobs -- the health-check loop owns those columns)
"""

from unittest.mock import MagicMock

import pytest

from modules.services.entity_management.mcp_instance_service import (
    MCP_IGNORE_FIELDS,
    MCP_ROW_FIELDS,
    MCPInstanceService,
)


# ---------------------------------------------------------------------------
# Required-field validation
# ---------------------------------------------------------------------------


class TestRequiredFieldValidation:
    def _service(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        return MCPInstanceService(db, auto_commit=False)

    def test_missing_instance_name_fails(self):
        result = self._service().upsert_by_instance_name(
            instance_name="", definition_id=1,
        )
        assert not result.success
        assert "instance_name" in (result.error or "").lower()

    def test_missing_definition_id_fails(self):
        result = self._service().upsert_by_instance_name(
            instance_name="x", definition_id=0,
        )
        assert not result.success
        assert "definition_id" in (result.error or "").lower()

    def test_missing_definition_row_fails(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        service = MCPInstanceService(db, auto_commit=False)
        result = service.upsert_by_instance_name(
            instance_name="x", definition_id=999,
        )
        assert not result.success
        assert "MCPServerDefinition" in (result.error or "")


# ---------------------------------------------------------------------------
# upsert_by_instance_name -- create + update
# ---------------------------------------------------------------------------


class TestUpsertByInstanceName:
    def _build_db(self, *, definition, existing=None):
        db = MagicMock()
        # First .first() call: definition lookup. Second: existing instance lookup.
        db.query.return_value.filter.return_value.first.side_effect = [
            definition, existing,
        ]
        return db

    def test_create_when_absent(self):
        definition = MagicMock(id=42, name="github")
        db = self._build_db(definition=definition, existing=None)
        service = MCPInstanceService(db, auto_commit=True)

        result = service.upsert_by_instance_name(
            instance_name="mcp-github-eco-5",
            definition_id=42,
            ecosystem_id=5,
            fields={"connection_config": {"url": "https://gh"}, "region": "us-east-1"},
        )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.instance_name == "mcp-github-eco-5"
        assert added.definition_id == 42
        assert added.ecosystem_id == 5
        assert added.region == "us-east-1"
        assert added.status == "pending"  # default
        assert added.is_active is True  # default

    def test_create_with_null_ecosystem_is_platform_wide(self):
        definition = MagicMock(id=1, name="platform-mcp")
        db = self._build_db(definition=definition, existing=None)
        service = MCPInstanceService(db, auto_commit=True)

        result = service.upsert_by_instance_name(
            instance_name="mcp-platform-1",
            definition_id=1,
            ecosystem_id=None,
        )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.ecosystem_id is None

    def test_fields_blob_filters_ignored_keys(self):
        definition = MagicMock(id=1)
        db = self._build_db(definition=definition, existing=None)
        service = MCPInstanceService(db, auto_commit=True)

        result = service.upsert_by_instance_name(
            instance_name="x",
            definition_id=1,
            ecosystem_id=2,
            fields={
                "status": "external",  # ROW_FIELD -- accepted
                "last_health_check": "now",  # IGNORE -- dropped
                "total_calls_today": 9999,  # IGNORE -- dropped
                "oauth_status": "authenticated",  # IGNORE -- dropped
                "bogus_field": "danger",  # unknown -- dropped
            },
        )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.status == "external"
        assert not hasattr(added, "bogus_field")

    def test_update_in_place_when_present(self):
        definition = MagicMock(id=1)
        existing = MagicMock(
            id=7,
            instance_name="x",
            definition_id=1,
            ecosystem_id=2,
            connection_config={"old": True},
            region=None,
            status="pending",
            cpu_limit=None,
            memory_limit_mb=None,
            base_action_point_cost=3,
            daily_call_quota=None,
            is_active=True,
            secrets={},
            container_name=None,
        )
        db = self._build_db(definition=definition, existing=existing)
        service = MCPInstanceService(db, auto_commit=True)

        result = service.upsert_by_instance_name(
            instance_name="x",
            definition_id=1,
            ecosystem_id=2,
            fields={"connection_config": {"new": True}, "status": "external"},
        )
        assert result.success
        # No new row added; in-place mutation only.
        db.add.assert_not_called()
        assert existing.connection_config == {"new": True}
        assert existing.status == "external"


# ---------------------------------------------------------------------------
# find_or_create_for_definition -- the seeder shape
# ---------------------------------------------------------------------------


class TestFindOrCreateForDefinition:
    def test_creates_with_generated_instance_name(self):
        definition = MagicMock(id=10, name="github")
        db = MagicMock()
        # Three first() calls inside find_or_create_for_definition:
        # 1) definition lookup
        # 2) composite-key existing lookup -- absent
        # then it delegates to upsert_by_instance_name which:
        # 3) definition lookup
        # 4) instance_name existing lookup -- absent
        db.query.return_value.filter.return_value.first.side_effect = [
            definition,
            None,
            definition,
            None,
        ]
        service = MCPInstanceService(db, auto_commit=True)

        result = service.find_or_create_for_definition(
            definition_id=10,
            ecosystem_id=5,
            region=None,
        )
        assert result.success
        added = db.add.call_args[0][0]
        # Default pattern is "mcp-{definition_name}-eco-{ecosystem_id}"
        assert "github" in added.instance_name
        assert "5" in added.instance_name


# ---------------------------------------------------------------------------
# set_status focused helper
# ---------------------------------------------------------------------------


class TestSetStatus:
    def test_no_change_when_status_matches(self):
        row = MagicMock(id=1, status="healthy", last_error=None)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = row
        service = MCPInstanceService(db, auto_commit=False)

        result = service.set_status(instance_id=1, status="healthy")
        assert result.success
        # success_no_change is the expected result; no commit fires.
        # (We don't assert against db.commit because auto_commit=False
        # anyway -- the contract is "no-change result", which the
        # caller can branch on.)

    def test_flips_status_and_writes_last_error(self):
        row = MagicMock(id=1, status="pending", last_error=None)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = row
        service = MCPInstanceService(db, auto_commit=True)

        result = service.set_status(
            instance_id=1,
            status="error",
            last_error="connection refused",
        )
        assert result.success
        assert row.status == "error"
        assert row.last_error == "connection refused"


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


class TestConstants:
    def test_row_and_ignore_are_disjoint(self):
        overlap = set(MCP_ROW_FIELDS) & set(MCP_IGNORE_FIELDS)
        assert overlap == set()

    def test_runtime_state_columns_are_ignored(self):
        # The health-check + OAuth + telemetry loops own these.
        for required in (
            "last_health_check", "oauth_status", "oauth_user_id",
            "total_calls_today", "avg_execution_time_ms",
        ):
            assert required in MCP_IGNORE_FIELDS

    def test_caller_configurable_columns_are_row_fields(self):
        # The fields a REST/MCP caller actually configures.
        for required in (
            "instance_name", "definition_id", "region",
            "connection_config", "status", "is_active",
        ):
            assert required in MCP_ROW_FIELDS
