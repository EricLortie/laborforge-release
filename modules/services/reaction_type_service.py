"""
Reaction Type Service

Centralized service for managing reaction types with cascading configuration.
Loads reaction types from:
1. System config (imports/system/reaction_types.yaml)
2. Ecosystem-specific overrides (ecosystem.settings.reaction_types)

Usage:
    from modules.services.reaction_type_service import (
        get_reaction_type_service,
        get_valid_reaction_slugs,
        is_valid_reaction,
    )

    # Get valid reaction slugs for an ecosystem
    slugs = get_valid_reaction_slugs(ecosystem_id)

    # Validate a reaction type
    if is_valid_reaction("appreciate", ecosystem_id):
        ...

    # Get full reaction type details
    service = get_reaction_type_service()
    reaction = service.get_reaction_type("appreciate", ecosystem_id)
"""

import logging
import os
from pathlib import Path
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field
from sqlalchemy.orm import Session

import yaml

from modules.database import SessionLocal
from modules.models import Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


@dataclass
class ReactionType:
    """Represents a reaction type configuration."""
    slug: str
    icon: str
    label: str
    description: str = ""
    category: str = "custom"
    display_order: int = 100
    enabled_by_default: bool = True
    is_system: bool = False
    analytics_weight: float = 1.0

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for API responses."""
        return {
            "slug": self.slug,
            "icon": self.icon,
            "label": self.label,
            "description": self.description,
            "category": self.category,
            "display_order": self.display_order,
            "is_system": self.is_system,
            "analytics_weight": self.analytics_weight,
        }


@dataclass
class ReactionCategory:
    """Represents a reaction category for grouping."""
    slug: str
    label: str
    description: str = ""
    color: str = "#888888"


@dataclass
class ReactionConfig:
    """Complete reaction configuration for an ecosystem."""
    reactions: List[ReactionType] = field(default_factory=list)
    categories: Dict[str, ReactionCategory] = field(default_factory=dict)
    allow_custom: bool = True
    max_custom: int = 5

    def get_valid_slugs(self) -> List[str]:
        """Get list of valid reaction slugs."""
        return [r.slug for r in self.reactions if r.enabled_by_default]

    def get_reaction(self, slug: str) -> Optional[ReactionType]:
        """Get reaction type by slug."""
        for r in self.reactions:
            if r.slug == slug:
                return r
        return None


class ReactionTypeService:
    """
    Service for managing reaction types.

    Implements cascading configuration:
    1. System config (imports/system/reaction_types.yaml)
    2. Admin ecosystem overrides (settings.reaction_types)
    3. Ecosystem-specific overrides (settings.reaction_types)

    Caches configurations to avoid repeated file/database lookups.
    """

    def __init__(self):
        self._system_config: Optional[ReactionConfig] = None
        self._ecosystem_cache: Dict[int, ReactionConfig] = {}
        self._cache_ttl = 300  # 5 minutes
        self._cache_timestamps: Dict[int, float] = {}
        from modules.import_path_resolver import get_system_file
        self._config_path = get_system_file("reaction_types.yaml")

    def _load_system_config(self, db: Optional[Session] = None) -> ReactionConfig:
        """
        Load system reaction types.

        Priority order:
        1. Database (admin ecosystem settings.reaction_types_config) - preferred
        2. YAML file (imports/system/reaction_types.yaml) - fallback
        3. Hardcoded defaults - emergency fallback

        This ensures consistency with other seeded configuration in the platform.
        """
        if self._system_config is not None:
            return self._system_config

        # Try loading from database first (seeded configuration)
        config = self._load_from_database(db)
        if config:
            self._system_config = config
            return self._system_config

        # Fall back to YAML file
        config = self._load_from_yaml()
        if config:
            self._system_config = config
            return self._system_config

        # Emergency fallback to hardcoded defaults
        logger.warning("No reaction types found in DB or YAML, using hardcoded defaults")
        self._system_config = self._get_fallback_config()
        return self._system_config

    def _load_from_database(self, db: Optional[Session] = None) -> Optional[ReactionConfig]:
        """Load reaction types from admin ecosystem settings (seeded data)."""
        close_session = False
        if db is None:
            db = SessionLocal()
            close_session = True

        try:
            admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if not admin_ecosystem or not admin_ecosystem.settings:
                return None

            reaction_config = admin_ecosystem.settings.get("reaction_types_config")
            if not reaction_config:
                return None

            data = reaction_config
            reactions = []
            for r in data.get("reaction_types", []):
                reactions.append(ReactionType(
                    slug=r["slug"],
                    icon=r.get("icon", ""),
                    label=r.get("label", r["slug"]),
                    description=r.get("description", ""),
                    category=r.get("category", "custom"),
                    display_order=r.get("display_order", 100),
                    enabled_by_default=r.get("enabled_by_default", True),
                    is_system=r.get("is_system", True),
                    analytics_weight=r.get("analytics_weight", 1.0),
                ))

            categories = {}
            for slug, cat in data.get("reaction_categories", {}).items():
                categories[slug] = ReactionCategory(
                    slug=slug,
                    label=cat.get("label", slug),
                    description=cat.get("description", ""),
                    color=cat.get("color", "#888888"),
                )

            customization = data.get("ecosystem_customization", {})

            logger.info(f"Loaded {len(reactions)} system reaction types from database")
            return ReactionConfig(
                reactions=reactions,
                categories=categories,
                allow_custom=customization.get("allow_custom_reactions", True),
                max_custom=customization.get("max_custom_reactions", 5),
            )

        except Exception as e:
            logger.debug(f"Could not load reaction types from database: {e}")
            return None
        finally:
            if close_session:
                db.close()

    def _load_from_yaml(self) -> Optional[ReactionConfig]:
        """Load reaction types from YAML file (fallback for non-seeded environments)."""
        try:
            with open(self._config_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)

            reactions = []
            for r in data.get("reaction_types", []):
                reactions.append(ReactionType(
                    slug=r["slug"],
                    icon=r.get("icon", ""),
                    label=r.get("label", r["slug"]),
                    description=r.get("description", ""),
                    category=r.get("category", "custom"),
                    display_order=r.get("display_order", 100),
                    enabled_by_default=r.get("enabled_by_default", True),
                    is_system=r.get("is_system", True),
                    analytics_weight=r.get("analytics_weight", 1.0),
                ))

            categories = {}
            for slug, cat in data.get("reaction_categories", {}).items():
                categories[slug] = ReactionCategory(
                    slug=slug,
                    label=cat.get("label", slug),
                    description=cat.get("description", ""),
                    color=cat.get("color", "#888888"),
                )

            customization = data.get("ecosystem_customization", {})

            logger.info(f"Loaded {len(reactions)} system reaction types from YAML")
            return ReactionConfig(
                reactions=reactions,
                categories=categories,
                allow_custom=customization.get("allow_custom_reactions", True),
                max_custom=customization.get("max_custom_reactions", 5),
            )

        except FileNotFoundError:
            logger.debug(f"Reaction types config not found at {self._config_path}")
            return None
        except Exception as e:
            logger.debug(f"Error loading reaction types from YAML: {e}")
            return None

    def _get_fallback_config(self) -> ReactionConfig:
        """Fallback config matching hardcoded values."""
        return ReactionConfig(
            reactions=[
                ReactionType("appreciate", "\U0001F44F", "Appreciate", "Show appreciation", "positive", 10, True, True, 1.0),
                ReactionType("curious", "\U0001F914", "Curious", "Want to learn more", "curious", 20, True, True, 1.2),
                ReactionType("insightful", "\U0001F4A1", "Insightful", "Valuable insight", "insightful", 30, True, True, 1.5),
                ReactionType("inspiring", "\U00002728", "Inspiring", "Sparks creativity", "positive", 40, True, True, 1.3),
                ReactionType("playful", "\U0001F604", "Playful", "Fun engagement", "social", 50, True, True, 0.8),
            ],
            categories={},
            allow_custom=True,
            max_custom=5,
        )

    def get_config(self, ecosystem_id: Optional[int] = None, db: Optional[Session] = None) -> ReactionConfig:
        """
        Get reaction configuration for an ecosystem.

        Merges system config with ecosystem-specific overrides.
        """
        import time

        # For no ecosystem, return system config
        if ecosystem_id is None:
            return self._load_system_config()

        # Check cache
        now = time.time()
        if ecosystem_id in self._ecosystem_cache:
            if now - self._cache_timestamps.get(ecosystem_id, 0) < self._cache_ttl:
                return self._ecosystem_cache[ecosystem_id]

        # Create session if not provided
        close_session = False
        if db is None:
            db = SessionLocal()
            close_session = True

        try:
            config = self._build_ecosystem_config(ecosystem_id, db)
            self._ecosystem_cache[ecosystem_id] = config
            self._cache_timestamps[ecosystem_id] = now
            return config
        finally:
            if close_session:
                db.close()

    def _build_ecosystem_config(self, ecosystem_id: int, db: Session) -> ReactionConfig:
        """Build config with ecosystem overrides."""
        base_config = self._load_system_config()

        # Start with copy of system reactions
        reactions = list(base_config.reactions)
        categories = dict(base_config.categories)

        # Get ecosystem settings
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem or not ecosystem.settings:
            return base_config

        reaction_settings = ecosystem.settings.get("reaction_types", {})
        if not reaction_settings:
            # Check admin ecosystem for cascade
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                admin_eco = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
                if admin_eco and admin_eco.settings:
                    reaction_settings = admin_eco.settings.get("reaction_types", {})

        if not reaction_settings:
            return base_config

        # Apply disabled reactions
        disabled = set(reaction_settings.get("disable", []))
        if disabled:
            reactions = [r for r in reactions if r.slug not in disabled]

        # Add custom reactions
        custom_reactions = reaction_settings.get("custom", [])
        for i, cr in enumerate(custom_reactions[:base_config.max_custom]):
            if not cr.get("slug") or not cr.get("icon") or not cr.get("label"):
                continue
            reactions.append(ReactionType(
                slug=cr["slug"],
                icon=cr.get("icon", ""),
                label=cr.get("label", cr["slug"]),
                description=cr.get("description", ""),
                category=cr.get("category", "custom"),
                display_order=cr.get("display_order", 100 + i),
                enabled_by_default=cr.get("enabled_by_default", True),
                is_system=False,
                analytics_weight=cr.get("analytics_weight", 1.0),
            ))

        # Sort by display_order
        reactions.sort(key=lambda r: r.display_order)

        return ReactionConfig(
            reactions=reactions,
            categories=categories,
            allow_custom=base_config.allow_custom,
            max_custom=base_config.max_custom,
        )

    def get_valid_slugs(self, ecosystem_id: Optional[int] = None, db: Optional[Session] = None) -> List[str]:
        """Get list of valid reaction slugs for an ecosystem."""
        config = self.get_config(ecosystem_id, db)
        return config.get_valid_slugs()

    def get_reaction_type(
        self,
        slug: str,
        ecosystem_id: Optional[int] = None,
        db: Optional[Session] = None
    ) -> Optional[ReactionType]:
        """Get a specific reaction type by slug."""
        config = self.get_config(ecosystem_id, db)
        return config.get_reaction(slug)

    def is_valid(
        self,
        slug: str,
        ecosystem_id: Optional[int] = None,
        db: Optional[Session] = None
    ) -> bool:
        """Check if a reaction slug is valid for an ecosystem."""
        return slug in self.get_valid_slugs(ecosystem_id, db)

    def get_all_reactions(
        self,
        ecosystem_id: Optional[int] = None,
        db: Optional[Session] = None
    ) -> List[Dict[str, Any]]:
        """Get all reaction types as dictionaries for API response."""
        config = self.get_config(ecosystem_id, db)
        return [r.to_dict() for r in config.reactions if r.enabled_by_default]

    def get_categories(
        self,
        ecosystem_id: Optional[int] = None,
        db: Optional[Session] = None
    ) -> Dict[str, Dict[str, Any]]:
        """Get reaction categories."""
        config = self.get_config(ecosystem_id, db)
        return {slug: {"label": cat.label, "description": cat.description, "color": cat.color}
                for slug, cat in config.categories.items()}

    def invalidate_cache(self, ecosystem_id: Optional[int] = None):
        """Invalidate cached configuration."""
        if ecosystem_id is not None:
            self._ecosystem_cache.pop(ecosystem_id, None)
            self._cache_timestamps.pop(ecosystem_id, None)
        else:
            self._ecosystem_cache.clear()
            self._cache_timestamps.clear()
            self._system_config = None


# Singleton instance
_reaction_type_service: Optional[ReactionTypeService] = None


def get_reaction_type_service() -> ReactionTypeService:
    """Get singleton ReactionTypeService instance."""
    global _reaction_type_service
    if _reaction_type_service is None:
        _reaction_type_service = ReactionTypeService()
    return _reaction_type_service


# Convenience functions
def get_valid_reaction_slugs(ecosystem_id: Optional[int] = None, db: Optional[Session] = None) -> List[str]:
    """Quick function to get valid reaction slugs."""
    return get_reaction_type_service().get_valid_slugs(ecosystem_id, db)


def is_valid_reaction(slug: str, ecosystem_id: Optional[int] = None, db: Optional[Session] = None) -> bool:
    """Quick function to validate a reaction slug."""
    return get_reaction_type_service().is_valid(slug, ecosystem_id, db)


def get_reaction_types(ecosystem_id: Optional[int] = None, db: Optional[Session] = None) -> List[Dict[str, Any]]:
    """Get all reaction types for API response."""
    return get_reaction_type_service().get_all_reactions(ecosystem_id, db)


__all__ = [
    "ReactionType",
    "ReactionCategory",
    "ReactionConfig",
    "ReactionTypeService",
    "get_reaction_type_service",
    "get_valid_reaction_slugs",
    "is_valid_reaction",
    "get_reaction_types",
]
