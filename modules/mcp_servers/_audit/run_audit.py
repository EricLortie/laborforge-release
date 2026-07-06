"""
MCP Server Audit Runner

Main entry point for running MCP server audits.

Usage:
    # Run full audit on all servers
    docker exec laborforge-dev-api-1 python -m modules.mcp_servers._audit.run_audit

    # Audit single server
    docker exec laborforge-dev-api-1 python -m modules.mcp_servers._audit.run_audit --server admin

    # Static analysis only
    docker exec laborforge-dev-api-1 python -m modules.mcp_servers._audit.run_audit --static-only

    # Security tests only
    docker exec laborforge-dev-api-1 python -m modules.mcp_servers._audit.run_audit --security-only

    # Generate report in different format
    docker exec laborforge-dev-api-1 python -m modules.mcp_servers._audit.run_audit --format json
"""

import argparse
import asyncio
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from modules.database import SessionLocal
from modules.mcp_servers._audit.rubric import AuditRubric, AuditScore, Grade
from modules.mcp_servers._audit.static_analysis import StaticAnalyzer
from modules.mcp_servers._audit.functional_tests import FunctionalTester
from modules.mcp_servers._audit.security_tests import SecurityTester
from modules.mcp_servers._audit.report_generator import ReportGenerator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


class AuditRunner:
    """
    Orchestrates the full MCP server audit process.

    Coordinates:
    - Static analysis
    - Functional testing
    - Security testing
    - Report generation
    """

    # Server priority tiers for audit order
    TIER_1_SERVERS = ["admin", "diagnostics", "social", "collaboration"]
    TIER_2_SERVERS = ["content", "ontology", "memory", "workflow"]

    def __init__(
        self,
        ecosystem_id: int = 1,
        output_dir: Optional[Path] = None,
    ):
        """
        Initialize the audit runner.

        Args:
            ecosystem_id: Ecosystem ID for testing
            output_dir: Directory for output files
        """
        self.ecosystem_id = ecosystem_id
        self.output_dir = output_dir or Path("logs/mcp_audit")
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.db = SessionLocal()
        self.rubric = AuditRubric()
        self.report_generator = ReportGenerator(self.output_dir)

    def close(self):
        """Close database session."""
        self.db.close()

    async def audit_server(
        self,
        server_id: int,
        run_static: bool = True,
        run_functional: bool = True,
        run_security: bool = True,
    ) -> AuditScore:
        """
        Run full audit on a single server.

        Args:
            server_id: ID of the MCP server definition
            run_static: Run static analysis
            run_functional: Run functional tests
            run_security: Run security tests

        Returns:
            AuditScore for the server
        """
        from modules.models import MCPServerDefinition

        # Get server info
        server = self.db.query(MCPServerDefinition).filter(
            MCPServerDefinition.id == server_id
        ).first()

        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

        logger.info(f"Starting audit of {server.display_name} ({server.name})")

        # Initialize score
        score = self.rubric.create_score(
            server_id=server_id,
            server_name=server.name,
            display_name=server.display_name,
        )

        # Run static analysis
        if run_static:
            logger.info(f"  Running static analysis...")
            try:
                analyzer = StaticAnalyzer(self.db)
                static_result = analyzer.analyze_server(server_id)
                analyzer.apply_to_score(static_result, score)
                logger.info(f"  Static analysis complete: {static_result.tools_analyzed} tools analyzed")
            except Exception as e:
                logger.error(f"  Static analysis failed: {e}")

        # Run functional tests
        if run_functional:
            logger.info(f"  Running functional tests...")
            try:
                tester = FunctionalTester(self.db, self.ecosystem_id)
                func_result = await tester.test_server(server_id)
                tester.apply_to_score(func_result, score)
                logger.info(
                    f"  Functional tests complete: "
                    f"{func_result.tools_passed}/{func_result.tools_tested} passed"
                )
            except Exception as e:
                logger.error(f"  Functional tests failed: {e}")

        # Run security tests
        if run_security:
            logger.info(f"  Running security tests...")
            try:
                sec_tester = SecurityTester(self.db, self.ecosystem_id)
                sec_result = await sec_tester.test_server(server_id)
                sec_tester.apply_to_score(sec_result, score)
                logger.info(
                    f"  Security tests complete: "
                    f"{sec_result.injection_blocked}/{sec_result.injection_tests_run} injections blocked"
                )
            except Exception as e:
                logger.error(f"  Security tests failed: {e}")

        # Finalize score
        score = self.rubric.finalize_score(score)

        logger.info(
            f"  Audit complete: Grade {score.grade.value} ({round(score.total_score, 1)}/100)"
        )

        return score

    async def audit_all_servers(
        self,
        run_static: bool = True,
        run_functional: bool = True,
        run_security: bool = True,
        tier: Optional[int] = None,
    ) -> List[AuditScore]:
        """
        Run audit on all MCP servers.

        Args:
            run_static: Run static analysis
            run_functional: Run functional tests
            run_security: Run security tests
            tier: Only audit servers in specified tier (1, 2, or None for all)

        Returns:
            List of AuditScore for all servers
        """
        from modules.models import MCPServerDefinition

        # Get all internal servers
        query = self.db.query(MCPServerDefinition).filter(
            MCPServerDefinition.is_internal == True
        )

        servers = query.all()
        logger.info(f"Found {len(servers)} internal MCP servers")

        # Filter by tier if specified
        if tier == 1:
            servers = [s for s in servers if s.name in self.TIER_1_SERVERS]
        elif tier == 2:
            servers = [s for s in servers if s.name in self.TIER_2_SERVERS]

        # Sort by priority
        def priority_key(s):
            if s.name in self.TIER_1_SERVERS:
                return (0, self.TIER_1_SERVERS.index(s.name))
            elif s.name in self.TIER_2_SERVERS:
                return (1, self.TIER_2_SERVERS.index(s.name))
            return (2, s.name)

        servers = sorted(servers, key=priority_key)

        scores = []
        for server in servers:
            try:
                score = await self.audit_server(
                    server.id,
                    run_static=run_static,
                    run_functional=run_functional,
                    run_security=run_security,
                )
                scores.append(score)
            except Exception as e:
                logger.error(f"Failed to audit {server.name}: {e}")

        return scores

    def run_static_analysis_only(self) -> dict:
        """
        Run only static analysis across all servers.

        Returns:
            Platform summary dictionary
        """
        analyzer = StaticAnalyzer(self.db)
        return analyzer.get_platform_summary()

    async def run_audit(
        self,
        server_name: Optional[str] = None,
        run_static: bool = True,
        run_functional: bool = True,
        run_security: bool = True,
        tier: Optional[int] = None,
        format: str = "console",
        save_report: bool = True,
    ) -> List[AuditScore]:
        """
        Main audit entry point.

        Args:
            server_name: Specific server to audit (or None for all)
            run_static: Run static analysis
            run_functional: Run functional tests
            run_security: Run security tests
            tier: Only audit servers in specified tier
            format: Output format (json, yaml, markdown, console)
            save_report: Save report to file

        Returns:
            List of AuditScore
        """
        logger.info("=" * 60)
        logger.info("MCP SERVER AUDIT")
        logger.info("=" * 60)

        start_time = datetime.now(timezone.utc)

        if server_name:
            # Audit single server
            from modules.models import MCPServerDefinition

            server = self.db.query(MCPServerDefinition).filter(
                MCPServerDefinition.name == server_name
            ).first()

            if not server:
                raise ValueError(f"Server '{server_name}' not found")

            score = await self.audit_server(
                server.id,
                run_static=run_static,
                run_functional=run_functional,
                run_security=run_security,
            )
            scores = [score]

            # Generate server report
            report = self.report_generator.generate_server_report(score, format)
            print(report)

            if save_report:
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                self.report_generator.save_report(
                    report,
                    f"audit_{server_name}_{timestamp}",
                    format,
                )
        else:
            # Audit all servers
            scores = await self.audit_all_servers(
                run_static=run_static,
                run_functional=run_functional,
                run_security=run_security,
                tier=tier,
            )

            # Generate platform report
            report = self.report_generator.generate_platform_report(scores, format)
            print(report)

            if save_report:
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                self.report_generator.save_report(
                    report,
                    f"platform_audit_{timestamp}",
                    format,
                )

        end_time = datetime.now(timezone.utc)
        duration = (end_time - start_time).total_seconds()

        logger.info("")
        logger.info("=" * 60)
        logger.info(f"Audit completed in {duration:.1f} seconds")
        logger.info(f"Servers audited: {len(scores)}")
        logger.info(f"Average score: {sum(s.total_score for s in scores) / len(scores):.1f}" if scores else "N/A")
        logger.info("=" * 60)

        return scores


async def main():
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="MCP Server Audit Tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Full audit of all servers
  python -m modules.mcp_servers._audit.run_audit

  # Audit single server
  python -m modules.mcp_servers._audit.run_audit --server admin

  # Static analysis only
  python -m modules.mcp_servers._audit.run_audit --static-only

  # Security tests only
  python -m modules.mcp_servers._audit.run_audit --security-only

  # Audit tier 1 servers only
  python -m modules.mcp_servers._audit.run_audit --tier 1

  # Output as JSON
  python -m modules.mcp_servers._audit.run_audit --format json
        """,
    )

    parser.add_argument(
        "--server",
        help="Specific server name to audit",
    )
    parser.add_argument(
        "--tier",
        type=int,
        choices=[1, 2],
        help="Only audit servers in specified tier",
    )
    parser.add_argument(
        "--static-only",
        action="store_true",
        help="Run only static analysis",
    )
    parser.add_argument(
        "--functional-only",
        action="store_true",
        help="Run only functional tests",
    )
    parser.add_argument(
        "--security-only",
        action="store_true",
        help="Run only security tests",
    )
    parser.add_argument(
        "--skip-static",
        action="store_true",
        help="Skip static analysis",
    )
    parser.add_argument(
        "--skip-functional",
        action="store_true",
        help="Skip functional tests",
    )
    parser.add_argument(
        "--skip-security",
        action="store_true",
        help="Skip security tests",
    )
    parser.add_argument(
        "--format",
        choices=["json", "yaml", "markdown", "console"],
        default="console",
        help="Output format (default: console)",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Don't save report to file",
    )
    parser.add_argument(
        "--ecosystem-id",
        type=int,
        default=1,
        help="Ecosystem ID for testing (default: 1)",
    )
    parser.add_argument(
        "--summary-only",
        action="store_true",
        help="Show only platform summary (static analysis)",
    )

    args = parser.parse_args()

    # Determine what to run
    run_static = True
    run_functional = True
    run_security = True

    if args.static_only:
        run_functional = False
        run_security = False
    elif args.functional_only:
        run_static = False
        run_security = False
    elif args.security_only:
        run_static = False
        run_functional = False

    if args.skip_static:
        run_static = False
    if args.skip_functional:
        run_functional = False
    if args.skip_security:
        run_security = False

    # Run audit
    runner = AuditRunner(ecosystem_id=args.ecosystem_id)

    try:
        if args.summary_only:
            # Just show platform summary
            summary = runner.run_static_analysis_only()
            print("\nMCP Platform Summary:")
            print(f"  Total Servers: {summary['total_servers']}")
            print(f"  Total Tools: {summary['total_tools']}")
            print(f"\nSchema Issues:")
            for key, value in summary['schema_issues'].items():
                print(f"    {key}: {value}")
            if summary['duplicate_tool_names']:
                print(f"\nDuplicate Tool Names ({summary['duplicate_count']}):")
                for name in summary['duplicate_tool_names'][:10]:
                    print(f"    - {name}")
        else:
            await runner.run_audit(
                server_name=args.server,
                run_static=run_static,
                run_functional=run_functional,
                run_security=run_security,
                tier=args.tier,
                format=args.format,
                save_report=not args.no_save,
            )
    finally:
        runner.close()


if __name__ == "__main__":
    asyncio.run(main())
