"""
Image Variant Processor
-----------------------

Generates web-optimized image variants (thumbnail -> xl) from an original image.

Goals:
- Preserve aspect ratio (do not assume square images)
- Never upscale (only generate variants smaller than original)
- Store variants as WebP when possible for size/perf
- Be safe and deterministic (no external model/provider dependency)
"""

from __future__ import annotations

import logging
import os
import tempfile
from dataclasses import dataclass
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple, TYPE_CHECKING

if TYPE_CHECKING:
    from modules.services.image_variant_config import TenantImageConfig

try:
    from PIL import Image, ImageOps

    PIL_AVAILABLE = True
except Exception:
    PIL_AVAILABLE = False

from modules.services.file_transformation_service import ImageTransformer, IMAGE_PROCESSING_AVAILABLE

logger = logging.getLogger(__name__)


IMAGE_SIZE_PRESETS: Dict[str, int] = {
    "thumb": 80,
    "small": 200,
    "medium": 400,
    "large": 800,
    "xl": 1200,
}

SIZE_ORDER = ["thumb", "small", "medium", "large", "xl", "full"]


@dataclass(frozen=True)
class ImageVariant:
    size_name: str
    content_type: str
    bytes_data: bytes
    width: int
    height: int


class ImageVariantProcessor:
    """
    Generate multiple size variants for an image.

    This uses the existing FileTransformer/ImageTransformer which relies on Pillow.

    Tenant configuration:
      When `db` is supplied, the processor resolves per-tenant variant
      config (size presets, output format, quality per size) via
      ``image_variant_config.resolve_tenant_image_config``. Tenants can
      register custom named sizes or override platform defaults in
      ``ecosystem.settings.images.*`` — see that module's docstring for
      the YAML schema.

      When `db` is None the processor uses ``PLATFORM_DEFAULT_*``
      values directly. Call sites that already have a session should
      pass it; legacy call sites without one still work, they just
      can't see tenant overrides.
    """

    def __init__(self, ecosystem_id: int, db: Optional[Any] = None):
        self.ecosystem_id = ecosystem_id
        self.transformer = ImageTransformer(ecosystem_id)
        self._db = db
        self._tenant_config: Optional["TenantImageConfig"] = None

    @property
    def tenant_config(self) -> "TenantImageConfig":
        """Lazily resolve and cache the tenant's effective image config."""
        if self._tenant_config is None:
            from modules.services.image_variant_config import (
                resolve_tenant_image_config,
                TenantImageConfig,
            )
            if self._db is not None:
                self._tenant_config = resolve_tenant_image_config(self._db, self.ecosystem_id)
            else:
                # No DB → return platform defaults directly. We import
                # here to avoid a hard cycle when this module is loaded
                # before cascading_config is ready (e.g. seed time).
                self._tenant_config = resolve_tenant_image_config(None, self.ecosystem_id)
        return self._tenant_config

    @staticmethod
    def _is_svg(content_type: Optional[str]) -> bool:
        return (content_type or "").lower() == "image/svg+xml"

    @staticmethod
    def _calculate_target_size(width: int, height: int, max_dim: int) -> Optional[Tuple[int, int]]:
        """
        Compute a resized (w,h) that fits within max_dim on the long side, preserving aspect ratio.
        Returns None if this would upscale or is invalid.
        """
        if width <= 0 or height <= 0 or max_dim <= 0:
            return None

        long_side = max(width, height)
        if long_side <= max_dim:
            return None  # no upscaling / no-op

        scale = float(max_dim) / float(long_side)
        new_w = max(1, int(round(width * scale)))
        new_h = max(1, int(round(height * scale)))
        return new_w, new_h

    @staticmethod
    def read_image_dimensions(image_bytes: bytes) -> Optional[Tuple[int, int]]:
        if not PIL_AVAILABLE:
            return None
        try:
            with Image.open(BytesIO(image_bytes)) as img:
                img = ImageOps.exif_transpose(img)
                return int(img.width), int(img.height)
        except Exception:
            return None

    @staticmethod
    def _is_animated_bytes(image_bytes: bytes) -> bool:
        """True for multi-frame images (animated GIF / animated WebP)."""
        if not PIL_AVAILABLE:
            return False
        try:
            with Image.open(BytesIO(image_bytes)) as img:
                return bool(getattr(img, "is_animated", False)) and getattr(img, "n_frames", 1) > 1
        except Exception:
            return False

    async def process_variants(
        self,
        *,
        image_bytes: bytes,
        input_content_type: str,
        webp_quality: int = 80,
        only_sizes: Optional[List[str]] = None,
    ) -> Dict[str, ImageVariant]:
        """
        Returns a dict of size_name -> ImageVariant (does not include 'full').

        When `only_sizes` is provided, restricts generation to that
        subset of the tenant's configured presets — used by the
        sync/async split (sync pass renders just `tenant_config.sync_sizes`,
        the Celery worker later picks up the rest).

        The `webp_quality` kwarg is kept for backwards compatibility but
        is now used only as a final fallback — the tenant config's
        per-size quality wins when present.
        """
        if not image_bytes:
            return {}

        if self._is_svg(input_content_type):
            # SVG is inherently scalable; variants are unnecessary.
            return {}

        if not IMAGE_PROCESSING_AVAILABLE or not PIL_AVAILABLE:
            logger.warning("Image variant generation skipped: image processing libraries unavailable")
            return {}

        dims = self.read_image_dimensions(image_bytes)
        if not dims:
            logger.warning("Image variant generation skipped: could not read image dimensions")
            return {}

        original_w, original_h = dims

        cfg = self.tenant_config
        # Resolve the output format → ContentType + extension. Tenants
        # can request avif/jpeg/png/webp via `images.output_format`;
        # webp is the platform default and produces the smallest files
        # for typical photographic content.
        out_format = cfg.output_format
        out_content_type, out_ext = _format_to_content_type(out_format)

        # Animated sources (GIF / animated WebP) must stay animated, otherwise
        # the variant flattens to a single frame. Keep the source's animated
        # format; the transformer resizes per-frame. GIF in -> GIF; else WebP.
        if self._is_animated_bytes(image_bytes):
            if input_content_type == "image/gif":
                out_format, out_content_type, out_ext = "gif", "image/gif", ".gif"
            else:
                out_format, out_content_type, out_ext = "webp", "image/webp", ".webp"

        # Pick which sizes to generate this pass. The caller's
        # `only_sizes` (used by the sync-then-async split) overrides;
        # otherwise we do everything the tenant has configured.
        target_size_names = list(only_sizes) if only_sizes is not None else cfg.all_sizes()
        # Defensive: drop names that aren't in the tenant's presets.
        target_size_names = [n for n in target_size_names if n in cfg.presets]

        if not target_size_names:
            logger.debug("ImageVariantProcessor: no sizes to render for ecosystem %s", self.ecosystem_id)
            return {}

        variants: Dict[str, ImageVariant] = {}

        # Write original bytes to a temp file so the ImageTransformer can operate.
        # Use a best-effort extension (Pillow detects by content anyway, but helps debugging).
        ext = ".img"
        if input_content_type == "image/png":
            ext = ".png"
        elif input_content_type in ("image/jpeg", "image/jpg"):
            ext = ".jpg"
        elif input_content_type == "image/webp":
            ext = ".webp"
        elif input_content_type == "image/gif":
            ext = ".gif"

        with tempfile.TemporaryDirectory(prefix="lf_img_variants_") as tmpdir:
            input_path = os.path.join(tmpdir, f"input{ext}")
            with open(input_path, "wb") as f:
                f.write(image_bytes)

            for size_name in target_size_names:
                preset = cfg.presets[size_name]
                # The preset's `width` is the long-side cap unless an
                # explicit `height` + `crop:true` was requested. For
                # the standard sizes (no height, no crop) we behave
                # exactly like the old IMAGE_SIZE_PRESETS path: scale
                # to fit, preserve aspect, never upscale.
                if preset.height is None or not preset.crop:
                    target = self._calculate_target_size(original_w, original_h, preset.width)
                    if not target:
                        continue
                    target_w, target_h = target
                else:
                    # Fixed-dimension crop — the underlying ImageTransformer
                    # will resize to (width, height). For now we just
                    # forward the dimensions; future iteration could add
                    # gravity-aware crop via Pillow's ImageOps.fit.
                    if max(original_w, original_h) <= max(preset.width, preset.height):
                        continue
                    target_w, target_h = preset.width, preset.height

                output_path = os.path.join(tmpdir, f"out_{size_name}{out_ext}")

                try:
                    transform_options: Dict[str, Any] = {
                        "resize": {"width": target_w, "height": target_h},
                    }
                    # Pick the right quality option for the chosen format.
                    if out_format == "webp":
                        transform_options["webp_quality"] = preset.quality
                    elif out_format in ("jpeg", "jpg"):
                        transform_options["jpeg_quality"] = preset.quality

                    await self.transformer.transform(
                        input_path=input_path,
                        output_path=output_path,
                        input_mime_type=input_content_type,
                        output_mime_type=out_content_type,
                        options=transform_options,
                    )

                    with open(output_path, "rb") as of:
                        out_bytes = of.read()

                    # Re-open to capture true output dims (safety)
                    out_dims = self.read_image_dimensions(out_bytes) or (target_w, target_h)
                    variants[size_name] = ImageVariant(
                        size_name=size_name,
                        content_type=out_content_type,
                        bytes_data=out_bytes,
                        width=int(out_dims[0]),
                        height=int(out_dims[1]),
                    )
                except Exception as e:
                    logger.warning("Failed to generate image variant %s: %s", size_name, e)
                    continue

        return variants


def _format_to_content_type(fmt: str) -> Tuple[str, str]:
    """Map a tenant-config format string to (content_type, file_extension)."""
    fmt = (fmt or "webp").lower()
    if fmt in ("jpeg", "jpg"):
        return "image/jpeg", ".jpg"
    if fmt == "png":
        return "image/png", ".png"
    if fmt == "avif":
        return "image/avif", ".avif"
    # default / webp
    return "image/webp", ".webp"


