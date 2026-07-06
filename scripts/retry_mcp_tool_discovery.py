#!/usr/bin/env python3
"""
MCP Tool Discovery Retry Script

Re-runs tool discovery for MCP servers that are healthy but don't have tools.
Useful for recovery after containers restart.

Usage:
    docker exec api-1 python scripts/retry_mcp_tool_discovery.py
    docker exec api-1 python scripts/retry_mcp_tool_discovery.py --server-id 5
    docker exec api-1 python scripts/retry_mcp_tool_discovery.py --force-all
"""

import sys
import argparse
import asyncio
import logging
from datetime import datetime

# Add app root to path
sys.path.insert(0, '/app')

from modules.models import MCPServerInstance, MCPServerDefinition, MCPDiscoveredTool
from modules.database import SessionLocal
from modules.mcp.tool_discovery import get_tool_discovery_service

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


async def retry_tool_discovery(
    server_id: int = None,
    force_all: bool = False,
    only_empty: bool = True
) -> dict:
    """
    Retry tool discovery for MCP servers.
    
    Args:
        server_id: Specific server to retry (None = all servers)
        force_all: If True, retry all servers even if they have tools
        only_empty: If True (default), only retry servers with 0 tools
    
    Returns:
        Dict with results per server
    """
    db = SessionLocal()
    discovery_service = get_tool_discovery_service()
    results = {
        'servers_processed': 0,
        'servers_succeeded': 0,
        'servers_failed': 0,
        'total_tools_discovered': 0,
        'details': []
    }
    
    try:
        # Build query
        query = db.query(MCPServerInstance).filter(
            MCPServerInstance.enabled == True
        )
        
        if server_id:
            query = query.filter(MCPServerInstance.id == server_id)
        
        servers = query.all()
        
        if not servers:
            logger.warning("No enabled MCP servers found")
            return results
        
        logger.info(f"Found {len(servers)} enabled MCP servers")
        
        for server in servers:
            # Get definition for name
            definition = db.query(MCPServerDefinition).filter(
                MCPServerDefinition.id == server.definition_id
            ).first()
            server_name = definition.name if definition else "unknown"
            
            # Check current tool count
            current_tools = db.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id == server.id
            ).count()
            
            # Skip if has tools and not forcing
            if current_tools > 0 and not force_all and only_empty:
                logger.info(f"  [{server_name}] Skipping - already has {current_tools} tools")
                continue
            
            logger.info(f"  [{server_name}] Running tool discovery...")
            results['servers_processed'] += 1
            
            try:
                discovery_result = await discovery_service.discover_and_sync_tools(
                    server.id,
                    force_refresh=True
                )
                
                if discovery_result.get('success'):
                    tools_found = discovery_result.get('tools_discovered', 0)
                    results['servers_succeeded'] += 1
                    results['total_tools_discovered'] += tools_found
                    results['details'].append({
                        'server_id': server.id,
                        'server_name': server_name,
                        'success': True,
                        'tools_discovered': tools_found,
                        'tools_added': discovery_result.get('tools_added', 0),
                        'tools_updated': discovery_result.get('tools_updated', 0)
                    })
                    logger.info(f"    SUCCESS: {tools_found} tools discovered")
                else:
                    results['servers_failed'] += 1
                    error = discovery_result.get('error', 'Unknown error')
                    results['details'].append({
                        'server_id': server.id,
                        'server_name': server_name,
                        'success': False,
                        'error': error
                    })
                    logger.error(f"    FAILED: {error}")
                    
            except Exception as e:
                results['servers_failed'] += 1
                results['details'].append({
                    'server_id': server.id,
                    'server_name': server_name,
                    'success': False,
                    'error': str(e)
                })
                logger.error(f"    ERROR: {str(e)}")
        
        return results
        
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description='Retry MCP tool discovery')
    parser.add_argument('--server-id', type=int, help='Specific server ID to retry')
    parser.add_argument('--force-all', action='store_true', 
                        help='Force retry for all servers even if they have tools')
    parser.add_argument('--only-empty', action='store_true', default=True,
                        help='Only retry servers with 0 tools (default)')
    
    args = parser.parse_args()
    
    logger.info("=" * 60)
    logger.info("MCP TOOL DISCOVERY RETRY")
    logger.info("=" * 60)
    
    results = asyncio.run(retry_tool_discovery(
        server_id=args.server_id,
        force_all=args.force_all,
        only_empty=not args.force_all  # If force_all, don't filter
    ))
    
    logger.info("")
    logger.info("=" * 60)
    logger.info("SUMMARY")
    logger.info("=" * 60)
    logger.info(f"Servers processed: {results['servers_processed']}")
    logger.info(f"Servers succeeded: {results['servers_succeeded']}")
    logger.info(f"Servers failed: {results['servers_failed']}")
    logger.info(f"Total tools discovered: {results['total_tools_discovered']}")
    
    if results['servers_failed'] > 0:
        logger.error("")
        logger.error("FAILED SERVERS:")
        for detail in results['details']:
            if not detail.get('success'):
                logger.error(f"  {detail['server_name']}: {detail.get('error', 'unknown')}")
        return 1
    
    return 0


if __name__ == '__main__':
    sys.exit(main())
