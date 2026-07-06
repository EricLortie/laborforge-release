"""
Data Source Nodes for LangGraph Workflows

These nodes fetch data from various external sources including APIs,
databases, files, and vector stores.
"""

import logging
import json
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

from modules.database import SessionLocal
from modules.mcp.client_manager import get_mcp_client_manager
from modules.mcp.server_resolution import resolve_mcp_server_instance
from modules.mcp.tool_execution import log_audited_mcp_tool_call
from modules.workflows.nodes.base import WorkflowNode, ProviderAwareNode, NodeExecutionError
from modules.security.url_validator import validate_url_strict, SSRFValidationError

logger = logging.getLogger(__name__)


class HTTPRequestNode(WorkflowNode):
    """
    Make HTTP API requests.
    
    Config:
        method: HTTP method (GET, POST, PUT, DELETE, PATCH)
        url: Request URL (supports {{state.key}} interpolation)
        headers: Dict of headers (supports interpolation)
        body: Request body (dict or string, supports interpolation)
        timeout: Request timeout in seconds (default: 30)
        output_key: Key to store response data (default: "http_response")
        include_status: Whether to include HTTP status in output (default: true)
        include_headers: Whether to include response headers (default: false)
    
    Output State:
        <output_key>: Response data (parsed JSON or text)
        http_status: HTTP status code (if include_status=true)
        http_headers: Response headers dict (if include_headers=true)
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "http_request", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        import aiohttp
        
        # Get configuration
        method = self._get_config_value("method", required=True).upper()
        url = self._get_config_value("url", required=True)
        url = self._interpolate(url, state)
        
        headers = self._get_config_value("headers", default={})
        headers = self._interpolate_dict(headers, state)
        
        body = self._get_config_value("body")
        if body:
            body = self._interpolate_dict(body, state) if isinstance(body, dict) else self._interpolate(body, state)
        
        timeout = self._get_config_value("timeout", default=30)
        output_key = self._get_config_value("output_key", default="http_response")
        include_status = self._get_config_value("include_status", default=True)
        include_headers = self._get_config_value("include_headers", default=False)

        # SSRF protection: validate URL before making request
        try:
            validate_url_strict(url)
        except SSRFValidationError as e:
            raise NodeExecutionError(
                self.node_id,
                f"URL validation failed: {e.reason}"
            )

        # Make request
        start_time = datetime.now(timezone.utc)

        try:
            async with aiohttp.ClientSession() as session:
                async with session.request(
                    method=method,
                    url=url,
                    headers=headers,
                    json=body if isinstance(body, dict) else None,
                    data=body if isinstance(body, str) else None,
                    timeout=aiohttp.ClientTimeout(total=timeout)
                ) as response:
                    # Try to parse as JSON, fall back to text
                    try:
                        data = await response.json()
                    except:
                        data = await response.text()
                    
                    duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
                    
                    # Build result
                    result_data = {
                        output_key: data
                    }
                    
                    if include_status:
                        result_data["http_status"] = response.status
                    
                    if include_headers:
                        result_data["http_headers"] = dict(response.headers)
                    
                    return {
                        "data": result_data,
                        "logs": [f"HTTP {method} {url} -> {response.status} ({duration_ms}ms)"]
                    }
        
        except aiohttp.ClientError as e:
            raise NodeExecutionError(
                self.node_id,
                f"HTTP request failed: {str(e)}",
                original_error=e
            )


class DatabaseQueryNode(WorkflowNode):
    """
    Execute database queries.
    
    Config:
        query: SQL query (supports {{state.key}} interpolation)
        query_type: "select" | "insert" | "update" | "delete"
        parameters: Dict of query parameters (supports interpolation)
        output_key: Key to store query results (default: "query_results")
        max_rows: Maximum rows to return for SELECT (default: 1000)
    
    Output State:
        <output_key>: Query results (list of dicts for SELECT, row count for others)
        rows_affected: Number of rows affected
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "database_query", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        from modules.database import SessionLocal
        from sqlalchemy import text
        
        # Get configuration
        query = self._get_config_value("query", required=True)
        query = self._interpolate(query, state)
        
        query_type = self._get_config_value("query_type", required=True).lower()
        parameters = self._get_config_value("parameters", default={})
        parameters = self._interpolate_dict(parameters, state)
        
        output_key = self._get_config_value("output_key", default="query_results")
        max_rows = self._get_config_value("max_rows", default=1000)
        
        # Execute query
        db = SessionLocal()
        try:
            start_time = datetime.now(timezone.utc)
            
            if query_type == "select":
                result = db.execute(text(query), parameters)
                rows = result.fetchmany(max_rows)
                
                # Convert to list of dicts
                data = [dict(row._mapping) for row in rows]
                rows_affected = len(data)
            else:
                result = db.execute(text(query), parameters)
                db.commit()
                rows_affected = result.rowcount
                data = {"rows_affected": rows_affected}
            
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            return {
                "data": {
                    output_key: data,
                    "rows_affected": rows_affected
                },
                "logs": [f"Database {query_type.upper()} query executed: {rows_affected} rows ({duration_ms}ms)"]
            }
        
        except Exception as e:
            db.rollback()
            raise NodeExecutionError(
                self.node_id,
                f"Database query failed: {str(e)}",
                original_error=e
            )
        finally:
            db.close()


class FileReadNode(ProviderAwareNode):
    """
    Read file from active file storage provider.
    
    Uses the ecosystem's configured default file storage provider (e.g., AWS S3, MinIO, Local)
    with optional override capability. This implements the "Active Provider" pattern.
    
    Config:
        file_path: Path to file (supports {{state.key}} interpolation)
        provider_override: Optional provider name to override default (e.g., "minio", "s3", "local")
        encoding: File encoding for text files (default: "utf-8", or "binary" for binary files)
        output_key: Key to store file content (default: "file_contents")
        include_metadata: Whether to include file metadata (default: true)
    
    Output State:
        <output_key>: File content (text string or binary hex)
        <output_key>_metadata: File metadata (provider, path, size, etc.)
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None, db=None):
        super().__init__(node_id, "file_read", config, label, db)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get file storage service for this ecosystem
        storage_service = self._get_file_storage_service(state)
        
        # Get configuration
        file_path = self._get_config_value("file_path", required=True)
        file_path = self._interpolate(file_path, state)
        
        provider_override = self._get_config_value("provider_override")
        encoding = self._get_config_value("encoding", default="utf-8")
        output_key = self._get_config_value("output_key", default="file_contents")
        include_metadata = self._get_config_value("include_metadata", default=True)
        
        # Get provider instance (default or override)
        start_time = datetime.now(timezone.utc)
        
        try:
            provider_instance, provider_config = await storage_service._get_storage_provider_instance(provider_override)
            
            # Download file
            file_data = await provider_instance.download_file(file_path)
            
            # Decode based on encoding
            if encoding and encoding != "binary":
                try:
                    content = file_data.decode(encoding)
                except UnicodeDecodeError as e:
                    logger.warning(f"Failed to decode file with {encoding}, falling back to binary: {e}")
                    content = file_data.hex()  # Convert to hex string for JSON serialization
            else:
                content = file_data.hex()  # Binary mode
            
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            # Build result
            result_data = {
                output_key: content
            }
            
            if include_metadata:
                result_data[f"{output_key}_metadata"] = {
                    "provider": provider_config.provider_name,
                    "provider_type": provider_config.provider_type,
                    "file_path": file_path,
                    "size_bytes": len(file_data),
                    "encoding": encoding,
                    "read_time_ms": duration_ms
                }
            
            return {
                "state": result_data,
                "logs": [f"Read file from {provider_config.provider_name}: {file_path} ({len(file_data)} bytes, {duration_ms}ms)"]
            }
        
        except Exception as e:
            raise NodeExecutionError(
                self.node_id,
                f"File read failed: {str(e)}",
                original_error=e
            )


class VectorSearchNode(ProviderAwareNode):
    """
    Search in active vector storage provider with advanced filtering.
    
    Uses the ecosystem's configured default vector storage provider (e.g., ChromaDB, Qdrant, Pinecone)
    with optional override capability. This implements the "Active Provider" pattern.
    
    Config:
        query: Search query (required, supports {{state.key}} interpolation)
        collection_name: Collection name (optional, uses provider default)
        top_k: Number of results to return (default: 5)
        filter: JSON metadata filter (optional, e.g., '{"author": "John", "year": 2024}')
        score_threshold: Minimum similarity score 0.0-1.0 (optional, replaces min_similarity)
        include_metadata: Whether to include document metadata (default: true)
        provider_override: Optional provider name to override default (e.g., "chroma", "qdrant", "pinecone")
        output_key: Key to store search results (default: "search_results")
    
    Output State:
        <output_key>: List of search results with content and scores
        <output_key>_metadata: Query info, result count, provider, etc.
    
    Examples:
        # Basic search
        config: {query: "AI news", top_k: 10}
        
        # With metadata filter
        config: {
            query: "AI news",
            filter: '{"category": "technology", "year": 2024}'
        }
        
        # With score threshold
        config: {
            query: "AI news",
            score_threshold: 0.7  # Only results with similarity >= 70%
        }
        
        # With dynamic filter from state
        config: {
            query: "{{state.user_query}}",
            filter: '{"author": "{{state.author_name}}"}'
        }
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None, db=None):
        super().__init__(node_id, "vector_search", config, label, db)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get vector provider service for this ecosystem
        vector_service = self._get_vector_provider_service(state)
        
        # Get configuration
        query = self._get_config_value("query", required=True)
        query = self._interpolate(query, state)
        
        provider_override = self._get_config_value("provider_override")
        collection_name = self._get_config_value("collection_name")
        top_k = self._get_config_value("top_k", default=5)
        output_key = self._get_config_value("output_key", default="search_results")
        include_metadata = self._get_config_value("include_metadata", default=True)
        
        # NEW: Parse filter configuration (JSON string to dict)
        filter_config = self._get_config_value("filter")
        filter_dict = None
        if filter_config:
            import json
            try:
                # Interpolate state variables in filter
                filter_config = self._interpolate(filter_config, state)
                filter_dict = json.loads(filter_config)
                logger.info(f"Parsed filter: {filter_dict}")
            except json.JSONDecodeError as e:
                raise NodeExecutionError(
                    self.node_id,
                    f"Invalid filter JSON: '{filter_config}'. Error: {str(e)}"
                )
        
        # NEW: Get score threshold (replaces min_similarity)
        score_threshold = self._get_config_value("score_threshold")
        if score_threshold is None:
            # Fallback to min_similarity for backward compatibility
            score_threshold = self._get_config_value("min_similarity", default=0.0)
        else:
            score_threshold = float(score_threshold)
        
        # Get provider (default or override)
        start_time = datetime.now(timezone.utc)
        
        try:
            # Get provider config
            if provider_override:
                provider_config = vector_service.get_provider_by_name(provider_override)
            else:
                provider_config = vector_service.get_default_provider()
            
            if not provider_config:
                raise NodeExecutionError(
                    self.node_id,
                    f"No vector provider configured{' with name: ' + provider_override if provider_override else ''}"
                )
            
            # Create provider instance
            from modules.providers.vector_factory import VectorProviderFactory
            provider_instance = VectorProviderFactory.get_provider(
                provider_config.provider_name,
                state["ecosystem_id"],
                provider_config.connection_config
            )
            
            # Perform search with filters
            results = await provider_instance.search(
                collection_name=collection_name,
                query_text=query,
                top_k=top_k,
                filters=filter_dict  # Pass metadata filter to provider
            )
            
            # Apply score threshold (post-search filtering)
            if score_threshold > 0.0:
                results = [r for r in results if r.get("similarity", 0.0) >= score_threshold]
            
            # Format results
            formatted_results = []
            for result in results:
                formatted_result = {
                    "content": result.get("content", ""),
                    "similarity": result.get("similarity", 0.0)
                }
                
                if include_metadata and "metadata" in result:
                    formatted_result["metadata"] = result["metadata"]
                
                formatted_results.append(formatted_result)
            
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            # Build log message
            log_parts = [f"Vector search in {provider_config.provider_name}: {len(formatted_results)} results"]
            if filter_dict:
                log_parts.append(f"with filter {filter_dict}")
            if score_threshold > 0.0:
                log_parts.append(f"threshold >= {score_threshold}")
            log_parts.append(f"({duration_ms}ms)")
            
            return {
                "state": {
                    output_key: formatted_results,
                    f"{output_key}_metadata": {
                        "provider": provider_config.provider_name,
                        "query": query,
                        "collection": collection_name,
                        "result_count": len(formatted_results),
                        "top_k": top_k,
                        "filter": filter_dict,
                        "score_threshold": score_threshold if score_threshold > 0.0 else None,
                        "search_time_ms": duration_ms
                    }
                },
                "logs": [" ".join(log_parts)]
            }
        
        except Exception as e:
            raise NodeExecutionError(
                self.node_id,
                f"Vector search failed: {str(e)}",
                original_error=e
            )


class VectorUpsertNode(ProviderAwareNode):
    """
    Store/update vectors in active vector storage provider.
    
    Uses the ecosystem's configured default vector storage provider (e.g., ChromaDB, Qdrant, Pinecone)
    with optional override capability. This implements the "Active Provider" pattern.
    
    Supports automatic collection name generation based on embedding model dimensions and context
    (agent, conversation), or explicit collection naming.
    
    Config:
        documents_key: State key containing list of documents to upsert (required)
        auto_generate_collection: Auto-generate collection name based on context (default: true)
        collection_name: Explicit collection name (optional if auto_generate is true)
        agent_id: Agent ID for context-aware collection naming (optional, supports {{state.key}})
        conversation_id: Conversation ID for context-aware collection naming (optional, supports {{state.key}})
        embedding_model: Override default embedding model (optional, supports {{state.key}})
        provider_override: Optional provider name to override default (e.g., "chroma", "qdrant", "pinecone")
        batch_size: Number of documents to upsert per batch (default: 100)
        output_key: Key to store upsert result (default: "upsert_result")
    
    Output State:
        <output_key>: Dict with upserted_count, collection, provider
        <output_key>_metadata: Additional metadata about the upsert operation
    
    Examples:
        # Auto-generate ecosystem-level collection
        config: {documents_key: "docs", auto_generate_collection: true}
        → Creates: "collection_1536d"
        
        # Auto-generate agent-specific collection
        config: {documents_key: "docs", auto_generate_collection: true, agent_id: "{{state.agent_id}}"}
        → Creates: "collection_1536d_agent_5"
        
        # Auto-generate conversation-specific collection
        config: {documents_key: "docs", auto_generate_collection: true, agent_id: 5, conversation_id: 123}
        → Creates: "collection_1536d_agent_5_conv_123"
        
        # Explicit collection name
        config: {documents_key: "docs", collection_name: "my_collection", auto_generate_collection: false}
        → Creates: "my_collection"
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None, db=None):
        super().__init__(node_id, "vector_upsert", config, label, db)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get vector provider service for this ecosystem
        vector_service = self._get_vector_provider_service(state)
        ecosystem_id = state.get("ecosystem_id")
        
        # Get configuration
        documents_key = self._get_config_value("documents_key", required=True)
        provider_override = self._get_config_value("provider_override")
        auto_generate = self._get_config_value("auto_generate_collection", default=True)
        collection_name = self._get_config_value("collection_name")
        agent_id = self._get_config_value("agent_id")
        conversation_id = self._get_config_value("conversation_id")
        embedding_model = self._get_config_value("embedding_model")
        batch_size = self._get_config_value("batch_size", default=100)
        output_key = self._get_config_value("output_key", default="upsert_result")
        
        # Interpolate context values from state
        if agent_id:
            agent_id = self._interpolate(str(agent_id), state)
            agent_id = int(agent_id) if agent_id and agent_id.isdigit() else None
        
        if conversation_id:
            conversation_id = self._interpolate(str(conversation_id), state)
            conversation_id = int(conversation_id) if conversation_id and conversation_id.isdigit() else None
        
        if embedding_model:
            embedding_model = self._interpolate(str(embedding_model), state)
        
        # Determine collection name
        if auto_generate and not collection_name:
            # Use VectorProviderService to auto-generate collection name
            from modules.services.vector_provider_service import VectorProviderService
            vector_provider_service = VectorProviderService(self.db, ecosystem_id)
            
            collection = vector_provider_service.get_or_create_collection(
                collection_name=None,  # Let service generate
                embedding_model=embedding_model,
                agent_id=agent_id,
                conversation_id=conversation_id
            )
            
            if not collection:
                raise NodeExecutionError(
                    self.node_id,
                    "Failed to auto-generate collection. Ensure embedding model is configured."
                )
            
            collection_name = collection.collection_name
            logger.info(f"Auto-generated collection name: {collection_name}")
        elif collection_name:
            # Use explicit collection name
            collection_name = self._interpolate(collection_name, state)
        else:
            raise NodeExecutionError(
                self.node_id,
                "Either collection_name must be provided or auto_generate_collection must be true"
            )
        
        # Get documents from state
        documents = state.get("state", {}).get(documents_key)
        if not documents:
            raise NodeExecutionError(
                self.node_id,
                f"Documents key '{documents_key}' not found in state or is empty"
            )
        
        if not isinstance(documents, list):
            raise NodeExecutionError(
                self.node_id,
                f"Documents must be a list, got {type(documents).__name__}"
            )
        
        # Get provider (default or override)
        start_time = datetime.now(timezone.utc)
        
        try:
            # Get provider config
            if provider_override:
                provider_config = vector_service.get_provider_by_name(provider_override)
            else:
                provider_config = vector_service.get_default_provider()
            
            if not provider_config:
                raise NodeExecutionError(
                    self.node_id,
                    f"No vector provider configured{' with name: ' + provider_override if provider_override else ''}"
                )
            
            # Create provider instance
            from modules.providers.vector_factory import VectorProviderFactory
            provider_instance = VectorProviderFactory.get_provider(
                provider_config.provider_name,
                state["ecosystem_id"],
                provider_config.connection_config
            )
            
            # Upsert documents in batches
            total_upserted = 0
            for i in range(0, len(documents), batch_size):
                batch = documents[i:i + batch_size]
                await provider_instance.upsert(
                    collection_name=collection_name,
                    documents=batch
                )
                total_upserted += len(batch)
            
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            return {
                "state": {
                    output_key: {
                        "upserted_count": total_upserted,
                        "collection": collection_name,
                        "provider": provider_config.provider_name
                    },
                    f"{output_key}_metadata": {
                        "provider": provider_config.provider_name,
                        "collection": collection_name,
                        "batch_size": batch_size,
                        "batches": (len(documents) + batch_size - 1) // batch_size,
                        "upsert_time_ms": duration_ms
                    }
                },
                "logs": [f"Upserted {total_upserted} documents to {provider_config.provider_name}: {collection_name} ({duration_ms}ms)"]
            }
        
        except Exception as e:
            raise NodeExecutionError(
                self.node_id,
                f"Vector upsert failed: {str(e)}",
                original_error=e
            )


class DocumentProcessNode(ProviderAwareNode):
    """
    Full document processing pipeline: file → chunks → vectors.
    
    This node orchestrates the complete document processing flow:
    1. Read file from active file storage provider
    2. Extract text content
    3. Chunk content using configured strategy
    4. Generate embeddings
    5. Store in active vector storage provider
    
    Uses the ecosystem's configured default providers with optional overrides.
    Supports automatic collection name generation based on context.
    
    Config:
        file_path: Path to document (supports {{state.key}} interpolation) (required)
        file_provider_override: Optional file provider override
        vector_provider_override: Optional vector provider override
        auto_generate_collection: Auto-generate collection name (default: true)
        collection_name: Explicit collection name (optional if auto_generate is true)
        agent_id: Agent ID for context-aware collection naming (optional, supports {{state.key}})
        conversation_id: Conversation ID for context-aware collection naming (optional, supports {{state.key}})
        embedding_model: Override default embedding model (optional, supports {{state.key}})
        chunking_strategy: "smart" | "fixed_size" | "semantic" | "paragraph" (default: "smart")
        chunk_size: Chunk size for fixed_size strategy (default: 1000)
        chunk_overlap: Chunk overlap for fixed_size strategy (default: 200)
        output_key: Key to store processing result (default: "processing_result")
    
    Output State:
        <output_key>: Dict with chunks_created, vectors_stored, collection, providers
        chunks_created: Number of chunks created
        vectors_stored: Number of vectors stored
        <output_key>_metadata: Detailed processing metadata
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None, db=None):
        super().__init__(node_id, "document_process", config, label, db)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get services
        storage_service = self._get_file_storage_service(state)
        vector_service = self._get_content_vector_service(state)
        ecosystem_id = state.get("ecosystem_id")
        
        # Get configuration
        file_path = self._get_config_value("file_path", required=True)
        file_path = self._interpolate(file_path, state)
        
        file_provider_override = self._get_config_value("file_provider_override")
        vector_provider_override = self._get_config_value("vector_provider_override")
        auto_generate = self._get_config_value("auto_generate_collection", default=True)
        collection_name = self._get_config_value("collection_name")
        agent_id = self._get_config_value("agent_id")
        conversation_id = self._get_config_value("conversation_id")
        embedding_model = self._get_config_value("embedding_model")
        chunking_strategy = self._get_config_value("chunking_strategy", default="smart")
        chunk_size = self._get_config_value("chunk_size", default=1000)
        chunk_overlap = self._get_config_value("chunk_overlap", default=200)
        output_key = self._get_config_value("output_key", default="processing_result")
        
        # Interpolate context values from state
        if agent_id:
            agent_id = self._interpolate(str(agent_id), state)
            agent_id = int(agent_id) if agent_id and agent_id.isdigit() else None
        
        if conversation_id:
            conversation_id = self._interpolate(str(conversation_id), state)
            conversation_id = int(conversation_id) if conversation_id and conversation_id.isdigit() else None
        
        if embedding_model:
            embedding_model = self._interpolate(str(embedding_model), state)
        
        # Determine collection name (same logic as VectorUpsertNode)
        if auto_generate and not collection_name:
            from modules.services.vector_provider_service import VectorProviderService
            vector_provider_service = VectorProviderService(self.db, ecosystem_id)
            
            collection = vector_provider_service.get_or_create_collection(
                collection_name=None,
                embedding_model=embedding_model,
                agent_id=agent_id,
                conversation_id=conversation_id
            )
            
            if not collection:
                raise NodeExecutionError(
                    self.node_id,
                    "Failed to auto-generate collection. Ensure embedding model is configured."
                )
            
            collection_name = collection.collection_name
            logger.info(f"Auto-generated collection name: {collection_name}")
        elif collection_name:
            collection_name = self._interpolate(collection_name, state)
        else:
            raise NodeExecutionError(
                self.node_id,
                "Either collection_name must be provided or auto_generate_collection must be true"
            )
        
        start_time = datetime.now(timezone.utc)
        
        try:
            # Step 1: Get file provider and read file
            file_provider_instance, file_provider_config = await storage_service._get_storage_provider_instance(file_provider_override)
            file_data = await file_provider_instance.download_file(file_path)
            
            logger.info(f"Downloaded file {file_path} ({len(file_data)} bytes) from {file_provider_config.provider_name}")
            
            # Step 2: Create Content record for processing
            from modules.models import Content
            from pathlib import Path
            
            filename = Path(file_path).name
            content = Content(
                ecosystem_id=ecosystem_id,
                filename=filename,
                path=file_path,  # Storage key/path
                file_size=len(file_data),
                content_type="application/octet-stream",  # Will be detected by processor
                storage_provider=file_provider_config.provider_name,
                vector_processing_status="pending",
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc)
            )
            
            self.db.add(content)
            self.db.commit()
            self.db.refresh(content)
            
            logger.info(f"Created Content record (ID: {content.id}) for {filename}")
            
            # Step 3: Create processing options
            processing_options = {
                "chunking_strategy": chunking_strategy,
                "chunk_size": chunk_size if chunking_strategy == "fixed_size" else None,
                "chunk_overlap": chunk_overlap if chunking_strategy == "fixed_size" else None,
                "embedding_model": embedding_model,
                "vector_provider": vector_provider_override
            }
            
            # Step 4: Process through ContentVectorService
            from modules.services.content_vector_service import ContentVectorService
            content_vector_service = ContentVectorService(self.db, ecosystem_id)
            
            logger.info(f"Processing content {content.id} through vector pipeline with collection: {collection_name}")
            
            processing_result = await content_vector_service.process_content_for_vector(
                content_id=content.id,
                collection_name=collection_name,
                processing_options=processing_options
            )
            
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            # Check if processing was successful
            if not processing_result.get("success", False):
                error_msg = processing_result.get("error", "Unknown error")
                logger.error(f"Document processing failed: {error_msg}")
                raise NodeExecutionError(
                    self.node_id,
                    f"Document processing failed: {error_msg}"
                )
            
            logger.info(
                f"Successfully processed document {filename}: "
                f"{processing_result.get('chunks_created', 0)} chunks created, "
                f"{processing_result.get('total_tokens', 0)} tokens"
            )
            
            return {
                "state": {
                    output_key: {
                        "content_id": content.id,
                        "file_path": file_path,
                        "filename": filename,
                        "file_size_bytes": len(file_data),
                        "file_provider": file_provider_config.provider_name,
                        "chunks_created": processing_result.get("chunks_created", 0),
                        "total_tokens": processing_result.get("total_tokens", 0),
                        "vector_document_id": processing_result.get("vector_document_id"),
                        "collection_name": processing_result.get("collection_name", collection_name),
                        "chunking_strategy": chunking_strategy,
                        "embedding_model": embedding_model,
                        "status": "completed"
                    },
                    f"{output_key}_metadata": {
                        "file_provider": file_provider_config.provider_name,
                        "vector_provider": vector_provider_override or "default",
                        "collection": processing_result.get("collection_name", collection_name),
                        "processing_time_ms": duration_ms
                    }
                },
                "logs": [
                    f"Processed document: {filename}",
                    f"File provider: {file_provider_config.provider_name}",
                    f"Chunks created: {processing_result.get('chunks_created', 0)}",
                    f"Total tokens: {processing_result.get('total_tokens', 0)}",
                    f"Collection: {processing_result.get('collection_name', collection_name)}",
                    f"Chunking strategy: {chunking_strategy}",
                    f"Processing time: {duration_ms}ms"
                ]
            }
        
        except Exception as e:
            raise NodeExecutionError(
                self.node_id,
                f"Document processing failed: {str(e)}",
                original_error=e
            )


class MCPToolCallNode(WorkflowNode):
    """
    Call a Model Context Protocol (MCP) tool.
    
    Config:
        mcp_server: MCP server name (e.g., "github", "admin")
        tool_name: Name of the tool to call
        tool_params: Dict of tool parameters (supports {{state.key}} interpolation)
        output_key: Key to store tool result (default: "mcp_result")
        timeout: Tool execution timeout in seconds (default: 60)
    
    Output State:
        <output_key>: Tool execution result
        mcp_metadata: Server, tool, duration, etc.
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "mcp_tool_call", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        import asyncio
        
        # Get configuration
        mcp_server = self._get_config_value("mcp_server", required=True)
        tool_name = self._get_config_value("tool_name", required=True)
        tool_params = self._get_config_value("tool_params", default={})
        tool_params = self._interpolate_dict(tool_params, state)
        
        output_key = self._get_config_value("output_key", default="mcp_result")
        timeout = self._get_config_value("timeout", default=60)

        ecosystem_id = self._get_state_value(state, "ecosystem_id")
        agent_id = self._get_state_value(state, "agent_id")
        user_id = (
            state.state.get("triggered_by_user_id")
            if hasattr(state, "state") and isinstance(state.state, dict)
            else None
        )
        if user_id is None and hasattr(state, "state") and isinstance(state.state, dict):
            user_id = state.state.get("user_id")
        conversation_id = (
            state.state.get("conversation_id")
            if hasattr(state, "state") and isinstance(state.state, dict)
            else None
        )
        audit_context = {}
        if hasattr(state, "state") and isinstance(state.state, dict):
            audit_context = state.state.get("reset_tool_audit_context") or {}
        elif isinstance(state, dict):
            audit_context = state.get("reset_tool_audit_context") or {}

        start_time = datetime.now(timezone.utc)
        db = SessionLocal()
        server_instance = None

        try:
            server_instance = resolve_mcp_server_instance(
                db,
                server_name=mcp_server,
                ecosystem_id=ecosystem_id,
            )
            client_manager = get_mcp_client_manager()
            result = await asyncio.wait_for(
                client_manager.call_tool(
                    server_id=int(server_instance.id),
                    tool_name=tool_name,
                    arguments=tool_params,
                    ecosystem_id=ecosystem_id,
                    agent_id=agent_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    user_initiated=False,
                ),
                timeout=float(timeout),
            )

            if isinstance(result, dict) and result.get("success") is False:
                raise NodeExecutionError(
                    self.node_id,
                    f"MCP tool call failed: {result.get('error', 'Unknown MCP error')}"
                )
            
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            payload = result.get("result", result) if isinstance(result, dict) else result
            if agent_id and ecosystem_id and server_instance is not None:
                log_audited_mcp_tool_call(
                    agent_id=int(agent_id),
                    ecosystem_id=int(ecosystem_id),
                    server_id=int(server_instance.id),
                    tool_name=tool_name,
                    arguments=tool_params,
                    result={"result": payload},
                    success=True,
                    duration_ms=duration_ms,
                    conversation_id=conversation_id,
                    audit_context=audit_context,
                )
            
            return {
                "state": {
                    output_key: payload,
                    "mcp_metadata": {
                        "server": mcp_server,
                        "server_instance_id": int(server_instance.id),
                        "tool": tool_name,
                        "execution_time_ms": duration_ms
                    }
                },
                "logs": [f"MCP tool '{tool_name}' executed ({duration_ms}ms)"]
            }
        except NodeExecutionError as e:
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            if agent_id and ecosystem_id and server_instance is not None:
                log_audited_mcp_tool_call(
                    agent_id=int(agent_id),
                    ecosystem_id=int(ecosystem_id),
                    server_id=int(server_instance.id),
                    tool_name=tool_name,
                    arguments=tool_params,
                    result=None,
                    success=False,
                    error_message=str(e),
                    duration_ms=duration_ms,
                    conversation_id=conversation_id,
                    audit_context=audit_context,
                )
            raise
        except Exception as e:
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            if agent_id and ecosystem_id and server_instance is not None:
                log_audited_mcp_tool_call(
                    agent_id=int(agent_id),
                    ecosystem_id=int(ecosystem_id),
                    server_id=int(server_instance.id),
                    tool_name=tool_name,
                    arguments=tool_params,
                    result=None,
                    success=False,
                    error_message=str(e),
                    duration_ms=duration_ms,
                    conversation_id=conversation_id,
                    audit_context=audit_context,
                )
            raise NodeExecutionError(
                self.node_id,
                f"MCP tool call failed: {str(e)}",
                original_error=e
            )
        finally:
            db.close()
