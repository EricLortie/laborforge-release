"""
Commitment Seeder Service

Reads declared commitments from ecosystem YAMLs + system YAMLs and
upserts ``ecosystem_commitments`` rows at seed time. The "agents as
code" gate for Phase 4's commitment-publishing path: operators
declare commitments in YAML, the seeder writes them, the auto-match
sweep resolves matching conditions on its next pass.

Two callers:

1. ``YAMLSeeder._seed_ecosystem_via_service`` — when processing an
   ecosystem.yaml with a ``commitments:`` block, calls
   ``seed_ecosystem_commitments`` with ``scope='ecosystem'``.
2. ``platform_bootstrap_service`` — loads
   ``imports/packages/platform/system/platform_commitments.yaml`` once
   per bootstrap and calls with ``scope='platform'``.

The upsert key is ``(scope, ecosystem_id, commitment_type)``. A
re-seed updates the title/body/evidence_url for the same commitment
type rather than creating a duplicate row. ``published_at`` is set
to "now" on first insert; existing ``published_at`` is preserved on
update so the audit story stays intact (a commitment doesn't move
its publication date because someone reworded the body).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import EcosystemCommitment

logger = logging.getLogger(__name__)


# Fields a YAML commitment entry MUST have. Anything more is optional.
REQUIRED_FIELDS = ("commitment_type", "title", "body")

# Recognized grounded_in entry types. Each entry must declare ``type``
# matching one of these; ``ref`` (string|null) is required; ``excerpt``
# and ``note`` are optional. See ``EcosystemCommitment.grounded_in``
# docstring on the model for the full taxonomy.
VALID_GROUNDING_TYPES = (
    "platform_doc",
    "agent_authored",
    "external_url",
    "human_authored",
    "ecosystem_yaml_description",
    "needs_authorship",
)

# Types that count as "strong" grounding. The audit tool flags
# commitments whose grounded_in entries are only ``ecosystem_yaml_description``
# or ``needs_authorship`` so the operator can re-author with stronger
# anchors.
STRONG_GROUNDING_TYPES = (
    "platform_doc",
    "agent_authored",
    "external_url",
    "human_authored",
)

# The 5-way category taxonomy. Same constants as
# condition_resolution_service; duplicated here to avoid an import
# cycle. Patterns whose category isn't in this set are rejected at
# seed time so an authoring typo doesn't silently no-op.
VALID_CATEGORIES = (
    "information",
    "self_configuration",
    "ecosystem_policy",
    "platform_policy",
    "human_required",
)


class CommitmentSeederError(Exception):
    """Base class."""


class CommitmentSchemaError(CommitmentSeederError):
    """A commitment entry is missing required fields or has the wrong shape."""


def _validate_grounded_in(raw: Any) -> Optional[List[Dict[str, Any]]]:
    """Coerce + validate a ``grounded_in`` field.

    None / missing → returns None (audit tool flags as 'missing').
    Empty list → returns []  (audit tool flags as 'missing').
    Non-list → raises.
    Per-entry shape mismatches → raises so the operator fixes the YAML.
    """
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise CommitmentSchemaError(
            f"grounded_in must be a list, got {type(raw).__name__}"
        )
    out: List[Dict[str, Any]] = []
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise CommitmentSchemaError(
                f"grounded_in[{i}] must be a dict, got {type(entry).__name__}"
            )
        gtype = entry.get("type")
        if gtype not in VALID_GROUNDING_TYPES:
            raise CommitmentSchemaError(
                f"grounded_in[{i}].type={gtype!r} not in {VALID_GROUNDING_TYPES!r}"
            )
        # ``ref`` is required for everything except ``needs_authorship``
        # (which is the explicit "stub, no source" flag).
        ref = entry.get("ref")
        if gtype != "needs_authorship" and not ref:
            raise CommitmentSchemaError(
                f"grounded_in[{i}].ref is required for type={gtype!r}"
            )
        normalized: Dict[str, Any] = {"type": gtype}
        if ref is not None:
            normalized["ref"] = str(ref)
        if entry.get("excerpt"):
            normalized["excerpt"] = str(entry["excerpt"])
        if entry.get("note"):
            normalized["note"] = str(entry["note"])
        out.append(normalized)
    return out


def _validate_classification_patterns(
    raw: Any,
) -> Optional[Dict[str, Any]]:
    """Coerce + validate the ``classification`` block on a commitment entry.

    YAML shape::

        classification:
          patterns:
            - category: ecosystem_policy
              keywords: ["chat policy", "rate limit"]
              min_score: 2
              override: false
            - category: ...

    Returns ``None`` when no ``classification`` block is present (the
    auto-classifier falls back to its built-in defaults). Raises
    ``CommitmentSchemaError`` on shape mistakes so the operator fixes
    the YAML rather than silently no-op'ing.

    Stored shape on the DB row mirrors the YAML — a dict with a
    ``patterns`` list. Kept as a dict instead of a bare list so we can
    extend the contract later (e.g. ``classification.author``,
    ``classification.deprecated``) without a migration.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise CommitmentSchemaError(
            f"classification must be a dict, got {type(raw).__name__}"
        )
    patterns_raw = raw.get("patterns")
    if patterns_raw is None:
        # An empty classification block is legal — operator can opt-out
        # by declaring `classification: {}` to explicitly disable
        # patterns for this commitment.
        return {"patterns": []}
    if not isinstance(patterns_raw, list):
        raise CommitmentSchemaError(
            "classification.patterns must be a list, got "
            f"{type(patterns_raw).__name__}"
        )

    out_patterns: List[Dict[str, Any]] = []
    for i, p in enumerate(patterns_raw):
        if not isinstance(p, dict):
            raise CommitmentSchemaError(
                f"classification.patterns[{i}] must be a dict, got "
                f"{type(p).__name__}"
            )
        category = p.get("category")
        if category not in VALID_CATEGORIES:
            raise CommitmentSchemaError(
                f"classification.patterns[{i}].category={category!r} not "
                f"in {VALID_CATEGORIES!r}"
            )
        kw_raw = p.get("keywords")
        if not isinstance(kw_raw, list) or not kw_raw:
            raise CommitmentSchemaError(
                f"classification.patterns[{i}].keywords must be a "
                f"non-empty list, got {type(kw_raw).__name__}"
            )
        keywords: List[str] = []
        for j, k in enumerate(kw_raw):
            if not isinstance(k, str) or not k.strip():
                raise CommitmentSchemaError(
                    f"classification.patterns[{i}].keywords[{j}] must be "
                    f"a non-empty string"
                )
            keywords.append(k.strip().lower())
        # min_score defaults to 2 (matches the in-code default).
        min_score_raw = p.get("min_score", 2)
        try:
            min_score = int(min_score_raw)
        except (TypeError, ValueError):
            raise CommitmentSchemaError(
                f"classification.patterns[{i}].min_score must be an int, "
                f"got {min_score_raw!r}"
            )
        if min_score < 1:
            raise CommitmentSchemaError(
                f"classification.patterns[{i}].min_score must be >= 1, "
                f"got {min_score}"
            )
        override = bool(p.get("override", False))
        out_patterns.append(
            {
                "category": category,
                "keywords": keywords,
                "min_score": min_score,
                "override": override,
            }
        )
    return {"patterns": out_patterns}


def grounding_strength(grounded_in: Optional[List[Dict[str, Any]]]) -> str:
    """Classify a grounded_in list's strength.

    Returns one of: ``"strong" | "weak" | "stub" | "missing"``.
    Used by the audit tool to bucket commitments for operator review.
    """
    if not grounded_in:
        return "missing"
    types = {g.get("type") for g in grounded_in if isinstance(g, dict)}
    if any(t in STRONG_GROUNDING_TYPES for t in types):
        return "strong"
    if "needs_authorship" in types:
        return "stub"
    if "ecosystem_yaml_description" in types:
        return "weak"
    return "missing"


def _validate_entry(entry: Any, *, scope: str, ecosystem_id: Optional[int]) -> Dict[str, Any]:
    """Coerce + validate one YAML commitment entry.

    Raises CommitmentSchemaError on shape problems so the seeder can
    skip-and-warn rather than crash the whole pass.
    """
    if not isinstance(entry, dict):
        raise CommitmentSchemaError(
            f"commitment entry must be a dict, got {type(entry).__name__}"
        )
    missing = [k for k in REQUIRED_FIELDS if not entry.get(k)]
    if missing:
        raise CommitmentSchemaError(
            f"commitment missing required fields {missing!r}: "
            f"got keys={sorted(entry.keys())!r}"
        )
    commitment_type = str(entry["commitment_type"]).strip()
    title = str(entry["title"]).strip()
    body = str(entry["body"]).strip()
    evidence_url = entry.get("evidence_url") or None
    if evidence_url:
        evidence_url = str(evidence_url).strip()
        if not evidence_url:
            evidence_url = None

    if scope not in ("ecosystem", "platform"):
        raise CommitmentSchemaError(
            f"scope must be 'ecosystem' or 'platform', got {scope!r}"
        )
    if scope == "ecosystem" and not ecosystem_id:
        raise CommitmentSchemaError(
            "ecosystem-scope commitment requires non-null ecosystem_id"
        )
    if scope == "platform" and ecosystem_id is not None:
        raise CommitmentSchemaError(
            "platform-scope commitment must have ecosystem_id=None"
        )

    grounded_in = _validate_grounded_in(entry.get("grounded_in"))
    classification_patterns = _validate_classification_patterns(
        entry.get("classification")
    )

    return {
        "scope": scope,
        "ecosystem_id": ecosystem_id,
        "commitment_type": commitment_type,
        "title": title,
        "body": body,
        "evidence_url": evidence_url,
        "grounded_in": grounded_in,
        "classification_patterns": classification_patterns,
    }


def seed_commitments(
    db: Session,
    entries: List[Dict[str, Any]],
    *,
    scope: str,
    ecosystem_id: Optional[int],
    published_by_user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Upsert a list of commitments under one (scope, ecosystem_id) tuple.

    Returns a structured report::

        {
          "scope": "ecosystem"|"platform",
          "ecosystem_id": int|None,
          "total": int,        # entries received
          "inserted": int,     # new rows
          "updated": int,      # existing rows touched
          "skipped_invalid": int,
          "errors": [str, ...],
        }

    Idempotent: re-running the seeder with the same YAML produces 0
    inserts on the second pass. Editing the body in YAML and re-running
    produces an update without changing ``published_at``.
    """
    report: Dict[str, Any] = {
        "scope": scope,
        "ecosystem_id": ecosystem_id,
        "total": len(entries),
        "inserted": 0,
        "updated": 0,
        "skipped_invalid": 0,
        "errors": [],
    }
    if not entries:
        return report

    # Pre-load existing rows for this (scope, ecosystem_id) tuple for an
    # in-memory upsert that doesn't depend on PG-specific syntax.
    existing_q = db.query(EcosystemCommitment).filter(
        EcosystemCommitment.scope == scope,
    )
    if scope == "ecosystem":
        existing_q = existing_q.filter(
            EcosystemCommitment.ecosystem_id == ecosystem_id
        )
    else:
        existing_q = existing_q.filter(
            EcosystemCommitment.ecosystem_id.is_(None)
        )
    existing_by_type: Dict[str, EcosystemCommitment] = {
        c.commitment_type: c for c in existing_q.all()
    }

    now = datetime.now(timezone.utc)
    for raw in entries:
        try:
            entry = _validate_entry(raw, scope=scope, ecosystem_id=ecosystem_id)
        except CommitmentSchemaError as e:
            report["skipped_invalid"] += 1
            report["errors"].append(str(e))
            logger.warning(
                "Commitment seeder skipped invalid entry: %s", e,
            )
            continue

        ct = entry["commitment_type"]
        existing = existing_by_type.get(ct)
        if existing is None:
            commitment = EcosystemCommitment(
                scope=entry["scope"],
                ecosystem_id=entry["ecosystem_id"],
                commitment_type=ct,
                title=entry["title"],
                body=entry["body"],
                evidence_url=entry["evidence_url"],
                grounded_in=entry.get("grounded_in"),
                classification_patterns=entry.get("classification_patterns"),
                published_at=now,
                published_by_user_id=published_by_user_id,
                references_count=0,
            )
            db.add(commitment)
            report["inserted"] += 1
        else:
            # Touch only the operator-authored content. Preserve
            # references_count + published_at + published_by_user_id —
            # editing the body shouldn't reset the audit story.
            existing.title = entry["title"]
            existing.body = entry["body"]
            existing.evidence_url = entry["evidence_url"]
            # ``grounded_in`` is operator-authored content too; update
            # it. Setting to None (or omitting from YAML) explicitly
            # clears the field so a re-author starts from missing.
            existing.grounded_in = entry.get("grounded_in")
            # Same treatment for classification_patterns: an edit in
            # YAML overwrites the DB value; omitting the block clears
            # patterns (falls back to in-code defaults).
            existing.classification_patterns = entry.get(
                "classification_patterns"
            )
            report["updated"] += 1

    db.commit()
    logger.info(
        "Commitment seeder %s: %d inserted, %d updated, %d skipped",
        f"scope={scope} eco={ecosystem_id}",
        report["inserted"],
        report["updated"],
        report["skipped_invalid"],
    )
    return report


# ---------------------------------------------------------------------------
# YAML loader for platform_commitments.yaml
# ---------------------------------------------------------------------------


def load_platform_commitments_yaml(path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Read ``platform_commitments.yaml`` and return the ``commitments:`` list.

    The file lives at
    ``imports/packages/platform/system/platform_commitments.yaml``. If
    the file is absent or empty, returns ``[]`` — platform-scope
    commitments are optional and a fresh dev stack may not have any.
    """
    from pathlib import Path

    try:
        import yaml
    except ImportError:
        logger.warning(
            "PyYAML not available; skipping platform commitments load"
        )
        return []

    yaml_path = Path(path) if path else (
        Path(__file__).resolve().parent.parent.parent
        / "imports"
        / "packages"
        / "platform"
        / "system"
        / "platform_commitments.yaml"
    )
    if not yaml_path.exists():
        logger.info(
            "platform_commitments.yaml not found at %s; no platform "
            "commitments to seed", yaml_path,
        )
        return []
    try:
        with yaml_path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Failed to parse platform_commitments.yaml: %s", exc,
        )
        return []
    commitments = data.get("commitments") or []
    if not isinstance(commitments, list):
        logger.warning(
            "platform_commitments.yaml 'commitments' is not a list; "
            "got %s", type(commitments).__name__,
        )
        return []
    return commitments


def seed_platform_commitments(
    db: Session, path: Optional[str] = None,
) -> Dict[str, Any]:
    """Convenience entry point for ``platform_bootstrap_service``.

    Reads the YAML, runs the seeder under ``scope='platform'``.
    Always safe to call; returns an empty-result report if the file
    is missing.
    """
    entries = load_platform_commitments_yaml(path=path)
    return seed_commitments(
        db, entries,
        scope="platform",
        ecosystem_id=None,
    )
