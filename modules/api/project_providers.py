"""
Project Providers API.

The integration-providers initiative (see
``docs/architecture/INTEGRATION_PROVIDERS_INITIATIVE.md``) moved this
router's CRUD + OAuth + project/issue/comment/label surface into:

- ``modules/api/_provider_kinds/router_factory.py`` — CRUD + OAuth via
  ``make_provider_router``.
- ``modules/api/project_schemas.py`` — Pydantic schemas (provider CRUD
  + project / issue / comment / label / status / assignee domain).
- ``modules/api/project_extras.py`` — project-specific lifecycle hooks
  (default-capability seeding, internal-provider OAuth bypass) and the
  12 non-CRUD endpoint handlers (list_projects, list_issues, get_issue,
  create_issue, update_issue, delete_issue, list_comments, add_comment,
  list_statuses, list_labels, list_team_members,
  get_available_provider_types).
- ``imports/packages/platform/system/provider_kinds/project.yaml`` —
  the declarative kind config wiring it all together.

Behaviour is byte-equal to the pre-migration router: same paths, same
response shapes, same admin-policy enforcement, same sensitive-field
masking, same OAuth-status derivation for the special ``"internal"``
provider type.

For consumers of the legacy class-name exports (tests that import
``IssueRead`` from this module), the schemas are re-exported below.
"""

from __future__ import annotations

from modules.api._provider_kinds import make_provider_router
from modules.api._provider_kinds.registry import load_kind

# Re-export schemas at the legacy import paths so existing callers keep
# working without modification.
from modules.api.project_schemas import (  # noqa: F401
    AssigneeRead,
    CommentCreate,
    CommentRead,
    IssueCreate,
    IssueRead,
    IssueUpdate,
    LabelRead,
    ProjectProviderBase,
    ProjectProviderCreate,
    ProjectProviderRead,
    ProjectProviderUpdate,
    ProjectRead,
    StatusRead,
)


router = make_provider_router(load_kind("project"))
