"""
MCP Server Audit Report Generator

Generates audit reports in various formats:
- JSON (machine-readable)
- Markdown (human-readable)
- YAML (configuration-friendly)
- Console (colorized terminal output)

Reports include:
- Per-server grades and scores
- Issues with recommendations
- Platform-wide summary
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Any, Optional
import yaml

from modules.mcp_servers._audit.rubric import (
    AuditScore,
    Grade,
    IssueSeverity,
)

logger = logging.getLogger(__name__)


class ReportGenerator:
    """
    Generates audit reports in multiple formats.
    """

    # ANSI color codes for console output
    COLORS = {
        "reset": "\033[0m",
        "bold": "\033[1m",
        "red": "\033[91m",
        "green": "\033[92m",
        "yellow": "\033[93m",
        "blue": "\033[94m",
        "magenta": "\033[95m",
        "cyan": "\033[96m",
    }

    # Grade colors
    GRADE_COLORS = {
        Grade.A: "green",
        Grade.B: "cyan",
        Grade.C: "yellow",
        Grade.D: "magenta",
        Grade.F: "red",
    }

    def __init__(self, output_dir: Optional[Path] = None):
        """
        Initialize the report generator.

        Args:
            output_dir: Directory for output files (default: logs/mcp_audit/)
        """
        self.output_dir = output_dir or Path("logs/mcp_audit")
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def generate_server_report(
        self,
        score: AuditScore,
        format: str = "markdown",
    ) -> str:
        """
        Generate a report for a single server.

        Args:
            score: AuditScore for the server
            format: Output format ('json', 'markdown', 'yaml', 'console')

        Returns:
            Report string
        """
        if format == "json":
            return self._generate_json_report(score)
        elif format == "yaml":
            return self._generate_yaml_report(score)
        elif format == "console":
            return self._generate_console_report(score)
        else:
            return self._generate_markdown_report(score)

    def generate_platform_report(
        self,
        scores: List[AuditScore],
        format: str = "markdown",
    ) -> str:
        """
        Generate a platform-wide report covering all servers.

        Args:
            scores: List of AuditScore for all servers
            format: Output format

        Returns:
            Report string
        """
        if format == "json":
            return self._generate_platform_json(scores)
        elif format == "yaml":
            return self._generate_platform_yaml(scores)
        elif format == "console":
            return self._generate_platform_console(scores)
        else:
            return self._generate_platform_markdown(scores)

    def save_report(
        self,
        content: str,
        filename: str,
        format: str = "markdown",
    ) -> Path:
        """
        Save a report to file.

        Args:
            content: Report content
            filename: Base filename (without extension)
            format: Format determines extension

        Returns:
            Path to saved file
        """
        extensions = {
            "json": ".json",
            "yaml": ".yaml",
            "markdown": ".md",
            "console": ".txt",
        }
        ext = extensions.get(format, ".txt")
        filepath = self.output_dir / f"{filename}{ext}"

        # Strip ANSI codes for file output
        if format == "console":
            content = self._strip_ansi(content)

        with open(filepath, "w", encoding="utf-8") as f:
            f.write(content)

        logger.info(f"Report saved to {filepath}")
        return filepath

    # ==========================================================================
    # JSON Format
    # ==========================================================================

    def _generate_json_report(self, score: AuditScore) -> str:
        """Generate JSON report for a server."""
        return json.dumps(score.to_dict(), indent=2, default=str)

    def _generate_platform_json(self, scores: List[AuditScore]) -> str:
        """Generate platform-wide JSON report."""
        data = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "summary": self._calculate_summary(scores),
            "servers": [s.to_dict() for s in scores],
        }
        return json.dumps(data, indent=2, default=str)

    # ==========================================================================
    # YAML Format
    # ==========================================================================

    def _generate_yaml_report(self, score: AuditScore) -> str:
        """Generate YAML report for a server."""
        data = {
            "server": score.server_name,
            "grade": score.grade.value,
            "total_score": round(score.total_score, 1),
            "tools_tested": score.tools_tested,
            "functionality": round(score.functionality.points_earned, 1),
            "security": round(score.security.points_earned, 1),
            "schema_quality": round(score.schema_quality.points_earned, 1),
            "code_quality": round(score.code_quality.points_earned, 1),
            "issues": [
                {
                    "severity": i.severity.value,
                    "tool": i.tool_name,
                    "issue": i.issue,
                }
                for i in score.all_issues
            ],
            "recommendations": self._generate_recommendations(score),
        }
        return yaml.dump(data, default_flow_style=False, sort_keys=False)

    def _generate_platform_yaml(self, scores: List[AuditScore]) -> str:
        """Generate platform-wide YAML report."""
        data = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "summary": self._calculate_summary(scores),
            "servers": [
                {
                    "name": s.server_name,
                    "grade": s.grade.value,
                    "score": round(s.total_score, 1),
                    "critical_issues": len(s.critical_issues),
                }
                for s in sorted(scores, key=lambda x: x.total_score, reverse=True)
            ],
        }
        return yaml.dump(data, default_flow_style=False, sort_keys=False)

    # ==========================================================================
    # Markdown Format
    # ==========================================================================

    def _generate_markdown_report(self, score: AuditScore) -> str:
        """Generate Markdown report for a server."""
        lines = [
            f"# MCP Server Audit: {score.display_name}",
            "",
            f"**Server:** {score.server_name}  ",
            f"**Grade:** {score.grade.value} ({round(score.total_score, 1)}/100)  ",
            f"**Tools Tested:** {score.tools_tested}  ",
            f"**Audit Date:** {score.audit_completed_at.strftime('%Y-%m-%d %H:%M UTC') if score.audit_completed_at else 'In Progress'}",
            "",
            "## Score Breakdown",
            "",
            "| Dimension | Score | Details |",
            "|-----------|-------|---------|",
            f"| Functionality | {round(score.functionality.points_earned, 1)}/30 | {score.functionality.checks_passed} passed, {score.functionality.checks_failed} failed |",
            f"| Security | {round(score.security.points_earned, 1)}/30 | {len(score.security.issues)} issues found |",
            f"| Schema Quality | {round(score.schema_quality.points_earned, 1)}/20 | {len(score.schema_quality.issues)} issues found |",
            f"| Code Quality | {round(score.code_quality.points_earned, 1)}/20 | {len(score.code_quality.issues)} issues found |",
            "",
        ]

        # Critical issues section
        if score.critical_issues:
            lines.extend([
                "## ⚠️ Critical Issues",
                "",
            ])
            for issue in score.critical_issues:
                lines.append(f"- **{issue.tool_name or 'Server'}**: {issue.issue}")
                if issue.recommendation:
                    lines.append(f"  - *Recommendation:* {issue.recommendation}")
            lines.append("")

        # High priority issues
        if score.high_issues:
            lines.extend([
                "## High Priority Issues",
                "",
            ])
            for issue in score.high_issues:
                lines.append(f"- **{issue.tool_name or 'Server'}**: {issue.issue}")
            lines.append("")

        # All issues by category
        lines.extend([
            "## Issues by Category",
            "",
        ])

        for category, dimension in [
            ("Functionality", score.functionality),
            ("Security", score.security),
            ("Schema Quality", score.schema_quality),
            ("Code Quality", score.code_quality),
        ]:
            if dimension.issues:
                lines.append(f"### {category}")
                lines.append("")
                for issue in dimension.issues:
                    severity_emoji = self._severity_emoji(issue.severity)
                    lines.append(f"- {severity_emoji} {issue.issue}")
                lines.append("")

        # Recommendations
        recommendations = self._generate_recommendations(score)
        if recommendations:
            lines.extend([
                "## Recommendations",
                "",
            ])
            for i, rec in enumerate(recommendations, 1):
                lines.append(f"{i}. {rec}")
            lines.append("")

        return "\n".join(lines)

    def _generate_platform_markdown(self, scores: List[AuditScore]) -> str:
        """Generate platform-wide Markdown report."""
        summary = self._calculate_summary(scores)

        lines = [
            "# MCP Server Platform Audit Report",
            "",
            f"**Generated:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}  ",
            f"**Servers Audited:** {summary['servers_audited']}  ",
            f"**Total Tools:** {summary['total_tools']}",
            "",
            "## Platform Health Overview",
            "",
            f"- **Average Score:** {summary['average_score']}/100",
            f"- **Servers with Grade A-B:** {summary['high_quality_servers']}",
            f"- **Servers with Critical Issues:** {summary['critical_servers']}",
            f"- **Total Critical Issues:** {summary['total_critical_issues']}",
            "",
            "## Server Grades",
            "",
            "| Server | Grade | Score | Critical | High |",
            "|--------|-------|-------|----------|------|",
        ]

        for score in sorted(scores, key=lambda x: x.total_score, reverse=True):
            lines.append(
                f"| {score.server_name} | {score.grade.value} | "
                f"{round(score.total_score, 1)} | {len(score.critical_issues)} | "
                f"{len(score.high_issues)} |"
            )

        lines.extend([
            "",
            "## Grade Distribution",
            "",
        ])

        grade_dist = summary["grade_distribution"]
        for grade in [Grade.A, Grade.B, Grade.C, Grade.D, Grade.F]:
            count = grade_dist.get(grade.value, 0)
            bar = "█" * count
            lines.append(f"- **{grade.value}:** {count} {bar}")

        lines.extend([
            "",
            "## Top Issues Across Platform",
            "",
        ])

        # Aggregate all critical and high issues
        all_critical = []
        all_high = []
        for score in scores:
            for issue in score.critical_issues:
                all_critical.append((score.server_name, issue))
            for issue in score.high_issues[:3]:  # Top 3 per server
                all_high.append((score.server_name, issue))

        if all_critical:
            lines.append("### Critical Issues")
            lines.append("")
            for server, issue in all_critical[:10]:
                lines.append(f"- **{server}**: {issue.issue}")
            lines.append("")

        if all_high:
            lines.append("### High Priority Issues")
            lines.append("")
            for server, issue in all_high[:10]:
                lines.append(f"- **{server}**: {issue.issue}")
            lines.append("")

        return "\n".join(lines)

    # ==========================================================================
    # Console Format
    # ==========================================================================

    def _generate_console_report(self, score: AuditScore) -> str:
        """Generate colorized console report for a server."""
        c = self.COLORS
        grade_color = c[self.GRADE_COLORS[score.grade]]

        lines = [
            "",
            f"{c['bold']}═══════════════════════════════════════════════════════════{c['reset']}",
            f"{c['bold']}  MCP SERVER AUDIT: {score.display_name}{c['reset']}",
            f"{c['bold']}═══════════════════════════════════════════════════════════{c['reset']}",
            "",
            f"  Server:  {score.server_name}",
            f"  Grade:   {grade_color}{c['bold']}{score.grade.value}{c['reset']} ({round(score.total_score, 1)}/100)",
            f"  Tools:   {score.tools_tested} tested",
            "",
            f"{c['bold']}  SCORES:{c['reset']}",
            f"    Functionality:  {self._progress_bar(score.functionality.points_earned, 30)} {round(score.functionality.points_earned, 1)}/30",
            f"    Security:       {self._progress_bar(score.security.points_earned, 30)} {round(score.security.points_earned, 1)}/30",
            f"    Schema Quality: {self._progress_bar(score.schema_quality.points_earned, 20)} {round(score.schema_quality.points_earned, 1)}/20",
            f"    Code Quality:   {self._progress_bar(score.code_quality.points_earned, 20)} {round(score.code_quality.points_earned, 1)}/20",
            "",
        ]

        if score.critical_issues:
            lines.append(f"  {c['red']}{c['bold']}⚠ CRITICAL ISSUES:{c['reset']}")
            for issue in score.critical_issues:
                lines.append(f"    {c['red']}• {issue.tool_name or 'Server'}: {issue.issue}{c['reset']}")
            lines.append("")

        if score.high_issues:
            lines.append(f"  {c['yellow']}{c['bold']}! HIGH PRIORITY:{c['reset']}")
            for issue in score.high_issues[:5]:
                lines.append(f"    {c['yellow']}• {issue.issue}{c['reset']}")
            lines.append("")

        lines.append(f"{c['bold']}═══════════════════════════════════════════════════════════{c['reset']}")
        lines.append("")

        return "\n".join(lines)

    def _generate_platform_console(self, scores: List[AuditScore]) -> str:
        """Generate colorized platform console report."""
        c = self.COLORS
        summary = self._calculate_summary(scores)

        lines = [
            "",
            f"{c['bold']}╔══════════════════════════════════════════════════════════════════╗{c['reset']}",
            f"{c['bold']}║              MCP SERVER PLATFORM AUDIT REPORT                    ║{c['reset']}",
            f"{c['bold']}╚══════════════════════════════════════════════════════════════════╝{c['reset']}",
            "",
            f"  {c['bold']}Platform Health:{c['reset']}",
            f"    Servers Audited:    {summary['servers_audited']}",
            f"    Total Tools:        {summary['total_tools']}",
            f"    Average Score:      {summary['average_score']}/100",
            f"    High Quality (A-B): {summary['high_quality_servers']}",
            "",
            f"  {c['bold']}Grade Distribution:{c['reset']}",
        ]

        grade_dist = summary["grade_distribution"]
        for grade in [Grade.A, Grade.B, Grade.C, Grade.D, Grade.F]:
            count = grade_dist.get(grade.value, 0)
            color = c[self.GRADE_COLORS[grade]]
            bar = "█" * count + "░" * (10 - count)
            lines.append(f"    {color}{grade.value}{c['reset']}: [{bar}] {count}")

        lines.extend([
            "",
            f"  {c['bold']}Server Scores:{c['reset']}",
            "",
        ])

        for score in sorted(scores, key=lambda x: x.total_score, reverse=True):
            grade_color = c[self.GRADE_COLORS[score.grade]]
            bar = self._progress_bar(score.total_score, 100)
            critical = f"{c['red']}!{len(score.critical_issues)}{c['reset']}" if score.critical_issues else ""
            lines.append(
                f"    {score.server_name:25} {grade_color}{score.grade.value}{c['reset']} "
                f"{bar} {round(score.total_score, 1):5.1f} {critical}"
            )

        lines.extend([
            "",
            f"{c['bold']}══════════════════════════════════════════════════════════════════{c['reset']}",
            "",
        ])

        return "\n".join(lines)

    # ==========================================================================
    # Helpers
    # ==========================================================================

    def _calculate_summary(self, scores: List[AuditScore]) -> Dict[str, Any]:
        """Calculate platform summary statistics."""
        if not scores:
            return {
                "servers_audited": 0,
                "total_tools": 0,
                "average_score": 0,
                "high_quality_servers": 0,
                "critical_servers": 0,
                "total_critical_issues": 0,
                "grade_distribution": {},
            }

        grade_dist = {}
        for grade in Grade:
            grade_dist[grade.value] = sum(1 for s in scores if s.grade == grade)

        return {
            "servers_audited": len(scores),
            "total_tools": sum(s.tools_tested for s in scores),
            "average_score": round(sum(s.total_score for s in scores) / len(scores), 1),
            "high_quality_servers": sum(1 for s in scores if s.grade in [Grade.A, Grade.B]),
            "critical_servers": sum(1 for s in scores if s.critical_issues),
            "total_critical_issues": sum(len(s.critical_issues) for s in scores),
            "grade_distribution": grade_dist,
        }

    def _generate_recommendations(self, score: AuditScore) -> List[str]:
        """Generate recommendations based on score."""
        recommendations = []

        # Functionality recommendations
        if score.functionality.points_earned < 25:
            recommendations.append("Review and fix failing tool executions")

        # Security recommendations
        if score.critical_issues:
            recommendations.append("Address critical security issues immediately")
        if score.security.points_earned < 20:
            recommendations.append("Implement input validation for all tools")

        # Schema recommendations
        if score.schema_quality.points_earned < 15:
            recommendations.append("Add required field definitions to input schemas")
            recommendations.append("Define output_schema for all tools (MCP 2025-11-25)")

        # Code quality recommendations
        if score.code_quality.points_earned < 15:
            recommendations.append("Follow BaseMCPServer framework patterns")
            recommendations.append("Ensure all tool methods are async")

        return recommendations

    def _severity_emoji(self, severity: IssueSeverity) -> str:
        """Get emoji for severity level."""
        return {
            IssueSeverity.CRITICAL: "🔴",
            IssueSeverity.HIGH: "🟠",
            IssueSeverity.MEDIUM: "🟡",
            IssueSeverity.LOW: "🟢",
            IssueSeverity.INFO: "ℹ️",
        }.get(severity, "•")

    def _progress_bar(self, value: float, max_value: float, width: int = 15) -> str:
        """Generate a text progress bar."""
        c = self.COLORS
        percentage = min(value / max_value, 1.0) if max_value > 0 else 0
        filled = int(width * percentage)

        if percentage >= 0.8:
            color = c["green"]
        elif percentage >= 0.6:
            color = c["cyan"]
        elif percentage >= 0.4:
            color = c["yellow"]
        else:
            color = c["red"]

        bar = "█" * filled + "░" * (width - filled)
        return f"{color}[{bar}]{c['reset']}"

    def _strip_ansi(self, text: str) -> str:
        """Strip ANSI color codes from text."""
        import re
        return re.sub(r'\033\[[0-9;]*m', '', text)


if __name__ == "__main__":
    # CLI interface for generating reports
    import argparse

    parser = argparse.ArgumentParser(description="Generate MCP audit reports")
    parser.add_argument(
        "--format",
        choices=["json", "yaml", "markdown", "console"],
        default="markdown",
        help="Output format",
    )
    parser.add_argument(
        "--output",
        help="Output file path",
    )

    args = parser.parse_args()

    # This would normally load scores from database
    print("Report generator CLI - run via run_audit.py for full functionality")
