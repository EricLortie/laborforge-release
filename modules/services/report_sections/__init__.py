"""
Report Section Renderers

Modular, reusable components for generating report sections.
Each section renderer is independent and can be composed into
different report types.

Section Registry Pattern:
- Sections are registered by name
- Each section has a renderer function and metadata
- Reports compose sections based on configuration
- New sections can be added without modifying core service

Usage:
    from modules.services.report_sections import SECTION_REGISTRY, render_section

    # Render a specific section
    data = await render_section("conversations", db, ecosystem_id, period_start, period_end, config)

    # Get all available sections
    sections = list(SECTION_REGISTRY.keys())
"""

from modules.services.report_sections.registry import (
    SECTION_REGISTRY,
    register_section,
    render_section,
    get_section_metadata,
    list_sections,
    get_sections_for_report,
)

from modules.services.report_sections.base import (
    SectionRenderer,
    SectionMetadata,
    SectionResult,
)

# Import all section renderers to register them
from modules.services.report_sections import core_sections
from modules.services.report_sections import federation_section
from modules.services.report_sections import agent_section
from modules.services.report_sections import discoveries_section
from modules.services.report_sections import timeline_activity_section
from modules.services.report_sections import entity_report_base
from modules.services.report_sections import agent_activity_section
from modules.services.report_sections import welcome_narrative_section

__all__ = [
    "SECTION_REGISTRY",
    "register_section",
    "render_section",
    "get_section_metadata",
    "list_sections",
    "get_sections_for_report",
    "SectionRenderer",
    "SectionMetadata",
    "SectionResult",
]
