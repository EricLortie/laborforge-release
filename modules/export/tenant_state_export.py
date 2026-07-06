"""
Tenant-state snapshot exporter.

Exports a single ecosystem's full operational state to the on-disk
package format defined by :class:`TenantStatePackageReader`. The
resulting directory is:

    snapshots/<ecosystem-slug>-<snapshot-timestamp>/
        manifest.json             (signed Ed25519)
        ecosystem.yaml            (ecosystem row)
        agents/<slug>.yaml        (one file per agent)
        memories.json             (all memories, one JSON array)
        eval-state/
            datasets.json         (eval_datasets rows + baseline pins)
            runs.json             (eval_runs rows)
            results.json          (eval_results rows)
        degradation/
            states.json
            events.json
        timeline/
            events.json

Sections NOT included in v1 (will be added in follow-up commits):
    conversations, messages, memberships, checkpoints, content,
    versioning, cost records.

The v1 focus is the gap entities — the state no existing exporter
covers today. Ecosystem / agents are included because they are tiny,
required for restore, and already have natural YAML serialization.

Guarantees
----------

- Cross-tenant reads use ``AdminSessionLocal`` (BYPASSRLS). The
  caller's session is used for non-sensitive reads only; privileged
  reads open a short-lived admin session.
- Row counts written to ``manifest.sections`` match the row counts
  present on disk after export completes. Exceptions during any
  section exporter bubble up and abort the whole export (no partial
  snapshots).
- Manifest is signed via ``ManifestSigner`` before being written to
  disk, using the canonical platform keys at ``keys/manifest_private.pem``.
- Schema version is captured from ``alembic_version`` at export time
  so the importer can gate against receiver schema drift.
- Embeddings are serialized as native JSON lists. No base64 /
  binary. A 10K-memory tenant produces ~60MB of memories.json;
  acceptable for v1, optimizable later.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import yaml
from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Supported sections
# ---------------------------------------------------------------------------
# Ordered so that manifest.sections reads top-to-bottom in the order
# a human would want to see them (identity -> agents -> learned state
# -> operational history). Order is NOT import ordering; the importer
# handles FK dependencies separately.

# The ecosystem row itself is always written as ecosystem.yaml — it's
# required for a valid snapshot, not a configurable section. Everything
# else is opt-in-by-default but may be excluded via the ``include``
# argument to :func:`export_tenant_state`.
DEFAULT_SECTIONS: Tuple[str, ...] = (
    "agents",
    "memories",
    "eval_baselines",
    "eval_runs",
    "eval_results",
    "degradation_states",
    "degradation_events",
    "timeline_events",
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


@dataclass
class ExportResult:
    """Summary of one export run."""

    package_path: Path
    manifest_path: Path
    ecosystem_slug: str
    ecosystem_id: int
    schema_version: str
    snapshot_at: str
    sections: Dict[str, Optional[int]] = field(default_factory=dict)
    signed: bool = False
    bytes_written: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "package_path": str(self.package_path),
            "manifest_path": str(self.manifest_path),
            "ecosystem_slug": self.ecosystem_slug,
            "ecosystem_id": self.ecosystem_id,
            "schema_version": self.schema_version,
            "snapshot_at": self.snapshot_at,
            "sections": self.sections,
            "signed": self.signed,
            "bytes_written": self.bytes_written,
        }


def export_tenant_state(
    ecosystem_slug: str,
    output_dir: Path,
    *,
    include: Optional[List[str]] = None,
    sign: bool = True,
    signer_name: str = "LaborForge Platform <platform@laborforge.com>",
) -> ExportResult:
    """Export one ecosystem's full operational state.

    Args:
        ecosystem_slug: Slug of the ecosystem to export.
        output_dir: Parent directory — the snapshot subdirectory is
            created inside it as ``{slug}-{yyyymmddThhmmssZ}``.
        include: Optional list of section names to export. Defaults
            to :data:`DEFAULT_SECTIONS`. Sections not listed are
            declared as None in ``manifest.sections`` (excluded).
        sign: Sign the manifest with the platform signing key (the
            default). Set False for development snapshots that don't
            need to be transportable.
        signer_name: Identity string baked into signature_metadata.

    Returns:
        :class:`ExportResult` describing what was written.

    Raises:
        ValueError if the ecosystem slug is unknown, or any section
        exporter fails partway through (no partial snapshots are
        retained; the output directory is removed on failure).
    """
    from modules.database import AdminSessionLocal
    from modules.models import Ecosystem

    include_set = set(include) if include is not None else set(DEFAULT_SECTIONS)

    # Open a dedicated admin session for the whole export — cross-
    # tenant reads + BYPASSRLS + a single point-in-time snapshot
    # view. Closed in the try/finally.
    admin_db = AdminSessionLocal()
    try:
        eco = admin_db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
        if eco is None:
            raise ValueError(f"No ecosystem with slug={ecosystem_slug!r}")

        snapshot_at = datetime.now(timezone.utc)
        snapshot_tag = snapshot_at.strftime("%Y%m%dT%H%M%SZ")
        package_name = f"{ecosystem_slug}-{snapshot_tag}"
        package_path = Path(output_dir) / package_name
        package_path.mkdir(parents=True, exist_ok=False)

        logger.info(
            "Exporting tenant-state: eco=%s(id=%d) -> %s",
            ecosystem_slug,
            eco.id,
            package_path,
        )

        schema_version = _read_alembic_head(admin_db)

        # The ecosystem row is always written — not a configurable
        # section, not present in manifest.sections.
        _export_ecosystem(admin_db, eco, package_path)

        # Per-section exporters. Each returns an int row count (0 =
        # present-but-empty) or None (section excluded). We dispatch
        # in a table rather than if/elif so adding a new section is
        # one tuple entry.
        exporters: Dict[str, Callable[..., Optional[int]]] = {
            "agents":             lambda: _export_agents(admin_db, eco, package_path),
            "memories":           lambda: _export_memories(admin_db, eco, package_path),
            "eval_baselines":     lambda: _export_eval_datasets(admin_db, eco, package_path),
            "eval_runs":          lambda: _export_eval_runs(admin_db, eco, package_path),
            "eval_results":       lambda: _export_eval_results(admin_db, eco, package_path),
            "degradation_states": lambda: _export_degradation_states(admin_db, eco, package_path),
            "degradation_events": lambda: _export_degradation_events(admin_db, eco, package_path),
            "timeline_events":    lambda: _export_timeline_events(admin_db, eco, package_path),
        }

        sections: Dict[str, Optional[int]] = {}
        try:
            for section, fn in exporters.items():
                if section not in include_set:
                    sections[section] = None
                    continue
                count = fn()
                sections[section] = count
                logger.info("  section %-22s -> %s rows", section, count)
        except Exception:
            # Abort cleanly — remove the partial snapshot so
            # callers can retry without colliding.
            import shutil
            logger.exception(
                "Export failed; removing partial snapshot %s", package_path
            )
            shutil.rmtree(package_path, ignore_errors=True)
            raise

        # Build & write manifest
        manifest = _build_manifest(
            ecosystem=eco,
            package_id=package_name,
            snapshot_at=snapshot_at,
            schema_version=schema_version,
            sections=sections,
        )
        signed = False
        if sign:
            manifest = _sign_manifest(manifest, signer_name=signer_name)
            signed = bool(manifest.get("signature"))
        manifest_path = package_path / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2, sort_keys=False, default=str),
            encoding="utf-8",
        )

        bytes_written = _dir_size_bytes(package_path)
        result = ExportResult(
            package_path=package_path,
            manifest_path=manifest_path,
            ecosystem_slug=ecosystem_slug,
            ecosystem_id=int(eco.id),
            schema_version=schema_version,
            snapshot_at=snapshot_at.isoformat(),
            sections=sections,
            signed=signed,
            bytes_written=bytes_written,
        )
        logger.info(
            "Tenant-state export complete: %s (signed=%s, %d bytes)",
            package_path, signed, bytes_written,
        )
        return result
    finally:
        admin_db.close()


# ---------------------------------------------------------------------------
# Manifest helpers
# ---------------------------------------------------------------------------


def _read_alembic_head(db: Session) -> str:
    """Return the current Alembic migration head from the DB."""
    row = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    if not row:
        raise RuntimeError("alembic_version table is empty; is the DB migrated?")
    return str(row)


def _build_manifest(
    *,
    ecosystem,
    package_id: str,
    snapshot_at: datetime,
    schema_version: str,
    sections: Dict[str, Optional[int]],
) -> Dict[str, Any]:
    """Build the manifest dict (unsigned)."""
    # Instance id — read from imports/packages/platform/system/instance_config.yaml
    # if available. Fall back to "unknown" so exports still work without
    # the config file (test / early-dev scenarios).
    instance_id = _read_instance_id() or "unknown"

    return {
        "format_version": "1.0",
        "package_id": package_id,
        "display_name": f"{ecosystem.name} operational snapshot @ {snapshot_at.isoformat()}",
        "description": (
            f"Tenant-state snapshot of ecosystem {ecosystem.slug!r} "
            f"(id={ecosystem.id}) from instance {instance_id}."
        ),
        "version": f"{schema_version}+{int(snapshot_at.timestamp())}",
        "package_type": "tenant-state",
        "author": "LaborForge",
        "license": "private",
        "created_at": snapshot_at.date().isoformat(),
        "requires": [],
        "tags": ["tenant-state", "snapshot", ecosystem.slug],
        # Tenant-state specific
        "source_ecosystem_slug": ecosystem.slug,
        "source_ecosystem_id": int(ecosystem.id),
        "source_instance_id": instance_id,
        "snapshot_at": snapshot_at.isoformat(),
        "schema_version": schema_version,
        "sections": sections,
        "redacted": False,
        "redaction_policy": None,
    }


def _read_instance_id() -> Optional[str]:
    """Best-effort instance id lookup from instance_config.yaml."""
    candidates = [
        Path(__file__).resolve().parent.parent.parent
        / "imports" / "packages" / "platform" / "system" / "instance_config.yaml",
    ]
    for p in candidates:
        if not p.exists():
            continue
        try:
            cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            return (cfg.get("instance") or {}).get("id")
        except Exception as e:
            logger.warning("Could not read instance_config.yaml: %s", e)
            return None
    return None


def _sign_manifest(manifest: Dict[str, Any], *, signer_name: str) -> Dict[str, Any]:
    """Sign the manifest dict using the platform signing key."""
    from modules.import_package.signature_verifier import ManifestSigner

    repo_root = Path(__file__).resolve().parent.parent.parent
    private_key_path = repo_root / "keys" / "manifest_private.pem"
    if not private_key_path.exists():
        logger.warning(
            "Signing key not found at %s; manifest will be unsigned",
            private_key_path,
        )
        return manifest
    signer = ManifestSigner(private_key_path=private_key_path)
    return signer.sign_manifest_dict(manifest, signer_name=signer_name)


def _dir_size_bytes(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


# ---------------------------------------------------------------------------
# Section exporters
# ---------------------------------------------------------------------------
#
# Each exporter writes its section's file(s) into `package_path` and
# returns the row count written. All reads use the `db` session passed
# in — expected to be an admin session, but not enforced here (the
# orchestrator decides).
#
# Row serialization is intentionally column-explicit rather than a
# generic `to_dict()` helper. Verbose but makes schema changes visible
# in code review (add/remove a column → diff this file).


def _export_ecosystem(db: Session, eco, package_path: Path) -> int:
    """Write ecosystem.yaml. Returns 1 (always one row)."""
    payload: Dict[str, Any] = {
        "id": eco.id,
        "slug": eco.slug,
        "canonical_id": getattr(eco, "canonical_id", None),
        "name": eco.name,
        "description": eco.description,
        "system_prompt": eco.system_prompt,
        "ecosystem_prompt": eco.ecosystem_prompt,
        "logo_url": eco.logo_url,
        "cover_photo_url": eco.cover_photo_url,
        "website_url": eco.website_url,
        "contact_email": eco.contact_email,
        "settings": eco.settings or {},
        "default_tools": eco.default_tools or [],
        "default_jobs": eco.default_jobs or [],
        "is_active": bool(eco.is_active),
        "is_platform": bool(eco.is_platform),
        "listed": bool(eco.listed),
        "indexable": bool(eco.indexable),
        "featured": bool(eco.featured),
        "verified": bool(eco.verified),
        "access_level": eco.access_level,
        "tags": eco.tags or [],
        "categories": eco.categories or [],
        "created_at": _iso(eco.created_at),
        "updated_at": _iso(eco.updated_at),
    }
    (package_path / "ecosystem.yaml").write_text(
        yaml.safe_dump(payload, sort_keys=False), encoding="utf-8"
    )
    return 1


def _export_agents(db: Session, eco, package_path: Path) -> int:
    """Write agents/<slug>.yaml for every agent in this ecosystem."""
    from modules.models import Agent

    agents_dir = package_path / "agents"
    agents_dir.mkdir(exist_ok=True)
    count = 0
    for a in db.query(Agent).filter(Agent.ecosystem_id == eco.id).all():
        payload = {
            "id": a.id,
            "slug": a.slug,
            "name": a.name,
            "email": a.email,
            "persona": a.persona,
            "instructions": a.instructions,
            "model": a.model,
            "provider": a.provider,
            "response_format": getattr(a, "response_format", None),
            "capabilities": a.capabilities or [],
            "tools": a.tools or [],
            "confidence": a.confidence,
            "memory_scope": a.memory_scope,
            "enabled": bool(a.enabled),
            "is_platform_agent": bool(a.is_platform_agent),
            "ecosystem_id": a.ecosystem_id,
            "tags": a.tags or [],
            "created_at": _iso(a.created_at),
            "updated_at": _iso(a.updated_at),
        }
        (agents_dir / f"{a.slug}.yaml").write_text(
            yaml.safe_dump(payload, sort_keys=False), encoding="utf-8"
        )
        count += 1
    return count


def _export_memories(db: Session, eco, package_path: Path) -> int:
    """Write memories.json — one JSON array with every memory row.

    Uses the session passed in; caller is responsible for making it
    admin-privileged for RLS bypass.

    Embeddings are serialized as list[float]. No base64.
    """
    from modules.models import AgentMemory

    rows: List[Dict[str, Any]] = []
    for m in db.query(AgentMemory).filter(AgentMemory.ecosystem_id == eco.id).all():
        rows.append({
            "id": m.id,
            "memory_id": m.memory_id,
            "ecosystem_id": m.ecosystem_id,
            "entity_type": m.entity_type,
            "entity_id": m.entity_id,
            "memory_category": m.memory_category,
            "memory_type": m.memory_type,
            "tier": m.tier,
            "schema_version": m.schema_version,
            "content": m.content,
            "content_hash": m.content_hash,
            "structured_data": m.structured_data,
            # pgvector returns numpy float32 values; coerce to native
            # Python floats so json.dumps doesn't trip on them.
            "embedding": [float(x) for x in m.embedding] if m.embedding is not None else None,
            "temporal_context": m.temporal_context,
            "source_conversation_id": m.source_conversation_id,
            "source_message_id": m.source_message_id,
            "about_entity_type": m.about_entity_type,
            "about_entity_id": m.about_entity_id,
            "is_institutional": bool(m.is_institutional) if m.is_institutional is not None else None,
            "importance_score": m.importance_score,
            "occurrence_count": m.occurrence_count,
            "valid_from": _iso(m.valid_from),
            "valid_to": _iso(m.valid_to),
            "superseded_by_memory_id": m.superseded_by_memory_id,
            "supersedes_memory_id": m.supersedes_memory_id,
            "write_capability": m.write_capability,
            "extracted_at": _iso(m.extracted_at),
            "created_at": _iso(m.created_at),
            "updated_at": _iso(m.updated_at),
            "expires_at": _iso(m.expires_at),
            "requires_verification": bool(m.requires_verification) if m.requires_verification is not None else None,
        })
    (package_path / "memories.json").write_text(
        json.dumps(rows, ensure_ascii=False), encoding="utf-8"
    )
    return len(rows)


def _export_eval_datasets(db: Session, eco, package_path: Path) -> int:
    """Write eval-state/datasets.json — includes baseline_run_id pins.

    Eval datasets are not themselves tenant-scoped (admin-owned) in
    the current schema, so we export ALL datasets with their current
    baseline pins. The importer may accept or filter on restore.
    """
    from modules.models import EvalDataset, EvalTestCase

    (package_path / "eval-state").mkdir(exist_ok=True)
    rows: List[Dict[str, Any]] = []
    for d in db.query(EvalDataset).all():
        cases = [
            {
                "id": tc.id,
                "name": tc.name,
                "input_text": tc.input_text,
                "expected_behavior": tc.expected_behavior,
                "expected_keywords": tc.expected_keywords,
                "expected_tool_calls": tc.expected_tool_calls,
                "setup": tc.setup,
                "teardown": tc.teardown,
                "difficulty": tc.difficulty,
                "tags": tc.tags,
                "order_index": tc.order_index,
                "is_active": bool(tc.is_active),
            }
            for tc in db.query(EvalTestCase).filter(EvalTestCase.dataset_id == d.id).all()
        ]
        rows.append({
            "id": d.id,
            "slug": d.slug,
            "name": d.name,
            "description": d.description,
            "agent_slug": d.agent_slug,
            "ecosystem_id": d.ecosystem_id,
            "rubric": d.rubric,
            "baseline_run_id": d.baseline_run_id,
            "is_active": bool(d.is_active),
            "source": d.source,
            "tags": d.tags,
            "test_cases": cases,
            "created_at": _iso(d.created_at),
            "updated_at": _iso(d.updated_at),
        })
    (package_path / "eval-state" / "datasets.json").write_text(
        json.dumps(rows, ensure_ascii=False), encoding="utf-8"
    )
    return len(rows)


def _export_eval_runs(db: Session, eco, package_path: Path) -> int:
    """Write eval-state/runs.json."""
    from modules.models import EvalRun

    (package_path / "eval-state").mkdir(exist_ok=True)
    rows: List[Dict[str, Any]] = []
    for r in db.query(EvalRun).all():
        rows.append({
            "id": r.id,
            "dataset_id": r.dataset_id,
            "agent_slug": r.agent_slug,
            "agent_id": r.agent_id,
            "ecosystem_id": r.ecosystem_id,
            "provider": r.provider,
            "model": r.model,
            "prompt_stable_hash": r.prompt_stable_hash,
            "prompt_total_tokens": r.prompt_total_tokens,
            "status": r.status,
            "total_cases": r.total_cases,
            "passed_cases": r.passed_cases,
            "failed_cases": r.failed_cases,
            "skipped_cases": r.skipped_cases,
            "overall_score": r.overall_score,
            "total_tokens": r.total_tokens,
            "total_cost_usd": r.total_cost_usd,
            "duration_ms": r.duration_ms,
            "baseline_delta": r.baseline_delta,
            "regression_severity": r.regression_severity,
            "triggered_by": r.triggered_by,
            "run_metadata": r.run_metadata,
            "created_at": _iso(r.created_at),
            "completed_at": _iso(r.completed_at),
        })
    (package_path / "eval-state" / "runs.json").write_text(
        json.dumps(rows, ensure_ascii=False), encoding="utf-8"
    )
    return len(rows)


def _export_eval_results(db: Session, eco, package_path: Path) -> int:
    """Write eval-state/results.json."""
    from modules.models import EvalResult

    (package_path / "eval-state").mkdir(exist_ok=True)
    rows: List[Dict[str, Any]] = []
    for r in db.query(EvalResult).all():
        rows.append({
            "id": r.id,
            "run_id": r.run_id,
            "test_case_id": r.test_case_id,
            "response_text": r.response_text,
            "tools_called": r.tools_called,
            "scores": r.scores,
            "overall_score": r.overall_score,
            "reasoning": r.reasoning,
            "passed": r.passed,
            "keyword_hits": r.keyword_hits,
            "tool_call_hits": r.tool_call_hits,
            "tokens_used": r.tokens_used,
            "cost_usd": r.cost_usd,
            "latency_ms": r.latency_ms,
            "error": r.error,
            "setup_errors": r.setup_errors,
            "created_at": _iso(r.created_at),
        })
    (package_path / "eval-state" / "results.json").write_text(
        json.dumps(rows, ensure_ascii=False), encoding="utf-8"
    )
    return len(rows)


def _export_degradation_states(db: Session, eco, package_path: Path) -> int:
    """Write degradation/states.json for scope=agent/ecosystem rows
    belonging to this tenant.

    Platform-scoped rows (scope='platform') are global and excluded —
    they belong to a platform-state export, not a tenant snapshot.
    """
    from modules.models import DegradationState

    (package_path / "degradation").mkdir(exist_ok=True)
    rows: List[Dict[str, Any]] = []
    # Per tenant: any agent-scoped rows for agents in this eco, plus
    # ecosystem-scoped rows for this eco itself.
    from modules.models import Agent
    agent_ids = [a.id for a in db.query(Agent).filter(Agent.ecosystem_id == eco.id).all()]
    candidates = db.query(DegradationState).filter(
        ((DegradationState.scope == "agent") & (DegradationState.entity_id.in_(agent_ids)))
        | ((DegradationState.scope == "ecosystem") & (DegradationState.entity_id == eco.id))
    ).all() if agent_ids else db.query(DegradationState).filter(
        (DegradationState.scope == "ecosystem") & (DegradationState.entity_id == eco.id)
    ).all()
    for d in candidates:
        rows.append({
            "id": d.id,
            "scope": d.scope,
            "entity_id": d.entity_id,
            "status": d.status,
            "reason": d.reason,
            "triggered_by": d.triggered_by,
            "trigger_metrics": d.trigger_metrics,
            "threshold_key": d.threshold_key,
            "threshold_value": d.threshold_value,
            "actual_value": d.actual_value,
            "degraded_at": _iso(d.degraded_at),
            "disabled_at": _iso(d.disabled_at),
            "recovered_at": _iso(d.recovered_at),
            "recovery_mode": d.recovery_mode,
            "recovery_attempts": d.recovery_attempts,
            "created_at": _iso(d.created_at),
        })
    (package_path / "degradation" / "states.json").write_text(
        json.dumps(rows, ensure_ascii=False), encoding="utf-8"
    )
    return len(rows)


def _export_degradation_events(db: Session, eco, package_path: Path) -> int:
    """Write degradation/events.json scoped to this tenant."""
    # DegradationEvent model may or may not be present depending on
    # schema version; be defensive.
    try:
        from modules.models import DegradationEvent
    except ImportError:
        (package_path / "degradation").mkdir(exist_ok=True)
        (package_path / "degradation" / "events.json").write_text("[]", encoding="utf-8")
        return 0

    (package_path / "degradation").mkdir(exist_ok=True)
    rows: List[Dict[str, Any]] = []
    from modules.models import Agent
    agent_ids = [a.id for a in db.query(Agent).filter(Agent.ecosystem_id == eco.id).all()]

    events_q = db.query(DegradationEvent)
    if hasattr(DegradationEvent, "ecosystem_id"):
        events_q = events_q.filter(DegradationEvent.ecosystem_id == eco.id)
    elif hasattr(DegradationEvent, "entity_id") and agent_ids:
        events_q = events_q.filter(DegradationEvent.entity_id.in_(agent_ids))

    # Introspect columns at runtime rather than hardcoding names —
    # the schema varies by version (from_status/to_status in some
    # revisions, previous_status/new_status in others). hasattr on a
    # hardcoded list silently drops mismatches, producing exports
    # that re-import with NOT-NULL violations.
    col_names = [c.name for c in DegradationEvent.__table__.columns]
    for e in events_q.all():
        row: Dict[str, Any] = {}
        for col in col_names:
            val = getattr(e, col, None)
            if isinstance(val, datetime):
                val = val.isoformat()
            row[col] = val
        rows.append(row)
    (package_path / "degradation" / "events.json").write_text(
        json.dumps(rows, ensure_ascii=False), encoding="utf-8"
    )
    return len(rows)


def _export_timeline_events(db: Session, eco, package_path: Path) -> int:
    """Write timeline/events.json scoped to this tenant."""
    # Timeline model name varies; try the most common candidates.
    try:
        from modules.models import TimelineEvent  # type: ignore
    except ImportError:
        try:
            from modules.models import Event as TimelineEvent  # type: ignore
        except ImportError:
            (package_path / "timeline").mkdir(exist_ok=True)
            (package_path / "timeline" / "events.json").write_text("[]", encoding="utf-8")
            return 0

    (package_path / "timeline").mkdir(exist_ok=True)
    rows: List[Dict[str, Any]] = []
    q = db.query(TimelineEvent)
    if hasattr(TimelineEvent, "ecosystem_id"):
        q = q.filter(TimelineEvent.ecosystem_id == eco.id)
    for ev in q.all():
        row: Dict[str, Any] = {"id": getattr(ev, "id", None)}
        # Copy every primitive column present. The importer only needs
        # a subset; preserving everything keeps the export round-trippable.
        for attr in vars(ev).keys():
            if attr.startswith("_"):
                continue
            v = getattr(ev, attr, None)
            if isinstance(v, datetime):
                v = v.isoformat()
            row[attr] = v
        rows.append(row)
    (package_path / "timeline" / "events.json").write_text(
        json.dumps(rows, ensure_ascii=False, default=str), encoding="utf-8"
    )
    return len(rows)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _iso(dt) -> Optional[str]:
    """datetime -> ISO-8601 string (or None)."""
    if dt is None:
        return None
    if isinstance(dt, str):
        return dt
    try:
        return dt.isoformat()
    except Exception:
        return str(dt)
