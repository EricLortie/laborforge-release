"""
Content slug utilities (WordPress-like).

Goals:
- Generate a stable, URL-safe slug for Content at creation time
- Ensure uniqueness per ecosystem (WordPress-style -2, -3 suffixes)
- Keep slug generation deterministic and provider-agnostic
"""

from __future__ import annotations

import os
import re
import unicodedata
from typing import Optional

from sqlalchemy.orm import Session

from modules.models import Content


def slugify_for_content(text: str, *, max_length: int = 120) -> str:
    """
    Convert a title/filename into a URL-safe slug.

    Notes:
    - Removes file extension if present
    - Lowercases, keeps alphanumerics and hyphens
    - Collapses whitespace/underscores to hyphens
    """
    raw = (text or "").strip()
    if not raw:
        return "content"

    # If it's a filename, remove extension first (WordPress-like postname behavior)
    base, _ext = os.path.splitext(raw)
    raw = base or raw

    raw = unicodedata.normalize("NFKD", raw)
    raw = raw.encode("ascii", "ignore").decode("ascii")
    raw = raw.lower()
    raw = re.sub(r"[^a-z0-9\s_-]+", "", raw)
    raw = re.sub(r"[\s_]+", "-", raw)
    raw = re.sub(r"-{2,}", "-", raw).strip("-")

    if not raw:
        raw = "content"

    if max_length and len(raw) > max_length:
        raw = raw[:max_length].rstrip("-")
        if not raw:
            raw = "content"

    return raw


def generate_unique_content_slug(
    db: Session,
    *,
    ecosystem_id: int,
    desired_slug: str,
    exclude_content_id: Optional[int] = None,
    max_length: int = 120,
) -> str:
    """
    Ensure slug uniqueness per ecosystem by appending -2, -3, ... like WordPress.
    """
    base = slugify_for_content(desired_slug, max_length=max_length)
    slug = base
    counter = 2

    while True:
        q = db.query(Content).filter(Content.ecosystem_id == ecosystem_id, Content.slug == slug)
        if exclude_content_id is not None:
            q = q.filter(Content.id != exclude_content_id)
        exists = db.query(q.exists()).scalar()
        if not exists:
            return slug

        suffix = f"-{counter}"
        trimmed_base = base
        if max_length and len(trimmed_base) + len(suffix) > max_length:
            trimmed_base = trimmed_base[: max_length - len(suffix)].rstrip("-")
            if not trimmed_base:
                trimmed_base = "content"
        slug = f"{trimmed_base}{suffix}"
        counter += 1


