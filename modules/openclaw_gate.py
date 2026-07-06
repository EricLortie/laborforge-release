"""
Explicit enable gate for OpenClaw integration paths.

Stale data/openclaw files must never activate OpenClaw behavior by
themselves. OpenClaw is enabled only when an operator opts in through env
or config/api_keys.yaml.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict

import yaml


TRUE_VALUES = {"1", "true", "yes", "on", "enabled"}


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in TRUE_VALUES


def _load_api_key_config() -> Dict[str, Any]:
    for path in (Path("/app/config/api_keys.yaml"), Path("config/api_keys.yaml")):
        if not path.exists():
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def is_openclaw_enabled() -> bool:
    """
    Return True only when OpenClaw has been explicitly enabled.

    Accepted opt-ins:
    - ENABLE_OPENCLAW=1 / OPENCLAW_ENABLED=1 / ENABLE_OPENCLAW_SEEDING=1
    - config/api_keys.yaml openclaw.enabled: true
    """

    for env_name in ("ENABLE_OPENCLAW", "OPENCLAW_ENABLED", "ENABLE_OPENCLAW_SEEDING"):
        if _truthy(os.getenv(env_name)):
            return True

    config = _load_api_key_config()
    openclaw_config = config.get("openclaw")
    if isinstance(openclaw_config, dict) and _truthy(openclaw_config.get("enabled")):
        return True

    providers_config = config.get("providers")
    if isinstance(providers_config, dict):
        provider_config = providers_config.get("openclaw")
        if isinstance(provider_config, dict) and _truthy(provider_config.get("enabled")):
            return True

    return False


def openclaw_disabled_reason() -> str:
    return (
        "OpenClaw is disabled. Set ENABLE_OPENCLAW=1 or "
        "config/api_keys.yaml openclaw.enabled=true to enable it explicitly."
    )
