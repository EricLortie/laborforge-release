"""
CommandIntentService — validate client-supplied slash commands against the
conversation's catalog before they reach the agent turn.

Phase 3 scope: validation only. The validated list is written back into
``message_metadata["validated_commands"]`` so the message persists with the
canonical, server-trusted shape, and so downstream consumers (Phase 4
handlers, the graph executor's prompt assembly) can read it without
re-validating.

Phase 4 will add ``handle_controls`` / ``handle_memory`` here.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from modules.schemas.chat_commands import CommandCatalogItem, MessageCommandRef

logger = logging.getLogger(__name__)


@dataclass
class CommandValidationResult:
    """Outcome of validating one batch of client-supplied commands."""

    validated: List[Dict[str, Any]]
    rejected: List[Dict[str, Any]]


class CommandIntentService:
    """Stateless validation helper.

    The catalog comes from CommandCatalogService.build(); we treat it as the
    authoritative whitelist for this (ecosystem, agent) pair. Anything the
    client sends that isn't in the catalog is dropped with a structured
    rejection record (kept in logs and in the metadata for audit).
    """

    @staticmethod
    def resolve(
        raw_refs: Optional[List[Dict[str, Any]]],
        catalog: List[CommandCatalogItem],
    ) -> CommandValidationResult:
        if not raw_refs:
            return CommandValidationResult(validated=[], rejected=[])

        index: Dict[tuple, CommandCatalogItem] = {
            (item.kind, item.ref): item for item in catalog
        }

        validated: List[Dict[str, Any]] = []
        rejected: List[Dict[str, Any]] = []

        for raw in raw_refs:
            try:
                # Use the pydantic schema so we get the same shape contract as
                # the catalog endpoint. Bad shapes fall into the rejected bucket.
                ref = MessageCommandRef.model_validate(raw)
            except Exception as exc:  # pydantic ValidationError, etc.
                rejected.append({"raw": raw, "reason": f"schema: {exc}"})
                continue

            key = (ref.kind, ref.ref)
            catalog_item = index.get(key)
            if catalog_item is None:
                rejected.append(
                    {"raw": raw, "reason": f"not in catalog: {ref.kind}:{ref.ref}"}
                )
                continue

            validated.append(
                {
                    "kind": ref.kind,
                    "ref": ref.ref,
                    "id": catalog_item.id,
                    "params": ref.params or {},
                    "label": catalog_item.name,
                    "source": catalog_item.source,
                }
            )

        return CommandValidationResult(validated=validated, rejected=rejected)


def attach_validated_commands(
    message_metadata: Optional[Dict[str, Any]],
    db,
    ecosystem_id: int,
    agent_id: Optional[int],
) -> Optional[Dict[str, Any]]:
    """
    Convenience helper for the conversation message handlers.

    Reads ``message_metadata["commands"]``, validates against the catalog for
    the (ecosystem, agent) pair, and writes the validated list back as
    ``message_metadata["validated_commands"]``. Rejected entries are logged
    and recorded under ``message_metadata["rejected_commands"]`` so they're
    auditable in the persisted message row.

    Returns the (possibly mutated) metadata dict. Safe to call when there
    are no commands.
    """
    if not message_metadata:
        return message_metadata
    raw = message_metadata.get("commands")
    if not raw:
        return message_metadata

    # Lazy import to keep the catalog dependency out of cold-path users.
    from modules.services.command_catalog import CommandCatalogService

    catalog = CommandCatalogService(db, ecosystem_id).build(
        agent_id=agent_id, query=None, limit=500
    )
    result = CommandIntentService.resolve(raw, catalog)

    if result.validated:
        message_metadata["validated_commands"] = result.validated
    if result.rejected:
        message_metadata["rejected_commands"] = result.rejected
        logger.warning(
            "Rejected %d slash command(s) on message (ecosystem=%s agent=%s): %s",
            len(result.rejected),
            ecosystem_id,
            agent_id,
            result.rejected,
        )
    return message_metadata
