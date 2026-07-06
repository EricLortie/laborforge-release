"""
Provider isolation audit and validation helpers.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from sqlalchemy.orm import Session

from modules.models import Ecosystem, EcosystemVectorProvider, FileStorageProvider
from modules.provider_isolation import (
    LEGACY_ECOSYSTEM_SLUG_ALIASES,
    get_provider_isolation_profile,
    normalize_ecosystem_slug,
)


PRODUCTION_ENV_NAMES = {"prod", "production"}
STRICT_PRODUCTION_STORAGE_PROVIDERS = {"aws_s3", "azure_blob", "google_cloud", "cloudflare_r2"}
SENSITIVE_PROVIDER_KEYS = (
    "openai_api_key",
    "anthropic_api_key",
    "google_api_key",
    "gemini_api_key",
    "openrouter_api_key",
    "elevenlabs_api_key",
    "deepgram_api_key",
    "tavily_api_key",
    "brave_api_key",
)


def _is_production_environment() -> bool:
    return os.environ.get("ENVIRONMENT", "development").strip().lower() in PRODUCTION_ENV_NAMES


def _is_placeholder(value: Any) -> bool:
    return not isinstance(value, str) or not value or value == "placeholder"


class ProviderIsolationAuditService:
    def __init__(self, db: Session, config_path: str = "config/api_keys.yaml"):
        self.db = db
        self.config_path = Path(config_path)

    def run(self) -> Dict[str, Any]:
        environment_errors = self.validate_environment_defaults()
        slug_errors, slug_warnings = self.audit_api_key_slug_alignment()
        credential_errors = self.audit_cross_plane_credential_reuse()
        routing_errors = self.audit_ecosystem_routing()

        if _is_production_environment():
            errors = environment_errors + slug_errors + credential_errors + routing_errors
            warnings = slug_warnings
        else:
            errors = slug_errors
            warnings = slug_warnings + routing_errors

        return {
            "ok": not errors,
            "errors": errors,
            "warnings": warnings,
        }

    def validate_environment_defaults(self) -> List[str]:
        if not _is_production_environment():
            return []

        errors: List[str] = []
        storage_provider = os.environ.get("DEFAULT_STORAGE_PROVIDER", "local").strip().lower()
        vector_provider = os.environ.get("VECTOR_DB_DEFAULT_PROVIDER", "chroma").strip().lower()
        secrets_provider = os.environ.get("SECRETS_PROVIDER", "database").strip().lower()

        if storage_provider == "local":
            errors.append("Production cannot use DEFAULT_STORAGE_PROVIDER=local")
        elif storage_provider not in STRICT_PRODUCTION_STORAGE_PROVIDERS and storage_provider != "minio":
            errors.append(f"Production DEFAULT_STORAGE_PROVIDER '{storage_provider}' is not approved")

        if vector_provider != "pgvector":
            errors.append("Production must use VECTOR_DB_DEFAULT_PROVIDER=pgvector")

        if secrets_provider == "database":
            errors.append("Production cannot use SECRETS_PROVIDER=database")

        if storage_provider == "google_cloud":
            if not os.environ.get("GCS_PROJECT_ID"):
                errors.append("Production google_cloud storage requires GCS_PROJECT_ID")
            if not os.environ.get("GCS_BUCKET_NAME"):
                errors.append("Production google_cloud storage requires GCS_BUCKET_NAME")

        if secrets_provider == "gcp" and not (
            os.environ.get("GOOGLE_CLOUD_PROJECT") or os.environ.get("GCP_PROJECT_ID")
        ):
            errors.append("Production gcp secrets provider requires GOOGLE_CLOUD_PROJECT or GCP_PROJECT_ID")

        return errors

    def audit_api_key_slug_alignment(self) -> tuple[List[str], List[str]]:
        errors: List[str] = []
        warnings: List[str] = []
        config = self._load_config()
        ecosystems_block = config.get("ecosystems", {}) if isinstance(config, dict) else {}
        if not isinstance(ecosystems_block, dict):
            return ["config/api_keys.yaml ecosystems block must be a mapping"], warnings

        known_slugs = {
            normalize_ecosystem_slug(eco.slug)
            for eco in self.db.query(Ecosystem).all()
            if eco.slug
        }

        for raw_slug in ecosystems_block.keys():
            normalized = normalize_ecosystem_slug(raw_slug)
            if raw_slug in LEGACY_ECOSYSTEM_SLUG_ALIASES:
                warnings.append(
                    f"config/api_keys.yaml still references legacy slug '{raw_slug}' (canonical: '{normalized}')"
                )
            if normalized not in known_slugs:
                errors.append(f"config/api_keys.yaml references unknown ecosystem slug '{raw_slug}'")

        return errors, warnings

    def audit_cross_plane_credential_reuse(self) -> List[str]:
        if not _is_production_environment():
            return []

        config = self._load_config()
        ecosystems_block = config.get("ecosystems", {}) if isinstance(config, dict) else {}
        if not isinstance(ecosystems_block, dict):
            return []

        seen: Dict[str, Dict[str, List[str]]] = {}
        for raw_slug, values in ecosystems_block.items():
            if not isinstance(values, dict):
                continue
            profile = get_provider_isolation_profile(normalize_ecosystem_slug(raw_slug))
            for provider_key in SENSITIVE_PROVIDER_KEYS:
                value = values.get(provider_key)
                if _is_placeholder(value):
                    continue
                digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
                bucket = seen.setdefault(provider_key, {}).setdefault(digest, [])
                bucket.append(profile.data_plane)

        violations: List[str] = []
        for provider_key, hashed_entries in seen.items():
            for planes in hashed_entries.values():
                unique_planes = sorted(set(planes))
                if len(unique_planes) > 1:
                    violations.append(
                        f"Production credential reuse detected for {provider_key} across planes: {', '.join(unique_planes)}"
                    )
        return violations

    def audit_ecosystem_routing(self) -> List[str]:
        errors: List[str] = []
        ecosystems = self.db.query(Ecosystem).all()

        for ecosystem in ecosystems:
            profile = get_provider_isolation_profile(ecosystem)

            storage_provider = (
                self.db.query(FileStorageProvider)
                .filter(
                    FileStorageProvider.ecosystem_id == ecosystem.id,
                    FileStorageProvider.is_default == True,  # noqa: E712
                    FileStorageProvider.is_active == True,  # noqa: E712
                )
                .first()
            )
            if not storage_provider:
                errors.append(f"Ecosystem '{ecosystem.slug}' has no active default storage provider")
            else:
                provider_config = storage_provider.provider_config or {}
                if provider_config.get("data_plane") != profile.data_plane:
                    errors.append(
                        f"Ecosystem '{ecosystem.slug}' storage provider missing data_plane='{profile.data_plane}'"
                    )
                if provider_config.get("surface_scope") != profile.surface:
                    errors.append(
                        f"Ecosystem '{ecosystem.slug}' storage provider missing surface_scope='{profile.surface}'"
                    )
                if provider_config.get("storage_prefix") != profile.storage_prefix:
                    errors.append(
                        f"Ecosystem '{ecosystem.slug}' storage provider missing storage_prefix='{profile.storage_prefix}'"
                    )

            vector_provider = (
                self.db.query(EcosystemVectorProvider)
                .filter(
                    EcosystemVectorProvider.ecosystem_id == ecosystem.id,
                    EcosystemVectorProvider.is_default == True,  # noqa: E712
                    EcosystemVectorProvider.is_active == True,  # noqa: E712
                )
                .first()
            )
            if not vector_provider:
                errors.append(f"Ecosystem '{ecosystem.slug}' has no active default vector provider")
            else:
                connection_config = vector_provider.connection_config or {}
                if connection_config.get("data_plane") != profile.data_plane:
                    errors.append(
                        f"Ecosystem '{ecosystem.slug}' vector provider missing data_plane='{profile.data_plane}'"
                    )
                if connection_config.get("surface_scope") != profile.surface:
                    errors.append(
                        f"Ecosystem '{ecosystem.slug}' vector provider missing surface_scope='{profile.surface}'"
                    )
                if connection_config.get("namespace_prefix") != profile.vector_namespace:
                    errors.append(
                        f"Ecosystem '{ecosystem.slug}' vector provider missing namespace_prefix='{profile.vector_namespace}'"
                    )

        return errors

    def _load_config(self) -> Dict[str, Any]:
        if not self.config_path.exists():
            return {}
        with open(self.config_path, "r", encoding="utf-8") as handle:
            loaded = yaml.safe_load(handle) or {}
        return loaded if isinstance(loaded, dict) else {}

