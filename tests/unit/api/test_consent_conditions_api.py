"""Tests for the Phase 5 conditions REST endpoints.

The endpoints are thin adapters over ConditionResolutionService +
direct queries against ecosystem_commitments and
condition_resolutions. Coverage focuses on the shape of the response
envelope + tenant scoping (X-Ecosystem-ID header isolation).

The DB and FastAPI dependency stack are heavyweight to spin up here;
these tests use the source-text + the read patterns to pin the
shape of the endpoint surface, mirroring the
``test_complete_consent_from_conditions_pending.py`` strategy.
"""

from __future__ import annotations

from pathlib import Path

import pytest


_SRC_PATH = Path("modules/api/agent_consent.py")


@pytest.fixture(scope="module")
def src() -> str:
    return _SRC_PATH.read_text(encoding="utf-8")


class TestConditionsEndpointSurface:
    """Pin the endpoint shape so a typo in the route or a removed
    surface gets caught at test time, not at runtime."""

    def test_ecosystem_scoped_listing_endpoint_exists(self, src):
        assert '/consent/conditions"' in src
        assert "list_open_conditions_for_ecosystem" in src

    def test_platform_wide_listing_endpoint_exists(self, src):
        assert '/consent/conditions/all"' in src
        assert "list_open_conditions_platform_wide" in src

    def test_agent_conditions_endpoint_exists(self, src):
        assert '/{agent_id}/consent/conditions"' in src
        assert "list_agent_conditions" in src

    def test_commitments_endpoint_exists(self, src):
        assert '/consent/commitments"' in src
        assert "list_commitments" in src

    def test_resolutions_endpoint_exists(self, src):
        assert "/conditions/{condition_id}/resolutions" in src
        assert "list_condition_resolutions" in src


class TestTenantScoping:
    """Tenant-scoping invariants: ecosystem-bound endpoints MUST inject
    the ecosystem_id from the header; the platform-wide endpoint MUST
    be superuser-gated."""

    def test_ecosystem_endpoint_pulls_ecosystem_from_header(self, src):
        # The endpoint signature pulls ecosystem_id from
        # ``get_current_ecosystem_id`` Depends — that's the header
        # extraction. If somebody refactors it to take ecosystem_id
        # as a query param, this assertion catches the regression.
        block_start = src.find("def list_open_conditions_for_ecosystem(")
        assert block_start != -1
        block_end = src.find("\n@router.", block_start)
        block = src[block_start:block_end]
        assert "Depends(get_current_ecosystem_id)" in block

    def test_platform_endpoint_requires_superuser(self, src):
        block_start = src.find("def list_open_conditions_platform_wide(")
        block_end = src.find("\n@router.", block_start)
        block = src[block_start:block_end]
        assert "get_current_superuser" in block

    def test_agent_endpoint_pulls_ecosystem_from_header(self, src):
        block_start = src.find("def list_agent_conditions(")
        block_end = src.find("\n@router.", block_start)
        block = src[block_start:block_end]
        assert "Depends(get_current_ecosystem_id)" in block

    def test_commitments_endpoint_pulls_ecosystem_from_header(self, src):
        block_start = src.find("def list_commitments(")
        block_end = src.find("\n@router.", block_start)
        block = src[block_start:block_end]
        assert "Depends(get_current_ecosystem_id)" in block


class TestResponseShape:
    """Pydantic response models declare the public shape; pin the
    types so a downstream refactor doesn't drop fields the UI binds
    to."""

    def test_open_condition_read_includes_ecosystem_slug(self, src):
        assert "ecosystem_slug" in src
        # And it's part of the OpenConditionRead model
        block_start = src.find("class OpenConditionRead(BaseModel):")
        block_end = src.find("\nclass ", block_start + 1)
        block = src[block_start:block_end]
        assert "ecosystem_slug" in block

    def test_response_includes_by_category_and_by_ecosystem(self, src):
        block_start = src.find("class OpenConditionsResponse(BaseModel):")
        block_end = src.find("\nclass ", block_start + 1)
        block = src[block_start:block_end]
        assert "by_category" in block
        assert "by_ecosystem" in block

    def test_commitment_shape_matches_commitments_table(self, src):
        block_start = src.find("class CommitmentRead(BaseModel):")
        block_end = src.find("\nclass ", block_start + 1)
        block = src[block_start:block_end]
        # Each is a column on ecosystem_commitments
        for required in ("id", "scope", "commitment_type", "title",
                         "body", "references_count"):
            assert required in block, f"CommitmentRead missing {required}"
