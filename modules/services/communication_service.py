"""
Communication Service

Unified communication operations for chat/messaging providers.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Optional, List, Dict, Any

from sqlalchemy.orm import Session

from modules.comms.instrumented_send import instrumented_send_sync
from modules.communication_providers.base import (
    OutboundCommunicationMessage,
    CommunicationSendResult,
)
from modules.communication_providers.factory import get_communication_client
from modules.models import CommunicationProvider

logger = logging.getLogger(__name__)


def _chat_idempotency_key(
    ecosystem_id: int, provider_name: str, channel_id: str,
    thread_id: Optional[str], chunk: str,
) -> str:
    """Stable per-chunk DLQ key. Chunks of the same logical message get
    distinct keys so a partial failure can be retried per chunk."""
    h = hashlib.sha256()
    h.update(str(ecosystem_id).encode())
    h.update(b"|")
    h.update(provider_name.encode())
    h.update(b"|")
    h.update((channel_id or "").encode())
    h.update(b"|")
    h.update((thread_id or "").encode())
    h.update(b"|")
    h.update(chunk[:500].encode())
    return f"chat:{h.hexdigest()[:32]}"


class CommunicationService:
    """Unified communication service with provider abstraction."""

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    def _get_default_provider(self) -> CommunicationProvider:
        provider = self.db.query(CommunicationProvider).filter(
            CommunicationProvider.ecosystem_id == self.ecosystem_id,
            CommunicationProvider.is_default == True,
            CommunicationProvider.is_active == True,
        ).first()
        if not provider:
            raise ValueError(f"No active default communication provider configured for ecosystem {self.ecosystem_id}")
        return provider

    def _get_provider_config(self, provider_name: Optional[str] = None, provider_id: Optional[int] = None) -> CommunicationProvider:
        if provider_id:
            provider = self.db.query(CommunicationProvider).filter(
                CommunicationProvider.id == provider_id,
                CommunicationProvider.ecosystem_id == self.ecosystem_id,
                CommunicationProvider.is_active == True,
            ).first()
            if provider:
                return provider

        if provider_name:
            provider = self.db.query(CommunicationProvider).filter(
                CommunicationProvider.ecosystem_id == self.ecosystem_id,
                CommunicationProvider.provider_name == provider_name,
                CommunicationProvider.is_active == True,
            ).order_by(CommunicationProvider.is_default.desc(), CommunicationProvider.created_at.desc()).first()
            if provider:
                return provider

        return self._get_default_provider()

    def _split_message(self, text: str, max_length: Optional[int]) -> List[str]:
        if not max_length or len(text) <= max_length:
            return [text]

        chunks: List[str] = []
        remaining = text
        while len(remaining) > max_length:
            split_at = remaining.rfind("\n", 0, max_length)
            if split_at == -1:
                split_at = remaining.rfind(" ", 0, max_length)
            if split_at == -1:
                split_at = max_length
            chunk = remaining[:split_at].rstrip()
            if chunk:
                chunks.append(chunk)
            remaining = remaining[split_at:].lstrip()
        if remaining:
            chunks.append(remaining)
        return chunks

    def send_message(
        self,
        channel_id: str,
        text: str,
        thread_id: Optional[str] = None,
        provider_name: Optional[str] = None,
        provider_id: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
        agent_id: Optional[int] = None,
    ) -> List[CommunicationSendResult]:
        provider_config = self._get_provider_config(provider_name=provider_name, provider_id=provider_id)
        provider = get_communication_client(
            provider_name=provider_config.provider_name,
            ecosystem_id=self.ecosystem_id,
            db=self.db,
            provider_id=provider_config.id,
        )

        max_len = provider.get_max_message_length()
        chunks = self._split_message(text, max_len)

        results: List[CommunicationSendResult] = []
        for chunk in chunks:
            message = OutboundCommunicationMessage(
                channel_id=channel_id,
                text=chunk,
                thread_id=thread_id,
                metadata=metadata or {},
            )
            outcome = instrumented_send_sync(
                db=self.db,
                ecosystem_id=self.ecosystem_id,
                channel="chat",
                provider_name=provider_config.provider_name,
                idempotency_key=_chat_idempotency_key(
                    self.ecosystem_id, provider_config.provider_name,
                    channel_id, thread_id, chunk,
                ),
                payload={
                    "channel_id": channel_id,
                    "text": chunk,
                    "thread_id": thread_id,
                    "metadata": dict(metadata or {}),
                },
                send_callable=lambda m=message: provider.send_message(m),
                agent_id=agent_id,
            )
            if outcome.status == "breaker_open":
                # Surface as a non-success result so the chunked-send loop
                # bails out the same way it would for a regular failure.
                results.append(CommunicationSendResult(
                    success=False,
                    provider_message_id=None,
                    provider_response={},
                    error_message=(
                        f"Provider {provider_config.provider_name} circuit "
                        f"breaker is open; send skipped."
                    ),
                ))
                logger.warning(
                    "Communication send short-circuited: provider=%s channel=%s",
                    provider_config.provider_name, channel_id,
                )
                break
            result = outcome.result if outcome.result is not None else CommunicationSendResult(
                success=False, provider_message_id=None, provider_response={},
                error_message=outcome.last_error or "send failed",
            )
            results.append(result)
            if not getattr(result, "success", False):
                logger.warning(
                    "Communication send failed: provider=%s channel=%s error=%s "
                    "(dlq_enqueued=%s)",
                    provider_config.provider_name, channel_id,
                    getattr(result, "error_message", None) or outcome.last_error,
                    outcome.enqueued_to_dlq,
                )
                break

        try:
            self.db.add(provider_config)
            self.db.commit()
        except Exception:
            self.db.rollback()

        return results

