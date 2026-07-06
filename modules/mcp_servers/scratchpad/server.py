"""
Scratchpad MCP Server

Shared structured working state for multi-agent conversations. Lets every
participating agent read and write the same conversation-local slots
(outline, open_questions, citations, decisions, draft_sections, ...) with
optimistic concurrency and provenance tracking.

Use cases:
- Research subagent appends findings to ``research_findings`` slot for
  the synthesizer to read.
- Outliner writes the agreed structure to ``outline`` once; section drafters
  read it without polluting chat context.
- Each agent appends rationale to ``decisions`` so a post-hoc plan
  reconstruction can walk the trail.

Notes on safety:
- ``ecosystem_id`` is always derived server-side from the conversation row,
  never trusted from the caller.
- ``conversation_id`` must be supplied; a missing one returns an error
  rather than silently writing to a "global" scratchpad.
- Writes go through :class:`ConversationScratchpadService`, which runs
  under the admin DB session so RLS on ``conversation_scratchpads``
  doesn't block legitimate cross-agent collaboration.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import (
    BaseMCPServer,
    DurationEstimate,
    mcp_tool,
)
from modules.services.conversation_scratchpad_service import (
    ConversationScratchpadService,
    ScratchpadError,
    SlotKindMismatch,
    StaleVersion,
    UnknownSlotKind,
    STANDARD_SLOTS,
    SLOT_KIND_LIST,
    SLOT_KIND_STRUCTURED,
    SLOT_KIND_TEXT,
    VALID_SLOT_KINDS,
)

logger = logging.getLogger(__name__)


SLOT_SCHEMA = {
    "type": "object",
    "properties": {
        "slot_key": {"type": "string"},
        "slot_kind": {"type": "string", "enum": list(VALID_SLOT_KINDS)},
        "value": {},
        "version": {"type": "integer"},
        "updated_by_agent_id": {"type": ["integer", "null"]},
        "updated_by_user_id": {"type": ["integer", "null"]},
        "created_at": {"type": ["string", "null"]},
        "updated_at": {"type": ["string", "null"]},
    },
}

READ_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "not_found", "error"]},
        "slot": SLOT_SCHEMA,
        "message": {"type": "string"},
    },
}

LIST_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "error"]},
        "conversation_id": {"type": "integer"},
        "slots": {"type": "array", "items": SLOT_SCHEMA},
        "standard_slot_vocabulary": {"type": "object"},
        "count": {"type": "integer"},
    },
}

WRITE_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["success", "error", "stale_version", "kind_mismatch"]},
        "slot": SLOT_SCHEMA,
        "message": {"type": "string"},
    },
}


class ScratchpadServer(BaseMCPServer):
    """MCP tools for the multi-agent shared scratchpad."""

    SERVER_NAME = "scratchpad-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = (
        "Shared structured working state for multi-agent conversations — "
        "outlines, open questions, citations, decisions, draft sections."
    )

    def _service(self) -> ConversationScratchpadService:
        # Admin session: ConversationScratchpad will have RLS enabled in the
        # follow-up migration, and writes from one agent need to be visible
        # to other agents in the same conversation regardless of which
        # ecosystem-app role they happen to be running under.
        db = self._get_admin_db_session()
        return ConversationScratchpadService(db=db)

    @mcp_tool(
        name="read_scratchpad_slot",
        title="Read Scratchpad Slot",
        description=(
            "Read one structured slot from the shared multi-agent scratchpad "
            "(outline, open_questions, citations, decisions, draft_sections, etc.)."
        ),
        output_schema=READ_RESPONSE_SCHEMA,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _read_scratchpad_slot(
        self,
        slot_key: str,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not conversation_id:
            return {"status": "error", "message": "conversation_id is required"}
        if not slot_key:
            return {"status": "error", "message": "slot_key is required"}

        svc = self._service()
        try:
            snap = svc.read_slot(conversation_id=conversation_id, slot_key=slot_key)
            if snap is None:
                return {
                    "status": "not_found",
                    "message": f"slot {slot_key!r} not set in conversation {conversation_id}",
                }
            return {"status": "success", "slot": snap.to_dict()}
        except ScratchpadError as e:
            return {"status": "error", "message": str(e)}
        finally:
            svc.db.close()

    @mcp_tool(
        name="list_scratchpad_slots",
        title="List Scratchpad Slots",
        description=(
            "List every slot currently set on the conversation scratchpad, "
            "with their values and metadata. Also returns the standard slot "
            "vocabulary so agents know which keys other participants will "
            "look at."
        ),
        output_schema=LIST_RESPONSE_SCHEMA,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_scratchpad_slots(
        self,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not conversation_id:
            return {"status": "error", "message": "conversation_id is required"}

        svc = self._service()
        try:
            snaps = svc.list_slots(conversation_id=conversation_id)
            return {
                "status": "success",
                "conversation_id": conversation_id,
                "slots": [s.to_dict() for s in snaps],
                "standard_slot_vocabulary": dict(STANDARD_SLOTS),
                "count": len(snaps),
            }
        except ScratchpadError as e:
            return {"status": "error", "message": str(e)}
        finally:
            svc.db.close()

    @mcp_tool(
        name="write_scratchpad_slot",
        title="Write Scratchpad Slot",
        description=(
            "Replace the value of a scratchpad slot (or create it). "
            "slot_kind must be one of 'structured' (dict), 'list' (array), "
            "'text' (string). Pass expected_version to detect lost updates "
            "in read-modify-write cycles."
        ),
        output_schema=WRITE_RESPONSE_SCHEMA,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _write_scratchpad_slot(
        self,
        slot_key: str,
        slot_kind: str,
        value: Any,
        conversation_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        user_id: Optional[int] = None,
        expected_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not conversation_id:
            return {"status": "error", "message": "conversation_id is required"}
        if not slot_key:
            return {"status": "error", "message": "slot_key is required"}

        svc = self._service()
        try:
            snap = svc.write_slot(
                conversation_id=conversation_id,
                slot_key=slot_key,
                slot_kind=slot_kind,
                value=value,
                updated_by_agent_id=agent_id,
                updated_by_user_id=user_id,
                expected_version=expected_version,
            )
            return {"status": "success", "slot": snap.to_dict()}
        except StaleVersion as e:
            return {"status": "stale_version", "message": str(e)}
        except SlotKindMismatch as e:
            return {"status": "kind_mismatch", "message": str(e)}
        except UnknownSlotKind as e:
            return {"status": "error", "message": str(e)}
        except ScratchpadError as e:
            return {"status": "error", "message": str(e)}
        finally:
            svc.db.close()

    @mcp_tool(
        name="append_scratchpad_slot",
        title="Append to Scratchpad Slot",
        description=(
            "Atomic append to a scratchpad slot. "
            "List slots: append `item`. Text slots: concatenate string `item` "
            "with separator. Structured slots: shallow-merge dict `item`. "
            "Creates the slot with a sensible default kind if it doesn't yet "
            "exist (uses the standard vocabulary, otherwise 'list')."
        ),
        output_schema=WRITE_RESPONSE_SCHEMA,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _append_scratchpad_slot(
        self,
        slot_key: str,
        item: Any,
        conversation_id: Optional[int] = None,
        slot_kind: Optional[str] = None,
        agent_id: Optional[int] = None,
        user_id: Optional[int] = None,
        text_separator: str = "\n\n",
    ) -> Dict[str, Any]:
        if not conversation_id:
            return {"status": "error", "message": "conversation_id is required"}
        if not slot_key:
            return {"status": "error", "message": "slot_key is required"}

        svc = self._service()
        try:
            snap = svc.append_to_slot(
                conversation_id=conversation_id,
                slot_key=slot_key,
                item=item,
                slot_kind=slot_kind,
                updated_by_agent_id=agent_id,
                updated_by_user_id=user_id,
                text_separator=text_separator,
            )
            return {"status": "success", "slot": snap.to_dict()}
        except SlotKindMismatch as e:
            return {"status": "kind_mismatch", "message": str(e)}
        except UnknownSlotKind as e:
            return {"status": "error", "message": str(e)}
        except ScratchpadError as e:
            return {"status": "error", "message": str(e)}
        finally:
            svc.db.close()

    @mcp_tool(
        name="clear_scratchpad_slot",
        title="Clear Scratchpad Slot",
        description="Remove a single slot from the scratchpad.",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "not_found", "error"]},
                "removed": {"type": "boolean"},
                "message": {"type": "string"},
            },
        },
        estimated_duration=DurationEstimate.FAST,
    )
    async def _clear_scratchpad_slot(
        self,
        slot_key: str,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not conversation_id:
            return {"status": "error", "message": "conversation_id is required"}
        if not slot_key:
            return {"status": "error", "message": "slot_key is required"}

        svc = self._service()
        try:
            removed = svc.delete_slot(
                conversation_id=conversation_id,
                slot_key=slot_key,
            )
            return {
                "status": "success" if removed else "not_found",
                "removed": removed,
                "message": (
                    f"slot {slot_key!r} cleared" if removed
                    else f"slot {slot_key!r} did not exist"
                ),
            }
        except ScratchpadError as e:
            return {"status": "error", "message": str(e)}
        finally:
            svc.db.close()
