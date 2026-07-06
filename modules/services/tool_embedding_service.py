"""
Tool Embedding Service

Generates and manages vector embeddings for tool descriptions to enable semantic tool selection.

MULTI-TENANT: All operations are scoped to a specific ecosystem.
DYNAMIC CONFIG: Uses ecosystem-specific embedding models, no hardcoded values.

Key Features:
- Semantic similarity search for tool discovery
- Batch embedding with rate limiting
- Stale embedding refresh
- Composite text generation for better embeddings
"""

import asyncio
import logging
from typing import List, Dict, Optional, Any, Tuple
from datetime import datetime, timedelta, timezone
import numpy as np

from sqlalchemy.orm import Session
from sqlalchemy import text, and_, or_
from modules.database import SessionLocal
from modules.cascading_config import CascadingConfigManager
from modules.models import MCPDiscoveredTool, MCPServerInstance, Ecosystem, ToolProfile

logger = logging.getLogger(__name__)

# Default tier assignments for known tool patterns
DEFAULT_TIER1_PATTERNS = [
    "memory_",           # Memory tools (save, search, recall)
    "rag_search",        # RAG content search
    "search_web",        # Web search
    "get_current_",      # Current time/date/context
    "search_available",  # Tool discovery
]


class ToolEmbeddingService:
    """Generate and manage embeddings for tool descriptions.

    MULTI-TENANT: Each ecosystem has its own embedding model configuration.
    Tools are scoped to ecosystems to prevent cross-tenant data leakage.

    Usage:
        service = ToolEmbeddingService(ecosystem_id=1)
        results = await service.similarity_search("save information", limit=10)
    """

    def __init__(self, ecosystem_id: int, db: Optional[Session] = None):
        """Initialize with ecosystem context for proper tenant isolation.

        Args:
            ecosystem_id: The ecosystem this service operates within
            db: Optional database session (creates new one if not provided)
        """
        self.ecosystem_id = ecosystem_id
        self._db = db
        self._owns_db = db is None
        # Pass db to avoid connection leaks (use self.db property to auto-create if needed)
        self.config_manager = CascadingConfigManager(self.db)
        self.embedding_model_name = self._get_embedding_model_from_config()
        self._embedding_dimension = 1536  # Default for text-embedding-3-small
        logger.info(f"ToolEmbeddingService initialized for ecosystem {ecosystem_id} with model {self.embedding_model_name}")

    @staticmethod
    def _get_tool_embedding_vector(tool: MCPDiscoveredTool) -> Optional[List[float]]:
        """Read the best available embedding vector for a discovered tool."""
        dim = getattr(tool, "embedding_dim", None)
        if dim == 1024 and tool.embedding_1024 is not None:
            return list(tool.embedding_1024)
        if dim == 1536 and tool.embedding_1536 is not None:
            return list(tool.embedding_1536)
        if tool.embedding_1024 is not None:
            return list(tool.embedding_1024)
        if tool.embedding_1536 is not None:
            return list(tool.embedding_1536)
        legacy = getattr(tool, "description_embedding", None)
        return list(legacy) if legacy else None

    @staticmethod
    def _set_tool_embedding(tool: MCPDiscoveredTool, embedding: List[float]) -> None:
        """Persist an embedding into the per-dim pgvector columns."""
        from modules.memory.embedding_columns import column_for_dim

        dim = len(embedding)
        col = column_for_dim(dim)
        tool.embedding_dim = dim
        tool.embedding_1024 = None
        tool.embedding_1536 = None
        tool.description_embedding = None
        setattr(tool, col, embedding)

    @staticmethod
    def _tool_missing_embedding_filter():
        """SQLAlchemy filter: tool has no embedding in any provisioned column."""
        return and_(
            MCPDiscoveredTool.embedding_1024.is_(None),
            MCPDiscoveredTool.embedding_1536.is_(None),
            MCPDiscoveredTool.embedding_dim.is_(None),
        )

    @staticmethod
    def _tool_has_embedding_filter(query_dim: int):
        """SQLAlchemy filter: tool has an embedding matching the query dimension."""
        from modules.memory.embedding_columns import column_for_dim

        col = column_for_dim(query_dim)
        return getattr(MCPDiscoveredTool, col).isnot(None)

    @property
    def db(self) -> Session:
        """Get or create database session."""
        if self._db is None:
            self._db = SessionLocal()
            self._owns_db = True
        return self._db

    def close(self):
        """Close database session if we own it."""
        if self._owns_db and self._db is not None:
            self._db.close()
            self._db = None

    def _get_embedding_model_from_config(self) -> str:
        """Get embedding model dynamically from ecosystem settings.

        Follows the same pattern as ContentVectorService and RAGTaskService.
        NO hardcoded models - respects per-ecosystem configuration.

        Returns:
            Embedding model identifier in format "provider:model"
        """
        try:
            # Canonical: CascadingConfigManager resolves model_config.embedding (with system fallback).
            model_str = self.config_manager.get_vector_setting(self.ecosystem_id, "default_embedding_model", None)
            if model_str:
                logger.info("Using embedding model for ecosystem %s: %s", self.ecosystem_id, model_str)
                return model_str
            logger.warning("No embedding model configured for ecosystem %s (tool embeddings will be skipped)", self.ecosystem_id)
            return None
        except Exception as e:
            logger.error("Error getting embedding model for ecosystem %s: %s", self.ecosystem_id, e)
            return None

    def build_embedding_text(self, tool: Any) -> str:
        """Build composite text for embedding from tool metadata.

        Creates a rich text representation optimized for semantic search by combining:
        - Tool name (weighted by repetition)
        - Description
        - Parameter names and descriptions
        - Category/tags

        Args:
            tool: Tool or MCPDiscoveredTool instance

        Returns:
            Composite text optimized for embedding
        """
        parts = []

        # Get tool name (with higher weight via repetition)
        tool_name = getattr(tool, 'name', None) or getattr(tool, 'tool_name', '')
        if tool_name:
            # Clean up namespaced names for better embedding
            base_name = tool_name.split('__')[-1] if '__' in tool_name else tool_name
            parts.append(f"Tool: {base_name}")
            # Add readable version
            readable_name = base_name.replace('_', ' ')
            parts.append(f"Action: {readable_name}")

        # Add description (main semantic content)
        description = getattr(tool, 'description', '')
        if description:
            # Truncate very long descriptions
            if len(description) > 500:
                description = description[:500] + "..."
            parts.append(f"Purpose: {description}")

        # Add parameter information for better matching
        input_schema = getattr(tool, 'input_schema', None)
        if input_schema and isinstance(input_schema, dict):
            param_text = self._schema_to_semantic_text(input_schema)
            if param_text:
                parts.append(f"Accepts: {param_text}")

        # Add category/tags if available
        category = getattr(tool, 'category', None)
        if category:
            parts.append(f"Category: {category}")

        # Add trigger keywords from profile if available
        trigger_keywords = getattr(tool, 'trigger_keywords', None)
        if trigger_keywords and isinstance(trigger_keywords, list):
            parts.append(f"Keywords: {', '.join(trigger_keywords)}")

        return " | ".join(parts)

    def _schema_to_semantic_text(self, schema: dict) -> str:
        """Convert JSON schema to semantic text for better embedding quality.

        Extracts meaningful information from parameter schemas to improve
        semantic matching (e.g., "query" parameter suggests search functionality).

        Args:
            schema: JSON schema dict (typically OpenAPI-style parameter schema)

        Returns:
            Semantic parameter description
        """
        if not schema or not isinstance(schema, dict):
            return ""

        parts = []
        properties = schema.get('properties', {})

        for param_name, param_info in properties.items():
            if not isinstance(param_info, dict):
                continue

            param_desc = param_info.get('description', '')
            # Include param name (often semantically meaningful)
            readable_param = param_name.replace('_', ' ')

            if param_desc:
                parts.append(f"{readable_param}: {param_desc[:100]}")
            else:
                parts.append(readable_param)

        return "; ".join(parts[:5])  # Limit to 5 params for embedding efficiency

    async def embed_tool(self, tool_id: int, tool_description: str, ecosystem_id: int) -> List[float]:
        """Generate embedding for a single tool.

        Args:
            tool_id: The tool's database ID
            tool_description: Rich description to embed
            ecosystem_id: Tenant isolation - must match service ecosystem_id

        Returns:
            Embedding vector as list of floats

        Raises:
            ValueError: If ecosystem_id doesn't match service ecosystem_id
        """
        # Enforce tenant isolation
        if ecosystem_id != self.ecosystem_id:
            raise ValueError(
                f"Tenant isolation violation: tool ecosystem {ecosystem_id} "
                f"!= service ecosystem {self.ecosystem_id}"
            )

        if not self.embedding_model_name:
            raise ValueError(f"No embedding model configured for ecosystem {ecosystem_id}")

        try:
            # Use existing get_embedding utility which respects provider config.
            # `operation` tag attributes the cost row to tool-embedding
            # generation so it doesn't show up as unattributed in the
            # cost.attribution_quality integrity check.
            from modules.utils import get_embedding
            embedding = get_embedding(
                tool_description,
                ecosystem_id=ecosystem_id,
                operation="tool_embedding.generate",
            )

            logger.debug(f"Generated embedding for tool {tool_id} in ecosystem {ecosystem_id}")
            return embedding

        except Exception as e:
            logger.error(f"Failed to generate embedding for tool {tool_id}: {e}")
            raise

    async def embed_tools_batch(
        self,
        tools: List[Dict[str, Any]],
        batch_size: int = 20,
        skip_existing: bool = True
    ) -> Dict[int, List[float]]:
        """Batch process multiple tools for efficiency.

        Args:
            tools: List of dicts with 'id', 'description', 'ecosystem_id'
            batch_size: Number of tools to process per batch
            skip_existing: Skip tools that already have embeddings

        Returns:
            Dict mapping tool_id to embedding vector

        Raises:
            ValueError: If any tool's ecosystem_id doesn't match service ecosystem_id
        """
        # Enforce tenant isolation - all tools must be from same ecosystem
        for tool in tools:
            if tool.get('ecosystem_id') != self.ecosystem_id:
                raise ValueError(
                    f"Tenant isolation violation in batch: tool ecosystem {tool.get('ecosystem_id')} "
                    f"!= service ecosystem {self.ecosystem_id}"
                )

        logger.info(f"Batch embedding {len(tools)} tools for ecosystem {self.ecosystem_id}")

        results = {}
        failed_count = 0

        # Process in batches
        for i in range(0, len(tools), batch_size):
            batch = tools[i:i + batch_size]

            for tool in batch:
                try:
                    # Build composite text if only basic description provided
                    description = tool.get('description', '')
                    if not description and tool.get('tool_obj'):
                        description = self.build_embedding_text(tool['tool_obj'])

                    embedding = await self.embed_tool(
                        tool['id'],
                        description,
                        tool['ecosystem_id']
                    )
                    results[tool['id']] = embedding
                except Exception as e:
                    logger.error(f"Failed to embed tool {tool.get('id')} in batch: {e}")
                    failed_count += 1

        logger.info(
            f"Batch embedding complete: {len(results)} success, {failed_count} failed "
            f"for ecosystem {self.ecosystem_id}"
        )
        return results

    async def similarity_search(
        self,
        query: str,
        limit: int = 20,
        threshold: float = 0.35,
        category: Optional[str] = None,
        exclude_tools: Optional[List[str]] = None,
        include_disabled: bool = False
    ) -> List[Tuple[MCPDiscoveredTool, float]]:
        """Search for tools semantically similar to the query.

        Uses cosine similarity between query embedding and stored tool embeddings.

        Args:
            query: Natural language description of desired functionality
            limit: Maximum number of results to return
            threshold: Minimum similarity score (0-1)
            category: Optional category filter
            exclude_tools: Tool names to exclude from results
            include_disabled: Include disabled tools in results

        Returns:
            List of (tool, similarity_score) tuples sorted by relevance
        """
        if not self.embedding_model_name:
            logger.warning("No embedding model configured - returning empty results")
            return []

        try:
            # Generate query embedding. `operation` tag attributes the
            # cost row to tool-discovery query so it doesn't fail the
            # attribution-quality integrity check.
            #
            # `get_embedding` is a blocking, synchronous network call (litellm
            # embedding). This method is `async` and is awaited directly on the
            # event loop during a chat turn (per-message tool refinement when an
            # agent has more tools than the budget), so calling it inline froze
            # the uvicorn worker for the full embedding latency (3-7s observed
            # on prod) and serialized concurrent chat turns. Offload to a worker
            # thread so the loop stays free; `to_thread` copies contextvars, so
            # the cost-attribution call_context is preserved.
            from modules.utils import get_embedding
            query_embedding = await asyncio.to_thread(
                get_embedding,
                query,
                ecosystem_id=self.ecosystem_id,
                operation="tool_embedding.query",
            )

            if not query_embedding:
                logger.warning("Failed to generate query embedding")
                return []

            # Build the similarity search query
            # Using numpy for cosine similarity since pgvector may not be available
            results = self._cosine_similarity_search(
                query_embedding=query_embedding,
                limit=limit,
                threshold=threshold,
                category=category,
                exclude_tools=exclude_tools or [],
                include_disabled=include_disabled
            )

            return results

        except Exception as e:
            logger.error(f"Similarity search failed: {e}", exc_info=True)
            return []

    def _cosine_similarity_search(
        self,
        query_embedding: List[float],
        limit: int,
        threshold: float,
        category: Optional[str],
        exclude_tools: List[str],
        include_disabled: bool
    ) -> List[Tuple[MCPDiscoveredTool, float]]:
        """Perform cosine similarity search using numpy.

        This is a fallback implementation that doesn't require pgvector.
        For production with many tools, consider using pgvector's native operators.
        """
        # Build base query for tools with embeddings. Platform-wide servers
        # (ecosystem_id IS NULL) are visible to every ecosystem in the
        # tool-access model (see MCPToolDiscoveryService.get_tools_for_agent
        # DEFAULT-ALLOW rules) — a plain equality filter silently dropped
        # them all from semantic search.
        query = self.db.query(MCPDiscoveredTool).join(
            MCPServerInstance
        ).filter(
            or_(
                MCPServerInstance.ecosystem_id == self.ecosystem_id,
                MCPServerInstance.ecosystem_id.is_(None),
            ),
            self._tool_has_embedding_filter(len(query_embedding)),
        )

        if not include_disabled:
            query = query.filter(MCPDiscoveredTool.enabled == True)

        if exclude_tools:
            query = query.filter(~MCPDiscoveredTool.tool_name.in_(exclude_tools))

        tools = query.all()

        if not tools:
            logger.debug("No tools with embeddings found for similarity search")
            return []

        # Calculate cosine similarities
        query_vec = np.array(query_embedding)
        query_norm = np.linalg.norm(query_vec)

        if query_norm == 0:
            return []

        results = []
        for tool in tools:
            tool_embedding = self._get_tool_embedding_vector(tool)
            if not tool_embedding:
                continue

            tool_vec = np.array(tool_embedding)
            tool_norm = np.linalg.norm(tool_vec)

            if tool_norm == 0:
                continue

            # Cosine similarity
            similarity = np.dot(query_vec, tool_vec) / (query_norm * tool_norm)

            if similarity >= threshold:
                results.append((tool, float(similarity)))

        # Sort by similarity descending
        results.sort(key=lambda x: x[1], reverse=True)

        # Apply category filter if specified
        if category:
            # Try to match via ToolProfile
            tool_names_in_category = set()
            profiles = self.db.query(ToolProfile).filter(
                ToolProfile.category == category,
                or_(
                    ToolProfile.ecosystem_id == self.ecosystem_id,
                    ToolProfile.ecosystem_id.is_(None)
                )
            ).all()
            tool_names_in_category = {p.tool_name for p in profiles}

            if tool_names_in_category:
                results = [(t, s) for t, s in results if t.tool_name in tool_names_in_category]

        return results[:limit]

    async def update_stale_embeddings(self, age_hours: int = 24) -> Dict[str, int]:
        """Update embeddings older than specified age.

        TENANT-SCOPED: Only processes tools within this service's ecosystem,
        plus platform-wide servers (ecosystem_id IS NULL), which every
        ecosystem can access.

        Args:
            age_hours: Update embeddings older than this many hours

        Returns:
            Dict with counts: {'mcp_tools': M, 'skipped': N}
        """
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(hours=age_hours)

            logger.info(f"Updating stale tool embeddings for ecosystem {self.ecosystem_id} (older than {age_hours}h)")

            # Get stale MCP tools. Platform-wide servers (ecosystem_id IS
            # NULL) are included — their tools are visible to every
            # ecosystem, and excluding them here meant they could never be
            # embedded at all.
            stale_tools = self.db.query(MCPDiscoveredTool).join(
                MCPServerInstance
            ).filter(
                or_(
                    MCPServerInstance.ecosystem_id == self.ecosystem_id,
                    MCPServerInstance.ecosystem_id.is_(None),
                ),
                or_(
                    MCPDiscoveredTool.embedded_at.is_(None),
                    MCPDiscoveredTool.embedded_at < cutoff
                )
            ).all()

            mcp_count = 0
            skipped = 0

            for tool in stale_tools:
                try:
                    description = self.build_embedding_text(tool)
                    embedding = await self.embed_tool(tool.id, description, self.ecosystem_id)

                    self._set_tool_embedding(tool, embedding)
                    tool.embedding_model = self.embedding_model_name
                    tool.embedded_at = datetime.now(timezone.utc)
                    mcp_count += 1
                except Exception as e:
                    logger.error(f"Failed to update embedding for tool {tool.id}: {e}")
                    skipped += 1

            self.db.commit()
            logger.info(
                f"Updated {mcp_count} tool embeddings for ecosystem {self.ecosystem_id} "
                f"({skipped} skipped due to errors)"
            )

            return {'mcp_tools': mcp_count, 'skipped': skipped}

        except Exception as e:
            self.db.rollback()
            logger.error(f"Error updating stale embeddings for ecosystem {self.ecosystem_id}: {e}")
            raise

    async def embed_all_tools(self) -> Dict[str, int]:
        """Embed all tools in the ecosystem that don't have embeddings.

        Returns:
            Dict with counts: {'embedded': N, 'skipped': M, 'total': T}
        """
        # Get all MCP tools without embeddings (platform-wide NULL-ecosystem
        # servers included — see similarity-search scoping note).
        tools = self.db.query(MCPDiscoveredTool).join(
            MCPServerInstance
        ).filter(
            or_(
                MCPServerInstance.ecosystem_id == self.ecosystem_id,
                MCPServerInstance.ecosystem_id.is_(None),
            ),
            self._tool_missing_embedding_filter(),
        ).all()

        total = len(tools)
        logger.info(f"Found {total} tools without embeddings in ecosystem {self.ecosystem_id}")

        if total == 0:
            return {'embedded': 0, 'skipped': 0, 'total': 0}

        embedded = 0
        skipped = 0

        for tool in tools:
            try:
                description = self.build_embedding_text(tool)
                embedding = await self.embed_tool(tool.id, description, self.ecosystem_id)

                self._set_tool_embedding(tool, embedding)
                tool.embedding_model = self.embedding_model_name
                tool.embedded_at = datetime.now(timezone.utc)
                embedded += 1

                # Commit every 50 tools to avoid large transactions
                if embedded % 50 == 0:
                    self.db.commit()
                    logger.info(f"Embedded {embedded}/{total} tools...")

            except Exception as e:
                logger.error(f"Failed to embed tool {tool.tool_name}: {e}")
                skipped += 1

        self.db.commit()
        logger.info(f"Embedding complete: {embedded} embedded, {skipped} skipped, {total} total")

        return {'embedded': embedded, 'skipped': skipped, 'total': total}

    def generate_tool_description(self, tool: Any) -> str:
        """Create rich description for embedding (alias for build_embedding_text).

        Args:
            tool: Tool or MCPDiscoveredTool instance

        Returns:
            Rich text description
        """
        return self.build_embedding_text(tool)

    def _schema_to_text(self, schema: dict) -> str:
        """Convert JSON schema to readable text for better embeddings.

        Args:
            schema: JSON schema dict (typically OpenAPI-style parameter schema)

        Returns:
            Human-readable parameter description
        """
        if not schema or not isinstance(schema, dict):
            return ""

        parts = []
        properties = schema.get('properties', {})
        required = schema.get('required', [])

        for param_name, param_info in properties.items():
            param_type = param_info.get('type', 'any')
            param_desc = param_info.get('description', '')
            required_marker = ' (required)' if param_name in required else ' (optional)'

            param_text = f"{param_name} ({param_type}){required_marker}"
            if param_desc:
                param_text += f": {param_desc}"

            parts.append(param_text)

        return "; ".join(parts)

    async def embed_new_tool(self, tool_id: int, db: Optional[Session] = None) -> bool:
        """Embed a newly created tool immediately.

        Args:
            tool_id: ID of the tool to embed
            db: Optional database session (uses service db if not provided)

        Returns:
            True if successful, False otherwise
        """
        session = db or self.db

        try:
            # Get the tool (platform-wide NULL-ecosystem servers included —
            # see similarity-search scoping note).
            tool = session.query(MCPDiscoveredTool).join(
                MCPServerInstance
            ).filter(
                MCPDiscoveredTool.id == tool_id,
                or_(
                    MCPServerInstance.ecosystem_id == self.ecosystem_id,
                    MCPServerInstance.ecosystem_id.is_(None),
                )
            ).first()

            if not tool:
                logger.warning(f"Tool {tool_id} not found in ecosystem {self.ecosystem_id}")
                return False

            # Generate and save embedding
            description = self.build_embedding_text(tool)
            embedding = await self.embed_tool(tool.id, description, self.ecosystem_id)

            self._set_tool_embedding(tool, embedding)
            tool.embedding_model = self.embedding_model_name
            tool.embedded_at = datetime.now(timezone.utc)

            session.commit()
            logger.info(f"Successfully embedded new tool {tool_id} ({tool.tool_name}) in ecosystem {self.ecosystem_id}")
            return True

        except Exception as e:
            session.rollback()
            logger.error(f"Failed to embed new tool {tool_id}: {e}")
            return False


def get_tool_embedding_service(ecosystem_id: int, db: Optional[Session] = None) -> ToolEmbeddingService:
    """Factory function to get a ToolEmbeddingService instance.

    Args:
        ecosystem_id: The ecosystem to scope the service to
        db: Optional database session

    Returns:
        ToolEmbeddingService instance
    """
    return ToolEmbeddingService(ecosystem_id, db=db)
