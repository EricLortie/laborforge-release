"""CoWriteRunner — executes the sibling-row writes that accompany a
primary ``*Provider`` row during the ``integration_self`` install
ceremony.

Lifted out of ``modules/mcp_servers/integration_self/server.py`` so the
ceremony can compose cleanly: ``bind_self_to_channel`` and
``complete_oauth`` both build a primary row + one-or-more co-write
payloads, then hand the lot to this runner inside their transaction.

The canonical first consumer is ``ConnectedAccount`` for the
Google / Microsoft OAuth lineages — the ``CalendarProvider`` /
``EmailProvider`` row carries the per-ecosystem binding, but the
OAuth account also lands in ``ConnectedAccount`` so a second kind
(e.g. Gmail under the same Google account) reuses it via
``account_email`` dedup. See
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`` §"Multi-row atomic
install".

The runner is **pure** in the sense that it never opens its own
transaction — the caller does. Any failure raises and the caller's
``db.rollback()`` un-does both the primary row and any co-writes
written before the failing one.
"""

from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from sqlalchemy.orm import Session

from modules.api._provider_kinds.kind_config import CoWriteDescriptor

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CoWriteResult:
    """Outcome of executing a single co-write."""

    #: Logical name from the descriptor (e.g. ``"connected_account"``).
    name: str
    #: Primary key on the co-write row.
    row_id: int
    #: ``True`` if a matching row was found via ``dedup_by`` and reused;
    #: ``False`` if the runner inserted a new row.
    reused: bool
    #: Field name on the primary ``*Provider`` row that was set to point
    #: back at this co-write, or ``None`` if the descriptor had no
    #: ``link_field_on_primary``.
    link_field: Optional[str]


# ---------------------------------------------------------------------------
# Model resolution
# ---------------------------------------------------------------------------


def _resolve_model_cls(dotted_path: str):
    """Resolve ``"modules.models.ConnectedAccount"`` to the ORM class.

    Kept private to discourage tenants from poking at descriptor
    internals — the only legitimate caller is :class:`CoWriteRunner`.
    """
    if not dotted_path or "." not in dotted_path:
        raise ValueError(
            f"co-write model_cls_path must be a dotted path, "
            f"got {dotted_path!r}"
        )
    module_path, _, cls_name = dotted_path.rpartition(".")
    try:
        module = importlib.import_module(module_path)
    except ImportError as exc:
        raise ValueError(
            f"co-write model module {module_path!r} not importable: {exc}"
        ) from exc
    cls = getattr(module, cls_name, None)
    if cls is None:
        raise ValueError(
            f"co-write model class {cls_name!r} not found in {module_path!r}"
        )
    return cls


# ---------------------------------------------------------------------------
# Dedup lookup
# ---------------------------------------------------------------------------


def _find_existing(
    db: Session,
    model_cls,
    ecosystem_id: int,
    payload: Mapping[str, Any],
    dedup_by: Sequence[str],
):
    """Return the existing row matching ``dedup_by`` field values, or
    ``None``.

    ``ecosystem_id`` is always part of the lookup (tenant isolation —
    a Google account in tenant A is not the same row as the same
    Gmail address in tenant B). Tenants that explicitly want
    cross-ecosystem dedup can opt in with a custom CoWriteDescriptor
    extension — not in scope here.
    """
    if not dedup_by:
        return None

    query = db.query(model_cls)
    if hasattr(model_cls, "ecosystem_id"):
        query = query.filter(model_cls.ecosystem_id == ecosystem_id)
    for field in dedup_by:
        if field not in payload:
            raise ValueError(
                f"dedup field {field!r} missing from co-write payload "
                f"(present keys: {list(payload.keys())})"
            )
        col = getattr(model_cls, field, None)
        if col is None:
            raise ValueError(
                f"dedup field {field!r} not a column on "
                f"{model_cls.__name__}"
            )
        query = query.filter(col == payload[field])
    return query.first()


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


class CoWriteRunner:
    """Execute the co-write chain for an install ceremony.

    Caller contract:

    - Owns the transaction — runner does not commit or roll back. It
      only ``db.add()`` / ``db.flush()`` es rows and sets attributes on
      the primary row.
    - Provides one payload dict per descriptor, keyed by
      ``descriptor.name``. A payload for a descriptor that's not in
      ``co_writes`` is silently ignored (forward compatibility — kinds
      can declare new co-writes without breaking older callers).
    - Provides ``ecosystem_id`` so the runner can scope dedup and
      stamp tenancy on co-write rows that carry an ``ecosystem_id``
      column.

    On reuse, the runner does **not** mutate the existing row —
    callers that need refresh-on-reuse should do so explicitly after
    the runner returns.

    Failure semantics: any payload validation error, model-resolution
    error, or DB exception is raised — the caller's existing
    ``try/except db.rollback()`` boundary will unwind the lot.
    """

    def __init__(self, db: Session):
        self._db = db

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def run(
        self,
        co_writes: Iterable[CoWriteDescriptor],
        primary_row: Any,
        payloads: Mapping[str, Mapping[str, Any]],
        ecosystem_id: int,
    ) -> List[CoWriteResult]:
        """Process every descriptor in declaration order.

        Returns a list of :class:`CoWriteResult` in the same order
        as the input ``co_writes`` iterable. If a descriptor has no
        payload entry, it is **skipped** (no error) — required-vs-
        optional is a property of the kind's install, not of the
        runner.
        """
        results: List[CoWriteResult] = []
        for desc in co_writes:
            if desc.name not in payloads:
                logger.debug(
                    "co-write %s skipped — no payload provided",
                    desc.name,
                )
                continue
            result = self._run_one(
                desc=desc,
                primary_row=primary_row,
                payload=payloads[desc.name],
                ecosystem_id=ecosystem_id,
            )
            results.append(result)
        return results

    # ------------------------------------------------------------------
    # Per-descriptor
    # ------------------------------------------------------------------

    def _run_one(
        self,
        *,
        desc: CoWriteDescriptor,
        primary_row: Any,
        payload: Mapping[str, Any],
        ecosystem_id: int,
    ) -> CoWriteResult:
        model_cls = _resolve_model_cls(desc.model_cls_path)

        # 1. Dedup lookup.
        existing = _find_existing(
            db=self._db,
            model_cls=model_cls,
            ecosystem_id=ecosystem_id,
            payload=payload,
            dedup_by=desc.dedup_by,
        )

        if existing is not None:
            row = existing
            reused = True
        else:
            row = self._insert_row(
                model_cls=model_cls,
                payload=payload,
                ecosystem_id=ecosystem_id,
            )
            reused = False

        # 2. Link-back on primary.
        if desc.link_field_on_primary:
            if not hasattr(primary_row, desc.link_field_on_primary):
                raise ValueError(
                    f"primary row {type(primary_row).__name__} has no "
                    f"attribute {desc.link_field_on_primary!r} for "
                    f"co-write {desc.name!r} link-back"
                )
            setattr(primary_row, desc.link_field_on_primary, row.id)

        return CoWriteResult(
            name=desc.name,
            row_id=row.id,
            reused=reused,
            link_field=desc.link_field_on_primary,
        )

    # ------------------------------------------------------------------
    # Insert
    # ------------------------------------------------------------------

    def _insert_row(
        self,
        *,
        model_cls,
        payload: Mapping[str, Any],
        ecosystem_id: int,
    ):
        kwargs: Dict[str, Any] = dict(payload)
        # Auto-stamp ecosystem_id if the model has one and the caller
        # didn't pass it. This is the multi-tenant default — tenants
        # that *want* to override (e.g. a platform-wide row) can pass
        # ``ecosystem_id`` in the payload explicitly.
        if hasattr(model_cls, "ecosystem_id") and "ecosystem_id" not in kwargs:
            kwargs["ecosystem_id"] = ecosystem_id
        row = model_cls(**kwargs)
        self._db.add(row)
        # Flush so ``row.id`` is populated before the primary row's
        # link-back assignment.
        self._db.flush()
        return row


# ---------------------------------------------------------------------------
# OAuth-specific payload builder (convenience)
# ---------------------------------------------------------------------------


def build_connected_account_payload(
    *,
    provider_type: str,
    account_email: str,
    granted_scopes: Sequence[str],
    enabled_services: Sequence[str] = (),
    account_name: Optional[str] = None,
    account_id_external: Optional[str] = None,
    account_photo_url: Optional[str] = None,
    token_expires_at=None,
    owner_agent_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Build the payload dict for a ``ConnectedAccount`` co-write
    from an OAuth response.

    Mirrors the column set on
    ``modules._models_core.ConnectedAccount``. Tenants that need to
    extend (e.g. with ``connection_metadata``) can splat the result
    and add keys.

    The payload's ``dedup_by`` should be ``("provider_type",
    "account_email")`` to match the model's unique constraint.
    """
    return {
        "provider_type": provider_type,
        "account_email": account_email,
        "account_name": account_name,
        "account_id_external": account_id_external,
        "account_photo_url": account_photo_url,
        "granted_scopes": list(granted_scopes),
        "enabled_services": list(enabled_services),
        "token_expires_at": token_expires_at,
        "owner_agent_id": owner_agent_id,
        "is_active": True,
        "connection_metadata": {},
    }
