"""
Phone Providers (Voice + SMS Transport)

This package implements provider-agnostic phone communications (PSTN + SMS) as an
ecosystem-scoped provider system, similar to email providers.

Notes:
- STT/TTS is handled by the existing voice provider + sidecar pipeline.
- Phone providers handle transport (Twilio first), routing, webhooks, and outbound actions.
"""

from .base import BasePhoneProvider  # noqa: F401
from .factory import PhoneProviderFactory  # noqa: F401































