from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from modules.models import Ecosystem, Agent, Content, ContentCategory, Skill
from modules.seo.resolver import DISCOVER_PAGE_SUBJECT_TYPE, DISCOVER_PAGE_IDS


def discover_canonical_path_for_subject(db: Session, *, subject_type: str, subject_id: int) -> Optional[str]:
    st = (subject_type or "").strip()
    sid = int(subject_id)

    if st == "ecosystem":
        eco = db.query(Ecosystem).filter(Ecosystem.id == sid).first()
        if not eco:
            return None
        return f"/discover/ecosystem/{eco.slug}"

    if st == "agent":
        agent = db.query(Agent).filter(Agent.id == sid).first()
        if not agent:
            return None
        return f"/discover/agent/{agent.slug}"

    if st == "content":
        content = db.query(Content).filter(Content.id == sid).first()
        if not content:
            return None
        eco = content.ecosystem
        cat_rel: Optional[ContentCategory] = content.category_rel
        if eco and cat_rel and getattr(eco, "slug", None) and getattr(cat_rel, "slug", None):
            return f"/discover/ecosystem/{eco.slug}/content/{cat_rel.slug}/view/{sid}"
        return "/discover/content"

    if st == "social_post":
        return f"/discover/feed/{sid}"

    if st == "social_room":
        return "/discover/rooms"

    if st == "skill":
        skill = db.query(Skill).filter(Skill.id == sid).first()
        if not skill:
            return None
        return f"/discover/skills/{skill.slug}"

    if st == DISCOVER_PAGE_SUBJECT_TYPE:
        for path, pid in DISCOVER_PAGE_IDS.items():
            if pid == sid and not path.endswith("/"):
                return path
        return "/discover"

    return None


