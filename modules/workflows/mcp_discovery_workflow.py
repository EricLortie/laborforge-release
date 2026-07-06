"""
MCP Server Discovery Workflow

LangGraph workflow for the admin agent to discover, validate, and register
MCP servers from external sources into the registry.

The workflow:
1. Fetch servers from external sources (GitHub, npm, web)
2. Deduplicate against existing registry
3. Validate server metadata
4. Register new servers
5. Notify admins of discoveries

Usage:
    from modules.workflows.mcp_discovery_workflow import run_mcp_discovery
    
    results = await run_mcp_discovery(
        ecosystem_id=1,
        include_web_search=True
    )
"""

import logging
from typing import Dict, Any, List, Optional, TypedDict
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import MCPServerRegistry, Agent
from modules.mcp.registry_service import MCPRegistryService
from modules.mcp.external_sources import (
    MCPServerDiscoveryAggregator,
    DiscoveredServer,
    GitHubSourceAdapter,
    NPMSourceAdapter,
    WebSearchAdapter
)

logger = logging.getLogger(__name__)


class DiscoveryState(TypedDict):
    """State for the MCP discovery workflow."""
    ecosystem_id: int
    triggered_by_agent_id: Optional[int]
    triggered_by_user_id: Optional[int]
    
    # Configuration
    include_community: bool
    include_web_search: bool
    max_community: int
    max_web: int
    
    # Discovered servers
    discovered_servers: List[Dict]
    
    # Processing results
    new_servers: List[Dict]
    updated_servers: List[Dict]
    skipped_servers: List[Dict]
    errors: List[str]
    
    # Final status
    status: str
    completed_at: Optional[str]


async def discover_servers_node(state: DiscoveryState) -> DiscoveryState:
    """
    Node: Discover MCP servers from external sources.
    """
    logger.info(f"Starting MCP server discovery for ecosystem {state['ecosystem_id']}")
    
    # Get API keys from config
    db = SessionLocal()
    try:
        # Try to get API keys from ecosystem secrets or config
        github_token = None
        tavily_api_key = None
        
        try:
            from modules.cascading_config import CascadingConfigManager
            config_manager = CascadingConfigManager(db)
            
            # Get GitHub token
            github_config = config_manager.get_effective_value(
                ecosystem_id=state['ecosystem_id'],
                key="github_token",
                category="integrations"
            )
            if github_config:
                github_token = github_config
            
            # Get Tavily API key
            tavily_config = config_manager.get_effective_value(
                ecosystem_id=state['ecosystem_id'],
                key="tavily_api_key",
                category="search"
            )
            if tavily_config:
                tavily_api_key = tavily_config
                
        except Exception as e:
            logger.debug(f"Could not get API keys from config: {e}")
        
        # Create aggregator and run discovery
        aggregator = MCPServerDiscoveryAggregator(
            github_token=github_token,
            tavily_api_key=tavily_api_key
        )
        
        discovered = await aggregator.discover_all(
            include_community=state.get('include_community', True),
            include_web_search=state.get('include_web_search', True) and bool(tavily_api_key),
            max_community=state.get('max_community', 50),
            max_web=state.get('max_web', 20)
        )
        
        # Convert to dicts for state
        state['discovered_servers'] = [
            {
                'registry_id': s.registry_id,
                'name': s.name,
                'display_name': s.display_name,
                'description': s.description,
                'source_type': s.source_type,
                'source_url': s.source_url,
                'source_registry': s.source_registry,
                'install_type': s.install_type,
                'install_command': s.install_command,
                'docker_image': s.docker_image,
                'transport_type': s.transport_type,
                'required_secrets': s.required_secrets,
                'categories': s.categories,
                'tags': s.tags,
                'is_official': s.is_official,
                'popularity_score': s.popularity_score
            }
            for s in discovered
        ]
        
        logger.info(f"Discovered {len(discovered)} servers from external sources")
        
    except Exception as e:
        logger.error(f"Error in discovery node: {e}")
        state['errors'].append(f"Discovery error: {str(e)}")
    finally:
        db.close()
    
    return state


async def deduplicate_node(state: DiscoveryState) -> DiscoveryState:
    """
    Node: Filter out servers that already exist in the registry.
    """
    logger.info("Deduplicating discovered servers against registry...")
    
    db = SessionLocal()
    try:
        service = MCPRegistryService(db)
        
        new_servers = []
        existing_count = 0
        
        for server_data in state['discovered_servers']:
            existing = service.get_by_registry_id(server_data['registry_id'])
            
            if existing:
                existing_count += 1
                # Track for potential update
                state['skipped_servers'].append({
                    'registry_id': server_data['registry_id'],
                    'reason': 'already_exists',
                    'existing_id': existing.id
                })
            else:
                new_servers.append(server_data)
        
        state['discovered_servers'] = new_servers
        logger.info(f"After deduplication: {len(new_servers)} new, {existing_count} existing")
        
    except Exception as e:
        logger.error(f"Error in deduplication node: {e}")
        state['errors'].append(f"Deduplication error: {str(e)}")
    finally:
        db.close()
    
    return state


async def validate_servers_node(state: DiscoveryState) -> DiscoveryState:
    """
    Node: Validate server metadata before registration.
    """
    logger.info("Validating discovered server metadata...")
    
    valid_servers = []
    
    for server_data in state['discovered_servers']:
        issues = []
        
        # Required fields
        if not server_data.get('registry_id'):
            issues.append("Missing registry_id")
        if not server_data.get('name'):
            issues.append("Missing name")
        if not server_data.get('display_name'):
            issues.append("Missing display_name")
        
        # Validate install_type
        valid_install_types = ['npm', 'uvx', 'docker', 'http']
        if server_data.get('install_type') not in valid_install_types:
            server_data['install_type'] = 'npm'  # Default
        
        # Validate transport_type
        valid_transport_types = ['stdio', 'sse', 'http']
        if server_data.get('transport_type') not in valid_transport_types:
            server_data['transport_type'] = 'stdio'  # Default
        
        if issues:
            state['skipped_servers'].append({
                'registry_id': server_data.get('registry_id', 'unknown'),
                'reason': 'validation_failed',
                'issues': issues
            })
        else:
            valid_servers.append(server_data)
    
    state['discovered_servers'] = valid_servers
    logger.info(f"After validation: {len(valid_servers)} valid servers")
    
    return state


async def register_servers_node(state: DiscoveryState) -> DiscoveryState:
    """
    Node: Register validated servers in the registry.
    """
    logger.info("Registering new servers in registry...")
    
    db = SessionLocal()
    try:
        service = MCPRegistryService(db)
        
        for server_data in state['discovered_servers']:
            try:
                server = service.add_server(
                    registry_id=server_data['registry_id'],
                    name=server_data['name'],
                    display_name=server_data['display_name'],
                    description=server_data.get('description'),
                    source_type=server_data.get('source_type', 'discovered'),
                    source_url=server_data.get('source_url'),
                    source_registry=server_data.get('source_registry'),
                    install_type=server_data.get('install_type', 'npm'),
                    install_command=server_data.get('install_command'),
                    docker_image=server_data.get('docker_image'),
                    transport_type=server_data.get('transport_type', 'stdio'),
                    required_secrets=server_data.get('required_secrets', []),
                    categories=server_data.get('categories', []),
                    tags=server_data.get('tags', []),
                    is_official=server_data.get('is_official', False),
                    discovered_by_agent_id=state.get('triggered_by_agent_id')
                )
                
                state['new_servers'].append({
                    'id': server.id,
                    'registry_id': server.registry_id,
                    'name': server.name,
                    'display_name': server.display_name
                })
                
            except ValueError as e:
                # Already exists (race condition)
                state['skipped_servers'].append({
                    'registry_id': server_data['registry_id'],
                    'reason': 'duplicate',
                    'error': str(e)
                })
            except Exception as e:
                logger.error(f"Error registering {server_data['registry_id']}: {e}")
                state['errors'].append(f"Registration error for {server_data['registry_id']}: {str(e)}")
        
        logger.info(f"Registered {len(state['new_servers'])} new servers")
        
    except Exception as e:
        logger.error(f"Error in registration node: {e}")
        state['errors'].append(f"Registration error: {str(e)}")
    finally:
        db.close()
    
    return state


async def finalize_node(state: DiscoveryState) -> DiscoveryState:
    """
    Node: Finalize the workflow and set status.
    """
    state['completed_at'] = datetime.now(timezone.utc).isoformat()
    
    if state['errors']:
        state['status'] = 'completed_with_errors'
    elif state['new_servers']:
        state['status'] = 'completed'
    else:
        state['status'] = 'no_new_servers'
    
    logger.info(
        f"MCP discovery workflow completed: "
        f"{len(state['new_servers'])} new, "
        f"{len(state['skipped_servers'])} skipped, "
        f"{len(state['errors'])} errors"
    )
    
    return state


async def run_mcp_discovery(
    ecosystem_id: int,
    triggered_by_agent_id: Optional[int] = None,
    triggered_by_user_id: Optional[int] = None,
    include_community: bool = True,
    include_web_search: bool = True,
    max_community: int = 50,
    max_web: int = 20
) -> Dict[str, Any]:
    """
    Run the MCP server discovery workflow.
    
    Args:
        ecosystem_id: Ecosystem context
        triggered_by_agent_id: Agent that triggered the discovery
        triggered_by_user_id: User that triggered the discovery
        include_community: Include community servers
        include_web_search: Include web search results
        max_community: Maximum community servers to fetch
        max_web: Maximum web search results
        
    Returns:
        Workflow results with discovered and registered servers
    """
    # Initialize state
    state: DiscoveryState = {
        'ecosystem_id': ecosystem_id,
        'triggered_by_agent_id': triggered_by_agent_id,
        'triggered_by_user_id': triggered_by_user_id,
        'include_community': include_community,
        'include_web_search': include_web_search,
        'max_community': max_community,
        'max_web': max_web,
        'discovered_servers': [],
        'new_servers': [],
        'updated_servers': [],
        'skipped_servers': [],
        'errors': [],
        'status': 'running',
        'completed_at': None
    }
    
    # Run workflow nodes sequentially
    # (Could be converted to LangGraph for more complex flows)
    try:
        state = await discover_servers_node(state)
        state = await deduplicate_node(state)
        state = await validate_servers_node(state)
        state = await register_servers_node(state)
        state = await finalize_node(state)
    except Exception as e:
        logger.error(f"Workflow execution error: {e}")
        state['status'] = 'failed'
        state['errors'].append(f"Workflow error: {str(e)}")
        state['completed_at'] = datetime.now(timezone.utc).isoformat()
    
    return dict(state)


# Tool function for admin agent
async def discover_mcp_servers_tool(
    ecosystem_id: int,
    include_community: bool = True,
    include_web_search: bool = True,
    categories: Optional[List[str]] = None
) -> Dict[str, Any]:
    """
    Tool for admin agent to discover MCP servers.
    
    This function can be registered as an MCP tool or LangChain tool.
    
    Args:
        ecosystem_id: Ecosystem context
        include_community: Include community servers
        include_web_search: Include web search results
        categories: Optional category filter
        
    Returns:
        Discovery results
    """
    results = await run_mcp_discovery(
        ecosystem_id=ecosystem_id,
        include_community=include_community,
        include_web_search=include_web_search
    )
    
    return {
        "success": results['status'] not in ['failed'],
        "status": results['status'],
        "new_servers_count": len(results['new_servers']),
        "new_servers": results['new_servers'][:10],  # Limit response size
        "skipped_count": len(results['skipped_servers']),
        "errors": results['errors']
    }

