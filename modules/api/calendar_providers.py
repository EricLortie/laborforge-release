"""
Calendar Providers API.

This file used to carry ~1000 lines of hand-rolled CRUD + OAuth + watch +
calendar/event endpoint code. The integration-providers initiative (see
``docs/architecture/INTEGRATION_PROVIDERS_INITIATIVE.md``) moved all of
that surface into:

- ``modules/api/_provider_kinds/router_factory.py`` — the CRUD + OAuth
  surface, mounted via ``make_provider_router``.
- ``modules/api/calendar_schemas.py`` — the Pydantic schemas (provider
  CRUD + calendar/event/freebusy).
- ``modules/api/calendar_extras.py`` — calendar-specific lifecycle
  hooks (watch sync, display_name derivation) and the non-CRUD endpoint
  handlers (list calendars, list/create/delete events, free-busy).
- ``imports/packages/platform/system/provider_kinds/calendar.yaml`` —
  the declarative kind config that wires it all together.

What's left here is the ``router`` symbol that ``runtime/api.py`` still
imports. Behaviour is byte-equal to the pre-migration router: same
paths, same response shapes, same admin-policy enforcement, same
sensitive-field masking, same watch synchronization on every CRUD
operation.

For consumers of the legacy class-name exports (e.g. tests that import
``CalendarProviderRead`` from this module), the schemas are re-exported
below.
"""

from __future__ import annotations

from modules.api._provider_kinds import make_provider_router
from modules.api._provider_kinds.registry import load_kind

# Re-export schemas at the legacy import paths so existing callers keep
# working without modification.
from modules.api.calendar_schemas import (  # noqa: F401
    CalendarProviderBase,
    CalendarProviderCreate,
    CalendarProviderRead,
    CalendarProviderUpdate,
    CalendarRead,
    EventCreate,
    EventRead,
    EventUpdate,
    FreeBusyRequest,
    FreeBusySlotRead,
)


router = make_provider_router(load_kind("calendar"))
