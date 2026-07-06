"""
Email provider module for LaborForge.

Provides a unified interface for sending emails through various providers
following the same factory pattern as storage and LLM providers.
"""

from modules.email_providers.base import BaseEmailProvider, EmailMessage, EmailResult

__all__ = ["BaseEmailProvider", "EmailMessage", "EmailResult"]

