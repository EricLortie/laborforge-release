"""Unit tests for JobService -- the Job entity-graph service.

JobService coordinates writes across JobTemplate + JobRelease +
JobInstall + AgentJobAssignment so all four doors (Import / Seed /
REST API / MCP) produce bit-identical rows. These tests pin the
contract for each public method.
"""

from unittest.mock import MagicMock

import pytest

from modules.services.entity_management.job_service import JobService
from modules.services.entity_management.types import EntityResult


# ---------------------------------------------------------------------------
# create_template_with_initial_release
# ---------------------------------------------------------------------------


class TestCreateTemplateWithInitialRelease:
    @pytest.fixture
    def mock_db(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        return db

    def test_rejects_duplicate_slug_in_ecosystem(self, mock_db):
        existing = MagicMock()
        existing.id = 42
        mock_db.query.return_value.filter.return_value.first.return_value = existing

        service = JobService(mock_db, auto_commit=False)
        result = service.create_template_with_initial_release(
            owner_ecosystem_id=1,
            slug="research",
            display_name="Research",
        )

        assert not result.success
        assert "already exists" in (result.error or "")

    def test_creates_template_and_initial_release(self, mock_db):
        # No existing row.
        mock_db.query.return_value.filter.return_value.first.return_value = None

        service = JobService(mock_db, auto_commit=False)
        result = service.create_template_with_initial_release(
            owner_ecosystem_id=1,
            slug="research",
            display_name="Research",
            description="Do research",
            category="discovery",
            visibility="ecosystem",
            assignability="any",
            mcp_requirements={"research": True},
            tool_policy={"deny": []},
            workflow_policy={"allow": ["w1"]},
            scheduled_tasks=[{"cron": "@daily"}],
            version="1.2.3",
            is_published=True,
        )

        assert result.success
        # Both rows added; flush after the template so release can FK it,
        # plus _commit_if_auto's flush (non-auto mode flushes instead of
        # committing so rows are persistent in the caller's transaction).
        assert mock_db.add.call_count == 2
        assert mock_db.flush.call_count == 2
        # Result.raw exposes both rows for callers that need them.
        assert "release" in (result.raw or {})
        assert "template" in (result.raw or {})

        # workflow_policy must land on the JobTemplate column -- the
        # JobTemplate model has a real workflow_policy column and earlier
        # versions of the service silently dropped the parameter onto
        # the release manifest only, leaving the template default {}.
        # Inspect the template row passed to db.add (it's the first add).
        template_row = mock_db.add.call_args_list[0][0][0]
        assert getattr(template_row, "workflow_policy", None) == {"allow": ["w1"]}

    def test_job_contract_lands_in_release_manifest(self, mock_db):
        mock_db.query.return_value.filter.return_value.first.return_value = None
        service = JobService(mock_db, auto_commit=False)
        contract = {
            "required_tools": ["create_post"],
            "outcome_contract": {"durable_outcomes": ["public_post"]},
            "blocker_policy": {"max_retries_per_reason": 1},
        }

        result = service.create_template_with_initial_release(
            owner_ecosystem_id=1,
            slug="research",
            display_name="Research",
            job_contract=contract,
        )

        assert result.success
        # Release is the second row added (template flushes first for the FK).
        release_row = mock_db.add.call_args_list[1][0][0]
        manifest = getattr(release_row, "manifest_json", {})
        # Dormant-defaults regression: the manifest used to be built from an
        # explicit key whitelist that omitted job_contract, so every consumer
        # of manifest_json["job_contract"] (scheduling defaults, integrity
        # required-tools check) silently saw {} for all seeded releases.
        assert manifest["job_contract"] == contract

    def test_job_contract_defaults_to_empty_dict(self, mock_db):
        mock_db.query.return_value.filter.return_value.first.return_value = None
        service = JobService(mock_db, auto_commit=False)

        result = service.create_template_with_initial_release(
            owner_ecosystem_id=1,
            slug="research",
            display_name="Research",
        )

        assert result.success
        release_row = mock_db.add.call_args_list[1][0][0]
        assert release_row.manifest_json["job_contract"] == {}

    def test_rolls_back_on_exception(self, mock_db):
        mock_db.query.return_value.filter.return_value.first.return_value = None
        # Make commit blow up to exercise the except branch.
        mock_db.commit.side_effect = RuntimeError("boom")

        service = JobService(mock_db, auto_commit=True)
        result = service.create_template_with_initial_release(
            owner_ecosystem_id=1,
            slug="research",
            display_name="Research",
        )

        assert not result.success
        mock_db.rollback.assert_called_once()


# ---------------------------------------------------------------------------
# create_release_for_template
# ---------------------------------------------------------------------------


class TestCreateReleaseForTemplate:
    def test_missing_template_fails(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        service = JobService(db, auto_commit=False)
        result = service.create_release_for_template(template_id=1, version="1.0.0")
        assert not result.success
        assert "JobTemplate" in (result.error or "")

    def test_idempotent_when_version_already_exists(self):
        template = MagicMock()
        template.id = 1
        existing_release = MagicMock()
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            template,
            existing_release,
        ]
        service = JobService(db, auto_commit=False)

        result = service.create_release_for_template(template_id=1, version="1.0.0")

        assert result.success
        # No new release added.
        db.add.assert_not_called()

    def test_creates_release_with_default_manifest_shape(self):
        template = MagicMock()
        template.id = 1
        template.owner_ecosystem_id = 5
        template.slug = "research"
        template.display_name = "Research"
        template.description = "Do research"
        template.category = "discovery"
        template.visibility = "ecosystem"
        template.assignability = "any"
        template.mcp_requirements = {"research": True}
        template.tool_policy = {"deny": []}
        template.workflow_policy = {"allow": ["w1"]}

        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            template,
            None,
        ]
        service = JobService(db, auto_commit=True)

        result = service.create_release_for_template(
            template_id=1,
            version="2.0.0",
            scheduled_tasks=[{"cron": "@hourly"}],
            job_contract={"required_tools": ["create_post"]},
        )

        assert result.success
        # One release row added.
        added = db.add.call_args[0][0]
        manifest = getattr(added, "manifest_json", {})
        # Canonical manifest shape -- this is what yaml_seeder writes too,
        # so seeded and service-created releases stay bit-identical.
        assert manifest["template"]["owner_scope"] == "ecosystem"
        assert manifest["template"]["slug"] == "research"
        assert manifest["mcp_requirements"] == {"research": True}
        assert manifest["workflow_policy"] == {"allow": ["w1"]}
        assert manifest["job_contract"] == {"required_tools": ["create_post"]}
        assert manifest["scheduled_tasks"] == [{"cron": "@hourly"}]
        assert manifest["version"] == "2.0.0"

    def test_job_contract_defaults_empty_in_default_manifest(self):
        # job_contract has no JobTemplate column to fall back to, so an
        # omitted param must land as {} (key always present in the canonical
        # shape), not be dropped from the manifest.
        template = MagicMock()
        template.id = 1
        template.owner_ecosystem_id = 5
        template.slug = "research"
        template.display_name = "Research"
        template.description = "Do research"
        template.category = "discovery"
        template.visibility = "ecosystem"
        template.assignability = "any"
        template.mcp_requirements = {}
        template.tool_policy = {}
        template.workflow_policy = {}

        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            template,
            None,
        ]
        service = JobService(db, auto_commit=True)

        result = service.create_release_for_template(template_id=1, version="2.0.0")

        assert result.success
        added = db.add.call_args[0][0]
        assert added.manifest_json["job_contract"] == {}


# ---------------------------------------------------------------------------
# install_release_to_ecosystem
# ---------------------------------------------------------------------------


class TestInstallReleaseToEcosystem:
    @pytest.fixture
    def mock_release(self):
        release = MagicMock()
        release.id = 100
        return release

    @pytest.fixture
    def mock_ecosystem(self):
        ecosystem = MagicMock()
        ecosystem.id = 1
        return ecosystem

    def _build_db(self, *, release, ecosystem, existing_install=None):
        db = MagicMock()
        # Three filter queries: release lookup, ecosystem lookup, existing install lookup.
        chain = db.query.return_value.filter.return_value
        chain.first.side_effect = [release, ecosystem, existing_install]
        return db

    def test_missing_release_fails(self, mock_ecosystem):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        service = JobService(db, auto_commit=False)
        result = service.install_release_to_ecosystem(
            ecosystem_id=mock_ecosystem.id, release_id=100
        )
        assert not result.success
        assert "JobRelease" in (result.error or "")

    def test_missing_ecosystem_fails(self, mock_release):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            mock_release,
            None,
        ]
        service = JobService(db, auto_commit=False)
        result = service.install_release_to_ecosystem(
            ecosystem_id=999, release_id=mock_release.id
        )
        assert not result.success
        assert "Ecosystem" in (result.error or "")

    def test_installs_with_canonical_status(self, mock_release, mock_ecosystem):
        db = self._build_db(release=mock_release, ecosystem=mock_ecosystem)
        service = JobService(db, auto_commit=True)

        result = service.install_release_to_ecosystem(
            ecosystem_id=mock_ecosystem.id, release_id=mock_release.id
        )

        assert result.success
        # The install row passed to db.add must use the canonical
        # "installed" status -- the rest of the platform filters on this
        # exact string in 30+ places. Any drift to "active" would silently
        # exclude seeded installs from queries.
        added = db.add.call_args[0][0]
        assert getattr(added, "status", None) == "installed"

    def test_install_with_blocked_status(self, mock_release, mock_ecosystem):
        # The seeder calls in with status="blocked" when required MCP
        # surfaces are missing -- the row still exists so integrity can
        # surface the gap, but it stays out of "installed"-scoped queries.
        db = self._build_db(release=mock_release, ecosystem=mock_ecosystem)
        service = JobService(db, auto_commit=True)

        result = service.install_release_to_ecosystem(
            ecosystem_id=mock_ecosystem.id,
            release_id=mock_release.id,
            status="blocked",
        )

        assert result.success
        added = db.add.call_args[0][0]
        assert getattr(added, "status", None) == "blocked"

    def test_existing_install_returns_no_change(self, mock_release, mock_ecosystem):
        existing = MagicMock()
        existing.id = 500
        db = self._build_db(
            release=mock_release, ecosystem=mock_ecosystem, existing_install=existing
        )
        service = JobService(db, auto_commit=False)

        result = service.install_release_to_ecosystem(
            ecosystem_id=mock_ecosystem.id, release_id=mock_release.id
        )

        assert result.success
        # No new install row added.
        db.add.assert_not_called()

    def test_existing_install_with_overrides_patches_in_place(
        self, mock_release, mock_ecosystem
    ):
        existing = MagicMock()
        existing.id = 500
        existing.install_config_overrides = {"old": True}
        db = self._build_db(
            release=mock_release, ecosystem=mock_ecosystem, existing_install=existing
        )
        service = JobService(db, auto_commit=True)

        result = service.install_release_to_ecosystem(
            ecosystem_id=mock_ecosystem.id,
            release_id=mock_release.id,
            install_config_overrides={"new": True},
        )

        assert result.success
        assert existing.install_config_overrides == {"new": True}


# ---------------------------------------------------------------------------
# assign_install_to_agent
# ---------------------------------------------------------------------------


class TestAssignInstallToAgent:
    def _build_db(self, *, install, agent, existing_assignment=None):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            install,
            agent,
            existing_assignment,
        ]
        return db

    def test_missing_install_fails(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        service = JobService(db, auto_commit=False)
        result = service.assign_install_to_agent(job_install_id=1, agent_id=1)
        assert not result.success
        assert "JobInstall" in (result.error or "")

    def test_missing_agent_fails(self):
        install = MagicMock()
        install.ecosystem_id = 1
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [install, None]
        service = JobService(db, auto_commit=False)
        result = service.assign_install_to_agent(job_install_id=1, agent_id=99)
        assert not result.success
        assert "Agent" in (result.error or "")

    def test_cross_ecosystem_assignment_rejected(self):
        # An agent in ecosystem 2 cannot pick up a job install owned by ecosystem 1.
        install = MagicMock()
        install.ecosystem_id = 1
        agent = MagicMock()
        agent.ecosystem_id = 2
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [install, agent]
        service = JobService(db, auto_commit=False)
        result = service.assign_install_to_agent(job_install_id=1, agent_id=1)
        assert not result.success
        assert "cannot be" in (result.error or "")

    def test_idempotent_when_assignment_already_exists(self):
        install = MagicMock()
        install.ecosystem_id = 1
        agent = MagicMock()
        agent.ecosystem_id = 1
        existing = MagicMock()
        db = self._build_db(install=install, agent=agent, existing_assignment=existing)
        service = JobService(db, auto_commit=False)

        result = service.assign_install_to_agent(job_install_id=1, agent_id=1)

        assert result.success
        assert isinstance(result, EntityResult)
        db.add.assert_not_called()

    def test_creates_new_assignment(self):
        install = MagicMock()
        install.ecosystem_id = 1
        agent = MagicMock()
        agent.ecosystem_id = 1
        db = self._build_db(install=install, agent=agent, existing_assignment=None)
        service = JobService(db, auto_commit=True)

        result = service.assign_install_to_agent(
            job_install_id=1,
            agent_id=1,
            stack_order=5,
            assignment_overrides={"x": 1},
        )

        assert result.success
        added = db.add.call_args[0][0]
        assert getattr(added, "stack_order", None) == 5
        assert getattr(added, "assignment_overrides", None) == {"x": 1}


# ---------------------------------------------------------------------------
# assign_install_to_role -- role-based assignment (the seeder shape)
# ---------------------------------------------------------------------------


class TestAssignInstallToRole:
    def _build_db(self, *, install, role, existing_assignment=None):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            install, role, existing_assignment,
        ]
        return db

    def test_missing_install_fails(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        service = JobService(db, auto_commit=False)
        result = service.assign_install_to_role(
            job_install_id=999, org_role_id=1,
        )
        assert not result.success
        assert "JobInstall" in (result.error or "")

    def test_missing_role_fails(self):
        install = MagicMock(id=1)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            install, None,
        ]
        service = JobService(db, auto_commit=False)
        result = service.assign_install_to_role(
            job_install_id=1, org_role_id=999,
        )
        assert not result.success
        assert "OrgRole" in (result.error or "")

    def test_creates_new_role_assignment(self):
        install = MagicMock(id=1)
        role = MagicMock(id=10, slug="researcher")
        db = self._build_db(install=install, role=role, existing_assignment=None)
        service = JobService(db, auto_commit=True)

        result = service.assign_install_to_role(
            job_install_id=1,
            org_role_id=10,
        )
        assert result.success
        assert result.created
        added = db.add.call_args[0][0]
        # Role assignments are the base stack layer.
        assert getattr(added, "stack_order", None) == 0
        # Role-shape uses org_role_id, NOT agent_id.
        assert getattr(added, "org_role_id", None) == 10
        assert getattr(added, "agent_id", None) is None or not hasattr(added, "agent_id")

    def test_idempotent_when_assignment_exists(self):
        install = MagicMock(id=1)
        role = MagicMock(id=10)
        existing = MagicMock(id=42)
        db = self._build_db(
            install=install, role=role, existing_assignment=existing,
        )
        service = JobService(db, auto_commit=False)

        result = service.assign_install_to_role(
            job_install_id=1, org_role_id=10,
        )
        assert result.success
        # Result is success_no_change -- .created is False.
        assert not result.created
        db.add.assert_not_called()

    def test_assignment_overrides_passed_through(self):
        install = MagicMock(id=1)
        role = MagicMock(id=10)
        db = self._build_db(install=install, role=role, existing_assignment=None)
        service = JobService(db, auto_commit=True)

        result = service.assign_install_to_role(
            job_install_id=1,
            org_role_id=10,
            stack_order=3,
            is_active=False,
            assignment_overrides={"reason": "test"},
        )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.stack_order == 3
        assert added.is_active is False
        assert added.assignment_overrides == {"reason": "test"}
