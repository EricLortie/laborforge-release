from __future__ import annotations

import logging
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session
from sqlalchemy import and_, or_

from modules.models import Agent, ProviderModel, ProviderModelSnapshot, Task
from modules.utils import utcnow

logger = logging.getLogger(__name__)

RECENT_SNAPSHOT_DAYS_DEFAULT = 14
MODEL_RESEARCH_PENDING_BACKLOG_LIMIT_DEFAULT = 10
DEFAULT_MODELS_PER_TASK = 10


def _batch_fingerprint(provider: str, model_names: List[str]) -> str:
    raw = provider + "|" + "|".join(model_names)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


def _task_description(provider: str, model_name: str) -> str:
    return f"Pricing research: {provider}/{model_name}"


def _batch_task_description(provider: str, model_names: List[str]) -> str:
    fp = _batch_fingerprint(provider, model_names)
    return f"Pricing research batch: {provider} [{fp}] ({len(model_names)} models)"


def _build_research_message(provider: str, model_name: str) -> str:
    return (
        "Research missing pricing and capability metadata for a model.\n\n"
        f"Target model: {provider}/{model_name}\n\n"
        "Requirements:\n"
        "- Find authoritative pricing and capability information.\n"
        "- Prefer official provider documentation.\n"
        "- If pricing differs by modality (text, image, audio, video), capture what LaborForge can represent.\n"
        "- If you cannot find pricing, do not guess. Record what you found and why it is incomplete.\n\n"
        "Update:\n"
        "- Use the model metadata update tooling (Admin MCP server) to update ProviderModel catalog fields.\n"
        "- Include a verification URL and note your method.\n"
        "- Provide pricing in per-1M tokens (input/output) when applicable.\n"
    )


def _build_batch_research_message(provider: str, model_names: List[str]) -> str:
    rendered = "\n".join([f"- {provider}/{m}" for m in model_names])
    return (
        "Research missing pricing and capability metadata for models.\n\n"
        "Targets:\n"
        f"{rendered}\n\n"
        "Requirements:\n"
        "- Find authoritative pricing and capability information.\n"
        "- Prefer official provider documentation.\n"
        "- If pricing differs by modality (text, image, audio, video), capture what LaborForge can represent.\n"
        "- If you cannot find pricing, do not guess. Record what you found and why it is incomplete.\n\n"
        "Update:\n"
        "- Use the model metadata update tooling (Admin MCP server) to update ProviderModel catalog fields.\n"
        "- Include a verification URL and note your method.\n"
        "- Provide pricing in per-1M tokens (input/output) when applicable.\n"
        "- Keep changes scoped to the listed targets.\n"
    )


def enqueue_missing_pricing_research_tasks(
    db: Session,
    *,
    ecosystem_id: int,
    admin_agent_slug: str = "admin",
    max_tasks: int = 3,
    models_per_task: int = DEFAULT_MODELS_PER_TASK,
    recent_snapshot_days: int = RECENT_SNAPSHOT_DAYS_DEFAULT,
    pending_backlog_limit: int = MODEL_RESEARCH_PENDING_BACKLOG_LIMIT_DEFAULT,
) -> Dict[str, Any]:
    """
    Enqueue agent tasks for models that are available in this ecosystem but missing pricing.

    This intentionally uses Task rows (instead of a new table) so work shows up in /tasks and can be executed
    by the existing scheduler machinery via execute_agent_task.
    """
    agent = db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id, Agent.slug == admin_agent_slug).first()
    if not agent:
        return {"success": False, "error": f"Admin agent '{admin_agent_slug}' not found in ecosystem {ecosystem_id}"}

    # Guardrail: if there is already a backlog of model_research tasks, do not enqueue more.
    pending_backlog = (
        db.query(Task)
        .filter(
            Task.ecosystem_id == ecosystem_id,
            Task.task_category == "model_research",
            Task.status.in_(["scheduled", "pending", "running"]),
        )
        .count()
    )
    if pending_backlog_limit is not None and pending_backlog >= int(pending_backlog_limit):
        return {
            "success": True,
            "ecosystem_id": ecosystem_id,
            "admin_agent_id": agent.id,
            "created": 0,
            "skipped_existing": 0,
            "skipped_reason": "pending_backlog_limit",
            "pending_backlog": pending_backlog,
            "pending_backlog_limit": pending_backlog_limit,
            "task_ids": [],
        }

    # Identify models needing research: snapshot available, catalog missing or pricing missing
    cutoff = utcnow() - timedelta(days=int(recent_snapshot_days))
    snap_rows = (
        db.query(ProviderModelSnapshot)
        .filter(
            ProviderModelSnapshot.ecosystem_id == ecosystem_id,
            ProviderModelSnapshot.is_available == True,  # noqa: E712
            or_(
                ProviderModelSnapshot.last_seen_at.is_(None) & ProviderModelSnapshot.last_discovered_at.isnot(None) & (ProviderModelSnapshot.last_discovered_at >= cutoff),
                ProviderModelSnapshot.last_seen_at.isnot(None) & (ProviderModelSnapshot.last_seen_at >= cutoff),
                ProviderModelSnapshot.last_discovered_at.isnot(None) & (ProviderModelSnapshot.last_discovered_at >= cutoff),
            ),
        )
        .order_by(ProviderModelSnapshot.last_seen_at.desc().nullslast(), ProviderModelSnapshot.last_discovered_at.desc().nullslast())
        .limit(500)
        .all()
    )

    candidates: List[Tuple[str, str]] = []
    for s in snap_rows:
        provider = s.provider
        model_name = s.model_name or s.model_id
        if not provider or not model_name:
            continue

        catalog = None
        if s.model_name:
            catalog = (
                db.query(ProviderModel)
                .filter(ProviderModel.provider == provider, ProviderModel.model_name == s.model_name)
                .first()
            )

        if not catalog:
            candidates.append((provider, model_name))
            continue

        missing_pricing = (catalog.input_price_per_1m_tokens is None) and (catalog.output_price_per_1m_tokens is None)
        if missing_pricing:
            candidates.append((provider, model_name))

    # Deduplicate while preserving order
    seen = set()
    deduped: List[Tuple[str, str]] = []
    for p, m in candidates:
        key = (p, m)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(key)

    # Group by provider to batch into fewer tasks
    by_provider: Dict[str, List[str]] = {}
    for p, m in deduped:
        by_provider.setdefault(p, []).append(m)

    created = 0  # tasks created
    skipped_existing = 0
    created_tasks: List[str] = []

    for provider in sorted(by_provider.keys()):
        if created >= max_tasks:
            break

        models = by_provider.get(provider, [])[: max(1, int(models_per_task))]
        if not models:
            continue

        desc = _batch_task_description(provider, models)

        existing = (
            db.query(Task)
            .filter(
                Task.ecosystem_id == ecosystem_id,
                Task.task_category == "model_research",
                Task.status.in_(["scheduled", "pending", "running"]),
                Task.description == desc,
            )
            .first()
        )
        if existing:
            skipped_existing += 1
            continue

        task_id = str(uuid.uuid4())
        task = Task(
            task_id=task_id,
            ecosystem_id=ecosystem_id,
            created_by="system",
            provider="system",
            action_type="agent_conversation",
            description=desc,
            input_data={
                "agent_id": agent.id,
                "message": _build_batch_research_message(provider, models),
                "conversation_type": "agent-task",
                "research_targets": [{"provider": provider, "model_name": m} for m in models],
                "research_mode": "batched",
                "research_batch": {
                    "provider": provider,
                    "models_per_task": int(models_per_task),
                    "recent_snapshot_days": int(recent_snapshot_days),
                },
            },
            scheduled_for=utcnow(),
            status="scheduled",
            requires_approval=False,
            task_type="system",
            task_category="model_research",
            priority="normal",
            function_name="execute_agent_task",
            target_agent_id=agent.id,
        )
        db.add(task)
        created += 1
        created_tasks.append(task_id)

    db.commit()
    return {
        "success": True,
        "ecosystem_id": ecosystem_id,
        "admin_agent_id": agent.id,
        "created": created,
        "skipped_existing": skipped_existing,
        "pending_backlog": pending_backlog,
        "pending_backlog_limit": pending_backlog_limit,
        "recent_snapshot_days": int(recent_snapshot_days),
        "models_per_task": int(models_per_task),
        "task_ids": created_tasks,
    }





