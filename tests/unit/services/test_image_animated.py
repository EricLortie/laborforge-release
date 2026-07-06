"""Animated-image handling in the image transform + variant pipeline.

Covers the fix that stopped animated avatars from being flattened to a single
frame during variant generation.
"""

from __future__ import annotations

import io

import pytest
from PIL import Image

from modules.services.file_transformation_service import ImageTransformer
from modules.services.image_variant_processor import ImageVariantProcessor


def _animated_gif_bytes(size=(160, 160), frames=6) -> bytes:
    imgs = [Image.new("RGB", size, ((i * 37) % 256, 90, 180)) for i in range(frames)]
    buf = io.BytesIO()
    imgs[0].save(buf, format="GIF", save_all=True, append_images=imgs[1:], loop=0, duration=80)
    return buf.getvalue()


def _n_frames(path: str) -> int:
    with Image.open(path) as im:
        return getattr(im, "n_frames", 1)


@pytest.mark.asyncio
async def test_transform_preserves_gif_animation_on_resize(tmp_path):
    """An animated GIF must stay animated (all frames) after a resize — and must
    NOT be flattened to a static WebP even when WebP output is requested."""
    src = str(tmp_path / "in.gif")
    out = str(tmp_path / "out.gif")
    (tmp_path / "in.gif").write_bytes(_animated_gif_bytes((160, 160), 6))

    t = ImageTransformer(ecosystem_id=1)
    res = await t.transform(
        src, out, "image/gif", "image/webp",  # webp requested, but animated GIF must win
        options={"resize": {"width": 80, "height": 80}},
    )
    assert res["success"], res
    assert _n_frames(out) == 6  # animation preserved
    with Image.open(out) as im:
        assert im.format == "GIF"
        assert im.size == (80, 80)


@pytest.mark.asyncio
async def test_transform_static_png_still_resizes(tmp_path):
    """Regression: static images still resize to a single-frame output."""
    src = str(tmp_path / "in.png")
    out = str(tmp_path / "out.webp")
    Image.new("RGB", (300, 300), (10, 20, 30)).save(src, format="PNG")

    t = ImageTransformer(ecosystem_id=1)
    res = await t.transform(src, out, "image/png", "image/webp", options={"resize": {"width": 100, "height": 100}})
    assert res["success"], res
    with Image.open(out) as im:
        assert getattr(im, "n_frames", 1) == 1
        assert im.size == (100, 100)


def test_variant_processor_detects_animated():
    assert ImageVariantProcessor._is_animated_bytes(_animated_gif_bytes()) is True
    static = io.BytesIO()
    Image.new("RGB", (120, 120), (1, 2, 3)).save(static, format="PNG")
    assert ImageVariantProcessor._is_animated_bytes(static.getvalue()) is False
