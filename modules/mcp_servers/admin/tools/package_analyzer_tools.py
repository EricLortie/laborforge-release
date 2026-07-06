"""
Package Analyzer Tools Mixin (admin MCP server).

Exposes the unified import package analyzer as MCP tools so platform agents
(Guard, Auditor) can invoke it during scheduled check-ins and so external
operators can run it via MCP clients.

The actual analysis logic lives in `modules/import_package/analyzer.py`;
this mixin is a thin MCP wrapper that shapes the output for agent consumption
(compact summaries by default, with an explicit "full report" option).
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from modules.mcp_servers._framework import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class PackageAnalyzerToolsMixin:
    """
    MCP tools for pre-seed package analysis.

    Designed to be used by Guard during scheduled platform check-ins to
    monitor the seed tree for drift, stale rebrand text, slug misalignment,
    or newly-introduced security issues as the platform evolves.
    """

    # ------------------------------------------------------------------
    # Tool: analyze_package_imports
    # ------------------------------------------------------------------

    @mcp_tool(
        name="analyze_package_imports",
        description=(
            "Run the unified import analyzer across the platform's bundled "
            "package tree (imports/packages). Returns a compact summary with "
            "verdict (pass/escalate/reject) and counts. Pass `full_report=True` "
            "to get per-package details — use sparingly as the full report "
            "can be large."
        ),
        action_cost=2,
        title="Analyze Package Imports",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _analyze_package_imports(
        self,
        profile: Literal["seed", "strict"] = "seed",
        root: Optional[str] = None,
        full_report: bool = False,
        include_packages: Optional[List[str]] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Analyze all packages in the imports tree.

        # mcp-audit-exempt: enum
        # ``profile: Literal["seed","strict"]`` is intentional: this is an
        # admin / operator tool, not an autonomous-agent surface. The two
        # profiles are concrete analyzer modes with very different
        # severity thresholds; having an LLM pick one from natural language
        # would inject hallucination risk into a security tool. The
        # audit's "use natural language" recommendation doesn't apply to
        # admin-only operator tools.

        Args:
            profile: "seed" (default) for bundled platform content where
                security findings are informational, or "strict" for untrusted
                external uploads where security findings block.
            root: Override scan root. Defaults to imports/packages under the
                repo. Must be resolvable relative to the API working dir.
            full_report: If True, return per-package details. Default False
                returns just the summary + first 10 issues to keep the payload
                manageable for agents.
            include_packages: Optional list of package_id strings to filter
                the full_report output (ignored when full_report=False).
        """
        try:
            from modules.import_package.analyzer import (
                ANALYZER_VERSION,
                analyze_imports,
            )

            root_path = Path(root) if root else None
            report = analyze_imports(root=root_path, profile=profile)
            payload = report.to_dict()

            result: Dict[str, Any] = {
                "status": "success",
                "analyzer_version": ANALYZER_VERSION,
                "verdict": payload["verdict"],
                "profile": payload["profile"],
                "root": payload["root"],
                "generated_at": payload["generated_at"],
                "summary": payload["summary"],
            }

            # Always surface cross-package issues — they're the most
            # operationally actionable findings.
            result["cross_package_issues"] = payload["cross_package_issues"]

            # Surface the first non-pass packages so a quick call shows
            # exactly what needs attention.
            non_pass = [
                p for p in payload["packages"] if p["verdict"] != "pass"
            ]
            if non_pass:
                result["non_pass_packages_preview"] = non_pass[:10]
                result["non_pass_total"] = len(non_pass)

            if full_report:
                pkgs = payload["packages"]
                if include_packages:
                    allowed = set(include_packages)
                    pkgs = [p for p in pkgs if p["package_id"] in allowed]
                result["packages"] = pkgs

            return result

        except Exception as e:
            logger.exception("analyze_package_imports failed")
            return {
                "status": "error",
                "error": str(e),
            }

    # ------------------------------------------------------------------
    # Tool: get_package_analysis_summary
    # ------------------------------------------------------------------

    @mcp_tool(
        name="get_package_analysis_summary",
        description=(
            "Lightweight variant of analyze_package_imports that returns only "
            "the verdict + aggregate counts. Use for dashboards, health "
            "badges, or routine check-ins where per-package detail isn't needed."
        ),
        action_cost=1,
        title="Get Package Analysis Summary",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_package_analysis_summary(
        self,
        profile: Literal["seed", "strict"] = "seed",
        **kwargs,
    ) -> Dict[str, Any]:
        # mcp-audit-exempt: enum
        # Same rationale as analyze_package_imports above — admin /
        # operator tool, two concrete profiles, hallucination risk on a
        # security surface if an LLM were left to pick one freely.
        """Return only the top-level verdict + summary."""
        try:
            from modules.import_package.analyzer import (
                ANALYZER_VERSION,
                analyze_imports,
            )

            report = analyze_imports(profile=profile)
            return {
                "status": "success",
                "analyzer_version": ANALYZER_VERSION,
                "verdict": report.verdict,
                "profile": report.profile,
                "generated_at": report.generated_at,
                "summary": report.summary,
            }
        except Exception as e:
            logger.exception("get_package_analysis_summary failed")
            return {"status": "error", "error": str(e)}
