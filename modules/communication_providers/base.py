"""
Base Communication Provider

Abstract interface for chat/messaging providers (Slack, Discord, Teams, nodes, etc.).
Defines normalized inbound/outbound message structures and provider capabilities.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List


@dataclass
class CommunicationAttachment:
    """Normalized attachment metadata for inbound/outbound messages."""
    filename: Optional[str]
    content_type: Optional[str]
    url: Optional[str]
    size_bytes: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class InboundCommunicationMessage:
    """Normalized inbound message from a communication provider."""
    provider_name: str
    channel_id: str
    text: str
    message_id: str
    timestamp: Optional[str] = None

    sender_id: Optional[str] = None
    sender_name: Optional[str] = None
    channel_name: Optional[str] = None
    channel_type: Optional[str] = None  # channel, dm, group, thread
    thread_id: Optional[str] = None
    is_direct: bool = False
    is_thread: bool = False
    is_bot: bool = False
    mentions_bot: bool = False
    mentioned_user_ids: List[str] = field(default_factory=list)
    workspace_id: Optional[str] = None
    workspace_name: Optional[str] = None
    attachments: List[CommunicationAttachment] = field(default_factory=list)
    reply_to_message_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    raw_event: Dict[str, Any] = field(default_factory=dict)


@dataclass
class OutboundCommunicationMessage:
    """Normalized outbound message to a communication provider."""
    channel_id: str
    text: str
    thread_id: Optional[str] = None
    reply_to_message_id: Optional[str] = None
    attachments: List[CommunicationAttachment] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class CommunicationSendResult:
    """Result of a send operation."""
    success: bool
    provider_message_id: Optional[str] = None
    provider_response: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class BaseCommunicationProvider(ABC):
    """Base interface for all communication providers."""

    provider_name: str = "base"
    supports_threads: bool = False
    supports_reactions: bool = False
    supports_files: bool = False
    supports_mentions: bool = False
    supports_dms: bool = False
    supports_typing_indicators: bool = False
    max_message_length: Optional[int] = None

    def __init__(self, **config: Any):
        self.config = config or {}

    @abstractmethod
    def verify_webhook_signature(self, body: bytes, headers: Dict[str, str]) -> bool:
        """Verify inbound webhook signature."""
        raise NotImplementedError

    @abstractmethod
    def parse_inbound_event(self, payload: Dict[str, Any]) -> Optional[InboundCommunicationMessage]:
        """Parse provider webhook payload into normalized message."""
        raise NotImplementedError

    @abstractmethod
    def send_message(self, message: OutboundCommunicationMessage) -> CommunicationSendResult:
        """Send an outbound message to the provider."""
        raise NotImplementedError

    def get_max_message_length(self) -> Optional[int]:
        """Return provider max message length, if applicable."""
        return self.max_message_length

