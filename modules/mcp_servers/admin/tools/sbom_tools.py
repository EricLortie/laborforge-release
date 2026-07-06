"""
SBOM Tools Mixin (admin MCP server).

Exposes CycloneDX SBOM generation as MCP tools so Guard, Auditor, and Admin
can query ecosystem composition during check-ins, audits, and security reviews.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from modules.mcp_servers._framework import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class SBOMToolsMixin:
    """MCP tools for Software Bill of Materials (CycloneDX 1.6) generation."""

    @mcp_tool(
        name="generate_ecosystem_sbom",
        description=(
            "Generate a CycloneDX 1.6 SBOM for an ecosystem. Returns agents, "
            "skills, workflows, jobs, MCP servers, their dependencies, and "
            "any active vulnerabilities (degraded entities, integrity issues). "
            "Use get_sbom_summary for check-in reports; use this for full "
            "compliance exports."
        ),
        action_cost=3,
        title="Generate Ecosystem SBOM",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _generate_ecosystem_sbom(
        self,
        ecosystem_id: int,
        include_tools: bool = False,
        redact: bool = False,
    ) -> str:
        """Generate a full CycloneDX 1.6 SBOM for an ecosystem.

        Args:
            ecosystem_id: Target ecosystem ID.
            include_tools: Include per-MCP-server discovered tools (larger payload).
            redact: Strip persona/instructions content for external sharing.

        Returns:
            CycloneDX JSON string, or a summary if the full payload is too large.
        """
        from modules.database import SessionLocal
        from modules.sbom.generator import generate_ecosystem_sbom, generate_sbom_summary

        db = SessionLocal()
        try:
            sbom = generate_ecosystem_sbom(
                db, ecosystem_id, include_tools=include_tools, redact=redact,
            )
            result = json.dumps(sbom, default=str)
            # If too large for MCP response, fall back to summary
            if len(result) > 100_000:
                summary = generate_sbom_summary(db, ecosystem_id)
                summary["_note"] = (
                    "Full SBOM exceeds MCP payload limit. Use HTTP endpoint "
                    "GET /api/ecosystems/{ecosystem_id}/sbom for full payload."
                )
                return json.dumps(summary, default=str)
            return result
        except Exception as e:
            logger.exception(f"SBOM generation failed: {e}")
            return json.dumps({"error": str(e)})
        finally:
            db.close()

    @mcp_tool(
        name="get_sbom_summary",
        description=(
            "Get a concise SBOM summary for an ecosystem. Returns component "
            "counts, vulnerability counts, signature coverage %, and "
            "dependency stats. Designed for Auditor check-in reports and "
            "Guard security reviews — much smaller than the full SBOM."
        ),
        action_cost=2,
        title="SBOM Summary",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_sbom_summary(
        self,
        ecosystem_id: int,
    ) -> str:
        """Get a concise SBOM summary.

        Args:
            ecosystem_id: Target ecosystem ID.

        Returns:
            JSON string with component counts, vulnerabilities, signature coverage.
        """
        from modules.database import SessionLocal
        from modules.sbom.generator import generate_sbom_summary

        db = SessionLocal()
        try:
            summary = generate_sbom_summary(db, ecosystem_id)
            return json.dumps(summary, default=str)
        except Exception as e:
            logger.exception(f"SBOM summary failed: {e}")
            return json.dumps({"error": str(e)})
        finally:
            db.close()
