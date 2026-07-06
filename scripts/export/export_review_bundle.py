#!/usr/bin/env python3
"""
Export a review/archival bundle:
- Conversations + messages (JSON per conversation + index JSONL)
- Warning/Error/Critical logs from DB-backed LogEntry (JSONL + summary)

Designed to be executed inside the API container (docker-first).
Output should be written to a container path (default: /app/logs/exports/<timestamp>).
The launcher can then `docker cp` the directory to the host for review/archiving.
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Iterator


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (datetime,)):
        return obj.isoformat()
    return str(obj)


def _ensure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, default=_json_default), encoding="utf-8")


def _write_jsonl_line(fp, payload: Dict[str, Any]) -> None:
    fp.write(json.dumps(payload, default=_json_default))
    fp.write("\n")


@dataclass
class ExportConfig:
    output_dir: str
    include_conversations: bool
    include_logs: bool
    logs_min_level: int
    logs_since_days: Optional[int]
    conversations_since_days: Optional[int]
    max_conversations: Optional[int]


def _iter_conversations(
    db,
    since: Optional[datetime],
    limit: Optional[int],
) -> Iterator[Any]:
    from modules.models import Conversation

    q = db.query(Conversation).order_by(Conversation.id.asc())
    if since is not None:
        q = q.filter(Conversation.created_at >= since)
    if limit is not None and limit > 0:
        q = q.limit(limit)
    # yield_per keeps memory stable on large tables
    for row in q.yield_per(50):
        yield row


def _export_conversations(cfg: ExportConfig, root: Path) -> Dict[str, Any]:
    from modules.database import SessionLocal
    from modules.models import Message, Agent, Ecosystem, User

    conversations_dir = root / "conversations"
    _ensure_dir(conversations_dir)

    index_path = conversations_dir / "index.jsonl"
    messages_index_path = conversations_dir / "messages.jsonl"

    since_dt = None
    if cfg.conversations_since_days is not None and cfg.conversations_since_days > 0:
        since_dt = _utcnow() - timedelta(days=cfg.conversations_since_days)

    stats = {
        "conversations_exported": 0,
        "messages_exported": 0,
        "since": since_dt,
        "max_conversations": cfg.max_conversations,
        "files": {
            "conversation_index": str(index_path),
            "messages_index": str(messages_index_path),
        },
    }

    db = SessionLocal()
    try:
        with index_path.open("w", encoding="utf-8") as idx_fp, messages_index_path.open("w", encoding="utf-8") as msg_fp:
            for conv in _iter_conversations(db, since_dt, cfg.max_conversations):
                # Resolve lightweight related info
                agent = db.query(Agent).filter(Agent.id == conv.agent_id).first()
                eco = db.query(Ecosystem).filter(Ecosystem.id == conv.ecosystem_id).first() if conv.ecosystem_id else None
                creator = db.query(User).filter(User.id == conv.created_by_user_id).first() if conv.created_by_user_id else None

                msgs = (
                    db.query(Message)
                    .filter(Message.conversation_id == conv.id)
                    .order_by(Message.created_at.asc(), Message.id.asc())
                    .all()
                )

                conv_payload: Dict[str, Any] = {
                    "id": conv.id,
                    "title": conv.title,
                    "status": conv.status,
                    "conversation_type": getattr(conv, "conversation_type", None),
                    "ecosystem_id": conv.ecosystem_id,
                    "ecosystem_slug": getattr(eco, "slug", None),
                    "ecosystem_name": getattr(eco, "name", None),
                    "agent_id": conv.agent_id,
                    "agent_slug": getattr(agent, "slug", None),
                    "agent_name": getattr(agent, "name", None),
                    "created_by_user_id": conv.created_by_user_id,
                    "created_by_user_email": getattr(creator, "email", None),
                    "created_at": conv.created_at,
                    "updated_at": conv.updated_at,
                    "message_count": len(msgs),
                    "total_tokens": getattr(conv, "total_tokens", None),
                    "metadata": getattr(conv, "conversation_metadata", None),
                    "messages": [],
                }

                for m in msgs:
                    m_payload = {
                        "id": m.id,
                        "conversation_id": m.conversation_id,
                        "sender": m.sender,
                        "role": m.role,
                        "content_type": m.content_type,
                        "content": m.content,
                        "created_at": m.created_at,
                        "tokens_used": m.tokens_used,
                        "input_tokens": m.input_tokens,
                        "output_tokens": m.output_tokens,
                        "provider_used": m.provider_used,
                        "model_used": m.model_used,
                        "response_time_ms": m.response_time_ms,
                        "tools_used": m.tools_used,
                        "tool_calls": m.tool_calls,
                        "artifacts": m.artifacts,
                        "display_hints": m.display_hints,
                        "suggested_actions": m.suggested_actions,
                        "message_metadata": m.message_metadata,
                    }
                    conv_payload["messages"].append(m_payload)
                    _write_jsonl_line(msg_fp, m_payload)
                    stats["messages_exported"] += 1

                conv_file = conversations_dir / f"conversation_{conv.id}.json"
                _write_json(conv_file, conv_payload)

                _write_jsonl_line(
                    idx_fp,
                    {
                        "conversation_id": conv.id,
                        "file": str(conv_file),
                        "created_at": conv.created_at,
                        "ecosystem_id": conv.ecosystem_id,
                        "ecosystem_slug": getattr(eco, "slug", None),
                        "agent_id": conv.agent_id,
                        "agent_slug": getattr(agent, "slug", None),
                        "message_count": len(msgs),
                    },
                )
                stats["conversations_exported"] += 1

        return stats
    finally:
        db.close()


def _export_logs(cfg: ExportConfig, root: Path) -> Dict[str, Any]:
    from modules.database import SessionLocal
    from modules.models import LogEntry, DetailedLogContext

    logs_dir = root / "logs"
    _ensure_dir(logs_dir)

    out_path = logs_dir / "log_entries.jsonl"
    summary_path = logs_dir / "summary.json"

    since_dt = None
    if cfg.logs_since_days is not None and cfg.logs_since_days > 0:
        since_dt = _utcnow() - timedelta(days=cfg.logs_since_days)

    stats = {
        "min_level": cfg.logs_min_level,
        "since": since_dt,
        "rows_exported": 0,
        "by_level": {"10": 0, "20": 0, "30": 0, "40": 0, "50": 0},
        "files": {
            "entries": str(out_path),
            "summary": str(summary_path),
        },
    }

    db = SessionLocal()
    try:
        q = (
            db.query(LogEntry, DetailedLogContext)
            .outerjoin(DetailedLogContext, DetailedLogContext.log_id == LogEntry.log_id)
            .filter(LogEntry.level >= int(cfg.logs_min_level))
            .order_by(LogEntry.timestamp.asc(), LogEntry.id.asc())
        )
        if since_dt is not None:
            q = q.filter(LogEntry.timestamp >= since_dt)

        with out_path.open("w", encoding="utf-8") as fp:
            for le, detail in q.yield_per(250):
                payload: Dict[str, Any] = {
                    "id": le.id,
                    "log_id": le.log_id,
                    "timestamp": le.timestamp,
                    "level": le.level,
                    "logger": le.logger,
                    "category": le.category,
                    "severity": le.severity,
                    "error_type": le.error_type,
                    "message": le.message,
                    "ecosystem_id": le.ecosystem_id,
                    "user_id": le.user_id,
                    "agent_id": le.agent_id,
                    "conversation_id": le.conversation_id,
                    "request_id": le.request_id,
                    "trace_id": le.trace_id,
                    "span_id": le.span_id,
                    "parent_span_id": le.parent_span_id,
                    "operation_name": le.operation_name,
                    "provider": le.provider,
                    "model": le.model,
                    "input_tokens": le.input_tokens,
                    "output_tokens": le.output_tokens,
                    "total_tokens": le.total_tokens,
                    "cost": le.cost,
                    "tool_name": le.tool_name,
                    "tool_success": le.tool_success,
                    "duration_ms": le.duration_ms,
                    "status_code": le.status_code,
                    "context": le.context,
                    "has_details": le.has_details,
                    "is_retryable": le.is_retryable,
                    "success": le.success,
                    "detailed_context": getattr(detail, "detailed_context", None) if detail else None,
                    "traceback": getattr(detail, "traceback", None) if detail else None,
                }
                _write_jsonl_line(fp, payload)
                stats["rows_exported"] += 1
                key = str(int(le.level))
                stats["by_level"][key] = stats["by_level"].get(key, 0) + 1

        _write_json(summary_path, stats)
        return stats
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=False, default="", help="Directory to write the export bundle into (container path).")
    parser.add_argument("--include-conversations", action="store_true", help="Export conversations/messages.")
    parser.add_argument("--include-logs", action="store_true", help="Export warning/error/critical logs from DB.")
    parser.add_argument("--logs-min-level", type=int, default=30, help="Min log level (30=WARNING, 40=ERROR, 50=CRITICAL).")
    parser.add_argument("--logs-since-days", type=int, default=7, help="Export logs since N days ago (0=all).")
    parser.add_argument("--conversations-since-days", type=int, default=0, help="Export conversations since N days ago (0=all).")
    parser.add_argument("--max-conversations", type=int, default=0, help="Max conversations to export (0=all).")
    args = parser.parse_args()

    ts = _utcnow().strftime("%Y%m%d_%H%M%S")
    out_dir = (args.output_dir or "").strip() or f"/app/logs/exports/{ts}"
    root = Path(out_dir)
    _ensure_dir(root)

    cfg = ExportConfig(
        output_dir=str(root),
        include_conversations=bool(args.include_conversations),
        include_logs=bool(args.include_logs),
        logs_min_level=int(args.logs_min_level),
        logs_since_days=(int(args.logs_since_days) if int(args.logs_since_days) > 0 else None),
        conversations_since_days=(int(args.conversations_since_days) if int(args.conversations_since_days) > 0 else None),
        max_conversations=(int(args.max_conversations) if int(args.max_conversations) > 0 else None),
    )

    if not cfg.include_conversations and not cfg.include_logs:
        # Default to exporting both
        cfg.include_conversations = True
        cfg.include_logs = True

    manifest: Dict[str, Any] = {
        "created_at": _utcnow(),
        "config": asdict(cfg),
        "results": {},
    }

    if cfg.include_conversations:
        manifest["results"]["conversations"] = _export_conversations(cfg, root)

    if cfg.include_logs:
        manifest["results"]["logs"] = _export_logs(cfg, root)

    _write_json(root / "manifest.json", manifest)

    print(f"[OK] Export bundle written to: {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


