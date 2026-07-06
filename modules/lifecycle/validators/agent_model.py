"""Save-time validator: an Agent's ``(provider, model)`` resolves in
the provider catalog.

What this catches
-----------------
The 2026-05-18 audit found that ``inclusionai/ling-2.6-flash`` ships as
a documented default in 20+ shipped agent packages, ``imports/CLAUDE.md``,
and ``imports/packages/_templates/ecosystem/...``. OpenRouter rejects
it as "not a valid model ID." Three provider circuit breakers have been
stuck for 15+ hours waiting for a successful call that will never come
because the model id itself is invalid.

The ``validate_model_for_agent`` capability validator in
``modules/providers/capability_validator.py`` is permissive about
unknown models — it returns ``is_valid=True`` when the agent has no
required capabilities, even if the model id is total garbage. That's
the right semantics for **capability** validation. It's not the right
semantics for **resolves-in-catalog** validation.

This validator does the strict catalog check that the integrity check
``_check_agent_model_references`` already does — but at save time, so
the bad row never lands. Strict mode raises; permissive mode (seed
paths) logs.

What this does NOT catch
------------------------
- Models whose snapshot is stale (was available 30 days ago, isn't
  now). Snapshot refresh is a separate concern.
- Models that exist in the catalog but are deprecated. The
  ``ProviderModelSnapshot.is_available`` flag captures availability;
  deprecation is its own enum elsewhere.
- Models scoped to a different ecosystem. Each agent is checked against
  its own ecosystem's snapshot catalog (matches the integrity check
  scoping).

What it deliberately punts
--------------------------
- System agents with ``ecosystem_id IS NULL``. They have their own
  model resolution path (UnifiedModelResolver against the global
  ProviderModel catalog) that this validator doesn't model. Skipped
  for now — could be added in a follow-up if system-agent model drift
  becomes an issue.
- Agents where ``provider`` or ``model`` is null. Partial saves are
  allowed (the agent UI lets you save a draft without a model picked
  yet). The integrity check still flags these as "incomplete config"
  at scheduled-run time.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from modules.lifecycle.registry import validates_save
from modules.lifecycle.results import ValidationResult
from modules.lifecycle.states import RecoverabilityStatus

logger = logging.getLogger(__name__)


def provider_model_snapshot_match(model: str):
    """SQLAlchemy filter matching a ``ProviderModelSnapshot`` to ``model`` by
    exact ``model_id``/``model_name`` OR by vendor-prefix-insensitive bare
    name (the segment after the last ``/``).

    Agents store the short model id (e.g. ``deepseek-v4-pro``) while the synced
    catalog stores the provider's canonical, vendor-prefixed id (e.g.
    ``deepseek/deepseek-v4-pro``). Call-time model resolution accepts the short
    form, so save-time validation AND the ``providers.agent_model_references``
    integrity check must accept it too — otherwise every agent using the short
    form is falsely rejected. That exact bug blocked all 39 agents from
    completing onboarding in the 2026-06-08 funded seed: the onboarding
    conversation ran fine (call-time resolved the short id), but the
    save-at-decision step was rejected here.

    The caller scopes the query to a single ``provider``, so a bare-name match
    can only resolve within that provider's own catalog — it cannot smuggle in
    a genuinely-absent model id (the case this validator exists to catch).
    """
    from sqlalchemy import func, or_

    from modules.models import ProviderModelSnapshot

    bare = model.rsplit("/", 1)[-1]
    return or_(
        ProviderModelSnapshot.model_id == model,
        ProviderModelSnapshot.model_name == model,
        func.regexp_replace(ProviderModelSnapshot.model_id, "^.*/", "") == bare,
        func.regexp_replace(ProviderModelSnapshot.model_name, "^.*/", "") == bare,
    )


def validate_agent_model_id_resolves(
    agent: Any, session: Session
) -> ValidationResult:
    """Reject an Agent whose ``(provider, model)`` is not in the
    ecosystem's ``ProviderModelSnapshot`` catalog as ``is_available``.

    Returns ``ok()`` when:
    - provider or model is unset (partial save — allowed)
    - ecosystem_id is None (system agent — different resolution path)
    - the ecosystem has zero snapshots for the provider (catalog
      hasn't been synced for that provider yet — the integrity check
      escalates this case so we don't double-fire here)
    - the model resolves as available in the snapshot table

    Returns ``fail()`` only when there IS a populated catalog for
    the provider and the model is not in it. That's the case where
    we can confidently say "this won't work" — same logic as
    ``_check_agent_model_references``.

    Free function so tests can import + call directly with a mock
    session, without going through ``@validates_save`` (which would
    require the real ``Agent`` class and its full SQLAlchemy import
    chain including pgvector).
    """
    # Lazy import the snapshot model — only loads if a real save is
    # happening, so unit tests with mock sessions never trigger it.
    from modules.models import ProviderModelSnapshot

    provider = str(getattr(agent, "provider", None) or "").strip()
    model = str(getattr(agent, "model", None) or "").strip()
    ecosystem_id = getattr(agent, "ecosystem_id", None)

    # Partial save — allow.
    if not provider or not model:
        return ValidationResult.ok()

    # System agent (no ecosystem) — different resolution path.
    if ecosystem_id is None:
        return ValidationResult.ok()

    snapshots_q = session.query(ProviderModelSnapshot).filter(
        ProviderModelSnapshot.ecosystem_id == ecosystem_id,
        ProviderModelSnapshot.provider == provider,
    )

    # No catalog for this provider in this ecosystem — we can't tell
    # whether the model is valid. Allow the save; the integrity
    # check escalates the "catalog not synced" case as a separate
    # ``fail`` so we don't double-surface here.
    if snapshots_q.count() <= 0:
        return ValidationResult.ok()

    available = snapshots_q.filter(
        ProviderModelSnapshot.is_available.is_(True),
        provider_model_snapshot_match(model),
    ).first()

    if available:
        return ValidationResult.ok()

    # Fail: catalog exists, model is not in it.
    return ValidationResult.fail(
        reason=(
            f"Model {model!r} is not available in the provider catalog "
            f"for {provider!r} in ecosystem {ecosystem_id}. Choose a model "
            f"from the synced catalog instead of guessing one."
        ),
        field="model",
        # AUTO: the user/operator fixes their input. The system
        # doesn't need to take action for THIS save to succeed —
        # they just pick a valid model and retry. The 3 stuck
        # breakers in production are the MANUAL case, surfaced by
        # the integrity check, not by save-time validation.
        recoverability=RecoverabilityStatus.AUTO,
        metadata={
            "provider": provider,
            "model": model,
            "ecosystem_id": ecosystem_id,
            "agent_slug": getattr(agent, "slug", None),
            "snapshot_count": snapshots_q.count(),
        },
    )


def _register() -> None:
    """Register the validator on Agent insert/update via
    ``@validates_save``. Deferred so the SQLAlchemy ``Agent`` class
    only has to be importable at registration time, not at module-
    load time — this lets the validator function itself be imported
    + unit-tested in environments without the full models chain
    (no pgvector, no DB).

    Soft-fails: if ``modules.models`` is not importable (typically only
    in pure-Python unit envs without the docker stack), registration is
    skipped and a debug log is emitted. The dispatcher logs the empty-
    registry case loudly elsewhere, so a real production miss does
    surface — this only swallows the unit-env case.
    """
    try:
        from modules.models import Agent
    except Exception as exc:  # ImportError or any side-effect failure
        logger.debug(
            "agent_model: deferred registration skipped — modules.models not "
            "importable (%s). Save-time validation will be unwired in this "
            "process; OK for pure-Python unit tests, not OK in production.",
            exc,
        )
        return

    validates_save(Agent, on=("insert", "update"))(validate_agent_model_id_resolves)


# Register on import. Splitting via ``_register()`` keeps the function
# importable for unit tests + gives tests a hook for re-registration
# after ``clear_registry()``.
_register()
