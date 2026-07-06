"""Backend page-section catalog (shape mirror of the frontend section registry).

See ``modules/services/page_sections/registry.py`` and
``docs/architecture/DYNAMIC_PAGES.md``.
"""

from modules.services.page_sections.registry import (
    REGISTRY,
    SECTION_TYPES,
    PropSpec,
    SectionSpec,
    ValidationResult,
    catalog_summary,
    validate_composition,
)

__all__ = [
    "REGISTRY",
    "SECTION_TYPES",
    "PropSpec",
    "SectionSpec",
    "ValidationResult",
    "catalog_summary",
    "validate_composition",
]
