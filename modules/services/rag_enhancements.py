"""
RAG Enhancements Module
Advanced RAG capabilities for improved search quality.

Features:
1. Query Router - Automatic tier selection based on query intent
2. Contextual Embeddings - Embed chunks with document context
3. Parent Document Retrieval - Hierarchical document context
4. Citation-Based Quality Boost - Use citation frequency in ranking
5. Automatic Preference Learning - Learn from agent citation patterns
"""

import logging
import math
import re
from typing import Dict, Any, Optional, List, Tuple
from datetime import datetime, timezone, timedelta
from collections import Counter
from dataclasses import dataclass
from enum import Enum
from sqlalchemy.orm import Session
from sqlalchemy import func

from modules.models import (
    EcosystemDocument,
    EcosystemDocumentChunk,
    Content,
    Agent,
)
from modules.models.vector_db import (
    ChunkCitation,
    AgentSearchPreferences,
)
from modules.services.tiered_collection_manager import SearchTier

logger = logging.getLogger(__name__)


class QueryIntent(str, Enum):
    """Classified intent of a search query."""
    PLATFORM_DOCS = "platform_docs"  # Looking for platform documentation
    PERSONAL = "personal"  # Looking for own content
    RECENT = "recent"  # Looking for recent information
    COLLABORATIVE = "collaborative"  # Looking for team/ecosystem content
    EXPLORATORY = "exploratory"  # Open-ended exploration
    SPECIFIC = "specific"  # Looking for specific item


@dataclass
class QueryClassification:
    """Result of query classification."""
    intent: QueryIntent
    primary_tier: SearchTier
    secondary_tiers: List[SearchTier]
    confidence: float
    suggested_top_k: int = 10
    apply_freshness: bool = True
    freshness_weight: float = 0.2


@dataclass
class EnrichedChunk:
    """A retrieved chunk enriched with parent context."""
    chunk_id: str
    content: str
    similarity: float
    parent_section: Optional[str] = None
    document_summary: Optional[str] = None
    document_title: Optional[str] = None
    document_category: Optional[str] = None
    citation_count: int = 0
    quality_boost: float = 1.0


class QueryRouter:
    """
    Routes queries to optimal tiers based on intent classification.

    Uses keyword patterns and query structure to determine:
    - Which tiers to search
    - Whether to apply freshness boost
    - Optimal result count
    """

    # Keywords indicating platform documentation queries
    PLATFORM_KEYWORDS = [
        "how do i", "how to", "what is", "what are",
        "platform", "system", "documentation", "docs",
        "guide", "tutorial", "help", "instructions",
        "jobs", "job type", "workflow type",
    ]

    # Keywords indicating personal/owned content
    PERSONAL_KEYWORDS = [
        "my", "mine", "i wrote", "i created", "i made",
        "my notes", "my files", "my documents",
        "remember when i", "what did i",
    ]

    # Keywords indicating recent/temporal queries
    RECENT_KEYWORDS = [
        "recent", "latest", "new", "today", "yesterday",
        "this week", "last week", "just", "updated",
        "changes", "modifications",
    ]

    # Keywords indicating collaborative/team queries
    COLLABORATIVE_KEYWORDS = [
        "team", "our", "we", "project", "shared",
        "everyone", "group", "department",
    ]

    # Keywords indicating specific item lookup
    SPECIFIC_PATTERNS = [
        r"\b(id|ID)[\s:]+\d+\b",  # ID: 123
        r"\bnamed?\s+['\"][\w\s]+['\"]",  # named "something"
        r"\b(file|document|content)\s+['\"][\w\s.]+['\"]",  # file "name.txt"
    ]

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize the query router.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem ID
        """
        self.db = db
        self.ecosystem_id = ecosystem_id

    def classify_query(self, query: str) -> QueryClassification:
        """
        Classify a query to determine optimal search configuration.

        Args:
            query: The search query

        Returns:
            QueryClassification with tier recommendations
        """
        query_lower = query.lower().strip()

        # Check for platform documentation queries
        if self._matches_keywords(query_lower, self.PLATFORM_KEYWORDS):
            return QueryClassification(
                intent=QueryIntent.PLATFORM_DOCS,
                primary_tier=SearchTier.PLATFORM,
                secondary_tiers=[SearchTier.ECOSYSTEM, SearchTier.PUBLIC],
                confidence=0.85,
                suggested_top_k=10,
                apply_freshness=False,  # Docs are always relevant
                freshness_weight=0.1,
            )

        # Check for personal content queries
        if self._matches_keywords(query_lower, self.PERSONAL_KEYWORDS):
            return QueryClassification(
                intent=QueryIntent.PERSONAL,
                primary_tier=SearchTier.AGENT,
                secondary_tiers=[SearchTier.CONVERSATION, SearchTier.PRIVATE],
                confidence=0.9,
                suggested_top_k=8,
                apply_freshness=True,
                freshness_weight=0.25,
            )

        # Check for recent content queries
        if self._matches_keywords(query_lower, self.RECENT_KEYWORDS):
            return QueryClassification(
                intent=QueryIntent.RECENT,
                primary_tier=SearchTier.ECOSYSTEM,
                secondary_tiers=[SearchTier.AGENT, SearchTier.TEAM],
                confidence=0.8,
                suggested_top_k=10,
                apply_freshness=True,
                freshness_weight=0.4,  # High freshness weight
            )

        # Check for collaborative queries
        if self._matches_keywords(query_lower, self.COLLABORATIVE_KEYWORDS):
            return QueryClassification(
                intent=QueryIntent.COLLABORATIVE,
                primary_tier=SearchTier.ECOSYSTEM,
                secondary_tiers=[SearchTier.TEAM, SearchTier.PLATFORM],
                confidence=0.75,
                suggested_top_k=12,
                apply_freshness=True,
                freshness_weight=0.2,
            )

        # Check for specific item lookup
        if self._matches_patterns(query, self.SPECIFIC_PATTERNS):
            return QueryClassification(
                intent=QueryIntent.SPECIFIC,
                primary_tier=SearchTier.ECOSYSTEM,
                secondary_tiers=[SearchTier.AGENT, SearchTier.PLATFORM],
                confidence=0.85,
                suggested_top_k=5,  # Few results for specific lookup
                apply_freshness=False,
                freshness_weight=0.0,
            )

        # Default: exploratory query
        return QueryClassification(
            intent=QueryIntent.EXPLORATORY,
            primary_tier=SearchTier.ECOSYSTEM,
            secondary_tiers=[SearchTier.PLATFORM, SearchTier.AGENT],
            confidence=0.6,
            suggested_top_k=10,
            apply_freshness=True,
            freshness_weight=0.2,
        )

    def _matches_keywords(self, query: str, keywords: List[str]) -> bool:
        """Check if query contains any of the keywords."""
        return any(kw in query for kw in keywords)

    def _matches_patterns(self, query: str, patterns: List[str]) -> bool:
        """Check if query matches any regex patterns."""
        return any(re.search(pattern, query, re.IGNORECASE) for pattern in patterns)

    def get_optimized_tiers(
        self,
        query: str,
        available_tiers: List[SearchTier],
    ) -> List[SearchTier]:
        """
        Get optimized tier order for a query.

        Args:
            query: The search query
            available_tiers: Tiers the agent has access to

        Returns:
            Ordered list of tiers to search
        """
        classification = self.classify_query(query)

        # Start with primary tier if available
        tiers = []
        if classification.primary_tier in available_tiers:
            tiers.append(classification.primary_tier)

        # Add secondary tiers
        for tier in classification.secondary_tiers:
            if tier in available_tiers and tier not in tiers:
                tiers.append(tier)

        # Add any remaining available tiers
        for tier in available_tiers:
            if tier not in tiers:
                tiers.append(tier)

        return tiers


class ParentDocumentRetriever:
    """
    Retrieves chunks with their parent document/section context.

    Enables hierarchical retrieval where we can return:
    - The matching chunk
    - Its parent section (if hierarchical chunking was used)
    - The document summary
    """

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize the retriever.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem ID
        """
        self.db = db
        self.ecosystem_id = ecosystem_id

    def enrich_chunks(
        self,
        chunk_ids: List[str],
        include_siblings: bool = False,
    ) -> List[EnrichedChunk]:
        """
        Enrich chunks with parent context.

        Args:
            chunk_ids: List of chunk IDs to enrich
            include_siblings: Whether to include surrounding chunks

        Returns:
            List of EnrichedChunk with context
        """
        enriched = []

        for chunk_id in chunk_ids:
            try:
                chunk = self.db.query(EcosystemDocumentChunk).filter(
                    EcosystemDocumentChunk.id == int(chunk_id)
                ).first()

                if not chunk:
                    continue

                document = chunk.document

                # Get parent section
                parent_section = None
                if chunk.metadata and "parent_chunk_id" in chunk.metadata:
                    parent_chunk = self.db.query(EcosystemDocumentChunk).filter(
                        EcosystemDocumentChunk.id == chunk.metadata["parent_chunk_id"]
                    ).first()
                    if parent_chunk:
                        parent_section = parent_chunk.content[:500]

                # Get document summary
                doc_summary = None
                doc_title = None
                doc_category = None
                citation_count = 0

                if document:
                    doc_title = document.filename
                    doc_category = document.metadata.get("category") if document.metadata else None
                    citation_count = document.citation_count or 0

                    # Try to get summary
                    if document.metadata:
                        doc_summary = document.metadata.get("summary")

                    # Generate simple summary if not available
                    if not doc_summary:
                        first_chunk = self.db.query(EcosystemDocumentChunk).filter(
                            EcosystemDocumentChunk.document_id == document.id
                        ).order_by(EcosystemDocumentChunk.chunk_index).first()

                        if first_chunk:
                            doc_summary = first_chunk.content[:200] + "..."

                # Calculate quality boost from citations
                quality_boost = self._calculate_quality_boost(citation_count)

                enriched.append(EnrichedChunk(
                    chunk_id=chunk_id,
                    content=chunk.content,
                    similarity=0.0,  # Set by caller
                    parent_section=parent_section,
                    document_summary=doc_summary,
                    document_title=doc_title,
                    document_category=doc_category,
                    citation_count=citation_count,
                    quality_boost=quality_boost,
                ))

            except Exception as e:
                logger.warning(f"Error enriching chunk {chunk_id}: {e}")
                continue

        return enriched

    def _calculate_quality_boost(self, citation_count: int) -> float:
        """Calculate quality boost from citation count (logarithmic)."""
        if citation_count <= 0:
            return 1.0

        # Logarithmic boost: citations increase quality but with diminishing returns
        boost = 1.0 + math.log(1 + citation_count) / 10
        return min(boost, 1.5)  # Cap at 1.5x boost

    def get_surrounding_chunks(
        self,
        chunk: EcosystemDocumentChunk,
        before: int = 1,
        after: int = 1,
    ) -> List[EcosystemDocumentChunk]:
        """
        Get surrounding chunks from the same document.

        Args:
            chunk: The reference chunk
            before: Number of chunks before
            after: Number of chunks after

        Returns:
            List of surrounding chunks
        """
        if not chunk.document_id:
            return []

        chunk_index = chunk.chunk_index if hasattr(chunk, "chunk_index") else 0

        surrounding = self.db.query(EcosystemDocumentChunk).filter(
            EcosystemDocumentChunk.document_id == chunk.document_id,
            EcosystemDocumentChunk.chunk_index >= chunk_index - before,
            EcosystemDocumentChunk.chunk_index <= chunk_index + after,
            EcosystemDocumentChunk.id != chunk.id,
        ).order_by(EcosystemDocumentChunk.chunk_index).all()

        return surrounding


class CitationQualityBooster:
    """
    Boosts search results based on citation frequency.

    Documents/chunks that are frequently cited by agents
    are considered higher quality and get boosted in rankings.
    """

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize the booster.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem ID
        """
        self.db = db
        self.ecosystem_id = ecosystem_id

    def get_document_quality_scores(
        self,
        document_ids: List[int],
    ) -> Dict[int, float]:
        """
        Get quality scores for documents based on citations.

        Args:
            document_ids: List of document IDs

        Returns:
            Dict mapping document_id to quality score (1.0 = baseline)
        """
        if not document_ids:
            return {}

        # Get citation counts
        citation_counts = self.db.query(
            EcosystemDocument.id,
            EcosystemDocument.citation_count,
        ).filter(
            EcosystemDocument.id.in_(document_ids)
        ).all()

        scores = {}
        for doc_id, count in citation_counts:
            count = count or 0
            # Logarithmic boost
            scores[doc_id] = 1.0 + math.log(1 + count) / 10

        # Fill in missing with baseline
        for doc_id in document_ids:
            if doc_id not in scores:
                scores[doc_id] = 1.0

        return scores

    def get_chunk_quality_scores(
        self,
        chunk_ids: List[str],
    ) -> Dict[str, float]:
        """
        Get quality scores for chunks based on direct citations.

        Args:
            chunk_ids: List of chunk IDs

        Returns:
            Dict mapping chunk_id to quality score
        """
        if not chunk_ids:
            return {}

        # Count citations per chunk
        citation_counts = self.db.query(
            ChunkCitation.chunk_id,
            func.count(ChunkCitation.id).label("count"),
        ).filter(
            ChunkCitation.chunk_id.in_(chunk_ids)
        ).group_by(ChunkCitation.chunk_id).all()

        scores = {}
        for chunk_id, count in citation_counts:
            scores[chunk_id] = 1.0 + math.log(1 + count) / 10

        # Fill in missing
        for chunk_id in chunk_ids:
            if chunk_id not in scores:
                scores[chunk_id] = 1.0

        return scores

    def get_recent_high_quality_documents(
        self,
        limit: int = 20,
        days: int = 30,
    ) -> List[Dict[str, Any]]:
        """
        Get recently cited high-quality documents.

        Args:
            limit: Maximum documents to return
            days: Look back period

        Returns:
            List of document info dicts
        """
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)

        documents = self.db.query(EcosystemDocument).filter(
            EcosystemDocument.ecosystem_id == self.ecosystem_id,
            EcosystemDocument.last_cited_at >= cutoff,
            EcosystemDocument.citation_count > 0,
        ).order_by(
            EcosystemDocument.citation_count.desc()
        ).limit(limit).all()

        return [
            {
                "document_id": doc.id,
                "filename": doc.filename,
                "citation_count": doc.citation_count,
                "last_cited_at": doc.last_cited_at.isoformat() if doc.last_cited_at else None,
                "quality_score": 1.0 + math.log(1 + (doc.citation_count or 0)) / 10,
            }
            for doc in documents
        ]


class AgentPreferenceLearner:
    """
    Learns and updates agent search preferences from citation patterns.

    Tracks what categories, authors, and content types an agent
    frequently cites, and updates their preferences accordingly.
    """

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize the learner.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem ID
        """
        self.db = db
        self.ecosystem_id = ecosystem_id

    def learn_from_citations(
        self,
        agent_id: int,
        max_citations: int = 100,
    ) -> Dict[str, Any]:
        """
        Learn preferences from an agent's citation history.

        Args:
            agent_id: The agent to learn for
            max_citations: Maximum citations to analyze

        Returns:
            Dict with learned preferences
        """
        # Get recent citations (filter by ecosystem via agent relationship)
        citations = self.db.query(ChunkCitation).join(
            Agent, ChunkCitation.agent_id == Agent.id
        ).filter(
            ChunkCitation.agent_id == agent_id,
            Agent.ecosystem_id == self.ecosystem_id,
        ).order_by(
            ChunkCitation.cited_at.desc()
        ).limit(max_citations).all()

        if not citations:
            return {"categories": {}, "authors": {}, "avg_chunk_length": 500}

        # Analyze patterns
        category_counts = Counter()
        author_counts = Counter()
        chunk_lengths = []

        for citation in citations:
            # Get document info
            document = self.db.query(EcosystemDocument).filter(
                EcosystemDocument.id == citation.document_id
            ).first()

            if document:
                # Track category (from tags if available)
                if document.tags:
                    for tag in document.tags:
                        category_counts[tag] += 1

                # Track author (string author name)
                if document.author:
                    author_counts[document.author] += 1

            # Get chunk length
            chunk = self.db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.id == int(citation.chunk_id)
            ).first()

            if chunk:
                chunk_lengths.append(len(chunk.content))

        # Calculate weights (normalize to 0-100 scale)
        total_categories = sum(category_counts.values()) or 1
        category_weights = {
            cat: int((count / total_categories) * 100)
            for cat, count in category_counts.most_common(10)
        }

        total_authors = sum(author_counts.values()) or 1
        author_weights = {
            str(author_id): int((count / total_authors) * 100)
            for author_id, count in author_counts.most_common(10)
        }

        avg_length = sum(chunk_lengths) / len(chunk_lengths) if chunk_lengths else 500

        return {
            "categories": category_weights,
            "authors": author_weights,
            "avg_chunk_length": int(avg_length),
            "citations_analyzed": len(citations),
        }

    def update_agent_preferences(
        self,
        agent_id: int,
        blend_existing: bool = True,
        blend_weight: float = 0.7,
    ) -> Dict[str, Any]:
        """
        Update agent preferences based on learned patterns.

        Args:
            agent_id: The agent to update
            blend_existing: Whether to blend with existing preferences
            blend_weight: Weight for existing preferences (0-1)

        Returns:
            Dict with update result
        """
        try:
            # Learn new preferences
            learned = self.learn_from_citations(agent_id)

            if not learned.get("citations_analyzed"):
                return {
                    "success": True,
                    "updated": False,
                    "reason": "No citations to learn from",
                }

            # Get or create preferences record
            prefs = self.db.query(AgentSearchPreferences).filter(
                AgentSearchPreferences.agent_id == agent_id
            ).first()

            if not prefs:
                prefs = AgentSearchPreferences(
                    agent_id=agent_id,
                )
                self.db.add(prefs)

            # Blend with existing if requested
            if blend_existing and prefs.preferred_categories:
                new_categories = {}
                all_cats = set(learned["categories"].keys()) | set(prefs.preferred_categories.keys())
                for cat in all_cats:
                    existing = prefs.preferred_categories.get(cat, 0)
                    new = learned["categories"].get(cat, 0)
                    new_categories[cat] = int(existing * blend_weight + new * (1 - blend_weight))
                learned["categories"] = new_categories

            if blend_existing and prefs.preferred_authors:
                new_authors = {}
                all_authors = set(learned["authors"].keys()) | set(prefs.preferred_authors.keys())
                for author in all_authors:
                    existing = prefs.preferred_authors.get(author, 0)
                    new = learned["authors"].get(author, 0)
                    new_authors[author] = int(existing * blend_weight + new * (1 - blend_weight))
                learned["authors"] = new_authors

            # Update preferences
            prefs.preferred_categories = learned["categories"]
            prefs.preferred_authors = learned["authors"]
            prefs.avg_preferred_chunk_length = learned["avg_chunk_length"]

            self.db.commit()

            return {
                "success": True,
                "updated": True,
                "categories_learned": len(learned["categories"]),
                "authors_learned": len(learned["authors"]),
                "citations_analyzed": learned["citations_analyzed"],
            }

        except Exception as e:
            logger.error(f"Error updating agent preferences: {e}")
            self.db.rollback()
            return {"success": False, "error": str(e)}

    def get_agent_preferences_summary(
        self,
        agent_id: int,
    ) -> Dict[str, Any]:
        """
        Get a summary of an agent's search preferences.

        Args:
            agent_id: The agent

        Returns:
            Dict with preference summary
        """
        prefs = self.db.query(AgentSearchPreferences).filter(
            AgentSearchPreferences.agent_id == agent_id
        ).first()

        if not prefs:
            return {
                "has_preferences": False,
                "default_tiers": ["platform", "ecosystem", "agent"],
                "personalization_enabled": False,
            }

        # Get top categories
        top_categories = []
        if prefs.category_weights:
            sorted_cats = sorted(
                prefs.category_weights.items(),
                key=lambda x: x[1],
                reverse=True,
            )[:5]
            top_categories = [cat for cat, _ in sorted_cats]

        # Get top authors (resolve to agent names)
        top_authors = []
        if prefs.author_weights:
            sorted_authors = sorted(
                prefs.author_weights.items(),
                key=lambda x: x[1],
                reverse=True,
            )[:5]
            for author_id, _ in sorted_authors:
                agent = self.db.query(Agent).filter(
                    Agent.id == int(author_id)
                ).first()
                if agent:
                    top_authors.append(agent.name)

        return {
            "has_preferences": True,
            "default_tiers": prefs.default_tiers or ["platform", "ecosystem", "agent"],
            "default_top_k": prefs.default_top_k or 10,
            "include_public": prefs.include_public or False,
            "personalization_enabled": prefs.personalization_enabled or False,
            "freshness_weight": prefs.freshness_weight or 0.2,
            "top_categories": top_categories,
            "top_preferred_authors": top_authors,
            "preferred_chunk_length": prefs.preferred_chunk_length,
            "updated_at": prefs.updated_at.isoformat() if prefs.updated_at else None,
        }


# Convenience function for integration
