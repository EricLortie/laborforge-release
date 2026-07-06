#!/usr/bin/env python3
"""
MCP System Validation Script

Validates all MCP servers are healthy and have discovered their tools.
Can be run standalone or called from the reset process.

Usage:
    docker exec api-1 python scripts/validate_mcp_system.py
    docker exec api-1 python scripts/validate_mcp_system.py --ecosystem-id 1
    docker exec api-1 python scripts/validate_mcp_system.py --fail-on-critical
    docker exec api-1 python scripts/validate_mcp_system.py --json
"""

import sys
import argparse
import json
import logging

# Add app root to path
sys.path.insert(0, '/app')

from modules.mcp.validation import (
    validate_mcp_servers_sync,
    log_validation_results,
    generate_validation_report,
    ServerCriticality
)
from modules.database import SessionLocal

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(description='Validate MCP server health and tool discovery')
    parser.add_argument('--ecosystem-id', type=int, help='Only validate servers for this ecosystem')
    parser.add_argument('--fail-on-critical', action='store_true', 
                        help='Exit with code 1 if any critical server fails')
    parser.add_argument('--fail-on-important', action='store_true',
                        help='Exit with code 1 if any important server fails')
    parser.add_argument('--json', action='store_true', help='Output results as JSON')
    parser.add_argument('--quiet', action='store_true', help='Only output final status')
    
    args = parser.parse_args()
    
    # Run validation
    db = SessionLocal()
    try:
        results = validate_mcp_servers_sync(db, args.ecosystem_id)
    finally:
        db.close()
    
    # Output results
    if args.json:
        # Convert dataclasses to dicts for JSON serialization
        output = {
            'success': results['success'],
            'total_servers': results['total_servers'],
            'total_tools': results['total_tools'],
            'summary': results['summary'],
            'critical_failures': [
                {
                    'server_id': h.server_id,
                    'server_name': h.server_name,
                    'instance_name': h.instance_name,
                    'url': h.url,
                    'reachable': h.reachable,
                    'tools_discovered': h.tools_discovered,
                    'error': h.error
                }
                for h in results['critical_failures']
            ],
            'important_failures': [
                {
                    'server_id': h.server_id,
                    'server_name': h.server_name,
                    'instance_name': h.instance_name,
                    'url': h.url,
                    'reachable': h.reachable,
                    'tools_discovered': h.tools_discovered,
                    'error': h.error
                }
                for h in results['important_failures']
            ],
            'healthy_servers': [
                {
                    'server_id': h.server_id,
                    'server_name': h.server_name,
                    'instance_name': h.instance_name,
                    'tools_discovered': h.tools_discovered,
                    'response_time_ms': h.response_time_ms
                }
                for h in results['healthy_servers']
            ]
        }
        print(json.dumps(output, indent=2))
    elif args.quiet:
        if results['success']:
            print(f"OK: {results['total_tools']} tools from {len(results['healthy_servers'])} servers")
        else:
            print(f"FAILED: {len(results['critical_failures'])} critical failures")
    else:
        # Full report
        log_validation_results(results, logger)
        print("\n" + generate_validation_report(results))
    
    # Determine exit code
    if args.fail_on_critical and results['critical_failures']:
        logger.error("Exiting with error: Critical MCP servers failed")
        return 1
    
    if args.fail_on_important and (results['critical_failures'] or results['important_failures']):
        logger.error("Exiting with error: Important MCP servers failed")
        return 1
    
    return 0


if __name__ == '__main__':
    sys.exit(main())
