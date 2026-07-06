"""
GDPR Article 17 (Right to Erasure) — User-scoped purge orchestrator.

Walks every PII surface that holds user content and applies the right
disposal for each:

  Files (FileRecord)            -> hard-purge (storage object + row)
  Content rows                  -> hard-purge (incl. RAG cascade) for chat
                                   uploads; for library content we
                                   anonymize created_by_user_id (NULL) but
                                   keep the artifact (it may belong to the
                                   ecosystem now and have downstream refs).
  Conversations + messages      -> hard-purge for conversations created by
                                   the user. Conversations they merely
                                   participated in are not deleted (other
                                   users have rights too) — their messages
                                   are anonymized via FK SET NULL.
  agent_memories                -> delegated to memory_purge_service which
                                   already handles entity_type='user' for
                                   both creator and about_entity.
  User row                      -> redacts PII columns (email, names,
                                   avatar, bio, location, social, oauth
                                   linkage), flips is_active=False, sets
                                   gdpr_purged_at + reason. Row stays so
                                   FK references to it remain valid.

Returns counts only — never returns PII content itself, since the audit
trail must not become a second leak.

Refuses (raises) if any FileRecord under the user is on legal hold.

Idempotent: re-running on a user that already has gdpr_purged_at returns
a summary with all-zero counts and the original purged_at timestamp.

Exposed via:
  - HTTP: POST /api/admin/users/{user_id}/gdpr-purge (superuser only)
  - CLI: future `lf gdpr purge --user-id N` (separate work)

NEVER expose to MCP — agents must not be able to erase user data.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import (
    Conversation,
    Content,
    FileRecord,
    Message,
    User,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class GDPRPurgeResult:
    success: bool
    user_id: int
    reason: str
    files_purged: int = 0
    files_skipped_legal_hold: int = 0
    content_purged: int = 0
    content_anonymized: int = 0
    conversations_purged: int = 0
    messages_anonymized: int = 0
    memory_records_deleted: int = 0
    user_redacted: bool = False
    already_purged: bool = False
    purged_at: Optional[datetime] = None
    errors: List[str] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "user_id": self.user_id,
            "reason": self.reason,
            "files_purged": self.files_purged,
            "files_skipped_legal_hold": self.files_skipped_legal_hold,
            "content_purged": self.content_purged,
            "content_anonymized": self.content_anonymized,
            "conversations_purged": self.conversations_purged,
            "messages_anonymized": self.messages_anonymized,
            "memory_records_deleted": self.memory_records_deleted,
            "user_redacted": self.user_redacted,
            "already_purged": self.already_purged,
            "purged_at": self.purged_at.isoformat() if self.purged_at else None,
            "errors": list(self.errors),
        }


_REDACTED = "[gdpr-redacted]"


class GDPRService:
    """User-scoped right-to-erasure orchestrator.

    Use AdminSessionLocal (BYPASSRLS) — purges cross all ecosystems the
    user is a member of, so RLS would hide the rows we need to remove.
    """

    def __init__(self, db: Session, *, requestor_user_id: Optional[int] = None):
        self.db = db
        self.requestor_user_id = requestor_user_id

    def purge_user_data(
        self,
        user_id: int,
        *,
        reason: str = "gdpr_article_17",
        dry_run: bool = False,
    ) -> GDPRPurgeResult:
        result = GDPRPurgeResult(success=True, user_id=user_id, reason=reason)

        user = self.db.query(User).filter(User.id == user_id).first()
        if user is None:
            result.success = False
            result.errors.append(f"User {user_id} not found")
            return result

        if user.gdpr_purged_at is not None:
            result.already_purged = True
            result.purged_at = user.gdpr_purged_at
            return result

        # 1. Refuse if any of the user's files are under legal hold.
        held_count = (
            self.db.query(FileRecord)
            .filter(
                FileRecord.user_id == user_id,
                FileRecord.lf_legal_hold == True,  # noqa: E712
            )
            .count()
        )
        if held_count > 0:
            result.success = False
            result.files_skipped_legal_hold = held_count
            result.errors.append(
                f"Refused: {held_count} file(s) under legal hold "
                "(lf_legal_hold=true). Lift the hold before purging."
            )
            return result

        if dry_run:
            # Just count without mutating
            return self._dry_run_counts(user_id, result)

        # 2. Files — hard-purge each via FileStorageService routed to its
        # original provider (multi-provider safe).
        try:
            result.files_purged += self._purge_files(user_id)
        except Exception as exc:  # noqa: BLE001
            logger.exception("GDPR file purge failed for user %s", user_id)
            result.errors.append(f"file purge: {exc}")

        # 3. Content — hard-purge chat uploads, anonymize library content.
        try:
            purged, anonymized = self._purge_or_anonymize_content(user_id)
            result.content_purged += purged
            result.content_anonymized += anonymized
        except Exception as exc:  # noqa: BLE001
            logger.exception("GDPR content purge failed for user %s", user_id)
            result.errors.append(f"content purge: {exc}")

        # 4. Conversations created by user — hard-purge entire thread.
        try:
            result.conversations_purged += self._purge_conversations(user_id)
        except Exception as exc:  # noqa: BLE001
            logger.exception("GDPR conversation purge failed for user %s", user_id)
            result.errors.append(f"conversation purge: {exc}")

        # 5. Messages this user authored on conversations they did NOT
        #    create — anonymize sender_user_id / created_by_user_id; can't
        #    delete because other participants have rights to the thread.
        try:
            result.messages_anonymized += self._anonymize_authored_messages(user_id)
        except Exception as exc:  # noqa: BLE001
            logger.exception("GDPR message anonymize failed for user %s", user_id)
            result.errors.append(f"message anonymize: {exc}")

        # 6. agent_memories — delegate to existing purge service.
        try:
            result.memory_records_deleted += self._purge_memories(user_id, reason)
        except Exception as exc:  # noqa: BLE001
            logger.exception("GDPR memory purge failed for user %s", user_id)
            result.errors.append(f"memory purge: {exc}")

        # 7. Redact the user row.
        try:
            self._redact_user_row(user, reason)
            result.user_redacted = True
            result.purged_at = user.gdpr_purged_at
        except Exception as exc:  # noqa: BLE001
            logger.exception("GDPR user redaction failed for user %s", user_id)
            result.errors.append(f"user redaction: {exc}")
            result.success = False

        self.db.commit()
        result.success = result.success and not result.errors
        return result

    # ---- helpers ----------------------------------------------------------

    def _dry_run_counts(self, user_id: int, result: GDPRPurgeResult) -> GDPRPurgeResult:
        result.files_purged = (
            self.db.query(FileRecord)
            .filter(
                FileRecord.user_id == user_id,
                FileRecord.lf_legal_hold == False,  # noqa: E712
            )
            .count()
        )
        result.content_purged = (
            self.db.query(Content)
            .filter(
                Content.created_by_user_id == user_id,
                Content.conversation_id.isnot(None),
            )
            .count()
        )
        result.content_anonymized = (
            self.db.query(Content)
            .filter(
                Content.created_by_user_id == user_id,
                Content.conversation_id.is_(None),
            )
            .count()
        )
        result.conversations_purged = (
            self.db.query(Conversation)
            .filter(Conversation.created_by_user_id == user_id)
            .count()
        )
        return result

    def _purge_files(self, user_id: int) -> int:
        from modules.api.file_storage import _hard_purge_file_async

        purged = 0
        # Use ecosystem_id from each file when calling the async helper.
        candidates = self.db.query(FileRecord).filter(
            FileRecord.user_id == user_id,
            FileRecord.lf_legal_hold == False,  # noqa: E712
            FileRecord.purged_at.is_(None),
        ).all()
        for fr in candidates:
            try:
                asyncio.run(_hard_purge_file_async(self.db, fr, fr.ecosystem_id))
                purged += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("GDPR: file %s hard-purge failed: %s", fr.id, exc)
                self.db.rollback()
        return purged

    def _purge_or_anonymize_content(self, user_id: int) -> tuple[int, int]:
        """Hard-purge chat uploads (lf_kind=chat_attachment / conv-bound),
        anonymize library content (created_by_user_id -> NULL).
        """
        from modules.api.content import _hard_purge_content_async

        purged = 0
        anonymized = 0
        # Chat uploads: those with conversation_id set
        chat_rows = self.db.query(Content).filter(
            Content.created_by_user_id == user_id,
            Content.conversation_id.isnot(None),
            Content.purged_at.is_(None),
        ).all()
        for c in chat_rows:
            try:
                asyncio.run(_hard_purge_content_async(self.db, c, c.ecosystem_id))
                purged += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("GDPR: content %s hard-purge failed: %s", c.id, exc)
                self.db.rollback()

        # Library content: anonymize the FK only
        library_rows = self.db.query(Content).filter(
            Content.created_by_user_id == user_id,
            Content.conversation_id.is_(None),
        ).all()
        for c in library_rows:
            c.created_by_user_id = None
            anonymized += 1
        self.db.flush()
        return purged, anonymized

    def _purge_conversations(self, user_id: int) -> int:
        from modules.api.conversations import _hard_purge_conversation_async

        purged = 0
        rows = self.db.query(Conversation).filter(
            Conversation.created_by_user_id == user_id
        ).all()
        for conv in rows:
            try:
                asyncio.run(_hard_purge_conversation_async(
                    self.db, conv, conv.ecosystem_id, purge_attachments=True,
                ))
                purged += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "GDPR: conversation %s hard-purge failed: %s", conv.id, exc,
                )
                self.db.rollback()
        return purged

    def _anonymize_authored_messages(self, user_id: int) -> int:
        """Set Message.sender_user_id / Message.created_by_user_id to NULL
        on messages this user authored on conversations they did NOT create.

        We can only anonymize columns that actually exist on the model;
        Message has different field shapes across history, so probe.
        """
        msg_columns = {c.name for c in Message.__table__.columns}
        candidates = ["sender_user_id", "created_by_user_id", "user_id"]
        cols_to_clear = [c for c in candidates if c in msg_columns]
        if not cols_to_clear:
            return 0

        # Build OR-of-equals filter across whichever user-id columns exist
        from sqlalchemy import or_
        filters = [getattr(Message, c) == user_id for c in cols_to_clear]
        q = self.db.query(Message).filter(or_(*filters))
        rows = q.all()
        for m in rows:
            for c in cols_to_clear:
                if getattr(m, c, None) == user_id:
                    setattr(m, c, None)
        self.db.flush()
        return len(rows)

    def _purge_memories(self, user_id: int, reason: str) -> int:
        try:
            from modules.services.memory_purge_service import purge_entity
        except Exception as exc:  # noqa: BLE001
            logger.warning("GDPR: memory_purge_service unavailable: %s", exc)
            return 0

        # entity_id=user_id; ecosystem_id=None purges across every tenant
        # the user touched (memory_purge_service walks all ecosystems when
        # ecosystem_id is None).
        try:
            purge_result = purge_entity(
                self.db,
                ecosystem_id=None,
                entity_type="user",
                entity_id=user_id,
                reason=reason,
                requestor_user_id=self.requestor_user_id,
                request_source="gdpr_service",
            )
            return int(getattr(purge_result, "memories_deleted", 0) or 0)
        except Exception as exc:  # noqa: BLE001
            logger.exception("GDPR: memory purge_entity failed for user %s", user_id)
            return 0

    def _redact_user_row(self, user: User, reason: str) -> None:
        """Wipe PII columns; leave row intact for FK referential integrity."""
        now = datetime.now(timezone.utc)

        # Preserve uniqueness while destroying recoverability of the email/username
        user.email = f"redacted-{user.id}@gdpr.invalid"
        user.username = f"redacted-{user.id}"

        for attr in (
            "first_name", "last_name", "avatar_url", "bio", "timezone",
            "language_preference", "ui_theme", "notification_preferences",
            "privacy_settings", "api_key", "location", "website_url",
            "social_links", "oauth_provider", "oauth_provider_id",
            "oauth_provider_email", "mfa_secret", "mfa_backup_codes",
            "hashed_password",
        ):
            if hasattr(user, attr):
                setattr(user, attr, None)

        user.is_active = False
        user.gdpr_purged_at = now
        user.gdpr_purge_reason = (reason or "gdpr_article_17")[:200]
        user.gdpr_purge_requested_by_user_id = self.requestor_user_id
        self.db.flush()
        logger.info("GDPR: user %s redacted (reason=%s)", user.id, reason)
