"""
Integration Provider introspection API.

``GET /api/integration-providers/kinds`` — the data-driven backbone for
the integration-management page. Returns every registered kind plus
its capabilities, sensitive-field policy, and JSON-schema for the
Create / Read / Update request shapes. The frontend renders the
management UI from this response so adding a new kind requires no
React changes — just the YAML drop + extras module.

This is PR 6 of the integration-providers initiative. See
``docs/architecture/INTEGRATION_PROVIDERS_INITIATIVE.md`` for the full
multi-PR plan.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from modules.api._provider_kinds.enablement import get_enabled_kinds_for_ecosystem
from modules.api._provider_kinds.kind_config import ProviderKindConfig
from modules.api._provider_kinds.registry import load_all_kinds
from modules.api.agents import get_current_ecosystem_id
from modules.api.auth import current_active_user
from modules.database import get_db
from modules.models import User

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/integration-providers",
    tags=["integration_providers"],
)


def _serialize_extra_endpoint(extra) -> Dict[str, Any]:  # noqa: ANN001
    """Render an ExtraEndpoint as a JSON-safe descriptor.

    The handler reference itself isn't included — callers don't need
    to invoke it, just to know the verb + path the frontend should
    route to.
    """
    out: Dict[str, Any] = {
        "method": extra.method.upper(),
        "path": extra.path,
    }
    if extra.summary:
        out["summary"] = extra.summary
    if extra.status_code is not None:
        out["status_code"] = extra.status_code
    if extra.response_model is not None:
        out["response_model"] = getattr(
            extra.response_model, "__name__", str(extra.response_model)
        )
    return out


def _serialize_kind(cfg: ProviderKindConfig) -> Dict[str, Any]:
    """Render a ProviderKindConfig as a JSON-safe descriptor.

    The descriptor is everything a frontend or external consumer needs
    to render the kind's management surface:
    - Identity (kind slug, display name, description)
    - Route prefix + tag (so the frontend knows the URL base)
    - Capabilities (supports_oauth / supports_watch / etc.)
    - Sensitive-field policy (allowlist + suffix + substring patterns)
    - JSON schemas for the Read / Create / Update Pydantic models
    - The list of extra endpoints

    Heavy Python objects (ORM classes, callables) are dropped.
    """
    sf = cfg.sensitive_fields
    return {
        "kind": cfg.kind,
        "display_name": cfg.display_name,
        "description": cfg.description,
        "route_prefix": cfg.route_prefix,
        "tag": cfg.tag,
        "capabilities": {
            "supports_oauth": cfg.supports_oauth,
            "supports_watch": cfg.supports_watch,
            "supports_test_connection": cfg.supports_test_connection,
            "promote_successor_on_default_delete": (
                cfg.promote_successor_on_default_delete
            ),
        },
        "declared_capabilities": list(cfg.declared_capabilities),
        "admin_policy": cfg.admin_policy.value,
        "sensitive_fields": {
            "allowlist": sorted(sf.allowlist),
            "suffix_match": list(sf.suffix_match),
            "substring_match": list(sf.substring_match),
        },
        "schemas": {
            "read": cfg.read_schema_cls.model_json_schema(),
            "create": cfg.create_schema_cls.model_json_schema(),
            "update": cfg.update_schema_cls.model_json_schema(),
        },
        "extra_endpoints": [
            _serialize_extra_endpoint(e) for e in cfg.extra_endpoints
        ],
    }


@router.get(
    "/kinds",
    summary="List all registered integration-provider kinds",
)
async def list_kinds(
    include_schemas: bool = Query(
        True,
        description=(
            "Include the full JSON-schemas for each kind's Read/Create/"
            "Update models. Defaults to True. Pass False for a lighter "
            "response when the frontend already has the schemas cached."
        ),
    ),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),  # noqa: ARG001
) -> Dict[str, Any]:
    """Return descriptors for every registered kind enabled for the
    calling ecosystem.

    Per-tenant kind enablement (PR 7): if the ecosystem has a non-NULL
    ``enabled_integration_kinds`` allowlist, the response is filtered to
    those kinds. NULL on the ecosystem means "all enabled" — preserves
    pre-PR-7 behavior for every existing ecosystem.
    """
    enabled = get_enabled_kinds_for_ecosystem(db, ecosystem_id)
    kinds_by_slug = load_all_kinds()
    out_list: List[Dict[str, Any]] = []
    skipped: List[str] = []
    for slug in sorted(kinds_by_slug):
        if enabled is not None and slug not in enabled:
            skipped.append(slug)
            continue
        descriptor = _serialize_kind(kinds_by_slug[slug])
        if not include_schemas:
            descriptor.pop("schemas", None)
        out_list.append(descriptor)
    return {
        "kinds": out_list,
        "total": len(out_list),
        "include_schemas": include_schemas,
        "skipped_disabled": skipped,
    }


@router.get(
    "/kinds/{kind}",
    summary="Get the descriptor for one integration-provider kind",
)
async def get_kind(
    kind: str,
    include_schemas: bool = Query(True),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),  # noqa: ARG001
) -> Dict[str, Any]:
    """Return the descriptor for a single kind by slug.

    Returns 404 both when the kind doesn't exist AND when the calling
    ecosystem has the kind disabled — same body shape from
    ``KindDisabledError`` in the second case so the frontend can
    distinguish "kind unknown" from "kind disabled for me."
    """
    from modules.api._provider_kinds.enablement import (
        KindDisabledError,
        is_kind_enabled,
    )

    kinds_by_slug = load_all_kinds()
    cfg = kinds_by_slug.get(kind)
    if cfg is None:
        raise HTTPException(
            status_code=404,
            detail=f"No integration-provider kind registered for slug={kind!r}",
        )
    if not is_kind_enabled(db, ecosystem_id, kind):
        raise KindDisabledError(kind=kind, ecosystem_id=ecosystem_id)
    descriptor = _serialize_kind(cfg)
    if not include_schemas:
        descriptor.pop("schemas", None)
    return descriptor


@router.get(
    "/capabilities",
    summary=(
        "Index of capability => list of kinds that declare it. "
        "Reserved for the agent capability-dispatch flow in PR 8."
    ),
)
async def list_capabilities(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),  # noqa: ARG001
) -> Dict[str, Any]:
    """Return ``{capability_name: [kind_slug, ...]}`` filtered to the
    kinds enabled for the calling ecosystem.

    Today the only capabilities we expose are the structural ones
    (``oauth``, ``watch``, ``test_connection``) plus a synthetic
    ``manage`` capability that every kind has. PR 8 will extend this
    with kind-declared business capabilities like ``send_message`` /
    ``send_email`` / ``create_issue`` that the agent dispatch service
    can match against.
    """
    enabled = get_enabled_kinds_for_ecosystem(db, ecosystem_id)
    kinds_by_slug = load_all_kinds()
    out: Dict[str, List[str]] = {"manage": []}
    total = 0
    for slug, cfg in sorted(kinds_by_slug.items()):
        if enabled is not None and slug not in enabled:
            continue
        total += 1
        out["manage"].append(slug)
        if cfg.supports_oauth:
            out.setdefault("oauth", []).append(slug)
        if cfg.supports_watch:
            out.setdefault("watch", []).append(slug)
        if cfg.supports_test_connection:
            out.setdefault("test_connection", []).append(slug)
        # Business capabilities declared in the kind YAML — used by the
        # capability dispatch service (PR 8).
        for cap in cfg.declared_capabilities:
            out.setdefault(cap, []).append(slug)
    return {"capabilities": out, "total_kinds": total}
