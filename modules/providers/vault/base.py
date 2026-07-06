from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


@dataclass
class VaultNote:
    path: str
    title: str
    content: str
    modified_at: datetime
    created_at: Optional[datetime] = None
    frontmatter: Dict[str, Any] = field(default_factory=dict)
    tags: List[str] = field(default_factory=list)
    aliases: List[str] = field(default_factory=list)
    wikilinks: List[str] = field(default_factory=list)
    cursor: Optional[str] = None


@dataclass
class VaultAttachment:
    path: str
    filename: str
    content_type: str
    data: bytes
    modified_at: datetime
    created_at: Optional[datetime] = None
    cursor: Optional[str] = None


class BaseVaultProvider(ABC):
    def __init__(self, ecosystem_id: int, provider_name: str, connection_mode: str, connection_config: Dict[str, Any]):
        self.ecosystem_id = ecosystem_id
        self.provider_name = provider_name
        self.connection_mode = connection_mode
        self.connection_config = connection_config

    @abstractmethod
    def list_notes(self) -> List[VaultNote]:
        pass

    @abstractmethod
    def read_note(self, path: str) -> VaultNote:
        pass

    @abstractmethod
    def write_note(self, path: str, content: str, frontmatter: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        pass

    @abstractmethod
    def list_attachments(self) -> List[VaultAttachment]:
        pass

    @abstractmethod
    def read_attachment(self, path: str) -> VaultAttachment:
        pass

    @abstractmethod
    def get_health(self) -> Dict[str, Any]:
        pass

    @abstractmethod
    def get_capabilities(self) -> Dict[str, Any]:
        pass
