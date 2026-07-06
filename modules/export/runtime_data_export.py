"""
Runtime Data Exporter

Exports runtime data (conversations, messages, memories, social posts) in JSONL format
for efficient streaming and large dataset handling.

JSONL format allows:
- Streaming processing (one record at a time)
- Efficient handling of 100k+ records
- Easy resumption after failures
- Simple parsing without loading entire file

Usage:
    from modules.export.runtime_data_export import RuntimeDataExporter

    exporter = RuntimeDataExporter(db, ecosystem_id, export_path)
    stats = exporter.export_all()
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Generator, List, Optional

from sqlalchemy.orm import Session, load_only

logger = logging.getLogger(__name__)


@dataclass
class RuntimeExportOptions:
    """Options for runtime data export."""
    batch_size: int = 1000                    # Records per batch for memory efficiency
    yield_per: int = 500                      # Stream results in chunks (memory optimization)
    max_conversations: Optional[int] = None   # Limit conversations (None = all)
    max_messages_per_conversation: Optional[int] = None  # Limit messages per conversation
    include_memories: bool = True
    include_summaries: bool = True
    include_social: bool = True
    include_workflows: bool = True
    include_analytics: bool = False
    redact_pii: bool = False
    progress_callback: Optional[Callable[[str, int, int], None]] = None  # (entity, current, total)


@dataclass
class RuntimeExportStats:
    """Statistics from runtime export."""
    conversations: int = 0
    messages: int = 0
    memories: int = 0
    summaries: int = 0
    social_posts: int = 0
    social_reactions: int = 0
    workflow_executions: int = 0
    analytics_records: int = 0
    bytes_written: int = 0
    errors: List[str] = field(default_factory=list)


class RuntimeDataExporter:
    """
    Exports runtime data in JSONL format for efficient streaming.

    Each entity type is exported to a separate .jsonl file:
    - conversations.jsonl
    - messages.jsonl
    - memories.jsonl
    - social_posts.jsonl
    - social_reactions.jsonl
    - workflow_executions.jsonl
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        output_dir: Path,
        options: Optional[RuntimeExportOptions] = None,
    ):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.output_dir = Path(output_dir)
        self.options = options or RuntimeExportOptions()
        self.stats = RuntimeExportStats()

    def export_all(self) -> RuntimeExportStats:
        """Export all runtime data."""
        self.output_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"Exporting runtime data for ecosystem {self.ecosystem_id}")

        # Export each data type
        self.export_conversations()
        self.export_messages()

        if self.options.include_memories:
            self.export_memories()

        if self.options.include_summaries:
            self.export_summaries()

        if self.options.include_social:
            self.export_social_posts()
            self.export_social_reactions()

        if self.options.include_workflows:
            self.export_workflow_executions()

        if self.options.include_analytics:
            self.export_analytics()

        logger.info(
            f"Runtime export complete: {self.stats.conversations} conversations, "
            f"{self.stats.messages} messages, {self.stats.memories} memories"
        )

        return self.stats

    def export_conversations(self) -> int:
        """Export conversations to JSONL."""
        from modules.models import Conversation

        output_path = self.output_dir / "conversations.jsonl"
        count = 0

        query = self.db.query(Conversation).filter(
            Conversation.ecosystem_id == self.ecosystem_id
        ).order_by(Conversation.created_at.asc())

        if self.options.max_conversations:
            query = query.limit(self.options.max_conversations)

        with open(output_path, "w", encoding="utf-8") as f:
            for batch in self._batch_query(query, self.options.batch_size):
                for conv in batch:
                    record = self._serialize_conversation(conv)
                    line = json.dumps(record, ensure_ascii=False, default=str)
                    f.write(line + "\n")
                    count += 1
                    self.stats.bytes_written += len(line.encode()) + 1

        self.stats.conversations = count
        logger.info(f"Exported {count} conversations to {output_path}")
        return count

    def export_messages(self) -> int:
        """Export messages to JSONL with streaming optimization."""
        from modules.models import Message, Conversation

        output_path = self.output_dir / "messages.jsonl"
        count = 0

        # Get conversation IDs for this ecosystem
        conv_ids_query = self.db.query(Conversation.id).filter(
            Conversation.ecosystem_id == self.ecosystem_id
        )
        if self.options.max_conversations:
            conv_ids_query = conv_ids_query.limit(self.options.max_conversations)

        conv_ids = [c.id for c in conv_ids_query.all()]

        if not conv_ids:
            logger.info("No conversations found, skipping message export")
            return 0

        # Optimized: Query all messages in batches using IN clause with chunking
        # This avoids N+1 queries (one per conversation)
        chunk_size = 500  # Process conversation IDs in chunks to avoid huge IN clauses

        with open(output_path, "w", encoding="utf-8") as f:
            for i in range(0, len(conv_ids), chunk_size):
                conv_chunk = conv_ids[i:i + chunk_size]

                # Stream results with yield_per for memory efficiency
                msg_query = self.db.query(Message).filter(
                    Message.conversation_id.in_(conv_chunk)
                ).order_by(
                    Message.conversation_id,
                    Message.created_at.asc()
                ).yield_per(self.options.yield_per)

                for msg in msg_query:
                    record = self._serialize_message(msg)
                    line = json.dumps(record, ensure_ascii=False, default=str)
                    f.write(line + "\n")
                    count += 1
                    self.stats.bytes_written += len(line.encode()) + 1

                    # Progress callback
                    if self.options.progress_callback and count % 10000 == 0:
                        self.options.progress_callback("messages", count, -1)

                # Expire objects to free memory after each chunk
                self.db.expire_all()

        self.stats.messages = count
        logger.info(f"Exported {count} messages to {output_path}")
        return count

    def export_memories(self) -> int:
        """Export agent memories to JSONL."""
        from modules.models import AgentMemory

        output_path = self.output_dir / "memories.jsonl"
        count = 0

        query = self.db.query(AgentMemory).filter(
            AgentMemory.ecosystem_id == self.ecosystem_id
        ).order_by(AgentMemory.created_at.asc())

        with open(output_path, "w", encoding="utf-8") as f:
            for batch in self._batch_query(query, self.options.batch_size):
                for memory in batch:
                    record = self._serialize_memory(memory)
                    line = json.dumps(record, ensure_ascii=False, default=str)
                    f.write(line + "\n")
                    count += 1
                    self.stats.bytes_written += len(line.encode()) + 1

        self.stats.memories = count
        logger.info(f"Exported {count} memories to {output_path}")
        return count

    def export_summaries(self) -> int:
        """Export publishable entity summaries to JSONL.

        Summaries are load-bearing: a content item is only listed on the public
        ``/discover`` surface when it has a Summary with status NOT IN
        ('draft','archived'). Re-generating them after every reset costs LLM
        tokens + time (the summary bootstrap doctor re-derives any missing
        ones), so we preserve the completed summaries here and restore them on
        import (see RuntimeDataImporter.import_summaries).

        Only publishable summaries are exported; drafts/archived are skipped
        (they are placeholders the bootstrap doctor would regenerate anyway).
        Each record carries its subject's STABLE key (slug/filename) in
        ``subject_ref`` rather than the numeric subject_id, because content ids
        are reassigned on reseed -- the importer re-associates by slug through
        the IDMapper, exactly how memories re-link to agents.
        """
        from modules.models import Summary

        output_path = self.output_dir / "summaries.jsonl"
        count = 0

        query = self.db.query(Summary).filter(
            Summary.ecosystem_id == self.ecosystem_id,
            Summary.status.notin_(["draft", "archived"]),
        ).order_by(Summary.created_at.asc())

        with open(output_path, "w", encoding="utf-8") as f:
            for batch in self._batch_query(query, self.options.batch_size):
                for summary in batch:
                    subject_ref = self._resolve_summary_subject_ref(summary)
                    if subject_ref is None:
                        # Subject can't be re-associated by a stable key on
                        # reseed -- skip rather than emit a dangling record.
                        continue
                    record = self._serialize_summary(summary, subject_ref)
                    line = json.dumps(record, ensure_ascii=False, default=str)
                    f.write(line + "\n")
                    count += 1
                    self.stats.bytes_written += len(line.encode()) + 1

        self.stats.summaries = count
        logger.info(f"Exported {count} summaries to {output_path}")
        return count

    def _resolve_summary_subject_ref(self, summary) -> Optional[Dict[str, Any]]:
        """Resolve a summary's subject to a stable, reseed-safe reference.

        Returns ``{entity_type, slug, name}`` for the IDMapper, or None when the
        subject can't be keyed by a stable identifier. Content ids change on
        reseed; slugs/filenames do not.
        """
        st = (summary.subject_type or "").strip().lower()
        if st in ("document", "content"):
            from modules.models import Content
            c = self.db.query(Content).filter(Content.id == summary.subject_id).first()
            if not c:
                return None
            slug = getattr(c, "slug", None)
            name = getattr(c, "filename", None)
            if not slug and not name:
                return None
            return {"entity_type": "content", "slug": slug, "name": name}
        if st == "conversation":
            # Conversations are recreated + registered by the importer, so the
            # source id resolves through the mapper -- no slug needed.
            return {"entity_type": "conversation", "slug": None, "name": None}
        # Other subject types (agent/skill/job_template/...) are not yet
        # re-associated here; skip to avoid dangling references.
        return None

    def _serialize_summary(self, summary, subject_ref: Dict[str, Any]) -> Dict[str, Any]:
        """Serialize a Summary, carrying the stable ``subject_ref`` for
        re-linking on import.

        Omits the surrogate id (autoincrement), federation ids, and analytics
        counters (transient) -- the importer recreates the row fresh. Keeps
        everything that makes the summary publishable + displayable.
        """
        return {
            "subject_type": summary.subject_type,
            "subject_id": summary.subject_id,        # source id (conversation mapper fallback)
            "subject_ref": subject_ref,              # stable re-association key
            "title": summary.title,
            "source_title": summary.source_title,
            "summary": summary.summary,
            "key_points": summary.key_points,
            "sentiment": summary.sentiment,
            "status": summary.status,
            "category": summary.category,
            "tags": summary.tags,
            "generation_method": summary.generation_method,
            "confidence": summary.confidence,
            "requires_review": summary.requires_review,
            "version": summary.version,
            "extended_data": summary.extended_data,
            "created_at": self._serialize_datetime(summary.created_at),
            "updated_at": self._serialize_datetime(summary.updated_at),
        }

    def export_social_posts(self) -> int:
        """Export social posts to JSONL."""
        from modules.models import SocialPost

        output_path = self.output_dir / "social_posts.jsonl"
        count = 0

        query = self.db.query(SocialPost).filter(
            SocialPost.ecosystem_id == self.ecosystem_id
        ).order_by(SocialPost.created_at.asc())

        with open(output_path, "w", encoding="utf-8") as f:
            for batch in self._batch_query(query, self.options.batch_size):
                for post in batch:
                    record = self._serialize_social_post(post)
                    line = json.dumps(record, ensure_ascii=False, default=str)
                    f.write(line + "\n")
                    count += 1
                    self.stats.bytes_written += len(line.encode()) + 1

        self.stats.social_posts = count
        logger.info(f"Exported {count} social posts to {output_path}")
        return count

    def export_social_reactions(self) -> int:
        """Export social reactions to JSONL."""
        from modules.models import SocialReaction, SocialPost

        output_path = self.output_dir / "social_reactions.jsonl"
        count = 0

        # Get post IDs for this ecosystem
        post_ids = [p.id for p in self.db.query(SocialPost.id).filter(
            SocialPost.ecosystem_id == self.ecosystem_id
        ).all()]

        if not post_ids:
            logger.info("No social posts found, skipping reaction export")
            return 0

        query = self.db.query(SocialReaction).filter(
            SocialReaction.post_id.in_(post_ids)
        ).order_by(SocialReaction.created_at.asc())

        with open(output_path, "w", encoding="utf-8") as f:
            for batch in self._batch_query(query, self.options.batch_size):
                for reaction in batch:
                    record = self._serialize_social_reaction(reaction)
                    line = json.dumps(record, ensure_ascii=False, default=str)
                    f.write(line + "\n")
                    count += 1
                    self.stats.bytes_written += len(line.encode()) + 1

        self.stats.social_reactions = count
        logger.info(f"Exported {count} social reactions to {output_path}")
        return count

    def export_workflow_executions(self) -> int:
        """Export workflow executions to JSONL."""
        from modules.models import WorkflowExecution

        output_path = self.output_dir / "workflow_executions.jsonl"
        count = 0

        query = self.db.query(WorkflowExecution).filter(
            WorkflowExecution.ecosystem_id == self.ecosystem_id
        ).order_by(WorkflowExecution.started_at.asc())

        with open(output_path, "w", encoding="utf-8") as f:
            for batch in self._batch_query(query, self.options.batch_size):
                for execution in batch:
                    record = self._serialize_workflow_execution(execution)
                    line = json.dumps(record, ensure_ascii=False, default=str)
                    f.write(line + "\n")
                    count += 1
                    self.stats.bytes_written += len(line.encode()) + 1

        self.stats.workflow_executions = count
        logger.info(f"Exported {count} workflow executions to {output_path}")
        return count

    def export_analytics(self) -> int:
        """Export analytics records to JSONL."""
        from modules.models import EcosystemAnalytics, UnifiedCostRecord

        output_path = self.output_dir / "analytics.jsonl"
        count = 0

        with open(output_path, "w", encoding="utf-8") as f:
            # Export daily metrics
            analytics_query = self.db.query(EcosystemAnalytics).filter(
                EcosystemAnalytics.ecosystem_id == self.ecosystem_id
            ).order_by(EcosystemAnalytics.date.desc()).limit(365)

            for analytics in analytics_query.all():
                record = {
                    "type": "daily_metrics",
                    "id": analytics.id,
                    "date": str(analytics.date) if hasattr(analytics, 'date') else None,
                    "period_type": getattr(analytics, 'period_type', None),
                    "conversations_count": getattr(analytics, 'conversations_count', 0),
                    "messages_count": getattr(analytics, 'messages_count', 0),
                    "active_users": getattr(analytics, 'active_users', 0),
                    "active_agents": getattr(analytics, 'active_agents', 0),
                    "total_tokens": getattr(analytics, 'total_tokens', 0),
                    "total_cost": float(analytics.total_cost) if getattr(analytics, 'total_cost', None) else 0,
                }
                line = json.dumps(record, ensure_ascii=False, default=str)
                f.write(line + "\n")
                count += 1
                self.stats.bytes_written += len(line.encode()) + 1

            # Export costs from UnifiedCostRecord
            costs_query = self.db.query(UnifiedCostRecord).filter(
                UnifiedCostRecord.ecosystem_id == self.ecosystem_id
            ).order_by(UnifiedCostRecord.created_at.desc()).limit(10000)

            for cost in costs_query.all():
                record = {
                    "type": "cost_record",
                    "id": cost.id,
                    "modality": cost.modality,
                    "model": cost.model_name,
                    "provider": cost.provider,
                    "input_tokens": cost.input_tokens,
                    "output_tokens": cost.output_tokens,
                    "total_cost": float(cost.cost_usd) if cost.cost_usd else 0,
                    "conversation_id": cost.conversation_id,
                    "agent_id": cost.agent_id,
                    "created_at": self._serialize_datetime(cost.created_at),
                }
                line = json.dumps(record, ensure_ascii=False, default=str)
                f.write(line + "\n")
                count += 1
                self.stats.bytes_written += len(line.encode()) + 1

        self.stats.analytics_records = count
        logger.info(f"Exported {count} analytics records to {output_path}")
        return count

    def _batch_query(self, query, batch_size: int) -> Generator:
        """Yield query results in batches for memory efficiency."""
        offset = 0
        while True:
            batch = query.offset(offset).limit(batch_size).all()
            if not batch:
                break
            yield batch
            offset += batch_size

    def _serialize_conversation(self, conv) -> Dict[str, Any]:
        """Serialize a conversation for export."""
        return {
            "id": conv.id,
            "title": conv.title,
            "conversation_type": conv.conversation_type,
            "status": conv.status,
            "agent_id": conv.agent_id,
            "created_by_user_id": conv.created_by_user_id,
            "ecosystem_id": conv.ecosystem_id,
            "message_count": conv.message_count,
            "total_tokens": conv.total_tokens,
            "orchestration_mode": conv.orchestration_mode,
            "participants": conv.participants,
            "conversation_metadata": conv.conversation_metadata,
            "last_activity_at": self._serialize_datetime(conv.last_activity_at),
            "created_at": self._serialize_datetime(conv.created_at),
            "updated_at": self._serialize_datetime(conv.updated_at),
        }

    def _serialize_message(self, msg) -> Dict[str, Any]:
        """Serialize a message for export."""
        return {
            "id": msg.id,
            "conversation_id": msg.conversation_id,
            "role": msg.role,
            "sender": msg.sender,
            "content": msg.content,
            "content_type": msg.content_type,
            "tokens_used": msg.tokens_used,
            "model_used": msg.model_used,
            "provider_used": msg.provider_used,
            "tool_calls": msg.tool_calls,
            "tools_used": msg.tools_used,
            "reasoning": msg.reasoning,
            "confidence": msg.confidence,
            "message_metadata": msg.message_metadata,
            "created_at": self._serialize_datetime(msg.created_at),
        }

    def _serialize_memory(self, memory) -> Dict[str, Any]:
        """Serialize a memory for export.

        Carries the full ``AgentMemory`` row shape so the importer can
        restore write-classifier state (content_hash, occurrence_count,
        valid_from/valid_to chain, contradicts/distilled provenance,
        about_entity attribution, verification metadata) without
        re-triggering duplicate detection on every re-imported memory.

        Fields intentionally omitted:
          * ``embedding`` / ``embedding_1024`` / ``embedding_1536`` --
            re-computed on import via the embedding service so the
            target stack's configured embedding model wins. The
            importer's ``memory_embedding_mode`` flag controls behavior.
          * ``tsv`` -- Postgres-generated column.
          * ``id`` -- autoincrement primary key; the importer keys on
            ``memory_id`` (UUID) so the surrogate id is recomputed.
        """
        return {
            "id": memory.id,
            "memory_id": memory.memory_id,
            "ecosystem_id": memory.ecosystem_id,
            "entity_type": memory.entity_type,
            "entity_id": memory.entity_id,
            "memory_category": memory.memory_category,
            "content": memory.content,
            "structured_data": memory.structured_data,
            "importance_score": memory.importance_score,
            "accessed_count": memory.accessed_count,
            "source_conversation_id": memory.source_conversation_id,
            "created_at": self._serialize_datetime(memory.created_at),
            "updated_at": self._serialize_datetime(memory.updated_at),
            # Extended memory type system -- the write classifier and
            # retrieval tier system both depend on these.
            "memory_type": memory.memory_type,
            "tier": memory.tier,
            "schema_version": memory.schema_version,
            "temporal_context": memory.temporal_context,
            # Dedup / supersession chain. Without ``content_hash`` and
            # ``occurrence_count`` the importer would re-trigger the
            # write classifier as if every memory were novel.
            "content_hash": memory.content_hash,
            "occurrence_count": memory.occurrence_count,
            "first_occurred_at": self._serialize_datetime(memory.first_occurred_at),
            "valid_from": self._serialize_datetime(memory.valid_from),
            "valid_to": self._serialize_datetime(memory.valid_to),
            "superseded_by_memory_id": memory.superseded_by_memory_id,
            "supersedes_memory_id": memory.supersedes_memory_id,
            "contradicts_memory_ids": memory.contradicts_memory_ids,
            "distilled_from_memory_ids": memory.distilled_from_memory_ids,
            # Attribution: who/what the memory is ABOUT (vs the entity
            # that created it). Different agents may own memories about
            # the same user/agent/project.
            "about_entity_type": memory.about_entity_type,
            "about_entity_id": memory.about_entity_id,
            # Creator provenance and isolation gates.
            "creator_agent_id": memory.creator_agent_id,
            "conversation_id": memory.conversation_id,
            "is_institutional": memory.is_institutional,
            "write_capability": memory.write_capability,
            "visibility": memory.visibility,
            # Lifecycle + verification (memory feedback-loop guards).
            "expires_at": self._serialize_datetime(memory.expires_at),
            "requires_verification": memory.requires_verification,
            "verification_prompt": memory.verification_prompt,
            "last_verified_at": self._serialize_datetime(memory.last_verified_at),
            "verification_count": memory.verification_count,
            # Source linkage.
            "source_message_id": memory.source_message_id,
            "extracted_at": self._serialize_datetime(memory.extracted_at),
            "last_accessed_at": self._serialize_datetime(memory.last_accessed_at),
            # Embedding metadata. The vector itself is NOT exported (re-
            # computed on import). The model name lets the importer
            # decide whether to reuse or recompute (e.g. when the
            # target stack runs a different embedding provider).
            "embedding_dim": memory.embedding_dim,
            "embedding_model": memory.embedding_model,
        }

    def _serialize_social_post(self, post) -> Dict[str, Any]:
        """Serialize a social post for export."""
        return {
            "id": post.id,
            "ecosystem_id": post.ecosystem_id,
            "author_agent_id": post.author_agent_id,
            "author_user_id": post.author_user_id,
            "post_type": post.post_type,
            "title": post.title,
            "content": post.content,
            "tags": post.tags,
            "visibility": post.visibility,
            "parent_post_id": post.parent_post_id,
            "thread_depth": post.thread_depth,
            "reaction_counts": post.reaction_counts,
            "comment_count": post.comment_count,
            "related_ecosystem_id": post.related_ecosystem_id,
            "location_context": post.location_context,
            "created_at": self._serialize_datetime(post.created_at),
            "edited_at": self._serialize_datetime(post.edited_at),
        }

    def _serialize_social_reaction(self, reaction) -> Dict[str, Any]:
        """Serialize a social reaction for export."""
        return {
            "id": reaction.id,
            "post_id": reaction.post_id,
            "reactor_agent_id": getattr(reaction, 'reactor_agent_id', None),
            "reactor_user_id": getattr(reaction, 'reactor_user_id', None),
            "reaction_type": reaction.reaction_type,
            "created_at": self._serialize_datetime(reaction.created_at),
        }

    def _serialize_workflow_execution(self, execution) -> Dict[str, Any]:
        """Serialize a workflow execution for export."""
        return {
            "id": execution.id,
            "workflow_id": execution.workflow_id,
            "ecosystem_id": execution.ecosystem_id,
            "status": execution.status,
            "trigger_type": execution.trigger_type,
            "input_state": execution.input_state,
            "output_state": execution.output_state,
            "error_message": execution.error_message,
            "started_at": self._serialize_datetime(execution.started_at),
            "completed_at": self._serialize_datetime(execution.completed_at),
            "duration_ms": execution.duration_ms,
        }

    def _serialize_datetime(self, dt) -> Optional[str]:
        """Serialize datetime to ISO format."""
        if dt is None:
            return None
        return dt.isoformat() if hasattr(dt, 'isoformat') else str(dt)


def export_runtime_data(
    db: Session,
    ecosystem_id: int,
    output_dir: Path,
    options: Optional[RuntimeExportOptions] = None,
) -> RuntimeExportStats:
    """Convenience function to export runtime data."""
    exporter = RuntimeDataExporter(db, ecosystem_id, output_dir, options)
    return exporter.export_all()
