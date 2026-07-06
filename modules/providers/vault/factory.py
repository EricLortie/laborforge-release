from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Type

import yaml
from sqlalchemy.orm import Session

from modules.cascading_config import CascadingConfigManager
from modules.providers.vault.base import BaseVaultProvider
from modules.providers.vault.obsidian import ObsidianVaultProvider


_VAULT_PROVIDERS: Dict[str, Type[BaseVaultProvider]] = {
    "obsidian": ObsidianVaultProvider,
}


def register_vault_provider(name: str, provider_class: Type[BaseVaultProvider]) -> None:
    _VAULT_PROVIDERS[name] = provider_class


def get_vault_provider(provider_name: str, ecosystem_id: int, db: Session) -> BaseVaultProvider:
    config_manager = CascadingConfigManager(db)
    config, _, _ = config_manager.get_knowledge_vault_config(ecosystem_id)
    connection_config = dict(config.get("connection_config") or {})
    path_filters = config.get("path_filters") or {}
    connection_config.setdefault("include", path_filters.get("include") or [])
    connection_config.setdefault("exclude", path_filters.get("exclude") or [])
    provider_class = _VAULT_PROVIDERS.get(provider_name)
    if not provider_class:
        raise ValueError(f"Unknown knowledge vault provider: {provider_name}")
    return provider_class(
        ecosystem_id=ecosystem_id,
        provider_name=provider_name,
        connection_mode=config.get("connection_mode", "local"),
        connection_config=connection_config,
    )


def list_available_vault_providers() -> Dict[str, Dict[str, Any]]:
    catalog_path = Path(__file__).resolve().parents[3] / "imports" / "packages" / "platform" / "system" / "vault_providers.yaml"
    payload = yaml.safe_load(catalog_path.read_text(encoding="utf-8")) if catalog_path.exists() else {"providers": {}}
    providers = payload.get("providers", {}) or {}
    result: Dict[str, Dict[str, Any]] = {}
    for name, metadata in providers.items():
        result[name] = {
            "name": name,
            "display_name": metadata.get("display_name", name.title()),
            "description": metadata.get("description", ""),
            "provider_type": metadata.get("provider_type", "knowledge_vault"),
            "supported_connection_modes": metadata.get("supported_connection_modes", []),
            "capabilities": metadata.get("capabilities", {}),
            "available": name in _VAULT_PROVIDERS,
        }
    return result
