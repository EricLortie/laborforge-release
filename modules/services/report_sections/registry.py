"""
Section Registry

Central registry for report section renderers.
Supports dynamic registration and composition of sections.
"""

import logging
import time
from datetime import datetime
from typing import Dict, Any, Optional, List, Type, Callable
from sqlalchemy.orm import Session

from modules.services.report_sections.base import (
    SectionRenderer,
    SectionMetadata,
    SectionResult,
)

logger = logging.getLogger(__name__)

# Global registry of section renderers
SECTION_REGISTRY: Dict[str, Type[SectionRenderer]] = {}


def register_section(name: str):
    """
    Decorator to register a section renderer.

    Usage:
        @register_section("conversations")
        class ConversationsSectionRenderer(SectionRenderer):
            ...
    """
    def decorator(cls: Type[SectionRenderer]):
        if not hasattr(cls, 'metadata'):
            raise ValueError(f"Section {name} must have 'metadata' attribute")
        SECTION_REGISTRY[name] = cls
        logger.debug(f"Registered section renderer: {name}")
        return cls
    return decorator


async def render_section(
    name: str,
    db: Session,
    ecosystem_id: int,
    period_start: datetime,
    period_end: datetime,
    config: Optional[Dict[str, Any]] = None,
) -> SectionResult:
    """
    Render a section by name.

    Args:
        name: Section name (e.g., "conversations", "agents")
        db: Database session
        ecosystem_id: Target ecosystem
        period_start: Report period start
        period_end: Report period end
        config: Section-specific configuration

    Returns:
        SectionResult with data, markdown, and metrics
    """
    if name not in SECTION_REGISTRY:
        return SectionResult(
            name=name,
            data={},
            markdown=f"## {name.title()}\n\n*Section not available*\n",
            error=f"Unknown section: {name}",
        )

    renderer_class = SECTION_REGISTRY[name]
    renderer = renderer_class()

    start_time = time.time()
    try:
        result = await renderer.render(
            db=db,
            ecosystem_id=ecosystem_id,
            period_start=period_start,
            period_end=period_end,
            config=config or {},
        )
        result.render_time_ms = (time.time() - start_time) * 1000
        return result
    except Exception as e:
        logger.exception(f"Error rendering section {name}: {e}")
        return SectionResult(
            name=name,
            data={},
            markdown=f"## {name.title()}\n\n*Error generating section*\n",
            error=str(e),
            render_time_ms=(time.time() - start_time) * 1000,
        )


def get_section_metadata(name: str) -> Optional[SectionMetadata]:
    """Get metadata for a registered section."""
    if name in SECTION_REGISTRY:
        return SECTION_REGISTRY[name].metadata
    return None


def list_sections(
    report_type: Optional[str] = None,
    tags: Optional[List[str]] = None,
) -> List[SectionMetadata]:
    """
    List available sections with optional filtering.

    Args:
        report_type: Filter by applicable report type
        tags: Filter by tags (any match)

    Returns:
        List of section metadata
    """
    sections = []
    for name, renderer_class in SECTION_REGISTRY.items():
        metadata = renderer_class.metadata

        # Filter by report type
        if report_type and report_type not in metadata.applicable_report_types:
            continue

        # Filter by tags
        if tags and not any(tag in metadata.tags for tag in tags):
            continue

        sections.append(metadata)

    return sorted(sections, key=lambda m: m.default_priority)


def get_sections_for_report(
    report_type: str,
    config: Dict[str, Any],
) -> List[str]:
    """
    Get ordered list of section names for a report type based on config.

    Args:
        report_type: Report type (daily, weekly, monthly, etc.)
        config: Report configuration with sections dict

    Returns:
        Ordered list of section names to render
    """
    sections_config = config.get("sections", {})
    section_order = config.get("section_order")

    if isinstance(section_order, list) and section_order:
        enabled_sections = []
        for index, name in enumerate(section_order):
            if name not in SECTION_REGISTRY:
                logger.warning(f"Configured report section '{name}' not in registry, skipping")
                continue
            metadata = SECTION_REGISTRY[name].metadata
            if report_type not in metadata.applicable_report_types:
                continue
            section_config = sections_config.get(name, {})
            if section_config.get("enabled", True):
                enabled_sections.append((section_config.get("priority", index), name))
        enabled_sections.sort(key=lambda x: x[0])
        return [name for _, name in enabled_sections]

    enabled_sections = []

    for name, renderer_class in SECTION_REGISTRY.items():
        metadata = renderer_class.metadata

        # Check if applicable to this report type
        if report_type not in metadata.applicable_report_types:
            continue

        # Check if enabled in config (default to metadata default)
        section_config = sections_config.get(name, {})
        enabled = section_config.get("enabled", metadata.default_enabled)

        if enabled:
            priority = section_config.get("priority", metadata.default_priority)
            enabled_sections.append((priority, name))

    # Sort by priority
    enabled_sections.sort(key=lambda x: x[0])
    return [name for _, name in enabled_sections]
