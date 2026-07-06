"""
Tiered RAG Search Tools Mixin

Provides MCP tools for cross-tier content search with privacy and access control.
Extracted from AdminServer for maintainability.

Tools:
- rag_search_tiered: Search across authorized tiers (platform, ecosystem, agent, etc.)
- rag_search_private: Search private content owned by or shared with agent
- share_content: Share private content with other agents
- get_search_preferences: Get agent's search preferences
- update_search_preferences: Update agent's search preferences
- classify_query: Classify a query to get optimal search configuration
- learn_preferences_from_citations: Learn preferences from citation history
- get_high_quality_content: Get frequently cited high-quality content
- record_citation: Record that a chunk was used in a response
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone, timedelta

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class RagTieredToolsMixin:
    """
    Mixin providing tiered RAG search tools with privacy support.

    Tools:
        Search:
        - rag_search_tiered: Multi-tier search with aggregation
        - rag_search_private: Private content search

        Sharing:
        - share_content: Share private content

        Preferences:
        - get_search_preferences: Get agent preferences
        - update_search_preferences: Update agent preferences
    """

    # ========================================================================
    # TIERED RAG SEARCH
    # ========================================================================

    @mcp_tool(
        name="rag_search_tiered",
        description="Search across multiple content tiers (platform, public, ecosystem, team, agent, conversation, private) with intelligent result aggregation. Returns results from all authorized tiers based on agent's permissions.",
        ui_resource="ui://vector/tiered-search-results",
    )
    async def rag_search_tiered(
        self,
        query: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        # Tier selection
        include_platform: bool = True,
        include_public: bool = False,
        include_ecosystem: bool = True,
        include_team: bool = True,
        include_agent: bool = True,
        include_conversation: bool = True,
        include_private: bool = True,
        # Search parameters
        top_k: int = 10,
        top_k_per_tier: int = 5,
        min_similarity: float = 0.3,
        # Merge options
        merge_strategy: str = "rrf",  # rrf, weighted, interleave
        enforce_diversity: bool = True,
        max_per_tier: int = 5,
        # Enhancements
        apply_freshness: bool = True,
        apply_personalization: bool = False,
    ) -> Dict[str, Any]:
        """
        Search across multiple content tiers with intelligent aggregation.

        Tiers searched (in order of specificity):
        1. Conversation - current conversation context (highest priority)
        2. Agent - agent's own knowledge and working memory
        3. Team - team/department documentation
        4. Ecosystem - ecosystem-wide content
        5. Platform - platform documentation (visible to all agents)
        6. Public - publicly accessible content
        7. Private - creator-only content (filtered by ownership)

        Args:
            query: Search query text
            ecosystem_id: Current ecosystem (required)
            agent_id: Current agent (required for authorization)
            conversation_id: Current conversation (optional)
            include_platform: Include platform documentation tier
            include_public: Include public content tier
            include_ecosystem: Include ecosystem content tier
            include_team: Include team content tier
            include_agent: Include agent-specific content tier
            include_conversation: Include conversation context tier
            include_private: Include private content tier
            top_k: Total results to return after merge
            top_k_per_tier: Results per tier before merge
            min_similarity: Minimum similarity threshold
            merge_strategy: How to merge results (rrf, weighted, interleave)
            enforce_diversity: Ensure no single tier dominates
            max_per_tier: Max results from any single tier
            apply_freshness: Apply freshness scoring to results
            apply_personalization: Apply agent-specific personalization

        Returns:
            Dict with tiered search results and metadata
        """
        if not query:
            return {"status": "error", "error": "query is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required for tier authorization"}

        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from modules.services.tiered_search_aggregator import (
                TieredSearchAggregator,
                SearchContext,
                TieredSearchConfig,
                MergeStrategy,
            )
            from modules.services.tiered_collection_manager import SearchTier

            # Build tier list
            include_tiers = []
            if include_conversation and conversation_id:
                include_tiers.append(SearchTier.CONVERSATION)
            if include_agent:
                include_tiers.append(SearchTier.AGENT)
            if include_team:
                include_tiers.append(SearchTier.TEAM)
            if include_ecosystem:
                include_tiers.append(SearchTier.ECOSYSTEM)
            if include_platform:
                include_tiers.append(SearchTier.PLATFORM)
            if include_public:
                include_tiers.append(SearchTier.PUBLIC)
            if include_private:
                include_tiers.append(SearchTier.PRIVATE)

            if not include_tiers:
                return {
                    "status": "error",
                    "error": "No tiers selected for search",
                }

            # Parse merge strategy
            try:
                strategy = MergeStrategy(merge_strategy.lower())
            except ValueError:
                strategy = MergeStrategy.RRF

            # Create search context and config
            context = SearchContext(
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                conversation_id=conversation_id,
            )

            config = TieredSearchConfig(
                include_tiers=include_tiers,
                top_k_per_tier=top_k_per_tier,
                total_top_k=top_k,
                merge_strategy=strategy,
                enforce_tier_diversity=enforce_diversity,
                max_per_tier=max_per_tier,
                min_similarity=min_similarity,
                apply_freshness=apply_freshness,
                apply_personalization=apply_personalization,
            )

            # Execute tiered search
            aggregator = TieredSearchAggregator(db, ecosystem_id)
            results = await aggregator.search(query, context, config)

            # Format results
            formatted_results = []
            for r in results.results:
                formatted_results.append({
                    "chunk_id": r.chunk_id,
                    "document_id": r.document_id,
                    "content": r.content[:800] if len(r.content) > 800 else r.content,
                    "similarity_score": r.similarity,
                    "final_score": r.final_score,
                    "source_tier": r.source_tier.value if r.source_tier else "unknown",
                    "tier_priority": r.tier_priority,
                    "collection_name": r.collection_name,
                    "document_title": r.document_title,
                    "document_category": r.document_category,
                    "freshness_score": r.freshness_score,
                    "personalization_boost": r.personalization_boost,
                    "ecosystem_id": r.ecosystem_id,
                })

            # Surface a dependency outage instead of letting empty/partial
            # results read as "the corpus has nothing" (the AggregatedSearchResults
            # degraded signal from the Phase 4 plumbing).
            search_degraded = bool(getattr(results, "degraded", False))
            response = {
                "status": "degraded" if search_degraded else "success",
                "query": query,
                "total_results": len(formatted_results),
                "search_time_ms": results.search_duration_ms,
                "results": formatted_results,
                "tiers_searched": [t.value for t in results.tiers_searched],
                "tier_result_counts": {
                    t.value: c for t, c in results.tier_result_counts.items()
                },
                "total_before_merge": results.total_results_before_merge,
                "merge_strategy": results.merge_strategy.value,
                "config": {
                    "top_k": top_k,
                    "top_k_per_tier": top_k_per_tier,
                    "min_similarity": min_similarity,
                    "enforce_diversity": enforce_diversity,
                    "max_per_tier": max_per_tier,
                },
            }
            if search_degraded:
                response["degraded"] = True
                response["degradation_reason"] = getattr(results, "degradation_reason", None)
                response["message"] = (
                    "Tiered search degraded: a dependency (e.g. the embedding "
                    "provider) failed, so empty/partial results reflect an outage, "
                    "not an empty corpus. Reason: "
                    f"{getattr(results, 'degradation_reason', None) or 'unknown'}"
                )
            return response

        except Exception as e:
            logger.error(f"rag_search_tiered failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
                "message": f"Tiered RAG search failed: {str(e)}",
            }
        finally:
            db.close()

    @mcp_tool(
        name="rag_search_private",
        description="Search private content owned by or shared with the calling agent. Includes both owned private documents and content explicitly shared with the agent.",
    )
    async def rag_search_private(
        self,
        query: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        top_k: int = 10,
        min_similarity: float = 0.3,
        include_shared: bool = True,
    ) -> Dict[str, Any]:
        """
        Search private content owned by or shared with the agent.

        Args:
            query: Search query text
            ecosystem_id: Current ecosystem (required)
            agent_id: Current agent (required - determines ownership)
            top_k: Number of results to return
            min_similarity: Minimum similarity threshold
            include_shared: Include content shared with agent (default: True)

        Returns:
            Dict with private search results
        """
        if not query:
            return {"status": "error", "error": "query is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from modules.services.tiered_search_aggregator import (
                TieredSearchAggregator,
                SearchContext,
                TieredSearchConfig,
            )
            from modules.services.tiered_collection_manager import SearchTier
            from modules.models.vector_db import ContentSharing

            # Search only private tier
            context = SearchContext(
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )

            config = TieredSearchConfig(
                include_tiers=[SearchTier.PRIVATE],
                top_k_per_tier=top_k,
                total_top_k=top_k,
                min_similarity=min_similarity,
            )

            aggregator = TieredSearchAggregator(db, ecosystem_id)
            results = await aggregator.search(query, context, config)

            # Get shared content IDs
            shared_content_ids = []
            if include_shared:
                sharings = db.query(ContentSharing).filter(
                    ContentSharing.shared_with_agent_id == agent_id,
                ).all()
                shared_content_ids = [s.content_id for s in sharings]

            # Format results
            formatted_results = []
            for r in results.results:
                formatted_results.append({
                    "chunk_id": r.chunk_id,
                    "document_id": r.document_id,
                    "content": r.content[:800] if len(r.content) > 800 else r.content,
                    "similarity_score": r.similarity,
                    "collection_name": r.collection_name,
                    "document_title": r.document_title,
                    "is_shared": r.document_id in shared_content_ids,
                })

            search_degraded = bool(getattr(results, "degraded", False))
            response = {
                "status": "degraded" if search_degraded else "success",
                "query": query,
                "total_results": len(formatted_results),
                "results": formatted_results,
                "shared_content_count": len(shared_content_ids),
            }
            if search_degraded:
                response["degraded"] = True
                response["degradation_reason"] = getattr(results, "degradation_reason", None)
                response["message"] = (
                    "Tiered search degraded: a dependency failed, so empty/partial "
                    "results reflect an outage, not an empty corpus."
                )
            return response

        except Exception as e:
            logger.error(f"rag_search_private failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
            }
        finally:
            db.close()

    # ========================================================================
    # CONTENT SHARING
    # ========================================================================

    @mcp_tool(
        name="share_content",
        description="Share private content with another agent, user, or team. Creates a sharing record that grants access to the specified content.",
    )
    async def share_content(
        self,
        content_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        # Share target (one of these)
        share_with_agent_id: Optional[int] = None,
        share_with_user_id: Optional[int] = None,
        share_with_team_id: Optional[int] = None,
        share_with_ecosystem_id: Optional[int] = None,
        # Permission
        permission_level: str = "read",  # read, comment, edit
        expires_days: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Share private content with another agent, user, team, or ecosystem.

        Args:
            content_id: ID of the content to share
            ecosystem_id: Current ecosystem (required)
            agent_id: Sharing agent (required - must own the content)
            share_with_agent_id: Target agent ID
            share_with_user_id: Target user ID
            share_with_team_id: Target team ID
            share_with_ecosystem_id: Target ecosystem ID
            permission_level: Access level (read, comment, edit)
            expires_days: Number of days until sharing expires (None = never)

        Returns:
            Dict with sharing result
        """
        if not content_id:
            return {"status": "error", "error": "content_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        # Validate share target
        targets = [share_with_agent_id, share_with_user_id, share_with_team_id, share_with_ecosystem_id]
        if not any(targets):
            return {"status": "error", "error": "Must specify a share target (agent, user, team, or ecosystem)"}

        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from modules.models import Content
            from modules.models.vector_db import ContentSharing

            # Verify content exists and agent owns it
            content = db.query(Content).filter(
                Content.id == content_id,
                Content.ecosystem_id == ecosystem_id,
            ).first()

            if not content:
                return {"status": "error", "error": f"Content {content_id} not found"}

            # Check ownership (must be private and owned by agent)
            if not content.is_private:
                return {"status": "error", "error": "Only private content can be shared"}

            if content.private_owner_agent_id != agent_id:
                return {"status": "error", "error": "Only the content owner can share it"}

            # Calculate expiration
            expires_at = None
            if expires_days:
                expires_at = datetime.now(timezone.utc) + timedelta(days=expires_days)

            # Create sharing record
            sharing = ContentSharing(
                content_id=content_id,
                shared_with_agent_id=share_with_agent_id,
                shared_with_user_id=share_with_user_id,
                shared_with_team_id=share_with_team_id,
                shared_with_ecosystem_id=share_with_ecosystem_id,
                permission_level=permission_level,
                shared_by_agent_id=agent_id,
                shared_at=datetime.now(timezone.utc),
                expires_at=expires_at,
            )

            db.add(sharing)
            db.commit()

            return {
                "status": "success",
                "sharing_id": sharing.id,
                "content_id": content_id,
                "permission_level": permission_level,
                "expires_at": expires_at.isoformat() if expires_at else None,
            }

        except Exception as e:
            logger.error(f"share_content failed: {e}", exc_info=True)
            db.rollback()
            return {
                "status": "error",
                "error": str(e),
            }
        finally:
            db.close()

    # ========================================================================
    # SEARCH PREFERENCES
    # ========================================================================

    @mcp_tool(
        name="get_search_preferences",
        description="Get the calling agent's search preferences including default tiers, personalization settings, and category weights.",
    )
    async def get_search_preferences(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get agent's search preferences.

        Args:
            ecosystem_id: Current ecosystem (required)
            agent_id: Agent to get preferences for (required)

        Returns:
            Dict with search preferences
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from modules.models.vector_db import AgentSearchPreferences

            prefs = db.query(AgentSearchPreferences).filter(
                AgentSearchPreferences.agent_id == agent_id,
            ).first()

            if not prefs:
                # Return defaults
                return {
                    "status": "success",
                    "has_preferences": False,
                    "preferences": {
                        "default_tiers": ["platform", "ecosystem", "agent"],
                        "default_top_k": 10,
                        "include_public": False,
                        "personalization_enabled": False,
                        "freshness_weight": 0.2,
                        "category_weights": {},
                        "author_weights": {},
                    },
                }

            return {
                "status": "success",
                "has_preferences": True,
                "preferences": {
                    "default_tiers": prefs.default_tiers or ["platform", "ecosystem", "agent"],
                    "default_top_k": prefs.default_top_k or 10,
                    "include_public": prefs.include_public or False,
                    "personalization_enabled": prefs.personalization_enabled or False,
                    "freshness_weight": prefs.freshness_weight or 0.2,
                    "category_weights": prefs.category_weights or {},
                    "author_weights": prefs.author_weights or {},
                },
                "created_at": prefs.created_at.isoformat() if prefs.created_at else None,
                "updated_at": prefs.updated_at.isoformat() if prefs.updated_at else None,
            }

        except Exception as e:
            logger.error(f"get_search_preferences failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
            }
        finally:
            db.close()

    @mcp_tool(
        name="update_search_preferences",
        description="Update the calling agent's search preferences.",
    )
    async def update_search_preferences(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        default_tiers: Optional[List[str]] = None,
        default_top_k: Optional[int] = None,
        include_public: Optional[bool] = None,
        personalization_enabled: Optional[bool] = None,
        freshness_weight: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Update agent's search preferences.

        Args:
            ecosystem_id: Current ecosystem (required)
            agent_id: Agent to update preferences for (required)
            default_tiers: Default tiers to search
            default_top_k: Default number of results
            include_public: Include public content by default
            personalization_enabled: Enable personalization
            freshness_weight: Weight for freshness scoring (0-1)

        Returns:
            Dict with update result
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from modules.services.tiered_search_aggregator import TieredSearchAggregator

            aggregator = TieredSearchAggregator(db, ecosystem_id)

            preferences = {}
            if default_tiers is not None:
                preferences["default_tiers"] = default_tiers
            if default_top_k is not None:
                preferences["default_top_k"] = default_top_k
            if include_public is not None:
                preferences["include_public"] = include_public
            if personalization_enabled is not None:
                preferences["personalization_enabled"] = personalization_enabled
            if freshness_weight is not None:
                preferences["freshness_weight"] = freshness_weight

            success = aggregator.update_search_preferences(agent_id, preferences)

            if success:
                return {
                    "status": "success",
                    "message": "Search preferences updated",
                    "updated_fields": list(preferences.keys()),
                }
            else:
                return {
                    "status": "error",
                    "error": "Failed to update preferences",
                }

        except Exception as e:
            logger.error(f"update_search_preferences failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
            }
        finally:
            db.close()

    # ========================================================================
    # QUERY CLASSIFICATION & ENHANCEMENT
    # ========================================================================

    @mcp_tool(
        name="classify_query",
        description="Classify a search query to get optimal tier selection and search configuration. Returns recommended tiers, freshness settings, and result count based on query intent.",
    )
    async def classify_query(
        self,
        query: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Classify a query to determine optimal search configuration.

        Intent types:
        - platform_docs: Looking for platform documentation
        - personal: Looking for own content
        - recent: Looking for recent information
        - collaborative: Looking for team/ecosystem content
        - exploratory: Open-ended exploration
        - specific: Looking for specific item

        Args:
            query: The search query to classify
            ecosystem_id: Current ecosystem

        Returns:
            Dict with classification result and recommendations
        """
        if not query:
            return {"status": "error", "error": "query is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from modules.services.rag_enhancements import QueryRouter

            router = QueryRouter(db, ecosystem_id)
            classification = router.classify_query(query)

            return {
                "status": "success",
                "query": query,
                "classification": {
                    "intent": classification.intent.value,
                    "primary_tier": classification.primary_tier.value,
                    "secondary_tiers": [t.value for t in classification.secondary_tiers],
                    "confidence": classification.confidence,
                    "suggested_top_k": classification.suggested_top_k,
                    "apply_freshness": classification.apply_freshness,
                    "freshness_weight": classification.freshness_weight,
                },
            }

        except Exception as e:
            logger.error(f"classify_query failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
            }
        finally:
            db.close()

    @mcp_tool(
        name="learn_preferences_from_citations",
        description="Learn and update search preferences based on the agent's citation history. Analyzes which content categories and authors the agent frequently cites.",
    )
    async def learn_preferences_from_citations(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        blend_existing: bool = True,
        blend_weight: float = 0.7,
    ) -> Dict[str, Any]:
        """
        Learn preferences from citation history and update agent preferences.

        Args:
            ecosystem_id: Current ecosystem (required)
            agent_id: Agent to learn for (required)
            blend_existing: Blend new preferences with existing
            blend_weight: Weight for existing preferences (0-1)

        Returns:
            Dict with learning results
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from modules.services.rag_enhancements import AgentPreferenceLearner

            learner = AgentPreferenceLearner(db, ecosystem_id)

            # First, get what would be learned (without saving)
            learned = learner.learn_from_citations(agent_id)

            if not learned.get("citations_analyzed", 0):
                return {
                    "status": "success",
                    "updated": False,
                    "reason": "No citations found to learn from",
                    "recommendations": "Start using RAG search and citing content to build preferences",
                }

            # Now update preferences
            result = learner.update_agent_preferences(
                agent_id=agent_id,
                blend_existing=blend_existing,
                blend_weight=blend_weight,
            )

            if result.get("success"):
                return {
                    "status": "success",
                    "updated": True,
                    "citations_analyzed": result.get("citations_analyzed", 0),
                    "categories_learned": result.get("categories_learned", 0),
                    "authors_learned": result.get("authors_learned", 0),
                    "learned_preferences": {
                        "top_categories": list(learned.get("categories", {}).keys())[:5],
                        "top_author_ids": list(learned.get("authors", {}).keys())[:5],
                        "avg_chunk_length": learned.get("avg_chunk_length", 500),
                    },
                }
            else:
                return {
                    "status": "error",
                    "error": result.get("error", "Unknown error"),
                }

        except Exception as e:
            logger.error(f"learn_preferences_from_citations failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_high_quality_content",
        description="Get frequently cited high-quality content in the ecosystem. Returns documents ranked by citation count and quality score.",
    )
    async def get_high_quality_content(
        self,
        ecosystem_id: Optional[int] = None,
        limit: int = 20,
        days: int = 30,
    ) -> Dict[str, Any]:
        """
        Get high-quality content based on citation frequency.

        Args:
            ecosystem_id: Current ecosystem (required)
            limit: Maximum documents to return
            days: Look back period in days

        Returns:
            Dict with high-quality content list
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from modules.services.rag_enhancements import CitationQualityBooster

            booster = CitationQualityBooster(db, ecosystem_id)
            documents = booster.get_recent_high_quality_documents(
                limit=limit,
                days=days,
            )

            return {
                "status": "success",
                "documents": documents,
                "total_count": len(documents),
                "lookback_days": days,
            }

        except Exception as e:
            logger.error(f"get_high_quality_content failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
            }
        finally:
            db.close()

    @mcp_tool(
        name="record_citation",
        description="Record that a chunk was cited/used in an agent's response. This helps build quality scores and personalization data.",
    )
    async def record_citation(
        self,
        chunk_id: str,
        document_id: int,
        conversation_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        usage_type: str = "referenced",  # quoted, paraphrased, referenced
    ) -> Dict[str, Any]:
        """
        Record a citation for quality tracking and personalization.

        Args:
            chunk_id: ID of the chunk cited
            document_id: ID of the source document
            conversation_id: ID of the conversation
            ecosystem_id: Current ecosystem (required)
            agent_id: Agent making the citation (required)
            usage_type: How the content was used (quoted, paraphrased, referenced)

        Returns:
            Dict with citation result
        """
        if not chunk_id:
            return {"status": "error", "error": "chunk_id is required"}
        if not document_id:
            return {"status": "error", "error": "document_id is required"}
        if not conversation_id:
            return {"status": "error", "error": "conversation_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from modules.services.private_content_service import PrivateContentService

            service = PrivateContentService(db, ecosystem_id)
            result = service.record_citation(
                chunk_id=chunk_id,
                document_id=document_id,
                conversation_id=conversation_id,
                agent_id=agent_id,
                usage_type=usage_type,
            )

            if result.get("success"):
                return {
                    "status": "success",
                    "citation_id": result.get("citation_id"),
                    "message": "Citation recorded",
                }
            else:
                return {
                    "status": "error",
                    "error": result.get("error"),
                }

        except Exception as e:
            logger.error(f"record_citation failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
            }
        finally:
            db.close()
