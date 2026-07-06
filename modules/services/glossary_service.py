"""
Glossary Service with Cascading Multi-Tenant Resolution

Provides vocabulary management for agents across the platform.
Implements cascading resolution: ecosystem terms override platform terms.

Key features:
- Platform-wide terms (ecosystem_id=NULL) available to all ecosystems
- Ecosystem-specific terms override platform terms
- Fast cached lookups for agent conversations
- Alias resolution (synonyms map to canonical terms)
- Hierarchy support (broader/narrower relationships)
- Full-text search on definitions
"""

import logging
import re
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from modules.cache_manager import RedisCacheManager
from modules.models import GlossaryTerm, Agent, User

logger = logging.getLogger(__name__)


class GlossaryService:
    """
    High-performance glossary access with cascading resolution.

    Resolution order:
    1. Check ecosystem-specific term (exact match)
    2. Check ecosystem aliases
    3. Check platform-wide term (exact match)
    4. Check platform aliases
    5. Return not found

    Cache TTLs:
    - Term lookup: 30 minutes (frequently accessed)
    - Search results: 15 minutes
    - Platform terms: 1 hour (rarely change)
    """

    CACHE_TTL_LOOKUP = 1800      # 30 minutes
    CACHE_TTL_SEARCH = 900       # 15 minutes
    CACHE_TTL_PLATFORM = 3600    # 1 hour

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        """
        Initialize glossary service.

        Args:
            db: SQLAlchemy session
            ecosystem_id: Ecosystem context for resolution (None = platform only)
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.cache = RedisCacheManager()

    # =========================================================================
    # TERM LOOKUP (Primary Agent Interface)
    # =========================================================================

    def lookup_term(self, term: str) -> Optional[dict]:
        """
        Look up a term with cascading resolution.

        Resolution order:
        1. Ecosystem term (exact canonical match)
        2. Ecosystem term (alias match)
        3. Platform term (exact canonical match)
        4. Platform term (alias match)

        Args:
            term: The term to look up

        Returns:
            Term dict or None if not found
        """
        canonical = self._normalize_term(term)

        # Check cache
        cache_key = self._build_cache_key("lookup", canonical)
        cached = self.cache.get_json(cache_key)
        if cached is not None:
            return cached if cached else None

        result = None

        # 1. Check ecosystem-specific term (if ecosystem context provided)
        if self.ecosystem_id:
            result = self._find_term_in_scope(canonical, self.ecosystem_id)

        # 2. Check platform-wide term (ecosystem_id IS NULL)
        if not result:
            result = self._find_term_in_scope(canonical, None)

        # Cache result (even if None to avoid repeated lookups)
        self.cache.set_json(cache_key, result or {}, ttl=self.CACHE_TTL_LOOKUP)

        return result

    def _find_term_in_scope(
        self,
        canonical: str,
        ecosystem_id: Optional[int]
    ) -> Optional[dict]:
        """
        Find term within a specific scope (ecosystem or platform).

        Args:
            canonical: Normalized term to find
            ecosystem_id: Scope (None for platform-wide)

        Returns:
            Term dict or None
        """
        # Build base query for scope
        if ecosystem_id is None:
            scope_filter = GlossaryTerm.ecosystem_id.is_(None)
        else:
            scope_filter = GlossaryTerm.ecosystem_id == ecosystem_id

        # Try exact canonical match first
        term = self.db.query(GlossaryTerm).filter(
            scope_filter,
            GlossaryTerm.canonical_term == canonical,
            GlossaryTerm.archived_at.is_(None),
            GlossaryTerm.status != "deprecated"
        ).first()

        if term:
            return self._term_to_dict(term)

        # Try alias match
        # PostgreSQL JSONB array contains: aliases @> '["search_term"]'
        term = self.db.query(GlossaryTerm).filter(
            scope_filter,
            GlossaryTerm.aliases.contains([canonical]),
            GlossaryTerm.archived_at.is_(None),
            GlossaryTerm.status != "deprecated"
        ).first()

        if term:
            result = self._term_to_dict(term)
            result["matched_via_alias"] = True
            result["matched_alias"] = canonical
            return result

        return None

    def get_definition(self, term: str, short: bool = False) -> Optional[str]:
        """
        Get just the definition for a term (convenience method).

        Args:
            term: The term to look up
            short: Return short_definition if available

        Returns:
            Definition string or None
        """
        result = self.lookup_term(term)
        if not result:
            return None

        if short and result.get("short_definition"):
            return result["short_definition"]
        return result.get("definition")

    # =========================================================================
    # SEARCH
    # =========================================================================

    def search_terms(
        self,
        query: Optional[str] = None,
        domain: Optional[str] = None,
        include_platform: bool = True,
        include_deprecated: bool = False,
        limit: int = 50,
        offset: int = 0
    ) -> list[dict]:
        """
        Search glossary terms.

        Args:
            query: Text to search in term, definition, aliases
            domain: Filter by domain
            include_platform: Include platform-wide terms
            include_deprecated: Include deprecated terms
            limit: Maximum results
            offset: Pagination offset

        Returns:
            List of term dicts
        """
        conditions = [GlossaryTerm.archived_at.is_(None)]

        # Scope filter
        if self.ecosystem_id and include_platform:
            conditions.append(or_(
                GlossaryTerm.ecosystem_id == self.ecosystem_id,
                GlossaryTerm.ecosystem_id.is_(None)
            ))
        elif self.ecosystem_id:
            conditions.append(GlossaryTerm.ecosystem_id == self.ecosystem_id)
        else:
            conditions.append(GlossaryTerm.ecosystem_id.is_(None))

        if not include_deprecated:
            conditions.append(GlossaryTerm.status != "deprecated")

        if domain:
            conditions.append(GlossaryTerm.domain == domain)

        if query and query.strip():
            search_term = f"%{query.strip().lower()}%"
            conditions.append(or_(
                func.lower(GlossaryTerm.term).like(search_term),
                func.lower(GlossaryTerm.canonical_term).like(search_term),
                func.lower(GlossaryTerm.definition).like(search_term),
                func.lower(GlossaryTerm.short_definition).like(search_term),
            ))

        results = self.db.query(GlossaryTerm).filter(
            and_(*conditions)
        ).order_by(
            # Platform terms first, then alphabetically
            GlossaryTerm.ecosystem_id.is_(None).desc(),
            GlossaryTerm.term.asc()
        ).offset(offset).limit(limit).all()

        return [self._term_to_dict(t) for t in results]

    def count_terms(
        self,
        domain: Optional[str] = None,
        include_platform: bool = True,
        include_deprecated: bool = False
    ) -> int:
        """Count terms matching filters."""
        conditions = [GlossaryTerm.archived_at.is_(None)]

        if self.ecosystem_id and include_platform:
            conditions.append(or_(
                GlossaryTerm.ecosystem_id == self.ecosystem_id,
                GlossaryTerm.ecosystem_id.is_(None)
            ))
        elif self.ecosystem_id:
            conditions.append(GlossaryTerm.ecosystem_id == self.ecosystem_id)
        else:
            conditions.append(GlossaryTerm.ecosystem_id.is_(None))

        if not include_deprecated:
            conditions.append(GlossaryTerm.status != "deprecated")

        if domain:
            conditions.append(GlossaryTerm.domain == domain)

        return self.db.query(func.count(GlossaryTerm.id)).filter(
            and_(*conditions)
        ).scalar() or 0

    def list_domains(self) -> list[str]:
        """Get list of all domains in use."""
        conditions = [
            GlossaryTerm.archived_at.is_(None),
            GlossaryTerm.domain.isnot(None)
        ]

        if self.ecosystem_id:
            conditions.append(or_(
                GlossaryTerm.ecosystem_id == self.ecosystem_id,
                GlossaryTerm.ecosystem_id.is_(None)
            ))
        else:
            conditions.append(GlossaryTerm.ecosystem_id.is_(None))

        domains = self.db.query(GlossaryTerm.domain).filter(
            and_(*conditions)
        ).distinct().all()

        return sorted([d[0] for d in domains if d[0]])

    # =========================================================================
    # TERM MANAGEMENT
    # =========================================================================

    def add_term(
        self,
        term: str,
        definition: str,
        aliases: Optional[list[str]] = None,
        domain: Optional[str] = None,
        short_definition: Optional[str] = None,
        example: Optional[str] = None,
        notes: Optional[str] = None,
        broader_term: Optional[str] = None,
        tags: Optional[list[str]] = None,
        status: str = "approved",
        source_type: str = "manual",
        source_id: Optional[str] = None,
        added_by_agent_id: Optional[int] = None,
        added_by_user_id: Optional[int] = None,
        platform_wide: bool = False
    ) -> dict:
        """
        Add or update a glossary term.

        Args:
            term: The term to add
            definition: Full definition
            aliases: Synonym list
            domain: Knowledge domain
            short_definition: One-liner definition
            example: Usage example
            notes: Additional notes
            broader_term: Parent term (by name)
            tags: Categorization tags
            status: "draft", "approved", "deprecated"
            source_type: "manual", "extracted", "imported", "system"
            source_id: Reference to source
            added_by_agent_id: Agent that added
            added_by_user_id: User that added
            platform_wide: If True, add as platform term (ecosystem_id=NULL)

        Returns:
            Term dict with "created" bool
        """
        canonical = self._normalize_term(term)

        # Determine scope
        target_ecosystem_id = None if platform_wide else self.ecosystem_id

        # Check for existing
        existing = self.db.query(GlossaryTerm).filter(
            GlossaryTerm.ecosystem_id == target_ecosystem_id if target_ecosystem_id else GlossaryTerm.ecosystem_id.is_(None),
            GlossaryTerm.canonical_term == canonical,
            GlossaryTerm.archived_at.is_(None)
        ).first()

        if existing:
            # Update existing term
            existing.definition = definition
            if short_definition:
                existing.short_definition = short_definition
            if aliases:
                # Merge aliases
                existing_aliases = set(existing.aliases or [])
                for alias in aliases:
                    normalized = self._normalize_term(alias)
                    if normalized != canonical:
                        existing_aliases.add(normalized)
                existing.aliases = sorted(list(existing_aliases))
            if domain:
                existing.domain = domain
            if example:
                existing.example = example
            if notes:
                existing.notes = notes
            if tags:
                existing.tags = tags
            existing.status = status
            existing.updated_at = datetime.now(timezone.utc)

            self.db.commit()
            self._invalidate_term_cache(canonical)

            result = self._term_to_dict(existing)
            result["created"] = False
            return result

        # Resolve broader term if provided
        broader_term_id = None
        if broader_term:
            broader = self.lookup_term(broader_term)
            if broader:
                broader_term_id = broader["id"]

        # Normalize aliases
        normalized_aliases = []
        if aliases:
            for alias in aliases:
                normalized = self._normalize_term(alias)
                if normalized != canonical and normalized not in normalized_aliases:
                    normalized_aliases.append(normalized)

        # Create new term
        new_term = GlossaryTerm(
            ecosystem_id=target_ecosystem_id,
            term=term,
            canonical_term=canonical,
            definition=definition,
            short_definition=short_definition,
            aliases=sorted(normalized_aliases),
            domain=domain,
            example=example,
            notes=notes,
            broader_term_id=broader_term_id,
            tags=tags or [],
            status=status,
            source_type=source_type,
            source_id=source_id,
            added_by_agent_id=added_by_agent_id,
            added_by_user_id=added_by_user_id
        )

        self.db.add(new_term)
        self.db.commit()

        self._invalidate_term_cache(canonical)
        logger.info(f"Created glossary term: {term} (scope={'platform' if platform_wide else self.ecosystem_id})")

        result = self._term_to_dict(new_term)
        result["created"] = True
        return result

    def update_term(
        self,
        term_id: int,
        definition: Optional[str] = None,
        short_definition: Optional[str] = None,
        aliases: Optional[list[str]] = None,
        domain: Optional[str] = None,
        example: Optional[str] = None,
        notes: Optional[str] = None,
        status: Optional[str] = None,
        tags: Optional[list[str]] = None
    ) -> Optional[dict]:
        """Update an existing glossary term."""
        term = self.db.query(GlossaryTerm).filter(
            GlossaryTerm.id == term_id
        ).first()

        if not term:
            return None

        # Check scope access
        if term.ecosystem_id is not None and term.ecosystem_id != self.ecosystem_id:
            raise PermissionError("Cannot update term from different ecosystem")

        if definition is not None:
            term.definition = definition
        if short_definition is not None:
            term.short_definition = short_definition
        if aliases is not None:
            term.aliases = sorted([self._normalize_term(a) for a in aliases if self._normalize_term(a) != term.canonical_term])
        if domain is not None:
            term.domain = domain
        if example is not None:
            term.example = example
        if notes is not None:
            term.notes = notes
        if status is not None:
            term.status = status
        if tags is not None:
            term.tags = tags

        term.updated_at = datetime.now(timezone.utc)
        self.db.commit()

        self._invalidate_term_cache(term.canonical_term)
        return self._term_to_dict(term)

    def deprecate_term(
        self,
        term_id: int,
        reason: str,
        superseded_by: Optional[str] = None
    ) -> Optional[dict]:
        """
        Mark a term as deprecated.

        Args:
            term_id: Term to deprecate
            reason: Why deprecated, what to use instead
            superseded_by: Term name that replaces this one
        """
        term = self.db.query(GlossaryTerm).filter(
            GlossaryTerm.id == term_id
        ).first()

        if not term:
            return None

        term.status = "deprecated"
        term.deprecated_reason = reason

        if superseded_by:
            replacement = self.lookup_term(superseded_by)
            if replacement:
                term.superseded_by_id = replacement["id"]

        term.updated_at = datetime.now(timezone.utc)
        self.db.commit()

        self._invalidate_term_cache(term.canonical_term)
        return self._term_to_dict(term)

    def archive_term(self, term_id: int) -> bool:
        """Archive a term (soft delete)."""
        term = self.db.query(GlossaryTerm).filter(
            GlossaryTerm.id == term_id
        ).first()

        if not term:
            return False

        term.archived_at = datetime.now(timezone.utc)
        self.db.commit()

        self._invalidate_term_cache(term.canonical_term)
        logger.info(f"Archived glossary term: {term.term}")
        return True

    # =========================================================================
    # HIERARCHY
    # =========================================================================

    def get_narrower_terms(self, term_id: int) -> list[dict]:
        """Get terms that have this term as their broader term."""
        terms = self.db.query(GlossaryTerm).filter(
            GlossaryTerm.broader_term_id == term_id,
            GlossaryTerm.archived_at.is_(None)
        ).all()
        return [self._term_to_dict(t) for t in terms]

    def get_term_hierarchy(self, term_id: int) -> dict:
        """
        Get full hierarchy for a term.

        Returns:
            {
                "term": {...},
                "broader": {...} or None,
                "narrower": [{...}, ...]
            }
        """
        term = self.db.query(GlossaryTerm).filter(
            GlossaryTerm.id == term_id
        ).first()

        if not term:
            return {}

        result = {
            "term": self._term_to_dict(term),
            "broader": None,
            "narrower": []
        }

        if term.broader_term_id:
            broader = self.db.query(GlossaryTerm).filter(
                GlossaryTerm.id == term.broader_term_id
            ).first()
            if broader:
                result["broader"] = self._term_to_dict(broader)

        result["narrower"] = self.get_narrower_terms(term_id)

        return result

    # =========================================================================
    # STATISTICS
    # =========================================================================

    def get_stats(self) -> dict:
        """Get glossary statistics."""
        conditions = [GlossaryTerm.archived_at.is_(None)]

        if self.ecosystem_id:
            conditions.append(or_(
                GlossaryTerm.ecosystem_id == self.ecosystem_id,
                GlossaryTerm.ecosystem_id.is_(None)
            ))

        total = self.db.query(func.count(GlossaryTerm.id)).filter(
            and_(*conditions)
        ).scalar() or 0

        platform_count = self.db.query(func.count(GlossaryTerm.id)).filter(
            GlossaryTerm.ecosystem_id.is_(None),
            GlossaryTerm.archived_at.is_(None)
        ).scalar() or 0

        ecosystem_count = 0
        if self.ecosystem_id:
            ecosystem_count = self.db.query(func.count(GlossaryTerm.id)).filter(
                GlossaryTerm.ecosystem_id == self.ecosystem_id,
                GlossaryTerm.archived_at.is_(None)
            ).scalar() or 0

        domains = self.list_domains()

        return {
            "ecosystem_id": self.ecosystem_id,
            "total_terms": total,
            "platform_terms": platform_count,
            "ecosystem_terms": ecosystem_count,
            "domains": domains,
            "domain_count": len(domains)
        }

    # =========================================================================
    # INTERNAL HELPERS
    # =========================================================================

    def _normalize_term(self, term: str) -> str:
        """Normalize term for lookup/storage."""
        # Lowercase, strip, normalize whitespace
        normalized = term.lower().strip()
        normalized = re.sub(r'\s+', ' ', normalized)
        return normalized

    def list_platform_terms(
        self,
        *,
        domain: Optional[str] = None,
    ) -> list[dict]:
        """Return all approved platform-wide terms (``ecosystem_id IS NULL``).

        This is the fail-closed projection used by the public concepts surface:
        it queries platform terms only and never reads tenant rows, regardless of
        any ecosystem context on the service instance. Tenant glossary terms are
        never exposed here.
        """
        query = self.db.query(GlossaryTerm).filter(
            GlossaryTerm.ecosystem_id.is_(None),
            GlossaryTerm.status == "approved",
        )
        if domain:
            query = query.filter(GlossaryTerm.domain == domain)
        terms = query.order_by(GlossaryTerm.term.asc()).all()
        return [self._term_to_dict(t) for t in terms]

    def get_platform_term(self, term: str) -> Optional[dict]:
        """Return a single approved platform term by name/alias, or ``None``.

        Platform scope only — does not fall through to tenant terms even when the
        service was constructed with an ecosystem context.
        """
        return self._find_term_in_scope(self._normalize_term(term), None)

    def _term_to_dict(self, term: GlossaryTerm) -> dict:
        """Convert GlossaryTerm to dict."""
        return {
            "id": term.id,
            "ecosystem_id": term.ecosystem_id,
            "is_platform_term": term.is_platform_term,
            "term": term.term,
            "canonical_term": term.canonical_term,
            "definition": term.definition,
            "short_definition": term.short_definition,
            "aliases": term.aliases or [],
            "domain": term.domain,
            "tags": term.tags or [],
            "example": term.example,
            "notes": term.notes,
            "broader_term_id": term.broader_term_id,
            "related_entity_id": term.related_entity_id,
            "status": term.status,
            "deprecated_reason": term.deprecated_reason,
            "superseded_by_id": term.superseded_by_id,
            "source_type": term.source_type,
            "source_id": term.source_id,
            "created_at": term.created_at.isoformat() if term.created_at else None,
            "updated_at": term.updated_at.isoformat() if term.updated_at else None,
        }

    def _build_cache_key(self, operation: str, term: str) -> str:
        """Build cache key for glossary operations."""
        eco_part = str(self.ecosystem_id) if self.ecosystem_id else "platform"
        return self.cache.build_key("glossary", operation, eco_part, term)

    def _invalidate_term_cache(self, canonical_term: str):
        """Invalidate cache for a specific term."""
        # Invalidate for this ecosystem context
        key = self._build_cache_key("lookup", canonical_term)
        self.cache.delete(key)

        # Also invalidate platform cache if applicable
        if self.ecosystem_id:
            platform_key = self.cache.build_key("glossary", "lookup", "platform", canonical_term)
            self.cache.delete(platform_key)

    def invalidate_all_cache(self):
        """Invalidate all glossary caches."""
        pattern = self.cache.build_key("glossary", "*")
        self.cache.delete_pattern(pattern)
        logger.info("Invalidated all glossary cache")
