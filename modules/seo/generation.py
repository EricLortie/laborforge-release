from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy.orm import Session

from modules.cascading_config import CascadingConfigManager
from modules.models import Ecosystem, Agent, Content, SocialPost, SocialRoom, Summary
from modules.utils import safe_str, clip

logger = logging.getLogger(__name__)


def _load_summary_context(db: Session, *, subject_type: str, subject_id: int) -> tuple[Optional[int], str]:
    s = (
        db.query(Summary)
        .filter(Summary.subject_type == subject_type, Summary.subject_id == int(subject_id))
        .first()
    )
    if not s:
        return None, "(no summary)"
    one_liner = None
    hero_image_url = None
    try:
        ext = getattr(s, "extended_data", None) or {}
        if isinstance(ext, dict):
            v = ext.get("one_liner")
            if isinstance(v, str) and v.strip():
                one_liner = v.strip()
            for k in (
                "hero_image_url",
                "cover_image_url",
                "image_url",
                "thumbnail_url",
                "og_image_url",
                "social_image_url",
            ):
                vv = ext.get(k)
                if isinstance(vv, str) and vv.strip():
                    hero_image_url = vv.strip()
                    break
    except Exception:
        one_liner = None
    return int(s.id), "\n".join(
        [
            f"title: {s.title}",
            f"one_liner: {one_liner or ''}".strip(),
            f"hero_image_url: {hero_image_url or ''}".strip(),
            f"summary: {clip(s.summary or '', 900)}",
        ]
    ).strip()


def _load_subject_context(db: Session, *, subject_type: str, subject_id: int) -> str:
    st = (subject_type or "").strip()
    sid = int(subject_id)

    if st == "ecosystem":
        eco = db.query(Ecosystem).filter(Ecosystem.id == sid).first()
        if not eco:
            return "(ecosystem not found)"
        return "\n".join(
            [
                f"name: {eco.name}",
                f"slug: {eco.slug}",
                f"description: {clip(eco.description or '', 900)}",
                f"logo_url: {eco.logo_url or ''}".strip(),
                f"cover_photo_url: {eco.cover_photo_url or ''}".strip(),
                f"indexable: {bool(getattr(eco, 'indexable', False))}",
                f"listed: {bool(getattr(eco, 'listed', False))}",
                f"access_level: {eco.access_level}",
            ]
        ).strip()

    if st == "agent":
        agent = db.query(Agent).filter(Agent.id == sid).first()
        if not agent:
            return "(agent not found)"
        return "\n".join(
            [
                f"name: {agent.name}",
                f"slug: {agent.slug}",
                f"public_description: {clip(agent.public_description or '', 900)}",
                f"persona: {clip(agent.persona or '', 600)}",
                f"listed: {bool(getattr(agent, 'listed', False))}",
                f"featured: {bool(getattr(agent, 'featured', False))}",
                f"access_level: {agent.access_level}",
                f"chat_policy: {agent.chat_policy}",
            ]
        ).strip()

    if st == "content":
        c = db.query(Content).filter(Content.id == sid).first()
        if not c:
            return "(content not found)"
        eco = c.ecosystem
        return "\n".join(
            [
                f"filename: {c.filename}",
                f"content_id: {c.id}",
                f"slug: {c.slug or ''}".strip(),
                f"category_slug: {(c.category_rel.slug if c.category_rel else '')}".strip(),
                f"ecosystem: {(eco.slug if eco else '')} ({(eco.name if eco else '')})".strip(),
            ]
        ).strip()

    if st == "social_post":
        p = db.query(SocialPost).filter(SocialPost.id == sid).first()
        if not p:
            return "(social post not found)"
        return "\n".join(
            [
                f"title: {clip(p.title or '', 200)}",
                f"post_type: {p.post_type}",
                f"visibility: {p.visibility}",
                f"content: {clip(p.content or '', 1200)}",
            ]
        ).strip()

    if st == "social_room":
        r = db.query(SocialRoom).filter(SocialRoom.id == sid).first()
        if not r:
            return "(social room not found)"
        return "\n".join(
            [
                f"slug: {r.slug}",
                f"display_name: {r.display_name or ''}".strip(),
                f"description: {clip(r.description or '', 900)}",
                f"scope: {r.scope}",
                f"featured: {bool(r.featured)}",
            ]
        ).strip()

    return f"(unknown subject_type: {st})"


def build_seo_generation_message(
    db: Session,
    *,
    ecosystem_id: int,
    subject_type: str,
    subject_id: int,
    canonical_path: str,
) -> tuple[str, Optional[int]]:
    """
    Build a task message for the Summarizer agent to generate SEO metadata.

    Returns:
      (message, source_summary_id_if_present)
    """
    cfg = CascadingConfigManager(db)
    seo_cfg = cfg.get_setting(ecosystem_id, "seo_generation", default=None)
    if not isinstance(seo_cfg, dict) or not seo_cfg.get("enabled"):
        raise ValueError("seo_generation setting is missing or disabled")

    template = seo_cfg.get("prompt_template")
    if not isinstance(template, str) or not template.strip():
        raise ValueError("seo_generation.prompt_template is missing")

    summary_id, summary_context = _load_summary_context(db, subject_type=subject_type, subject_id=subject_id)
    subject_context = _load_subject_context(db, subject_type=subject_type, subject_id=subject_id)

    msg = template.format(
        subject_type=subject_type,
        subject_id=int(subject_id),
        canonical_path=(canonical_path or "").strip() or "",
        subject_context=subject_context,
        summary_context=summary_context,
    )
    return msg, summary_id


