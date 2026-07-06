"""
ConversationScratchpadService

Shared structured working state for multi-agent conversations.

Design principles
-----------------
- **Conversation-scoped** by definition. Slots are evicted with the conversation.
- **Multi-writer**, with optimistic concurrency via the ``version`` column.
- **Slot-shaped**, not free-form. Each slot has a declared kind so writes can be
  validated and merged predictably:
    * ``structured`` — JSON object; ``write`` replaces, ``merge`` shallow-merges keys.
    * ``list``       — JSON array;  ``append`` is atomic, ``write`` replaces.
    * ``text``       — ``{"text": str}``; ``append`` concatenates with separator.
- **Tenant-isolated** by ``ecosystem_id``; the service derives it from the
  conversation row, never trusts the caller.
- **Provenance-aware**: every write records ``updated_by_agent_id`` /
  ``updated_by_user_id`` so retrospection can reconstruct who wrote what.

This service is the only sanctioned entry point for scratchpad mutations —
the MCP server in ``mcp_servers/scratchpad/`` calls into it, as does the
parallel subagent fanout helper.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from modules.models import Conversation, ConversationScratchpad

logger = logging.getLogger(__name__)


# Canonical slot kinds. Custom slots may declare any of these; unknown kinds
# raise on first write so callers don't accumulate inconsistent shapes.
SLOT_KIND_STRUCTURED = "structured"
SLOT_KIND_LIST = "list"
SLOT_KIND_TEXT = "text"
VALID_SLOT_KINDS = (SLOT_KIND_STRUCTURED, SLOT_KIND_LIST, SLOT_KIND_TEXT)

# Convention: standard slot keys used by the multi-agent authoring workflow.
# Custom keys are allowed; these are documented so participating agents can
# coordinate on a shared vocabulary.
STANDARD_SLOTS: Dict[str, str] = {
    "outline": SLOT_KIND_STRUCTURED,
    "open_questions": SLOT_KIND_LIST,
    "citations": SLOT_KIND_LIST,
    "decisions": SLOT_KIND_LIST,
    "draft_sections": SLOT_KIND_STRUCTURED,
    "research_findings": SLOT_KIND_LIST,
}


class ScratchpadError(RuntimeError):
    """Base error for scratchpad operations."""


class SlotKindMismatch(ScratchpadError):
    """Raised when a write specifies a kind incompatible with an existing slot."""


class StaleVersion(ScratchpadError):
    """Raised when ``expected_version`` does not match the stored version."""


class UnknownSlotKind(ScratchpadError):
    """Raised when a slot kind outside ``VALID_SLOT_KINDS`` is requested."""


@dataclass(slots=True)
class SlotSnapshot:
    """Read-side view of a single slot."""
    slot_key: str
    slot_kind: str
    value: Any
    version: int
    updated_by_agent_id: Optional[int]
    updated_by_user_id: Optional[int]
    created_at: datetime
    updated_at: datetime

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slot_key": self.slot_key,
            "slot_kind": self.slot_kind,
            "value": self.value,
            "version": self.version,
            "updated_by_agent_id": self.updated_by_agent_id,
            "updated_by_user_id": self.updated_by_user_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ConversationScratchpadService:
    """Read/write API for the shared multi-agent scratchpad."""

    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _resolve_ecosystem(self, conversation_id: int) -> int:
        """Look up ecosystem_id for the conversation; raise if missing.

        We intentionally derive ecosystem_id from the conversation rather than
        trusting the caller — prevents an agent from writing into another
        tenant's scratchpad even if a malicious tool argument were passed.
        """
        conv = (
            self.db.query(Conversation)
            .filter(Conversation.id == conversation_id)
            .first()
        )
        if conv is None:
            raise ScratchpadError(f"conversation {conversation_id} not found")
        if conv.ecosystem_id is None:
            raise ScratchpadError(
                f"conversation {conversation_id} has no ecosystem_id; "
                f"system/global conversations cannot host a scratchpad"
            )
        return int(conv.ecosystem_id)

    @staticmethod
    def _validate_kind(kind: str) -> None:
        if kind not in VALID_SLOT_KINDS:
            raise UnknownSlotKind(
                f"slot_kind {kind!r} is not one of {VALID_SLOT_KINDS}"
            )

    @staticmethod
    def _empty_value_for_kind(kind: str) -> Any:
        if kind == SLOT_KIND_LIST:
            return []
        if kind == SLOT_KIND_TEXT:
            return {"text": ""}
        return {}

    @staticmethod
    def _coerce_value(kind: str, value: Any) -> Any:
        """Reject obviously wrong shapes early so we don't poison the slot."""
        if kind == SLOT_KIND_STRUCTURED:
            if not isinstance(value, dict):
                raise ScratchpadError(
                    f"structured slot expects dict; got {type(value).__name__}"
                )
            return value
        if kind == SLOT_KIND_LIST:
            if not isinstance(value, list):
                raise ScratchpadError(
                    f"list slot expects list; got {type(value).__name__}"
                )
            return value
        if kind == SLOT_KIND_TEXT:
            if isinstance(value, str):
                return {"text": value}
            if isinstance(value, dict) and "text" in value and isinstance(value["text"], str):
                return {"text": value["text"]}
            raise ScratchpadError(
                f"text slot expects str or {{'text': str}}; got {type(value).__name__}"
            )
        raise UnknownSlotKind(f"unknown kind {kind!r}")

    def _fetch_slot(
        self,
        conversation_id: int,
        slot_key: str,
        for_update: bool = False,
    ) -> Optional[ConversationScratchpad]:
        q = self.db.query(ConversationScratchpad).filter(
            ConversationScratchpad.conversation_id == conversation_id,
            ConversationScratchpad.slot_key == slot_key,
        )
        if for_update:
            q = q.with_for_update()
        return q.first()

    @staticmethod
    def _to_snapshot(row: ConversationScratchpad) -> SlotSnapshot:
        return SlotSnapshot(
            slot_key=row.slot_key,
            slot_kind=row.slot_kind,
            value=row.value,
            version=int(row.version or 1),
            updated_by_agent_id=row.updated_by_agent_id,
            updated_by_user_id=row.updated_by_user_id,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    # ------------------------------------------------------------------
    # Public read API
    # ------------------------------------------------------------------

    def read_slot(
        self,
        conversation_id: int,
        slot_key: str,
    ) -> Optional[SlotSnapshot]:
        """Return one slot, or None if it doesn't exist."""
        row = self._fetch_slot(conversation_id, slot_key)
        return self._to_snapshot(row) if row else None

    def list_slots(self, conversation_id: int) -> List[SlotSnapshot]:
        """Return all slots in the conversation, ordered by slot_key."""
        rows = (
            self.db.query(ConversationScratchpad)
            .filter(ConversationScratchpad.conversation_id == conversation_id)
            .order_by(ConversationScratchpad.slot_key)
            .all()
        )
        return [self._to_snapshot(r) for r in rows]

    # ------------------------------------------------------------------
    # Public write API
    # ------------------------------------------------------------------

    def write_slot(
        self,
        *,
        conversation_id: int,
        slot_key: str,
        slot_kind: str,
        value: Any,
        updated_by_agent_id: Optional[int] = None,
        updated_by_user_id: Optional[int] = None,
        expected_version: Optional[int] = None,
    ) -> SlotSnapshot:
        """Replace the value of a slot (or create it).

        Args:
            expected_version: If provided and the stored slot has a different
                version, raises StaleVersion. Use this for read-modify-write
                cycles where lost updates would corrupt collaboration.

        Raises:
            SlotKindMismatch: existing slot has a different kind.
            StaleVersion: ``expected_version`` did not match.
            ScratchpadError: conversation missing or value shape wrong.
        """
        self._validate_kind(slot_kind)
        coerced = self._coerce_value(slot_kind, value)
        ecosystem_id = self._resolve_ecosystem(conversation_id)

        row = self._fetch_slot(conversation_id, slot_key, for_update=True)
        if row is None:
            row = ConversationScratchpad(
                conversation_id=conversation_id,
                ecosystem_id=ecosystem_id,
                slot_key=slot_key,
                slot_kind=slot_kind,
                value=coerced,
                version=1,
                updated_by_agent_id=updated_by_agent_id,
                updated_by_user_id=updated_by_user_id,
            )
            self.db.add(row)
        else:
            if row.slot_kind != slot_kind:
                raise SlotKindMismatch(
                    f"slot {slot_key!r} already exists with kind "
                    f"{row.slot_kind!r}; cannot rewrite as {slot_kind!r}"
                )
            if expected_version is not None and int(row.version or 1) != int(expected_version):
                raise StaleVersion(
                    f"expected version {expected_version}, found {row.version}"
                )
            row.value = coerced
            row.version = int(row.version or 1) + 1
            row.updated_by_agent_id = updated_by_agent_id
            row.updated_by_user_id = updated_by_user_id
            row.updated_at = datetime.now(timezone.utc)

        try:
            self.db.commit()
        except SQLAlchemyError as e:
            self.db.rollback()
            raise ScratchpadError(f"failed to write slot {slot_key!r}: {e}") from e

        self.db.refresh(row)
        logger.info(
            "Scratchpad slot written",
            extra={
                "conversation_id": conversation_id,
                "slot_key": slot_key,
                "slot_kind": slot_kind,
                "version": row.version,
                "writer_agent_id": updated_by_agent_id,
                "category": "scratchpad",
            },
        )
        return self._to_snapshot(row)

    def append_to_slot(
        self,
        *,
        conversation_id: int,
        slot_key: str,
        item: Any,
        slot_kind: Optional[str] = None,
        updated_by_agent_id: Optional[int] = None,
        updated_by_user_id: Optional[int] = None,
        text_separator: str = "\n\n",
    ) -> SlotSnapshot:
        """Atomic append for list / text slots; shallow-merge for structured.

        - list:       append `item`
        - text:       concatenate `item` (str) with `text_separator`
        - structured: shallow-merge `item` (dict) into existing value

        If the slot doesn't yet exist, it's created with `slot_kind` (which
        defaults to STANDARD_SLOTS[slot_key] when known, else 'list').
        """
        ecosystem_id = self._resolve_ecosystem(conversation_id)
        row = self._fetch_slot(conversation_id, slot_key, for_update=True)

        if row is None:
            kind = slot_kind or STANDARD_SLOTS.get(slot_key, SLOT_KIND_LIST)
            self._validate_kind(kind)
            initial = self._empty_value_for_kind(kind)
            row = ConversationScratchpad(
                conversation_id=conversation_id,
                ecosystem_id=ecosystem_id,
                slot_key=slot_key,
                slot_kind=kind,
                value=initial,
                version=1,
                updated_by_agent_id=updated_by_agent_id,
                updated_by_user_id=updated_by_user_id,
            )
            self.db.add(row)
            self.db.flush()  # populate row.id so subsequent merge sees it

        if slot_kind is not None and slot_kind != row.slot_kind:
            raise SlotKindMismatch(
                f"slot {slot_key!r} has kind {row.slot_kind!r}; "
                f"caller passed {slot_kind!r}"
            )

        kind = row.slot_kind
        current = row.value
        if kind == SLOT_KIND_LIST:
            if not isinstance(current, list):
                current = []
            new_value = list(current) + [item]
        elif kind == SLOT_KIND_TEXT:
            existing_text = ""
            if isinstance(current, dict) and isinstance(current.get("text"), str):
                existing_text = current["text"]
            if not isinstance(item, str):
                raise ScratchpadError(
                    f"text slot append expects str; got {type(item).__name__}"
                )
            sep = text_separator if existing_text else ""
            new_value = {"text": existing_text + sep + item}
        elif kind == SLOT_KIND_STRUCTURED:
            if not isinstance(item, dict):
                raise ScratchpadError(
                    f"structured slot append expects dict; got {type(item).__name__}"
                )
            base = dict(current) if isinstance(current, dict) else {}
            base.update(item)
            new_value = base
        else:  # pragma: no cover — _validate_kind would have caught
            raise UnknownSlotKind(f"unknown kind {kind!r}")

        row.value = new_value
        row.version = int(row.version or 1) + 1
        row.updated_by_agent_id = updated_by_agent_id
        row.updated_by_user_id = updated_by_user_id
        row.updated_at = datetime.now(timezone.utc)

        try:
            self.db.commit()
        except SQLAlchemyError as e:
            self.db.rollback()
            raise ScratchpadError(f"failed to append to slot {slot_key!r}: {e}") from e

        self.db.refresh(row)
        logger.info(
            "Scratchpad slot appended",
            extra={
                "conversation_id": conversation_id,
                "slot_key": slot_key,
                "slot_kind": kind,
                "version": row.version,
                "writer_agent_id": updated_by_agent_id,
                "category": "scratchpad",
            },
        )
        return self._to_snapshot(row)

    def delete_slot(self, conversation_id: int, slot_key: str) -> bool:
        """Remove a slot. Returns True if a row was deleted."""
        row = self._fetch_slot(conversation_id, slot_key, for_update=True)
        if row is None:
            return False
        self.db.delete(row)
        try:
            self.db.commit()
        except SQLAlchemyError as e:
            self.db.rollback()
            raise ScratchpadError(f"failed to delete slot {slot_key!r}: {e}") from e
        return True

    def clear_conversation(self, conversation_id: int) -> int:
        """Delete every slot for the conversation. Returns count removed."""
        deleted = (
            self.db.query(ConversationScratchpad)
            .filter(ConversationScratchpad.conversation_id == conversation_id)
            .delete(synchronize_session=False)
        )
        try:
            self.db.commit()
        except SQLAlchemyError as e:
            self.db.rollback()
            raise ScratchpadError(
                f"failed to clear scratchpad for conversation {conversation_id}: {e}"
            ) from e
        return int(deleted or 0)
