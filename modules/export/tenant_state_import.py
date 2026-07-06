"""
Tenant-state snapshot importer.

Restores an ecosystem's operational state from a signed package
produced by :mod:`tenant_state_export`. Supports two modes:

- **restore**: match by original ``source_ecosystem_id``. The
  matching ecosystem in the receiver must either not exist (then
  it's created with the original id) or be the literal same
  ecosystem (then its rows are reconciled). Used for disaster
  recovery and reset-with-preservation — the common path.

- **migrate**: create a brand-new ecosystem (new integer id) and
  remap every foreign-key reference in the imported data via a
  slug-keyed translation table. Used for cross-instance transport.
  More work, more ways to go wrong, opt-in.

Safety invariants
-----------------

- Signature verification is REQUIRED before any row is touched.
  Missing or invalid signature aborts the import. Override with
  ``verify_signature=False`` only for local development.
- Schema version must match the receiver's Alembic head. Mismatch
  aborts with the receiver's version in the error message. Override
  with ``force_schema_mismatch=True`` only after reading the two
  versions' migration diffs.
- All writes use ``AdminSessionLocal`` (BYPASSRLS). The importer is
  a strictly privileged operation — no tenant-filtered session is
  acceptable.
- Idempotency: re-importing the same snapshot into a DB where the
  target rows already exist MUST NOT raise. In restore mode,
  existing rows are left alone unless explicitly flagged via
  ``overwrite_existing=True``. In migrate mode, the FK remapping
  table ensures every import creates fresh rows.
- No partial imports on failure. The importer opens one admin
  session and commits at the end; any exception rolls the whole
  thing back.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result / options types
# ---------------------------------------------------------------------------


# memory_embedding_mode values. ``re_embed`` is the safe default --
# pgvector embeddings are dimensionality + model specific, so blindly
# carrying a source vector into a stack that uses a different embedding
# model produces matrices that look right but retrieve garbage. Re-embed
# against the target stack's current embedding config and the math stays
# honest. ``keep_source`` is opt-in for stack-equivalent transports
# (disaster recovery into a same-version standby). ``skip`` leaves the
# column NULL -- fast, but memories are non-searchable until a separate
# backfill runs.
MEMORY_EMBEDDING_MODES = ("re_embed", "keep_source", "skip")


@dataclass
class ImportOptions:
    mode: str = "restore"                         # "restore" | "migrate"
    verify_signature: bool = True
    force_schema_mismatch: bool = False
    overwrite_existing: bool = False
    sections: Optional[List[str]] = None          # None = import all that are present
    memory_embedding_mode: str = "re_embed"       # see MEMORY_EMBEDDING_MODES


@dataclass
class ImportResult:
    package_path: Path
    mode: str
    ecosystem_slug: str
    ecosystem_id: int                             # final id in receiver (same as source in restore mode, new in migrate)
    source_ecosystem_id: int
    schema_version: str
    snapshot_at: str
    rows_restored: Dict[str, int] = field(default_factory=dict)
    rows_skipped: Dict[str, int] = field(default_factory=dict)
    id_remapping: Dict[str, Dict[int, int]] = field(default_factory=dict)  # {"agent": {old_id: new_id}, ...}
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "package_path": str(self.package_path),
            "mode": self.mode,
            "ecosystem_slug": self.ecosystem_slug,
            "ecosystem_id": self.ecosystem_id,
            "source_ecosystem_id": self.source_ecosystem_id,
            "schema_version": self.schema_version,
            "snapshot_at": self.snapshot_at,
            "rows_restored": self.rows_restored,
            "rows_skipped": self.rows_skipped,
            "id_remapping": {k: dict(v) for k, v in self.id_remapping.items()},
            "warnings": self.warnings,
        }


class TenantStateImportError(Exception):
    """Raised for any refused-pre-flight or hard-fail during import."""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def import_tenant_state(
    package_path: Path,
    *,
    mode: str = "restore",
    verify_signature: bool = True,
    force_schema_mismatch: bool = False,
    overwrite_existing: bool = False,
    sections: Optional[List[str]] = None,
    memory_embedding_mode: str = "re_embed",
) -> ImportResult:
    """Import a tenant-state snapshot into the receiver database.

    See module docstring for the semantics of restore vs migrate,
    and the safety invariants enforced here.

    ``memory_embedding_mode`` controls how the importer populates the
    pgvector ``embedding`` column on imported memories. See
    :data:`MEMORY_EMBEDDING_MODES` for the allowed values and rationale.
    Default is ``"re_embed"`` -- the safe choice across embedding-model
    changes between source and target.
    """
    from modules.database import AdminSessionLocal
    from modules.import_package.reader import TenantStatePackageReader

    if memory_embedding_mode not in MEMORY_EMBEDDING_MODES:
        raise TenantStateImportError(
            f"Unknown memory_embedding_mode {memory_embedding_mode!r}; "
            f"expected one of {MEMORY_EMBEDDING_MODES}"
        )

    package_path = Path(package_path)
    opts = ImportOptions(
        mode=mode,
        verify_signature=verify_signature,
        force_schema_mismatch=force_schema_mismatch,
        overwrite_existing=overwrite_existing,
        sections=sections,
        memory_embedding_mode=memory_embedding_mode,
    )

    reader = TenantStatePackageReader(package_path)
    errs = reader.validate()
    if errs:
        raise TenantStateImportError(
            f"Package failed structural validation: {errs}"
        )

    # --- Preflight: signature + schema version ---
    if opts.verify_signature:
        _verify_signature_or_fail(package_path)
    else:
        logger.warning(
            "Signature verification SKIPPED for %s "
            "(verify_signature=False) — dev-only path", package_path
        )

    admin_db = AdminSessionLocal()
    try:
        receiver_schema = _read_alembic_head(admin_db)
        if reader.schema_version != receiver_schema and not opts.force_schema_mismatch:
            raise TenantStateImportError(
                f"Schema mismatch: snapshot at {reader.schema_version!r}, "
                f"receiver at {receiver_schema!r}. Pass "
                f"force_schema_mismatch=True to override after reviewing "
                f"the migration diff."
            )

        if opts.mode not in ("restore", "migrate"):
            raise TenantStateImportError(
                f"Unknown mode {opts.mode!r}; expected 'restore' or 'migrate'"
            )

        logger.info(
            "Importing tenant-state: eco=%s(source_id=%d) mode=%s from %s",
            reader.source_ecosystem_slug,
            reader.manifest.source_ecosystem_id,
            opts.mode,
            package_path,
        )

        # --- Resolve target ecosystem ---
        target_eco, remapping = _resolve_target_ecosystem(
            admin_db, reader, package_path, opts
        )

        result = ImportResult(
            package_path=package_path,
            mode=opts.mode,
            ecosystem_slug=target_eco.slug,
            ecosystem_id=int(target_eco.id),
            source_ecosystem_id=int(reader.manifest.source_ecosystem_id),
            schema_version=reader.schema_version,
            snapshot_at=reader.snapshot_at,
            id_remapping=remapping,
        )
        if target_eco.id != reader.manifest.source_ecosystem_id:
            result.warnings.append(
                f"Ecosystem id remapped: "
                f"{reader.manifest.source_ecosystem_id} -> {target_eco.id} "
                f"(mode={opts.mode})"
            )

        # --- Section importers ---
        # Order matters: dependencies first. Agents must exist before
        # memories / eval_runs / degradation_states can reference them.
        section_importers = [
            ("agents",             _import_agents),
            ("memories",           _import_memories),
            ("eval_baselines",     _import_eval_datasets),
            ("eval_runs",          _import_eval_runs),
            ("eval_results",       _import_eval_results),
            ("degradation_states", _import_degradation_states),
            ("degradation_events", _import_degradation_events),
            ("timeline_events",    _import_timeline_events),
        ]
        present = reader.manifest.sections or {}
        requested = set(opts.sections) if opts.sections is not None else None

        for section, fn in section_importers:
            if requested is not None and section not in requested:
                result.rows_skipped[section] = 0
                continue
            row_count = present.get(section)
            if row_count is None:
                # Declared-excluded; nothing to do.
                continue
            logger.info("  restoring section %-22s (%s rows)", section, row_count)
            restored, skipped = fn(
                admin_db, reader, package_path, target_eco, remapping, opts, result
            )
            result.rows_restored[section] = restored
            if skipped:
                result.rows_skipped[section] = skipped

        admin_db.commit()
        logger.info(
            "Tenant-state import complete: %s (restored=%s skipped=%s)",
            package_path, result.rows_restored, result.rows_skipped,
        )
        return result
    except Exception:
        admin_db.rollback()
        logger.exception("Tenant-state import failed; rolled back")
        raise
    finally:
        admin_db.close()


# ---------------------------------------------------------------------------
# Preflight helpers
# ---------------------------------------------------------------------------


def _verify_signature_or_fail(package_path: Path) -> None:
    from modules.import_package.signature_verifier import ManifestSignatureVerifier

    repo_root = Path(__file__).resolve().parent.parent.parent
    public_key_path = repo_root / "keys" / "manifest_public.pem"
    if not public_key_path.exists():
        raise TenantStateImportError(
            f"Public key not found at {public_key_path}; "
            "cannot verify signature. Install platform keys first."
        )
    verifier = ManifestSignatureVerifier(public_key_path=public_key_path)
    manifest_path = package_path / "manifest.json"
    ok, err = verifier.verify_manifest(manifest_path)
    if not ok:
        raise TenantStateImportError(
            f"Signature verification failed: {err}. "
            "Pass verify_signature=False only for local dev."
        )


def _read_alembic_head(db: Session) -> str:
    row = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    if not row:
        raise TenantStateImportError(
            "alembic_version table is empty; DB is not migrated"
        )
    return str(row)


def _resolve_target_ecosystem(
    admin_db: Session,
    reader,
    package_path: Path,
    opts: ImportOptions,
) -> Tuple[Any, Dict[str, Dict[int, int]]]:
    """Figure out which ecosystem row to load the snapshot into.

    Returns (ecosystem_row, id_remapping_table).

    The remapping table seeds itself with the ecosystem id mapping
    and gets extended by each section importer as new rows are
    inserted (their old→new id added for downstream FK patching).
    """
    from modules.models import Ecosystem

    source_id = int(reader.manifest.source_ecosystem_id)
    source_slug = reader.source_ecosystem_slug
    remapping: Dict[str, Dict[int, int]] = {"ecosystem": {}, "agent": {}}

    if opts.mode == "restore":
        # Look for ecosystem by original id first, then by slug.
        existing = admin_db.query(Ecosystem).filter(Ecosystem.id == source_id).first()
        if existing:
            if existing.slug != source_slug:
                raise TenantStateImportError(
                    f"Ecosystem id={source_id} exists with slug={existing.slug!r}, "
                    f"but snapshot is for slug={source_slug!r}. "
                    f"Resolve manually or use mode='migrate'."
                )
            remapping["ecosystem"][source_id] = existing.id
            return existing, remapping

        by_slug = admin_db.query(Ecosystem).filter(Ecosystem.slug == source_slug).first()
        if by_slug:
            # Slug matches but id differs. This is a soft conflict —
            # restore mode wants the original id. Fall back to remap.
            remapping["ecosystem"][source_id] = by_slug.id
            return by_slug, remapping

        # Neither — create the ecosystem from ecosystem.yaml with
        # original id (restore mode).
        eco = _create_ecosystem_from_yaml(admin_db, package_path, preserve_id=source_id)
        remapping["ecosystem"][source_id] = eco.id
        return eco, remapping

    # migrate mode — always create a new ecosystem with a new id,
    # derived slug, and remapped FKs
    base_slug = source_slug
    new_slug = _next_free_slug(admin_db, base_slug)
    eco = _create_ecosystem_from_yaml(
        admin_db, package_path, preserve_id=None, slug_override=new_slug
    )
    remapping["ecosystem"][source_id] = eco.id
    logger.info(
        "Migrate: created new ecosystem slug=%s id=%d from source slug=%s id=%d",
        eco.slug, eco.id, source_slug, source_id,
    )
    return eco, remapping


def _create_ecosystem_from_yaml(
    admin_db: Session,
    package_path: Path,
    *,
    preserve_id: Optional[int],
    slug_override: Optional[str] = None,
) -> Any:
    from modules.models import Ecosystem

    payload = yaml.safe_load((package_path / "ecosystem.yaml").read_text(encoding="utf-8"))
    kwargs = {
        "slug": slug_override or payload["slug"],
        "name": payload.get("name"),
        "description": payload.get("description"),
        "system_prompt": payload.get("system_prompt"),
        "ecosystem_prompt": payload.get("ecosystem_prompt"),
        "settings": payload.get("settings") or {},
        "default_tools": payload.get("default_tools") or [],
        "default_jobs": payload.get("default_jobs") or [],
        "is_active": bool(payload.get("is_active", True)),
        "is_platform": bool(payload.get("is_platform", False)),
        "listed": bool(payload.get("listed", False)),
        "indexable": bool(payload.get("indexable", False)),
        "featured": bool(payload.get("featured", False)),
        "verified": bool(payload.get("verified", False)),
        "access_level": payload.get("access_level", "private"),
        "tags": payload.get("tags") or [],
        "categories": payload.get("categories") or [],
    }
    if preserve_id is not None:
        kwargs["id"] = preserve_id
    eco = Ecosystem(**kwargs)
    admin_db.add(eco)
    admin_db.flush()
    return eco


def _next_free_slug(admin_db: Session, base_slug: str) -> str:
    from modules.models import Ecosystem

    if not admin_db.query(Ecosystem).filter(Ecosystem.slug == base_slug).first():
        return base_slug
    for i in range(2, 1000):
        candidate = f"{base_slug}-{i}"
        if not admin_db.query(Ecosystem).filter(Ecosystem.slug == candidate).first():
            return candidate
    raise TenantStateImportError(
        f"Could not find free slug for base {base_slug!r} after 1000 tries"
    )


# ---------------------------------------------------------------------------
# Section importers — each returns (restored_count, skipped_count)
# ---------------------------------------------------------------------------
#
# Every importer takes the same signature so they can be dispatched
# uniformly. They MUST update ``remapping`` with old→new id mappings
# for any rows downstream importers reference (e.g., agent ids are
# needed by memories / eval_results / degradation_states).


def _import_agents(admin_db, reader, package_path, target_eco, remapping, opts, result):
    from modules.models import Agent

    agents_dir = package_path / "agents"
    if not agents_dir.exists():
        return 0, 0
    restored = 0
    skipped = 0
    for yfile in sorted(agents_dir.glob("*.yaml")):
        payload = yaml.safe_load(yfile.read_text(encoding="utf-8"))
        old_id = int(payload.get("id"))
        slug = payload.get("slug")

        # Does this agent already exist in the receiver?
        # Match precedence: (ecosystem_id, slug) is the natural key.
        existing = admin_db.query(Agent).filter(
            Agent.ecosystem_id == target_eco.id,
            Agent.slug == slug,
        ).first()

        if existing and not opts.overwrite_existing:
            remapping.setdefault("agent", {})[old_id] = int(existing.id)
            skipped += 1
            continue

        if existing and opts.overwrite_existing:
            # Update in place, preserving id
            for attr in (
                "name", "email", "persona", "instructions", "model",
                "provider", "response_format", "capabilities", "tools",
                "confidence", "memory_scope", "enabled", "is_platform_agent",
                "tags",
            ):
                if attr in payload:
                    setattr(existing, attr, payload[attr])
            admin_db.add(existing)
            admin_db.flush()
            remapping.setdefault("agent", {})[old_id] = int(existing.id)
            restored += 1
            continue

        # Create new
        new_kwargs = {
            "slug": slug,
            "name": payload.get("name"),
            "email": payload.get("email") or f"{slug}@restored.system",
            "persona": payload.get("persona"),
            "instructions": payload.get("instructions"),
            "model": payload.get("model"),
            "provider": payload.get("provider"),
            "response_format": payload.get("response_format"),
            "capabilities": payload.get("capabilities") or [],
            "tools": payload.get("tools") or [],
            "confidence": payload.get("confidence") or 0.9,
            "memory_scope": payload.get("memory_scope") or "all",
            "enabled": bool(payload.get("enabled", True)),
            "is_platform_agent": bool(payload.get("is_platform_agent", False)),
            "ecosystem_id": target_eco.id,
            "tags": payload.get("tags") or [],
        }
        if opts.mode == "restore":
            new_kwargs["id"] = old_id
        agent = Agent(**new_kwargs)
        admin_db.add(agent)
        admin_db.flush()
        remapping.setdefault("agent", {})[old_id] = int(agent.id)
        restored += 1
    return restored, skipped


def _resolve_memory_embedding(
    *,
    text: str,
    source_embedding: Any,
    mode: str,
    ecosystem_id: int,
    warnings: List[str],
) -> Optional[List[float]]:
    """Decide what vector to write to ``AgentMemory.embedding`` on import.

    Three policies (see :data:`MEMORY_EMBEDDING_MODES`):

    * ``re_embed`` -- call the target stack's embedding service against
      the memory text. Safe when source and target use different
      embedding models / dimensionalities. On failure, warn and leave
      the column NULL (memory still imports; it's just non-searchable
      until backfilled).
    * ``keep_source`` -- write whatever the source provided. Risky if
      models / dimensions differ, but cheaper for stack-equivalent
      restores.
    * ``skip`` -- leave NULL. Fast restore; a separate backfill job
      should re-vectorize later.
    """
    if mode == "skip":
        return None
    if mode == "keep_source":
        return source_embedding
    if mode == "re_embed":
        if not text or not text.strip():
            return None
        try:
            from modules.utils import get_embedding

            return get_embedding(
                text,
                ecosystem_id=ecosystem_id,
                operation="tenant_state_import",
            )
        except Exception as exc:
            warnings.append(
                f"memory re-embed failed (ecosystem_id={ecosystem_id}): {exc} -- "
                "embedding left NULL; backfill required for search"
            )
            return None
    # Unknown mode reaches here only if a caller bypassed the
    # public API's validation; keep_source-equivalent fallback is the
    # least-surprising recovery.
    return source_embedding


def _import_memories(admin_db, reader, package_path, target_eco, remapping, opts, result):
    from modules.models import AgentMemory

    mem_file = package_path / "memories.json"
    if not mem_file.exists():
        return 0, 0
    rows = json.loads(mem_file.read_text(encoding="utf-8") or "[]")
    restored = 0
    skipped = 0
    agent_map = remapping.get("agent", {})
    eco_map = remapping.get("ecosystem", {})

    for r in rows:
        mem_id = r.get("memory_id")
        if not mem_id:
            continue

        # Idempotency: memory_id is unique; skip if present (unless overwrite).
        existing = admin_db.query(AgentMemory).filter(
            AgentMemory.memory_id == mem_id
        ).first()
        if existing and not opts.overwrite_existing:
            skipped += 1
            continue

        # Remap FK references
        new_eco_id = eco_map.get(r.get("ecosystem_id"), target_eco.id)
        new_entity_id = r.get("entity_id")
        if r.get("entity_type") == "agent" and new_entity_id in agent_map:
            new_entity_id = agent_map[new_entity_id]

        content_text = r.get("content") or ""
        embedding_value = _resolve_memory_embedding(
            text=content_text,
            source_embedding=r.get("embedding"),
            mode=opts.memory_embedding_mode,
            ecosystem_id=new_eco_id,
            warnings=result.warnings,
        )

        if existing and opts.overwrite_existing:
            existing.content = content_text
            existing.content_hash = r.get("content_hash")
            existing.structured_data = r.get("structured_data")
            existing.embedding = embedding_value
            existing.importance_score = r.get("importance_score")
            admin_db.add(existing)
            restored += 1
            continue

        new_mem = AgentMemory(
            memory_id=mem_id,
            ecosystem_id=new_eco_id,
            entity_type=r.get("entity_type"),
            entity_id=new_entity_id,
            memory_category=r.get("memory_category"),
            memory_type=r.get("memory_type"),
            tier=r.get("tier"),
            schema_version=r.get("schema_version"),
            content=content_text,
            content_hash=r.get("content_hash"),
            structured_data=r.get("structured_data"),
            embedding=embedding_value,
            temporal_context=r.get("temporal_context"),
            importance_score=r.get("importance_score") or 0.5,
            occurrence_count=r.get("occurrence_count") or 1,
            write_capability=r.get("write_capability") or "personal",
        )
        admin_db.add(new_mem)
        restored += 1
    return restored, skipped


def _import_eval_datasets(admin_db, reader, package_path, target_eco, remapping, opts, result):
    """Restore eval datasets + their test cases.

    Eval datasets are platform-global (not tenant-scoped). We preserve
    their ids in restore mode so baseline_run_id pins remain valid.
    In migrate mode we use UPSERT-by-slug semantics: if a dataset with
    the same slug exists, update test cases; otherwise create fresh.
    """
    from modules.models import EvalDataset, EvalTestCase

    ds_file = package_path / "eval-state" / "datasets.json"
    if not ds_file.exists():
        return 0, 0
    rows = json.loads(ds_file.read_text(encoding="utf-8") or "[]")
    dataset_map: Dict[int, int] = {}
    restored = 0
    skipped = 0

    for r in rows:
        old_id = int(r["id"])
        slug = r["slug"]
        existing = admin_db.query(EvalDataset).filter(EvalDataset.slug == slug).first()

        if existing:
            if not opts.overwrite_existing:
                dataset_map[old_id] = int(existing.id)
                # Still upsert test cases so baselines referencing
                # restored test_case_ids work. Follow seed.py's
                # UPSERT-by-(dataset_id, name) pattern.
                _upsert_test_cases(admin_db, existing, r.get("test_cases") or [])
                # Defer baseline_run_id update until runs are restored.
                skipped += 1
                continue
            # overwrite mode
            existing.name = r.get("name") or existing.name
            existing.description = r.get("description")
            existing.agent_slug = r.get("agent_slug")
            existing.rubric = r.get("rubric")
            existing.tags = r.get("tags")
            admin_db.add(existing)
            dataset_map[old_id] = int(existing.id)
            _upsert_test_cases(admin_db, existing, r.get("test_cases") or [])
            restored += 1
            continue

        new_ds = EvalDataset(
            slug=slug,
            name=r.get("name") or slug,
            description=r.get("description"),
            agent_slug=r.get("agent_slug"),
            ecosystem_id=r.get("ecosystem_id"),
            rubric=r.get("rubric"),
            is_active=bool(r.get("is_active", True)),
            source=r.get("source") or "imported",
            tags=r.get("tags"),
        )
        if opts.mode == "restore":
            new_ds.id = old_id
        admin_db.add(new_ds)
        admin_db.flush()
        dataset_map[old_id] = int(new_ds.id)
        _upsert_test_cases(admin_db, new_ds, r.get("test_cases") or [])
        restored += 1

    remapping["eval_dataset"] = dataset_map
    return restored, skipped


def _upsert_test_cases(admin_db, dataset, cases: List[Dict[str, Any]]) -> None:
    """UPSERT test cases by (dataset_id, name) — matches seed.py behavior.

    Critically: preserves test_case ids on existing rows so any
    eval_results we subsequently restore still resolve their FKs.
    """
    from modules.models import EvalTestCase

    existing_by_name = {
        tc.name: tc
        for tc in admin_db.query(EvalTestCase)
        .filter(EvalTestCase.dataset_id == dataset.id)
        .all()
    }
    for i, c in enumerate(cases):
        name = c.get("name") or f"case-{i}"
        tc = existing_by_name.get(name)
        if tc is not None:
            tc.input_text = c.get("input_text") or ""
            tc.expected_behavior = c.get("expected_behavior") or ""
            tc.expected_keywords = c.get("expected_keywords")
            tc.expected_tool_calls = c.get("expected_tool_calls")
            tc.setup = c.get("setup")
            tc.teardown = c.get("teardown")
            tc.difficulty = c.get("difficulty")
            tc.tags = c.get("tags")
            tc.order_index = c.get("order_index") or i
            tc.is_active = bool(c.get("is_active", True))
            admin_db.add(tc)
            continue
        new_tc = EvalTestCase(
            dataset_id=dataset.id,
            name=name,
            input_text=c.get("input_text") or "",
            expected_behavior=c.get("expected_behavior") or "",
            expected_keywords=c.get("expected_keywords"),
            expected_tool_calls=c.get("expected_tool_calls"),
            setup=c.get("setup"),
            teardown=c.get("teardown"),
            difficulty=c.get("difficulty"),
            tags=c.get("tags"),
            order_index=c.get("order_index") or i,
            is_active=bool(c.get("is_active", True)),
        )
        if "id" in c and c["id"] is not None:
            # Preserve id in restore mode; on conflict the flush fails
            # and we drop the id preference and let autoincrement
            # assign.
            try:
                new_tc.id = int(c["id"])
                admin_db.add(new_tc)
                admin_db.flush()
            except Exception:
                admin_db.rollback()
                new_tc.id = None
                admin_db.add(new_tc)
                admin_db.flush()
        else:
            admin_db.add(new_tc)
            admin_db.flush()


def _import_eval_runs(admin_db, reader, package_path, target_eco, remapping, opts, result):
    from modules.models import EvalRun

    runs_file = package_path / "eval-state" / "runs.json"
    if not runs_file.exists():
        return 0, 0
    rows = json.loads(runs_file.read_text(encoding="utf-8") or "[]")
    ds_map = remapping.get("eval_dataset", {})
    agent_map = remapping.get("agent", {})
    eco_map = remapping.get("ecosystem", {})
    run_map: Dict[int, int] = {}
    restored = 0
    skipped = 0

    for r in rows:
        old_id = int(r["id"])
        # Must have a remapped dataset id or we can't attach
        new_ds_id = ds_map.get(r.get("dataset_id"))
        if new_ds_id is None:
            result.warnings.append(
                f"Skipping eval_run {old_id}: dataset_id={r.get('dataset_id')} not in remap table"
            )
            skipped += 1
            continue

        existing = admin_db.query(EvalRun).filter(EvalRun.id == old_id).first()
        if existing and not opts.overwrite_existing:
            run_map[old_id] = int(existing.id)
            skipped += 1
            continue

        new_run = EvalRun(
            dataset_id=new_ds_id,
            agent_slug=r.get("agent_slug"),
            agent_id=agent_map.get(r.get("agent_id"), r.get("agent_id")),
            ecosystem_id=eco_map.get(r.get("ecosystem_id"), r.get("ecosystem_id")),
            provider=r.get("provider"),
            model=r.get("model"),
            prompt_stable_hash=r.get("prompt_stable_hash"),
            prompt_total_tokens=r.get("prompt_total_tokens"),
            status=r.get("status") or "completed",
            total_cases=r.get("total_cases") or 0,
            passed_cases=r.get("passed_cases") or 0,
            failed_cases=r.get("failed_cases") or 0,
            skipped_cases=r.get("skipped_cases") or 0,
            overall_score=r.get("overall_score"),
            total_tokens=r.get("total_tokens") or 0,
            total_cost_usd=r.get("total_cost_usd") or 0.0,
            duration_ms=r.get("duration_ms") or 0,
            baseline_delta=r.get("baseline_delta"),
            regression_severity=r.get("regression_severity"),
            triggered_by=r.get("triggered_by"),
            run_metadata=r.get("run_metadata"),
        )
        if opts.mode == "restore":
            new_run.id = old_id
        admin_db.add(new_run)
        admin_db.flush()
        run_map[old_id] = int(new_run.id)
        restored += 1

    remapping["eval_run"] = run_map

    # Now that runs exist, re-pin baseline_run_id on datasets
    _repin_baselines(admin_db, reader, package_path, run_map, opts)

    return restored, skipped


def _repin_baselines(admin_db, reader, package_path, run_map: Dict[int, int], opts) -> None:
    """After runs are restored, patch EvalDataset.baseline_run_id."""
    from modules.models import EvalDataset

    ds_file = package_path / "eval-state" / "datasets.json"
    if not ds_file.exists():
        return
    rows = json.loads(ds_file.read_text(encoding="utf-8") or "[]")
    for r in rows:
        slug = r["slug"]
        baseline_run_id = r.get("baseline_run_id")
        if baseline_run_id is None:
            continue
        new_run_id = run_map.get(baseline_run_id)
        if new_run_id is None:
            continue
        ds = admin_db.query(EvalDataset).filter(EvalDataset.slug == slug).first()
        if ds is not None:
            ds.baseline_run_id = new_run_id
            admin_db.add(ds)


def _import_eval_results(admin_db, reader, package_path, target_eco, remapping, opts, result):
    from modules.models import EvalResult, EvalTestCase

    results_file = package_path / "eval-state" / "results.json"
    if not results_file.exists():
        return 0, 0
    rows = json.loads(results_file.read_text(encoding="utf-8") or "[]")
    run_map = remapping.get("eval_run", {})
    restored = 0
    skipped = 0

    # Test cases were UPSERTed by (dataset_id, name) so their ids may
    # differ from the snapshot's. We need a name→new_id lookup per
    # dataset to remap test_case_id in results. Build it once by
    # joining through the datasets JSON's embedded test_cases blob.
    tc_id_map: Dict[int, int] = {}
    ds_file = package_path / "eval-state" / "datasets.json"
    if ds_file.exists():
        ds_rows = json.loads(ds_file.read_text(encoding="utf-8") or "[]")
        for d_row in ds_rows:
            ds = admin_db.query(
                type(admin_db.query(EvalTestCase).first() or EvalTestCase).__mro__[0]  # weird but works
            ) if False else None
            # Simpler: query dataset by slug then its test cases
        from modules.models import EvalDataset
        for d_row in ds_rows:
            ds = admin_db.query(EvalDataset).filter(EvalDataset.slug == d_row["slug"]).first()
            if ds is None:
                continue
            current = {
                tc.name: tc.id
                for tc in admin_db.query(EvalTestCase)
                .filter(EvalTestCase.dataset_id == ds.id).all()
            }
            for snap_tc in d_row.get("test_cases") or []:
                old_id = snap_tc.get("id")
                if old_id is None:
                    continue
                new_id = current.get(snap_tc.get("name"))
                if new_id is not None:
                    tc_id_map[int(old_id)] = int(new_id)

    for r in rows:
        old_id = int(r["id"])
        new_run_id = run_map.get(r.get("run_id"))
        new_tc_id = tc_id_map.get(r.get("test_case_id"))
        if new_run_id is None or new_tc_id is None:
            skipped += 1
            continue

        existing = admin_db.query(EvalResult).filter(EvalResult.id == old_id).first()
        if existing and not opts.overwrite_existing:
            skipped += 1
            continue

        new_res = EvalResult(
            run_id=new_run_id,
            test_case_id=new_tc_id,
            response_text=r.get("response_text"),
            tools_called=r.get("tools_called"),
            scores=r.get("scores"),
            overall_score=r.get("overall_score"),
            reasoning=r.get("reasoning"),
            passed=r.get("passed"),
            keyword_hits=r.get("keyword_hits"),
            tool_call_hits=r.get("tool_call_hits"),
            tokens_used=r.get("tokens_used") or 0,
            cost_usd=r.get("cost_usd") or 0.0,
            latency_ms=r.get("latency_ms") or 0,
            error=r.get("error"),
            setup_errors=r.get("setup_errors"),
        )
        if opts.mode == "restore":
            new_res.id = old_id
        admin_db.add(new_res)
        admin_db.flush()
        restored += 1
    return restored, skipped


def _import_degradation_states(admin_db, reader, package_path, target_eco, remapping, opts, result):
    from modules.models import DegradationState

    f = package_path / "degradation" / "states.json"
    if not f.exists():
        return 0, 0
    rows = json.loads(f.read_text(encoding="utf-8") or "[]")
    agent_map = remapping.get("agent", {})
    eco_map = remapping.get("ecosystem", {})
    restored = 0
    skipped = 0

    for r in rows:
        scope = r.get("scope")
        entity_id = r.get("entity_id")
        if scope == "agent":
            entity_id = agent_map.get(entity_id, entity_id)
        elif scope == "ecosystem":
            entity_id = eco_map.get(entity_id, entity_id)

        existing = admin_db.query(DegradationState).filter(
            DegradationState.scope == scope,
            DegradationState.entity_id == entity_id,
        ).first()
        if existing and not opts.overwrite_existing:
            skipped += 1
            continue

        if existing:
            existing.status = r.get("status") or existing.status
            existing.reason = r.get("reason")
            existing.triggered_by = r.get("triggered_by")
            existing.trigger_metrics = r.get("trigger_metrics")
            existing.threshold_key = r.get("threshold_key")
            existing.threshold_value = r.get("threshold_value")
            existing.actual_value = r.get("actual_value")
            admin_db.add(existing)
            restored += 1
            continue

        new_d = DegradationState(
            scope=scope,
            entity_id=entity_id,
            status=r.get("status") or "healthy",
            reason=r.get("reason"),
            triggered_by=r.get("triggered_by"),
            trigger_metrics=r.get("trigger_metrics"),
            threshold_key=r.get("threshold_key"),
            threshold_value=r.get("threshold_value"),
            actual_value=r.get("actual_value"),
            recovery_mode=r.get("recovery_mode") or "manual",
            recovery_attempts=r.get("recovery_attempts") or 0,
        )
        admin_db.add(new_d)
        restored += 1
    return restored, skipped


def _import_degradation_events(admin_db, reader, package_path, target_eco, remapping, opts, result):
    # Import of DegradationEvent is defensive — model may not exist
    # or may vary by schema. Without it we just no-op; the states
    # themselves are the load-bearing data.
    try:
        from modules.models import DegradationEvent
    except ImportError:
        return 0, 0

    f = package_path / "degradation" / "events.json"
    if not f.exists():
        return 0, 0
    rows = json.loads(f.read_text(encoding="utf-8") or "[]")
    restored = 0
    skipped = 0

    # Introspect actual column names so exported keys that match
    # current columns flow through, and id / server-assigned columns
    # are skipped. This is the inverse of the export-side loop.
    col_names = {c.name for c in DegradationEvent.__table__.columns}
    skip_cols = {"id", "created_at", "updated_at"}

    # Idempotency: the current DegradationEvent model has no natural
    # key we can dedupe on cheaply, so we only import when the
    # target ecosystem has zero events. Re-importing into a
    # populated table would create duplicates.
    if admin_db.query(DegradationEvent).count() > 0 and not opts.overwrite_existing:
        return 0, len(rows)

    for r in rows:
        kwargs = {k: v for k, v in r.items() if k in col_names and k not in skip_cols}
        if not kwargs:
            skipped += 1
            continue
        admin_db.add(DegradationEvent(**kwargs))
        restored += 1
    return restored, skipped


def _import_timeline_events(admin_db, reader, package_path, target_eco, remapping, opts, result):
    # Timeline model name varies — same defensive pattern as export
    try:
        from modules.models import TimelineEvent  # type: ignore
    except ImportError:
        try:
            from modules.models import Event as TimelineEvent  # type: ignore
        except ImportError:
            return 0, 0

    f = package_path / "timeline" / "events.json"
    if not f.exists():
        return 0, 0
    rows = json.loads(f.read_text(encoding="utf-8") or "[]")
    restored = 0
    for r in rows:
        # Strip columns that don't exist on the model
        kwargs = {
            k: v for k, v in r.items()
            if k != "id" and hasattr(TimelineEvent, k)
        }
        if hasattr(TimelineEvent, "ecosystem_id"):
            kwargs["ecosystem_id"] = target_eco.id
        if not kwargs:
            continue
        admin_db.add(TimelineEvent(**kwargs))
        restored += 1
    return restored, 0
