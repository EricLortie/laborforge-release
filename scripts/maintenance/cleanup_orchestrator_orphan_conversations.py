"""Clean up orchestrator orphan conversations left by pre-fix workflow nodes.

Why:
  Before fix/orchestrator-orphan-conversations, the workflow helper
  ``_run_canonical_agent_turn`` created a fresh ``Conversation`` row per
  invocation (orchestrator routing decision, parallel worker turn,
  judge node, mention-orchestrator fallback). The response text was
  returned to workflow state; the Conversation row was abandoned at
  1-2 messages, never touched again.

  Post-fix, those nodes pass ``persist_conversation=False`` so the
  inner conversation is cleaned up at the end of the call. But
  databases that ran multi-agent workflows BEFORE the fix have a
  legacy backlog of orphan rows — they accumulate at ~33/hour during
  active multi-agent workflow execution.

  This script identifies + cleans those orphans:
    * Identifies them by ``conversation_metadata->>'source'`` in
      {workflow_multi_agent_node, mention_orchestrator_llm_fallback}
      AND ``message_count <= 2``.
    * Re-anchors cost-attribution rows to the parent workflow
      conversation (via the orphan's
      ``conversation_metadata['workflow_conversation_id']`` if set)
      before deletion, so cost views aren't lost.
    * Deletes the orphan Conversation row (cascading delete handles
      Messages via the FK).

  Idempotent — running twice produces zero additional changes after
  the first pass.

Usage:
  # Dry-run (default — prints what would be deleted, makes no changes)
  docker exec laborforge-dev-api-1 python \
      scripts/maintenance/cleanup_orchestrator_orphan_conversations.py

  # Apply
  docker exec laborforge-dev-api-1 python \
      scripts/maintenance/cleanup_orchestrator_orphan_conversations.py --apply

  # Limit to a specific ecosystem
  docker exec laborforge-dev-api-1 python \
      scripts/maintenance/cleanup_orchestrator_orphan_conversations.py \
      --apply --ecosystem-id 1
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.database import SessionLocal


logger = logging.getLogger(__name__)


# The orphan-source values written by the pre-fix workflow nodes.
ORPHAN_SOURCES = (
    "workflow_multi_agent_node",
    "mention_orchestrator_llm_fallback",
)

# Conservatively: only treat conversations as orphans when they have
# very few messages. 1 (system only, no assistant response — happens
# when the LLM call errored) or 2 (system + assistant) covers every
# observed orphan. A conversation with 3+ messages is something else.
MAX_ORPHAN_MESSAGE_COUNT = 2


def _identify_orphans(
    db: Session,
    *,
    ecosystem_id: Optional[int] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Return a list of orphan-conversation dicts to clean up."""
    from modules.models import Conversation

    query = (
        db.query(
            Conversation.id,
            Conversation.ecosystem_id,
            Conversation.agent_id,
            Conversation.message_count,
            Conversation.created_at,
            Conversation.conversation_metadata,
        )
        .filter(
            Conversation.conversation_metadata.op("->>")("source").in_(
                list(ORPHAN_SOURCES)
            ),
            Conversation.message_count <= MAX_ORPHAN_MESSAGE_COUNT,
        )
        .order_by(Conversation.created_at.asc())
    )
    if ecosystem_id is not None:
        query = query.filter(Conversation.ecosystem_id == ecosystem_id)
    if limit is not None:
        query = query.limit(limit)

    out: List[Dict[str, Any]] = []
    for row in query.all():
        meta = row.conversation_metadata or {}
        out.append(
            {
                "id": int(row.id),
                "ecosystem_id": int(row.ecosystem_id) if row.ecosystem_id else None,
                "agent_id": int(row.agent_id) if row.agent_id else None,
                "message_count": int(row.message_count or 0),
                "created_at": row.created_at,
                "source": meta.get("source"),
                "workflow_conversation_id": meta.get("workflow_conversation_id"),
            }
        )
    return out


def _re_anchor_and_delete(
    db: Session,
    orphan: Dict[str, Any],
) -> Dict[str, int]:
    """Re-anchor cost rows then delete the orphan. Returns counts."""
    from modules.models import (
        Conversation,
        Message,
        UnifiedCostRecord,
        ProviderCallAttempt,
    )

    inner_id = orphan["id"]
    outer_id = orphan.get("workflow_conversation_id")

    re_anchored = {"cost_records": 0, "call_attempts": 0}

    if outer_id is not None:
        try:
            outer_int = int(outer_id)
            re_anchored["cost_records"] = (
                db.query(UnifiedCostRecord)
                .filter(UnifiedCostRecord.conversation_id == inner_id)
                .update(
                    {"conversation_id": outer_int},
                    synchronize_session=False,
                )
            )
            re_anchored["call_attempts"] = (
                db.query(ProviderCallAttempt)
                .filter(ProviderCallAttempt.conversation_id == inner_id)
                .update(
                    {"conversation_id": outer_int},
                    synchronize_session=False,
                )
            )
        except (TypeError, ValueError):
            # workflow_conversation_id wasn't coercible to int.
            logger.warning(
                "Orphan %s has un-coercible workflow_conversation_id=%r; "
                "cost rows will land with conversation_id=NULL",
                inner_id, outer_id,
            )

    # Cascade delete on messages.conversation_id (per the FK) handles
    # the system + assistant message rows automatically. We still call
    # the explicit delete for clarity + to surface the row count.
    msg_deleted = (
        db.query(Message)
        .filter(Message.conversation_id == inner_id)
        .delete(synchronize_session=False)
    )
    db.query(Conversation).filter(Conversation.id == inner_id).delete(
        synchronize_session=False
    )
    return {
        "cost_records_re_anchored": re_anchored["cost_records"],
        "call_attempts_re_anchored": re_anchored["call_attempts"],
        "messages_deleted": msg_deleted,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Clean up orchestrator orphan conversations left by pre-fix "
            "workflow nodes."
        ),
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply the cleanup. Without this flag, dry-run only.",
    )
    parser.add_argument(
        "--ecosystem-id",
        type=int,
        default=None,
        help="Limit cleanup to a single ecosystem.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help=(
            "Hard cap on the number of orphans to process this run. "
            "Useful for incremental cleanup of very large backlogs."
        ),
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Log each orphan id processed.",
    )
    args = parser.parse_args(argv)

    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    db: Session = SessionLocal()
    try:
        orphans = _identify_orphans(
            db, ecosystem_id=args.ecosystem_id, limit=args.limit,
        )

        if not orphans:
            logger.info(
                "No orphan conversations found (source IN %r, "
                "message_count <= %d, ecosystem_id=%s).",
                ORPHAN_SOURCES, MAX_ORPHAN_MESSAGE_COUNT,
                args.ecosystem_id,
            )
            return 0

        by_source: Dict[str, int] = {}
        for o in orphans:
            by_source[o["source"]] = by_source.get(o["source"], 0) + 1

        logger.info(
            "Identified %d orphan conversations (breakdown: %s, "
            "ecosystem_id=%s, limit=%s, mode=%s)",
            len(orphans),
            by_source,
            args.ecosystem_id,
            args.limit,
            "APPLY" if args.apply else "DRY-RUN",
        )

        if not args.apply:
            logger.info(
                "Dry-run — no changes made. First 5 orphans:"
            )
            for o in orphans[:5]:
                logger.info(
                    "  id=%s ecosystem_id=%s agent_id=%s "
                    "message_count=%d source=%s "
                    "workflow_conversation_id=%s created_at=%s",
                    o["id"], o["ecosystem_id"], o["agent_id"],
                    o["message_count"], o["source"],
                    o["workflow_conversation_id"], o["created_at"],
                )
            logger.info("Re-run with --apply to delete.")
            return 0

        total_re_anchored_cost = 0
        total_re_anchored_attempts = 0
        total_msgs_deleted = 0
        errors = 0

        for o in orphans:
            try:
                counts = _re_anchor_and_delete(db, o)
                total_re_anchored_cost += counts["cost_records_re_anchored"]
                total_re_anchored_attempts += counts["call_attempts_re_anchored"]
                total_msgs_deleted += counts["messages_deleted"]
                if args.verbose:
                    logger.debug(
                        "Cleaned orphan id=%s counts=%s",
                        o["id"], counts,
                    )
            except Exception as exc:  # noqa: BLE001
                errors += 1
                logger.warning(
                    "Failed to clean orphan id=%s: %s",
                    o["id"], exc,
                )
                db.rollback()
                continue

        # Single commit at the end so the cleanup is one transaction.
        # If anything failed mid-loop the partial work survives (per
        # the per-orphan try/except + rollback) but Postgres-side the
        # successful per-row updates have already been issued.
        db.commit()

        logger.info(
            "Cleanup complete: %d orphan conversations deleted, "
            "%d messages deleted, %d cost records re-anchored, "
            "%d provider-call-attempt rows re-anchored, %d errors.",
            len(orphans) - errors,
            total_msgs_deleted,
            total_re_anchored_cost,
            total_re_anchored_attempts,
            errors,
        )
        return 0 if errors == 0 else 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
