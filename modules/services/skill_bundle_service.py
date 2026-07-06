"""
SkillBundleService

Discovery, resolution, and inspection of ``SkillBundle`` rows. Bundles
group related skills (e.g., a research-report bundle: plan + research +
draft + review) and resolve via the same cascading lookup as Skills:
ecosystem → admin (system) → public.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, or_, func
from sqlalchemy.orm import Session

from modules.models import Skill, SkillBundle, SkillBundleMember
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.skill_service import SkillService

logger = logging.getLogger(__name__)


class SkillBundleService:
    """Read + light-write API for skill bundles."""

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        # Normalise falsy non-integer values (e.g. "" from header-parsing paths)
        # to None so cascading queries use IS NULL / IS NOT NULL rather than
        # trying to bind an empty string against an integer column.
        self.ecosystem_id = ecosystem_id if ecosystem_id else None
        self._skill_service = SkillService(db=db, ecosystem_id=self.ecosystem_id)

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    def list_accessible_bundles(
        self,
        *,
        category: Optional[str] = None,
        search: Optional[str] = None,
        include_system: bool = True,
        include_public: bool = True,
        active_only: bool = True,
        limit: int = 100,
        offset: int = 0,
    ) -> List[SkillBundle]:
        """Cascading list: ecosystem → admin/system → public."""
        conditions = [SkillBundle.ecosystem_id == self.ecosystem_id]
        if include_system:
            conditions.append(
                and_(
                    SkillBundle.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                    SkillBundle.visibility == "system",
                )
            )
        if include_public:
            conditions.append(
                and_(
                    SkillBundle.visibility == "public",
                    SkillBundle.ecosystem_id != self.ecosystem_id,
                )
            )

        q = self.db.query(SkillBundle).filter(or_(*conditions))
        if active_only:
            q = q.filter(SkillBundle.is_active.is_(True))
        if category:
            q = q.filter(SkillBundle.category == category)
        if search:
            term = f"%{search.lower()}%"
            q = q.filter(
                or_(
                    func.lower(SkillBundle.name).like(term),
                    func.lower(SkillBundle.description).like(term),
                    func.lower(SkillBundle.slug).like(term),
                )
            )

        return q.order_by(SkillBundle.featured.desc(), SkillBundle.name).limit(limit).offset(offset).all()

    def resolve_bundle(self, slug: str, active_only: bool = True) -> Optional[SkillBundle]:
        """Cascading resolution by slug — same precedence as resolve_skill()."""
        base_filters = [SkillBundle.slug == slug]
        if active_only:
            base_filters.append(SkillBundle.is_active.is_(True))

        # 1. Ecosystem-specific
        b = (
            self.db.query(SkillBundle)
            .filter(*base_filters, SkillBundle.ecosystem_id == self.ecosystem_id)
            .first()
        )
        if b:
            return b

        # 2. System
        b = (
            self.db.query(SkillBundle)
            .filter(
                *base_filters,
                SkillBundle.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                SkillBundle.visibility == "system",
            )
            .first()
        )
        if b:
            return b

        # 3. Public
        b = (
            self.db.query(SkillBundle)
            .filter(
                *base_filters,
                SkillBundle.visibility == "public",
                SkillBundle.ecosystem_id != self.ecosystem_id,
            )
            .first()
        )
        return b

    def get_bundle_by_id(self, bundle_id: int) -> Optional[SkillBundle]:
        b = self.db.query(SkillBundle).filter(SkillBundle.id == bundle_id).first()
        if b is None:
            return None
        if b.ecosystem_id == self.ecosystem_id:
            return b
        if b.visibility == "system" and b.ecosystem_id == ADMIN_ECOSYSTEM_ID:
            return b
        if b.visibility == "public":
            return b
        return None

    # ------------------------------------------------------------------
    # Membership
    # ------------------------------------------------------------------

    def list_bundle_members(
        self,
        bundle_id: int,
    ) -> List[Dict[str, Any]]:
        """Return ordered members with skill metadata + role hints."""
        bundle = self.get_bundle_by_id(bundle_id)
        if bundle is None:
            return []

        members = (
            self.db.query(SkillBundleMember)
            .filter(SkillBundleMember.bundle_id == bundle.id)
            .order_by(SkillBundleMember.ordinal)
            .all()
        )

        out: List[Dict[str, Any]] = []
        for m in members:
            skill = self.db.query(Skill).filter(Skill.id == m.skill_id).first()
            if skill is None:
                continue
            out.append(
                {
                    "ordinal": m.ordinal,
                    "role": m.role,
                    "required": m.required,
                    "notes": m.notes,
                    "skill": {
                        "id": skill.id,
                        "slug": skill.slug,
                        "name": skill.name,
                        "description": skill.description,
                        "category": skill.category,
                        "version": skill.version,
                        "workflow_id": skill.workflow_id,
                    },
                }
            )
        return out

    def get_bundle_summary(self, bundle: SkillBundle) -> Dict[str, Any]:
        """Bundle metadata + member list — primary read response."""
        d = bundle.to_dict()
        d["members"] = self.list_bundle_members(bundle.id)
        d["member_count"] = len(d["members"])
        return d
