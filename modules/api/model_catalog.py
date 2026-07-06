from __future__ import annotations

import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session
from sqlalchemy import and_, case, func, or_

from modules.api.auth import current_active_user
from modules.api.agents import get_current_ecosystem_id, require_ecosystem_membership
from modules.database import get_db
from modules.models import (
    ProviderModel,
    ProviderModelSnapshot,
    ProviderModelCapabilityHistory,
    User,
)
from modules.utils import parse_csv_list

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/model-catalog", tags=["model-catalog"])


class ModelCatalogSummaryDTO(BaseModel):
    scope: str
    ecosystem_id: Optional[int] = None
    total_models: int
    priced_models: int
    missing_pricing_models: int
    stale_verified_models: int
    last_verified_cutoff_days: int

    model_config = ConfigDict(from_attributes=True)


class ModelPricingDTO(BaseModel):
    input_per_1m: Optional[float] = None
    output_per_1m: Optional[float] = None
    currency: str = "USD"

    model_config = ConfigDict(from_attributes=True)


class ModelAvailabilityDTO(BaseModel):
    is_available: bool
    last_seen_at: Optional[str] = None
    last_discovered_at: Optional[str] = None
    source: Optional[str] = None
    last_error: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class ModelCatalogRowDTO(BaseModel):
    provider: str
    model_name: str
    display_name: Optional[str] = None
    is_available: bool
    is_deprecated: bool
    is_beta: bool
    context_window: Optional[int] = None
    max_output_tokens: Optional[int] = None
    capabilities: List[str] = []
    input_types: List[str] = []
    output_types: List[str] = []
    pricing: ModelPricingDTO
    last_verified: Optional[str] = None
    verified_by: Optional[str] = None
    availability: Optional[ModelAvailabilityDTO] = None

    model_config = ConfigDict(from_attributes=True)


class ModelCatalogListResponseDTO(BaseModel):
    items: List[ModelCatalogRowDTO]
    total: int

    model_config = ConfigDict(from_attributes=True)


class ModelCatalogDetailDTO(BaseModel):
    provider: str
    model_name: str
    model_id: Optional[str] = None
    display_name: Optional[str] = None
    description: Optional[str] = None
    is_available: bool
    is_deprecated: bool
    is_beta: bool
    is_preview: bool
    context_window: Optional[int] = None
    max_output_tokens: Optional[int] = None
    pricing: Dict[str, Any]
    currency: Optional[str] = None
    data_source: Optional[str] = None
    verification_url: Optional[str] = None
    verification_method: Optional[str] = None
    last_verified: Optional[str] = None
    verified_by: Optional[str] = None
    confidence_score: Optional[float] = None
    capabilities: List[str]
    availability: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(from_attributes=True)


class ModelCatalogHistoryResponseDTO(BaseModel):
    items: List[Dict[str, Any]]

    model_config = ConfigDict(from_attributes=True)

class ModelCatalogCapabilityOptionDTO(BaseModel):
    key: str
    label: str
    group: Optional[str] = None
    description: Optional[str] = None
    count: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)


class ModelCatalogFiltersDTO(BaseModel):
    providers: List[str]
    capabilities: List[ModelCatalogCapabilityOptionDTO]

    model_config = ConfigDict(from_attributes=True)


def _require_scope_access(
    *,
    scope: str,
    requested_ecosystem_id: Optional[int],
    header_ecosystem_id: int,
    user: User,
) -> int:
    """
    Return the effective ecosystem_id for ecosystem-scoped operations.
    """
    if scope not in ("platform", "ecosystem"):
        raise HTTPException(status_code=400, detail="scope must be 'platform' or 'ecosystem'")

    if scope == "platform":
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Platform scope requires superuser privileges")
        return header_ecosystem_id

    # ecosystem scope
    effective = requested_ecosystem_id or header_ecosystem_id
    if user.is_superuser:
        return effective
    if requested_ecosystem_id and requested_ecosystem_id != header_ecosystem_id:
        raise HTTPException(status_code=403, detail="Non-superusers cannot query other ecosystems")
    require_ecosystem_membership(user, header_ecosystem_id)
    return effective




def _capability_predicate(capability: str) -> Optional[Any]:
    """
    Convert a capability keyword to a SQLAlchemy predicate (ProviderModel.<flag> == True).
    Returns None for unknown capability strings.
    """
    cap = (capability or "").strip().lower()
    if not cap:
        return None

    if cap in ("function_calling", "tool_calling", "tools", "tool"):
        return ProviderModel.supports_function_calling == True  # noqa: E712
    if cap in ("vision", "image_analysis", "multimodal"):
        return ProviderModel.supports_vision == True  # noqa: E712
    if cap in ("image_generation", "text_to_image"):
        return ProviderModel.supports_image_generation == True  # noqa: E712
    if cap in ("audio_input", "audio_transcription", "stt"):
        return ProviderModel.supports_audio_input == True  # noqa: E712
    if cap in ("audio_output", "audio_generation", "tts"):
        return ProviderModel.supports_audio_output == True  # noqa: E712
    if cap in ("video_input", "video_analysis"):
        return ProviderModel.supports_video_input == True  # noqa: E712
    if cap in ("video_output", "video_generation"):
        return ProviderModel.supports_video_output == True  # noqa: E712
    if cap in ("streaming", "text_generation"):
        return ProviderModel.supports_streaming == True  # noqa: E712
    if cap in ("code_execution",):
        return ProviderModel.supports_code_execution == True  # noqa: E712
    if cap in ("web_browsing", "browser"):
        return ProviderModel.supports_web_browsing == True  # noqa: E712

    return None


def _apply_capabilities_filter(query, capabilities: List[str]):
    """
    Apply an ANY-of filter for the provided capability list.
    Unknown capability strings are ignored.
    """
    preds = [p for p in (_capability_predicate(c) for c in (capabilities or [])) if p is not None]
    if not preds:
        return query
    return query.filter(or_(*preds))


def _apply_capability_filter(query, capability: str):
    cap = (capability or "").strip().lower()
    if not cap:
        return query

    if cap in ("function_calling", "tool_calling", "tools"):
        return query.filter(ProviderModel.supports_function_calling == True)  # noqa: E712
    if cap in ("vision", "image_analysis", "multimodal"):
        return query.filter(ProviderModel.supports_vision == True)  # noqa: E712
    if cap in ("image_generation", "text_to_image"):
        return query.filter(ProviderModel.supports_image_generation == True)  # noqa: E712
    if cap in ("audio_input", "audio_transcription", "stt"):
        return query.filter(ProviderModel.supports_audio_input == True)  # noqa: E712
    if cap in ("audio_output", "audio_generation", "tts"):
        return query.filter(ProviderModel.supports_audio_output == True)  # noqa: E712
    if cap in ("video_input", "video_analysis"):
        return query.filter(ProviderModel.supports_video_input == True)  # noqa: E712
    if cap in ("video_output", "video_generation"):
        return query.filter(ProviderModel.supports_video_output == True)  # noqa: E712
    if cap in ("streaming", "text_generation"):
        return query.filter(ProviderModel.supports_streaming == True)  # noqa: E712
    if cap in ("code_execution",):
        return query.filter(ProviderModel.supports_code_execution == True)  # noqa: E712
    if cap in ("web_browsing", "browser"):
        return query.filter(ProviderModel.supports_web_browsing == True)  # noqa: E712

    # Unknown capability string: no filter (avoid silently excluding everything)
    return query


def _capability_predicate_for_search(search_term: str) -> Optional[Any]:
    """
    Map a free-text search term to a capability predicate when it matches a known capability keyword.
    Returns None when no capability predicate is applicable.
    """
    cap = (search_term or "").strip().lower()
    if not cap:
        return None

    if cap in ("function_calling", "tool_calling", "tools", "tool"):
        return ProviderModel.supports_function_calling == True  # noqa: E712
    if cap in ("vision", "multimodal", "image_analysis"):
        return ProviderModel.supports_vision == True  # noqa: E712
    if cap in ("image_generation", "text_to_image", "image"):
        return ProviderModel.supports_image_generation == True  # noqa: E712
    if cap in ("audio_input", "audio_transcription", "stt"):
        return ProviderModel.supports_audio_input == True  # noqa: E712
    if cap in ("audio_output", "audio_generation", "tts"):
        return ProviderModel.supports_audio_output == True  # noqa: E712
    if cap in ("video_input", "video_analysis"):
        return ProviderModel.supports_video_input == True  # noqa: E712
    if cap in ("video_output", "video_generation"):
        return ProviderModel.supports_video_output == True  # noqa: E712
    if cap in ("streaming",):
        return ProviderModel.supports_streaming == True  # noqa: E712
    if cap in ("code_execution",):
        return ProviderModel.supports_code_execution == True  # noqa: E712
    if cap in ("web_browsing", "browser"):
        return ProviderModel.supports_web_browsing == True  # noqa: E712

    return None


def _has_pricing_predicate() -> Any:
    return or_(
        ProviderModel.input_price_per_1m_tokens.isnot(None),
        ProviderModel.output_price_per_1m_tokens.isnot(None),
    )


def _missing_pricing_predicate() -> Any:
    return and_(
        ProviderModel.input_price_per_1m_tokens.is_(None),
        ProviderModel.output_price_per_1m_tokens.is_(None),
    )


def _io_types_for_model(model: ProviderModel) -> Tuple[List[str], List[str]]:
    """
    Derive I/O types for display/filtering based on capability flags.
    This is a UI-oriented normalization (not a provider contract).
    """
    input_types: List[str] = ["text"]
    output_types: List[str] = ["text"]

    if getattr(model, "supports_vision", False):
        if "image" not in input_types:
            input_types.append("image")
    if getattr(model, "supports_audio_input", False):
        if "audio" not in input_types:
            input_types.append("audio")
    if getattr(model, "supports_video_input", False):
        if "video" not in input_types:
            input_types.append("video")

    if getattr(model, "supports_image_generation", False):
        if "image" not in output_types:
            output_types.append("image")
    if getattr(model, "supports_audio_output", False):
        if "audio" not in output_types:
            output_types.append("audio")
    if getattr(model, "supports_video_output", False):
        if "video" not in output_types:
            output_types.append("video")

    return input_types, output_types


class InstallImageModelRequest(BaseModel):
    name: str


@router.post("/image-models/install")
def install_local_image_model(
    body: InstallImageModelRequest,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    ecosystem_id: Optional[int] = Query(None, description="Ecosystem context (superuser only; default = your ecosystem)"),
):
    """Pull a local image model onto the engine (the UI/served analog of
    `lf image models install`). Superuser-only, out-of-band, soft: returns
    {accepted, job_id?, reason?} immediately; the caller polls
    GET /image-models until the model appears installed.
    """
    if not user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Local image model management requires superuser privileges",
        )
    from modules.services.local_image_model_manager import LocalImageModelManager

    target = ecosystem_id or header_ecosystem_id
    return LocalImageModelManager(db, target).install(body.name)


@router.get("/image-models")
def list_local_image_models(
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    ecosystem_id: Optional[int] = Query(None, description="Ecosystem to inspect (superuser only; default = your ecosystem)"),
):
    """Browse LOCAL image models — installed + installable — for configuration.

    A superuser management view (it surfaces the engine's installable gallery,
    which implies installing software/weights). Read-only and strictly
    out-of-band: it never touches the inference path, circuit breaker, cost, or
    degradation, and SOFT-returns empty when no local engine is reachable
    (`applicable=false`) — so in cloud-image / prod deployments it's a graceful
    no-op, never an alarm. Pull/select happen via `lf image models install/use`.
    """
    if not user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Local image model management requires superuser privileges",
        )
    from modules.services.local_image_model_manager import LocalImageModelManager

    target = ecosystem_id or header_ecosystem_id
    return LocalImageModelManager(db, target).discover()


@router.get("/summary", response_model=ModelCatalogSummaryDTO)
def get_model_catalog_summary(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    last_verified_cutoff_days: int = Query(30, ge=1, le=365),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    cutoff = datetime.now(timezone.utc) - timedelta(days=last_verified_cutoff_days)

    if scope == "platform":
        base = db.query(ProviderModel).filter(ProviderModel.is_available == True)  # noqa: E712
        total = base.filter(ProviderModel.is_deprecated == False).count()  # noqa: E712
        priced = base.filter(ProviderModel.is_deprecated == False).filter(_has_pricing_predicate()).count()  # noqa: E712
        missing = base.filter(ProviderModel.is_deprecated == False).filter(_missing_pricing_predicate()).count()  # noqa: E712
        stale = base.filter(ProviderModel.is_deprecated == False).filter(
            or_(ProviderModel.last_verified.is_(None), ProviderModel.last_verified < cutoff)
        ).count()  # noqa: E712
        return ModelCatalogSummaryDTO(
            scope="platform",
            ecosystem_id=None,
            total_models=total,
            priced_models=priced,
            missing_pricing_models=missing,
            stale_verified_models=stale,
            last_verified_cutoff_days=last_verified_cutoff_days,
        )

    # ecosystem scope: count only models available in snapshots
    snap_q = db.query(ProviderModelSnapshot).filter(
        ProviderModelSnapshot.ecosystem_id == effective_ecosystem_id,
        ProviderModelSnapshot.is_available == True,  # noqa: E712
    )
    snapshots = snap_q.all()
    total = len(snapshots)

    # Join to catalog for pricing/verification checks
    priced = 0
    missing = 0
    stale = 0
    for s in snapshots:
        if not s.provider:
            continue
        catalog = None
        if s.model_name:
            catalog = db.query(ProviderModel).filter(
                ProviderModel.provider == s.provider,
                ProviderModel.model_name == s.model_name,
                ProviderModel.is_available == True,  # noqa: E712
                ProviderModel.is_deprecated == False,  # noqa: E712
            ).first()

        if not catalog:
            missing += 1
            stale += 1
            continue

        has_pricing = (catalog.input_price_per_1m_tokens is not None) or (catalog.output_price_per_1m_tokens is not None)
        if has_pricing:
            priced += 1
        else:
            missing += 1

        if catalog.last_verified is None or catalog.last_verified < cutoff:
            stale += 1

    return ModelCatalogSummaryDTO(
        scope="ecosystem",
        ecosystem_id=effective_ecosystem_id,
        total_models=total,
        priced_models=priced,
        missing_pricing_models=missing,
        stale_verified_models=stale,
        last_verified_cutoff_days=last_verified_cutoff_days,
    )


@router.get("/models", response_model=ModelCatalogListResponseDTO)
def list_model_catalog_models(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    provider: Optional[str] = Query(None),
    providers: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    capability: Optional[str] = Query(None),
    capabilities: Optional[str] = Query(None),
    has_pricing: Optional[bool] = Query(None),
    include_unavailable: bool = Query(False),
    include_deprecated: bool = Query(False),
    sort: str = Query("name_asc", pattern="^(name_asc|name_desc|price_asc|price_desc)$"),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    requested_providers = parse_csv_list(providers) or ([provider] if provider else [])
    requested_capabilities = parse_csv_list(capabilities) or ([capability] if capability else [])

    if scope == "platform":
        query = db.query(ProviderModel)
        if not include_unavailable:
            query = query.filter(ProviderModel.is_available == True)  # noqa: E712
        if not include_deprecated:
            query = query.filter(ProviderModel.is_deprecated == False)  # noqa: E712

        if requested_providers:
            query = query.filter(ProviderModel.provider.in_(requested_providers))
        if q:
            like = f"%{q}%"
            cap_pred = _capability_predicate_for_search(q)
            if cap_pred is not None:
                query = query.filter(or_(ProviderModel.model_name.ilike(like), ProviderModel.display_name.ilike(like), cap_pred))
            else:
                query = query.filter(or_(ProviderModel.model_name.ilike(like), ProviderModel.display_name.ilike(like)))

        if requested_capabilities:
            query = _apply_capabilities_filter(query, requested_capabilities)
        else:
            query = _apply_capability_filter(query, capability or "")

        if has_pricing is True:
            query = query.filter(_has_pricing_predicate())
        elif has_pricing is False:
            query = query.filter(_missing_pricing_predicate())

        total = query.count()
        # Sorting
        price_expr = func.coalesce(ProviderModel.input_price_per_1m_tokens, ProviderModel.output_price_per_1m_tokens)
        if sort == "price_asc":
            order = [price_expr.asc().nullslast(), ProviderModel.provider.asc(), ProviderModel.model_name.asc()]
        elif sort == "price_desc":
            order = [price_expr.desc().nullslast(), ProviderModel.provider.asc(), ProviderModel.model_name.asc()]
        elif sort == "name_desc":
            order = [ProviderModel.provider.desc(), ProviderModel.model_name.desc()]
        else:
            order = [ProviderModel.provider.asc(), ProviderModel.model_name.asc()]

        models = query.order_by(*order).offset(offset).limit(limit).all()

        items: List[ModelCatalogRowDTO] = []
        for m in models:
            input_types, output_types = _io_types_for_model(m)
            items.append(
                ModelCatalogRowDTO(
                    provider=m.provider,
                    model_name=m.model_name,
                    display_name=m.display_name,
                    is_available=bool(m.is_available),
                    is_deprecated=bool(m.is_deprecated),
                    is_beta=bool(m.is_beta),
                    context_window=m.context_window,
                    max_output_tokens=m.max_output_tokens,
                    capabilities=m.get_capability_list(),
                    input_types=input_types,
                    output_types=output_types,
                    pricing=ModelPricingDTO(
                        input_per_1m=float(m.input_price_per_1m_tokens) if m.input_price_per_1m_tokens is not None else None,
                        output_per_1m=float(m.output_price_per_1m_tokens) if m.output_price_per_1m_tokens is not None else None,
                        currency=m.currency or "USD",
                    ),
                    last_verified=m.last_verified.isoformat() if m.last_verified else None,
                    verified_by=m.verified_by,
                )
            )

        return ModelCatalogListResponseDTO(items=items, total=total)

    # ecosystem scope: join snapshots to catalog when possible
    snap_q = db.query(ProviderModelSnapshot).filter(
        ProviderModelSnapshot.ecosystem_id == effective_ecosystem_id,
    )
    if not include_unavailable:
        snap_q = snap_q.filter(ProviderModelSnapshot.is_available == True)  # noqa: E712
    if requested_providers:
        snap_q = snap_q.filter(ProviderModelSnapshot.provider.in_(requested_providers))
    if q:
        like = f"%{q}%"
        snap_q = snap_q.filter(or_(ProviderModelSnapshot.model_name.ilike(like), ProviderModelSnapshot.model_id.ilike(like)))

    # We'll apply filters and sort in Python after enriching with catalog data.
    # To keep this bounded, fetch up to a reasonable cap.
    snapshots = snap_q.order_by(ProviderModelSnapshot.model_name.asc().nullslast()).limit(2000).all()

    items: List[ModelCatalogRowDTO] = []
    for s in snapshots:
        # Attempt to join catalog by provider/model_name
        catalog: Optional[ProviderModel] = None
        if s.model_name:
            catalog_q = db.query(ProviderModel).filter(
                ProviderModel.provider == s.provider,
                ProviderModel.model_name == s.model_name,
            )
            if not include_unavailable:
                catalog_q = catalog_q.filter(ProviderModel.is_available == True)  # noqa: E712
            if not include_deprecated:
                catalog_q = catalog_q.filter(ProviderModel.is_deprecated == False)  # noqa: E712
            catalog = catalog_q.first()

        # Apply pricing/capability filters at catalog level when possible
        if has_pricing is not None or requested_capabilities or capability:
            if not catalog:
                # If filters are requested but we have no catalog, treat as missing pricing and unknown capabilities.
                if has_pricing is True:
                    continue
                if requested_capabilities or capability:
                    continue
            else:
                if has_pricing is True and (catalog.input_price_per_1m_tokens is None and catalog.output_price_per_1m_tokens is None):
                    continue
                if has_pricing is False and (catalog.input_price_per_1m_tokens is not None or catalog.output_price_per_1m_tokens is not None):
                    continue

                cap_query = db.query(ProviderModel).filter(ProviderModel.id == catalog.id)
                if requested_capabilities:
                    cap_query = _apply_capabilities_filter(cap_query, requested_capabilities)
                else:
                    cap_query = _apply_capability_filter(cap_query, capability or "")
                if cap_query.count() == 0:
                    continue

        display_name = (catalog.display_name if catalog and catalog.display_name else None) or s.model_name or s.model_id
        model_name_value = (catalog.model_name if catalog else None) or s.model_name or s.model_id
        capabilities = catalog.get_capability_list() if catalog else []
        input_types, output_types = _io_types_for_model(catalog) if catalog else (["text"], ["text"])

        items.append(
            ModelCatalogRowDTO(
                provider=s.provider,
                model_name=model_name_value,
                display_name=display_name,
                is_available=bool(catalog.is_available) if catalog else True,
                is_deprecated=bool(catalog.is_deprecated) if catalog else False,
                is_beta=bool(catalog.is_beta) if catalog else False,
                context_window=catalog.context_window if catalog else None,
                max_output_tokens=catalog.max_output_tokens if catalog else None,
                capabilities=capabilities,
                input_types=input_types,
                output_types=output_types,
                pricing=ModelPricingDTO(
                    input_per_1m=float(catalog.input_price_per_1m_tokens) if catalog and catalog.input_price_per_1m_tokens is not None else None,
                    output_per_1m=float(catalog.output_price_per_1m_tokens) if catalog and catalog.output_price_per_1m_tokens is not None else None,
                    currency=(catalog.currency if catalog and catalog.currency else "USD"),
                ),
                last_verified=catalog.last_verified.isoformat() if catalog and catalog.last_verified else None,
                verified_by=catalog.verified_by if catalog else None,
                availability=ModelAvailabilityDTO(
                    is_available=bool(s.is_available),
                    last_seen_at=s.last_seen_at.isoformat() if s.last_seen_at else None,
                    last_discovered_at=s.last_discovered_at.isoformat() if s.last_discovered_at else None,
                    source=s.source,
                    last_error=s.last_error,
                ),
            )
        )

    # Sort + paginate (post-filtered)
    def _price_value(row: ModelCatalogRowDTO) -> Optional[float]:
        try:
            return row.pricing.input_per_1m if row.pricing.input_per_1m is not None else row.pricing.output_per_1m
        except Exception:
            return None

    if sort in ("price_asc", "price_desc"):
        reverse = sort == "price_desc"
        items.sort(key=lambda r: ( _price_value(r) is None, _price_value(r) if _price_value(r) is not None else 0.0), reverse=reverse)
    elif sort == "name_desc":
        items.sort(key=lambda r: (r.provider or "", r.model_name or ""), reverse=True)
    else:
        items.sort(key=lambda r: (r.provider or "", r.model_name or ""))

    total = len(items)
    paged = items[offset : offset + limit]
    return ModelCatalogListResponseDTO(items=paged, total=total)


@router.get("/filters", response_model=ModelCatalogFiltersDTO)
def get_model_catalog_filters(
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    include_unavailable: bool = Query(False),
    include_deprecated: bool = Query(False),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Return dropdown-ready filter options for the model catalog UI.
    This is intentionally lightweight and avoids sending full model lists.
    """
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    providers_list: List[str] = []

    if scope == "platform":
        base = db.query(ProviderModel)
        if not include_unavailable:
            base = base.filter(ProviderModel.is_available == True)  # noqa: E712
        if not include_deprecated:
            base = base.filter(ProviderModel.is_deprecated == False)  # noqa: E712
        providers_list = [p[0] for p in base.with_entities(ProviderModel.provider).distinct().order_by(ProviderModel.provider.asc()).all()]

        agg = base.with_entities(
            func.sum(case((ProviderModel.supports_function_calling == True, 1), else_=0)).label("tool_calling"),  # noqa: E712
            func.sum(case((ProviderModel.supports_vision == True, 1), else_=0)).label("vision"),  # noqa: E712
            func.sum(case((ProviderModel.supports_image_generation == True, 1), else_=0)).label("image_generation"),  # noqa: E712
            func.sum(case((ProviderModel.supports_audio_input == True, 1), else_=0)).label("audio_input"),  # noqa: E712
            func.sum(case((ProviderModel.supports_audio_output == True, 1), else_=0)).label("audio_output"),  # noqa: E712
            func.sum(case((ProviderModel.supports_video_input == True, 1), else_=0)).label("video_input"),  # noqa: E712
            func.sum(case((ProviderModel.supports_video_output == True, 1), else_=0)).label("video_output"),  # noqa: E712
            func.sum(case((ProviderModel.supports_streaming == True, 1), else_=0)).label("streaming"),  # noqa: E712
            func.sum(case((ProviderModel.supports_code_execution == True, 1), else_=0)).label("code_execution"),  # noqa: E712
            func.sum(case((ProviderModel.supports_web_browsing == True, 1), else_=0)).label("web_browsing"),  # noqa: E712
        ).first()

        counts = {
            "tool_calling": int(agg.tool_calling or 0),
            "vision": int(agg.vision or 0),
            "image_generation": int(agg.image_generation or 0),
            "audio_input": int(agg.audio_input or 0),
            "audio_output": int(agg.audio_output or 0),
            "video_input": int(agg.video_input or 0),
            "video_output": int(agg.video_output or 0),
            "streaming": int(agg.streaming or 0),
            "code_execution": int(agg.code_execution or 0),
            "web_browsing": int(agg.web_browsing or 0),
        }
    else:
        snap = db.query(ProviderModelSnapshot).filter(ProviderModelSnapshot.ecosystem_id == effective_ecosystem_id)
        if not include_unavailable:
            snap = snap.filter(ProviderModelSnapshot.is_available == True)  # noqa: E712
        providers_list = [
            p[0]
            for p in snap.with_entities(ProviderModelSnapshot.provider)
            .distinct()
            .order_by(ProviderModelSnapshot.provider.asc())
            .all()
        ]

        # Capability counts require catalog join (snapshots don't store capability flags).
        joined = (
            db.query(ProviderModel)
            .join(
                ProviderModelSnapshot,
                and_(
                    ProviderModelSnapshot.ecosystem_id == effective_ecosystem_id,
                    ProviderModelSnapshot.provider == ProviderModel.provider,
                    ProviderModelSnapshot.model_name == ProviderModel.model_name,
                ),
            )
        )
        if not include_unavailable:
            joined = joined.filter(ProviderModelSnapshot.is_available == True)  # noqa: E712
        if not include_deprecated:
            joined = joined.filter(ProviderModel.is_deprecated == False)  # noqa: E712

        agg = joined.with_entities(
            func.sum(case((ProviderModel.supports_function_calling == True, 1), else_=0)).label("tool_calling"),  # noqa: E712
            func.sum(case((ProviderModel.supports_vision == True, 1), else_=0)).label("vision"),  # noqa: E712
            func.sum(case((ProviderModel.supports_image_generation == True, 1), else_=0)).label("image_generation"),  # noqa: E712
            func.sum(case((ProviderModel.supports_audio_input == True, 1), else_=0)).label("audio_input"),  # noqa: E712
            func.sum(case((ProviderModel.supports_audio_output == True, 1), else_=0)).label("audio_output"),  # noqa: E712
            func.sum(case((ProviderModel.supports_video_input == True, 1), else_=0)).label("video_input"),  # noqa: E712
            func.sum(case((ProviderModel.supports_video_output == True, 1), else_=0)).label("video_output"),  # noqa: E712
            func.sum(case((ProviderModel.supports_streaming == True, 1), else_=0)).label("streaming"),  # noqa: E712
            func.sum(case((ProviderModel.supports_code_execution == True, 1), else_=0)).label("code_execution"),  # noqa: E712
            func.sum(case((ProviderModel.supports_web_browsing == True, 1), else_=0)).label("web_browsing"),  # noqa: E712
        ).first()

        counts = {
            "tool_calling": int(agg.tool_calling or 0),
            "vision": int(agg.vision or 0),
            "image_generation": int(agg.image_generation or 0),
            "audio_input": int(agg.audio_input or 0),
            "audio_output": int(agg.audio_output or 0),
            "video_input": int(agg.video_input or 0),
            "video_output": int(agg.video_output or 0),
            "streaming": int(agg.streaming or 0),
            "code_execution": int(agg.code_execution or 0),
            "web_browsing": int(agg.web_browsing or 0),
        }

    capability_options: List[ModelCatalogCapabilityOptionDTO] = [
        ModelCatalogCapabilityOptionDTO(
            key="tool_calling",
            label="Tool calling",
            group="Tools",
            description="Structured tool/function calls",
            count=counts.get("tool_calling", 0),
        ),
        ModelCatalogCapabilityOptionDTO(
            key="vision",
            label="Vision",
            group="Modalities",
            description="Image understanding / multimodal input",
            count=counts.get("vision", 0),
        ),
        ModelCatalogCapabilityOptionDTO(
            key="image_generation",
            label="Image generation",
            group="Modalities",
            description="Generate images from prompts",
            count=counts.get("image_generation", 0),
        ),
        ModelCatalogCapabilityOptionDTO(
            key="audio_input",
            label="Audio input",
            group="Modalities",
            description="Speech-to-text / audio understanding",
            count=counts.get("audio_input", 0),
        ),
        ModelCatalogCapabilityOptionDTO(
            key="audio_output",
            label="Audio output",
            group="Modalities",
            description="Text-to-speech / audio generation",
            count=counts.get("audio_output", 0),
        ),
        ModelCatalogCapabilityOptionDTO(
            key="video_input",
            label="Video input",
            group="Modalities",
            description="Video understanding / analysis",
            count=counts.get("video_input", 0),
        ),
        ModelCatalogCapabilityOptionDTO(
            key="video_output",
            label="Video output",
            group="Modalities",
            description="Video generation",
            count=counts.get("video_output", 0),
        ),
        ModelCatalogCapabilityOptionDTO(
            key="streaming",
            label="Streaming",
            group="Core",
            description="Incremental token output",
            count=counts.get("streaming", 0),
        ),
        ModelCatalogCapabilityOptionDTO(
            key="code_execution",
            label="Code execution",
            group="Execution",
            description="Run code in a sandboxed environment",
            count=counts.get("code_execution", 0),
        ),
        ModelCatalogCapabilityOptionDTO(
            key="web_browsing",
            label="Web browsing",
            group="Tools",
            description="Browser-based retrieval / navigation",
            count=counts.get("web_browsing", 0),
        ),
    ]

    # Hide capabilities that are entirely absent in the current scope (keeps UI tight).
    capability_options = [c for c in capability_options if (c.count or 0) > 0]

    return ModelCatalogFiltersDTO(
        providers=providers_list,
        capabilities=capability_options,
    )


@router.get("/models/{provider}/{model_name}", response_model=ModelCatalogDetailDTO)
def get_model_catalog_detail(
    provider: str,
    model_name: str,
    scope: str = Query("ecosystem", pattern="^(platform|ecosystem)$"),
    ecosystem_id: Optional[int] = Query(None),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    effective_ecosystem_id = _require_scope_access(
        scope=scope,
        requested_ecosystem_id=ecosystem_id,
        header_ecosystem_id=header_ecosystem_id,
        user=user,
    )

    model = db.query(ProviderModel).filter(
        ProviderModel.provider == provider,
        ProviderModel.model_name == model_name,
    ).first()
    if not model:
        raise HTTPException(status_code=404, detail="Model not found in catalog")

    availability: Optional[Dict[str, Any]] = None
    if scope == "ecosystem":
        snap = db.query(ProviderModelSnapshot).filter(
            ProviderModelSnapshot.ecosystem_id == effective_ecosystem_id,
            ProviderModelSnapshot.provider == provider,
            or_(
                ProviderModelSnapshot.model_name == model_name,
                ProviderModelSnapshot.model_id == (f"{provider}/{model_name}" if "/" not in model_name else model_name),
            ),
        ).first()
        if snap:
            availability = {
                "is_available": bool(snap.is_available),
                "last_seen_at": snap.last_seen_at.isoformat() if snap.last_seen_at else None,
                "last_discovered_at": snap.last_discovered_at.isoformat() if snap.last_discovered_at else None,
                "source": snap.source,
                "last_error": snap.last_error,
            }

    # Prefer pricing dict shape used by existing UI (input/output per 1M tokens)
    pricing: Dict[str, Any] = {
        "input_per_1m": float(model.input_price_per_1m_tokens) if model.input_price_per_1m_tokens is not None else None,
        "output_per_1m": float(model.output_price_per_1m_tokens) if model.output_price_per_1m_tokens is not None else None,
        "currency": model.currency or "USD",
    }

    return ModelCatalogDetailDTO(
        provider=model.provider,
        model_name=model.model_name,
        model_id=model.model_id,
        display_name=model.display_name,
        description=model.description,
        is_available=bool(model.is_available),
        is_deprecated=bool(model.is_deprecated),
        is_beta=bool(model.is_beta),
        is_preview=bool(model.is_preview),
        context_window=model.context_window,
        max_output_tokens=model.max_output_tokens,
        pricing=pricing,
        currency=model.currency,
        data_source=model.data_source,
        verification_url=model.verification_url,
        verification_method=model.verification_method,
        last_verified=model.last_verified.isoformat() if model.last_verified else None,
        verified_by=model.verified_by,
        confidence_score=model.confidence_score,
        capabilities=model.get_capability_list(),
        availability=availability,
    )


@router.get("/models/{provider}/{model_name}/history", response_model=ModelCatalogHistoryResponseDTO)
def get_model_catalog_history(
    provider: str,
    model_name: str,
    days: int = Query(90, ge=1, le=3650),
    header_ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    # history is global catalog metadata; allow superusers only for now (control plane)
    if not user.is_superuser:
        require_ecosystem_membership(user, header_ecosystem_id)

    model = db.query(ProviderModel).filter(
        ProviderModel.provider == provider,
        ProviderModel.model_name == model_name,
    ).first()
    if not model:
        raise HTTPException(status_code=404, detail="Model not found in catalog")

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    changes = db.query(ProviderModelCapabilityHistory).filter(
        ProviderModelCapabilityHistory.model_id == model.id,
        ProviderModelCapabilityHistory.changed_at >= cutoff,
    ).order_by(ProviderModelCapabilityHistory.changed_at.desc()).all()

    items: List[Dict[str, Any]] = []
    for c in changes:
        items.append(
            {
                "field_name": c.field_name,
                "old_value": c.old_value,
                "new_value": c.new_value,
                "change_reason": c.change_reason,
                "data_source": c.data_source,
                "verification_url": c.verification_url,
                "changed_by": c.changed_by,
                "change_method": c.change_method,
                "changed_at": c.changed_at.isoformat() if c.changed_at else None,
                "change_metadata": c.change_metadata,
            }
        )

    return ModelCatalogHistoryResponseDTO(items=items)


