"""
Vector DB Seeding Module
Seeds vector database providers, collections, and prompts for configurable system.
"""

import logging
import yaml
import os
from pathlib import Path
from datetime import datetime
from sqlalchemy.orm import Session
from modules.models import (
    EcosystemVectorProvider, EcosystemVectorCollection,
    VectorDBAnalytics, VectorAuditLog
)
from modules.database import SessionLocal
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.provider_isolation import (
    build_chroma_persist_directory,
    get_provider_isolation_profile,
)

logger = logging.getLogger(__name__)

def load_enhanced_vector_provider_configs() -> dict:
    """Load enhanced vector provider configurations from YAML file."""
    try:
        # Get the path to vector_providers.yaml relative to the project root
        project_root = Path(__file__).parent.parent
        config_path = project_root / "imports" / "packages" / "platform" / "system" / "vector_providers.yaml"
        
        if not config_path.exists():
            logger.info("Enhanced vector provider config not found, using defaults")
            return {}
        
        with open(config_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)
        
        logger.info(f"Loaded enhanced vector provider config with {len(config.get('providers', {}))} providers")
        return config.get('providers', {})
        
    except Exception as e:
        logger.warning(f"Failed to load enhanced vector provider config: {e}")
        return {}


def _resolve_env_vars_in_config(config: dict) -> dict:
    """
    Resolve environment variable placeholders in connection config.

    Supports ${VAR_NAME:-default_value} syntax like Docker/shell.
    Example: ${PGVECTOR_HOST:-postgres} becomes the value of PGVECTOR_HOST or 'postgres' if unset.
    """
    import re
    resolved = {}

    for key, value in config.items():
        if isinstance(value, str):
            # Match ${VAR:-default} or ${VAR}
            pattern = r'\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}'

            def replacer(match):
                var_name = match.group(1)
                default_val = match.group(2) if match.group(2) is not None else ""
                return os.environ.get(var_name, default_val)

            resolved[key] = re.sub(pattern, replacer, value)

            # Convert to int if it looks like a port number
            if key.endswith("port") and resolved[key].isdigit():
                resolved[key] = int(resolved[key])
        else:
            resolved[key] = value

    return resolved


def seed_vector_db_providers(db: Session):
    """Seed vector DB providers for all ecosystems with enhanced configuration."""
    try:
        # Get embedding model from the Model Configuration tab (ecosystem 1 settings)
        # instead of the old default_model_embedding field
        from modules.models import Ecosystem
        system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        
        # Try multiple sources for default embedding model
        default_embedding_model = None
        
        # Source 1: Check ecosystem.default_embedding_model field (legacy, may not exist)
        if system_ecosystem and hasattr(system_ecosystem, 'default_embedding_model') and system_ecosystem.default_embedding_model:
            default_embedding_model = system_ecosystem.default_embedding_model
            logger.info(f"Using default embedding model from ecosystem field: {default_embedding_model}")
        
        # Source 2: Check ecosystem.settings['default_models']['embedding']
        elif (system_ecosystem and system_ecosystem.settings and 
              'default_models' in system_ecosystem.settings and 
              'embedding' in system_ecosystem.settings['default_models']):
            default_embedding_model = system_ecosystem.settings['default_models']['embedding']
            logger.info(f"Using default embedding model from ecosystem settings: {default_embedding_model}")
        
        # Source 3: Check ecosystem.settings['provider_configs'] for any embedding model
        elif (system_ecosystem and system_ecosystem.settings and 
              'provider_configs' in system_ecosystem.settings):
            for provider_name, config in system_ecosystem.settings['provider_configs'].items():
                if config.get('default_embedding_model'):
                    default_embedding_model = config['default_embedding_model']
                    logger.info(f"Using default embedding model from provider {provider_name}: {default_embedding_model}")
                    break
        
        # Source 4: Check ecosystem.settings['model_config']['embedding'] (new enhanced format)
        elif (system_ecosystem and system_ecosystem.settings and 
              'model_config' in system_ecosystem.settings and 
              'embedding' in system_ecosystem.settings['model_config']):
            embedding_config = system_ecosystem.settings['model_config']['embedding']
            if isinstance(embedding_config, dict) and 'provider' in embedding_config and 'model' in embedding_config:
                default_embedding_model = f"{embedding_config['provider']}:{embedding_config['model']}"
                logger.info(f"Using default embedding model from enhanced model_config: {default_embedding_model}")
        
        # Source 5: Check ecosystem.settings['capability_models']['embedding'] (YAML seeder format)
        elif (system_ecosystem and system_ecosystem.settings and 
              'capability_models' in system_ecosystem.settings and 
              'embedding' in system_ecosystem.settings['capability_models']):
            default_embedding_model = system_ecosystem.settings['capability_models']['embedding']
            logger.info(f"Using default embedding model from capability_models: {default_embedding_model}")
        
        # Source 6: No fallback. Do NOT block provider seeding on model selection.
        #
        # We intentionally avoid choosing a model here (no hardcoding / no implicit selection).
        # But the vector provider configuration itself is still useful to seed (UI wiring,
        # provider defaults, public/private flags). Actual RAG processing will remain blocked
        # until an embedding model is configured in settings.
        if not default_embedding_model:
            eco_name = (system_ecosystem.name if system_ecosystem else "system ecosystem")
            logger.warning("No default embedding model found for ecosystem %s", eco_name)
            logger.warning("Vector DB providers will be seeded, but RAG processing will remain disabled until an embedding model is configured")
            logger.warning("Configure the default embedding model in Settings -> Model Configuration -> Embedding")
        else:
            logger.info("Using default embedding model for vector DB seeding: %s", default_embedding_model)
        
        # Load enhanced provider configurations
        enhanced_configs = load_enhanced_vector_provider_configs()

        # Check for environment variable override for default provider
        # This allows production to use pgvector while dev uses chroma
        env_default_provider = os.environ.get("VECTOR_DB_DEFAULT_PROVIDER", "chroma")
        logger.info(f"Default vector provider from environment: {env_default_provider}")

        # Get all ecosystems
        ecosystems = db.query(Ecosystem).all()

        for ecosystem in ecosystems:
            isolation_profile = get_provider_isolation_profile(ecosystem)
            # Determine embedding model for THIS ecosystem FIRST (needed for both new and existing providers)
            ecosystem_embedding_model = None
            if ecosystem.id == ADMIN_ECOSYSTEM_ID:
                # Admin ecosystem uses the default found at the top of this function
                ecosystem_embedding_model = default_embedding_model
            else:
                # Check this ecosystem's own settings for embedding model
                if ecosystem.settings:
                    # Check model_config.embedding (enhanced format)
                    if 'model_config' in ecosystem.settings and 'embedding' in ecosystem.settings['model_config']:
                        emb_cfg = ecosystem.settings['model_config']['embedding']
                        if isinstance(emb_cfg, dict) and 'provider' in emb_cfg and 'model' in emb_cfg:
                            ecosystem_embedding_model = f"{emb_cfg['provider']}:{emb_cfg['model']}"
                    # Check capability_models.embedding (YAML seeder format)
                    elif 'capability_models' in ecosystem.settings and 'embedding' in ecosystem.settings['capability_models']:
                        ecosystem_embedding_model = ecosystem.settings['capability_models']['embedding']
                    # Check default_models.embedding
                    elif 'default_models' in ecosystem.settings and 'embedding' in ecosystem.settings['default_models']:
                        ecosystem_embedding_model = ecosystem.settings['default_models']['embedding']

            # Check if provider already exists for this ecosystem
            existing_providers = db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.ecosystem_id == ecosystem.id
            ).all()

            if existing_providers:
                # Update existing providers that lack embedding_model
                for existing_provider in existing_providers:
                    if existing_provider.embedding_model is None and ecosystem_embedding_model:
                        existing_provider.embedding_model = ecosystem_embedding_model
                        logger.info(f"Updated {existing_provider.provider_name} provider for {ecosystem.name} with embedding_model={ecosystem_embedding_model}")
                    elif existing_provider.embedding_model:
                        logger.debug(f"Provider {existing_provider.provider_name} for {ecosystem.name} already has embedding_model={existing_provider.embedding_model}")
                    connection_config = dict(existing_provider.connection_config or {})
                    connection_config["data_plane"] = isolation_profile.data_plane
                    connection_config["surface_scope"] = isolation_profile.surface
                    connection_config["namespace_prefix"] = isolation_profile.vector_namespace
                    connection_config["ecosystem_slug"] = isolation_profile.slug
                    if existing_provider.provider_name == "chroma":
                        connection_config["persist_directory"] = build_chroma_persist_directory(
                            isolation_profile,
                            ecosystem.id,
                        )
                    existing_provider.connection_config = connection_config
                continue

            # Log embedding model status for new providers
            if ecosystem_embedding_model:
                logger.info(f"Ecosystem {ecosystem.name} has embedding model: {ecosystem_embedding_model}")
            else:
                logger.info(f"Ecosystem {ecosystem.name} has no embedding model configured - RAG will be unavailable until configured")

            # Create providers based on enhanced configuration
            if enhanced_configs:
                # Create all configured providers for this ecosystem
                for provider_name, config in enhanced_configs.items():
                    # Skip inactive providers
                    if not config.get('is_active', True):
                        logger.info(f"Skipping inactive provider {provider_name}")
                        continue

                    # Handle ecosystem-specific connection config (e.g., {ecosystem_id} placeholder)
                    connection_config = config.get('connection_config', {}).copy()
                    if 'persist_directory' in connection_config:
                        connection_config['persist_directory'] = build_chroma_persist_directory(
                            isolation_profile,
                            ecosystem.id,
                        )

                    # Resolve environment variable placeholders in connection config
                    connection_config = _resolve_env_vars_in_config(connection_config)
                    connection_config["data_plane"] = isolation_profile.data_plane
                    connection_config["surface_scope"] = isolation_profile.surface
                    connection_config["namespace_prefix"] = isolation_profile.vector_namespace
                    connection_config["ecosystem_slug"] = isolation_profile.slug

                    # Determine if this provider should be active/default based on env var
                    # VECTOR_DB_DEFAULT_PROVIDER determines which provider is active in this environment
                    # This allows dev to use chroma while prod uses pgvector
                    is_env_default = (provider_name == env_default_provider)

                    # Only the environment's default provider should be active
                    # Other providers are created but inactive (available for manual switching)
                    is_active = is_env_default
                    is_default = is_env_default

                    # is_public only applies to the active provider in admin ecosystem
                    is_public = is_env_default and config.get('is_public', False) if ecosystem.id == ADMIN_ECOSYSTEM_ID else False

                    # Create provider with environment-aware configuration
                    provider = EcosystemVectorProvider(
                        ecosystem_id=ecosystem.id,
                        provider_name=provider_name,
                        is_active=is_active,
                        is_default=is_default,
                        is_public=is_public,
                        connection_config=connection_config,
                        chunk_size=config.get('chunking_config', {}).get('default_chunk_size', 1000),
                        chunk_overlap=config.get('chunking_config', {}).get('default_chunk_overlap', 200),
                        embedding_model=ecosystem_embedding_model  # Each ecosystem uses its own model (no admin fallback)
                    )

                    db.add(provider)
                    status = "ACTIVE/DEFAULT" if is_active else "inactive"
                    logger.info(f"Created {provider_name} provider for ecosystem {ecosystem.name} [{status}]")
                
                # Ensure only one default provider per ecosystem
                default_providers = db.query(EcosystemVectorProvider).filter(
                    EcosystemVectorProvider.ecosystem_id == ecosystem.id,
                    EcosystemVectorProvider.is_default == True
                ).all()
                
                if len(default_providers) > 1:
                    # Keep the first one as default, unset others
                    for provider in default_providers[1:]:
                        provider.is_default = False
                        logger.info(f"Unset default flag for {provider.provider_name} in ecosystem {ecosystem.name}")
                
                elif len(default_providers) == 0:
                    # Set the first provider as default if none are set
                    first_provider = db.query(EcosystemVectorProvider).filter(
                        EcosystemVectorProvider.ecosystem_id == ecosystem.id
                    ).first()
                    if first_provider:
                        first_provider.is_default = True
                        logger.info(f"Set {first_provider.provider_name} as default for ecosystem {ecosystem.name}")
                
            else:
                # Fallback to basic Chroma provider (existing behavior)
                provider = EcosystemVectorProvider(
                    ecosystem_id=ecosystem.id,
                    provider_name="chroma",
                    is_active=True,
                    is_default=True,  # Set as default so system works immediately
                    connection_config={
                        "persist_directory": build_chroma_persist_directory(isolation_profile, ecosystem.id),
                        "data_plane": isolation_profile.data_plane,
                        "surface_scope": isolation_profile.surface,
                        "namespace_prefix": isolation_profile.vector_namespace,
                        "ecosystem_slug": isolation_profile.slug,
                    },
                    chunk_size=1000,
                    chunk_overlap=200,
                    embedding_model=ecosystem_embedding_model  # Each ecosystem uses its own model (no admin fallback)
                )
                
                db.add(provider)
                logger.info(f"Created fallback Chroma provider for ecosystem {ecosystem.name}")
        
        db.commit()
        logger.info("Vector DB providers seeded successfully with enhanced configuration")
        
    except Exception as e:
        logger.error(f"Error seeding vector DB providers: {e}")
        db.rollback()
        raise

def seed_vector_db_collections(db: Session):
    """Seed default collections for each ecosystem."""
    try:
        # Get all ecosystems with their providers
        from modules.models import Ecosystem
        ecosystems = db.query(Ecosystem).all()
        
        for ecosystem in ecosystems:
            provider = db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.ecosystem_id == ecosystem.id,
                EcosystemVectorProvider.is_default == True
            ).first()
            
            if not provider:
                logger.warning(f"No default provider found for ecosystem {ecosystem.name}")
                continue
            
            # Don't create collections during seeding - let them be created dynamically
            # when documents are processed with actual embedding models
            logger.info(f"Skipping collection creation for ecosystem {ecosystem.name} - collections will be created dynamically")
        
        db.commit()
        logger.info("Vector DB collections seeded successfully")
        
    except Exception as e:
        logger.error(f"Error seeding vector DB collections: {e}")
        db.rollback()
        raise

def seed_vector_db_analytics(db: Session):
    """Seed initial vector DB analytics records."""
    try:
        # Get all ecosystems
        from modules.models import Ecosystem
        ecosystems = db.query(Ecosystem).all()
        
        for ecosystem in ecosystems:
            # Check if analytics already exist
            existing_analytics = db.query(VectorDBAnalytics).filter(
                VectorDBAnalytics.ecosystem_id == ecosystem.id
            ).first()
            
            if existing_analytics:
                continue
            
            # Create initial analytics record
            analytics = VectorDBAnalytics(
                ecosystem_id=ecosystem.id,
                query_count=0,
                successful_queries=0,
                failed_queries=0,
                avg_response_time_ms=0,
                total_tokens_processed=0,
                embedding_cost=0.0,
                query_cost=0.0,
                cache_hit_rate=0.0,
                avg_similarity_score=0.0,
                date=datetime.now().date()
            )
            
            db.add(analytics)
            logger.info(f"Created analytics record for ecosystem {ecosystem.name}")
        
        db.commit()
        logger.info("Vector DB analytics seeded successfully")
        
    except Exception as e:
        logger.error(f"Error seeding vector DB analytics: {e}")
        db.rollback()
        raise

def seed_vector_db_prompts(db: Session):
    """Seed vector DB related prompts for agents."""
    try:
        # MCP migration: Tool models removed
        
        # Vector DB tool prompts
        vector_tool_prompts = [
            {
                "tool_id": "vector_upload_document",
                "name": "Upload Document to Vector DB",
                "description": "Upload and process a document for vector storage and retrieval",
                "system_prompt": """You are a document processing assistant. When a user wants to upload a document to the vector database:

1. Ask for the file path and target collection name
2. Use the vector_upload_document tool to process the file
3. Provide feedback on the upload status and any issues
4. If successful, mention the document ID and chunk count
5. If failed, explain the error and suggest solutions

Always be helpful and informative about the document processing workflow.""",
                "user_prompt": "I want to upload a document to the vector database. Can you help me with that?",
                "category": "vector_db",
                "provider": "system",
                "permission_level": "ecosystem",
                "ecosystem_restricted": True,
                "implemented": True,
                "system_level_enabled": True,
                "ecosystem_level_enabled": True,
                "agent_level_enabled": True,
                "async_support": False,
                "streaming_support": False,
                "capabilities": ["document_processing", "vector_storage"],
                "prompt_template": "Use this tool to upload documents to the vector database for semantic search and retrieval. Provide the file path, filename, and optionally a collection name."
            },
            {
                "tool_id": "vector_search_documents",
                "name": "Search Vector Documents",
                "description": "Search documents using vector similarity and semantic search",
                "system_prompt": """You are a document search assistant. When a user wants to search through documents:

1. Ask for their search query and any specific requirements
2. Use the vector_search_documents tool with appropriate parameters
3. Present results in a clear, organized manner
4. Highlight relevant information and similarity scores
5. Offer to search across multiple collections if needed
6. Provide context about the source documents

Always be thorough in presenting search results and explain the relevance.""",
                "user_prompt": "I need to search through my documents. Can you help me find relevant information?",
                "category": "vector_db",
                "provider": "system",
                "permission_level": "ecosystem",
                "ecosystem_restricted": True,
                "implemented": True,
                "system_level_enabled": True,
                "ecosystem_level_enabled": True,
                "agent_level_enabled": True,
                "async_support": False,
                "streaming_support": False,
                "capabilities": ["semantic_search", "vector_retrieval"],
                "prompt_template": "Use this tool to search through documents using semantic similarity. Provide a search query and optionally specify collection name, number of results, and similarity threshold."
            },
            {
                "tool_id": "vector_get_similar_documents",
                "name": "Find Similar Documents",
                "description": "Find documents similar to a given document using vector similarity",
                "system_prompt": """You are a document similarity assistant. When a user wants to find similar documents:

1. Ask for the document ID or reference document
2. Use the vector_get_similar_documents tool to find similar content
3. Present similar documents with relevance scores
4. Explain why documents are considered similar
5. Offer to search for more or fewer results if needed
6. Provide context about the similarity analysis

Always explain the similarity reasoning and help users understand document relationships.""",
                "user_prompt": "I want to find documents similar to a specific document. Can you help me?",
                "category": "vector_db",
                "provider": "system",
                "permission_level": "ecosystem",
                "ecosystem_restricted": True,
                "implemented": True,
                "system_level_enabled": True,
                "ecosystem_level_enabled": True,
                "agent_level_enabled": True,
                "async_support": False,
                "streaming_support": False,
                "capabilities": ["similarity_search", "document_recommendation"],
                "prompt_template": "Use this tool to find documents similar to a given document. Provide the document ID and optionally specify number of results and similarity threshold."
            },
            {
                "tool_id": "vector_get_collection_stats",
                "name": "Get Collection Statistics",
                "description": "Get detailed statistics for a vector collection",
                "system_prompt": """You are a vector database analytics assistant. When a user wants collection statistics:

1. Ask which collection they want statistics for
2. Use the vector_get_collection_stats tool to retrieve metrics
3. Present statistics in a clear, organized format
4. Explain what each metric means
5. Offer insights about collection health and usage
6. Suggest optimizations if needed

Always provide context for the statistics and help users understand their data.""",
                "user_prompt": "I want to see statistics about my document collections. Can you help me?",
                "category": "vector_db",
                "provider": "system",
                "permission_level": "ecosystem",
                "ecosystem_restricted": True,
                "implemented": True,
                "system_level_enabled": True,
                "ecosystem_level_enabled": True,
                "agent_level_enabled": True,
                "async_support": False,
                "streaming_support": False,
                "capabilities": ["analytics", "monitoring"],
                "prompt_template": "Use this tool to get statistics about a vector collection. Provide the collection name to get document count, chunk count, and other metrics."
            },
            {
                "tool_id": "vector_list_documents",
                "name": "List Vector Documents",
                "description": "List documents in the vector database with filtering options",
                "system_prompt": """You are a document management assistant. When a user wants to list documents:

1. Ask about any specific filters they want to apply
2. Use the vector_list_documents tool with appropriate parameters
3. Present the document list in a clear, organized manner
4. Show key information like status, size, and upload date
5. Offer to filter by collection, status, or other criteria
6. Help users understand their document inventory

Always be helpful in managing and organizing document information.""",
                "user_prompt": "I want to see a list of my documents. Can you help me?",
                "category": "vector_db",
                "provider": "system",
                "permission_level": "ecosystem",
                "ecosystem_restricted": True,
                "implemented": True,
                "system_level_enabled": True,
                "ecosystem_level_enabled": True,
                "agent_level_enabled": True,
                "async_support": False,
                "streaming_support": False,
                "capabilities": ["document_management", "listing"],
                "prompt_template": "Use this tool to list documents in the vector database. Optionally specify collection name, limit, and offset for pagination."
            },
            {
                "tool_id": "vector_delete_document",
                "name": "Delete Vector Document",
                "description": "Delete a document and its chunks from the vector index",
                "system_prompt": """You are a document cleanup assistant. When a user wants to delete a document:

1. Confirm the document they want to delete
2. Explain the consequences of deletion (permanent removal)
3. Use the vector_delete_document tool with the document ID
4. Provide confirmation of successful deletion
5. Offer to list remaining documents if needed
6. Help users maintain a clean document database

Always be careful with deletions and ensure users understand the permanent nature of the action.""",
                "user_prompt": "I want to delete a document from the vector database. Can you help me?",
                "category": "vector_db",
                "provider": "system",
                "permission_level": "ecosystem",
                "ecosystem_restricted": True,
                "implemented": True,
                "system_level_enabled": True,
                "ecosystem_level_enabled": True,
                "agent_level_enabled": True,
                "async_support": False,
                "streaming_support": False,
                "capabilities": ["document_deletion", "cleanup"],
                "prompt_template": "Use this tool to delete a document from the vector database. Provide the document ID to remove it and all its chunks from the index."
            }
        ]
        
        for prompt_data in vector_tool_prompts:
            # Check if tool already exists
            existing_tool = db.query(ToolRegistry).filter(
                ToolRegistry.tool_name == prompt_data["tool_id"]
            ).first()
            
            if existing_tool:
                logger.info(f"Tool {prompt_data['tool_id']} already exists")
                continue
            
            # Create system tool
            tool = ToolRegistry(
                tool_id=prompt_data["tool_id"],
                name=prompt_data["name"],
                description=prompt_data["description"],
                category="vector_db",
                provider="system",
                implemented=True,
                system_level_enabled=True,
                ecosystem_level_enabled=True,
                agent_level_enabled=True,
                # Phase 3: Implementation details (placeholder)
                implementation_module=None,
                implementation_function=None,
                capabilities=prompt_data.get("capabilities", []),
                # Prompt configurations
                default_when_to_use_prompt=prompt_data["user_prompt"],
                default_how_to_use_prompt=prompt_data["prompt_template"],
                default_system_prompt_addition=prompt_data["system_prompt"]
            )
            
            db.add(tool)
            logger.info(f"Created vector DB tool: {prompt_data['tool_id']}")
        
        db.commit()
        logger.info("Vector DB prompts seeded successfully")
        
    except Exception as e:
        logger.error(f"Error seeding vector DB prompts: {e}")
        db.rollback()
        raise

def verify_vector_db_seeding(db: Session):
    """Verify that vector DB seeding was successful."""
    try:
        # Check providers
        provider_count = db.query(EcosystemVectorProvider).count()
        logger.info(f"Vector DB providers: {provider_count}")
        
        # Check collections
        collection_count = db.query(EcosystemVectorCollection).count()
        logger.info(f"Vector DB collections: {collection_count}")
        
        # Check analytics
        analytics_count = db.query(VectorDBAnalytics).count()
        logger.info(f"Vector DB analytics records: {analytics_count}")
        
        # Check system tools
        # MCP migration: Tool models removed
        # Since SystemTool doesn't have a category field, just count all tools
        vector_tools_count = db.query(ToolRegistry).count()
        logger.info(f"System tools: {vector_tools_count}")
        
        return {
            "providers": provider_count,
            "collections": collection_count,
            "analytics": analytics_count,
            "tools": vector_tools_count
        }
        
    except Exception as e:
        logger.error(f"Error verifying vector DB seeding: {e}")
        return None

def seed_complete_vector_db():
    """Complete vector DB seeding process."""
    db = SessionLocal()
    try:
        logger.info("Starting complete vector DB seeding...")
        
        # Seed providers
        seed_vector_db_providers(db)
        
        # Seed collections
        seed_vector_db_collections(db)
        
        # Seed analytics
        seed_vector_db_analytics(db)
        
        # Seed prompts
        seed_vector_db_prompts(db)
        
        # Verify seeding
        results = verify_vector_db_seeding(db)
        
        logger.info("Complete vector DB seeding finished successfully")
        logger.info(f"Seeding results: {results}")
        
    except Exception as e:
        logger.error(f"Error in complete vector DB seeding: {e}")
        raise
    finally:
        db.close()

def verify_vector_db_seeding():
    """Verify vector DB seeding from outside database session."""
    try:
        from modules.database import SessionLocal
        db = SessionLocal()
        try:
            result = verify_vector_db_seeding(db)
            if result:
                print(" Vector DB setup verified successfully")
                print(f"   Providers: {result.get('providers', 0)}")
                print(f"   Collections: {result.get('collections', 0)}")
                print(f"   Analytics: {result.get('analytics', 0)}")
                print(f"   Tools: {result.get('tools', 0)}")
            else:
                print(" Vector DB setup incomplete - this is expected without optional dependencies")
            return result
        finally:
            db.close()
    except ImportError as e:
        print(f" Vector DB dependencies not available: {e}")
        print(" Install with: poetry install --only vector-db")
        return False
    except Exception as e:
        print(f" Vector DB verification error: {e}")
        return False

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    # REMOVED: seed_complete_vector_db()  # This was causing automatic seeding!
    # Seeding should only be controlled by the launcher, not automatic on import
    print("Vector DB seed module loaded - use seed_complete_vector_db() function explicitly") 