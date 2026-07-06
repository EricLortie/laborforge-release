"""
Policy helpers for the integration provider router factory.

Two helpers, both parametrized on values from ``ProviderKindConfig``:

- ``require_admin_or_superuser`` — express both observed security
  policies (LAX_MEMBERSHIP and STRICT_ADMIN_ROLE) behind one entry
  point.
- ``mask_sensitive_config`` — express all five observed masking shapes
  via the ``SensitiveFieldPolicy`` dataclass.

Both helpers are pure functions over their inputs. The factory in
``router_factory.py`` calls them in the standard endpoint flow.

This is the resolution of T1.2b and T1.2c from the original slop plan
— but only takes effect when a router migrates onto the factory. The
existing four routers keep their current behavior until they migrate.
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from modules.api._provider_kinds.kind_config import (
    AdminPolicy,
    SensitiveFieldPolicy,
)


def require_admin_or_superuser(
    *,
    user: Any,
    ecosystem_id: int,
    db: Session,
    policy: AdminPolicy,
    detail_lax: str = "You must be a member of this ecosystem",
    detail_strict: str = "Only ecosystem administrators can manage this integration",
) -> Any:
    """Enforce the admin policy for the calling user + ecosystem.

    Raises ``HTTPException(403)`` if the user does not satisfy the
    declared policy. Returns the membership object on success (matching
    the existing helpers' contracts).

    Superusers always pass, regardless of policy.

    Args:
        user: ``modules.models.User`` instance from ``current_active_user``.
        ecosystem_id: from ``get_current_ecosystem_id`` dependency.
        db: active SQLAlchemy session bound to the request.
        policy: the kind's declared policy (from its ``ProviderKindConfig``).
        detail_lax: 403 message used when LAX_MEMBERSHIP fails.
        detail_strict: 403 message used when STRICT_ADMIN_ROLE fails.

    Returns:
        The membership object, or True for superusers. Both are truthy
        so existing call sites that ``return _require_admin_or_superuser(
        ...)`` keep working.

    Notes:
        - The LAX_MEMBERSHIP branch uses the canonical 3-arg signature of
          ``modules.api.access.require_ecosystem_membership(db, user,
          ecosystem_id)``. This is the canonical fix for the latent
          2-arg call bug documented in T1.2b.
        - STRICT_ADMIN_ROLE matches the email/integration-watches
          pattern: check membership exists, then check the role is in
          ``UserEcosystemRole.admin_roles()``.
    """
    if getattr(user, "is_superuser", False):
        return True

    if policy == AdminPolicy.LAX_MEMBERSHIP:
        # The canonical helper from modules.api.access. Three-arg signature.
        from modules.api.access import require_ecosystem_membership

        membership = require_ecosystem_membership(db, user, ecosystem_id)
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=detail_lax,
            )
        return membership

    if policy == AdminPolicy.STRICT_ADMIN_ROLE:
        from modules.constants import UserEcosystemRole
        from modules.models import UserEcosystemMembership

        membership = (
            db.query(UserEcosystemMembership)
            .filter(
                UserEcosystemMembership.user_id == user.id,
                UserEcosystemMembership.ecosystem_id == ecosystem_id,
            )
            .first()
        )
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=detail_lax,
            )
        if membership.role not in UserEcosystemRole.admin_roles():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=detail_strict,
            )
        return membership

    raise ValueError(f"Unknown AdminPolicy: {policy!r}")  # pragma: no cover


def mask_sensitive_config(
    config: Dict[str, Any] | None,
    policy: SensitiveFieldPolicy,
) -> Dict[str, Any]:
    """Mask sensitive fields in a provider config dict.

    A field is masked if its name matches the policy's ``allowlist``, OR
    if its lowered name ends with one of the policy's ``suffix_match``
    suffixes, OR if its lowered name contains one of the policy's
    ``substring_match`` substrings.

    Masking rule (byte-equal to every existing ``_mask_sensitive_config``
    copy):
        - The original dict is not mutated; a shallow copy is returned.
        - ``None`` values pass through unmasked.
        - The value is coerced to ``str`` before measuring length.
        - Values longer than 8 chars become ``"first4...last4"``.
        - Shorter values become ``"****"``.

    Args:
        config: the provider config dict (often nullable in the ORM).
        policy: the kind's declared masking policy.

    Returns:
        A new dict with sensitive fields masked. Returns ``{}`` if
        ``config`` is falsy.
    """
    if not config:
        return {}

    masked = config.copy()

    def _is_sensitive(field_name: str) -> bool:
        if field_name in policy.allowlist:
            return True
        lowered = field_name.lower()
        if any(lowered.endswith(suf) for suf in policy.suffix_match):
            return True
        if any(sub in lowered for sub in policy.substring_match):
            return True
        return False

    for field_name in list(masked.keys()):
        if not _is_sensitive(field_name):
            continue
        raw_value = masked[field_name]
        if raw_value is None:
            continue
        value_str = str(raw_value)
        if value_str == "":
            # An empty field has no secret to hide; leave it untouched rather
            # than fabricating a "****" placeholder. Restores the pre-unification
            # _mask_sensitive_config behaviour this helper claims to be byte-equal
            # to (pinned by tests/unit/api/test_email_providers_masking.py).
            continue
        if len(value_str) > 8:
            masked[field_name] = f"{value_str[:4]}...{value_str[-4:]}"
        else:
            masked[field_name] = "****"

    return masked
