"""
Runtime Data Importer

Imports runtime data (conversations, messages, memories, social posts) from JSONL files.

Works with exports created by runtime_data_export module.
Uses IDMapper to resolve entity references (agent IDs, user IDs, etc.).
Supports checkpointing for resumable imports of large datasets.

Usage:
    from modules.import_migration import RuntimeDataImporter, IDMapper

    mapper = IDMapper(db, target_ecosystem_id)
    importer = RuntimeDataImporter(db, target_ecosystem_id, import_path, mapper)
    stats = importer.import_all()

    # Resume from checkpoint
    importer = RuntimeDataImporter(db, ecosystem_id, import_path, mapper,
                                   options=RuntimeImportOptions(enable_checkpoint=True))
    stats = importer.import_all()  # Automatically resumes from last checkpoint
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Generator, List, Optional

from sqlalchemy.orm import Session

from modules.import_migration.id_mapper import IDMapper, EntityRef
from modules.import_migration.checkpoint import (
    CheckpointManager,
    find_existing_checkpoint,
    get_checkpoint_path,
)
from modules.utils.slug_generator import generate_short_code

logger = logging.getLogger(__name__)


@dataclass
class RuntimeImportOptions:
    """Options for runtime data import."""
    batch_size: int = 500                 # Records to commit per batch (increased for bulk)
    use_bulk_insert: bool = True          # Use bulk insert operations
    preload_mappings: bool = True         # Pre-load ID mappings for performance
    enable_checkpoint: bool = True        # Enable checkpointing for resume
    checkpoint_interval: int = 1000       # Save checkpoint every N records
    resume_from_checkpoint: bool = True   # Auto-resume if checkpoint exists
    import_conversations: bool = True
    import_messages: bool = True
    import_memories: bool = True
    import_summaries: bool = True
    import_social: bool = True
    import_workflows: bool = False        # Workflow executions usually not imported
    skip_on_error: bool = True           # Continue on individual record errors
    preserve_timestamps: bool = True      # Keep original created_at/updated_at
    progress_callback: Optional[Callable[[str, int, int], None]] = None  # (entity, current, total)


@dataclass
class RuntimeImportStats:
    """Statistics from runtime import."""
    conversations: int = 0
    conversations_skipped: int = 0
    messages: int = 0
    messages_skipped: int = 0
    memories: int = 0
    memories_skipped: int = 0
    summaries: int = 0
    summaries_skipped: int = 0
    social_posts: int = 0
    social_posts_skipped: int = 0
    social_reactions: int = 0
    social_reactions_skipped: int = 0
    workflow_executions: int = 0
    errors: List[str] = field(default_factory=list)


class RuntimeDataImporter:
    """
    Imports runtime data from JSONL files with checkpoint support.

    Foreign keys are resolved via IDMapper:
    - agent_id -> mapped agent ID
    - user_id -> mapped user ID
    - conversation_id -> mapped conversation ID (for messages)

    Checkpointing enables resumable imports for large datasets.
    """

    def __init__(
        self,
        db: Session,
        target_ecosystem_id: int,
        import_dir: Path,
        id_mapper: IDMapper,
        options: Optional[RuntimeImportOptions] = None,
        checkpoint: Optional[CheckpointManager] = None,
    ):
        self.db = db
        self.target_ecosystem_id = target_ecosystem_id
        self.import_dir = Path(import_dir)
        self.mapper = id_mapper
        self.options = options or RuntimeImportOptions()
        self.stats = RuntimeImportStats()
        self.checkpoint = checkpoint
        self._is_resuming = False

        # Initialize checkpoint if enabled
        if self.options.enable_checkpoint and not self.checkpoint:
            self._init_checkpoint()

    def _init_checkpoint(self) -> None:
        """Initialize or load checkpoint."""
        checkpoint_path = get_checkpoint_path(self.import_dir)

        # Check for existing checkpoint
        if self.options.resume_from_checkpoint:
            existing = find_existing_checkpoint(self.import_dir)
            if existing:
                logger.info(f"Found existing checkpoint: {existing}")
                self.checkpoint = CheckpointManager(existing)
                self._is_resuming = True

                # Restore ID mappings from checkpoint
                self.checkpoint.restore_id_mappings(self.mapper)
                return

        # Create new checkpoint
        self.checkpoint = CheckpointManager(
            checkpoint_path,
            auto_save_interval=self.options.checkpoint_interval,
        )
        self.checkpoint.set_metadata(
            target_ecosystem_id=self.target_ecosystem_id,
        )

    def import_all(self) -> RuntimeImportStats:
        """Import all runtime data in dependency order with checkpoint support."""
        logger.info(f"Importing runtime data for ecosystem {self.target_ecosystem_id}")

        if self._is_resuming:
            logger.info("Resuming from checkpoint...")
            summary = self.checkpoint.get_summary()
            for entity, progress in summary.get("entities", {}).items():
                if progress.get("completed"):
                    logger.info(f"  {entity}: completed ({progress['processed']} records)")
                else:
                    logger.info(f"  {entity}: resuming from record {progress['processed']}")

        if self.checkpoint:
            self.checkpoint.set_status("in_progress")

        # Pre-load ID mappings for performance (avoids per-record DB lookups)
        if self.options.preload_mappings and not self._is_resuming:
            logger.info("Pre-loading ID mappings...")
            self.mapper.preload_all()

        try:
            # Import in dependency order
            if self.options.import_conversations:
                if not (self.checkpoint and self.checkpoint.is_completed("conversations")):
                    self.import_conversations()

            if self.options.import_messages:
                if not (self.checkpoint and self.checkpoint.is_completed("messages")):
                    self.import_messages()

            if self.options.import_memories:
                if not (self.checkpoint and self.checkpoint.is_completed("memories")):
                    self.import_memories()

            if self.options.import_social:
                if not (self.checkpoint and self.checkpoint.is_completed("social_posts")):
                    self.import_social_posts()
                if not (self.checkpoint and self.checkpoint.is_completed("social_reactions")):
                    self.import_social_reactions()

            # Summaries last: content is already seeded (slug-resolvable) and
            # conversations have been imported + registered, so subject_ref
            # re-association can resolve against the target ecosystem.
            if self.options.import_summaries:
                if not (self.checkpoint and self.checkpoint.is_completed("summaries")):
                    self.import_summaries()

            # Mark import as completed
            if self.checkpoint:
                self.checkpoint.set_status("completed")

            logger.info(
                f"Runtime import complete: {self.stats.conversations} conversations, "
                f"{self.stats.messages} messages, {self.stats.memories} memories"
            )

        except Exception as e:
            if self.checkpoint:
                self.checkpoint.set_status("failed")
                self.checkpoint.add_error("import", str(e))
            raise

        finally:
            # Always save checkpoint on exit
            if self.checkpoint:
                self.checkpoint.save()

        return self.stats

    def import_conversations(self) -> int:
        """Import conversations from JSONL with checkpoint support."""
        from modules.models import Conversation

        input_path = self.import_dir / "conversations.jsonl"
        if not input_path.exists():
            logger.info("No conversations.jsonl found, skipping")
            if self.checkpoint:
                self.checkpoint.mark_completed("conversations")
            return 0

        # Get resume position if resuming
        resume_line = 0
        if self.checkpoint and self._is_resuming:
            resume_line = self.checkpoint.get_resume_line("conversations")
            if resume_line > 0:
                logger.info(f"Resuming conversations from line {resume_line}")

        # Count total for progress reporting
        total_lines = sum(1 for _ in open(input_path, "r", encoding="utf-8"))
        if self.checkpoint:
            self.checkpoint.init_entity("conversations", total=total_lines)

        count = 0
        batch = []
        line_number = 0

        for record in self._read_jsonl(input_path):
            line_number += 1

            # Skip already-processed lines when resuming
            if line_number <= resume_line:
                continue

            try:
                conv = self._create_conversation(record)
                if conv:
                    batch.append(conv)
                    count += 1

                    # Register mapping for messages to reference
                    source_id = record.get("id")
                    if source_id:
                        self.mapper.register("conversation", source_id, conv.id)
                        # Also save to checkpoint for resume
                        if self.checkpoint:
                            self.checkpoint.register_id_mapping("conversation", source_id, conv.id)

                    if len(batch) >= self.options.batch_size:
                        self.db.add_all(batch)
                        self.db.commit()
                        batch = []

                    # Update checkpoint progress
                    if self.checkpoint:
                        self.checkpoint.update_progress(
                            "conversations",
                            line_number=line_number,
                            source_id=source_id,
                        )
                else:
                    self.stats.conversations_skipped += 1
                    if self.checkpoint:
                        self.checkpoint.update_progress(
                            "conversations",
                            line_number=line_number,
                            processed=0,
                            skipped=1,
                        )

                # Report progress
                if self.options.progress_callback and line_number % 100 == 0:
                    self.options.progress_callback("conversations", line_number, total_lines)

            except Exception as e:
                error_msg = f"Error importing conversation {record.get('id')}: {e}"
                logger.error(error_msg)
                self.stats.errors.append(error_msg)
                if self.checkpoint:
                    self.checkpoint.add_error("conversations", error_msg, record.get("id"))
                    self.checkpoint.update_progress(
                        "conversations",
                        line_number=line_number,
                        processed=0,
                        errors=1,
                    )
                if not self.options.skip_on_error:
                    raise

        # Commit remaining
        if batch:
            self.db.add_all(batch)
            self.db.commit()

        # Mark completed
        if self.checkpoint:
            self.checkpoint.mark_completed("conversations")

        self.stats.conversations = count
        logger.info(f"Imported {count} conversations")
        return count

    def _create_conversation(self, record: Dict[str, Any]) -> Optional[Any]:
        """Create a Conversation instance from import record."""
        from modules.models import Conversation

        # Resolve agent_id
        agent_id = None
        if record.get("agent_id"):
            agent_id = self.mapper.resolve(EntityRef(
                entity_type="agent",
                source_id=record["agent_id"],
            ))

        # Resolve user_id
        user_id = None
        if record.get("created_by_user_id"):
            user_id = self.mapper.resolve(EntityRef(
                entity_type="user",
                source_id=record["created_by_user_id"],
            ))

        conv = Conversation(
            slug=record.get("slug") or generate_short_code(),
            title=record.get("title"),
            conversation_type=record.get("conversation_type", "user-agent"),
            status=record.get("status", "active"),
            agent_id=agent_id,
            created_by_user_id=user_id,
            ecosystem_id=self.target_ecosystem_id,
            message_count=0,  # Will be updated as messages are imported
            total_tokens=record.get("total_tokens", 0),
            orchestration_mode=record.get("orchestration_mode"),
            participants=record.get("participants"),
            conversation_metadata=record.get("conversation_metadata"),
            # LangGraph thread_id - required for checkpointing
            # Preserve from source if available, otherwise generate new
            langgraph_thread_id=record.get("langgraph_thread_id") or str(uuid.uuid4()),
        )

        # Preserve timestamps if requested
        if self.options.preserve_timestamps:
            if record.get("created_at"):
                conv.created_at = self._parse_datetime(record["created_at"])
            if record.get("updated_at"):
                conv.updated_at = self._parse_datetime(record["updated_at"])
            if record.get("last_activity_at"):
                conv.last_activity_at = self._parse_datetime(record["last_activity_at"])

        self.db.add(conv)
        self.db.flush()  # Get ID for mapping
        return conv

    def import_messages(self) -> int:
        """Import messages from JSONL with checkpoint support."""
        from modules.models import Message

        input_path = self.import_dir / "messages.jsonl"
        if not input_path.exists():
            logger.info("No messages.jsonl found, skipping")
            if self.checkpoint:
                self.checkpoint.mark_completed("messages")
            return 0

        # Get resume position if resuming
        resume_line = 0
        if self.checkpoint and self._is_resuming:
            resume_line = self.checkpoint.get_resume_line("messages")
            if resume_line > 0:
                logger.info(f"Resuming messages from line {resume_line}")

        # Count total for progress reporting
        total_lines = sum(1 for _ in open(input_path, "r", encoding="utf-8"))
        if self.checkpoint:
            self.checkpoint.init_entity("messages", total=total_lines)

        count = 0
        batch = []
        line_number = 0

        for record in self._read_jsonl(input_path):
            line_number += 1

            # Skip already-processed lines when resuming
            if line_number <= resume_line:
                continue

            try:
                # Resolve conversation_id
                conv_id = self.mapper.resolve(EntityRef(
                    entity_type="conversation",
                    source_id=record.get("conversation_id"),
                ))

                if not conv_id:
                    logger.debug(f"Skipping message, conversation not found: {record.get('conversation_id')}")
                    self.stats.messages_skipped += 1
                    if self.checkpoint:
                        self.checkpoint.update_progress(
                            "messages",
                            line_number=line_number,
                            processed=0,
                            skipped=1,
                        )
                    continue

                msg = self._create_message(record, conv_id)
                if msg:
                    batch.append(msg)
                    count += 1

                    if len(batch) >= self.options.batch_size:
                        self.db.add_all(batch)
                        self.db.commit()
                        batch = []

                    # Update checkpoint progress
                    if self.checkpoint:
                        self.checkpoint.update_progress(
                            "messages",
                            line_number=line_number,
                            source_id=record.get("id"),
                        )
                else:
                    self.stats.messages_skipped += 1
                    if self.checkpoint:
                        self.checkpoint.update_progress(
                            "messages",
                            line_number=line_number,
                            processed=0,
                            skipped=1,
                        )

                # Report progress
                if self.options.progress_callback and line_number % 100 == 0:
                    self.options.progress_callback("messages", line_number, total_lines)

            except Exception as e:
                error_msg = f"Error importing message {record.get('id')}: {e}"
                logger.error(error_msg)
                self.stats.errors.append(error_msg)
                if self.checkpoint:
                    self.checkpoint.add_error("messages", error_msg, record.get("id"))
                    self.checkpoint.update_progress(
                        "messages",
                        line_number=line_number,
                        processed=0,
                        errors=1,
                    )
                if not self.options.skip_on_error:
                    raise

        # Commit remaining
        if batch:
            self.db.add_all(batch)
            self.db.commit()

        # Conversation.message_count is maintained by the after_insert listener
        # as each Message above commits (add_all goes through the ORM
        # unit-of-work, so the event fires per row). No bulk recount here — it
        # would double-count what the listener already tallied. The periodic
        # reconcile sweep (conversation_maintenance_tasks) is the backstop for
        # any conversation whose messages were loaded by a non-ORM path.

        # Mark completed
        if self.checkpoint:
            self.checkpoint.mark_completed("messages")

        self.stats.messages = count
        logger.info(f"Imported {count} messages")
        return count

    def _create_message(self, record: Dict[str, Any], conversation_id: int) -> Optional[Any]:
        """Create a Message instance from import record."""
        from modules.models import Message

        msg = Message(
            conversation_id=conversation_id,
            role=record.get("role", "user"),
            sender=record.get("sender"),
            content=record.get("content", ""),
            content_type=record.get("content_type", "text"),
            tokens_used=record.get("tokens_used", 0),
            model_used=record.get("model_used"),
            provider_used=record.get("provider_used"),
            tool_calls=record.get("tool_calls"),
            tools_used=record.get("tools_used"),
            reasoning=record.get("reasoning"),
            confidence=record.get("confidence"),
            message_metadata=record.get("message_metadata"),
        )

        if self.options.preserve_timestamps and record.get("created_at"):
            msg.created_at = self._parse_datetime(record["created_at"])

        return msg

    def import_memories(self) -> int:
        """Import agent memories from JSONL with checkpoint support."""
        from modules.models import AgentMemory

        input_path = self.import_dir / "memories.jsonl"
        if not input_path.exists():
            logger.info("No memories.jsonl found, skipping")
            if self.checkpoint:
                self.checkpoint.mark_completed("memories")
            return 0

        # Get resume position if resuming
        resume_line = 0
        if self.checkpoint and self._is_resuming:
            resume_line = self.checkpoint.get_resume_line("memories")
            if resume_line > 0:
                logger.info(f"Resuming memories from line {resume_line}")

        # Count total for progress reporting
        total_lines = sum(1 for _ in open(input_path, "r", encoding="utf-8"))
        if self.checkpoint:
            self.checkpoint.init_entity("memories", total=total_lines)

        count = 0
        batch = []
        line_number = 0

        for record in self._read_jsonl(input_path):
            line_number += 1

            # Skip already-processed lines when resuming
            if line_number <= resume_line:
                continue

            try:
                memory = self._create_memory(record)
                if memory:
                    batch.append(memory)
                    count += 1

                    if len(batch) >= self.options.batch_size:
                        self.db.add_all(batch)
                        self.db.commit()
                        batch = []

                    # Update checkpoint progress
                    if self.checkpoint:
                        self.checkpoint.update_progress(
                            "memories",
                            line_number=line_number,
                            source_id=record.get("id"),
                        )
                else:
                    self.stats.memories_skipped += 1
                    if self.checkpoint:
                        self.checkpoint.update_progress(
                            "memories",
                            line_number=line_number,
                            processed=0,
                            skipped=1,
                        )

                # Report progress
                if self.options.progress_callback and line_number % 100 == 0:
                    self.options.progress_callback("memories", line_number, total_lines)

            except Exception as e:
                error_msg = f"Error importing memory {record.get('id')}: {e}"
                logger.error(error_msg)
                self.stats.errors.append(error_msg)
                if self.checkpoint:
                    self.checkpoint.add_error("memories", error_msg, record.get("id"))
                    self.checkpoint.update_progress(
                        "memories",
                        line_number=line_number,
                        processed=0,
                        errors=1,
                    )
                if not self.options.skip_on_error:
                    raise

        # Commit remaining
        if batch:
            self.db.add_all(batch)
            self.db.commit()

        # Mark completed
        if self.checkpoint:
            self.checkpoint.mark_completed("memories")

        self.stats.memories = count
        logger.info(f"Imported {count} memories")
        return count

    def import_summaries(self) -> int:
        """Import preserved entity summaries from JSONL.

        Restores completed summaries so freshly-seeded content is publicly
        listable immediately and the summary bootstrap doctor does not
        re-generate them via the LLM. Each summary's subject is re-associated by
        the stable slug/filename carried in ``subject_ref`` (content ids change
        on reseed), matching how memories re-link to agents.
        """
        input_path = self.import_dir / "summaries.jsonl"
        if not input_path.exists():
            logger.info("No summaries.jsonl found, skipping")
            if self.checkpoint:
                self.checkpoint.mark_completed("summaries")
            return 0

        total_lines = sum(1 for _ in open(input_path, "r", encoding="utf-8"))
        if self.checkpoint:
            self.checkpoint.init_entity("summaries", total=total_lines)

        count = 0
        batch = []
        line_number = 0

        for record in self._read_jsonl(input_path):
            line_number += 1
            try:
                summary = self._create_summary(record)
                if summary:
                    batch.append(summary)
                    count += 1
                    if len(batch) >= self.options.batch_size:
                        self.db.add_all(batch)
                        self.db.commit()
                        batch = []
                else:
                    self.stats.summaries_skipped += 1

                if self.options.progress_callback and line_number % 100 == 0:
                    self.options.progress_callback("summaries", line_number, total_lines)
            except Exception as e:
                error_msg = (
                    f"Error importing summary "
                    f"{record.get('subject_type')}:{record.get('subject_id')}: {e}"
                )
                logger.error(error_msg)
                self.stats.errors.append(error_msg)
                if not self.options.skip_on_error:
                    raise

        if batch:
            self.db.add_all(batch)
            self.db.commit()

        if self.checkpoint:
            self.checkpoint.mark_completed("summaries")

        self.stats.summaries = count
        logger.info(
            f"Imported {count} summaries ({self.stats.summaries_skipped} skipped)"
        )
        return count

    def _create_summary(self, record: Dict[str, Any]) -> Optional[Any]:
        """Build a Summary from an import record, re-associating its subject via
        the stable ``subject_ref``. Returns None to skip (subject unresolved, or
        a summary already exists for that subject)."""
        from modules.models import Summary

        subject_type = record.get("subject_type")
        subject_ref = record.get("subject_ref") or {}
        ent = subject_ref.get("entity_type")
        if not subject_type or not ent:
            return None

        # Resolve subject -> target id by stable key (slug/filename); the
        # conversation case falls back to the registered source-id mapping.
        if ent == "conversation":
            new_subject_id = self.mapper.resolve(EntityRef(
                entity_type="conversation",
                source_id=record.get("subject_id"),
            ))
        else:
            new_subject_id = self.mapper.resolve(EntityRef(
                entity_type=ent,
                slug=subject_ref.get("slug"),
                name=subject_ref.get("name"),
            ))

        if not new_subject_id:
            logger.debug(
                f"Skipping summary, subject not resolved: {subject_type}:{subject_ref}"
            )
            return None

        # uq_summary_subject is (subject_type, subject_id) -- don't clobber an
        # existing summary for the same subject.
        existing = self.db.query(Summary).filter(
            Summary.ecosystem_id == self.target_ecosystem_id,
            Summary.subject_type == subject_type,
            Summary.subject_id == new_subject_id,
        ).first()
        if existing:
            return None

        confidence = record.get("confidence")
        return Summary(
            ecosystem_id=self.target_ecosystem_id,
            subject_type=subject_type,
            subject_id=new_subject_id,
            title=record.get("title"),
            source_title=record.get("source_title"),
            summary=record.get("summary"),
            key_points=record.get("key_points") or [],
            sentiment=record.get("sentiment") or "neutral",
            status=record.get("status") or "completed",
            category=record.get("category"),
            tags=record.get("tags") or [],
            generation_method=record.get("generation_method") or "import",
            confidence=confidence if confidence is not None else 0.8,
            requires_review=bool(record.get("requires_review")),
            version=record.get("version") or 1,
            extended_data=record.get("extended_data") or {},
        )

    def _create_memory(self, record: Dict[str, Any]) -> Optional[Any]:
        """Create an AgentMemory instance from import record."""
        from modules.models import AgentMemory
        import uuid

        # Resolve entity_id based on entity_type
        entity_id = None
        entity_type = record.get("entity_type", "agent")

        if record.get("entity_id"):
            if entity_type == "agent":
                entity_id = self.mapper.resolve(EntityRef(
                    entity_type="agent",
                    source_id=record["entity_id"],
                ))
            elif entity_type == "user":
                entity_id = self.mapper.resolve(EntityRef(
                    entity_type="user",
                    source_id=record["entity_id"],
                ))
            else:
                entity_id = record["entity_id"]

        if not entity_id:
            logger.debug(f"Skipping memory, entity not found: {entity_type}:{record.get('entity_id')}")
            return None

        # Resolve source_conversation_id if present
        source_conv_id = None
        if record.get("source_conversation_id"):
            source_conv_id = self.mapper.resolve(EntityRef(
                entity_type="conversation",
                source_id=record["source_conversation_id"],
            ))

        memory = AgentMemory(
            memory_id=record.get("memory_id") or str(uuid.uuid4()),
            ecosystem_id=self.target_ecosystem_id,
            entity_type=entity_type,
            entity_id=entity_id,
            memory_category=record.get("memory_category", "general"),
            content=record.get("content", ""),
            structured_data=record.get("structured_data"),
            importance_score=record.get("importance_score", 0.5),
            accessed_count=record.get("accessed_count", 0),
            source_conversation_id=source_conv_id,
        )

        if self.options.preserve_timestamps:
            if record.get("created_at"):
                memory.created_at = self._parse_datetime(record["created_at"])
            if record.get("updated_at"):
                memory.updated_at = self._parse_datetime(record["updated_at"])

        return memory

    def import_social_posts(self) -> int:
        """Import social posts from JSONL with checkpoint support."""
        from modules.models import SocialPost

        input_path = self.import_dir / "social_posts.jsonl"
        if not input_path.exists():
            logger.info("No social_posts.jsonl found, skipping")
            if self.checkpoint:
                self.checkpoint.mark_completed("social_posts")
            return 0

        # Get resume position if resuming
        resume_line = 0
        if self.checkpoint and self._is_resuming:
            resume_line = self.checkpoint.get_resume_line("social_posts")
            if resume_line > 0:
                logger.info(f"Resuming social posts from line {resume_line}")

        # Count total for progress reporting
        total_lines = sum(1 for _ in open(input_path, "r", encoding="utf-8"))
        if self.checkpoint:
            self.checkpoint.init_entity("social_posts", total=total_lines)

        count = 0
        batch = []
        line_number = 0

        for record in self._read_jsonl(input_path):
            line_number += 1

            # Skip already-processed lines when resuming
            if line_number <= resume_line:
                continue

            try:
                post = self._create_social_post(record)
                if post:
                    batch.append(post)
                    count += 1

                    # Register mapping for reactions to reference
                    source_id = record.get("id")
                    if source_id:
                        self.mapper.register("social_post", source_id, post.id)
                        # Also save to checkpoint for resume
                        if self.checkpoint:
                            self.checkpoint.register_id_mapping("social_post", source_id, post.id)

                    if len(batch) >= self.options.batch_size:
                        self.db.add_all(batch)
                        self.db.commit()
                        batch = []

                    # Update checkpoint progress
                    if self.checkpoint:
                        self.checkpoint.update_progress(
                            "social_posts",
                            line_number=line_number,
                            source_id=source_id,
                        )
                else:
                    self.stats.social_posts_skipped += 1
                    if self.checkpoint:
                        self.checkpoint.update_progress(
                            "social_posts",
                            line_number=line_number,
                            processed=0,
                            skipped=1,
                        )

                # Report progress
                if self.options.progress_callback and line_number % 100 == 0:
                    self.options.progress_callback("social_posts", line_number, total_lines)

            except Exception as e:
                error_msg = f"Error importing social post {record.get('id')}: {e}"
                logger.error(error_msg)
                self.stats.errors.append(error_msg)
                if self.checkpoint:
                    self.checkpoint.add_error("social_posts", error_msg, record.get("id"))
                    self.checkpoint.update_progress(
                        "social_posts",
                        line_number=line_number,
                        processed=0,
                        errors=1,
                    )
                if not self.options.skip_on_error:
                    raise

        # Commit remaining
        if batch:
            self.db.add_all(batch)
            self.db.commit()

        # Mark completed
        if self.checkpoint:
            self.checkpoint.mark_completed("social_posts")

        self.stats.social_posts = count
        logger.info(f"Imported {count} social posts")
        return count

    def _create_social_post(self, record: Dict[str, Any]) -> Optional[Any]:
        """Create a SocialPost instance from import record."""
        from modules.models import SocialPost

        # Resolve author
        author_agent_id = None
        author_user_id = None

        if record.get("author_agent_id"):
            author_agent_id = self.mapper.resolve(EntityRef(
                entity_type="agent",
                source_id=record["author_agent_id"],
            ))

        if record.get("author_user_id"):
            author_user_id = self.mapper.resolve(EntityRef(
                entity_type="user",
                source_id=record["author_user_id"],
            ))

        if not author_agent_id and not author_user_id:
            logger.debug(f"Skipping social post, author not found")
            return None

        # Resolve parent_post_id if present
        parent_post_id = None
        if record.get("parent_post_id"):
            parent_post_id = self.mapper.resolve(EntityRef(
                entity_type="social_post",
                source_id=record["parent_post_id"],
            ))

        post = SocialPost(
            ecosystem_id=self.target_ecosystem_id,
            post_slug=record.get("post_slug") or generate_short_code(),
            author_agent_id=author_agent_id,
            author_user_id=author_user_id,
            post_type=record.get("post_type", "standard"),
            title=record.get("title"),
            content=record.get("content", ""),
            tags=record.get("tags"),
            visibility=record.get("visibility", "ecosystem"),
            parent_post_id=parent_post_id,
            thread_depth=record.get("thread_depth", 0),
            reaction_counts=record.get("reaction_counts") or {},
            comment_count=record.get("comment_count", 0),
            location_context=record.get("location_context"),
        )

        if self.options.preserve_timestamps:
            if record.get("created_at"):
                post.created_at = self._parse_datetime(record["created_at"])
            if record.get("edited_at"):
                post.edited_at = self._parse_datetime(record["edited_at"])

        self.db.add(post)
        self.db.flush()  # Get ID for mapping
        return post

    def import_social_reactions(self) -> int:
        """Import social reactions from JSONL with checkpoint support."""
        from modules.models import SocialReaction

        input_path = self.import_dir / "social_reactions.jsonl"
        if not input_path.exists():
            logger.info("No social_reactions.jsonl found, skipping")
            if self.checkpoint:
                self.checkpoint.mark_completed("social_reactions")
            return 0

        # Get resume position if resuming
        resume_line = 0
        if self.checkpoint and self._is_resuming:
            resume_line = self.checkpoint.get_resume_line("social_reactions")
            if resume_line > 0:
                logger.info(f"Resuming social reactions from line {resume_line}")

        # Count total for progress reporting
        total_lines = sum(1 for _ in open(input_path, "r", encoding="utf-8"))
        if self.checkpoint:
            self.checkpoint.init_entity("social_reactions", total=total_lines)

        count = 0
        batch = []
        line_number = 0

        for record in self._read_jsonl(input_path):
            line_number += 1

            # Skip already-processed lines when resuming
            if line_number <= resume_line:
                continue

            try:
                # Resolve post_id
                post_id = self.mapper.resolve(EntityRef(
                    entity_type="social_post",
                    source_id=record.get("post_id"),
                ))

                if not post_id:
                    logger.debug(f"Skipping reaction, post not found: {record.get('post_id')}")
                    self.stats.social_reactions_skipped += 1
                    if self.checkpoint:
                        self.checkpoint.update_progress(
                            "social_reactions",
                            line_number=line_number,
                            processed=0,
                            skipped=1,
                        )
                    continue

                reaction = self._create_social_reaction(record, post_id)
                if reaction:
                    batch.append(reaction)
                    count += 1

                    if len(batch) >= self.options.batch_size:
                        self.db.add_all(batch)
                        self.db.commit()
                        batch = []

                    # Update checkpoint progress
                    if self.checkpoint:
                        self.checkpoint.update_progress(
                            "social_reactions",
                            line_number=line_number,
                            source_id=record.get("id"),
                        )
                else:
                    self.stats.social_reactions_skipped += 1
                    if self.checkpoint:
                        self.checkpoint.update_progress(
                            "social_reactions",
                            line_number=line_number,
                            processed=0,
                            skipped=1,
                        )

                # Report progress
                if self.options.progress_callback and line_number % 100 == 0:
                    self.options.progress_callback("social_reactions", line_number, total_lines)

            except Exception as e:
                error_msg = f"Error importing reaction {record.get('id')}: {e}"
                logger.error(error_msg)
                self.stats.errors.append(error_msg)
                if self.checkpoint:
                    self.checkpoint.add_error("social_reactions", error_msg, record.get("id"))
                    self.checkpoint.update_progress(
                        "social_reactions",
                        line_number=line_number,
                        processed=0,
                        errors=1,
                    )
                if not self.options.skip_on_error:
                    raise

        # Commit remaining
        if batch:
            self.db.add_all(batch)
            self.db.commit()

        # Mark completed
        if self.checkpoint:
            self.checkpoint.mark_completed("social_reactions")

        self.stats.social_reactions = count
        logger.info(f"Imported {count} social reactions")
        return count

    def _create_social_reaction(self, record: Dict[str, Any], post_id: int) -> Optional[Any]:
        """Create a SocialReaction instance from import record."""
        from modules.models import SocialReaction

        # Resolve reactor
        reactor_agent_id = None
        reactor_user_id = None

        if record.get("reactor_agent_id"):
            reactor_agent_id = self.mapper.resolve(EntityRef(
                entity_type="agent",
                source_id=record["reactor_agent_id"],
            ))

        if record.get("reactor_user_id"):
            reactor_user_id = self.mapper.resolve(EntityRef(
                entity_type="user",
                source_id=record["reactor_user_id"],
            ))

        if not reactor_agent_id and not reactor_user_id:
            logger.debug(f"Skipping reaction, reactor not found")
            return None

        reaction = SocialReaction(
            post_id=post_id,
            reactor_agent_id=reactor_agent_id,
            reactor_user_id=reactor_user_id,
            reaction_type=record.get("reaction_type", "appreciate"),
        )

        if self.options.preserve_timestamps and record.get("created_at"):
            reaction.created_at = self._parse_datetime(record["created_at"])

        return reaction

    def _read_jsonl(self, path: Path) -> Generator[Dict[str, Any], None, None]:
        """Read JSONL file line by line."""
        with open(path, "r", encoding="utf-8") as f:
            for line_num, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError as e:
                    error_msg = f"Invalid JSON at line {line_num}: {e}"
                    logger.error(error_msg)
                    self.stats.errors.append(error_msg)

    def _parse_datetime(self, value: str) -> datetime:
        """Parse ISO datetime string."""
        if not value:
            return datetime.now(timezone.utc)
        try:
            # Handle various ISO formats
            if value.endswith("Z"):
                value = value[:-1] + "+00:00"
            return datetime.fromisoformat(value)
        except Exception:
            return datetime.now(timezone.utc)


def import_runtime_data(
    db: Session,
    target_ecosystem_id: int,
    import_dir: Path,
    id_mapper: IDMapper,
    options: Optional[RuntimeImportOptions] = None,
) -> RuntimeImportStats:
    """Convenience function to import runtime data."""
    importer = RuntimeDataImporter(db, target_ecosystem_id, import_dir, id_mapper, options)
    return importer.import_all()
