"""
Guards against drift between the comment whitelist and the resolver map.

COMMENTABLE_SUBJECT_TYPES (validation in add_comment) and SUBJECT_TYPE_MODELS
(resolution in _get_subject / _get_subject_ecosystem_id) must stay in
lockstep: a type that passes validation but cannot resolve fails add_comment
with a misleading "Subject not found" even when the subject exists.
"""

from unittest.mock import MagicMock

import pytest

from modules.mixins.commentable import COMMENTABLE_SUBJECT_TYPES
from modules.models import Ecosystem, MCPServerDefinition, SocialRoom, Task
from modules.services.comment_service import SUBJECT_TYPE_MODELS, CommentService

# Resolved by identity in _get_subject_ecosystem_id (the subject IS the ecosystem).
SELF_SCOPED_SUBJECT_TYPES = {"ecosystem"}

# Models with no tenant column at all. Comment.subject_ecosystem_id is NOT NULL,
# so add_comment rejects these with an explicit "Cannot determine ecosystem"
# error rather than storing an unscoped comment.
TENANTLESS_SUBJECT_TYPES = {"mcp_server_definition"}


def _service_with_subject(subject):
    service = CommentService(db=MagicMock())
    service._get_subject = MagicMock(return_value=subject)
    return service


class TestSubjectTypeAlignment:
    def test_model_map_matches_commentable_whitelist(self):
        assert set(SUBJECT_TYPE_MODELS.keys()) == COMMENTABLE_SUBJECT_TYPES, (
            "SUBJECT_TYPE_MODELS and COMMENTABLE_SUBJECT_TYPES have drifted. "
            "Types in the whitelist but not the map pass validation and then "
            "fail with a misleading 'Subject not found'; types in the map but "
            "not the whitelist are unreachable."
        )

    def test_every_mapped_model_has_a_tenant_accessor(self):
        for subject_type, model in SUBJECT_TYPE_MODELS.items():
            if subject_type in SELF_SCOPED_SUBJECT_TYPES | TENANTLESS_SUBJECT_TYPES:
                continue
            assert (
                hasattr(model, "ecosystem_id")
                or hasattr(model, "get_ecosystem_id")
                or hasattr(model, "owner_ecosystem_id")
            ), (
                f"{subject_type} ({model.__name__}) has no tenant accessor "
                "recognized by CommentService._get_subject_ecosystem_id; "
                "either add one or special-case it there and in this test."
            )


class TestSubjectEcosystemResolution:
    def test_ecosystem_id_column_resolves(self):
        service = _service_with_subject(Task(ecosystem_id=7))
        assert service._get_subject_ecosystem_id("task", 1) == 7

    def test_owner_ecosystem_id_column_resolves(self):
        service = _service_with_subject(SocialRoom(owner_ecosystem_id=5))
        assert service._get_subject_ecosystem_id("social_room", 2) == 5

    def test_ecosystem_subject_resolves_to_itself(self):
        service = _service_with_subject(Ecosystem())
        assert service._get_subject_ecosystem_id("ecosystem", 42) == 42

    def test_tenantless_subject_resolves_to_none(self):
        service = _service_with_subject(MCPServerDefinition())
        assert service._get_subject_ecosystem_id("mcp_server_definition", 3) is None


class TestAddCommentErrors:
    @pytest.mark.asyncio
    async def test_missing_subject_reports_not_found(self):
        service = _service_with_subject(None)
        result = await service.add_comment(
            subject_type="task", subject_id=999, text="hi", author_agent_id=1
        )
        assert result.success is False
        assert "Subject not found" in result.error

    @pytest.mark.asyncio
    async def test_tenantless_subject_reports_ecosystem_error_not_missing(self):
        service = _service_with_subject(MCPServerDefinition())
        result = await service.add_comment(
            subject_type="mcp_server_definition",
            subject_id=3,
            text="hi",
            author_agent_id=1,
        )
        assert result.success is False
        assert "Cannot determine ecosystem" in result.error
        assert "not found" not in result.error.lower()
