"""
Regenerate deterministic (seed fallback) ecosystem cover SVGs using the current template.

Why:
- Older fallback covers included both ecosystem name + slug and were left-aligned.
- The desired behavior is a single centered title.

Safety:
- Default is dry-run.
- Only targets ecosystems whose cover_photo_url looks like the fallback SVG pattern:
  contains 'cover_photo_ecosystem_<id>_' and ends with '.svg'

Run inside API container:
  docker exec -it laborforge-dev-api-1 python scripts/maintenance/regenerate_default_ecosystem_branding.py --apply
"""

from __future__ import annotations

import argparse
import logging
from io import BytesIO
from typing import Optional

from fastapi import UploadFile

from modules.database import SessionLocal
from modules.models import Ecosystem


logger = logging.getLogger(__name__)


def _is_fallback_cover(url: Optional[str], ecosystem_id: int) -> bool:
    if not isinstance(url, str):
        return False
    u = url.strip()
    if not u:
        return False
    # Matches ImageUploadService naming + YAML seeder usage.
    return (f"cover_photo_ecosystem_{ecosystem_id}_" in u) and u.lower().endswith(".svg")


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="Apply changes (default: dry-run)")
    args = ap.parse_args()

    from modules.services.image_upload_service import ImageUploadService

    db = SessionLocal()
    try:
        ecosystems = db.query(Ecosystem).all()
        target = [e for e in ecosystems if _is_fallback_cover(getattr(e, "cover_photo_url", None), int(e.id))]
        logger.info("Found %s ecosystems with fallback cover SVGs", len(target))

        if not args.apply:
            for e in target[:25]:
                logger.info("DRY RUN: would regenerate cover for ecosystem id=%s slug=%s url=%s", e.id, e.slug, e.cover_photo_url)
            if len(target) > 25:
                logger.info("DRY RUN: ...and %s more", len(target) - 25)
            return 0

        updated = 0
        for eco in target:
            # Use the same generator as the YAML seeder (but without requiring a reset).
            settings = eco.settings if isinstance(eco.settings, dict) else {}
            palette = settings.get("brand_palette") if isinstance(settings.get("brand_palette"), dict) else {}
            primary = (palette.get("primary") if isinstance(palette, dict) else None) or "#546e7a"
            secondary = (palette.get("secondary") if isinstance(palette, dict) else None) or "#ff9800"

            def _safe_color(v: str, fallback: str) -> str:
                vv = (v or "").strip()
                if vv.startswith("#") and len(vv) in (4, 7, 9):
                    return vv
                return fallback

            primary = _safe_color(str(primary), "#546e7a")
            secondary = _safe_color(str(secondary), "#ff9800")

            name_text = (eco.name or eco.slug or "Ecosystem").strip()
            if len(name_text) > 44:
                name_text = name_text[:41].rstrip() + "..."
            font_size = 44
            if len(name_text) > 28:
                font_size = 36
            if len(name_text) > 36:
                font_size = 30

            cover_svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="800" height="200" viewBox="0 0 800 200">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="{primary}"/>
      <stop offset="1" stop-color="{secondary}"/>
    </linearGradient>
  </defs>
  <rect width="800" height="200" fill="url(#bg)"/>
  <circle cx="690" cy="60" r="64" fill="#ffffff" fill-opacity="0.12"/>
  <circle cx="720" cy="140" r="92" fill="#000000" fill-opacity="0.10"/>
  <text x="400" y="120" text-anchor="middle"
        font-family="system-ui, -apple-system, Segoe UI, Roboto, Arial, sans-serif"
        font-size="{font_size}" font-weight="800" fill="#ffffff">{name_text}</text>
</svg>"""

            image_service = ImageUploadService(db, int(eco.id))
            cover_file = UploadFile(
                filename=f"{eco.slug}_cover.svg",
                file=BytesIO(cover_svg.encode("utf-8")),
                headers={"content-type": "image/svg+xml"},
            )
            result = awaitable_to_sync(
                image_service.upload_image(
                    file=cover_file,
                    entity_type="ecosystem",
                    entity_id=int(eco.id),
                    image_type="cover_photo",
                    max_size_mb=5,
                    user_id=None,
                    agent_id=None,
                )
            )
            if isinstance(result, dict) and result.get("success") and result.get("url"):
                eco.cover_photo_url = str(result["url"])
                db.commit()
                updated += 1
                logger.info("Updated cover for ecosystem id=%s slug=%s", eco.id, eco.slug)

        logger.info("Regenerated %s fallback covers", updated)
        return 0
    finally:
        db.close()


def awaitable_to_sync(coro):
    import asyncio

    try:
        asyncio.get_running_loop()
        raise RuntimeError("Do not run this script inside an active event loop")
    except RuntimeError as e:
        if "no running event loop" in str(e).lower():
            return asyncio.run(coro)
        raise


if __name__ == "__main__":
    raise SystemExit(main())


