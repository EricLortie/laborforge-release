"""
Shared provider-isolation policy for LaborForge.

This module centralizes the launch-time separation between the platform/internal
plane and the public plane so storage, vector, secrets, and audit logic use the
same classification rules.

Classification source of truth (in resolution order):
  1. ecosystem.settings.provider_isolation.data_plane (explicit, set in
     ecosystem.yaml — every active tenant ships with this populated).
  2. ecosystem.access_policy.is_platform (boolean, also set in yaml).
  3. Default to "public" for unknown / slug-only callers.

Tenant-specific slug lists used to live here as a fallback. They were removed
because (a) every active tenant has explicit settings now, and (b) hardcoding
tenant slugs in platform code blocks the platform from supporting new tenants
created at runtime without a code edit. Do NOT add tenant slug lists back —
add the relevant fields to ecosystem.yaml settings instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Dict, Optional


LEGACY_ECOSYSTEM_SLUG_ALIASES: Dict[str, str] = {
    "laborforge": "brand",
    "the-lofts": "social",
}

DEFAULT_SURFACE_BY_PLANE = {
    "platform": "workspace",
    "public": "discover",
}


@dataclass(frozen=True)
class ProviderIsolationProfile:
    ecosystem_id: Optional[int]
    slug: str
    data_plane: str
    surface: str
    storage_prefix: str
    vector_namespace: str


def normalize_ecosystem_slug(slug: Optional[str]) -> Optional[str]:
    if not slug:
        return slug
    cleaned = str(slug).strip()
    return LEGACY_ECOSYSTEM_SLUG_ALIASES.get(cleaned, cleaned)


def _read_settings(ecosystem_or_slug: Any, settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if isinstance(ecosystem_or_slug, dict):
        return ecosystem_or_slug
    if settings is not None:
        return settings
    return getattr(ecosystem_or_slug, "settings", {}) or {}


def _read_slug(ecosystem_or_slug: Any) -> str:
    if isinstance(ecosystem_or_slug, str):
        slug = ecosystem_or_slug
    else:
        slug = getattr(ecosystem_or_slug, "slug", "") or ""
    return normalize_ecosystem_slug(slug) or "unknown"


def _read_is_platform(ecosystem_or_slug: Any, settings: Dict[str, Any]) -> bool:
    """True if the ecosystem is on the platform/internal plane.

    Reads from ecosystem.access_policy.is_platform first (canonical), then
    settings.provider_isolation.data_plane == "platform" as backup. For
    slug-only callers (no Ecosystem object, no settings), returns False —
    callers that need a precise classification must pass an Ecosystem
    object or a settings dict.
    """
    if isinstance(ecosystem_or_slug, str):
        # Slug-only callers default to non-platform. They should pass a
        # full Ecosystem to get accurate classification.
        return False

    access_policy = getattr(ecosystem_or_slug, "access_policy", None)
    if isinstance(access_policy, dict) and access_policy.get("is_platform") is not None:
        return bool(access_policy.get("is_platform"))

    policy = settings.get("provider_isolation", {})
    if isinstance(policy, dict) and policy.get("data_plane") == "platform":
        return True

    return False


def get_provider_isolation_profile(
    ecosystem_or_slug: Any,
    settings: Optional[Dict[str, Any]] = None,
    ecosystem_id: Optional[int] = None,
) -> ProviderIsolationProfile:
    settings_dict = _read_settings(ecosystem_or_slug, settings)
    slug = _read_slug(ecosystem_or_slug)
    isolation_settings = settings_dict.get("provider_isolation", {}) if isinstance(settings_dict, dict) else {}
    isolation_settings = isolation_settings if isinstance(isolation_settings, dict) else {}

    data_plane = isolation_settings.get("data_plane")
    if data_plane not in {"platform", "public"}:
        # No explicit data_plane in settings; fall back to access_policy.is_platform
        # if available. Default to "public" for slug-only callers / unknown
        # tenants — the safer side of the boundary (won't accidentally elevate
        # a runtime-created tenant onto the platform plane).
        data_plane = "platform" if _read_is_platform(ecosystem_or_slug, settings_dict) else "public"

    surface = isolation_settings.get("surface")
    if not surface:
        surface = DEFAULT_SURFACE_BY_PLANE[data_plane]

    storage_prefix = isolation_settings.get("storage_prefix")
    if not storage_prefix:
        storage_prefix = str(PurePosixPath("plane") / data_plane / "surface" / surface / "ecosystem" / slug)

    vector_namespace = isolation_settings.get("vector_namespace")
    if not vector_namespace:
        vector_namespace = "__".join(["plane", data_plane, "surface", surface, "ecosystem", slug])

    resolved_ecosystem_id = ecosystem_id
    if resolved_ecosystem_id is None and not isinstance(ecosystem_or_slug, str):
        resolved_ecosystem_id = getattr(ecosystem_or_slug, "id", None)

    return ProviderIsolationProfile(
        ecosystem_id=resolved_ecosystem_id,
        slug=slug,
        data_plane=data_plane,
        surface=surface,
        storage_prefix=storage_prefix,
        vector_namespace=vector_namespace,
    )


def build_local_storage_path(profile: ProviderIsolationProfile) -> str:
    return str(PurePosixPath("/app/data/uploads") / profile.data_plane / profile.surface / profile.slug)


def build_chroma_persist_directory(profile: ProviderIsolationProfile, ecosystem_id: int) -> str:
    return str(
        PurePosixPath("/app/data/vector_db/chroma")
        / profile.data_plane
        / profile.surface
        / f"ecosystem_{ecosystem_id}_{profile.slug}"
    )

