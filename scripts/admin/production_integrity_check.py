#!/usr/bin/env python3
"""
Production Integrity Check - Comprehensive System Report

This script generates a comprehensive system health report for production diagnostics.
It uses the ComprehensiveSystemReportService to provide a unified view of:
- Infrastructure health (database, Redis, Celery, ChromaDB)
- Entity counts and seeded data verification
- Activity analysis and throughput metrics
- Error analysis and trends
- Task processing health
- Workflow execution status
- MCP tool performance
- System integrity checks
- Capacity metrics

Usage (via launcher):
    Launcher → Cloud Operations → GCP VM Manage → Production Integrity Check

Usage (direct):
    docker exec laborforge-dev-api-1 python -m scripts.admin.production_integrity_check

Exit codes:
    0 - All checks passed (HEALTHY)
    1 - Warnings detected (DEGRADED)
    2 - Critical issues detected (CRITICAL)
    3 - Script error
"""

import sys
import json
import os
import argparse
from datetime import datetime, timezone

# Ensure we can import modules
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def main():
    """Run comprehensive system report."""
    parser = argparse.ArgumentParser(description="Generate comprehensive system report")
    parser.add_argument(
        "--ecosystem-id",
        type=int,
        default=None,
        help="Filter to specific ecosystem (default: platform-wide)"
    )
    parser.add_argument(
        "--hours-back",
        type=int,
        default=24,
        help="Hours of history to analyze (default: 24)"
    )
    parser.add_argument(
        "--integrity-mode",
        choices=["light", "deep"],
        default="light",
        help="Integrity check mode (default: light)"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output as JSON instead of formatted text"
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Compact output (fewer details)"
    )
    args = parser.parse_args()

    try:
        # Import here to handle import errors gracefully
        from modules.database import SessionLocal
        from modules.services.comprehensive_system_report import (
            ComprehensiveSystemReportService,
            format_report_for_cli,
            ReportSection,
        )

        # Create database session
        db = SessionLocal()

        try:
            # Create service
            service = ComprehensiveSystemReportService(db, args.ecosystem_id)

            # Determine sections based on compact flag
            sections = None  # All sections
            if args.compact:
                sections = [
                    ReportSection.SUMMARY,
                    ReportSection.INFRASTRUCTURE,
                    ReportSection.ENTITIES,
                    ReportSection.ERRORS,
                    ReportSection.INTEGRITY,
                ]

            # Generate report
            report = service.generate_report(
                sections=sections,
                hours_back=args.hours_back,
                include_log_details=not args.compact,
                include_activity_details=not args.compact,
                integrity_mode=args.integrity_mode,
            )

            # Output
            if args.json:
                print(json.dumps(report.to_dict(), indent=2, default=str))
            else:
                print(format_report_for_cli(report))

            # Determine exit code
            if report.overall_status == "healthy":
                return 0
            elif report.overall_status == "degraded":
                print("\n[!] WARNINGS DETECTED - System may have minor issues")
                return 1
            else:  # critical
                print("\n[✗] CRITICAL ISSUES DETECTED - Immediate attention required")
                return 2

        finally:
            db.close()

    except ImportError as e:
        print(f"Import error: {e}")
        print("This script must be run inside the Docker container.")
        print("Usage: docker exec laborforge-dev-api-1 python -m scripts.admin.production_integrity_check")
        return 3
    except Exception as e:
        print(f"Script error: {e}")
        import traceback
        traceback.print_exc()
        return 3


if __name__ == "__main__":
    sys.exit(main())
