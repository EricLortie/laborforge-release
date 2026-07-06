"""
Tests for the tenant-image-config resolver.

These exercise the pure cascading-merge logic without touching the
database — `resolve_tenant_image_config(db=None, ...)` short-circuits
to platform defaults, and the build helper takes the same shape
`CascadingConfigManager.get_setting` returns. Sufficient to pin the
merge contract.
"""
from __future__ import annotations

from modules.services.image_variant_config import (
    PLATFORM_DEFAULT_SIZE_PRESETS,
    PLATFORM_DEFAULT_OUTPUT_FORMAT,
    PLATFORM_DEFAULT_SYNC_SIZES,
    PLATFORM_DEFAULT_ASYNC_SIZES,
    SizePreset,
    TenantImageConfig,
    _build_config,
    resolve_tenant_image_config,
)


def test_no_overrides_returns_platform_defaults():
    """A tenant with no `images.*` block gets platform defaults intact."""
    cfg = _build_config({}, None, None, None)
    assert cfg.output_format == PLATFORM_DEFAULT_OUTPUT_FORMAT
    assert cfg.sync_sizes == list(PLATFORM_DEFAULT_SYNC_SIZES)
    assert cfg.async_sizes == list(PLATFORM_DEFAULT_ASYNC_SIZES)
    # All five standard presets must be present and dimension-accurate.
    for name, raw in PLATFORM_DEFAULT_SIZE_PRESETS.items():
        assert name in cfg.presets
        assert cfg.presets[name].width == raw["width"]
        assert cfg.presets[name].quality == raw["quality"]


def test_partial_override_field_merges_into_default():
    """
    Tenant overrides one field on one size (`medium.quality`); the
    other fields on `medium` and all other sizes keep their platform
    values. WordPress-flavoured behaviour — registering a quality
    bump doesn't force you to redeclare width.
    """
    cfg = _build_config({"medium": {"quality": 95}}, None, None, None)
    assert cfg.presets["medium"].quality == 95
    assert cfg.presets["medium"].width == PLATFORM_DEFAULT_SIZE_PRESETS["medium"]["width"]
    # Other sizes unaffected.
    assert cfg.presets["thumb"].quality == PLATFORM_DEFAULT_SIZE_PRESETS["thumb"]["quality"]


def test_custom_named_size_registered():
    """
    Tenant registers a custom size that doesn't exist in platform
    defaults. It shows up in `presets` but NOT in default sync/async
    lists (the tenant has to opt it in via `sync_sizes`/`async_sizes`).
    """
    cfg = _build_config(
        {"card_banner": {"width": 600, "height": 200, "crop": True, "quality": 78}},
        None, None, None,
    )
    assert "card_banner" in cfg.presets
    assert cfg.presets["card_banner"].width == 600
    assert cfg.presets["card_banner"].height == 200
    assert cfg.presets["card_banner"].crop is True
    # Custom size not in default async list — tenant must opt in.
    assert "card_banner" not in cfg.async_sizes


def test_custom_size_opted_into_async():
    """Tenant adds the custom size to the async generation list."""
    cfg = _build_config(
        {"card_banner": {"width": 600, "quality": 78}},
        None,
        ["thumb"],
        ["small", "medium", "large", "xl", "card_banner"],
    )
    assert "card_banner" in cfg.async_sizes
    assert "card_banner" in cfg.all_sizes()


def test_invalid_format_falls_back_to_webp():
    """Unsupported output_format string falls back to platform default with a log."""
    cfg = _build_config({}, "tiff", None, None)
    assert cfg.output_format == PLATFORM_DEFAULT_OUTPUT_FORMAT


def test_avif_format_accepted():
    """The tenant can request AVIF output (lighter than WebP for photos)."""
    cfg = _build_config({}, "avif", None, None)
    assert cfg.output_format == "avif"


def test_invalid_quality_clamped_to_default():
    """A quality outside 1..100 falls back to 80 with a warning."""
    cfg = _build_config({"medium": {"quality": 500}}, None, None, None)
    assert cfg.presets["medium"].quality == 80


def test_invalid_width_skips_preset():
    """A preset with no/zero width is skipped (can't render to 0px)."""
    cfg = _build_config(
        {"broken": {"quality": 80}},          # missing width
        None, None, None,
    )
    assert "broken" not in cfg.presets


def test_sync_sizes_falls_back_when_empty_after_filtering():
    """
    Edge: tenant lists sync_sizes that don't match any preset name.
    The resolver drops them and falls back to `['thumb']` so we always
    have *something* synchronous available.
    """
    cfg = _build_config(
        {},
        None,
        ["nonexistent_size"],
        ["small", "medium", "large", "xl"],
    )
    assert cfg.sync_sizes == ["thumb"]  # fell back


def test_resolve_with_db_none_uses_platform_defaults():
    """`db=None` is a valid path used by legacy callers / seed time."""
    cfg = resolve_tenant_image_config(db=None, ecosystem_id=1)
    assert isinstance(cfg, TenantImageConfig)
    assert cfg.output_format == PLATFORM_DEFAULT_OUTPUT_FORMAT
    assert set(cfg.presets.keys()) == set(PLATFORM_DEFAULT_SIZE_PRESETS.keys())


def test_all_sizes_deduplicates_and_preserves_order():
    """`all_sizes()` returns sync then async, deduplicated, in order."""
    cfg = _build_config(
        {},
        None,
        ["thumb", "small"],
        ["small", "medium"],   # small appears in both
    )
    assert cfg.all_sizes() == ["thumb", "small", "medium"]


def test_is_sync_predicate():
    cfg = _build_config({}, None, ["thumb"], ["small", "medium", "large", "xl"])
    assert cfg.is_sync("thumb")
    assert not cfg.is_sync("medium")
