"""
Base classes for report section renderers.

Provides the foundation for creating modular, reusable report sections
that can be composed into different report types.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Any, Optional, List, Callable
from sqlalchemy.orm import Session


@dataclass
class SectionMetadata:
    """Metadata about a report section."""
    name: str
    display_name: str
    description: str
    default_priority: int = 50
    default_enabled: bool = True
    # Which report types this section is applicable to
    applicable_report_types: List[str] = field(default_factory=lambda: ["daily", "weekly", "monthly"])
    # Required data sources (for dependency management)
    required_sources: List[str] = field(default_factory=list)
    # Tags for filtering/grouping
    tags: List[str] = field(default_factory=list)


@dataclass
class SectionResult:
    """Result from rendering a report section."""
    name: str
    data: Dict[str, Any]
    markdown: str
    metrics: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    render_time_ms: float = 0.0


class SectionRenderer(ABC):
    """
    Base class for report section renderers.

    Each section renderer is responsible for:
    1. Querying relevant data for a time period
    2. Computing metrics and aggregations
    3. Generating markdown output
    """

    # Metadata about this section
    metadata: SectionMetadata

    @abstractmethod
    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        """
        Render this section for the given period.

        Args:
            db: Database session
            ecosystem_id: Ecosystem to generate report for
            period_start: Start of report period
            period_end: End of report period
            config: Section-specific configuration

        Returns:
            SectionResult with data, markdown, and metrics
        """
        pass

    def render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        """
        Generate markdown from section data.

        Override this method to customize markdown generation.
        Default implementation returns a simple key-value list.
        """
        lines = [f"## {self.metadata.display_name}", ""]
        for key, value in data.items():
            if not key.startswith("_"):  # Skip internal fields
                lines.append(f"- **{key.replace('_', ' ').title()}:** {value}")
        lines.append("")
        return "\n".join(lines)

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Extract key metrics from section data for the summary.

        Override this method to customize which metrics are included
        in the report's metrics_summary.
        """
        return {}
