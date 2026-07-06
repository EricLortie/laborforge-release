"""
OpenClaw Cost Sync Task

Periodically syncs token/cost data from OpenClaw session files into
LaborForge's unified_cost_records for better visibility and cost tracking.

OpenClaw makes direct API calls to providers (OpenRouter, etc.) which bypass
LaborForge's cost tracking middleware. This task reads the session JSONL files
and imports the usage data.
"""

import json
import logging
import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.celery_app import celery_app
from modules.database import SessionLocal
from modules.models import Agent, Ecosystem, UnifiedCostRecord
from modules.openclaw_gate import is_openclaw_enabled, openclaw_disabled_reason
from modules.tasks.base import AsyncDatabaseTask

logger = logging.getLogger(__name__)

# Path to OpenClaw data directory (mounted volume)
OPENCLAW_DATA_PATH = Path("/app/data/openclaw")


def get_synced_sessions(db: Session) -> set:
    """Get set of session IDs that have already been synced."""
    from sqlalchemy import cast, String
    from sqlalchemy.dialects.postgresql import JSONB

    # Query request_metadata for openclaw_session_id
    # Use PostgreSQL JSONB operators for efficient filtering
    records = db.query(UnifiedCostRecord.request_metadata).filter(
        UnifiedCostRecord.request_metadata.isnot(None),
        cast(UnifiedCostRecord.request_metadata["source"], String) == '"openclaw_sync"',
    ).all()

    synced = set()
    for (metadata,) in records:
        if metadata and isinstance(metadata, dict):
            session_id = metadata.get("openclaw_session_id")
            if session_id:
                synced.add(session_id)

    return synced


def parse_session_file(file_path: Path) -> List[Dict[str, Any]]:
    """
    Parse an OpenClaw session JSONL file.

    Returns list of message entries with usage data.
    """
    messages = []

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue

                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                # Only process message entries with usage data
                if entry.get("type") != "message":
                    continue

                message = entry.get("message", {})
                usage = message.get("usage")
                if not usage:
                    continue

                # Extract relevant fields
                messages.append({
                    "entry_id": entry.get("id"),
                    "timestamp": entry.get("timestamp"),
                    "role": message.get("role"),
                    "provider": message.get("provider"),
                    "model": message.get("model"),
                    "usage": usage,
                })

    except Exception as e:
        logger.error(f"[OpenClawSync] Failed to parse {file_path}: {e}")

    return messages


def sync_session_costs(
    db: Session,
    session_id: str,
    agent_id: int,
    ecosystem_id: int,
    messages: List[Dict[str, Any]],
) -> int:
    """
    Create UnifiedCostRecord entries for session messages.

    Returns number of records created.
    """
    created = 0

    for msg in messages:
        if msg.get("role") != "assistant":
            continue

        usage = msg.get("usage", {})
        cost_data = usage.get("cost", {})

        # Parse timestamp
        timestamp = msg.get("timestamp")
        if timestamp:
            try:
                created_at = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            except (ValueError, TypeError):
                created_at = datetime.now(timezone.utc)
        else:
            created_at = datetime.now(timezone.utc)

        # Map provider/model. Keep provider as the billing/routing provider;
        # model prefixes such as anthropic/* or google/* are model origins,
        # not necessarily where the bill lands.
        provider = msg.get("provider", "openrouter")
        model = msg.get("model", "unknown")
        model_provider = model.split("/", 1)[0] if "/" in model else None

        record = UnifiedCostRecord(
            provider=provider,
            model_name=model,
            modality="llm",
            ecosystem_id=ecosystem_id,
            input_tokens=usage.get("input"),
            output_tokens=usage.get("output"),
            total_tokens=usage.get("totalTokens"),
            cache_read_tokens=usage.get("cacheRead"),
            cache_creation_tokens=usage.get("cacheWrite"),
            cost_usd=Decimal(str(cost_data.get("total", 0))) if cost_data.get("total") else None,
            pricing_status="known" if cost_data.get("total") else "unknown",
            pricing_source="openclaw_session",
            agent_id=agent_id,
            request_metadata={
                "source": "openclaw_sync",
                "openclaw_session_id": session_id,
                "openclaw_entry_id": msg.get("entry_id"),
                "model_provider": model_provider,
            },
            created_at=created_at,
        )

        db.add(record)
        created += 1

    return created


def scan_openclaw_sessions() -> Dict[str, List[Path]]:
    """
    Scan OpenClaw data directory for session files.

    Returns dict mapping agent_id -> list of session file paths.
    """
    sessions_by_agent = {}

    agents_path = OPENCLAW_DATA_PATH / "agents"
    if not agents_path.exists():
        return sessions_by_agent

    for agent_dir in agents_path.iterdir():
        if not agent_dir.is_dir():
            continue

        agent_id = agent_dir.name
        sessions_dir = agent_dir / "sessions"

        if not sessions_dir.exists():
            continue

        session_files = list(sessions_dir.glob("*.jsonl"))
        if session_files:
            sessions_by_agent[agent_id] = session_files

    return sessions_by_agent


def is_openclaw_configured() -> bool:
    """Check if OpenClaw is explicitly enabled and has valid config."""
    if not is_openclaw_enabled():
        return False

    config_file = OPENCLAW_DATA_PATH / "openclaw.json"
    if not config_file.exists():
        return False

    try:
        with open(config_file) as f:
            config = json.load(f)
        # Check for basic valid config structure
        return bool(config.get("gateway") or config.get("agents"))
    except Exception:
        return False


@celery_app.task(
    base=AsyncDatabaseTask,
    bind=True,
    name="modules.tasks.openclaw_cost_sync.sync_openclaw_costs",
    queue="low_priority",
    max_retries=2,
    soft_time_limit=300,
    acks_late=True,
)
def sync_openclaw_costs(self, force_resync: bool = False) -> Dict[str, Any]:
    """
    Sync OpenClaw session costs to unified_cost_records.

    This task:
    1. Checks if OpenClaw is configured (skips if not)
    2. Scans OpenClaw session files in the mounted volume
    3. Parses JSONL entries for usage data
    4. Creates UnifiedCostRecord entries for unsynced sessions
    5. Tracks synced sessions via request_metadata to avoid duplicates

    Args:
        force_resync: If True, resync all sessions even if already synced

    Returns:
        Summary of sync operation
    """
    # Early exit if OpenClaw isn't explicitly enabled/configured.
    if not is_openclaw_enabled():
        logger.debug("[OpenClawSync] %s", openclaw_disabled_reason())
        return {
            "status": "skipped",
            "message": openclaw_disabled_reason(),
        }

    if not is_openclaw_configured():
        logger.debug("[OpenClawSync] OpenClaw not configured, skipping sync")
        return {
            "status": "skipped",
            "message": "OpenClaw is not configured",
        }

    db = SessionLocal()

    try:
        # Get already synced sessions
        synced_sessions = set() if force_resync else get_synced_sessions(db)
        logger.info(f"[OpenClawSync] Found {len(synced_sessions)} already synced sessions")

        # Scan for session files
        sessions_by_agent = scan_openclaw_sessions()
        total_files = sum(len(files) for files in sessions_by_agent.values())
        logger.info(f"[OpenClawSync] Found {total_files} session files across {len(sessions_by_agent)} agents")

        if not sessions_by_agent:
            return {
                "status": "no_data",
                "message": "No OpenClaw session files found",
            }

        # Get default ecosystem (admin)
        admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
        default_ecosystem_id = admin_eco.id if admin_eco else 1

        # Process each agent's sessions
        total_records = 0
        processed_sessions = 0
        skipped_sessions = 0
        errors = []

        for openclaw_agent_id, session_files in sessions_by_agent.items():
            # Try to find matching LaborForge agent
            lf_agent = db.query(Agent).filter(
                Agent.provider == "openclaw",
            ).first()

            agent_id = lf_agent.id if lf_agent else None
            ecosystem_id = lf_agent.ecosystem_id if lf_agent else default_ecosystem_id

            for session_file in session_files:
                session_id = session_file.stem

                if session_id in synced_sessions:
                    skipped_sessions += 1
                    continue

                try:
                    messages = parse_session_file(session_file)

                    if not messages:
                        skipped_sessions += 1
                        continue

                    records_created = sync_session_costs(
                        db=db,
                        session_id=session_id,
                        agent_id=agent_id,
                        ecosystem_id=ecosystem_id,
                        messages=messages,
                    )

                    total_records += records_created
                    processed_sessions += 1

                except Exception as e:
                    errors.append(f"{session_file.name}: {str(e)}")
                    logger.error(f"[OpenClawSync] Error processing {session_file}: {e}")

        db.commit()

        result = {
            "status": "success",
            "processed_sessions": processed_sessions,
            "skipped_sessions": skipped_sessions,
            "records_created": total_records,
            "errors": errors[:10] if errors else [],
        }

        logger.info(f"[OpenClawSync] Completed: {result}")
        return result

    except Exception as e:
        logger.error(f"[OpenClawSync] Task failed: {e}")
        db.rollback()
        raise

    finally:
        db.close()


def get_openclaw_cost_summary(db: Session) -> Dict[str, Any]:
    """
    Get summary of OpenClaw costs from unified_cost_records.

    Returns aggregated cost data for reporting.
    """
    from sqlalchemy import func, cast, String

    results = db.query(
        UnifiedCostRecord.model_name,
        func.count(UnifiedCostRecord.id).label("call_count"),
        func.sum(UnifiedCostRecord.input_tokens).label("total_input"),
        func.sum(UnifiedCostRecord.output_tokens).label("total_output"),
        func.sum(UnifiedCostRecord.cost_usd).label("total_cost"),
    ).filter(
        cast(UnifiedCostRecord.request_metadata["source"], String) == '"openclaw_sync"',
    ).group_by(
        UnifiedCostRecord.model_name,
    ).all()

    summary = {
        "models": [],
        "total_cost": Decimal("0"),
        "total_calls": 0,
    }

    for row in results:
        summary["models"].append({
            "model": row.model_name,
            "calls": row.call_count,
            "input_tokens": row.total_input or 0,
            "output_tokens": row.total_output or 0,
            "cost_usd": float(row.total_cost or 0),
        })
        summary["total_cost"] += row.total_cost or Decimal("0")
        summary["total_calls"] += row.call_count

    summary["total_cost"] = float(summary["total_cost"])
    return summary
