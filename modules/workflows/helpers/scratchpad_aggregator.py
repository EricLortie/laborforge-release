"""
Scratchpad Aggregator Helpers

Small helper functions invoked from `function_call` workflow nodes to
aggregate per-agent results (typically from a `parallel_agents` fan-out)
and write the structured outcome into a `ConversationScratchpad` slot.

Why a helper rather than a built-in node: the canonical pattern across
the platform is "function_call node → narrowly-scoped Python helper".
This keeps workflow YAMLs declarative and lets the aggregation logic
live in normal Python (testable, refactorable) instead of inside a node
class. Mirrors `modules/workflows/helpers/research.py`'s shape.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from modules.database import AdminSessionLocal
from modules.services.conversation_scratchpad_service import (
    ConversationScratchpadService,
    ScratchpadError,
    SlotKindMismatch,
    SLOT_KIND_LIST,
    SLOT_KIND_STRUCTURED,
)
from modules.workflows.helpers.research import aggregate_parallel_research

logger = logging.getLogger(__name__)


def aggregate_to_scratchpad_slot(
    *,
    parallel_results: List[Dict[str, Any]],
    conversation_id: int,
    slot_key: str,
    aggregator_agent_id: Optional[int] = None,
    topic: Optional[str] = None,
    slot_kind: str = SLOT_KIND_LIST,
) -> Dict[str, Any]:
    """
    Aggregate parallel-agent results and write to a scratchpad slot.

    Designed to be the next node after a `parallel_agents` fan-out. Each
    item in ``parallel_results`` follows the contract from
    ``ParallelAgentWorkerNode``:

        {
            "parallel_result": str | None,
            "parallel_error": Optional[str],
            "parallel_agent_id": int,
            "parallel_index": int,
            "parallel_duration_ms": int,
        }

    Behaviour by slot kind:
      - ``list``: each successful subagent's payload is appended as one
        entry (preserves provenance per item).
      - ``structured``: shallow-merge a single aggregate payload (use when
        the slot is meant to be replaced wholesale, e.g. an outline).

    Returns a dict that the workflow stores under its ``output_key``:

        {
            "scratchpad_slot": str,
            "items_written": int,
            "successful": int,
            "failed": int,
            "version": int,
        }
    """
    aggregated = aggregate_parallel_research(
        results=parallel_results or [],
        original_topic=topic or slot_key,
        include_metadata=True,
    )

    db = AdminSessionLocal()
    try:
        svc = ConversationScratchpadService(db=db)
        items_written = 0

        if slot_kind == SLOT_KIND_LIST:
            # Append each successful finding as its own entry. Preserves
            # per-subagent attribution so post-hoc reconstruction can
            # show "agent X said Y in turn Z".
            findings = aggregated.get("findings") or []
            last_snap = None
            for f in findings:
                payload = {
                    "agent_id": f.get("agent_id"),
                    "index": f.get("index"),
                    "duration_ms": f.get("duration_ms"),
                    "content": f.get("content"),
                    "written_at": datetime.now(timezone.utc).isoformat(),
                    "topic": topic,
                }
                last_snap = svc.append_to_slot(
                    conversation_id=conversation_id,
                    slot_key=slot_key,
                    item=payload,
                    slot_kind=SLOT_KIND_LIST,
                    updated_by_agent_id=aggregator_agent_id,
                )
                items_written += 1
            version = last_snap.version if last_snap else 0
        elif slot_kind == SLOT_KIND_STRUCTURED:
            # Single shallow-merge of the rolled-up aggregation payload.
            snap = svc.append_to_slot(
                conversation_id=conversation_id,
                slot_key=slot_key,
                item={
                    "topic": topic,
                    "aggregation": aggregated,
                    "written_at": datetime.now(timezone.utc).isoformat(),
                },
                slot_kind=SLOT_KIND_STRUCTURED,
                updated_by_agent_id=aggregator_agent_id,
            )
            items_written = 1
            version = snap.version
        else:
            raise ScratchpadError(
                f"unsupported slot_kind for aggregation: {slot_kind!r}"
            )

        return {
            "scratchpad_slot": slot_key,
            "items_written": items_written,
            "successful": int(aggregated.get("successful") or 0),
            "failed": int(aggregated.get("failed") or 0),
            "aggregation_status": aggregated.get("aggregation_status"),
            "version": version,
        }
    except SlotKindMismatch as e:
        logger.warning("scratchpad slot %r kind mismatch: %s", slot_key, e)
        return {
            "scratchpad_slot": slot_key,
            "items_written": 0,
            "error": "slot_kind_mismatch",
            "message": str(e),
        }
    except ScratchpadError as e:
        logger.error("scratchpad write failed for slot %r: %s", slot_key, e)
        return {
            "scratchpad_slot": slot_key,
            "items_written": 0,
            "error": "scratchpad_error",
            "message": str(e),
        }
    finally:
        db.close()


def build_subagent_subtasks(
    *,
    base_prompt: str,
    subtasks: List[str],
    target_agent_id: int,
) -> List[Dict[str, Any]]:
    """
    Build the input list that ``parallel_agents`` consumes.

    Each subtask becomes a worker spec. Workflow YAML wires this helper
    upstream of a parallel_agents node and feeds the returned list as
    the ``items`` (or ``agents``) input.

    Returned shape per item:
        {
            "agent_id": int,
            "prompt": str,
            "metadata": {"subtask_index": int},
        }
    """
    if not subtasks:
        return []
    out: List[Dict[str, Any]] = []
    for i, sub in enumerate(subtasks):
        out.append(
            {
                "agent_id": int(target_agent_id),
                "prompt": f"{base_prompt}\n\nYour focused subtask:\n{sub}",
                "metadata": {"subtask_index": i, "total_subtasks": len(subtasks)},
            }
        )
    return out


def build_heterogeneous_subagent_subtasks(
    *,
    base_prompt: str,
    subtasks: List[Dict[str, Any]],
    ecosystem_id: int,
    fallback_to_admin: bool = True,
) -> Dict[str, Any]:
    """
    Build parallel worker specs where each subtask routes to a *different* agent.

    Used by tenant workflows that fan out to a named multi-agent body (the
    Athenaeum's Reading Circle, an editorial board, a multi-specialist
    investigation, etc.) where each parallel slot has a distinct role and
    distinct agent. Counterpart to ``build_subagent_subtasks``, which
    replicates one agent across all slots.

    Each item in ``subtasks`` must be a dict:
        {
            "role": "exegete",                    # display only
            "agent_slug": "quilter-marchbanks",   # resolved to agent_id
            "prompt": "Conduct the forensic close-read of the source.",
            "expected_output": "...",             # optional, prepended to prompt
        }

    Returns:
        {
            "worker_specs": [{"agent_id", "prompt", "metadata"}, ...],
            "missing_agents": [slug, slug, ...],   # agents that didn't resolve
            "resolved_count": int,
        }

    The workflow node downstream (`parallel_agents`) consumes worker_specs
    via items_key. Missing agents are *omitted* from the spec list so the
    parallel run still happens with whoever resolved — failure mode: log
    and continue, not abort the whole convening.
    """
    from modules.workflows.helpers.delegation import resolve_agent_by_slug

    if not subtasks:
        return {"worker_specs": [], "missing_agents": [], "resolved_count": 0}

    specs: List[Dict[str, Any]] = []
    missing: List[str] = []
    for i, sub in enumerate(subtasks):
        agent_slug = (sub or {}).get("agent_slug")
        prompt = (sub or {}).get("prompt") or ""
        role = (sub or {}).get("role") or f"slot-{i}"
        expected = (sub or {}).get("expected_output")

        if not agent_slug or not prompt:
            missing.append(agent_slug or f"<missing-slug-at-{i}>")
            continue

        resolved = resolve_agent_by_slug(
            slug=agent_slug,
            ecosystem_id=ecosystem_id,
            fallback_to_admin=fallback_to_admin,
        )
        if not resolved.get("found"):
            logger.warning(
                "build_heterogeneous_subagent_subtasks: agent %r not found in "
                "ecosystem %s (fallback_to_admin=%s); skipping role=%r",
                agent_slug,
                ecosystem_id,
                fallback_to_admin,
                role,
            )
            missing.append(agent_slug)
            continue

        full_prompt = f"{base_prompt}\n\n## Your role: {role}\n\n{prompt}"
        if expected:
            full_prompt += f"\n\n## Expected output\n\n{expected}"

        specs.append(
            {
                "agent_id": int(resolved["agent_id"]),
                "prompt": full_prompt,
                "metadata": {
                    "role": role,
                    "agent_slug": agent_slug,
                    "subtask_index": i,
                    "total_subtasks": len(subtasks),
                },
            }
        )

    return {
        "worker_specs": specs,
        "missing_agents": missing,
        "resolved_count": len(specs),
    }
