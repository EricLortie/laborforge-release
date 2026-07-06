"""Unit tests for operating-mode STRUCTURAL scoping primitives (Phase 5).

Pure functions that narrow an agent's jobs / capabilities / workflows to a strict
mode's policy — mirroring the existing tool_policy scoping. No DB.
"""
from types import SimpleNamespace

from modules.conversations.operating_mode_resolver import (
    job_category_allowed,
    mode_allowed_capabilities,
    mode_allowed_job_categories,
    mode_allowed_workflow_categories,
    scope_capabilities_to_mode,
)


def mode(*, enforcement="strict", job_policy=None, capability_policy=None, workflow_policy=None):
    return SimpleNamespace(
        enforcement=enforcement,
        job_policy=job_policy or {},
        capability_policy=capability_policy or {},
        workflow_policy=workflow_policy or {},
    )


class TestModeAllowlists:
    def test_job_categories_strict(self):
        m = mode(job_policy={"allowed_job_categories": ["research", "ops"]})
        assert mode_allowed_job_categories(m) == ["research", "ops"]

    def test_capabilities_strict(self):
        m = mode(capability_policy={"allowed_capabilities": ["content.read"]})
        assert mode_allowed_capabilities(m) == ["content.read"]

    def test_workflow_categories_strict(self):
        m = mode(workflow_policy={"categories_allowed": ["maintenance"]})
        assert mode_allowed_workflow_categories(m) == ["maintenance"]

    def test_advisory_mode_never_filters(self):
        m = mode(enforcement="advisory", job_policy={"allowed_job_categories": ["research"]})
        assert mode_allowed_job_categories(m) is None

    def test_none_mode(self):
        assert mode_allowed_job_categories(None) is None
        assert mode_allowed_capabilities(None) is None
        assert mode_allowed_workflow_categories(None) is None

    def test_missing_or_empty_policy_means_no_filter(self):
        assert mode_allowed_job_categories(mode(job_policy={})) is None
        assert mode_allowed_job_categories(mode(job_policy={"allowed_job_categories": []})) is None

    def test_values_trimmed_and_blanks_dropped(self):
        m = mode(job_policy={"allowed_job_categories": ["  research ", "", "ops"]})
        assert mode_allowed_job_categories(m) == ["research", "ops"]


class TestJobCategoryAllowed:
    def test_no_allowlist_keeps_everything(self):
        assert job_category_allowed("anything", None) is True

    def test_in_allowlist(self):
        assert job_category_allowed("research", ["research", "ops"]) is True

    def test_not_in_allowlist(self):
        assert job_category_allowed("media", ["research", "ops"]) is False

    def test_unknown_category_fails_open(self):
        # We don't silently drop a job whose category we couldn't read.
        assert job_category_allowed(None, ["research"]) is True
        assert job_category_allowed("  ", ["research"]) is True


class TestScopeCapabilitiesToMode:
    def test_advisory_is_noop(self):
        caps = ["media.generate_image", "content.read"]
        scoped, applied = scope_capabilities_to_mode(
            caps, mode(enforcement="advisory", capability_policy={"allowed_capabilities": ["content.read"]})
        )
        assert applied is False
        assert scoped == caps

    def test_no_policy_is_noop(self):
        caps = ["media.generate_image"]
        scoped, applied = scope_capabilities_to_mode(caps, mode())
        assert applied is False
        assert scoped == caps

    def test_strict_filters_to_allowlist(self):
        caps = ["media.generate_image", "content.read", "code.run"]
        scoped, applied = scope_capabilities_to_mode(
            caps, mode(capability_policy={"allowed_capabilities": ["content.read"]})
        )
        assert applied is True
        assert scoped == ["content.read"]

    def test_category_grant_keeps_specific_capability(self):
        caps = ["media.generate_image", "content.read"]
        scoped, applied = scope_capabilities_to_mode(
            caps, mode(capability_policy={"allowed_capabilities": ["media"]})
        )
        assert applied is True
        assert scoped == ["media.generate_image"]

    def test_wildcard_grant(self):
        caps = ["media.generate_image", "content.read"]
        scoped, applied = scope_capabilities_to_mode(
            caps, mode(capability_policy={"allowed_capabilities": ["media.*"]})
        )
        assert applied is True
        assert scoped == ["media.generate_image"]
