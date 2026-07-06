"""
Public conversation tasks.

These tasks manage public share/directory state for conversations without blocking user flows.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.public_conversation_tasks.promote_conversation_to_public_directory",
)
def promote_conversation_to_public_directory(
    self,
    conversation_id: int,
    ecosystem_id: int,
    promoted_by_agent_id: Optional[int] = None,
    promotion: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Promote a conversation into the public directory.

    Args:
        conversation_id: ID of conversation to promote
        ecosystem_id: Ecosystem ID for tenant isolation validation
        promoted_by_agent_id: Optional agent that triggered the promotion
        promotion: Optional promotion configuration

    Notes:
    - This makes the conversation readable publicly (access_level="public") and ensures a share link token exists.
    - This does NOT enable public interaction; interactive chat remains governed by other endpoints + policies.
    - Validates conversation belongs to specified ecosystem for tenant isolation.
    """
    from modules.models import Conversation

    promotion = promotion if isinstance(promotion, dict) else {}
    access_config = promotion.get("access_config") if isinstance(promotion.get("access_config"), dict) else {}
    metadata_patch = promotion.get("metadata") if isinstance(promotion.get("metadata"), dict) else {}

    try:
        # Filter by both conversation_id AND ecosystem_id for tenant isolation
        conv = self.db.query(Conversation).filter(
            Conversation.id == int(conversation_id),
            Conversation.ecosystem_id == int(ecosystem_id)
        ).first()
        if not conv:
            logger.warning(
                "Conversation %s not found in ecosystem %s (possible cross-tenant attempt)",
                conversation_id, ecosystem_id
            )
            return {"success": False, "error": "Conversation not found in ecosystem"}

        changed = False

        if getattr(conv, "access_level", None) != "public":
            conv.access_level = "public"
            changed = True

        # Conversation stores ``share_link_token_hash``, never the plaintext.
        # The raw token is returned to the caller once; the hash is what
        # the public-resolve endpoint matches against.
        share_token_plaintext: Optional[str] = None
        if not conv.share_link_token_hash:
            from modules.security.token_security import generate_share_token

            share_token_plaintext, token_hash = generate_share_token()
            conv.share_link_token_hash = token_hash
            changed = True

        if getattr(conv, "public_directory_listed", False) is not True:
            conv.public_directory_listed = True
            changed = True

        # Default to transparent participants for intentional public demos unless overridden.
        merged_cfg = dict(conv.access_config or {})
        defaults = {"show_participants": True, "anonymize_participants": False, "show_timestamps": True}
        for k, v in {**defaults, **access_config}.items():
            if v is not None and merged_cfg.get(k) != v:
                merged_cfg[k] = v
                changed = True
        conv.access_config = merged_cfg

        meta = conv.conversation_metadata if isinstance(conv.conversation_metadata, dict) else {}
        promotion_marker = {
            "public_promotion": {
                "promoted_at": datetime.now(timezone.utc).isoformat(),
                "promoted_by_agent_id": promoted_by_agent_id,
                "source": "summary" if promotion.get("source") == "summary" else promotion.get("source") or "manual",
            }
        }
        merged_meta = {**meta, **promotion_marker, **metadata_patch}
        if merged_meta != meta:
            conv.conversation_metadata = merged_meta
            changed = True

        if changed:
            conv.updated_at = datetime.now(timezone.utc)
            self.db.commit()

        return {
            "success": True,
            "conversation_id": conv.id,
            # Plaintext token returned once on the run that minted it. After
            # that the hash lives in the DB and the plaintext is gone.
            "share_link_token": share_token_plaintext,
            "public_directory_listed": bool(conv.public_directory_listed),
            "changed": changed,
        }

    except Exception as e:
        logger.error("Failed to promote conversation %s: %s", conversation_id, e, exc_info=True)
        try:
            self.db.rollback()
        except Exception:
            pass
        return {"success": False, "error": str(e)}


