"""
Phone Provider Service

Unified, ecosystem-scoped service for phone communications providers (voice + SMS).
Mirrors the pattern used by modules/services/email_service.py.

Notes:
- Phone providers handle transport (Twilio first): webhooks, call control, outbound sends.
- STT/TTS is handled by VoiceService + the voice sidecar pipeline.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.orm import Session

from modules.models import PhoneProvider, PhoneNumberBinding, PhoneSession, Conversation, Agent
from modules.phone_providers.base import PhoneProviderCredentials
from modules.phone_providers.factory import PhoneProviderFactory
from modules.services.credential_service import UnifiedCredentialService
from modules.services.voice_service import VoiceService

logger = logging.getLogger(__name__)


class PhoneProviderService:
    """Unified phone provider service with provider abstraction."""

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    def _get_default_provider(self) -> PhoneProvider:
        provider = self.db.query(PhoneProvider).filter(
            PhoneProvider.ecosystem_id == self.ecosystem_id,
            PhoneProvider.is_default == True,
            PhoneProvider.is_active == True,
        ).first()
        if not provider:
            raise ValueError(f"No default phone provider configured for ecosystem {self.ecosystem_id}")
        return provider

    async def get_provider_instance(self, provider_name: Optional[str] = None) -> Tuple[Any, PhoneProvider]:
        """Create a configured phone provider instance for this ecosystem."""
        if provider_name:
            provider_cfg = self.db.query(PhoneProvider).filter(
                PhoneProvider.ecosystem_id == self.ecosystem_id,
                PhoneProvider.provider_name == provider_name,
                PhoneProvider.is_active == True,
            ).first()
        else:
            provider_cfg = self._get_default_provider()

        if not provider_cfg:
            raise ValueError(f"Phone provider {provider_name or 'default'} not found or inactive")

        credential_service = UnifiedCredentialService(self.db, self.ecosystem_id)
        creds = credential_service.get_provider_credentials(provider_cfg.provider_name)
        if not creds.is_configured:
            raise ValueError(
                f"Phone provider '{provider_cfg.provider_name}' is not configured: missing credentials for ecosystem {self.ecosystem_id}"
            )

        custom_cfg = creds.custom_config or {}
        provider_creds = PhoneProviderCredentials(
            provider=provider_cfg.provider_name,
            # For Twilio: api_key is treated as auth_token.
            auth_token=creds.api_key,
            account_sid=custom_cfg.get("account_sid"),
            api_key_sid=custom_cfg.get("api_key_sid"),
            api_key_secret=custom_cfg.get("api_key_secret"),
            metadata={k: v for k, v in custom_cfg.items() if k not in {"account_sid", "api_key_sid", "api_key_secret"}},
        )

        provider = PhoneProviderFactory.get_provider(provider_cfg.provider_name)
        await provider.configure(self.ecosystem_id, provider_cfg.provider_config or {}, provider_creds)
        return provider, provider_cfg

    def resolve_binding_for_number(self, phone_number_e164: str) -> Optional[PhoneNumberBinding]:
        return self.db.query(PhoneNumberBinding).filter(
            PhoneNumberBinding.phone_number_e164 == phone_number_e164,
            PhoneNumberBinding.is_active == True,
        ).first()

    def resolve_agent_for_binding(self, binding: PhoneNumberBinding) -> Agent:
        if binding.binding_type == "agent" and binding.agent_id:
            agent = self.db.query(Agent).filter(Agent.id == binding.agent_id).first()
            if not agent:
                raise ValueError(f"Agent not found for binding {binding.id}")
            return agent

        ecosystem = binding.ecosystem
        if not ecosystem or not ecosystem.primary_agent_id:
            raise ValueError(f"Ecosystem {binding.ecosystem_id} has no primary_agent_id configured for inbound calls")
        agent = self.db.query(Agent).filter(Agent.id == ecosystem.primary_agent_id).first()
        if not agent:
            raise ValueError(f"Primary agent not found for ecosystem {binding.ecosystem_id}")
        return agent

    def create_phone_conversation(
        self,
        *,
        agent_id: int,
        title: str,
        conversation_type: str = "user-agent",
        conversation_metadata: Optional[Dict[str, Any]] = None,
    ) -> Conversation:
        import uuid

        conv = Conversation(
            agent_id=agent_id,
            ecosystem_id=self.ecosystem_id,
            title=title,
            status="active",
            created_by_user_id=None,
            can_continue_user_ids=[],
            conversation_metadata=conversation_metadata or {},
            conversation_type=conversation_type,
            langgraph_thread_id=str(uuid.uuid4()),
        )
        self.db.add(conv)
        self.db.commit()
        self.db.refresh(conv)
        return conv

    async def ensure_voice_ready(self) -> None:
        """
        Enforce the platform rule: phone calls require a functioning voice stack (STT/TTS via sidecar).

        This does not perform external calls; it only verifies the ecosystem is configured well enough
        to initialize VoiceService (sidecar URL present + voice not disabled).
        """
        voice_service = VoiceService(self.ecosystem_id)
        await voice_service._ensure_initialized()  # pylint: disable=protected-access


