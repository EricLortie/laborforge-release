"""
Base entity service class providing common functionality.
"""

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Coroutine, Optional, Type, TypeVar

from sqlalchemy.orm import Session
from slugify import slugify

from modules.services.entity_management.types import CallerContext, EntityResult

logger = logging.getLogger(__name__)

T = TypeVar("T")

# Shared thread pool for running async code from sync contexts
_executor = ThreadPoolExecutor(max_workers=4)


def _is_event_loop_running() -> bool:
    """Check if an event loop is currently running."""
    try:
        loop = asyncio.get_running_loop()
        return loop is not None and loop.is_running()
    except RuntimeError:
        return False


def run_async_safe(coro: Coroutine[Any, Any, T]) -> Optional[T]:
    """
    Run an async coroutine from sync code, handling nested event loops.

    If no event loop is running, uses asyncio.run().
    If an event loop is running, runs the coroutine in a thread pool
    with its own event loop.

    Args:
        coro: Async coroutine to run

    Returns:
        Result of the coroutine, or None if execution failed
    """
    if not _is_event_loop_running():
        # No running loop, safe to use asyncio.run()
        return asyncio.run(coro)

    # Already in a running loop - run in thread pool with new loop
    def _run_in_new_loop():
        new_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(new_loop)
        try:
            return new_loop.run_until_complete(coro)
        finally:
            new_loop.close()

    try:
        future = _executor.submit(_run_in_new_loop)
        return future.result(timeout=30)  # 30 second timeout
    except Exception as e:
        logger.warning(f"Failed to run async operation: {e}")
        return None


class BaseEntityService:
    """
    Base class for entity management services.

    Provides common functionality for CRUD operations including:
    - Database session management
    - Version creation hooks
    - Slug generation
    - Transaction handling
    """

    def __init__(
        self,
        db: Session,
        user_id: Optional[int] = None,
        skip_versioning: bool = False,
        skip_lifecycle_hooks: bool = False,
        auto_commit: bool = True,
        caller: Optional[CallerContext] = None,
        system_bootstrap: bool = False,
    ):
        """
        Initialize the entity service.

        Args:
            db: SQLAlchemy database session
            user_id: User ID for audit trail (optional). Convenience alias for
                ``caller.user_id`` when no full ``caller`` is provided.
            skip_versioning: Skip version creation (for seeding)
            skip_lifecycle_hooks: Skip lifecycle hooks (consent workflow, etc.)
            auto_commit: Automatically commit transactions
            caller: Identity of the principal driving the write. When
                provided, services enforce that non-system / non-superuser
                callers may only write rows targeting their own ecosystem.
                A ``None`` caller marks the call as a trusted internal path
                (seeders, importers, fixtures) — guards are skipped. New
                callers should always supply a ``CallerContext``; legacy
                paths are migrated incrementally.
            system_bootstrap: When True, exempts ``create`` from the
                ``creation_enabled`` feature-flag gate (see
                ``_refuse_disabled_creation``). Set ONLY by trusted
                platform bootstrap — the YAML seeder and ecosystem-package
                install — so a locked-down platform can still seed itself.
                This is an explicit positive capability, deliberately NOT
                inferred from ``caller is None`` (some runtime endpoints
                pass ``caller=None`` and must stay gated).
        """
        self.db = db
        self.user_id = user_id
        self.skip_versioning = skip_versioning
        self.skip_lifecycle_hooks = skip_lifecycle_hooks
        self.auto_commit = auto_commit
        self.caller = caller
        self.system_bootstrap = system_bootstrap

    def _check_tenant_scope(
        self,
        target_ecosystem_id: Optional[int],
        *,
        allow_platform_scope: bool = False,
    ) -> Optional[str]:
        """
        Refuse cross-tenant writes from non-system callers.

        Args:
            target_ecosystem_id: The ``ecosystem_id`` the write is targeting.
                ``None`` is platform-scoped (e.g. system agents, The Lofts).
            allow_platform_scope: If True, ``target_ecosystem_id=None`` is
                acceptable for non-system callers too (rare — only useful
                when a tool intentionally exposes platform-scope writes,
                e.g. a tenant publishing a platform-discoverable artifact).

        Returns:
            An error string if the caller may not write to this target.
            ``None`` if the write is allowed (or no caller context is
            attached — trusted internal path).
        """
        if self.caller is None:
            # Trusted internal path: seeders, importers, fixtures.
            return None

        if self.caller.can_cross_tenants:
            return None

        # Non-system, non-superuser caller from here on.
        if target_ecosystem_id is None:
            if allow_platform_scope:
                return None
            return (
                "Cross-tenant write denied: caller is not a system agent "
                "and target ecosystem is unspecified / platform-scoped."
            )

        if self.caller.ecosystem_id is None:
            # Caller identifies as non-system but has no home ecosystem.
            # Refuse — we can't prove the write is in-scope.
            return (
                "Cross-tenant write denied: caller has no home ecosystem "
                "and is not a system agent."
            )

        if target_ecosystem_id != self.caller.ecosystem_id:
            return (
                f"Cross-tenant write denied: caller belongs to ecosystem "
                f"{self.caller.ecosystem_id}, target is "
                f"{target_ecosystem_id}."
            )

        return None

    def _refuse_platform_creation(self, entity_label: str) -> Optional[str]:
        """
        Refuse creation of platform-level entities by non-system callers.

        Used by ``EcosystemService.create`` and any other service that
        creates rows which exist *outside* a single tenant's scope.
        Returns an error string for non-system callers, ``None`` for
        trusted internal paths and system callers.
        """
        if self.caller is None:
            return None
        if self.caller.can_cross_tenants:
            return None
        return (
            f"Only system agents or superusers may create {entity_label}s; "
            f"caller belongs to ecosystem {self.caller.ecosystem_id}."
        )

    def _refuse_disabled_creation(
        self,
        flag_section: str,
        entity_label: str,
        ecosystem_id: int,
    ) -> Optional[str]:
        """
        Refuse entity creation when the cascading feature flag
        ``<flag_section>.creation_enabled`` is False.

        This is the single creation chokepoint shared by EVERY door that
        routes through the entity services — REST endpoints, MCP tools,
        package application, bulk operations. It mirrors the REST-layer
        ``creation_enabled`` checks (``api/auth.py``, ``api/agents.py``)
        so a caller cannot sidestep the gate by choosing a different door:
        the REST endpoint and the MCP tool now enforce the same policy at
        the same convergence point.

        Trusted platform bootstrap (the YAML seeder and ecosystem-package
        install) sets ``system_bootstrap=True`` and is exempt — otherwise a
        locked-down platform could never seed itself. The exemption is an
        explicit positive capability held only by in-process bootstrap
        code; it is deliberately NOT keyed on ``caller is None`` because a
        few runtime endpoints (e.g. ``api/admin.py`` ecosystem create) also
        pass ``caller=None`` and must stay gated.

        Args:
            flag_section: Feature-flag section — ``'ecosystem_management'``
                or ``'agent_management'``.
            entity_label: Human label for the error message (``'ecosystem'``).
            ecosystem_id: Ecosystem whose cascaded flags to read. Ecosystem
                creation is platform-scoped (``ADMIN_ECOSYSTEM_ID``); agent
                creation reads the target ecosystem's cascade.

        Returns:
            An error string when creation is disabled, ``None`` when allowed
            (or for trusted bootstrap paths).
        """
        if self.system_bootstrap:
            return None
        try:
            from modules.cascading_config import CascadingConfigManager

            cfg = CascadingConfigManager(self.db)
            flags, _, _ = cfg.get_feature_flags(ecosystem_id)
            section = flags.get(flag_section, {}) if isinstance(flags, dict) else {}
            if not section.get("creation_enabled", True):
                return (
                    f"{entity_label.capitalize()} creation is currently "
                    f"disabled by platform policy."
                )
        except Exception as exc:  # pragma: no cover - defensive
            # Match the REST endpoints' permissive default: a flag-lookup
            # failure must not brick the create path (trusted bootstrap is
            # already exempt above). Log and allow.
            logger.warning(
                "creation-gate flag lookup failed for %s (%s); allowing",
                flag_section,
                exc,
            )
        return None

    def _commit_if_auto(self) -> None:
        """Persist pending writes: commit when auto_commit is enabled, otherwise
        flush so just-added rows become persistent within the caller's
        transaction.

        Batch callers (notably the seeder) run with auto_commit=False and own a
        single outer transaction. The callers here follow ``add(obj)`` ->
        ``_commit_if_auto()`` -> ``self.db.refresh(obj)``; in auto mode the commit
        makes ``obj`` persistent so refresh succeeds, but in non-auto mode this
        used to be a no-op, leaving ``obj`` pending. The subsequent refresh then
        raised "Instance '<...>' is not persistent within this Session" — which
        silently dropped ALL job seeding (template/release/install/assignment)
        into the seed's try/except. Flushing (not committing) keeps the row
        rollback-able while making it queryable + refreshable.
        """
        if self.auto_commit:
            self.db.commit()
        else:
            self.db.flush()

    def _generate_unique_slug(
        self,
        model: Type,
        base_name: str,
        default_prefix: str = "entity",
        ecosystem_id: Optional[int] = None,
    ) -> str:
        """
        Generate a unique slug for an entity.

        Args:
            model: SQLAlchemy model class
            base_name: Name to generate slug from
            default_prefix: Prefix if name is empty
            ecosystem_id: Optional ecosystem ID for scoped uniqueness

        Returns:
            Unique slug string
        """
        base_slug = slugify(base_name) if base_name else default_prefix
        if not base_slug:
            base_slug = default_prefix

        # Check for existing slug
        query = self.db.query(model).filter(model.slug == base_slug)
        if ecosystem_id is not None and hasattr(model, "ecosystem_id"):
            query = query.filter(model.ecosystem_id == ecosystem_id)

        if not query.first():
            return base_slug

        # Find unique slug with numeric suffix
        counter = 1
        while True:
            candidate = f"{base_slug}-{counter}"
            query = self.db.query(model).filter(model.slug == candidate)
            if ecosystem_id is not None and hasattr(model, "ecosystem_id"):
                query = query.filter(model.ecosystem_id == ecosystem_id)

            if not query.first():
                return candidate
            counter += 1

    async def _create_version(
        self,
        entity_type: str,
        entity_id: int,
        change_summary: str,
        workspace: str = "development",
    ) -> Optional[int]:
        """
        Create a version snapshot for the entity.

        Args:
            entity_type: Type of entity (agent, ecosystem)
            entity_id: ID of the entity
            change_summary: Description of what changed
            workspace: Target workspace

        Returns:
            Version ID if created, None if versioning skipped
        """
        if self.skip_versioning:
            return None

        try:
            from modules.services.version_service import VersionService

            version_service = VersionService(
                db=self.db,
                user_id=self.user_id,
            )
            version = await version_service.create_version(
                entity_type=entity_type,
                entity_id=entity_id,
                change_summary=change_summary,
                workspace=workspace,
                auto_activate=True,
            )
            return version.id
        except Exception as e:
            logger.warning(f"Failed to create version for {entity_type}:{entity_id}: {e}")
            return None

    def _validate_required_fields(
        self,
        fields: dict,
        required: list,
    ) -> Optional[str]:
        """
        Validate that required fields are present and non-empty.

        Args:
            fields: Dictionary of field values
            required: List of required field names

        Returns:
            Error message if validation fails, None otherwise
        """
        for field in required:
            value = fields.get(field)
            if value is None:
                return f"{field} is required"
            if isinstance(value, str) and not value.strip():
                return f"{field} cannot be empty"
        return None

    def _detect_changed_fields(
        self,
        entity: Any,
        updates: dict,
        ignore_fields: Optional[list] = None,
    ) -> list:
        """
        Detect which fields would be changed by an update.

        Args:
            entity: Existing entity instance
            updates: Proposed updates
            ignore_fields: Fields to ignore in change detection

        Returns:
            List of field names that would change
        """
        ignore = set(ignore_fields or [])
        changed = []

        for key, new_value in updates.items():
            if key in ignore:
                continue

            current_value = getattr(entity, key, None)

            # Handle None comparisons
            if current_value is None and new_value is None:
                continue

            # Compare values
            if current_value != new_value:
                changed.append(key)

        return changed
