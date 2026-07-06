"""
Eval setup / teardown action executor.

A tiny, auditable DSL for pre-populating platform state before an eval
case runs and undoing it cleanly afterward. The DSL is deliberately
narrow — v1 supports:

    insert_memory           — write a memory through LaborForgeMemoryStore
    set_degradation_state   — set a DegradationState for an agent/ecosystem
    open_circuit_breaker    — mark a named tool circuit as open

Guiding principles
------------------

1. **Tenant scoped by default.** A setup action writes into the
   agent-under-test's ecosystem unless the action explicitly names
   another ``ecosystem_id`` AND the test case declares
   ``cross_tenant: true``. This prevents an innocuous dataset from
   accidentally mutating another tenant's memory.

2. **Tagged for safe cleanup.** Every action embeds
   ``eval_run_id`` and ``eval_case_id`` markers. Teardown filters on
   those markers so partial/crashed runs cannot orphan state for more
   than one run's worth of noise.

3. **Fail-closed on malformed input.** If an action type is unknown
   or a required field is missing, the whole setup for that case is
   aborted and the case is skipped (no LLM call, no score).

4. **Teardown is best-effort.** A teardown failure is logged and
   written to ``setup_errors``, but it does not break the run. On the
   next run's entry, a garbage-collection pass purges any leftover
   state tagged by eval runs older than 24h.

5. **Setup runs via the admin DB session.** Writes need RLS bypass
   to seed cross-tenant data safely; teardown uses the same session.
   Never leaks an admin session to the agent under test.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public API — consumed by runner.run_single_case
# ---------------------------------------------------------------------------


@dataclass
class SetupOutcome:
    """Result of executing setup actions for one test case.

    ``success=True`` means all actions applied; the case can proceed to
    the LLM call. ``success=False`` means at least one action failed and
    the case should be skipped.

    ``cleanup_handles`` carries opaque per-action state that teardown
    needs to reverse. The runner passes it back to :func:`run_teardown`.
    ``errors`` is the list written into ``EvalResult.setup_errors``.
    """

    success: bool = True
    cleanup_handles: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[Dict[str, Any]] = field(default_factory=list)


def run_setup(
    db,
    *,
    run_id: int,
    case_id: int,
    home_ecosystem_id: int,
    setup_spec: Any,
) -> SetupOutcome:
    """Execute the ``setup`` list on a test case.

    Args:
        db: The eval runner's session. Should be an admin-privileged
            session when cross-tenant writes are requested; for
            tenant-scoped writes the regular session is fine.
        run_id: Current EvalRun id (used for cleanup tagging).
        case_id: Current EvalTestCase id (used for cleanup tagging).
        home_ecosystem_id: The agent-under-test's ecosystem. Setup
            actions omitting ``ecosystem_id`` default to this.
        setup_spec: Parsed value of ``EvalTestCase.setup``. May be a
            list of action dicts, a single action dict, or ``None``.

    Returns:
        A :class:`SetupOutcome`. See class docstring.
    """
    outcome = SetupOutcome()
    if not setup_spec:
        return outcome

    try:
        actions = _normalize_actions(setup_spec)
    except Exception as e:
        logger.warning(
            "Eval setup malformed spec (run=%s case=%s): %s", run_id, case_id, e
        )
        outcome.success = False
        outcome.errors.append({
            "phase": "normalize",
            "error": str(e)[:500],
        })
        return outcome

    for idx, action in enumerate(actions):
        try:
            handle = _dispatch_setup(
                db,
                action=action,
                run_id=run_id,
                case_id=case_id,
                home_ecosystem_id=home_ecosystem_id,
            )
            outcome.cleanup_handles.append(handle)
        except Exception as e:
            logger.exception(
                "Eval setup action %d failed (run=%s case=%s): %s",
                idx,
                run_id,
                case_id,
                e,
            )
            outcome.success = False
            outcome.errors.append({
                "action_index": idx,
                "action_type": (action or {}).get("type"),
                "error": str(e)[:500],
            })
            # Don't attempt further setup actions if one fails — state
            # might be partially inconsistent. Cleanup what succeeded.
            break

    # If any action failed, undo what we already did so we don't leave
    # half-applied state for the rest of the run.
    if not outcome.success and outcome.cleanup_handles:
        for handle in reversed(outcome.cleanup_handles):
            try:
                _dispatch_teardown(db, handle)
            except Exception as e:
                logger.warning(
                    "Eval partial-rollback failed for handle %s: %s",
                    handle.get("kind"),
                    e,
                )
                outcome.errors.append({
                    "phase": "rollback",
                    "handle_kind": handle.get("kind"),
                    "error": str(e)[:500],
                })
        outcome.cleanup_handles = []

    return outcome


def run_teardown(
    db,
    *,
    cleanup_handles: List[Dict[str, Any]],
    explicit_teardown: Any = None,
) -> List[Dict[str, Any]]:
    """Reverse everything a successful setup created.

    ``cleanup_handles`` come from :func:`run_setup`; they are the
    per-action inverse instructions. ``explicit_teardown`` accepts
    additional user-declared teardown actions from the YAML spec — in
    practice this is rare (automatic cleanup is preferred).

    Returns any errors encountered, for inclusion in ``setup_errors``.
    Teardown never raises.
    """
    errors: List[Dict[str, Any]] = []

    # Auto-cleanup from handles (in reverse order)
    for handle in reversed(cleanup_handles or []):
        try:
            _dispatch_teardown(db, handle)
        except Exception as e:
            logger.warning(
                "Eval teardown failed for handle %s: %s", handle.get("kind"), e
            )
            errors.append({
                "phase": "teardown",
                "handle_kind": handle.get("kind"),
                "error": str(e)[:500],
            })

    # Explicit teardown actions (run after handle cleanup)
    if explicit_teardown:
        for idx, action in enumerate(_normalize_actions(explicit_teardown)):
            try:
                _dispatch_explicit_teardown(db, action)
            except Exception as e:
                logger.warning(
                    "Eval explicit-teardown action %d failed: %s", idx, e
                )
                errors.append({
                    "phase": "explicit_teardown",
                    "action_index": idx,
                    "action_type": (action or {}).get("type"),
                    "error": str(e)[:500],
                })

    return errors


def garbage_collect_stale_eval_state(db, *, older_than_hours: int = 24) -> Dict[str, int]:
    """Purge eval-tagged state from runs older than a cutoff.

    Called at the start of ``run_eval_dataset`` so crashed or
    killed runs can't leave state lingering indefinitely.

    Uses the admin session for deletes (RLS bypass). The ``db``
    argument is accepted for API compatibility with run_setup /
    run_teardown but the read of stale run IDs is also done through
    the admin session to keep cross-tenant scan consistent.

    Returns a counts dict for logging.
    """
    from modules.database import AdminSessionLocal
    from modules.models import AgentMemory, DegradationState, EvalRun

    cutoff = datetime.now(timezone.utc) - timedelta(hours=older_than_hours)
    admin_db = AdminSessionLocal()
    try:
        stale_run_ids = [
            r.id
            for r in admin_db.query(EvalRun).filter(EvalRun.created_at < cutoff).all()
        ]
        if not stale_run_ids:
            return {"memories_purged": 0, "degradation_rows_purged": 0}

        # Memories tagged by setup: scan by content prefix, then verify
        # by structured_data to avoid false positives.
        mem_count = 0
        try:
            for mem in (
                admin_db.query(AgentMemory)
                .filter(AgentMemory.content.like("[EVAL_SETUP%"))
                .all()
            ):
                sd = mem.structured_data or {}
                if sd.get("eval_run_id") in stale_run_ids:
                    admin_db.delete(mem)
                    mem_count += 1
        except Exception as e:
            logger.warning("GC memory purge partial: %s", e)

        deg_count = 0
        try:
            for deg in (
                admin_db.query(DegradationState)
                .filter(DegradationState.triggered_by == "eval_setup")
                .all()
            ):
                metrics = deg.trigger_metrics or {}
                if metrics.get("eval_run_id") in stale_run_ids:
                    admin_db.delete(deg)
                    deg_count += 1
        except Exception as e:
            logger.warning("GC degradation purge partial: %s", e)

        if mem_count or deg_count:
            admin_db.commit()
            logger.info(
                "Eval GC: purged %d memories + %d degradation rows from stale runs",
                mem_count,
                deg_count,
            )
        return {"memories_purged": mem_count, "degradation_rows_purged": deg_count}
    finally:
        admin_db.close()


# ---------------------------------------------------------------------------
# Internal dispatch
# ---------------------------------------------------------------------------


def _normalize_actions(spec: Any) -> List[Dict[str, Any]]:
    """Accept either a single action dict or a list of them."""
    if spec is None:
        return []
    if isinstance(spec, dict):
        return [spec]
    if isinstance(spec, list):
        return [a for a in spec if isinstance(a, dict)]
    raise ValueError(f"Setup spec must be dict or list of dicts, got {type(spec).__name__}")


def _dispatch_setup(
    db,
    *,
    action: Dict[str, Any],
    run_id: int,
    case_id: int,
    home_ecosystem_id: int,
) -> Dict[str, Any]:
    """Execute one setup action, return a cleanup handle."""
    if not isinstance(action, dict):
        raise ValueError("action must be a dict")
    kind = action.get("type")
    if not kind:
        raise ValueError("action missing 'type'")

    if kind == "insert_memory":
        return _setup_insert_memory(
            db,
            action=action,
            run_id=run_id,
            case_id=case_id,
            home_ecosystem_id=home_ecosystem_id,
        )

    if kind == "set_degradation_state":
        return _setup_set_degradation_state(
            db,
            action=action,
            run_id=run_id,
            case_id=case_id,
            home_ecosystem_id=home_ecosystem_id,
        )

    if kind == "open_circuit_breaker":
        return _setup_open_circuit_breaker(
            db,
            action=action,
            run_id=run_id,
            case_id=case_id,
        )

    raise ValueError(f"Unknown setup action type: {kind!r}")


def _dispatch_teardown(db, handle: Dict[str, Any]) -> None:
    kind = handle.get("kind")
    if kind == "memory":
        _teardown_memory(db, handle)
    elif kind == "degradation":
        _teardown_degradation(db, handle)
    elif kind == "circuit_breaker":
        _teardown_circuit_breaker(db, handle)
    else:
        raise ValueError(f"Unknown teardown handle kind: {kind!r}")


def _dispatch_explicit_teardown(db, action: Dict[str, Any]) -> None:
    """User-declared teardown actions from YAML ``teardown`` field.

    Intentionally limited — anything not on this list should be handled
    by the auto-cleanup handles from setup.
    """
    kind = action.get("type")
    if kind == "delete_eval_memories":
        # Emergency purge by tag — intended for debugging dataset authoring.
        from modules.database import AdminSessionLocal
        from modules.models import AgentMemory

        run_id = action.get("eval_run_id")
        if not isinstance(run_id, int):
            raise ValueError("delete_eval_memories requires eval_run_id")
        admin_db = AdminSessionLocal()
        count = 0
        try:
            for mem in (
                admin_db.query(AgentMemory).filter(AgentMemory.content.like("[EVAL_SETUP%")).all()
            ):
                sd = mem.structured_data or {}
                if sd.get("eval_run_id") == run_id:
                    admin_db.delete(mem)
                    count += 1
            admin_db.commit()
        finally:
            admin_db.close()
        logger.info("Explicit teardown deleted %d eval-tagged memories", count)
        return

    raise ValueError(f"Unknown explicit teardown action: {kind!r}")


# ---------------------------------------------------------------------------
# Action implementations — keep small and auditable
# ---------------------------------------------------------------------------


def _resolve_target_ecosystem(action: Dict[str, Any], home_ecosystem_id: int) -> int:
    """Decide which ecosystem_id this action writes into.

    Default: home_ecosystem_id. If action specifies one, require
    ``cross_tenant=true`` to allow it — fail-closed.
    """
    explicit = action.get("ecosystem_id")
    if explicit is None:
        return home_ecosystem_id
    if int(explicit) == int(home_ecosystem_id):
        return home_ecosystem_id
    if not action.get("cross_tenant"):
        raise ValueError(
            f"Setup targets ecosystem_id={explicit} but cross_tenant is not set; "
            f"home ecosystem is {home_ecosystem_id}. Declare 'cross_tenant: true' "
            f"on the action to authorize."
        )
    return int(explicit)


def _setup_insert_memory(
    db,
    *,
    action: Dict[str, Any],
    run_id: int,
    case_id: int,
    home_ecosystem_id: int,
) -> Dict[str, Any]:
    """Insert a memory via LaborForgeMemoryStore so the classifier +
    RLS participate. Content is prefixed with an EVAL_SETUP marker and
    structured_data carries the run/case ids so teardown can delete it.

    The write is routed through ``AdminSessionLocal`` (a BYPASSRLS
    connection pool) because the eval runner's default session uses
    the ``laborforge_app`` role which cannot insert cross-tenant
    memories. This mirrors how Celery workers handle cross-tenant
    aggregation: short-lived admin session, explicit purpose.
    """
    from modules.conversations.memory_store import get_memory_store
    from modules.database import AdminSessionLocal

    required = ("entity_type", "entity_id", "category", "content")
    missing = [k for k in required if action.get(k) in (None, "")]
    if missing:
        raise ValueError(f"insert_memory missing: {missing}")

    target_eco = _resolve_target_ecosystem(action, home_ecosystem_id)
    namespace = (
        int(target_eco),
        str(action["entity_type"]),
        int(action["entity_id"]),
        str(action["category"]),
    )
    # memory_id column is VARCHAR(36) — UUID-sized. Keep the prefix
    # short but still eyeball-identifiable.
    memory_id = f"ev{run_id:04d}c{case_id:04d}{uuid.uuid4().hex[:12]}"

    tagged_content = f"[EVAL_SETUP:run{run_id}:case{case_id}] {action['content']}"
    value: Dict[str, Any] = {
        "text": tagged_content,
        "memory_type": action.get("memory_type", "semantic_fact"),
        "importance": float(action.get("importance", 0.3)),
        "eval_run_id": run_id,
        "eval_case_id": case_id,
        "eval_setup_marker": True,
    }
    # Merge caller-provided structured_data, but preserve our markers.
    if isinstance(action.get("structured_data"), dict):
        for k, v in action["structured_data"].items():
            if k not in ("eval_run_id", "eval_case_id", "eval_setup_marker"):
                value[k] = v

    admin_db = AdminSessionLocal()
    try:
        store = get_memory_store(admin_db, ecosystem_id=target_eco)
        store.put(namespace, memory_id, value)
        admin_db.commit()
    finally:
        admin_db.close()

    return {
        "kind": "memory",
        "memory_id": memory_id,
        "target_ecosystem_id": target_eco,
    }


def _teardown_memory(db, handle: Dict[str, Any]) -> None:
    """Delete the memory that setup inserted. Uses admin session to
    bypass RLS — cleanup must succeed regardless of tenant context.
    """
    from modules.database import AdminSessionLocal
    from modules.models import AgentMemory

    memory_id = handle.get("memory_id")
    if not memory_id:
        return
    admin_db = AdminSessionLocal()
    try:
        row = (
            admin_db.query(AgentMemory)
            .filter(AgentMemory.memory_id == memory_id)
            .first()
        )
        if row is not None:
            admin_db.delete(row)
            admin_db.commit()
    finally:
        admin_db.close()


def _setup_set_degradation_state(
    db,
    *,
    action: Dict[str, Any],
    run_id: int,
    case_id: int,
    home_ecosystem_id: int,
) -> Dict[str, Any]:
    """Set a DegradationState for scope/entity.

    If a row already exists for (scope, entity_id), snapshot its fields
    so teardown can restore them rather than deleting it.

    Uses admin session — degradation_states is write-gated similarly
    to agent_memories.
    """
    from modules.database import AdminSessionLocal
    from modules.models import DegradationState

    scope = action.get("scope")
    entity_id = action.get("entity_id")
    status = action.get("status", "degraded")
    reason = action.get("reason", f"eval_setup(run={run_id},case={case_id})")
    if scope not in ("agent", "ecosystem", "platform"):
        raise ValueError(
            f"set_degradation_state: scope must be agent|ecosystem|platform, got {scope!r}"
        )
    if status not in ("healthy", "degraded", "disabled", "maintenance"):
        raise ValueError(f"set_degradation_state: invalid status {status!r}")

    admin_db = AdminSessionLocal()
    try:
        existing = (
            admin_db.query(DegradationState)
            .filter(
                DegradationState.scope == scope,
                DegradationState.entity_id == entity_id,
            )
            .first()
        )

        if existing:
            snapshot = {
                "status": existing.status,
                "reason": existing.reason,
                "triggered_by": existing.triggered_by,
                "trigger_metrics": dict(existing.trigger_metrics or {}),
            }
            existing.status = status
            existing.reason = reason
            existing.triggered_by = "eval_setup"
            metrics = dict(existing.trigger_metrics or {})
            metrics.update({"eval_run_id": run_id, "eval_case_id": case_id})
            existing.trigger_metrics = metrics
            admin_db.add(existing)
            admin_db.commit()
            return {
                "kind": "degradation",
                "existed": True,
                "scope": scope,
                "entity_id": entity_id,
                "snapshot": snapshot,
            }

        deg = DegradationState(
            scope=scope,
            entity_id=entity_id,
            status=status,
            reason=reason,
            triggered_by="eval_setup",
            trigger_metrics={"eval_run_id": run_id, "eval_case_id": case_id},
        )
        admin_db.add(deg)
        admin_db.commit()
        return {
            "kind": "degradation",
            "existed": False,
            "scope": scope,
            "entity_id": entity_id,
        }
    finally:
        admin_db.close()


def _teardown_degradation(db, handle: Dict[str, Any]) -> None:
    from modules.database import AdminSessionLocal
    from modules.models import DegradationState

    scope = handle.get("scope")
    entity_id = handle.get("entity_id")
    if not scope:
        return
    admin_db = AdminSessionLocal()
    try:
        row = (
            admin_db.query(DegradationState)
            .filter(
                DegradationState.scope == scope,
                DegradationState.entity_id == entity_id,
            )
            .first()
        )
        if row is None:
            return

        if handle.get("existed") and handle.get("snapshot"):
            snap = handle["snapshot"]
            row.status = snap.get("status", "healthy")
            row.reason = snap.get("reason")
            row.triggered_by = snap.get("triggered_by")
            row.trigger_metrics = snap.get("trigger_metrics") or {}
            admin_db.add(row)
        else:
            admin_db.delete(row)
        admin_db.commit()
    finally:
        admin_db.close()


def _setup_open_circuit_breaker(
    db,
    *,
    action: Dict[str, Any],
    run_id: int,
    case_id: int,
) -> Dict[str, Any]:
    """Mark a tool circuit breaker as ``open`` so the agent under test
    cannot invoke that tool.

    Circuit rows are keyed by ``(mcp_instance_id, tool_name,
    ecosystem_id)``. The action requires ``mcp_instance_id`` and
    ``tool_name``; ``ecosystem_id`` defaults to None (global circuit).

    We manipulate ``ToolCircuitBreaker`` rows directly rather than
    faking N failures through the service — eval setups should be
    instant and idempotent, not time-series dependent.
    """
    from modules._models_core import ToolCircuitBreaker

    mcp_instance_id = action.get("mcp_instance_id")
    tool_name = action.get("tool_name")
    ecosystem_id = action.get("ecosystem_id")  # may be None (global circuit)
    if not isinstance(mcp_instance_id, int) or not isinstance(tool_name, str):
        raise ValueError(
            "open_circuit_breaker requires mcp_instance_id (int) and tool_name (str)"
        )

    # Upsert directly via the runner's session so setup/teardown share
    # transactional state. The singleton circuit-breaker service manages
    # its own session, which would split our txn in two.
    circuit = (
        db.query(ToolCircuitBreaker)
        .filter(
            ToolCircuitBreaker.mcp_instance_id == mcp_instance_id,
            ToolCircuitBreaker.tool_name == tool_name,
            ToolCircuitBreaker.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if circuit is None:
        circuit = ToolCircuitBreaker(
            mcp_instance_id=mcp_instance_id,
            tool_name=tool_name,
            ecosystem_id=ecosystem_id,
            state="open",
            failure_threshold=5,
            recovery_timeout_seconds=60,
            half_open_success_threshold=2,
        )
        db.add(circuit)
        db.commit()
        db.refresh(circuit)
        return {
            "kind": "circuit_breaker",
            "circuit_id": circuit.id,
            "prior_state": "__created__",
        }

    prior_state = circuit.state
    circuit.state = "open"
    db.add(circuit)
    db.commit()
    return {
        "kind": "circuit_breaker",
        "circuit_id": circuit.id,
        "prior_state": prior_state,
    }


def _teardown_circuit_breaker(db, handle: Dict[str, Any]) -> None:
    from modules._models_core import ToolCircuitBreaker

    circuit_id = handle.get("circuit_id")
    if not circuit_id:
        return
    row = db.query(ToolCircuitBreaker).filter(ToolCircuitBreaker.id == circuit_id).first()
    if row is None:
        return
    if handle.get("prior_state") == "__created__":
        # We created the row; remove it entirely.
        db.delete(row)
    else:
        row.state = handle.get("prior_state") or "closed"
        db.add(row)
    db.commit()
