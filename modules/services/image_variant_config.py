"""
Tenant-scoped image-variant configuration resolver.

Reads from `ecosystem.settings.images.*` via the cascading-config
manager and produces a normalized config the variant pipeline can act
on. Mirrors the WordPress `add_image_size()` API surface — admin
defaults, tenant overrides, custom named sizes — adapted to the
LaborForge cascading-config pattern (Ecosystem → Admin → hardcoded
platform defaults).

Schema in ecosystem YAML:

    settings:
      images:
        size_presets:
          thumb:   { width: 80,   quality: 85 }
          small:   { width: 200,  quality: 85 }
          medium:  { width: 400,  quality: 80 }
          large:   { width: 800,  quality: 78 }
          xl:      { width: 1200, quality: 75 }
          # Custom tenant-specific named size — emitted in srcset for
          # the surfaces that explicitly request it.
          card_banner: { width: 600, height: 200, crop: true, quality: 78 }
        output_format: webp        # webp | jpeg | png | avif
        sync_sizes: [thumb]        # generated synchronously on upload
        async_sizes: [small, medium, large, xl]  # Celery task

The cascading resolver:
  1. Starts from `PLATFORM_DEFAULTS` below
  2. Layers admin-ecosystem overrides (`ecosystem_id=ADMIN_ECOSYSTEM_ID`)
  3. Layers the request's ecosystem overrides
  4. Returns the merged result

So a tenant that wants to add a custom size without redefining all
the standard ones just lists the custom size and the standards
continue to come from the platform layer.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)


# --- Platform-level defaults --------------------------------------------
#
# These are the canonical sizes the platform ships with. Tenants override
# subsets via `ecosystem.settings.images.size_presets.{name}` — see
# `imports/packages/platform/ecosystems/<slug>/ecosystem.yaml` for examples.
#
# Keep `thumb` first — it's the size we generate synchronously so the
# identity-tier render on cards has SOMETHING immediately after upload.

PLATFORM_DEFAULT_SIZE_PRESETS: Dict[str, Dict[str, Any]] = {
    "thumb":  {"width": 80,   "quality": 85},
    "small":  {"width": 200,  "quality": 85},
    "medium": {"width": 400,  "quality": 80},
    "large":  {"width": 800,  "quality": 78},
    "xl":     {"width": 1200, "quality": 75},
}

PLATFORM_DEFAULT_OUTPUT_FORMAT = "webp"
PLATFORM_DEFAULT_SYNC_SIZES = ["thumb"]
PLATFORM_DEFAULT_ASYNC_SIZES = ["small", "medium", "large", "xl"]


@dataclass(frozen=True)
class SizePreset:
    """Normalized single-size record."""
    name: str
    width: int
    height: Optional[int] = None  # only set for fixed-aspect crops
    crop: bool = False            # height-must-match crop flag
    quality: int = 80


@dataclass(frozen=True)
class TenantImageConfig:
    """Effective image-variant config for one tenant.

    Merged in priority order: tenant YAML overrides → admin defaults →
    platform defaults. Field-by-field merge, so a tenant that overrides
    `medium.quality` but not `medium.width` still gets the platform's
    medium width and its own quality value.
    """
    presets: Dict[str, SizePreset] = field(default_factory=dict)
    output_format: str = PLATFORM_DEFAULT_OUTPUT_FORMAT
    sync_sizes: List[str] = field(default_factory=lambda: list(PLATFORM_DEFAULT_SYNC_SIZES))
    async_sizes: List[str] = field(default_factory=lambda: list(PLATFORM_DEFAULT_ASYNC_SIZES))

    def all_sizes(self) -> List[str]:
        """All sizes the tenant wants generated (sync + async), in order."""
        seen: set[str] = set()
        out: List[str] = []
        for name in list(self.sync_sizes) + list(self.async_sizes):
            if name in self.presets and name not in seen:
                seen.add(name)
                out.append(name)
        return out

    def is_sync(self, size_name: str) -> bool:
        return size_name in self.sync_sizes


def _coerce_preset(name: str, raw: Any, *, fallback: Optional[Dict[str, Any]] = None) -> Optional[SizePreset]:
    """Build a `SizePreset` from a YAML-shaped dict, filling missing fields from fallback."""
    if not isinstance(raw, dict):
        if fallback is None:
            logger.warning("image preset %r is not a dict and has no fallback; skipping", name)
            return None
        raw = {}
    merged: Dict[str, Any] = dict(fallback or {})
    merged.update(raw)
    width = merged.get("width")
    if not isinstance(width, int) or width <= 0:
        logger.warning("image preset %r has invalid width %r; skipping", name, width)
        return None
    height = merged.get("height")
    if height is not None and (not isinstance(height, int) or height <= 0):
        logger.warning("image preset %r has invalid height %r; treating as unset", name, height)
        height = None
    quality = merged.get("quality", 80)
    if not isinstance(quality, int) or not (1 <= quality <= 100):
        quality = 80
    crop = bool(merged.get("crop", False))
    return SizePreset(name=name, width=width, height=height, crop=crop, quality=quality)


def _deep_merge_dict_of_dicts(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    """Per-key merge where dict values combine recursively."""
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = {**out[k], **v}
        else:
            out[k] = v
    return out


def resolve_tenant_image_config(db: Any, ecosystem_id: int) -> TenantImageConfig:
    """
    Resolve the effective `TenantImageConfig` for an ecosystem.

    Cascading order (later wins):
      1. PLATFORM_DEFAULT_SIZE_PRESETS
      2. Admin ecosystem's settings.images.*
      3. Caller's ecosystem settings.images.*

    A tenant that supplies no `settings.images` block gets the platform
    defaults; a tenant that supplies a partial override gets a
    per-field merge (so they don't have to redeclare standard sizes
    they're not changing).

    When `db` is None we short-circuit to platform defaults — call sites
    that don't have a session (legacy callers, seed-time helpers) still
    get a working processor.
    """
    if db is None:
        return _build_config({}, "", None, None)
    try:
        from modules.cascading_config import CascadingConfigManager
        cascading = CascadingConfigManager(db)
    except Exception as e:
        logger.warning("Could not load cascading config; falling back to platform defaults: %s", e)
        return _build_config({}, "", None, None)

    presets_override = cascading.get_setting(ecosystem_id, "images.size_presets", None) or {}
    output_format = cascading.get_setting(ecosystem_id, "images.output_format", None)
    sync_sizes = cascading.get_setting(ecosystem_id, "images.sync_sizes", None)
    async_sizes = cascading.get_setting(ecosystem_id, "images.async_sizes", None)

    return _build_config(presets_override, output_format, sync_sizes, async_sizes)


def _build_config(
    presets_override: Dict[str, Any],
    output_format: Optional[str],
    sync_sizes: Optional[Sequence[str]],
    async_sizes: Optional[Sequence[str]],
) -> TenantImageConfig:
    merged_raw = _deep_merge_dict_of_dicts(PLATFORM_DEFAULT_SIZE_PRESETS, presets_override or {})

    presets: Dict[str, SizePreset] = {}
    for name, raw in merged_raw.items():
        # Fallback for standard names → platform defaults; for tenant-
        # custom names there's no platform default so we use {}.
        fallback = PLATFORM_DEFAULT_SIZE_PRESETS.get(name)
        preset = _coerce_preset(name, raw, fallback=fallback)
        if preset is not None:
            presets[name] = preset

    fmt = (output_format or PLATFORM_DEFAULT_OUTPUT_FORMAT).lower()
    if fmt not in ("webp", "jpeg", "jpg", "png", "avif"):
        logger.warning("Unsupported image output_format %r; falling back to webp", fmt)
        fmt = PLATFORM_DEFAULT_OUTPUT_FORMAT

    sync = list(sync_sizes) if isinstance(sync_sizes, list) else list(PLATFORM_DEFAULT_SYNC_SIZES)
    async_ = list(async_sizes) if isinstance(async_sizes, list) else list(PLATFORM_DEFAULT_ASYNC_SIZES)

    # Both lists must reference real presets; drop unknowns with a warning.
    valid = set(presets.keys())
    sync = [s for s in sync if s in valid]
    async_ = [s for s in async_ if s in valid]

    # Sync should be non-empty so we always have *something* available
    # immediately after upload. Default to ["thumb"] when empty.
    if not sync and "thumb" in valid:
        sync = ["thumb"]

    return TenantImageConfig(
        presets=presets,
        output_format=fmt,
        sync_sizes=sync,
        async_sizes=async_,
    )
