"""SQLAlchemy ``before_flush`` dispatcher.

Walks the pending session state (``session.new + session.dirty``),
matches each instance against the validator registry, and either
raises ``SaveTimeValidationError`` (strict mode, the default) or logs +
allows (permissive mode, used by seed paths).

Why ``before_flush`` instead of per-model ``before_insert``/``before_update``
---------------------------------------------------------------------------
``before_flush`` fires once per flush with the complete pending state.
``before_insert`` fires per-instance, after SQLAlchemy has already
committed to writing that instance. With ``before_flush`` we can:
- See ALL pending changes at once (more useful error messages)
- Short-circuit the whole transaction on first failure if we choose
- Collect every failure and raise once with the complete set
- Differentiate insert vs update by checking ``session.new`` vs
  ``session.dirty`` rather than relying on the per-row hook

Permissive mode
---------------
Set ``session.info["lifecycle_mode"] = "permissive"`` before the flush
to switch from strict (raise) to permissive (log + allow). The seed
path uses this so YAML packages with known-bad references (e.g. a
model that's been deprecated) don't hard-break ``lf reset``. Strict
mode is used everywhere else.

The choice of strict-by-default is deliberate: API writes, federation
import, internal save paths all SHOULD reject invalid data at write
time. The narrow seed-time exemption is the special case, not the
norm.

Wiring
------
Import this module on app + worker startup to register the listener.
The wiring entry point lives in ``modules/lifecycle/__init__.py`` —
production callers should ``import modules.lifecycle`` (which loads
``dispatcher`` as a side-effect during the integrity-check import
chain), or explicitly ``import modules.lifecycle.dispatcher`` at the
service-startup site.

Idempotent: re-importing this module does NOT re-register the listener
(SQLAlchemy de-dupes by callable identity).
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Iterator, List

from sqlalchemy import event
from sqlalchemy.orm import Session

from modules.lifecycle.exceptions import SaveTimeValidationError
from modules.lifecycle.registry import registered_validators
from modules.lifecycle.results import ValidationResult

logger = logging.getLogger(__name__)


LIFECYCLE_MODE_KEY = "lifecycle_mode"
MODE_STRICT = "strict"
MODE_PERMISSIVE = "permissive"


@contextmanager
def permissive_lifecycle(session: Session) -> Iterator[None]:
    """Temporarily switch a session to permissive lifecycle mode.

    Inside the ``with`` block, save-time validation failures log a
    warning and allow the save instead of raising. The previous mode
    (typically strict) is restored on exit, even on exception.

    Used by seed paths so YAML packages with known-bad references
    (e.g. ``inclusionai/ling-2.6-flash``) don't hard-break ``lf reset``
    while we work through cleaning the package data.

    Example::

        with permissive_lifecycle(db):
            installer.install_from_path(pkg, target_ecosystem_id=eid)

    Restores the prior value rather than unconditionally clearing — if
    a caller had already set the mode for some reason, this preserves
    that intent on exit.
    """
    previous = session.info.get(LIFECYCLE_MODE_KEY)
    session.info[LIFECYCLE_MODE_KEY] = MODE_PERMISSIVE
    try:
        yield
    finally:
        if previous is None:
            session.info.pop(LIFECYCLE_MODE_KEY, None)
        else:
            session.info[LIFECYCLE_MODE_KEY] = previous


def _entity_label(instance: object) -> str:
    """Best-effort human-friendly label for log + exception messages.

    Reaches for common identifier columns in order:
    1. ``slug`` (most LaborForge entities have one)
    2. ``email`` (Agent fallback)
    3. ``name``
    4. ``id``

    Returns something like ``"Agent(slug='ada-lovelace')"`` —
    consistent across log/exception/operator-queue surfaces.
    """
    cls_name = type(instance).__name__
    for attr in ("slug", "email", "name", "id"):
        value = getattr(instance, attr, None)
        if value:
            return f"{cls_name}({attr}={value!r})"
    return f"{cls_name}(<unidentified>)"


def _resolve_mode(session: Session) -> str:
    """Read the mode flag from ``session.info``. Default is strict."""
    mode = session.info.get(LIFECYCLE_MODE_KEY, MODE_STRICT)
    if mode not in (MODE_STRICT, MODE_PERMISSIVE):
        logger.warning(
            "lifecycle: unknown mode %r in session.info; defaulting to strict",
            mode,
        )
        return MODE_STRICT
    return mode


def _run_validators_for(
    instance: object, event_name: str, session: Session
) -> List[ValidationResult]:
    """Run all registered validators for one instance + event. Returns
    every result (including passes) so the caller can decide what to
    log; the dispatcher uses only the failures."""
    results: List[ValidationResult] = []
    for fn in registered_validators(instance, event_name):
        try:
            result = fn(instance, session)
            if not isinstance(result, ValidationResult):
                logger.error(
                    "lifecycle: validator %s returned %r, expected ValidationResult; "
                    "treating as pass to avoid blocking the flush",
                    getattr(fn, "__qualname__", repr(fn)),
                    type(result).__name__,
                )
                continue
            results.append(result)
        except Exception as e:
            # A validator that raises is a bug in the validator, not a
            # signal about the entity. Log loudly and treat as a pass
            # so a broken validator doesn't brick every write.
            logger.exception(
                "lifecycle: validator %s raised %s; treating as pass to "
                "avoid blocking the flush. Fix the validator.",
                getattr(fn, "__qualname__", repr(fn)),
                type(e).__name__,
            )
    return results


def _before_flush(session: Session, flush_context, instances) -> None:
    """The actual ``before_flush`` handler.

    Walks ``session.new`` (inserts) and ``session.dirty`` (updates),
    runs registered validators, collects failures, and either raises
    (strict) or logs (permissive).
    """
    # Fast-out: no validators means we're done. Avoids touching session
    # state on every commit when nobody has registered.
    from modules.lifecycle.registry import _REGISTRY

    if not _REGISTRY:
        return

    mode = _resolve_mode(session)
    all_failures: List[tuple[object, List[ValidationResult]]] = []

    for instance in session.new:
        results = _run_validators_for(instance, "insert", session)
        failures = [r for r in results if not r.valid]
        if failures:
            all_failures.append((instance, failures))

    for instance in session.dirty:
        # session.dirty includes instances with attribute changes that
        # may not actually persist (SQLAlchemy is conservative). Only
        # validate if the instance is modified (i.e. genuinely dirty).
        if not session.is_modified(instance, include_collections=False):
            continue
        results = _run_validators_for(instance, "update", session)
        failures = [r for r in results if not r.valid]
        if failures:
            all_failures.append((instance, failures))

    if not all_failures:
        return

    if mode == MODE_PERMISSIVE:
        for instance, failures in all_failures:
            label = _entity_label(instance)
            for r in failures:
                logger.warning(
                    "lifecycle (permissive): %s failed save-time validation: "
                    "field=%s reason=%s recoverability=%s metadata=%s",
                    label,
                    r.field,
                    r.reason,
                    r.recoverability.value,
                    r.metadata,
                )
        return

    # Strict mode: raise on the first failing entity. Including ALL of
    # that entity's failures (not just the first) so the user gets the
    # complete set of problems for the row they tried to save.
    instance, failures = all_failures[0]
    raise SaveTimeValidationError(
        results=failures,
        entity_label=_entity_label(instance),
    )


def install() -> None:
    """Register the ``before_flush`` listener on the Session class.

    Idempotent — SQLAlchemy de-dupes listener registration by callable
    identity, so re-importing this module is safe.

    Called automatically when ``modules.lifecycle.dispatcher`` is
    imported (see bottom of file). Production wiring just needs to
    ensure this module is imported once on startup.
    """
    if not event.contains(Session, "before_flush", _before_flush):
        event.listen(Session, "before_flush", _before_flush)
        logger.debug(
            "lifecycle: installed before_flush dispatcher on Session"
        )


# Auto-install on import. Production startup just needs to ensure the
# module is imported once (typically via `import modules.lifecycle`
# during service init).
install()
