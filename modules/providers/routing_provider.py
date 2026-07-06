"""Resolve LLM *routing* providers vs upstream vendor slop.

Production uses OpenRouter to reach vendor models (``openrouter`` +
``deepseek/deepseek-v4-pro``). A common data bug stores the upstream vendor
as ``Agent.provider`` (``deepseek`` + ``deepseek-v4-pro``), which makes the
factory request ``api.deepseek.com`` without a DeepSeek API key and poisons
``llm_provider_health`` degradation with auth failures that do not reflect
OpenRouter credit state.
"""

from __future__ import annotations

import logging
from typing import Iterable, List, Optional, Set

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Agent
from modules.providers.model_naming import bare_model_name
from modules.services.entity_management.agent_service import (
    resolve_text_generation_provider_model,
)

logger = logging.getLogger(__name__)

# Upstream vendors commonly reached via OpenRouter in this deployment.
_OPENROUTER_VENDOR_PREFIXES = frozenset(
    {
        "deepseek",
        "google",
        "anthropic",
        "openai",
        "meta-llama",
        "mistralai",
        "qwen",
        "moonshotai",
    }
)


def _ecosystem_text_generation_routing_provider(
    db: Session,
    ecosystem_id: int,
) -> Optional[str]:
    """Return the cascaded text_generation routing provider, if any."""
    try:
        from modules.cascading_config import CascadingConfigManager

        cfg = CascadingConfigManager(db).get_all_settings_for_ecosystem(ecosystem_id)
        model_config = cfg.get("model_config") if isinstance(cfg, dict) else {}
        if not isinstance(model_config, dict):
            return None
        text_gen = model_config.get("text_generation")
        provider, _ = resolve_text_generation_provider_model(text_gen)
        return (provider or "").strip().lower() or None
    except Exception as exc:  # noqa: BLE001
        logger.debug(
            "Could not resolve text_generation routing provider for ecosystem %s: %s",
            ecosystem_id,
            exc,
        )
        return None


def _provider_has_live_credentials(db: Session, ecosystem_id: int, provider: str) -> bool:
    normalized = (provider or "").strip().lower()

    # Keyless local providers (ollama / lmstudio / localai) need NO API key to be usable — their
    # liveness is reachability/health, measured downstream by ProviderHealthService, not a stored
    # credential. Gating them on `creds.api_key` made this return False for the local backbone, so
    # in local mode `collect_health_check_providers` produced an EMPTY set → the
    # `ecosystem.llm_provider_health` metric was never computed → a once-degraded ecosystem could
    # never recover (it entered degraded but had no signal to leave) and the whole agent fleet
    # stayed gated. Treat them as live here; their real health still flows through the score.
    from modules.providers.model_metadata import FREE_PROVIDERS

    if normalized in FREE_PROVIDERS:
        return True

    try:
        from modules.services.credential_service import UnifiedCredentialService

        creds = UnifiedCredentialService(db, ecosystem_id).get_provider_credentials(normalized)
        return bool(creds.is_configured and not creds.is_expired and creds.api_key)
    except Exception:
        return False


def remap_vendor_provider_to_routing(
    db: Session,
    ecosystem_id: int,
    provider: Optional[str],
    model: Optional[str],
) -> tuple[Optional[str], Optional[str]]:
    """Rewrite vendor-as-provider slop to the ecosystem routing provider.

    Example: ``(deepseek, deepseek-v4-pro)`` with OpenRouter configured becomes
    ``(openrouter, deepseek/deepseek-v4-pro)``.
    """
    if not provider:
        return provider, model

    vendor = provider.strip().lower()
    if vendor not in _OPENROUTER_VENDOR_PREFIXES:
        return provider, model

    routing = _ecosystem_text_generation_routing_provider(db, ecosystem_id)
    if not routing or routing == vendor:
        return provider, model

    if not _provider_has_live_credentials(db, ecosystem_id, routing):
        return provider, model

    if _provider_has_live_credentials(db, ecosystem_id, vendor):
        # Direct vendor key exists — honor explicit vendor routing.
        return provider, model

    model_value = (model or "").strip()
    if model_value and "/" not in model_value:
        model_value = f"{vendor}/{model_value}"
    elif not model_value:
        model_value = model

    return routing, model_value


def collect_health_check_providers(
    db: Session,
    ecosystem_id: int,
    raw_providers: Iterable[str],
) -> List[str]:
    """Return deduped routing providers that should drive health/degradation."""
    routing_default = _ecosystem_text_generation_routing_provider(db, ecosystem_id)
    resolved: Set[str] = set()

    for raw in raw_providers:
        if not raw:
            continue
        provider = raw.strip().lower()
        remapped, _ = remap_vendor_provider_to_routing(db, ecosystem_id, provider, None)
        candidate = (remapped or provider).strip().lower()

        if _provider_has_live_credentials(db, ecosystem_id, candidate):
            resolved.add(candidate)
        elif routing_default and _provider_has_live_credentials(db, ecosystem_id, routing_default):
            resolved.add(routing_default)

    if not resolved and routing_default and _provider_has_live_credentials(
        db, ecosystem_id, routing_default
    ):
        resolved.add(routing_default)

    return sorted(resolved)


def collect_agent_routing_providers_for_ecosystem(
    db: Session,
    ecosystem_id: int,
    *,
    system_agents_only: bool = False,
) -> List[str]:
    """Distinct routing providers for enabled agents in an ecosystem."""
    filters = [
        Agent.ecosystem_id == ecosystem_id,
        Agent.provider.isnot(None),
        Agent.enabled == True,  # noqa: E712
    ]
    if ecosystem_id == ADMIN_ECOSYSTEM_ID and system_agents_only:
        filters.append(Agent.is_platform_agent == True)  # noqa: E712

    rows = db.query(Agent.provider).filter(*filters).distinct().all()
    raw = [row[0] for row in rows if row and row[0]]
    return collect_health_check_providers(db, ecosystem_id, raw)


def model_looks_vendor_prefixed(model: Optional[str]) -> bool:
    if not model or "/" not in model:
        return False
    prefix = model.split("/", 1)[0].strip().lower()
    return prefix in _OPENROUTER_VENDOR_PREFIXES
