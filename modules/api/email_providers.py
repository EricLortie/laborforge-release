"""
Email Providers API.

The integration-providers initiative (see
``docs/architecture/INTEGRATION_PROVIDERS_INITIATIVE.md``) moved this
router's CRUD + OAuth + test + verify + stats + set-default surface into:

- ``modules/api/_provider_kinds/router_factory.py`` — CRUD + OAuth via
  ``make_provider_router``.
- ``modules/api/email_schemas.py`` — Pydantic schemas (provider CRUD +
  EmailProviderStats + TestEmailRequest), byte-equal to the originals.
- ``modules/api/email_extras.py`` — email-specific lifecycle hooks,
  hardened sensitive-field policy, watch sync, "cannot delete only
  provider" guard, and the 5 non-CRUD endpoint handlers.
- ``imports/packages/platform/system/provider_kinds/email.yaml`` — the
  declarative kind config wiring it all together.

Email was the original "hardest kind" in the slop remediation plan
because of policy variance:

- STRICT_ADMIN_ROLE admin policy (other 3 hand-rolled kinds use
  LAX_MEMBERSHIP). With the four-kind migration complete, T1.2b — the
  latent 2-arg ``require_ecosystem_membership`` bug from the original
  audit — is fully gone.
- Hardened sensitive-field policy with suffix matching (T1.2c) — now
  expressed declaratively in the kind YAML.

Behaviour is byte-equal to the pre-migration router: same paths, same
response shapes, same admin-policy enforcement, same sensitive-field
masking, same watch sync.

For consumers of the legacy class-name exports (tests that import
``EmailProviderRead`` from this module), the schemas are re-exported
below.
"""

from __future__ import annotations

from modules.api._provider_kinds import make_provider_router
from modules.api._provider_kinds.registry import load_kind

# Re-export schemas at the legacy import paths so existing callers keep
# working without modification.
from modules.api.email_schemas import (  # noqa: F401
    EmailProviderBase,
    EmailProviderCreate,
    EmailProviderRead,
    EmailProviderStats,
    EmailProviderUpdate,
    TestEmailRequest,
)


router = make_provider_router(load_kind("email"))
