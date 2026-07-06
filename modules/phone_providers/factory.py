"""
Phone Provider Factory

Provider-agnostic factory for phone communications (voice + sms) providers.
Mirrors the pattern used by modules/email_providers/factory.py.
"""

from __future__ import annotations

from typing import Dict, Any, Type

from modules.phone_providers.base import BasePhoneProvider


class PhoneProviderFactory:
    _providers: Dict[str, Type[BasePhoneProvider]] = {}

    @classmethod
    def register_provider(cls, name: str, provider_class: Type[BasePhoneProvider]) -> None:
        cls._providers[name] = provider_class

    @classmethod
    def _ensure_registered(cls) -> None:
        if "twilio" not in cls._providers:
            from modules.phone_providers.twilio_provider import TwilioPhoneProvider

            cls.register_provider("twilio", TwilioPhoneProvider)

    @classmethod
    def get_provider(cls, provider_name: str) -> BasePhoneProvider:
        cls._ensure_registered()
        name = (provider_name or "").strip().lower()
        if name not in cls._providers:
            raise ValueError(f"Unknown phone provider: {provider_name}")
        return cls._providers[name]()































