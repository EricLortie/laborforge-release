"""
Communication Providers API.

The integration-providers initiative (see
``docs/architecture/INTEGRATION_PROVIDERS_INITIATIVE.md``) moved this
router's CRUD + serializer + test surface into:

- ``modules/api/_provider_kinds/router_factory.py`` — CRUD via
  ``make_provider_router``.
- ``modules/api/communication_schemas.py`` — Pydantic schemas (byte-equal
  to the originals).
- ``modules/api/communication_extras.py`` — OAuth-status resolver,
  pre-create / pre-update hooks, custom serializer envelope, the
  ``POST /{id}/test`` and ``GET /available/types`` handlers.
- ``imports/packages/platform/system/provider_kinds/communication.yaml``
  — declarative kind config.

What's left here is the ``router`` symbol that ``runtime/api.py`` still
imports, plus the legacy schema re-exports so test modules that
import ``CommunicationProviderRead`` from this file continue to work.

One scoped behaviour change vs the pre-migration router: the factory's
standard CRUD surface adds ``GET /{provider_id}`` (the legacy router
exposed list / create / update / delete but no individual GET). This
is a strict superset — no existing route was removed or changed.
"""

from __future__ import annotations

from modules.api._provider_kinds import make_provider_router
from modules.api._provider_kinds.registry import load_kind

# Re-export schemas at the legacy import paths so existing callers keep
# working without modification.
from modules.api.communication_schemas import (  # noqa: F401
    CommunicationProviderBase,
    CommunicationProviderCreate,
    CommunicationProviderRead,
    CommunicationProviderUpdate,
    TestCommunicationRequest,
)


router = make_provider_router(load_kind("communication"))
