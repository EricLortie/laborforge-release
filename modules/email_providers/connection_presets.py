"""Shared IMAP/SMTP connection presets for external mailbox providers.

These describe the *non-secret* connection settings (hosts, ports, TLS) for
common consumer/business mail services. They carry NO credentials — the app
password / token is supplied separately (and stored encrypted), which is what
lets a provider be created in an "awaiting credential" state and then verified
once the operator supplies the secret.

Used by both the agent-bindings seeder (``seed_agent_bindings.py``) and the
declarative ``email_inbox: { connection: ... }`` provisioning path
(``agent_inbox_provisioning_service``) so there is one source of truth.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


# Preset name → flat connection settings. ``provider_name`` is the platform
# email-provider class that speaks IMAP+SMTP ("smtp"). Add a preset here and
# it's available to both the seeder and the declarative inbox path.
EMAIL_CONNECTION_PRESETS: Dict[str, Dict[str, Any]] = {
    "gmail-imap": {
        "provider_name": "smtp",
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "use_ssl": True,
        "use_tls": True,
        "polling_interval": 60,
    },
    "outlook-imap": {
        "provider_name": "smtp",
        "imap_host": "outlook.office365.com",
        "imap_port": 993,
        "smtp_host": "smtp.office365.com",
        "smtp_port": 587,
        "use_ssl": True,
        "use_tls": True,
        "polling_interval": 60,
    },
    "fastmail-imap": {
        "provider_name": "smtp",
        "imap_host": "imap.fastmail.com",
        "imap_port": 993,
        "smtp_host": "smtp.fastmail.com",
        "smtp_port": 465,
        "use_ssl": True,
        "use_tls": True,
        "polling_interval": 60,
    },
}


def get_connection_preset(name: Optional[str]) -> Optional[Dict[str, Any]]:
    """Return a copy of the named preset, or None if unknown/empty."""
    if not name:
        return None
    preset = EMAIL_CONNECTION_PRESETS.get(str(name).strip())
    return dict(preset) if preset else None


def is_known_preset(name: Optional[str]) -> bool:
    return bool(name) and str(name).strip() in EMAIL_CONNECTION_PRESETS
