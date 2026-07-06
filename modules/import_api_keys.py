#!/usr/bin/env python3
"""
API Key Import Module

This module handles importing API keys from config/api_keys.yaml
into the unified secrets infrastructure using UnifiedCredentialService.

All credentials are now stored in the EcosystemSecret table via the
secrets provider system, enabling proper cascading from admin ecosystem
to child ecosystems.
"""

import os
import yaml
import logging
from pathlib import Path
from typing import Dict, List, Any, Optional
from sqlalchemy.orm import Session
from modules.database import SessionLocal
from modules.models import Ecosystem, FileStorageProvider, EcosystemAPIKey
from modules.provider_isolation import build_local_storage_path, get_provider_isolation_profile, normalize_ecosystem_slug
from modules.services.credential_service import UnifiedCredentialService
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def _env_truthy(v) -> bool:
    return bool(v) and str(v).strip().lower() in ("1", "true", "yes", "on")


def _seed_all_providers() -> bool:
    """Kick-the-tires: seed EVERY provider block in api_keys.yaml, including
    placeholder-keyed ones, so the full provider surface is visible/manageable in
    the Console. Set by the "Seed all providers" setup modifier (SEED_ALL_PROVIDERS=1)."""
    return _env_truthy(os.getenv("SEED_ALL_PROVIDERS"))


def _seed_ok(value) -> bool:
    """True if a provider value should be written as a credential row. Real keys
    always pass; the literal ``placeholder`` passes ONLY under SEED_ALL_PROVIDERS.
    Empty/None never pass — endpoint-only providers (ollama) are gated on their
    endpoint, not on api_key, so this must keep rejecting falsy values."""
    if not value:
        return False
    return value != "placeholder" or _seed_all_providers()


class APIKeyImporter:
    """Handles importing API keys from YAML configuration into unified secrets.

    Architecture:
    - Platform-level keys: config/api_keys.yaml (root-level provider blocks)
    - Per-ecosystem keys: imports/packages/platform/ecosystems/{slug}/api_keys.yaml (optional)

    Ecosystems inherit platform credentials by default. Per-ecosystem files only need
    to specify keys that differ from the platform default.
    """

    # Path to per-ecosystem API key files
    ECOSYSTEM_IMPORTS_PATH = Path("imports/packages/platform/ecosystems")

    def __init__(self, config_path: str = "config/api_keys.yaml"):
        self.config_path = Path(config_path)
        self.db = SessionLocal()
        self._load_diagnostics: Dict[str, Any] = {}
        
    def __del__(self):
        if hasattr(self, 'db'):
            self.db.close()
    
    def load_api_keys_config(self) -> Dict[str, Any]:
        """Load API keys configuration from YAML file."""
        self._load_diagnostics = {
            "config_path": str(self.config_path),
            "exists": bool(self.config_path.exists()),
            "error": None,
            "root_type": None,
            "top_level_keys": [],
            "normalized": False,
        }
        if not self.config_path.exists():
            logger.warning(f"API keys config file not found: {self.config_path}")
            return {}
        
        try:
            with open(self.config_path, 'r') as f:
                config = yaml.safe_load(f)
            if config is None:
                self._load_diagnostics["root_type"] = "None"
                return {}
            if not isinstance(config, dict):
                self._load_diagnostics["root_type"] = type(config).__name__
                logger.error("API keys config must be a YAML mapping/dict at the root (got %s)", type(config).__name__)
                return {}
            self._load_diagnostics["root_type"] = "dict"
            self._load_diagnostics["top_level_keys"] = sorted([str(k) for k in config.keys()])
            logger.info(f"Loaded API keys config from {self.config_path}")
            normalized = self._normalize_api_keys_config(config)
            self._load_diagnostics["normalized"] = True
            # Track canonical block presence (no values)
            canonical = [
                "seed_policy",
                "openai", "anthropic", "google", "gemini", "huggingface", "openrouter",
                "elevenlabs", "deepgram", "heygen", "tavily", "ollama", "twilio",
                "ecosystems",
                "file_storage",
            ]
            self._load_diagnostics["canonical_blocks_present"] = [k for k in canonical if k in normalized]
            return normalized
        except Exception as e:
            self._load_diagnostics["error"] = str(e)
            logger.error(f"Error loading API keys config: {e}")
            return {}

    def _load_ecosystem_api_keys_from_imports(self, ecosystem_slug: str) -> Optional[Dict[str, Any]]:
        """Load API keys from per-ecosystem file in imports directory.

        Returns dict with keys like:
        - openai_api_key, anthropic_api_key, etc. (flat format)
        - Or provider blocks with api_key nested (canonical format)

        Returns None if no file exists or file is empty/invalid.
        """
        eco_path = self.ECOSYSTEM_IMPORTS_PATH / ecosystem_slug / "api_keys.yaml"
        if not eco_path.exists():
            return None

        try:
            with open(eco_path, "r") as f:
                config = yaml.safe_load(f)
            # `yaml.safe_load` returns ``None`` for both empty files and
            # comments-only documentation files. The admin api_keys.yaml is
            # intentionally comments-only (see its top docstring — it's the
            # canonical template/documentation file, deliberately not
            # gitignored). Treat ``None`` the same as an empty dict: silent
            # "no overrides," not a warning. Reserve the WARNING for shapes
            # that suggest a real malformed file (list, scalar, etc).
            if config is None:
                return None
            if not isinstance(config, dict):
                logger.warning(f"Ecosystem API keys file {eco_path} is not a dict, skipping")
                return None
            if not config:
                return None
            logger.info(f"Loaded ecosystem-specific API keys from {eco_path}")
            return self._normalize_ecosystem_api_keys(config)
        except Exception as e:
            logger.warning(f"Failed to load ecosystem API keys from {eco_path}: {e}")
            return None

    def _normalize_ecosystem_api_keys(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """Normalize per-ecosystem API keys file into flat key format.

        Supports both:
        - Flat format: openai_api_key: "sk-..."
        - Provider block format: openai: { api_key: "sk-..." }

        Returns dict with flat keys like openai_api_key, anthropic_api_key, etc.
        """
        result: Dict[str, Any] = {}

        # Direct flat keys (preferred format for per-ecosystem files)
        flat_keys = [
            "openai_api_key", "anthropic_api_key", "google_api_key", "gemini_api_key",
            "huggingface_api_key", "openrouter_api_key", "elevenlabs_api_key",
            "deepgram_api_key", "heygen_api_key", "tavily_api_key", "brave_api_key",
            "ollama_endpoint", "twilio_auth_token",
            # Additional config keys
            "deepgram_project_id", "deepgram_base_url",
        ]
        for key in flat_keys:
            if key in config and config[key] and config[key] != "placeholder":
                result[key] = config[key]

        # Provider block format (e.g., openai: { api_key: "..." })
        provider_to_flat = {
            "openai": "openai_api_key",
            "anthropic": "anthropic_api_key",
            "google": "google_api_key",
            "gemini": "gemini_api_key",
            "huggingface": "huggingface_api_key",
            "openrouter": "openrouter_api_key",
            "elevenlabs": "elevenlabs_api_key",
            "deepgram": "deepgram_api_key",
            "heygen": "heygen_api_key",
            "tavily": "tavily_api_key",
            "brave": "brave_api_key",
            "twilio": "twilio_auth_token",
        }
        for provider, flat_key in provider_to_flat.items():
            if provider in config and isinstance(config[provider], dict):
                api_key = config[provider].get("api_key")
                if api_key and api_key != "placeholder":
                    result[flat_key] = api_key

        # Ollama uses base_url/endpoint
        if "ollama" in config:
            if isinstance(config["ollama"], dict):
                endpoint = config["ollama"].get("base_url") or config["ollama"].get("endpoint")
                if endpoint and endpoint != "placeholder":
                    result["ollama_endpoint"] = endpoint
            elif isinstance(config["ollama"], str) and config["ollama"] != "placeholder":
                result["ollama_endpoint"] = config["ollama"]

        # Deepgram extras
        if "deepgram" in config and isinstance(config["deepgram"], dict):
            if config["deepgram"].get("project_id") and config["deepgram"]["project_id"] != "placeholder":
                result["deepgram_project_id"] = config["deepgram"]["project_id"]
            if config["deepgram"].get("base_url") and config["deepgram"]["base_url"] != "placeholder":
                result["deepgram_base_url"] = config["deepgram"]["base_url"]
            if isinstance(config["deepgram"].get("defaults"), dict):
                result["deepgram_defaults"] = config["deepgram"]["defaults"]

        return result

    def _normalize_api_keys_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Normalize config/api_keys.yaml into the schema expected by the importer.

        Supported inputs (in addition to the canonical template schema):
        - Provider blocks where provider value is a string (e.g., openai: "sk-...")
        - Flat keys at root (legacy), e.g., openai_api_key: "sk-..."
        - Uppercase env-var style keys at root, e.g., OPENAI_API_KEY: "sk-..."

        This function never logs secrets and will not expand/resolve env vars.
        """
        normalized: Dict[str, Any] = dict(config or {})

        # 1) Coerce provider blocks that are strings into dicts
        for provider in ["openai", "anthropic", "google", "gemini", "huggingface", "openrouter", "elevenlabs", "deepgram", "heygen", "tavily", "brave", "twilio"]:
            if provider in normalized and isinstance(normalized.get(provider), str):
                normalized[provider] = {"api_key": normalized[provider]}
        if "ollama" in normalized and isinstance(normalized.get("ollama"), str):
            # Allow: ollama: "http://..." (treat as base_url)
            normalized["ollama"] = {"base_url": normalized["ollama"]}

        # 2) Lift legacy root-level flat keys into canonical blocks (admin/global)
        # Legacy: openai_api_key: "...", openrouter_api_key: "..."
        flat_to_provider = {
            "openai_api_key": ("openai", "api_key"),
            "anthropic_api_key": ("anthropic", "api_key"),
            "google_api_key": ("google", "api_key"),
            "gemini_api_key": ("gemini", "api_key"),
            "huggingface_api_key": ("huggingface", "api_key"),
            "openrouter_api_key": ("openrouter", "api_key"),
            "elevenlabs_api_key": ("elevenlabs", "api_key"),
            "deepgram_api_key": ("deepgram", "api_key"),
            "heygen_api_key": ("heygen", "api_key"),
            "tavily_api_key": ("tavily", "api_key"),
            "brave_api_key": ("brave", "api_key"),
            "ollama_endpoint": ("ollama", "base_url"),
            "twilio_auth_token": ("twilio", "api_key"),
        }
        for k, (provider, field) in flat_to_provider.items():
            v = normalized.get(k)
            if isinstance(v, str) and v and v != "placeholder":
                normalized.setdefault(provider, {})
                if isinstance(normalized[provider], dict) and not normalized[provider].get(field):
                    normalized[provider][field] = v

        # 3) Also accept uppercase env-var style keys at root
        upper_to_flat = {
            "OPENAI_API_KEY": "openai_api_key",
            "ANTHROPIC_API_KEY": "anthropic_api_key",
            "GOOGLE_API_KEY": "google_api_key",
            "GEMINI_API_KEY": "gemini_api_key",
            "HUGGINGFACE_API_KEY": "huggingface_api_key",
            "OPENROUTER_API_KEY": "openrouter_api_key",
            "ELEVENLABS_API_KEY": "elevenlabs_api_key",
            "DEEPGRAM_API_KEY": "deepgram_api_key",
            "HEYGEN_API_KEY": "heygen_api_key",
            "TAVILY_API_KEY": "tavily_api_key",
            "BRAVE_API_KEY": "brave_api_key",
            "OLLAMA_ENDPOINT": "ollama_endpoint",
            "TWILIO_AUTH_TOKEN": "twilio_auth_token",
        }
        for upper, flat in upper_to_flat.items():
            v = normalized.get(upper)
            if isinstance(v, str) and v and v != "placeholder":
                if flat not in normalized:
                    normalized[flat] = v

        return normalized
    
    def _write_legacy_api_key(self, ecosystem_id: int, provider: str, api_key: str,
                               custom_endpoint: str = None, custom_config: Dict = None,
                               is_active: bool = True):
        """
        Best-effort mirror into ecosystem_api_keys for code still reading that table.

        Canonical credentials are in EcosystemSecret (written by set_provider_api_key above).
        This keeps admin list, ops counts, workflows resource pickers, and similar paths
        consistent after seed without waiting for a full migration of every reader.

        Uses plaintext in the legacy column to match admin API key CRUD (see api/admin.py).

        ``is_active`` defaults True (every real key). Placeholder rows seeded only under
        SEED_ALL_PROVIDERS pass is_active=False so they render present-but-inert.
        """
        if not provider:
            return
        if api_key is None and not custom_endpoint:
            return
        try:
            # NOT NULL column: allow empty string (e.g. ollama + endpoint only)
            raw = api_key if api_key is not None else ""
            existing = (
                self.db.query(EcosystemAPIKey)
                .filter(
                    EcosystemAPIKey.ecosystem_id == ecosystem_id,
                    EcosystemAPIKey.provider == provider,
                )
                .first()
            )
            if existing:
                existing.api_key = raw
                existing.is_active = is_active
                if custom_endpoint is not None:
                    existing.custom_endpoint = custom_endpoint
                if custom_config is not None:
                    existing.custom_config = custom_config
            else:
                self.db.add(
                    EcosystemAPIKey(
                        ecosystem_id=ecosystem_id,
                        provider=provider,
                        api_key=raw,
                        is_active=is_active,
                        custom_endpoint=custom_endpoint,
                        custom_config=custom_config if custom_config is not None else {},
                    )
                )
        except Exception as e:
            logger.warning("Legacy EcosystemAPIKey mirror failed for %s: %s", provider, e)
    
    def import_api_keys(self) -> Dict[str, Any]:
        """Import API keys from YAML configuration into unified secrets."""
        results = {
            "imported": [],
            "skipped": [],
            "errors": [],
            "diagnostics": {},
        }
        
        config = self.load_api_keys_config()
        # Always return sanitized load diagnostics, even on no-op.
        results["diagnostics"]["load"] = dict(self._load_diagnostics or {})
        if not config:
            # Provide a more actionable message than a silent no-op.
            if results["diagnostics"]["load"].get("exists"):
                results["diagnostics"]["note"] = "api_keys.yaml exists but parsed as empty/invalid mapping; nothing to import"
            else:
                results["diagnostics"]["note"] = "api_keys.yaml not found; nothing to import"
            logger.warning("No API keys configuration found/parsed; nothing to import")
            return results

        # Quick, sanitized summary of what looks configured (no secrets)
        try:
            providers = ["openai", "anthropic", "google", "gemini", "huggingface", "openrouter", "elevenlabs", "deepgram", "heygen", "tavily", "brave", "ollama", "twilio"]
            configured_global: List[str] = []
            for p in providers:
                block = config.get(p)
                if isinstance(block, dict):
                    api_key = block.get("api_key")
                    base_url = block.get("base_url") or block.get("endpoint")
                    if isinstance(api_key, str) and api_key and api_key != "placeholder":
                        configured_global.append(p)
                        continue
                    if isinstance(base_url, str) and base_url and base_url != "placeholder":
                        configured_global.append(p)
                        continue
                # google->gemini mapping support (google block handled above; keep explicit)
            results["diagnostics"]["configured_global_providers"] = sorted(list(set(configured_global)))

            ecos = config.get("ecosystems")
            if isinstance(ecos, dict):
                results["diagnostics"]["ecosystem_slugs_in_yaml"] = sorted([str(k) for k in ecos.keys()])
            else:
                results["diagnostics"]["ecosystem_slugs_in_yaml"] = []
        except Exception:
            pass
        
        try:
            # Get all ecosystems
            ecosystems = self.db.query(Ecosystem).all()
            ecosystem_map = {ecosystem.slug: ecosystem.id for ecosystem in ecosystems}
            
            # Import global API keys (for ecosystem 1 - admin)
            admin_ecosystem_id = ecosystem_map.get('admin', 1)
            global_keys = self._import_global_api_keys(config, admin_ecosystem_id, results)

            # SECURITY/UX POLICY:
            # In production, tenant ecosystems do NOT implicitly inherit admin
            # credentials — operators must declare per-ecosystem keys (or
            # explicitly opt in to replication). This preserves tenant
            # isolation when one platform serves multiple customers.
            #
            # In dev/local, that strictness gets in the way: a solo operator
            # who put one OpenRouter key in `openrouter.api_key` reasonably
            # expects every ecosystem to be able to use it. So we default
            # `replicate_admin_keys_to_all_ecosystems` to True when the
            # environment is dev/local. Operators can still override either
            # way via `seed_policy.replicate_admin_keys_to_all_ecosystems`.
            seed_policy = config.get("seed_policy") if isinstance(config, dict) else None
            seed_policy_value: Optional[bool] = None
            if isinstance(seed_policy, dict) and "replicate_admin_keys_to_all_ecosystems" in seed_policy:
                seed_policy_value = bool(seed_policy.get("replicate_admin_keys_to_all_ecosystems"))

            if seed_policy_value is not None:
                replicate = seed_policy_value
            else:
                try:
                    from modules.mcp_environment_profiles import get_current_environment

                    replicate = get_current_environment() in ("dev", "development", "local")
                except Exception:
                    replicate = False
            if replicate:
                logger.info(
                    "Seed policy: replicate_admin_keys_to_all_ecosystems=true%s. "
                    "Admin provider credentials will be copied to ecosystems that have no credentials configured.",
                    "" if seed_policy_value is True else " (dev/local default)",
                )
                self._replicate_admin_provider_credentials_to_all_ecosystems(
                    config=config,
                    admin_ecosystem_id=admin_ecosystem_id,
                    ecosystem_map=ecosystem_map,
                    results=results,
                )
            
            # Import ecosystem-specific API keys
            ecosystem_keys = self._import_ecosystem_api_keys(config, ecosystem_map, results)

            # Safety net for MVP/dev: ensure system ecosystems have functional provider creds.
            # Rationale:
            # - Tenant ecosystems must not implicitly inherit admin credentials.
            # - System ecosystems (admin + core platform ecosystems) should be fully functional out of the box.
            # This never overwrites existing ecosystem-specific credentials.
            try:
                self._ensure_system_ecosystems_have_core_provider_credentials(
                    config=config,
                    ecosystem_map=ecosystem_map,
                    results=results,
                )
            except Exception as e:
                logger.warning("Failed to ensure core provider creds for system ecosystems: %s", e)
            
            # Tool API keys are no longer imported here.
            # MCP-first: credentials belong to providers / MCP server instances, not per-tool config rows.
            logger.info("Skipping tool API key import (MCP-first; tool configs deprecated)")

            # Import integration OAuth credentials (calendar, project providers)
            logger.info("Processing integration OAuth credentials...")
            try:
                integration_oauth = self._import_integration_oauth_credentials(config, ecosystem_map, results)
                logger.info(f"Integration OAuth credentials processed: {len(integration_oauth) if integration_oauth else 0}")
            except Exception as e:
                logger.error(f"Error importing integration OAuth credentials: {e}")
                import traceback
                traceback.print_exc()
            
            # Import file storage providers
            logger.info("Processing file storage providers...")
            try:
                file_storage_providers = self._import_file_storage_providers(config, ecosystem_map, results)
                logger.info(f"File storage providers processed: {len(file_storage_providers) if file_storage_providers else 0}")
            except Exception as e:
                logger.error(f"Error importing file storage providers: {e}")
                import traceback
                traceback.print_exc()

            # Import outbound social-publishing accounts (Mastodon/X/LinkedIn/...)
            logger.info("Processing social-publishing accounts...")
            try:
                social_accounts = self._import_social_publishing_accounts(config, ecosystem_map, results)
                logger.info(f"Social-publishing accounts processed: {len(social_accounts) if social_accounts else 0}")
            except Exception as e:
                logger.error(f"Error importing social-publishing accounts: {e}")
                import traceback
                traceback.print_exc()

            # Import messaging-provider bot instances (Telegram/Twilio bindings)
            logger.info("Processing messaging-provider instances...")
            try:
                messaging_instances = self._import_messaging_provider_instances(config, ecosystem_map, results)
                logger.info(f"Messaging-provider instances processed: {len(messaging_instances) if messaging_instances else 0}")
            except Exception as e:
                logger.error(f"Error importing messaging-provider instances: {e}")
                import traceback
                traceback.print_exc()

            self.db.commit()
            logger.info(f"API key import completed: {len(results['imported'])} imported, {len(results['skipped'])} skipped")
            
        except Exception as e:
            logger.error(f"Error during API key import: {e}")
            self.db.rollback()
            results["errors"].append(str(e))
        
        return results

    def _ensure_system_ecosystems_have_core_provider_credentials(
        self,
        *,
        config: Dict[str, Any],
        ecosystem_map: Dict[str, int],
        results: Dict[str, List],
    ) -> None:
        """
        Ensure all system ecosystems have core provider credentials seeded.

        Context:
        - UnifiedCredentialService defaults to *not* cascading admin creds to non-admin ecosystems.
        - System ecosystems (admin + core platform ecosystems) should be seeded with the same
          functional integrations during reset.

        Behavior:
        - If a system ecosystem already has creds for a provider, do nothing.
        - Otherwise, copy from:
          1) ecosystems.<slug>.<provider_key> (preferred, explicit)
          2) global <provider>.api_key / global config (fallback)
        """
        try:
            from modules.models import Ecosystem
        except Exception:
            return

        try:
            from modules.seeding.seed_contracts import get_active_seed_contract
            launch_slugs = set(get_active_seed_contract().credential_replication_slugs)
        except Exception:
            launch_slugs = set()

        ecosystems = (
            self.db.query(Ecosystem)
            .filter(
                (Ecosystem.is_platform == True)  # noqa: E712
                | (Ecosystem.slug.in_(launch_slugs) if launch_slugs else False)
            )
            .all()
        )
        if not ecosystems:
            return

        # Build global fallback payloads (placeholders excluded)
        global_payloads = self._extract_global_provider_credentials(config)
        admin_svc = UnifiedCredentialService(self.db, ecosystem_map.get('admin', 1), allow_admin_fallback=False)
        seed_providers = [
            'openai', 'anthropic', 'gemini', 'huggingface', 'openrouter',
            'elevenlabs', 'deepgram', 'heygen', 'tavily', 'brave', 'ollama', 'twilio'
        ]
        for provider in seed_providers:
            if provider in global_payloads:
                continue
            try:
                admin_creds = admin_svc.get_provider_credentials(provider)
            except Exception:
                continue
            if not admin_creds.is_configured:
                continue
            if not admin_creds.api_key and not admin_creds.custom_endpoint and not admin_creds.custom_config:
                continue
            global_payloads[provider] = {
                "api_key": admin_creds.api_key,
                "custom_endpoint": admin_creds.custom_endpoint,
                "custom_config": admin_creds.custom_config or None,
            }
        if not global_payloads:
            # Nothing to seed
            return

        # Map ecosystem-scoped YAML keys -> provider ids (keep aligned with _import_ecosystem_api_keys)
        provider_keys = {
            "openai_api_key": "openai",
            "anthropic_api_key": "anthropic",
            "google_api_key": "gemini",  # Map google to gemini
            "gemini_api_key": "gemini",
            "huggingface_api_key": "huggingface",
            "openrouter_api_key": "openrouter",
            "elevenlabs_api_key": "elevenlabs",
            "deepgram_api_key": "deepgram",
            "heygen_api_key": "heygen",
            "tavily_api_key": "tavily",
            "brave_api_key": "brave",  # Brave search provider
            "ollama_endpoint": "ollama",  # endpoint-only
            "twilio_auth_token": "twilio",
        }

        for eco in ecosystems:
            if not eco or eco.id is None:
                continue

            # Per-provider check/copy (never overwrite)
            for provider, payload in global_payloads.items():
                # Check existing secret presence without relying on admin fallback.
                svc = UnifiedCredentialService(self.db, int(eco.id), allow_admin_fallback=False)
                try:
                    k_api = UnifiedCredentialService._api_key(provider, "api_key")
                    k_ep = UnifiedCredentialService._api_key(provider, "endpoint")
                    k_cfg = UnifiedCredentialService._api_key(provider, "config")
                    if (
                        svc.provider.get_secret(k_api) is not None
                        or svc.provider.get_secret(k_ep) is not None
                        or svc.provider.get_secret(k_cfg) is not None
                    ):
                        continue
                except Exception:
                    # If we can't reliably check, do not overwrite.
                    continue

                # Preferred: explicit ecosystem-specific keys in config/api_keys.yaml
                explicit_api_key: Optional[str] = None
                explicit_endpoint: Optional[str] = None
                explicit_config: Optional[Dict[str, Any]] = None
                try:
                    ecos_cfg = config.get("ecosystems") if isinstance(config, dict) else None
                    if isinstance(ecos_cfg, dict):
                        per = ecos_cfg.get(eco.slug)
                        if isinstance(per, dict):
                            # Find matching yaml key for this provider (reverse map)
                            for yaml_key, mapped_provider in provider_keys.items():
                                if mapped_provider != provider:
                                    continue
                                val = per.get(yaml_key)
                                if isinstance(val, str) and val and val != "placeholder":
                                    if provider == "ollama":
                                        explicit_endpoint = val
                                        explicit_api_key = ""  # endpoint-only
                                    else:
                                        explicit_api_key = val
                                    break
                            if provider == "deepgram":
                                dg_cfg = {}
                                if per.get("deepgram_project_id") and per["deepgram_project_id"] != "placeholder":
                                    dg_cfg["project_id"] = per["deepgram_project_id"]
                                if per.get("deepgram_base_url") and per["deepgram_base_url"] != "placeholder":
                                    dg_cfg["base_url"] = per["deepgram_base_url"]
                                    explicit_endpoint = per["deepgram_base_url"]
                                if isinstance(per.get("deepgram_defaults"), dict) and per["deepgram_defaults"]:
                                    dg_cfg["defaults"] = per["deepgram_defaults"]
                                if dg_cfg:
                                    explicit_config = dg_cfg
                except Exception:
                    explicit_api_key = None
                    explicit_endpoint = None
                    explicit_config = None

                api_key = explicit_api_key if explicit_api_key is not None else payload.get("api_key")
                endpoint = explicit_endpoint if explicit_endpoint is not None else payload.get("custom_endpoint")
                cfg = explicit_config if explicit_config is not None else payload.get("custom_config")

                # If api_key is None but we have an endpoint, treat as endpoint-only provider.
                if api_key is None and endpoint is not None:
                    api_key = ""
                if api_key is None and endpoint is None and not cfg:
                    results["skipped"].append(f"{provider} for ecosystem {eco.slug} (missing in api_keys.yaml)")
                    continue

                ok = svc.set_provider_api_key(
                    provider=provider,
                    api_key=api_key or "",
                    custom_endpoint=endpoint,
                    custom_config=cfg if isinstance(cfg, dict) else None,
                )
                try:
                    self._write_legacy_api_key(int(eco.id), provider, api_key or "", endpoint, cfg if isinstance(cfg, dict) else None)
                except Exception:
                    pass

                if ok:
                    results["imported"].append(f"{provider} -> ecosystem {eco.slug} (system ecosystem ensured)")
                    logger.info("Ensured %s credentials for system ecosystem %s", provider, eco.slug)
                else:
                    results["errors"].append(f"Failed to ensure {provider} for ecosystem {eco.slug}")
                    logger.warning("Failed to ensure %s credentials for system ecosystem %s", provider, eco.slug)

    def _extract_global_provider_credentials(self, config: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        """
        Extract provider credential payloads from config/api_keys.yaml using the same
        conventions as _import_global_api_keys (placeholders excluded).
        """
        providers = [
            'openai', 'anthropic', 'gemini', 'huggingface', 'openrouter',
            'elevenlabs', 'deepgram', 'heygen', 'tavily', 'brave', 'ollama', 'twilio'
        ]

        extracted: Dict[str, Dict[str, Any]] = {}
        for provider in providers:
            api_key: Optional[str] = None
            custom_endpoint: Optional[str] = None
            custom_config: Dict[str, Any] = {}

            # google -> gemini mapping
            if provider == 'gemini' and 'google' in config:
                if config['google'].get('api_key') and config['google']['api_key'] != 'placeholder':
                    api_key = config['google']['api_key']
            # ollama: endpoint only
            elif provider == 'ollama' and 'ollama' in config:
                if config['ollama'].get('base_url') and config['ollama']['base_url'] != 'placeholder':
                    custom_endpoint = config['ollama']['base_url']
                    api_key = ""  # Ollama doesn't use API key
            elif provider in config:
                if config[provider].get('api_key') and config[provider]['api_key'] != 'placeholder':
                    api_key = config[provider]['api_key']
                if config[provider].get('base_url') and config[provider]['base_url'] != 'placeholder':
                    custom_endpoint = config[provider]['base_url']

                # Provider-specific custom config (keep in sync with global import)
                if provider == 'deepgram':
                    dg_cfg = {}
                    if config[provider].get('project_id') and config[provider]['project_id'] != 'placeholder':
                        dg_cfg['project_id'] = config[provider]['project_id']
                    if config[provider].get('base_url') and config[provider]['base_url'] != 'placeholder':
                        dg_cfg['base_url'] = config[provider]['base_url']
                    if isinstance(config[provider].get('defaults'), dict) and config[provider]['defaults']:
                        dg_cfg['defaults'] = config[provider]['defaults']
                    if dg_cfg:
                        custom_config = dg_cfg

                if provider == 'twilio':
                    tw_cfg = {}
                    if config[provider].get('account_sid') and config[provider]['account_sid'] != 'placeholder':
                        tw_cfg['account_sid'] = config[provider]['account_sid']
                    if config[provider].get('api_key_sid') and config[provider]['api_key_sid'] != 'placeholder':
                        tw_cfg['api_key_sid'] = config[provider]['api_key_sid']
                    if config[provider].get('api_key_secret') and config[provider]['api_key_secret'] != 'placeholder':
                        tw_cfg['api_key_secret'] = config[provider]['api_key_secret']
                    if tw_cfg:
                        custom_config = tw_cfg

            if api_key is None and custom_endpoint is None:
                continue

            extracted[provider] = {
                "api_key": api_key if api_key is not None else None,
                "custom_endpoint": custom_endpoint,
                "custom_config": custom_config if custom_config else None,
            }

        return extracted

    def _replicate_admin_provider_credentials_to_all_ecosystems(
        self,
        *,
        config: Dict[str, Any],
        admin_ecosystem_id: int,
        ecosystem_map: Dict[str, int],
        results: Dict[str, List],
    ) -> None:
        """
        Copy admin's global provider credentials into all ecosystems (seed convenience).

        Policy:
        - Do NOT overwrite an ecosystem's provider credentials if it already has any
          of api_key/endpoint/config stored for that provider.
        - Ecosystem-specific keys in api_keys.yaml will still be imported afterwards and override.
        """
        try:
            from modules.models import Ecosystem
            from modules.services.credential_service import UnifiedCredentialService

            extracted = self._extract_global_provider_credentials(config)
            admin_svc = UnifiedCredentialService(self.db, admin_ecosystem_id, allow_admin_fallback=False)
            seed_providers = [
                'openai', 'anthropic', 'gemini', 'huggingface', 'openrouter',
                'elevenlabs', 'deepgram', 'heygen', 'tavily', 'brave', 'ollama', 'twilio'
            ]
            for provider in seed_providers:
                if provider in extracted:
                    continue
                try:
                    admin_creds = admin_svc.get_provider_credentials(provider)
                except Exception:
                    continue
                if not admin_creds.is_configured:
                    continue
                if not admin_creds.api_key and not admin_creds.custom_endpoint and not admin_creds.custom_config:
                    continue
                extracted[provider] = {
                    "api_key": admin_creds.api_key,
                    "custom_endpoint": admin_creds.custom_endpoint,
                    "custom_config": admin_creds.custom_config or None,
                }
            if not extracted:
                return

            ecosystems = self.db.query(Ecosystem).all()
            for eco in ecosystems:
                if not eco or eco.id is None:
                    continue
                if eco.id == admin_ecosystem_id:
                    continue

                svc = UnifiedCredentialService(self.db, eco.id)

                for provider, payload in extracted.items():
                    # Skip if ecosystem already has any credential stored for this provider.
                    try:
                        k_api = UnifiedCredentialService._api_key(provider, "api_key")
                        k_ep = UnifiedCredentialService._api_key(provider, "endpoint")
                        k_cfg = UnifiedCredentialService._api_key(provider, "config")
                        if (
                            svc.provider.get_secret(k_api) is not None
                            or svc.provider.get_secret(k_ep) is not None
                            or svc.provider.get_secret(k_cfg) is not None
                        ):
                            continue
                    except Exception:
                        # If we can't reliably check, do not overwrite.
                        continue

                    api_key = payload.get("api_key")
                    custom_endpoint = payload.get("custom_endpoint")
                    custom_config = payload.get("custom_config")

                    # If api_key is None but we have an endpoint, treat as endpoint-only provider.
                    if api_key is None and custom_endpoint is not None:
                        api_key = ""

                    ok = svc.set_provider_api_key(
                        provider=provider,
                        api_key=api_key or "",
                        custom_endpoint=custom_endpoint,
                        custom_config=custom_config if isinstance(custom_config, dict) else None,
                    )

                    # Back-compat: also write to legacy table.
                    try:
                        self._write_legacy_api_key(
                            eco.id,
                            provider,
                            api_key or "",
                            custom_endpoint,
                            custom_config if isinstance(custom_config, dict) else None,
                        )
                    except Exception:
                        pass

                    if ok:
                        results["imported"].append(f"{provider} -> ecosystem {eco.slug} (copied from admin)")
                    else:
                        results["errors"].append(f"Failed to copy {provider} to ecosystem {eco.slug}")
        except Exception as e:
            results["errors"].append(f"Failed to replicate admin credentials: {e}")
    
    def _import_global_api_keys(self, config: Dict[str, Any], ecosystem_id: int, results: Dict[str, List]) -> List[Dict[str, Any]]:
        """Import global API keys for the admin ecosystem using UnifiedCredentialService."""
        imported = []
        
        # Create credential service for admin ecosystem
        credential_service = UnifiedCredentialService(self.db, ecosystem_id)
        
        # Global provider keys
        # Note: Tavily and Brave are search providers (not LLM providers) but use the same API key system
        # Note: Ollama uses endpoint instead of api_key, handled specially below
        providers = ['openai', 'anthropic', 'gemini', 'huggingface', 'openrouter', 'elevenlabs', 'deepgram', 'heygen', 'tavily', 'brave', 'ollama', 'twilio']
        
        for provider in providers:
            api_key = None
            custom_endpoint = None
            custom_config = {}
            
            # Handle google -> gemini mapping
            if provider == 'gemini' and 'google' in config:
                if _seed_ok(config['google'].get('api_key')):
                    api_key = config['google']['api_key']
            # Handle ollama (uses base_url as endpoint, no api_key)
            elif provider == 'ollama' and 'ollama' in config:
                if config['ollama'].get('base_url') and config['ollama']['base_url'] != 'placeholder':
                    custom_endpoint = config['ollama']['base_url']
                    api_key = ""  # Ollama doesn't use API key
            elif provider in config:
                if _seed_ok(config[provider].get('api_key')):
                    api_key = config[provider]['api_key']
                    
                    # Extract custom configuration
                    if config[provider].get('base_url') and config[provider]['base_url'] != 'placeholder':
                        custom_endpoint = config[provider]['base_url']
                    
                    # Provider-specific custom config
                    if provider == 'deepgram':
                        dg_cfg = {}
                        if config[provider].get('project_id') and config[provider]['project_id'] != 'placeholder':
                            dg_cfg['project_id'] = config[provider]['project_id']
                        if config[provider].get('base_url') and config[provider]['base_url'] != 'placeholder':
                            dg_cfg['base_url'] = config[provider]['base_url']
                        if isinstance(config[provider].get('defaults'), dict) and config[provider]['defaults']:
                            dg_cfg['defaults'] = config[provider]['defaults']
                        if dg_cfg:
                            custom_config = dg_cfg
                        logger.info("[IMPORT] Deepgram global config detected: has_project_id=%s base_url=%s", 
                                   bool(dg_cfg.get('project_id')), dg_cfg.get('base_url'))
                    if provider == 'twilio':
                        tw_cfg = {}
                        if config[provider].get('account_sid') and config[provider]['account_sid'] != 'placeholder':
                            tw_cfg['account_sid'] = config[provider]['account_sid']
                        if config[provider].get('api_key_sid') and config[provider]['api_key_sid'] != 'placeholder':
                            tw_cfg['api_key_sid'] = config[provider]['api_key_sid']
                        if config[provider].get('api_key_secret') and config[provider]['api_key_secret'] != 'placeholder':
                            tw_cfg['api_key_secret'] = config[provider]['api_key_secret']
                        if tw_cfg:
                            custom_config = tw_cfg
            
            if not api_key and not custom_endpoint:
                # Skip placeholder or missing keys (except for providers like Ollama that use endpoint)
                continue
            
            # Store using UnifiedCredentialService
            success = credential_service.set_provider_api_key(
                provider=provider,
                api_key=api_key,
                custom_endpoint=custom_endpoint,
                custom_config=custom_config if custom_config else None
            )
            
            # Also write to EcosystemAPIKey for backward compatibility with existing code.
            # A provider seeded ONLY because of SEED_ALL_PROVIDERS (its value was the
            # literal "placeholder") is mirrored INERT (is_active=False): visible/
            # manageable in admin lists but not counted as live. is_provider_configured
            # already fail-closes on the "placeholder" value, so it's never routed to.
            seeded_placeholder = (api_key == 'placeholder')
            self._write_legacy_api_key(
                ecosystem_id, provider, api_key, custom_endpoint, custom_config,
                is_active=not seeded_placeholder,
            )
            
            if success:
                logger.info(f"Stored API key for {provider} in ecosystem {ecosystem_id} via unified secrets")
                imported.append({
                    'ecosystem_id': ecosystem_id,
                    'provider': provider,
                    'has_endpoint': custom_endpoint is not None,
                    'has_config': bool(custom_config)
                })
                results['imported'].append(f"{provider} -> ecosystem {ecosystem_id}")
            else:
                logger.error(f"Failed to store API key for {provider}")
                results['errors'].append(f"Failed to store {provider} for ecosystem {ecosystem_id}")
            
            # Ensure deepgram is present in provider_configs for the ecosystem
            try:
                if provider == 'deepgram':
                    eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                    if eco is not None:
                        settings = eco.settings or {}
                        pc = dict(settings.get('provider_configs', {}))
                        deepgram_cfg = pc.get('deepgram', {
                            'client_class': 'modules.providers.deepgram:Client',
                            'config_data': {},
                            'is_enabled': True,
                            'priority': 1
                        })
                        # Merge base_url from global custom_config if present
                        if custom_config and isinstance(custom_config, dict):
                            base_url = custom_config.get('base_url')
                            if base_url:
                                deepgram_cfg.setdefault('config_data', {})['base_url'] = base_url
                        pc['deepgram'] = deepgram_cfg
                        settings['provider_configs'] = pc
                        eco.settings = settings
                        logger.info("Ensured provider_configs contains deepgram for ecosystem %s", ecosystem_id)
            except Exception as e:
                logger.warning(f"Failed to ensure provider_configs for deepgram: {e}")

        # Import OpenRouter webhook token (for broadcast telemetry authorization)
        # This is stored as a system-level credential since it's not a per-ecosystem credential
        if 'openrouter' in config and isinstance(config['openrouter'], dict):
            webhook_token = config['openrouter'].get('webhook_token')
            if webhook_token and webhook_token != 'placeholder':
                try:
                    # Store as api:openrouter:webhook_token for consistency with provider pattern
                    token_key = credential_service._api_key('openrouter', 'webhook_token')
                    credential_service.provider.store_secret(token_key, webhook_token)
                    logger.info("Stored OpenRouter webhook_token for ecosystem %s", ecosystem_id)
                    imported.append({
                        'ecosystem_id': ecosystem_id,
                        'provider': 'openrouter',
                        'credential_type': 'webhook_token',
                    })
                    results['imported'].append(f"openrouter:webhook_token -> ecosystem {ecosystem_id}")
                except Exception as e:
                    logger.warning(f"Failed to store OpenRouter webhook_token: {e}")
                    results['errors'].append(f"Failed to store openrouter:webhook_token: {e}")

        return imported
    
    def _import_ecosystem_api_keys(self, config: Dict[str, Any], ecosystem_map: Dict[str, int], results: Dict[str, List]) -> List[Dict[str, Any]]:
        """Import ecosystem-specific API keys using UnifiedCredentialService.

        Sources (in priority order):
        1. Per-ecosystem file: imports/packages/platform/ecosystems/{slug}/api_keys.yaml
        2. Legacy: ecosystems: section in config/api_keys.yaml

        Per-ecosystem files take precedence when they exist.
        """
        imported = []

        # Build a combined map of ecosystem keys from all sources
        all_ecosystem_keys: Dict[str, Dict[str, Any]] = {}

        # 1. Load from legacy ecosystems: section (lowest priority)
        if 'ecosystems' in config and isinstance(config['ecosystems'], dict):
            for slug, keys in config['ecosystems'].items():
                if isinstance(keys, dict):
                    canonical_slug = normalize_ecosystem_slug(slug)
                    merged = dict(keys)
                    merged.setdefault("_source_slug", slug)
                    if canonical_slug in all_ecosystem_keys:
                        all_ecosystem_keys[canonical_slug].update(merged)
                    else:
                        all_ecosystem_keys[canonical_slug] = merged

        # 2. Load from per-ecosystem files (highest priority - overrides legacy)
        for ecosystem_slug in ecosystem_map.keys():
            eco_keys = self._load_ecosystem_api_keys_from_imports(ecosystem_slug)
            if eco_keys:
                if ecosystem_slug in all_ecosystem_keys:
                    # Merge: per-ecosystem file overrides legacy
                    all_ecosystem_keys[ecosystem_slug].update(eco_keys)
                    logger.info(f"Merged API keys from imports file for ecosystem {ecosystem_slug}")
                else:
                    all_ecosystem_keys[ecosystem_slug] = eco_keys

        # Track where keys came from for diagnostics
        results.setdefault("diagnostics", {})
        results["diagnostics"]["ecosystem_key_sources"] = {}
        for slug in all_ecosystem_keys:
            imports_path = self.ECOSYSTEM_IMPORTS_PATH / slug / "api_keys.yaml"
            has_imports_file = imports_path.exists()
            has_legacy = False
            if 'ecosystems' in config and isinstance(config.get('ecosystems'), dict):
                for candidate_slug in config['ecosystems'].keys():
                    if normalize_ecosystem_slug(candidate_slug) == slug:
                        has_legacy = True
                        break
            if has_imports_file and has_legacy:
                results["diagnostics"]["ecosystem_key_sources"][slug] = "imports+legacy_merged"
            elif has_imports_file:
                results["diagnostics"]["ecosystem_key_sources"][slug] = "imports"
            else:
                results["diagnostics"]["ecosystem_key_sources"][slug] = "legacy"

        if not all_ecosystem_keys:
            return imported

        for ecosystem_slug, keys in all_ecosystem_keys.items():
            if ecosystem_slug not in ecosystem_map:
                logger.warning(f"Ecosystem '{ecosystem_slug}' not found in database")
                continue
            
            ecosystem_id = ecosystem_map[ecosystem_slug]
            
            # Create credential service for this ecosystem
            credential_service = UnifiedCredentialService(self.db, ecosystem_id)
            
            # Ecosystem-specific provider keys
            provider_keys = {
                'openai_api_key': 'openai',
                'anthropic_api_key': 'anthropic',
                'google_api_key': 'gemini',  # Map google to gemini
                'gemini_api_key': 'gemini',
                'huggingface_api_key': 'huggingface',
                'openrouter_api_key': 'openrouter',
                'elevenlabs_api_key': 'elevenlabs',
                'deepgram_api_key': 'deepgram',
                'heygen_api_key': 'heygen',  # HeyGen API key for video generation
                'tavily_api_key': 'tavily',  # Tavily search provider
                'brave_api_key': 'brave',  # Brave search provider
                'ollama_endpoint': 'ollama',  # Ollama endpoint configuration
                'twilio_auth_token': 'twilio',  # Twilio Auth Token (used for webhook validation; also works for REST)
            }
            
            for key_name, provider in provider_keys.items():
                if key_name in keys and keys[key_name] and keys[key_name] != 'placeholder':
                    api_key = None
                    custom_endpoint = None
                    custom_config = {}
                    
                    # Special handling for Ollama (endpoint configuration, no API key)
                    if provider == 'ollama':
                        # Ollama uses endpoint, not API key
                        custom_endpoint = keys[key_name]
                        api_key = ""  # Empty string as placeholder
                    else:
                        api_key = keys[key_name]
                        
                        # Attach Deepgram custom configuration if provided per-ecosystem
                        if provider == 'deepgram':
                            dg_cfg = {}
                            if keys.get('deepgram_project_id') and keys['deepgram_project_id'] != 'placeholder':
                                dg_cfg['project_id'] = keys['deepgram_project_id']
                            if keys.get('deepgram_base_url') and keys['deepgram_base_url'] != 'placeholder':
                                dg_cfg['base_url'] = keys['deepgram_base_url']
                                custom_endpoint = keys['deepgram_base_url']
                            if isinstance(keys.get('deepgram_defaults'), dict) and keys['deepgram_defaults']:
                                dg_cfg['defaults'] = keys['deepgram_defaults']
                            if dg_cfg:
                                custom_config = dg_cfg

                        # Attach Twilio custom configuration if provided per-ecosystem
                        if provider == 'twilio':
                            tw_cfg = {}
                            if keys.get('twilio_account_sid') and keys['twilio_account_sid'] != 'placeholder':
                                tw_cfg['account_sid'] = keys['twilio_account_sid']
                            if keys.get('twilio_api_key_sid') and keys['twilio_api_key_sid'] != 'placeholder':
                                tw_cfg['api_key_sid'] = keys['twilio_api_key_sid']
                            if keys.get('twilio_api_key_secret') and keys['twilio_api_key_secret'] != 'placeholder':
                                tw_cfg['api_key_secret'] = keys['twilio_api_key_secret']
                            if tw_cfg:
                                custom_config = tw_cfg
                    
                    # Store using UnifiedCredentialService
                    success = credential_service.set_provider_api_key(
                        provider=provider,
                        api_key=api_key,
                        custom_endpoint=custom_endpoint,
                        custom_config=custom_config if custom_config else None
                    )
                    
                    # Also write to EcosystemAPIKey for backward compatibility
                    self._write_legacy_api_key(ecosystem_id, provider, api_key, custom_endpoint, custom_config)
                    
                    if success:
                        logger.info(f"Stored {provider} credentials for ecosystem {ecosystem_slug}")
                        imported.append({
                            'ecosystem_id': ecosystem_id,
                            'provider': provider,
                            'has_endpoint': custom_endpoint is not None,
                            'has_config': bool(custom_config)
                        })
                        results["imported"].append(f"{provider} for ecosystem {ecosystem_slug}")
                    else:
                        logger.error(f"Failed to store {provider} for ecosystem {ecosystem_slug}")
                        results["errors"].append(f"Failed to store {provider} for ecosystem {ecosystem_slug}")
                    
                    # Ensure provider_configs contains deepgram so UI/settings can resolve it
                    try:
                        if provider == 'deepgram':
                            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                            if eco is not None:
                                settings = eco.settings or {}
                                pc = dict(settings.get('provider_configs', {}))
                                deepgram_cfg = pc.get('deepgram', {
                                    'client_class': 'modules.providers.deepgram:Client',
                                    'config_data': {},
                                    'is_enabled': True,
                                    'priority': 1
                                })
                                # Merge base_url from per-ecosystem custom config if present
                                if custom_config and isinstance(custom_config, dict):
                                    base_url = custom_config.get('base_url')
                                    if base_url:
                                        deepgram_cfg.setdefault('config_data', {})['base_url'] = base_url
                                pc['deepgram'] = deepgram_cfg
                                settings['provider_configs'] = pc
                                eco.settings = settings
                                logger.info("Ensured provider_configs contains deepgram for ecosystem %s (base_url=%s)", 
                                           ecosystem_slug, deepgram_cfg.get('config_data', {}).get('base_url'))
                    except Exception as e:
                        logger.warning(f"Failed to ensure provider_configs for deepgram in {ecosystem_slug}: {e}")
                else:
                    results["skipped"].append(f"{provider} for {ecosystem_slug} (placeholder or missing)")
        
        return imported

    def _import_tool_api_keys(self, config: Dict[str, Any], ecosystem_map: Dict[str, int], results: Dict[str, List]) -> List[Dict[str, Any]]:
        """Import tool API keys using UnifiedCredentialService.
        
        NOTE: Tavily was moved to provider keys as it's a search provider.
        This section is kept for future tool-specific API keys that aren't general providers.
        """
        imported = []
        
        logger.info("Starting tool API key import...")
        
        if 'ecosystems' not in config:
            logger.warning("No ecosystems section in config")
            return imported
        
        # Define tool API key mappings
        # Note: Tavily moved to provider keys - this dict is for tool-specific keys only
        tool_api_keys = {
            # 'tool_key_name': 'tool_name'
            # Example: 'jina_api_key': 'jina'
        }
        
        logger.info(f"Processing {len(config['ecosystems'])} ecosystems for tool API keys")
        
        for ecosystem_slug, keys in config['ecosystems'].items():
            if ecosystem_slug not in ecosystem_map:
                logger.warning(f"Ecosystem '{ecosystem_slug}' not found in database")
                continue
            
            ecosystem_id = ecosystem_map[ecosystem_slug]
            logger.info(f"Processing ecosystem {ecosystem_slug} (ID: {ecosystem_id})")
            
            # Create credential service for this ecosystem
            credential_service = UnifiedCredentialService(self.db, ecosystem_id)
            
            for key_name, tool_name in tool_api_keys.items():
                logger.info(f"Checking {key_name} for {tool_name} in {ecosystem_slug}")
                
                if key_name in keys and keys[key_name] and keys[key_name] != 'placeholder':
                    logger.info(f"Found valid {key_name} for {ecosystem_slug}")
                    
                    # Store using UnifiedCredentialService
                    success = credential_service.set_tool_api_key(
                        tool_name=tool_name,
                        api_key=keys[key_name]
                    )
                    
                    if success:
                        logger.info(f"Stored {tool_name} API key for ecosystem {ecosystem_slug}")
                        imported.append({
                            'ecosystem_id': ecosystem_id,
                            'tool_name': tool_name
                        })
                        results["imported"].append(f"{tool_name} for ecosystem {ecosystem_slug}")
                    else:
                        logger.error(f"Failed to store {tool_name} for ecosystem {ecosystem_slug}")
                        results["errors"].append(f"Failed to store {tool_name} for ecosystem {ecosystem_slug}")
                else:
                    logger.info(f"Skipping {key_name} for {ecosystem_slug} (placeholder or missing)")
                    results["skipped"].append(f"{tool_name} for {ecosystem_slug} (placeholder or missing)")
        
        logger.info(f"Tool API key import completed: {len(imported)} imported")
        return imported

    def _import_integration_oauth_credentials(self, config: Dict[str, Any], ecosystem_map: Dict[str, int], results: Dict[str, List]) -> List[Dict[str, Any]]:
        """Import integration OAuth credentials for calendar and project providers.

        This imports client_id/client_secret pairs needed for OAuth flows, plus
        any pre-authorized access/refresh tokens for "works from seed" functionality.

        Supported integrations:
        - google_calendar: Google Calendar OAuth
        - outlook_calendar: Microsoft Outlook OAuth
        - linear: Linear OAuth
        - jira: Jira OAuth
        - github_issues: GitHub OAuth
        """
        imported = []

        logger.info("Starting integration OAuth credential import...")

        # Integration configurations at root level. OAuth client credentials can be
        # shared across related surfaces (for example the same Google OAuth app can
        # authorize both calendar and mail) while token import stays provider-specific.
        integration_configs = {
            'google_calendar': {
                'provider_type': 'calendar',
                'provider_name': 'google_calendar',
                'config_keys': ['google_calendar'],
                'token_config_key': 'google_calendar',
            },
            'google_mail': {
                'provider_type': 'email',
                'provider_name': 'google_mail',
                'config_keys': ['google_mail', 'google_calendar'],
                'token_config_key': 'google_mail',
            },
            'outlook_calendar': {
                'provider_type': 'calendar',
                'provider_name': 'microsoft_outlook',
                'config_keys': ['outlook_calendar'],
                'token_config_key': 'outlook_calendar',
            },
            'microsoft_mail': {
                'provider_type': 'email',
                'provider_name': 'microsoft_mail',
                'config_keys': ['microsoft_mail', 'outlook_calendar'],
                'token_config_key': 'microsoft_mail',
            },
            'linear': {
                'provider_type': 'project',
                'provider_name': 'linear',
                'config_keys': ['linear'],
                'token_config_key': 'linear',
            },
            'jira': {
                'provider_type': 'project',
                'provider_name': 'jira',
                'config_keys': ['jira'],
                'token_config_key': 'jira',
            },
            'github_issues': {
                'provider_type': 'project',
                'provider_name': 'github_issues',
                'config_keys': ['github_issues'],
                'token_config_key': 'github_issues',
            },
        }

        admin_ecosystem_id = ecosystem_map.get('admin', 1)
        credential_service = UnifiedCredentialService(self.db, admin_ecosystem_id)

        for integration_key, integration_info in integration_configs.items():
            config_keys = integration_info.get('config_keys') or [integration_key]
            source_config_key = next(
                (
                    candidate
                    for candidate in config_keys
                    if candidate in config and isinstance(config[candidate], dict)
                ),
                None,
            )
            if source_config_key is None:
                continue

            integration_config = config[source_config_key]
            provider_name = integration_info['provider_name']
            provider_type = integration_info['provider_type']
            token_config_key = integration_info.get('token_config_key', integration_key)
            token_config = config.get(token_config_key, {})
            if not isinstance(token_config, dict):
                token_config = {}

            # Store client credentials (required for OAuth flows)
            client_id = integration_config.get('client_id')
            client_secret = integration_config.get('client_secret')

            if client_id and client_id != 'placeholder' and client_secret and client_secret != 'placeholder':
                # Store client_id and client_secret for the integration
                client_id_key = f"integration:{provider_name}:client_id"
                client_secret_key = f"integration:{provider_name}:client_secret"

                success_id = credential_service.provider.store_secret(
                    key=client_id_key,
                    value=client_id,
                    metadata={"integration": provider_name, "credential_type": "client_id"},
                )
                success_secret = credential_service.provider.store_secret(
                    key=client_secret_key,
                    value=client_secret,
                    metadata={"integration": provider_name, "credential_type": "client_secret"},
                )

                if success_id and success_secret:
                    logger.info(
                        "Stored OAuth client credentials for %s from %s",
                        provider_name,
                        source_config_key,
                    )
                    imported.append({
                        'integration': provider_name,
                        'provider_type': provider_type,
                        'credentials': 'client',
                    })
                    results['imported'].append(f"{provider_name} OAuth client credentials")
                else:
                    results['errors'].append(f"Failed to store {provider_name} OAuth client credentials")
            else:
                results['skipped'].append(f"{provider_name} OAuth client (placeholder or missing)")

            # Store pre-authorized tokens if provided (optional - for "works from seed")
            access_token = token_config.get('access_token')
            refresh_token = token_config.get('refresh_token')

            if access_token and access_token != 'placeholder':
                # Check if we should create a provider record with these tokens
                # This enables "works from seed" for users who manually obtained tokens

                # Store tokens using the standard OAuth token format
                # Key format: oauth:{provider_name}:provider_seed
                token_key = f"{provider_name}:provider_seed"

                from datetime import timedelta
                expires_at = datetime.now(timezone.utc) + timedelta(hours=1)  # Default expiry

                success = credential_service.store_oauth_tokens(
                    provider=token_key,
                    access_token=access_token,
                    refresh_token=refresh_token,
                    expires_at=expires_at,
                    scope=",".join(token_config.get('scopes', [])) if token_config.get('scopes') else None,
                )

                if success:
                    logger.info(f"Stored pre-authorized OAuth tokens for {provider_name}")
                    imported.append({
                        'integration': provider_name,
                        'provider_type': provider_type,
                        'credentials': 'tokens',
                    })
                    results['imported'].append(f"{provider_name} pre-authorized tokens")
                else:
                    results['errors'].append(f"Failed to store {provider_name} pre-authorized tokens")

            # Store additional configuration (e.g., Jira cloud_id, site_url)
            extra_config = {}
            if integration_key == 'jira':
                if integration_config.get('cloud_id') and integration_config['cloud_id'] != 'placeholder':
                    extra_config['cloud_id'] = integration_config['cloud_id']
                if integration_config.get('site_url') and integration_config['site_url'] != 'placeholder':
                    extra_config['site_url'] = integration_config['site_url']
            elif provider_name in {'microsoft_outlook', 'microsoft_mail'}:
                if integration_config.get('tenant_id') and integration_config['tenant_id'] != 'placeholder':
                    extra_config['tenant_id'] = integration_config['tenant_id']
            elif integration_key == 'github_issues':
                if integration_config.get('default_owner') and integration_config['default_owner'] != 'placeholder':
                    extra_config['default_owner'] = integration_config['default_owner']
                if integration_config.get('default_repo') and integration_config['default_repo'] != 'placeholder':
                    extra_config['default_repo'] = integration_config['default_repo']

            if extra_config:
                import json
                config_key_name = f"integration:{provider_name}:config"
                success = credential_service.provider.store_secret(
                    key=config_key_name,
                    value=json.dumps(extra_config),
                    metadata={"integration": provider_name, "credential_type": "config"},
                )
                if success:
                    logger.info(f"Stored extra config for {provider_name}: {list(extra_config.keys())}")

        logger.info(f"Integration OAuth credential import completed: {len(imported)} imported")
        return imported

    def _import_file_storage_providers(self, config: Dict[str, Any], ecosystem_map: Dict[str, int], results: Dict[str, List]) -> List[Dict[str, Any]]:
        """Import file storage provider configurations into FileStorageProvider table.
        
        Note: File storage providers are not secrets - they remain in their own table.
        """
        imported = []
        
        logger.info("Starting file storage provider import...")
        
        if 'file_storage' not in config:
            logger.warning("No file_storage section in config")
            return imported
        
        if 'ecosystems' not in config:
            logger.warning("No ecosystems section in config")
            return imported
        
        logger.info(f"Processing {len(config['ecosystems'])} ecosystems for file storage providers")
        
        env_default_provider = os.environ.get("DEFAULT_STORAGE_PROVIDER", "").strip()

        for raw_ecosystem_slug, keys in config['ecosystems'].items():
            ecosystem_slug = normalize_ecosystem_slug(raw_ecosystem_slug)
            if ecosystem_slug not in ecosystem_map:
                logger.warning(f"Ecosystem '{raw_ecosystem_slug}' not found in database")
                continue
            
            ecosystem_id = ecosystem_map[ecosystem_slug]
            logger.info(f"Processing ecosystem {ecosystem_slug} (ID: {ecosystem_id})")
            
            # Check if ecosystem has file storage configuration
            if 'file_storage' not in keys:
                logger.info(f"No file storage config for ecosystem {ecosystem_slug}")
                continue
            
            file_storage_config = keys['file_storage']
            default_provider = file_storage_config.get('default_provider', 'local')
            available_providers = file_storage_config.get('providers') or file_storage_config.get('available_providers') or ['local']
            provider_overrides = file_storage_config.get('provider_overrides', {}) if isinstance(file_storage_config.get('provider_overrides'), dict) else {}
            if env_default_provider and env_default_provider in available_providers:
                default_provider = env_default_provider
            
            logger.info(f"Ecosystem {ecosystem_slug}: default={default_provider}, available={available_providers}")
            
            # Import each available provider
            for provider_name in available_providers:
                if provider_name not in config['file_storage']:
                    logger.warning(f"Provider {provider_name} not found in file_storage config")
                    continue
                
                provider_config = dict(config['file_storage'][provider_name])
                connection_config = dict(provider_config.get('connection_config', {}))
                override = provider_overrides.get(provider_name, {})
                if not isinstance(override, dict):
                    override = {}
                override_connection = override.get('connection_config', {}) if isinstance(override.get('connection_config'), dict) else {}
                connection_config.update(override_connection)
                provider_config.update({k: v for k, v in override.items() if k != 'connection_config'})
                provider_config['connection_config'] = connection_config
                for metadata_key in ('data_plane', 'surface_scope', 'storage_prefix'):
                    if metadata_key in file_storage_config:
                        provider_config[metadata_key] = file_storage_config[metadata_key]
                if provider_name == "local":
                    ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                    isolation_profile = get_provider_isolation_profile(ecosystem, ecosystem_id=ecosystem_id)
                    provider_config["storage_path"] = build_local_storage_path(isolation_profile)
                    provider_config["data_plane"] = isolation_profile.data_plane
                    provider_config["surface_scope"] = isolation_profile.surface
                    provider_config["storage_prefix"] = isolation_profile.storage_prefix
                    provider_config["ecosystem_slug"] = isolation_profile.slug
                    provider_config.pop("base_path", None)

                if not provider_config.get('enabled', False):
                    logger.info(f"Provider {provider_name} is disabled for ecosystem {ecosystem_slug}")
                    continue
                
                # Check if provider config already exists
                existing_config = self.db.query(FileStorageProvider).filter_by(
                    ecosystem_id=ecosystem_id,
                    provider_name=provider_name
                ).first()
                
                if existing_config:
                    # Update existing config
                    existing_config.is_active = True
                    existing_config.is_default = (provider_name == default_provider)
                    existing_config.provider_config = provider_config
                    existing_config.updated_at = datetime.now(timezone.utc)
                    logger.info(f"Updated {provider_name} config for ecosystem {ecosystem_slug}")
                else:
                    # Create new provider config
                    storage_provider = FileStorageProvider(
                        ecosystem_id=ecosystem_id,
                        provider_name=provider_name,
                        is_active=True,
                        is_default=(provider_name == default_provider),
                        provider_config=provider_config,
                        created_at=datetime.now(timezone.utc),
                        updated_at=datetime.now(timezone.utc)
                    )
                    self.db.add(storage_provider)
                    logger.info(f"Created {provider_name} config for ecosystem {ecosystem_slug}")
                
                imported.append({
                    'ecosystem_id': ecosystem_id,
                    'provider_name': provider_name,
                    'is_default': (provider_name == default_provider),
                    'config': provider_config
                })
                results["imported"].append(f"{provider_name} storage provider for ecosystem {ecosystem_slug}")
        
        logger.info(f"File storage provider import completed: {len(imported)} imported")
        return imported

    def _import_social_publishing_accounts(self, config: Dict[str, Any], ecosystem_map: Dict[str, int], results: Dict[str, List]) -> List[Dict[str, Any]]:
        """Import outbound social-publishing accounts (Mastodon/X/LinkedIn/...).

        Reads ``config['social_publishing']['accounts']`` and, per account:
          1. stores the access token in the encrypted UnifiedCredentialService
             store under the exact key the factory reads back
             (``social:{provider}`` or ``social:{provider}:agent:{id}``), and
          2. creates/updates the ``SocialPublishingAccount`` row with non-secret
             config only (instance_url/handle) — the token never lands in the
             row's ``provider_config`` JSONB.

        This is what makes a connected social account "work from seed": after a
        `lf reset` the row + token are re-created so ``syndicate_post`` can
        publish without re-connecting. Accounts whose ``access_token`` is
        missing or ``placeholder`` are skipped.
        """
        imported: List[Dict[str, Any]] = []

        section = config.get('social_publishing')
        if not isinstance(section, dict):
            return imported
        accounts = section.get('accounts')
        if not isinstance(accounts, list) or not accounts:
            return imported

        from modules.models import SocialPublishingAccount

        logger.info("Processing %d social-publishing account(s)...", len(accounts))

        for entry in accounts:
            if not isinstance(entry, dict):
                continue
            provider_name = str(entry.get('provider') or '').strip().lower()
            if not provider_name:
                results['skipped'].append("social account missing provider")
                continue

            raw_slug = entry.get('ecosystem', 'admin')
            ecosystem_slug = normalize_ecosystem_slug(str(raw_slug))
            if ecosystem_slug not in ecosystem_map:
                logger.warning("Social account ecosystem '%s' not found; skipping", raw_slug)
                results['skipped'].append(f"social {provider_name} (ecosystem '{raw_slug}' not found)")
                continue
            ecosystem_id = ecosystem_map[ecosystem_slug]

            access_token = entry.get('access_token')
            if not access_token or access_token == 'placeholder':
                results['skipped'].append(
                    f"social {provider_name} for {ecosystem_slug} (token placeholder/missing)"
                )
                continue

            agent_id = entry.get('agent_id')
            try:
                agent_id = int(agent_id) if agent_id is not None else None
            except (TypeError, ValueError):
                agent_id = None

            # Non-secret provider config only — the token is stored separately,
            # encrypted, never in this JSONB blob.
            provider_config = {
                k: v for k, v in entry.items()
                if k in ('instance_url', 'handle', 'base_url', 'page_id') and v
            }

            # 1) Store the token under the factory's credential key.
            credential_key = f"social:{provider_name}"
            if agent_id is not None:
                credential_key = f"social:{provider_name}:agent:{agent_id}"
            scopes = entry.get('scopes')
            if isinstance(scopes, (list, tuple)):
                scopes = ",".join(str(s) for s in scopes)
            try:
                cred_svc = UnifiedCredentialService(self.db, ecosystem_id)
                stored = cred_svc.store_oauth_tokens(
                    provider=credential_key,
                    access_token=str(access_token),
                    scope=str(scopes) if scopes else None,
                )
            except Exception as e:
                logger.error("Failed to store social token for %s/%s: %s", provider_name, ecosystem_slug, e)
                results['errors'].append(f"social {provider_name} token store failed: {e}")
                continue
            if not stored:
                results['errors'].append(f"social {provider_name} token store returned false")
                continue

            # 2) Create/update the connected-account row.
            query = self.db.query(SocialPublishingAccount).filter_by(
                ecosystem_id=ecosystem_id, provider_name=provider_name,
            )
            if agent_id is not None:
                query = query.filter(SocialPublishingAccount.agent_id == agent_id)
            else:
                query = query.filter(SocialPublishingAccount.agent_id.is_(None))
            existing = query.first()

            display_name = entry.get('display_name') or entry.get('handle')
            is_default = bool(entry.get('is_default', True))
            if existing:
                existing.provider_config = provider_config
                existing.display_name = display_name
                existing.is_active = True
                existing.is_default = is_default
                existing.oauth_status = 'not_required'
                existing.verification_status = 'verified'
                existing.updated_at = datetime.now(timezone.utc)
                acct_id = existing.id
                action = 'updated'
            else:
                row = SocialPublishingAccount(
                    ecosystem_id=ecosystem_id,
                    agent_id=agent_id,
                    provider_name=provider_name,
                    display_name=display_name,
                    provider_config=provider_config,
                    is_default=is_default,
                    is_active=True,
                    oauth_status='not_required',
                    verification_status='verified',
                )
                self.db.add(row)
                self.db.flush()
                acct_id = row.id
                action = 'created'

            imported.append({
                'ecosystem_id': ecosystem_id,
                'provider_name': provider_name,
                'account_id': acct_id,
            })
            results['imported'].append(f"social {provider_name} account for {ecosystem_slug} ({action})")

        logger.info("Social-publishing account import completed: %d imported", len(imported))
        return imported

    def _import_messaging_provider_instances(self, config: Dict[str, Any], ecosystem_map: Dict[str, int], results: Dict[str, List]) -> List[Dict[str, Any]]:
        """Seed messaging-provider (Telegram/Twilio) bot instances from config.

        Reads ``config['messaging']['instances']`` and, per instance:
          1. persists secret fields (bot/auth token) into the encrypted
             ``secrets_ref`` store via ``persist_messaging_secrets`` (never
             plaintext in the row's config JSONB), and
          2. creates/updates the ``CommsProviderInstance`` row + its catch-all
             ``AgentMessagingBinding`` (the responder agent inbound routes to).

        This makes a bound bot "work from seed": a ``CommsProviderInstance`` is
        otherwise only ever created at runtime through the API, so a reset drops
        both the row and the token and the bot goes dark until re-bound. Here it
        is re-created on every reset. Non-secret settings (twilio account_sid,
        whatsapp number, ...) stay in config; the inbound poll offset cursor is
        preserved across updates. Instances with a placeholder/missing token are
        skipped. State is set optimistically to ``healthy`` (the periodic health
        check re-validates); polling uses getUpdates and no network call is made
        at seed time, so seeding stays offline-safe.
        """
        imported: List[Dict[str, Any]] = []

        section = config.get('messaging')
        if not isinstance(section, dict):
            return imported
        instances = section.get('instances')
        if not isinstance(instances, list) or not instances:
            return imported

        from modules.models import CommsProviderInstance, Agent, AgentMessagingBinding
        from modules.services.messaging_provider_runtime import persist_messaging_secrets

        # channel -> canonical provider_name. Mirror of _SUPPORTED_CHANNELS in
        # modules/api/messaging_providers.py — keep in sync if channels change.
        _CHANNEL_PROVIDER = {
            'telegram': 'telegram',
            'whatsapp': 'twilio_whatsapp',
            'rcs': 'twilio_rcs',
        }

        logger.info("Processing %d messaging-provider instance(s)...", len(instances))

        for entry in instances:
            if not isinstance(entry, dict):
                continue
            channel = str(entry.get('channel') or '').strip().lower()
            if not channel:
                results['skipped'].append("messaging instance missing channel")
                continue
            provider_name = str(
                entry.get('provider') or entry.get('provider_name')
                or _CHANNEL_PROVIDER.get(channel) or channel
            ).strip().lower()

            raw_slug = entry.get('ecosystem', 'admin')
            ecosystem_slug = normalize_ecosystem_slug(str(raw_slug))
            if ecosystem_slug not in ecosystem_map:
                logger.warning("Messaging instance ecosystem '%s' not found; skipping", raw_slug)
                results['skipped'].append(f"messaging {channel} (ecosystem '{raw_slug}' not found)")
                continue
            ecosystem_id = ecosystem_map[ecosystem_slug]

            incoming = dict(entry.get('config') or {})
            # An all-placeholder/empty config means "not configured" — skip so
            # the template ships inert.
            has_secret = any(
                v and v != 'placeholder'
                for k, v in incoming.items()
                if str(k).endswith(('_token', '_secret', '_key'))
            )
            if not incoming or not has_secret:
                results['skipped'].append(
                    f"messaging {channel} for {ecosystem_slug} (token placeholder/missing)"
                )
                continue

            secrets_ref = f"comms:{channel}:{provider_name}"
            enabled = bool(entry.get('enabled', True))

            existing = self.db.query(CommsProviderInstance).filter_by(
                ecosystem_id=ecosystem_id, channel=channel, provider_name=provider_name,
            ).first()

            if existing is not None:
                # Preserve internal bookkeeping (e.g. the _inbound_offset cursor).
                preserved = {k: v for k, v in (existing.config or {}).items() if str(k).startswith('_')}
                merged = {**incoming, **preserved}
                existing.config = persist_messaging_secrets(
                    self.db, ecosystem_id, provider_name=provider_name,
                    secrets_ref=secrets_ref, config=merged,
                )
                existing.secrets_ref = secrets_ref
                existing.is_active = enabled
                if existing.state in (None, "", "pending"):
                    existing.state = "healthy"
                inst = existing
                action = "updated"
            else:
                sanitized = persist_messaging_secrets(
                    self.db, ecosystem_id, provider_name=provider_name,
                    secrets_ref=secrets_ref, config=incoming,
                )
                inst = CommsProviderInstance(
                    ecosystem_id=ecosystem_id, channel=channel, provider_name=provider_name,
                    config=sanitized, secrets_ref=secrets_ref, state="healthy",
                    is_active=enabled, available_capabilities=[], declared_capabilities=[],
                )
                self.db.add(inst)
                self.db.flush()
                action = "created"

            # Bind the responder agent (catch-all channel_address=None) — the
            # same binding _set_responder creates in the messaging API.
            responder_id = entry.get('responder_agent_id')
            agent = None
            if responder_id is not None:
                try:
                    agent = self.db.query(Agent).filter_by(
                        id=int(responder_id), ecosystem_id=ecosystem_id,
                    ).first()
                except (TypeError, ValueError):
                    agent = None
            if agent is None:
                agent = self.db.query(Agent).filter_by(
                    ecosystem_id=ecosystem_id,
                ).order_by(Agent.id).first()
            if agent is not None:
                binding = self.db.query(AgentMessagingBinding).filter(
                    AgentMessagingBinding.comms_provider_instance_id == inst.id,
                    AgentMessagingBinding.channel_address.is_(None),
                ).first()
                if binding is not None:
                    binding.agent_id = int(agent.id)
                    binding.is_primary = True
                    binding.can_read = True
                    binding.can_post = True
                    binding.can_reply = True
                else:
                    self.db.add(AgentMessagingBinding(
                        comms_provider_instance_id=int(inst.id), agent_id=int(agent.id),
                        channel_address=None, is_primary=True,
                        can_read=True, can_post=True, can_reply=True,
                    ))

            imported.append({
                'ecosystem_id': ecosystem_id, 'channel': channel,
                'provider_name': provider_name, 'instance_id': int(inst.id),
            })
            results['imported'].append(f"messaging {channel} instance for {ecosystem_slug} ({action})")

        logger.info("Messaging-provider instance import completed: %d imported", len(imported))
        return imported


def import_api_keys_from_config() -> Dict[str, Any]:
    """Import API keys from config file."""
    # Also import provider catalogs (LLM/voice/video/phone) from YAML into admin ecosystem settings.
    # This keeps provider lists dynamic and seed-driven.
    try:
        from modules.yaml_provider_importer import YAMLProviderImporter
        YAMLProviderImporter(Path("imports")).import_provider_configs()
    except Exception as e:
        logger.warning("Provider catalog import skipped/failed: %s", e)

    importer = APIKeyImporter()
    result = importer.import_api_keys()

    # Provider rows + secrets are now committed. Clear readiness cache so
    # is_provider_configured / is_ecosystem_ready re-run immediately (avoids
    # stale "not ready" from checks that ran before credentials existed, e.g.
    # during YAML seed or early worker probes).
    try:
        from modules.services.system_readiness_service import clear_readiness_cache

        clear_readiness_cache()
        logger.info("Cleared system readiness cache after API key import")
    except Exception as e:
        logger.warning("Failed to clear system readiness cache after API key import: %s", e)

    # Clear provider caches to ensure fresh credentials are loaded
    # This is critical - without this, cached provider instances may use stale keys
    try:
        from modules.providers.secrets.factory import SecretsProviderFactory
        SecretsProviderFactory.clear_cache()
        logger.info("Cleared secrets provider cache after API key import")
    except Exception as e:
        logger.warning(f"Failed to clear secrets provider cache: {e}")

    # Clear platform ecosystem cache to ensure fresh is_platform checks
    try:
        from modules.services.credential_service import clear_platform_ecosystem_cache
        clear_platform_ecosystem_cache()
        logger.info("Cleared platform ecosystem cache after API key import")
    except Exception as e:
        logger.warning(f"Failed to clear platform ecosystem cache: {e}")

    # Clear circuit breaker state to reset any transient auth failures from startup race
    # This ensures that after credentials are seeded, providers are not blocked
    try:
        from modules.providers.litellm_prefix_guard import clear_circuit_breaker_state
        cleared = clear_circuit_breaker_state()
        if cleared.get("auth_failures") or cleared.get("rate_limits"):
            logger.info("Cleared circuit breaker state after API key import: %s", cleared)
    except Exception as e:
        logger.warning(f"Failed to clear circuit breaker state: {e}")

    return result


if __name__ == "__main__":
    # REMOVED: Automatic seeding - this was causing issues!
    # Seeding should only be controlled by the launcher, not automatic on import
    print("Import API keys module loaded - use import_api_keys_from_config() function explicitly")
