#!/usr/bin/env python3
"""
Seed Tool Registry
Populates the tool registry with existing tools and their configurations.
"""

import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.database import SessionLocal
from modules.models import ToolRegistry, EcosystemToolConfig, AgentToolConfig, Ecosystem, Agent
from modules.tool_registry_manager import get_tool_registry_manager
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def seed_tool_registry():
    """Seed the tool registry with existing tools and all related configurations."""
    db = SessionLocal()
    
    try:
        logger.info("=== STARTING COMPLETE TOOL SEEDING ===")
        
        # Step 1: Clear existing data to avoid duplicates
        logger.info("Step 1: Clearing existing tool data...")
        db.query(AgentToolConfig).delete()
        db.query(EcosystemToolConfig).delete()
        db.query(ToolRegistry).delete()
        db.commit()
        logger.info("SUCCESS: Cleared existing tool data")
        
        # Step 2: Populate ToolRegistry table
        logger.info("Step 2: Populating ToolRegistry table...")
        _populate_tool_registry(db)
        
        # Step 3: Populate EcosystemToolConfig table
        logger.info("Step 3: Populating EcosystemToolConfig table...")
        _populate_ecosystem_tool_configs(db)
        
        # Step 4: Populate AgentToolConfig table
        logger.info("Step 4: Populating AgentToolConfig table...")
        _populate_agent_tool_configs(db)
        
        # Step 5: Verify all tables are populated
        logger.info("Step 5: Verifying tool seeding...")
        _verify_tool_seeding(db)
        
        logger.info("=== TOOL SEEDING COMPLETED SUCCESSFULLY ===")
        
    except Exception as e:
        logger.error(f"Failed to seed tool registry: {e}")
        db.rollback()
        raise
    finally:
        db.close()

def _populate_tool_registry(db):
    """Populate the ToolRegistry table with tool definitions."""
    tools = [
        {
            'tool_id': 'tavily_search_tool',
            'name': 'Tavily Search',
            'description': 'Search the web for current information, news, weather, and real-time data',
            'category': 'system',
            'provider': 'custom',
            'implemented': True,
            'system_level_enabled': True,
            'ecosystem_level_enabled': True,
            'agent_level_enabled': True,
            'implementation_module': 'tools.tavily_search',
            'implementation_function': 'search_web',
            'capabilities': {
                'freshness_enabled': True,
                'parallel_safe': True,
                'requires_api_key': True,
                'supports_streaming': False,
                'max_input_length': 500,
                'rate_limit_per_minute': 10
            },
            'default_when_to_use_prompt': 'Use this tool when you need current information, news, weather, or real-time data from the web.',
            'default_how_to_use_prompt': 'Provide a clear search query. The tool will return relevant web search results.',
            'default_system_prompt_addition': 'You have access to real-time web search via Tavily.'
        },
        {
            'tool_id': 'browser_tool',
            'name': 'Browser Tool',
            'description': 'Browse and extract content from specific websites',
            'category': 'system',
            'provider': 'custom',
            'implemented': True,
            'system_level_enabled': True,
            'ecosystem_level_enabled': True,
            'agent_level_enabled': True,
            'implementation_module': 'tools.browser',
            'implementation_function': 'browse_page',
            'capabilities': {
                'freshness_enabled': True,
                'parallel_safe': False,
                'requires_api_key': False,
                'supports_streaming': False,
                'max_input_length': 2000,
                'rate_limit_per_minute': 5
            },
            'default_when_to_use_prompt': 'Use this tool when you need to read specific content from a website or follow links.',
            'default_how_to_use_prompt': 'Provide a valid URL. The tool will extract and return the content from that webpage.',
            'default_system_prompt_addition': 'You can browse specific websites to get detailed information.'
        },
        {
            'tool_id': 'wikipedia_tool',
            'name': 'Wikipedia Tool',
            'description': 'Search Wikipedia for factual information and knowledge',
            'category': 'system',
            'provider': 'langchain_community',
            'implemented': True,
            'system_level_enabled': True,
            'ecosystem_level_enabled': True,
            'agent_level_enabled': True,
            'implementation_module': 'tools.wikipedia',
            'implementation_function': 'search_wikipedia',
            'capabilities': {
                'freshness_enabled': False,
                'parallel_safe': True,
                'requires_api_key': False,
                'supports_streaming': False,
                'max_input_length': 200,
                'rate_limit_per_minute': 15
            },
            'default_when_to_use_prompt': 'Use this tool when you need factual information, definitions, or knowledge from Wikipedia.',
            'default_how_to_use_prompt': 'Provide a search query. The tool will return relevant Wikipedia articles and information.',
            'default_system_prompt_addition': 'You have access to Wikipedia for factual information and knowledge.'
        },
        {
            'tool_id': 'vector_upload_document_tool',
            'name': 'Vector Document Upload',
            'description': 'Upload and process documents for vector storage and retrieval',
            'category': 'vector',
            'provider': 'custom',
            'implemented': True,
            'system_level_enabled': True,
            'ecosystem_level_enabled': True,
            'agent_level_enabled': True,
            'implementation_module': 'tools.vector_tools',
            'implementation_function': 'upload_document',
            'capabilities': {
                'freshness_enabled': False,
                'parallel_safe': False,
                'requires_api_key': False,
                'supports_streaming': False,
                'max_input_length': 1000,
                'rate_limit_per_minute': 5
            },
            'default_when_to_use_prompt': 'Use this tool when you need to upload documents for vector storage and retrieval.',
            'default_how_to_use_prompt': 'Provide the file path, filename, and optionally a collection name.',
            'default_system_prompt_addition': 'You can upload documents to the vector database for semantic search and retrieval.'
        },
        {
            'tool_id': 'vector_search_documents_tool',
            'name': 'Vector Document Search',
            'description': 'Search through vectorized documents using semantic similarity',
            'category': 'vector',
            'provider': 'custom',
            'implemented': True,
            'system_level_enabled': True,
            'ecosystem_level_enabled': True,
            'agent_level_enabled': True,
            'implementation_module': 'tools.vector_tools',
            'implementation_function': 'search_documents',
            'capabilities': {
                'freshness_enabled': False,
                'parallel_safe': True,
                'requires_api_key': False,
                'supports_streaming': False,
                'max_input_length': 500,
                'rate_limit_per_minute': 20
            },
            'default_when_to_use_prompt': 'Use this tool when you need to search through vectorized documents using semantic similarity.',
            'default_how_to_use_prompt': 'Provide a search query and optionally specify collection name, number of results, and similarity threshold.',
            'default_system_prompt_addition': 'You can search through documents using semantic similarity.'
        },
        {
            'tool_id': 'vector_get_similar_documents_tool',
            'name': 'Vector Similar Documents',
            'description': 'Find documents similar to a given document using vector similarity',
            'category': 'vector',
            'provider': 'custom',
            'implemented': True,
            'system_level_enabled': False,  # Disabled for future use
            'ecosystem_level_enabled': False,
            'agent_level_enabled': False,
            'implementation_module': 'tools.vector_tools',
            'implementation_function': 'get_similar_documents',
            'capabilities': {
                'freshness_enabled': False,
                'parallel_safe': True,
                'requires_api_key': False,
                'supports_streaming': False,
                'max_input_length': 200,
                'rate_limit_per_minute': 15
            },
            'default_when_to_use_prompt': 'Use this tool when you need to find documents similar to a given document.',
            'default_how_to_use_prompt': 'Provide the document ID and optionally specify number of results and similarity threshold.',
            'default_system_prompt_addition': 'You can find documents similar to a given document using vector similarity.'
        },
        {
            'tool_id': 'vector_get_collection_stats_tool',
            'name': 'Vector Collection Statistics',
            'description': 'Get statistics and metadata about vector collections',
            'category': 'vector',
            'provider': 'custom',
            'implemented': True,
            'system_level_enabled': False,  # Disabled for future use
            'ecosystem_level_enabled': False,
            'agent_level_enabled': False,
            'implementation_module': 'tools.vector_tools',
            'implementation_function': 'get_collection_stats',
            'capabilities': {
                'freshness_enabled': False,
                'parallel_safe': True,
                'requires_api_key': False,
                'supports_streaming': False,
                'max_input_length': 100,
                'rate_limit_per_minute': 30
            },
            'default_when_to_use_prompt': 'Use this tool when you need to get statistics about a vector collection.',
            'default_how_to_use_prompt': 'Provide the collection name to get document count, chunk count, and other metrics.',
            'default_system_prompt_addition': 'You can get statistics about vector collections.'
        },
        {
            'tool_id': 'vector_list_documents_tool',
            'name': 'Vector List Documents',
            'description': 'List all documents in a vector collection with metadata',
            'category': 'vector',
            'provider': 'custom',
            'implemented': True,
            'system_level_enabled': False,  # Disabled for future use
            'ecosystem_level_enabled': False,
            'agent_level_enabled': False,
            'implementation_module': 'tools.vector_tools',
            'implementation_function': 'list_documents',
            'capabilities': {
                'freshness_enabled': False,
                'parallel_safe': True,
                'requires_api_key': False,
                'supports_streaming': False,
                'max_input_length': 200,
                'rate_limit_per_minute': 20
            },
            'default_when_to_use_prompt': 'Use this tool when you need to list documents in the vector database.',
            'default_how_to_use_prompt': 'Optionally specify collection name, limit, and offset for pagination.',
            'default_system_prompt_addition': 'You can list documents in the vector database with filtering options.'
        },
        {
            'tool_id': 'vector_delete_document_tool',
            'name': 'Vector Delete Document',
            'description': 'Remove documents from vector collections',
            'category': 'vector',
            'provider': 'custom',
            'implemented': True,
            'system_level_enabled': False,  # Disabled for future use
            'ecosystem_level_enabled': False,
            'agent_level_enabled': False,
            'implementation_module': 'tools.vector_tools',
            'implementation_function': 'delete_document',
            'capabilities': {
                'freshness_enabled': False,
                'parallel_safe': False,
                'requires_api_key': False,
                'supports_streaming': False,
                'max_input_length': 100,
                'rate_limit_per_minute': 10
            },
            'default_when_to_use_prompt': 'Use this tool when you need to remove documents from vector collections.',
            'default_how_to_use_prompt': 'Provide the document ID and optionally the collection name.',
            'default_system_prompt_addition': 'You can remove documents from vector collections.'
        },
        {
            'tool_id': 'vector_get_chunk_context_tool',
            'name': 'Vector Chunk Context',
            'description': 'Get a document chunk with surrounding context for better understanding',
            'category': 'vector',
            'provider': 'custom',
            'implemented': True,
            'system_level_enabled': False,  # Disabled for future use
            'ecosystem_level_enabled': False,
            'agent_level_enabled': False,
            'implementation_module': 'tools.vector_tools',
            'implementation_function': 'get_chunk_context',
            'capabilities': {
                'freshness_enabled': False,
                'parallel_safe': True,
                'requires_api_key': False,
                'supports_streaming': False,
                'max_input_length': 100,
                'rate_limit_per_minute': 25
            },
            'default_when_to_use_prompt': 'Use this tool when you need to get a document chunk with surrounding context.',
            'default_how_to_use_prompt': 'Provide the chunk ID and optionally specify context window size.',
            'default_system_prompt_addition': 'You can get document chunks with surrounding context for better understanding.'
        },
        {
            'tool_id': 'vector_navigate_document_tool',
            'name': 'Vector Navigate Document',
            'description': 'Navigate through document chunks (forward/backward)',
            'category': 'vector',
            'provider': 'custom',
            'implemented': True,
            'system_level_enabled': False,  # Disabled for future use
            'ecosystem_level_enabled': False,
            'agent_level_enabled': False,
            'implementation_module': 'tools.vector_tools',
            'implementation_function': 'navigate_document',
            'capabilities': {
                'freshness_enabled': False,
                'parallel_safe': False,
                'requires_api_key': False,
                'supports_streaming': False,
                'max_input_length': 150,
                'rate_limit_per_minute': 20
            },
            'default_when_to_use_prompt': 'Use this tool when you need to navigate through document chunks.',
            'default_how_to_use_prompt': 'Provide the current chunk ID and navigation direction (forward/backward).',
            'default_system_prompt_addition': 'You can navigate through document chunks in sequence.'
        },
        {
            'tool_id': 'vector_synthesize_knowledge_tool',
            'name': 'Vector Synthesize Knowledge',
            'description': 'Combine multiple chunks into synthesized knowledge',
            'category': 'vector',
            'provider': 'custom',
            'implemented': True,
            'system_level_enabled': False,  # Disabled for future use
            'ecosystem_level_enabled': False,
            'agent_level_enabled': False,
            'implementation_module': 'tools.vector_tools',
            'implementation_function': 'synthesize_knowledge',
            'capabilities': {
                'freshness_enabled': False,
                'parallel_safe': False,
                'requires_api_key': False,
                'supports_streaming': False,
                'max_input_length': 1000,
                'rate_limit_per_minute': 5
            },
            'default_when_to_use_prompt': 'Use this tool when you need to combine multiple chunks into synthesized knowledge.',
            'default_how_to_use_prompt': 'Provide the chunk IDs and optionally specify synthesis method and output format.',
            'default_system_prompt_addition': 'You can combine multiple chunks into synthesized knowledge.'
        }
    ]
    
    for tool_data in tools:
        tool = ToolRegistry(
            tool_id=tool_data['tool_id'],
            name=tool_data['name'],
            description=tool_data['description'],
            category=tool_data['category'],
            provider=tool_data['provider'],
            implemented=tool_data['implemented'],
            system_level_enabled=tool_data['system_level_enabled'],
            ecosystem_level_enabled=tool_data['ecosystem_level_enabled'],
            agent_level_enabled=tool_data['agent_level_enabled'],
            implementation_module=tool_data['implementation_module'],
            implementation_function=tool_data['implementation_function'],
            capabilities=tool_data['capabilities'],
            default_when_to_use_prompt=tool_data['default_when_to_use_prompt'],
            default_how_to_use_prompt=tool_data['default_how_to_use_prompt'],
            default_system_prompt_addition=tool_data['default_system_prompt_addition']
        )
        db.add(tool)
    
    db.commit()
    logger.info(f"SUCCESS: ToolRegistry populated with {len(tools)} tools")

def _populate_ecosystem_tool_configs(db):
    """Populate the EcosystemToolConfig table for all ecosystems."""
    ecosystems = db.query(Ecosystem).all()
    system_tools = db.query(ToolRegistry).all() # Changed from SystemTool to ToolRegistry
    
    # Get tool registry to check enabled status
    tool_registry = {tool.tool_id: tool for tool in db.query(ToolRegistry).all()}
    
    total_configs = 0
    for ecosystem in ecosystems:
        for tool_info in system_tools: # Changed from system_tool to tool_info
            # Check if tool is enabled at ecosystem level
            is_enabled = tool_info.ecosystem_level_enabled
            
            ecosystem_config = EcosystemToolConfig(
                ecosystem_id=ecosystem.id,
                tool_name=tool_info.tool_id, # Changed from system_tool.tool_name to tool_info.tool_id
                is_enabled=is_enabled,  # Respect tool registry enabled status
                api_key=None,
                api_keys={},
                config_data={},
                usage_limits={},
                when_to_use_prompt=tool_info.default_when_to_use_prompt, # Changed from system_tool to tool_info
                how_to_use_prompt=tool_info.default_how_to_use_prompt, # Changed from system_tool to tool_info
                system_prompt_addition=tool_info.default_system_prompt_addition # Changed from system_tool to tool_info
            )
            db.add(ecosystem_config)
            total_configs += 1
    
    db.commit()
    logger.info(f"SUCCESS: EcosystemToolConfig populated with {total_configs} configurations")

def _populate_agent_tool_configs(db):
    """Populate the AgentToolConfig table for all agents."""
    agents = db.query(Agent).all()
    system_tools = db.query(ToolRegistry).all() # Changed from SystemTool to ToolRegistry
    
    # Get tool registry to check enabled status
    tool_registry = {tool.tool_id: tool for tool in db.query(ToolRegistry).all()}
    
    total_configs = 0
    for agent in agents:
        for tool_info in system_tools: # Changed from system_tool to tool_info
            # Check if tool is enabled at agent level
            is_enabled = tool_info.agent_level_enabled
            
            agent_config = AgentToolConfig(
                agent_id=agent.id,
                tool_name=tool_info.tool_id, # Changed from system_tool.tool_name to tool_info.tool_id
                is_enabled=is_enabled,  # Respect tool registry enabled status
                when_to_use_prompt=tool_info.default_when_to_use_prompt, # Changed from system_tool to tool_info
                how_to_use_prompt=tool_info.default_how_to_use_prompt, # Changed from system_tool to tool_info
                system_prompt_addition=tool_info.default_system_prompt_addition # Changed from system_tool to tool_info
            )
            db.add(agent_config)
            total_configs += 1
    
    db.commit()
    logger.info(f"SUCCESS: AgentToolConfig populated with {total_configs} configurations")

def _verify_tool_seeding(db):
    """Verify that all tool tables are properly populated."""
    tool_registry_count = db.query(ToolRegistry).count()
    ecosystem_configs_count = db.query(EcosystemToolConfig).count()
    agent_configs_count = db.query(AgentToolConfig).count()
    
    # Get ecosystem and agent counts to calculate expected config counts
    ecosystem_count = db.query(Ecosystem).count()
    agent_count = db.query(Agent).count()
    
    # Calculate expected counts
    expected_tool_count = 12  # Total tools
    expected_ecosystem_configs = expected_tool_count * ecosystem_count  # Each ecosystem gets configs for all tools
    expected_agent_configs = expected_tool_count * agent_count  # Each agent gets configs for all tools
    
    logger.info("=== TOOL SEEDING VERIFICATION ===")
    logger.info(f"ToolRegistry: {tool_registry_count} tools (expected: {expected_tool_count})")
    logger.info(f"EcosystemToolConfig: {ecosystem_configs_count} configurations (expected: {expected_ecosystem_configs})")
    logger.info(f"AgentToolConfig: {agent_configs_count} configurations (expected: {expected_agent_configs})")
    logger.info(f"Ecosystems: {ecosystem_count}, Agents: {agent_count}")
    
    if tool_registry_count == expected_tool_count:
        logger.info("SUCCESS: ToolRegistry populated with all expected tools")
    else:
        logger.warning(f"WARNING: ToolRegistry count mismatch - got {tool_registry_count}, expected {expected_tool_count}")
    
    if ecosystem_configs_count == expected_ecosystem_configs:
        logger.info("SUCCESS: EcosystemToolConfig populated with all expected configurations")
    else:
        logger.warning(f"WARNING: EcosystemToolConfig count mismatch - got {ecosystem_configs_count}, expected {expected_ecosystem_configs}")
    
    if agent_configs_count == expected_agent_configs:
        logger.info("SUCCESS: AgentToolConfig populated with all expected configurations")
    else:
        logger.warning(f"WARNING: AgentToolConfig count mismatch - got {agent_configs_count}, expected {expected_agent_configs}")
    
    # Check specific tools and their enabled status
    expected_tools = [
        'tavily_search_tool', 'browser_tool', 'wikipedia_tool',
        'vector_upload_document_tool', 'vector_search_documents_tool',
        'vector_get_similar_documents_tool', 'vector_get_collection_stats_tool',
        'vector_list_documents_tool', 'vector_delete_document_tool',
        'vector_get_chunk_context_tool', 'vector_navigate_document_tool',
        'vector_synthesize_knowledge_tool'
    ]
    
    logger.info("\n=== TOOL STATUS SUMMARY ===")
    for tool_id in expected_tools:
        tool = db.query(ToolRegistry).filter_by(tool_id=tool_id).first()
        if tool:
            status = "✅" if tool.implemented else "❌"
            logger.info(f"{status} {tool_id}: {tool.name} ({tool.category}) - Implemented: {tool.implemented}")
        else:
            logger.error(f"❌ {tool_id}: NOT FOUND in ToolRegistry")
    
    # Check ecosystem tool configs
    logger.info(f"\n=== ECOSYSTEM TOOL CONFIGS ===")
    for ecosystem in db.query(Ecosystem).all():
        configs = db.query(EcosystemToolConfig).filter_by(ecosystem_id=ecosystem.id).all()
        enabled_count = sum(1 for c in configs if c.is_enabled)
        logger.info(f"Ecosystem {ecosystem.name} ({ecosystem.id}): {len(configs)} configs, {enabled_count} enabled")
    
    # Check agent tool configs
    logger.info(f"\n=== AGENT TOOL CONFIGS ===")
    for agent in db.query(Agent).all():
        configs = db.query(AgentToolConfig).filter_by(agent_id=agent.id).all()
        enabled_count = sum(1 for c in configs if c.is_enabled)
        logger.info(f"Agent {agent.name} ({agent.id}): {len(configs)} configs, {enabled_count} enabled")

if __name__ == "__main__":
    seed_tool_registry() 