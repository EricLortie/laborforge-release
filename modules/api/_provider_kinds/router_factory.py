"""
Router factory for integration provider kinds.

``make_provider_router(config)`` returns a fully-wired FastAPI
``APIRouter`` that implements the CRUD + (optional) OAuth + (optional)
watch + (optional) test-connection surface that every integration
provider kind needs.

The factory is a closure-heavy function that captures the kind's config
once and returns a router whose endpoints reference the closed-over
config. This keeps the endpoint code byte-equal across kinds without
runtime dispatch.

This PR (the foundation) does NOT migrate any existing router onto the
factory. PR 2+ will. The factory's contracts are exercised by the unit
tests in ``tests/unit/api/test_provider_router_factory.py``.
"""

# NOTE: deliberately NOT using `from __future__ import annotations`.
# This factory annotates endpoint bodies with closure-LOCAL Pydantic classes
# (`payload: CreateSchema`, where CreateSchema = config.create_schema_cls). Under
# future-annotations those become string forward-refs that FastAPI resolves
# against the function's module globals only — where the closure locals don't
# exist — leaving an unbuilt TypeAdapter that crashed /openapi.json (500) and
# degraded body validation. Eager annotation evaluation binds the real classes.
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from modules.api._provider_kinds.enablement import require_kind_enabled
from modules.api._provider_kinds.kind_config import (
    AdminPolicy,
    ExtraEndpoint,
    ProviderKindConfig,
)
from modules.api._provider_kinds.policy_helpers import (
    mask_sensitive_config,
    require_admin_or_superuser,
)

logger = logging.getLogger(__name__)


def make_provider_router(config: ProviderKindConfig) -> APIRouter:
    """Mint a FastAPI router for the given integration provider kind.

    The returned router has all CRUD endpoints (``GET /``, ``POST /``,
    ``GET /{id}``, ``PUT /{id}``, ``DELETE /{id}``), plus the OAuth /
    watch / test endpoint groups the config opts into, plus any
    ``extra_endpoints`` declared in the config.

    The router is unmounted — the caller is responsible for
    ``app.include_router(router, prefix="/api")`` or equivalent. The
    router's own prefix is set from ``config.route_prefix``.

    Args:
        config: the kind's complete description.

    Returns:
        An ``APIRouter`` instance ready to mount.
    """
    router = APIRouter(prefix=config.route_prefix, tags=[config.tag])

    _mount_crud_endpoints(router, config)

    if config.supports_oauth:
        _mount_oauth_endpoints(router, config)

    if config.supports_watch:
        _mount_watch_endpoints(router, config)

    if config.supports_test_connection:
        _mount_test_endpoint(router, config)

    for extra in config.extra_endpoints:
        _mount_extra_endpoint(router, extra)

    return router


# ──────────────────────────────────────────────────────────────────────
# Internal: CRUD
# ──────────────────────────────────────────────────────────────────────


def _mount_crud_endpoints(router: APIRouter, config: ProviderKindConfig) -> None:
    """Mount the five-endpoint CRUD surface."""
    from modules.api.agents import get_current_ecosystem_id
    from modules.api.auth import current_active_user
    from modules.api._provider_helpers import sync_provider_auth_notifications
    from modules.database import get_db
    from modules.models import User

    Model = config.model_cls
    ReadSchema = config.read_schema_cls
    CreateSchema = config.create_schema_cls
    UpdateSchema = config.update_schema_cls

    def _serialize(provider: Any, db: Session, ecosystem_id: int) -> Any:
        """Translate an ORM row into the kind's Read schema.

        The standard envelope reads the columns the schema declares
        directly off the ORM row. If the kind declares an
        ``extra_serializer``, its returned dict is merged on top.

        Sensitive-field masking is applied to ``provider_config``.

        For fields where the ORM returns ``None`` but the schema
        declares a default, the default is preferred — this lets
        kinds with non-Optional fields that have fallback defaults
        (e.g. email's ``watch_status: str = "unconfigured"``) work
        without every kind having to overlay every default in its
        extras serializer.
        """
        raw = {}
        for field_name, field_info in ReadSchema.model_fields.items():
            value = getattr(provider, field_name, None)
            if value is None and not field_info.is_required():
                # Let Pydantic apply the schema's default rather than
                # writing an explicit None that would override it.
                continue
            raw[field_name] = value

        if "provider_config" in raw:
            raw["provider_config"] = mask_sensitive_config(
                raw["provider_config"],
                config.sensitive_fields,
            )

        if config.extra_serializer is not None:
            raw.update(config.extra_serializer(provider, db, ecosystem_id))

        return ReadSchema(**raw)

    def _enforce_policy(user: User, ecosystem_id: int, db: Session) -> Any:
        # Per-tenant kind enablement gate runs FIRST so a disabled-kind
        # caller gets a 404 (no surface here) rather than a 403
        # (you're not allowed to use the surface). This avoids leaking
        # which kinds an ecosystem has access to via permission errors.
        require_kind_enabled(db, ecosystem_id, config.kind)
        return require_admin_or_superuser(
            user=user,
            ecosystem_id=ecosystem_id,
            db=db,
            policy=config.admin_policy,
            detail_strict=(
                f"Only ecosystem administrators can manage {config.display_name} providers"
            ),
        )

    def _get_or_404(provider_id: int, ecosystem_id: int, db: Session) -> Any:
        provider = (
            db.query(Model)
            .filter(Model.id == provider_id, Model.ecosystem_id == ecosystem_id)
            .first()
        )
        if not provider:
            raise HTTPException(
                status_code=404,
                detail=f"{config.display_name} provider not found",
            )
        return provider

    # ─── GET / ────────────────────────────────────────────────────────
    @router.get("", response_model=list[ReadSchema])
    async def list_providers(
        db: Session = Depends(get_db),
        ecosystem_id: int = Depends(get_current_ecosystem_id),
        user: User = Depends(current_active_user),
    ):
        _enforce_policy(user, ecosystem_id, db)
        providers = (
            db.query(Model)
            .filter(Model.ecosystem_id == ecosystem_id)
            .order_by(Model.is_default.desc(), Model.created_at)
            .all()
        )
        if config.on_list is not None:
            for p in providers:
                config.on_list(p, db)
        for p in providers:
            sync_provider_auth_notifications(p, db, config.kind)
        db.commit()
        for p in providers:
            db.refresh(p)
        return [_serialize(p, db, ecosystem_id) for p in providers]

    # ─── POST / ───────────────────────────────────────────────────────
    @router.post("", response_model=ReadSchema, status_code=status.HTTP_201_CREATED)
    async def create_provider(
        payload: CreateSchema,
        db: Session = Depends(get_db),
        ecosystem_id: int = Depends(get_current_ecosystem_id),
        user: User = Depends(current_active_user),
    ):
        _enforce_policy(user, ecosystem_id, db)

        # If setting as default, demote any existing default.
        if getattr(payload, "is_default", False):
            existing = (
                db.query(Model)
                .filter(
                    Model.ecosystem_id == ecosystem_id,
                    Model.is_default.is_(True),
                )
                .all()
            )
            for prev in existing:
                prev.is_default = False

        # Resolve initial oauth_status (kinds with resolvers can override).
        initial_oauth_status = "needs_auth" if config.supports_oauth else "not_required"
        if config.oauth_status_resolver is not None:
            initial_oauth_status = config.oauth_status_resolver(
                getattr(payload, "provider_name", None),
                getattr(payload, "provider_config", {}) or {},
                initial_oauth_status,
            )

        new_provider = Model(
            ecosystem_id=ecosystem_id,
            oauth_status=initial_oauth_status,
            **payload.model_dump(exclude_unset=True),
        )

        # Pre-persist hook: kinds can set derived fields here (e.g.
        # calendar's display_name = provider_name.replace("_", " ").title()).
        if config.pre_create is not None:
            config.pre_create(new_provider, payload, db)

        db.add(new_provider)
        db.commit()
        db.refresh(new_provider)

        if config.on_create is not None:
            config.on_create(new_provider, db)
        sync_provider_auth_notifications(new_provider, db, config.kind)
        db.commit()
        db.refresh(new_provider)

        logger.info(
            "%s provider created: %s (ID=%s, ecosystem=%s)",
            config.display_name,
            getattr(new_provider, "provider_name", "<unknown>"),
            new_provider.id,
            ecosystem_id,
        )
        return _serialize(new_provider, db, ecosystem_id)

    # ─── GET /{id} ────────────────────────────────────────────────────
    @router.get("/{provider_id}", response_model=ReadSchema)
    async def get_provider(
        provider_id: int,
        db: Session = Depends(get_db),
        ecosystem_id: int = Depends(get_current_ecosystem_id),
        user: User = Depends(current_active_user),
    ):
        _enforce_policy(user, ecosystem_id, db)
        provider = _get_or_404(provider_id, ecosystem_id, db)
        if config.on_list is not None:
            config.on_list(provider, db)
        sync_provider_auth_notifications(provider, db, config.kind)
        db.commit()
        db.refresh(provider)
        return _serialize(provider, db, ecosystem_id)

    # ─── PUT /{id} ────────────────────────────────────────────────────
    @router.put("/{provider_id}", response_model=ReadSchema)
    async def update_provider(
        provider_id: int,
        payload: UpdateSchema,
        db: Session = Depends(get_db),
        ecosystem_id: int = Depends(get_current_ecosystem_id),
        user: User = Depends(current_active_user),
    ):
        _enforce_policy(user, ecosystem_id, db)
        provider = _get_or_404(provider_id, ecosystem_id, db)

        # Demote existing default if this update promotes a different
        # row.
        if getattr(payload, "is_default", None) and not provider.is_default:
            existing = (
                db.query(Model)
                .filter(
                    Model.ecosystem_id == ecosystem_id,
                    Model.is_default.is_(True),
                    Model.id != provider_id,
                )
                .all()
            )
            for prev in existing:
                prev.is_default = False

        update_data = payload.model_dump(exclude_unset=True)
        for fname, fvalue in update_data.items():
            setattr(provider, fname, fvalue)

        # Pre-commit hook: kinds can derive fields from the freshly
        # applied payload here (e.g. calendar recomputes display_name
        # when provider_name changes).
        if config.pre_update is not None:
            config.pre_update(provider, payload, db)

        if config.on_update is not None:
            config.on_update(provider, db)
        db.commit()
        db.refresh(provider)
        return _serialize(provider, db, ecosystem_id)

    # ─── DELETE /{id} ─────────────────────────────────────────────────
    @router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_provider(
        provider_id: int,
        db: Session = Depends(get_db),
        ecosystem_id: int = Depends(get_current_ecosystem_id),
        user: User = Depends(current_active_user),
    ):
        _enforce_policy(user, ecosystem_id, db)
        provider = _get_or_404(provider_id, ecosystem_id, db)

        # If deleting default, optionally promote another arbitrary
        # provider. Kinds that support agent-specific bindings (e.g.
        # communication) explicitly opt out via
        # promote_successor_on_default_delete=False.
        if provider.is_default and config.promote_successor_on_default_delete:
            successor = (
                db.query(Model)
                .filter(
                    Model.ecosystem_id == ecosystem_id,
                    Model.id != provider_id,
                )
                .first()
            )
            if successor:
                successor.is_default = True

        if config.on_delete is not None:
            config.on_delete(provider, db)

        from modules.services.agent_oauth_notification_service import (
            AgentOAuthNotificationService,
        )

        AgentOAuthNotificationService(
            db, ecosystem_id
        ).cleanup_provider_oauth_notifications(
            provider_type=config.kind,
            provider_id=int(provider.id),
        )

        db.delete(provider)
        db.commit()
        return None


# ──────────────────────────────────────────────────────────────────────
# Internal: OAuth (kind opts in via supports_oauth)
# ──────────────────────────────────────────────────────────────────────


def _mount_oauth_endpoints(router: APIRouter, config: ProviderKindConfig) -> None:
    """Mount the four-endpoint OAuth dance.

    These delegate to ``IntegrationOAuthService`` and
    ``get_oauth_config`` from the existing oauth service module — no
    new OAuth logic is introduced.
    """
    from modules.api.agents import get_current_ecosystem_id
    from modules.api.auth import current_active_user
    from modules.database import get_db
    from modules.models import User

    Model = config.model_cls

    def _enforce_policy(user: User, ecosystem_id: int, db: Session) -> Any:
        # Per-tenant kind enablement gate runs FIRST so a disabled-kind
        # caller gets a 404 (no surface here) rather than a 403.
        require_kind_enabled(db, ecosystem_id, config.kind)
        return require_admin_or_superuser(
            user=user,
            ecosystem_id=ecosystem_id,
            db=db,
            policy=config.admin_policy,
            detail_strict=(
                f"Only ecosystem administrators can manage {config.display_name} providers"
            ),
        )

    def _get_or_404(provider_id: int, ecosystem_id: int, db: Session) -> Any:
        provider = (
            db.query(Model)
            .filter(Model.id == provider_id, Model.ecosystem_id == ecosystem_id)
            .first()
        )
        if not provider:
            raise HTTPException(
                status_code=404,
                detail=f"{config.display_name} provider not found",
            )
        return provider

    @router.get("/{provider_id}/oauth/url")
    async def get_oauth_url(
        provider_id: int,
        redirect_uri: str = Query(..., description="OAuth callback URI"),
        db: Session = Depends(get_db),
        ecosystem_id: int = Depends(get_current_ecosystem_id),
        user: User = Depends(current_active_user),
    ):
        _enforce_policy(user, ecosystem_id, db)
        provider = _get_or_404(provider_id, ecosystem_id, db)

        from modules.services.integration_oauth_service import (
            IntegrationOAuthService,
            get_oauth_config,
        )

        oauth_config = get_oauth_config(provider.provider_name)
        if not oauth_config:
            raise HTTPException(
                status_code=400,
                detail=f"Provider {provider.provider_name!r} does not support OAuth",
            )

        oauth_service = IntegrationOAuthService(db, ecosystem_id)
        auth_url, state = await oauth_service.get_authorization_url(
            provider_name=provider.provider_name,
            redirect_uri=redirect_uri,
            provider_id=provider_id,
        )

        return {
            "provider_name": provider.provider_name,
            "authorization_url": auth_url,
            "state": state,
        }

    @router.post("/{provider_id}/oauth/callback")
    async def oauth_callback(
        provider_id: int,
        code: str = Query(..., description="OAuth authorization code"),
        redirect_uri: str = Query(..., description="OAuth redirect URI"),
        state: str = Query(..., description="OAuth state (CSRF protection)"),
        db: Session = Depends(get_db),
        ecosystem_id: int = Depends(get_current_ecosystem_id),
        user: User = Depends(current_active_user),
    ):
        _enforce_policy(user, ecosystem_id, db)
        provider = _get_or_404(provider_id, ecosystem_id, db)

        from modules.api._provider_helpers import sync_provider_auth_notifications
        from modules.services.integration_oauth_service import IntegrationOAuthService

        oauth_service = IntegrationOAuthService(db, ecosystem_id)
        result = await oauth_service.exchange_code(
            provider_name=provider.provider_name,
            code=code,
            redirect_uri=redirect_uri,
            provider_id=provider_id,
            user_id=user.id,
            state=state,
        )

        # Calendar-style watch sync — delegated to the kind's on_update hook
        # if it declared one. Generic kinds skip this branch.
        if config.on_update is not None:
            config.on_update(provider, db)
        sync_provider_auth_notifications(provider, db, config.kind)

        db.commit()
        db.refresh(provider)
        return {
            "success": True,
            "provider_name": provider.provider_name,
            "provider_id": provider_id,
            "oauth_status": "authenticated",
            **result,
        }

    @router.post("/{provider_id}/oauth/refresh")
    async def refresh_oauth_token(
        provider_id: int,
        db: Session = Depends(get_db),
        ecosystem_id: int = Depends(get_current_ecosystem_id),
        user: User = Depends(current_active_user),
    ):
        _enforce_policy(user, ecosystem_id, db)
        provider = _get_or_404(provider_id, ecosystem_id, db)

        from modules.services.integration_oauth_service import IntegrationOAuthService

        oauth_service = IntegrationOAuthService(db, ecosystem_id)
        result = await oauth_service.refresh_token(
            provider_name=provider.provider_name,
            provider_id=provider_id,
        )
        db.commit()
        db.refresh(provider)
        return {"success": True, "provider_id": provider_id, **result}

    @router.delete("/{provider_id}/oauth")
    async def disconnect_oauth(
        provider_id: int,
        db: Session = Depends(get_db),
        ecosystem_id: int = Depends(get_current_ecosystem_id),
        user: User = Depends(current_active_user),
    ):
        _enforce_policy(user, ecosystem_id, db)
        provider = _get_or_404(provider_id, ecosystem_id, db)

        from modules.services.integration_oauth_service import IntegrationOAuthService

        oauth_service = IntegrationOAuthService(db, ecosystem_id)
        await oauth_service.revoke_token(
            provider_name=provider.provider_name,
            provider_id=provider_id,
        )
        provider.oauth_status = "needs_auth"

        # Kind-specific cleanup (calendar clears sync_enabled / sync_error
        # / last_sync_at + re-syncs the watch). Other kinds skip this
        # branch.
        if config.on_oauth_disconnect is not None:
            config.on_oauth_disconnect(provider, db)

        db.commit()
        return {
            "success": True,
            "provider_id": provider_id,
            "oauth_status": "needs_auth",
            "message": "OAuth disconnected",
        }


# ──────────────────────────────────────────────────────────────────────
# Internal: watch (kind opts in via supports_watch)
# ──────────────────────────────────────────────────────────────────────


def _mount_watch_endpoints(router: APIRouter, config: ProviderKindConfig) -> None:
    """Mount the watch lifecycle endpoints.

    These delegate to ``WatchSubscriptionService``. The kind opts in
    by setting ``supports_watch=True``; the actual watch-ensure logic
    is handled by ``WatchSubscriptionService`` keyed on ``config.kind``.
    """
    from modules.api.agents import get_current_ecosystem_id
    from modules.api.auth import current_active_user
    from modules.database import get_db
    from modules.models import User

    Model = config.model_cls

    def _enforce_policy(user: User, ecosystem_id: int, db: Session) -> Any:
        # Per-tenant kind enablement gate runs FIRST (see CRUD section).
        require_kind_enabled(db, ecosystem_id, config.kind)
        return require_admin_or_superuser(
            user=user,
            ecosystem_id=ecosystem_id,
            db=db,
            policy=config.admin_policy,
        )

    def _get_or_404(provider_id: int, ecosystem_id: int, db: Session) -> Any:
        provider = (
            db.query(Model)
            .filter(Model.id == provider_id, Model.ecosystem_id == ecosystem_id)
            .first()
        )
        if not provider:
            raise HTTPException(
                status_code=404,
                detail=f"{config.display_name} provider not found",
            )
        return provider

    @router.post("/{provider_id}/watch/ensure")
    async def ensure_watch(
        provider_id: int,
        db: Session = Depends(get_db),
        ecosystem_id: int = Depends(get_current_ecosystem_id),
        user: User = Depends(current_active_user),
    ):
        _enforce_policy(user, ecosystem_id, db)
        provider = _get_or_404(provider_id, ecosystem_id, db)
        if config.on_update is not None:
            # The kind's on_update hook is responsible for calling
            # WatchSubscriptionService.ensure_*_provider_watch.
            config.on_update(provider, db)
        db.commit()
        return {"success": True, "provider_id": provider_id}

    @router.delete("/{provider_id}/watch")
    async def delete_watch(
        provider_id: int,
        db: Session = Depends(get_db),
        ecosystem_id: int = Depends(get_current_ecosystem_id),
        user: User = Depends(current_active_user),
    ):
        _enforce_policy(user, ecosystem_id, db)
        provider = _get_or_404(provider_id, ecosystem_id, db)

        from modules.services.watch_subscription_service import WatchSubscriptionService

        WatchSubscriptionService(db, ecosystem_id).delete_watch_for_provider(
            config.kind, provider.provider_name, int(provider.id)
        )
        db.commit()
        return {"success": True, "provider_id": provider_id}


# ──────────────────────────────────────────────────────────────────────
# Internal: test connection (kind opts in via supports_test_connection)
# ──────────────────────────────────────────────────────────────────────


def _mount_test_endpoint(router: APIRouter, config: ProviderKindConfig) -> None:
    """Mount ``POST /{id}/test`` — the kind provides the actual test
    handler via an ``extra_endpoint`` if it needs custom behavior; the
    default just returns the provider's reported health.
    """
    from modules.api.agents import get_current_ecosystem_id
    from modules.api.auth import current_active_user
    from modules.database import get_db
    from modules.models import User

    Model = config.model_cls

    def _enforce_policy(user: User, ecosystem_id: int, db: Session) -> Any:
        # Per-tenant kind enablement gate runs FIRST (see CRUD section).
        require_kind_enabled(db, ecosystem_id, config.kind)
        return require_admin_or_superuser(
            user=user,
            ecosystem_id=ecosystem_id,
            db=db,
            policy=config.admin_policy,
        )

    @router.post("/{provider_id}/test")
    async def test_provider(
        provider_id: int,
        db: Session = Depends(get_db),
        ecosystem_id: int = Depends(get_current_ecosystem_id),
        user: User = Depends(current_active_user),
    ):
        _enforce_policy(user, ecosystem_id, db)
        provider = (
            db.query(Model)
            .filter(Model.id == provider_id, Model.ecosystem_id == ecosystem_id)
            .first()
        )
        if not provider:
            raise HTTPException(
                status_code=404,
                detail=f"{config.display_name} provider not found",
            )
        return {
            "success": True,
            "provider_id": provider_id,
            "oauth_status": provider.oauth_status,
            "is_active": provider.is_active,
            "message": (
                "Test endpoint not overridden — provider reports as healthy. "
                "Kinds with real test logic should declare an extra_endpoint."
            ),
        }


# ──────────────────────────────────────────────────────────────────────
# Internal: extras
# ──────────────────────────────────────────────────────────────────────


def _mount_extra_endpoint(router: APIRouter, extra: ExtraEndpoint) -> None:
    """Mount a single kind-declared extra endpoint."""
    method = extra.method.upper()
    decorator = router.api_route(
        extra.path,
        methods=[method],
        response_model=extra.response_model,
        summary=extra.summary,
        status_code=extra.status_code,
    )
    decorator(extra.handler)
