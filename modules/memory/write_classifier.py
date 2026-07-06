"""
Write-time classifier: before a semantic_fact / semantic_relationship memory
lands, compare it against semantically similar existing memories and decide
the relationship. One of:

    duplicate   — same fact, already known; increment occurrence_count, don't insert.
    supersedes  — new fact makes an older fact no-longer-current; mark older
                  memory's valid_to = now, link via superseded_by_memory_id.
    contradicts — new fact contradicts an existing fact that should still be
                  current; flag both requires_verification=True, record in
                  contradicts_memory_ids so a human or verification agent can
                  arbitrate.
    independent — unrelated to any existing memory; plain insert.

Cost model: one hybrid retrieval call + one micro-LLM call per memory write.
Retrieval is the fast part; the LLM call is the expensive part, but we use the
ecosystem's `fast` capability model which is typically cents-per-million-tokens.

Configurable via ecosystem setting `memory.write_classifier_mode`:
  inline          — always run (default, recommended)
  threshold:<N>   — only run when importance >= N
  background      — enqueue via Celery; new memory inserts immediately and the
                    classifier runs async (weaker guarantees; acceptable for
                    non-critical writes)
  disabled        — skip classification entirely
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from sqlalchemy import text as _sql
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Similarity thresholds for candidate selection. Below this, we don't even run
# the LLM classifier — the memories are unlikely to be related.
DEFAULT_CANDIDATE_THRESHOLD = 0.75
DEFAULT_MAX_CANDIDATES = 5


class WriteVerdict(str, Enum):
    DUPLICATE = "duplicate"
    SUPERSEDES = "supersedes"
    CONTRADICTS = "contradicts"
    INDEPENDENT = "independent"


@dataclass(slots=True)
class WriteClassification:
    verdict: WriteVerdict
    target_memory_id: Optional[str] = None   # the matched existing memory, if any
    reason: Optional[str] = None             # short human-readable rationale
    confidence: float = 0.0                  # 0..1, implementation-defined
    candidate_ids: List[str] = field(default_factory=list)  # everything considered


# -----------------------------------------------------------------------------
# Mode parsing
# -----------------------------------------------------------------------------

def should_run_classifier(
    mode: str,
    importance: float,
) -> bool:
    """Parse ecosystem memory.write_classifier_mode + importance → bool."""
    if not mode or mode == "disabled":
        return False
    if mode == "inline":
        return True
    if mode == "background":
        # The caller is expected to dispatch via Celery; we return False so the
        # synchronous path doesn't run it, and the writer enqueues instead.
        return False
    if mode.startswith("threshold:"):
        try:
            thresh = float(mode.split(":", 1)[1])
        except ValueError:
            return True
        return importance >= thresh
    # Unknown mode → default to inline for safety.
    return True


# -----------------------------------------------------------------------------
# Candidate selection
# -----------------------------------------------------------------------------

def _find_candidates(
    db: Session,
    *,
    ecosystem_id: int,
    new_embedding: List[float],
    about_entity_type: Optional[str],
    about_entity_id: Optional[int],
    memory_type: Optional[str],
    exclude_memory_id: Optional[str] = None,
    threshold: float = DEFAULT_CANDIDATE_THRESHOLD,
    limit: int = DEFAULT_MAX_CANDIDATES,
) -> List[Dict[str, Any]]:
    """
    Pull semantically similar currently-valid memories about the same subject.
    Uses pgvector cosine distance directly — this is the same hot path the
    retriever uses, just narrowed to the subject.
    """
    from modules.providers.memory.vector_index.pgvector_hnsw import _format_vector
    from modules.memory.embedding_columns import column_for_vector

    # Per-dim routing: query the column matching the new embedding's dim.
    # See modules/memory/embedding_columns.py.
    emb_col = column_for_vector(new_embedding)
    emb_dim = len(new_embedding)

    where = [
        "ecosystem_id = :eco",
        "embedding_dim = :emb_dim",
        f"{emb_col} IS NOT NULL",
        "valid_to IS NULL",
    ]
    params: Dict[str, Any] = {
        "eco": ecosystem_id,
        "emb_dim": emb_dim,
        "qvec": _format_vector(new_embedding),
        "lim": int(limit),
    }
    if about_entity_type and about_entity_id:
        where.append("about_entity_type = :about_t AND about_entity_id = :about_id")
        params["about_t"] = about_entity_type
        params["about_id"] = about_entity_id
    if memory_type:
        where.append("memory_type = :mt")
        params["mt"] = memory_type
    # Exclude the just-inserted new row so the classifier doesn't match it
    # against itself (LaborForgeMemoryStore.put commits before calling the
    # classifier, so the new row IS visible to this query).
    if exclude_memory_id:
        where.append("memory_id != :xmid")
        params["xmid"] = exclude_memory_id

    sql = _sql(f"""
        SELECT
            memory_id, content, importance_score, memory_type,
            about_entity_type, about_entity_id,
            valid_from, valid_to, created_at, updated_at,
            1.0 - ({emb_col} <=> (:qvec)::vector) AS similarity
        FROM agent_memories
        WHERE {' AND '.join(where)}
        ORDER BY {emb_col} <=> (:qvec)::vector
        LIMIT :lim
    """)
    rows = db.execute(sql, params).fetchall()
    out: List[Dict[str, Any]] = []
    for r in rows:
        sim = float(r.similarity or 0)
        if sim < threshold:
            continue
        out.append({
            "memory_id": r.memory_id,
            "content": r.content,
            "similarity": sim,
            "importance_score": float(r.importance_score or 0.0),
            "memory_type": r.memory_type,
            "about_entity_type": r.about_entity_type,
            "about_entity_id": r.about_entity_id,
            "valid_from": r.valid_from,
            "valid_to": r.valid_to,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        })
    return out


# -----------------------------------------------------------------------------
# LLM classification
# -----------------------------------------------------------------------------

_CLASSIFIER_PROMPT = """\
You are the memory arbiter. A new memory is about to be written; compare it to
up to 5 similar existing memories and decide their relationship.

Return STRICT JSON matching exactly this schema:
{{
  "verdict": "duplicate" | "supersedes" | "contradicts" | "independent",
  "target_memory_id": "<memory_id of the matched existing memory, or null>",
  "reason": "<one short sentence>",
  "confidence": <float 0..1>
}}

Rules:
- duplicate: same fact as an existing memory; no new information.
- supersedes: new fact makes an older fact no-longer-current (e.g. a role changed).
- contradicts: new fact conflicts with an existing fact that should still be true.
- independent: unrelated to any candidate.

NEW MEMORY:
content: {new_content}
memory_type: {memory_type}
subject: {subject}

CANDIDATES:
{candidates}

Respond with JSON only. No prose."""


def _parse_classifier_json(raw: str) -> Optional[Dict[str, Any]]:
    """Backwards-compatible shim around the shared classifier-JSON helper.

    Six classifiers previously had near-identical reimplementations of
    this fence-strip + json.loads + first-{block} pattern. The canonical
    helper now lives in :mod:`modules.utils.classifier_json`; this wrapper
    keeps the local return-Optional[dict]-or-None signature so the rest
    of write_classifier.py doesn't change.

    Fail mode is FAIL_OPEN because the caller substitutes ``INDEPENDENT``
    verdict on parse failure — the memory write still lands.
    """
    from modules.utils.classifier_json import (
        FailMode,
        extract_classifier_json,
    )

    result = extract_classifier_json(
        raw, source="memory.write_classifier", fail_mode=FailMode.FAIL_OPEN
    )
    if not result.ok or not isinstance(result.data, dict):
        return None
    return result.data


def _classify_llm(
    *,
    _db: Session,
    ecosystem_id: int,
    new_content: str,
    memory_type: Optional[str],
    about_entity_type: Optional[str],
    about_entity_id: Optional[int],
    candidates: List[Dict[str, Any]],
) -> WriteClassification:
    """Single-shot LLM classification over the candidate set."""
    subject = (
        f"{about_entity_type}:{about_entity_id}"
        if about_entity_type and about_entity_id
        else "(unscoped)"
    )
    cand_block = "\n".join(
        f"[{i+1}] id={c['memory_id']} sim={c['similarity']:.2f} "
        f"content={c['content'][:200]}"
        for i, c in enumerate(candidates)
    )

    try:
        # Use the canonical pattern from memory_extractor.py: resolve the
        # ecosystem's background model via cascading config, then drive it
        # through the LangChain adapter. This is structured-output JSON
        # classification (duplicate / supersedes / contradicts), so it uses
        # background_text_generation (Tier-2 — the cheap structured tier),
        # never the working chat tier or the main reasoning model. (text_generation
        # is now the working tier, so the old "stays cheap" intent requires Tier-2.)
        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager
        from modules.database import SessionLocal

        # The classifier may be called from paths that share a db session and
        # paths that don't. Re-use the caller-supplied session through the
        # wrapper below — we pass db in as an argument.
        mgr = CascadingConfigManager(_db)
        cfg = mgr.get_all_settings_for_ecosystem(ecosystem_id) or {}
        model_config = mgr.get_default_model_config(
            ecosystem_id=ecosystem_id, capability="background_text_generation",
        ) or {}
        provider = model_config.get("provider")
        model_name = model_config.get("model")
        if not (provider and model_name):
            raise RuntimeError(
                f"No text_generation model configured for ecosystem {ecosystem_id}"
            )

        # Fit the candidate block (the variable blob — up to N memory candidates,
        # each unbounded) to the model window before assembling the prompt, so a
        # large candidate set doesn't overflow a small local window and get
        # refused (which would silently fall back to classify=INDEPENDENT, the
        # worst outcome: duplicates/contradictions slip through). fit_to_budget
        # is fail-open. See docs/architecture/PROMPT_BUDGET_UNIFICATION.md.
        from modules.conversations.budget_fit import fit_to_budget

        _system_msg = "You are a precise memory arbiter. Output only valid JSON."
        _scaffold = _CLASSIFIER_PROMPT.format(
            new_content=new_content[:500],
            memory_type=memory_type or "unspecified",
            subject=subject,
            candidates="",
        )
        _fit = fit_to_budget(
            cand_block,
            model=model_name,
            provider=provider,
            fixed_overhead_text=_scaffold + _system_msg,
            ecosystem_id=ecosystem_id,
            db=_db,
            operation="memory.write_classifier",
        )
        fitted_candidates = _fit.text if _fit.fit else cand_block
        prompt = _CLASSIFIER_PROMPT.format(
            new_content=new_content[:500],
            memory_type=memory_type or "unspecified",
            subject=subject,
            candidates=fitted_candidates,
        )

        client = get_llm_client(provider=provider, cfg=cfg, ecosystem_id=ecosystem_id)
        llm = client.to_langchain_model(model=model_name, temperature=0)
        # Attribute the resulting cost row to the right ecosystem instead
        # of admin (the default when no call_context is set), and tag the
        # call with operation="memory.write_classifier" so the litellm
        # callback bridges operation -> task_id and the resulting row
        # passes the cost.attribution_quality integrity check (otherwise
        # the row lands with no primary attribution and is flagged orphan).
        from modules.providers.litellm_cost_callback import call_context
        with call_context(
            ecosystem_id=ecosystem_id,
            operation="memory.write_classifier",
        ):
            response = llm.invoke([
                {"role": "system", "content": "You are a precise memory arbiter. Output only valid JSON."},
                {"role": "user", "content": prompt},
            ])
        raw = getattr(response, "content", "") or ""
    except Exception as e:  # noqa: BLE001
        logger.debug("Write classifier LLM call failed; treating as independent: %s", e)
        return WriteClassification(
            verdict=WriteVerdict.INDEPENDENT,
            reason=f"llm_error: {type(e).__name__}",
            candidate_ids=[c["memory_id"] for c in candidates],
        )

    parsed = _parse_classifier_json(raw)
    if not parsed or "verdict" not in parsed:
        return WriteClassification(
            verdict=WriteVerdict.INDEPENDENT,
            reason="unparseable_classifier_output",
            candidate_ids=[c["memory_id"] for c in candidates],
        )

    verdict_str = str(parsed.get("verdict", "independent")).lower()
    try:
        verdict = WriteVerdict(verdict_str)
    except ValueError:
        verdict = WriteVerdict.INDEPENDENT

    target_id = parsed.get("target_memory_id")
    if isinstance(target_id, str) and target_id.lower() in ("null", "none", ""):
        target_id = None
    # Validate target_id exists in candidates — model hallucination guard.
    if target_id and target_id not in {c["memory_id"] for c in candidates}:
        target_id = None
        verdict = WriteVerdict.INDEPENDENT

    confidence = 0.0
    try:
        confidence = max(0.0, min(1.0, float(parsed.get("confidence", 0.0))))
    except (TypeError, ValueError):
        pass

    return WriteClassification(
        verdict=verdict,
        target_memory_id=target_id,
        reason=str(parsed.get("reason", ""))[:200],
        confidence=confidence,
        candidate_ids=[c["memory_id"] for c in candidates],
    )


# -----------------------------------------------------------------------------
# Public API
# -----------------------------------------------------------------------------

def classify_write(
    db: Session,
    *,
    ecosystem_id: int,
    new_content: str,
    new_embedding: List[float],
    memory_type: Optional[str] = None,
    about_entity_type: Optional[str] = None,
    about_entity_id: Optional[int] = None,
    importance: float = 0.5,
    mode: str = "inline",
    exclude_memory_id: Optional[str] = None,
) -> Optional[WriteClassification]:
    """
    Run the write classifier. Returns None if the mode disables it or if no
    candidates met the similarity threshold. Callers should treat None as
    "independent — safe to insert normally".

    Args:
        exclude_memory_id: When the classifier runs AFTER the new memory has
            been inserted (the LaborForgeMemoryStore.put flow), pass the new
            row's memory_id here so the candidate search skips it. Without
            this, the classifier would compare the new memory against itself
            and produce a nonsense "duplicate-of-self" verdict.
    """
    if not should_run_classifier(mode, importance):
        return None

    candidates = _find_candidates(
        db,
        ecosystem_id=ecosystem_id,
        new_embedding=new_embedding,
        about_entity_type=about_entity_type,
        about_entity_id=about_entity_id,
        memory_type=memory_type,
        exclude_memory_id=exclude_memory_id,
    )
    if not candidates:
        return None

    classification = _classify_llm(
        _db=db,
        ecosystem_id=ecosystem_id,
        new_content=new_content,
        memory_type=memory_type,
        about_entity_type=about_entity_type,
        about_entity_id=about_entity_id,
        candidates=candidates,
    )
    return classification


def apply_classification(
    db: Session,
    *,
    classification: WriteClassification,
    new_memory_id: str,
) -> Dict[str, Any]:
    """
    Apply side-effects of the classifier to the database. Expected to be called
    AFTER the new memory row has been inserted, because we need its memory_id to
    link supersession chains and contradictions.

    Returns a dict describing what changed — the caller uses this for logging
    and for deciding whether to keep the newly-inserted row or delete it (in
    the duplicate case).
    """
    if classification.verdict == WriteVerdict.INDEPENDENT:
        return {"verdict": "independent", "changes": []}

    changes: List[str] = []

    if classification.verdict == WriteVerdict.DUPLICATE and classification.target_memory_id:
        # Bump target's occurrence_count. Retire the freshly-inserted duplicate
        # by setting valid_to=NOW() + linking supersedes_memory_id to the target
        # rather than DELETEing — this keeps the memory_id reference valid for
        # the MCP tool's return payload while guaranteeing the duplicate never
        # appears in current-facts queries (which filter valid_to IS NULL).
        now = datetime.now(timezone.utc)
        db.execute(
            _sql("""
                UPDATE agent_memories
                SET occurrence_count = COALESCE(occurrence_count, 1) + 1,
                    updated_at = :now
                WHERE memory_id = :mid
            """),
            {"mid": classification.target_memory_id, "now": now},
        )
        db.execute(
            _sql("""
                UPDATE agent_memories
                SET valid_to = :now,
                    supersedes_memory_id = :target_id,
                    updated_at = :now
                WHERE memory_id = :new_id
            """),
            {"now": now, "target_id": classification.target_memory_id, "new_id": new_memory_id},
        )
        db.commit()
        changes.append(f"incremented target {classification.target_memory_id}")
        changes.append(f"retired new duplicate {new_memory_id} (valid_to=now, supersedes target)")
        return {"verdict": "duplicate", "changes": changes}

    if classification.verdict == WriteVerdict.SUPERSEDES and classification.target_memory_id:
        # Mark target as no-longer-current and link the supersession chain.
        now = datetime.now(timezone.utc)
        db.execute(
            _sql("""
                UPDATE agent_memories
                SET valid_to = :now,
                    superseded_by_memory_id = :new_id,
                    updated_at = :now
                WHERE memory_id = :old_id
            """),
            {"now": now, "new_id": new_memory_id, "old_id": classification.target_memory_id},
        )
        db.execute(
            _sql("""
                UPDATE agent_memories
                SET supersedes_memory_id = :old_id,
                    valid_from = :now,
                    updated_at = :now
                WHERE memory_id = :new_id
            """),
            {"now": now, "old_id": classification.target_memory_id, "new_id": new_memory_id},
        )
        # Record a contradicts link as extra provenance (the target told the
        # opposite story, not independent from).
        try:
            import uuid as _uuid
            db.execute(
                _sql("""
                    INSERT INTO memory_links (
                        source_memory_id, target_memory_id, link_type,
                        strength, bidirectional, link_metadata, created_at
                    ) VALUES (
                        :src, :tgt, 'refines', :s, false, CAST(:meta AS jsonb), NOW()
                    )
                    ON CONFLICT DO NOTHING
                """),
                {
                    "src": new_memory_id,
                    "tgt": classification.target_memory_id,
                    "s": float(classification.confidence or 0.5),
                    "meta": json.dumps({"reason": classification.reason or "supersedes"}),
                },
            )
        except Exception:
            # memory_links table doesn't enforce unique pairs by default; if the
            # INSERT fails for another reason, proceed — supersession is recorded
            # on agent_memories already.
            pass
        db.commit()
        changes.append(f"marked {classification.target_memory_id} superseded by {new_memory_id}")
        return {"verdict": "supersedes", "changes": changes}

    if classification.verdict == WriteVerdict.CONTRADICTS and classification.target_memory_id:
        # Flag both for human/agent verification; record the contradiction.
        db.execute(
            _sql("""
                UPDATE agent_memories
                SET requires_verification = TRUE,
                    contradicts_memory_ids = COALESCE(contradicts_memory_ids, '[]'::jsonb)
                                             || CAST(:tgt_json AS jsonb),
                    updated_at = NOW()
                WHERE memory_id = :new_id
            """),
            {"new_id": new_memory_id, "tgt_json": json.dumps([classification.target_memory_id])},
        )
        db.execute(
            _sql("""
                UPDATE agent_memories
                SET requires_verification = TRUE,
                    contradicts_memory_ids = COALESCE(contradicts_memory_ids, '[]'::jsonb)
                                             || CAST(:new_json AS jsonb),
                    updated_at = NOW()
                WHERE memory_id = :tgt_id
            """),
            {"tgt_id": classification.target_memory_id, "new_json": json.dumps([new_memory_id])},
        )
        try:
            db.execute(
                _sql("""
                    INSERT INTO memory_links (
                        source_memory_id, target_memory_id, link_type,
                        strength, bidirectional, link_metadata, created_at
                    ) VALUES (
                        :src, :tgt, 'contradicts', :s, true, CAST(:meta AS jsonb), NOW()
                    )
                    ON CONFLICT DO NOTHING
                """),
                {
                    "src": new_memory_id,
                    "tgt": classification.target_memory_id,
                    "s": float(classification.confidence or 0.5),
                    "meta": json.dumps({"reason": classification.reason or "contradicts"}),
                },
            )
        except Exception:
            pass
        db.commit()
        changes.append(
            f"flagged contradiction between {new_memory_id} and {classification.target_memory_id}"
        )
        return {"verdict": "contradicts", "changes": changes}

    return {"verdict": classification.verdict.value, "changes": []}
