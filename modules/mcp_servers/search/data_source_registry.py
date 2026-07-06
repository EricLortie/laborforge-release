"""
Data Source Registry

Manages known public APIs and data sources.
Loaded from YAML seed file and cached in memory.
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

logger = logging.getLogger(__name__)


@dataclass
class DataSourceAuth:
    """Authentication configuration for a data source."""
    type: str = "none"  # none, api_key, oauth, bearer
    header: Optional[str] = None
    signup_url: Optional[str] = None
    credential_slot: Optional[str] = None  # Maps to ecosystem credential


@dataclass
class DataSourcePagination:
    """Pagination configuration for a data source."""
    style: str = "offset"  # offset, cursor, page
    limit_param: str = "limit"
    offset_param: Optional[str] = None
    cursor_param: Optional[str] = None
    page_param: Optional[str] = None
    max_per_page: int = 100


@dataclass
class DataSource:
    """A known data source in the registry."""
    id: str
    name: str
    category: str
    base_url: str
    description: str = ""
    spec_url: Optional[str] = None
    auth: DataSourceAuth = field(default_factory=DataSourceAuth)
    pagination: DataSourcePagination = field(default_factory=DataSourcePagination)
    rate_limit: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    endpoints: List[str] = field(default_factory=list)  # Known endpoint paths
    enabled: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "base_url": self.base_url,
            "description": self.description,
            "spec_url": self.spec_url,
            "auth": {
                "type": self.auth.type,
                "header": self.auth.header,
                "signup_url": self.auth.signup_url,
                "credential_slot": self.auth.credential_slot,
            },
            "pagination": {
                "style": self.pagination.style,
                "limit_param": self.pagination.limit_param,
                "max_per_page": self.pagination.max_per_page,
            },
            "rate_limit": self.rate_limit,
            "tags": self.tags,
            "endpoints": self.endpoints,
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DataSource":
        auth_data = data.get("auth", {})
        auth = DataSourceAuth(
            type=auth_data.get("type", "none"),
            header=auth_data.get("header"),
            signup_url=auth_data.get("signup_url"),
            credential_slot=auth_data.get("credential_slot"),
        )

        pagination_data = data.get("pagination", {})
        pagination = DataSourcePagination(
            style=pagination_data.get("style", "offset"),
            limit_param=pagination_data.get("limit_param", "limit"),
            offset_param=pagination_data.get("offset_param"),
            cursor_param=pagination_data.get("cursor_param"),
            page_param=pagination_data.get("page_param"),
            max_per_page=pagination_data.get("max_per_page", 100),
        )

        return cls(
            id=data["id"],
            name=data["name"],
            category=data.get("category", "general"),
            base_url=data["base_url"],
            description=data.get("description", ""),
            spec_url=data.get("spec_url"),
            auth=auth,
            pagination=pagination,
            rate_limit=data.get("rate_limit"),
            tags=data.get("tags", []),
            endpoints=data.get("endpoints", []),
            enabled=data.get("enabled", True),
        )


class DataSourceRegistry:
    """
    Registry of known data sources.

    Sources are loaded from YAML seed file and can be supplemented
    with dynamically discovered sources.
    """

    def __init__(self):
        self._sources: Dict[str, DataSource] = {}
        self._loaded = False

    def _ensure_loaded(self):
        """Load sources from YAML if not already loaded."""
        if self._loaded:
            return

        self._load_from_yaml()
        self._loaded = True

    def _load_from_yaml(self):
        """Load data sources from YAML seed file."""
        # Try multiple possible paths
        yaml_paths = [
            Path("imports/packages/platform/system/data_sources.yaml"),
            Path("/app/imports/packages/platform/system/data_sources.yaml"),
        ]

        for yaml_path in yaml_paths:
            if yaml_path.exists():
                try:
                    with open(yaml_path) as f:
                        data = yaml.safe_load(f)

                    sources = data.get("sources", [])
                    for source_data in sources:
                        try:
                            source = DataSource.from_dict(source_data)
                            self._sources[source.id] = source
                        except Exception as e:
                            logger.warning(f"Failed to load source {source_data.get('id')}: {e}")

                    logger.info(f"Loaded {len(self._sources)} data sources from {yaml_path}")
                    return
                except Exception as e:
                    logger.warning(f"Failed to load data sources from {yaml_path}: {e}")

        logger.warning("No data sources YAML file found")

    def get(self, source_id: str) -> Optional[DataSource]:
        """Get a data source by ID."""
        self._ensure_loaded()
        return self._sources.get(source_id)

    def list_all(self) -> List[DataSource]:
        """List all enabled data sources."""
        self._ensure_loaded()
        return [s for s in self._sources.values() if s.enabled]

    def search(
        self,
        query: Optional[str] = None,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
    ) -> List[DataSource]:
        """
        Search for data sources matching criteria.

        Args:
            query: Text to match against name, description, tags
            category: Filter by category
            tags: Filter by tags (any match)

        Returns:
            Matching data sources sorted by relevance
        """
        self._ensure_loaded()
        results = []

        for source in self._sources.values():
            if not source.enabled:
                continue

            # Category filter
            if category and source.category != category:
                continue

            # Tags filter (any match)
            if tags:
                if not any(t in source.tags for t in tags):
                    continue

            # Query matching - tokenize query for multi-word search
            score = 0
            if query:
                # Tokenize query into terms (split on spaces, filter short words)
                query_terms = [t.lower() for t in query.split() if len(t) >= 3]
                if not query_terms:
                    query_terms = [query.lower()]

                name_lower = source.name.lower()
                desc_lower = source.description.lower()
                cat_lower = source.category.lower()
                tags_lower = [t.lower() for t in source.tags]

                for term in query_terms:
                    # Check name (highest weight)
                    if term in name_lower:
                        score += 10

                    # Check description
                    if term in desc_lower:
                        score += 5

                    # Check tags (exact match bonus)
                    for tag in tags_lower:
                        if term == tag:
                            score += 5  # Exact tag match
                        elif term in tag:
                            score += 3  # Partial tag match

                    # Check category
                    if term in cat_lower:
                        score += 2

                # Skip if no match
                if score == 0:
                    continue
            else:
                score = 1  # Default score for unfiltered results

            results.append((source, score))

        # Sort by score descending
        results.sort(key=lambda x: x[1], reverse=True)
        return [r[0] for r in results]

    def add_discovered(self, source: DataSource):
        """Add a dynamically discovered source to the registry."""
        self._ensure_loaded()
        self._sources[source.id] = source

    def categories(self) -> List[str]:
        """Get list of unique categories."""
        self._ensure_loaded()
        return sorted(set(s.category for s in self._sources.values()))


# Singleton instance
_registry: Optional[DataSourceRegistry] = None


def get_data_source_registry() -> DataSourceRegistry:
    """Get singleton data source registry."""
    global _registry
    if _registry is None:
        _registry = DataSourceRegistry()
    return _registry
