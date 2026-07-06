"""
Research & Knowledge Synthesis Workflow Helpers

Functions to support research workflows that combine web search,
RAG retrieval, and knowledge synthesis.

Based on 2026 patterns for multi-source research aggregation.
"""

import logging
import re
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def plan_research_strategy(
    query: str,
    sources: Optional[List[str]] = None,
    depth: str = "standard",
    **kwargs,
) -> Dict[str, Any]:
    """
    Plan the research approach based on query characteristics.

    Args:
        query: The research question or topic
        sources: Requested sources (web, rag, both, auto)
        depth: Research depth (quick, standard, comprehensive)

    Returns:
        Dict with research plan including sources, queries, and approach
    """
    # Default to auto-detect sources
    if not sources:
        sources = ["auto"]

    query_lower = query.lower()

    # Analyze query to determine best sources
    web_indicators = [
        'latest', 'recent', 'news', 'current', '2024', '2025', '2026',
        'trending', 'update', 'announcement', 'release', 'today'
    ]
    rag_indicators = [
        'our', 'internal', 'company', 'document', 'policy', 'procedure',
        'previous', 'existing', 'stored', 'knowledge base', 'file'
    ]

    web_score = sum(1 for w in web_indicators if w in query_lower)
    rag_score = sum(1 for w in rag_indicators if w in query_lower)

    # Determine sources
    if "auto" in sources:
        if web_score > rag_score:
            recommended_sources = ["web"]
        elif rag_score > web_score:
            recommended_sources = ["rag"]
        else:
            recommended_sources = ["web", "rag"]
    else:
        recommended_sources = [s for s in sources if s in ["web", "rag", "both"]]
        if "both" in recommended_sources:
            recommended_sources = ["web", "rag"]

    # Generate search queries
    search_queries = _generate_search_queries(query, depth)

    # Determine depth settings
    depth_config = {
        "quick": {"max_results": 3, "max_rag_results": 5, "synthesize": False},
        "standard": {"max_results": 5, "max_rag_results": 8, "synthesize": True},
        "comprehensive": {"max_results": 10, "max_rag_results": 15, "synthesize": True},
    }.get(depth, {"max_results": 5, "max_rag_results": 8, "synthesize": True})

    return {
        "original_query": query,
        "sources": recommended_sources,
        "search_queries": search_queries,
        "depth": depth,
        "depth_config": depth_config,
        "reasoning": f"Web indicators: {web_score}, RAG indicators: {rag_score}",
        "parallel_search": len(recommended_sources) > 1,
    }


def _generate_search_queries(query: str, depth: str) -> List[Dict[str, str]]:
    """Generate multiple search queries for comprehensive coverage."""
    queries = [{"query": query, "type": "primary"}]

    if depth in ["standard", "comprehensive"]:
        # Add reformulated queries
        # Remove question words and create statement
        statement = re.sub(r'^(what|how|why|when|where|who|which)\s+(is|are|do|does|can|should)\s+', '', query.lower())
        if statement != query.lower():
            queries.append({"query": statement, "type": "reformulated"})

        # Add specific aspect queries for comprehensive
        if depth == "comprehensive":
            aspects = ["benefits", "challenges", "examples", "best practices"]
            for aspect in aspects[:2]:  # Limit to 2 aspect queries
                queries.append({
                    "query": f"{query} {aspect}",
                    "type": "aspect",
                    "aspect": aspect,
                })

    return queries


def deduplicate_results(
    results: List[Dict[str, Any]],
    similarity_threshold: float = 0.8,
    **kwargs,
) -> Dict[str, Any]:
    """
    Deduplicate research results from multiple sources.

    Uses simple text similarity to identify duplicates.

    Args:
        results: List of results with 'content' and 'source' fields
        similarity_threshold: Threshold for considering items duplicates

    Returns:
        Dict with deduplicated results and duplicate info
    """
    if not results:
        return {
            "results": [],
            "original_count": 0,
            "deduplicated_count": 0,
            "duplicates_removed": 0,
        }

    unique_results = []
    seen_content = []

    for result in results:
        content = result.get("content", "")
        if not content:
            continue

        # Simple similarity check using word overlap
        is_duplicate = False
        content_words = set(content.lower().split())

        for seen in seen_content:
            seen_words = set(seen.lower().split())
            if not seen_words or not content_words:
                continue

            overlap = len(content_words & seen_words)
            similarity = overlap / max(len(content_words), len(seen_words))

            if similarity >= similarity_threshold:
                is_duplicate = True
                break

        if not is_duplicate:
            unique_results.append(result)
            seen_content.append(content)

    return {
        "results": unique_results,
        "original_count": len(results),
        "deduplicated_count": len(unique_results),
        "duplicates_removed": len(results) - len(unique_results),
    }


def rank_results(
    results: List[Dict[str, Any]],
    query: str,
    **kwargs,
) -> Dict[str, Any]:
    """
    Rank research results by relevance to the query.

    Uses keyword matching and source quality as signals.

    Args:
        results: List of results to rank
        query: Original query for relevance scoring

    Returns:
        Dict with ranked results
    """
    if not results:
        return {"ranked_results": [], "count": 0}

    query_words = set(query.lower().split())

    scored_results = []
    for result in results:
        content = result.get("content", "").lower()
        content_words = set(content.split())

        # Calculate relevance score
        word_overlap = len(query_words & content_words)
        relevance_score = word_overlap / max(len(query_words), 1)

        # Source quality boost
        source = result.get("source", "")
        source_boost = {
            "rag": 1.2,      # Internal knowledge is often more relevant
            "web": 1.0,
            "wikipedia": 1.1,
        }.get(source, 1.0)

        # Recency boost if available
        recency_boost = 1.0
        if result.get("date"):
            # Newer is better
            recency_boost = 1.1

        final_score = relevance_score * source_boost * recency_boost

        scored_results.append({
            **result,
            "relevance_score": round(relevance_score, 3),
            "final_score": round(final_score, 3),
        })

    # Sort by final score
    scored_results.sort(key=lambda x: x["final_score"], reverse=True)

    return {
        "ranked_results": scored_results,
        "count": len(scored_results),
    }


def format_research_context(
    results: List[Dict[str, Any]],
    max_tokens: int = 4000,
    **kwargs,
) -> Dict[str, Any]:
    """
    Format research results into context for synthesis.

    Args:
        results: Ranked research results
        max_tokens: Maximum tokens for context

    Returns:
        Dict with formatted context string
    """
    if not results:
        return {
            "context": "No research results found.",
            "sources_used": 0,
            "truncated": False,
        }

    context_parts = []
    sources_used = 0
    total_chars = 0
    max_chars = max_tokens * 4  # Rough char to token conversion

    for i, result in enumerate(results):
        content = result.get("content", "")
        source = result.get("source", "unknown")
        title = result.get("title", f"Source {i + 1}")

        # Format source entry
        entry = f"### {title} (Source: {source})\n{content}\n"

        if total_chars + len(entry) > max_chars and context_parts:
            # Would exceed limit, stop here
            break

        context_parts.append(entry)
        total_chars += len(entry)
        sources_used += 1

    context = "\n".join(context_parts)

    return {
        "context": context,
        "sources_used": sources_used,
        "total_chars": total_chars,
        "truncated": sources_used < len(results),
    }


def extract_citations(
    synthesis: str,
    results: List[Dict[str, Any]],
    **kwargs,
) -> Dict[str, Any]:
    """
    Extract and format citations from synthesized research.

    Args:
        synthesis: The synthesized research text
        results: Original results for citation matching

    Returns:
        Dict with citations list
    """
    citations = []

    for i, result in enumerate(results):
        source = result.get("source", "unknown")
        title = result.get("title", f"Source {i + 1}")
        url = result.get("url", "")

        citation = {
            "index": i + 1,
            "source": source,
            "title": title,
        }
        if url:
            citation["url"] = url

        citations.append(citation)

    return {
        "citations": citations,
        "citation_count": len(citations),
    }


# ============================================================================
# Workflow-callable functions
# ============================================================================

def workflow_plan_research(
    query: str,
    sources: Optional[List[str]] = None,
    depth: str = "standard",
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for research planning."""
    return plan_research_strategy(
        query=query,
        sources=sources,
        depth=depth,
    )


def workflow_deduplicate_results(
    results: List[Dict[str, Any]],
    similarity_threshold: float = 0.8,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for deduplication."""
    return deduplicate_results(
        results=results,
        similarity_threshold=similarity_threshold,
    )


def workflow_rank_results(
    results: List[Dict[str, Any]],
    query: str,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for ranking."""
    return rank_results(results=results, query=query)


def workflow_format_context(
    results: List[Dict[str, Any]],
    max_tokens: int = 4000,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for context formatting."""
    return format_research_context(results=results, max_tokens=max_tokens)


def workflow_extract_citations(
    synthesis: str,
    results: List[Dict[str, Any]],
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for citation extraction."""
    return extract_citations(synthesis=synthesis, results=results)


# ============================================================================
# Parallel Research Swarm Functions
# ============================================================================

def decompose_research_query(
    topic: str,
    num_sub_queries: int = 4,
    strategy: str = "aspects",
    **kwargs,
) -> Dict[str, Any]:
    """
    Decompose a research topic into multiple sub-queries for parallel research.

    This enables scatter-gather parallelism where multiple agents research
    different aspects simultaneously.

    Args:
        topic: The main research topic or question
        num_sub_queries: Number of sub-queries to generate (2-8)
        strategy: Decomposition strategy:
            - "aspects": Different aspects of the topic
            - "perspectives": Multiple viewpoints
            - "timeline": Historical, current, future
            - "depth": Overview, details, specifics

    Returns:
        Dict with sub_queries list and decomposition metadata
    """
    num_sub_queries = max(2, min(8, num_sub_queries))

    topic_lower = topic.lower().strip()

    # Strategy-based decomposition
    if strategy == "perspectives":
        perspectives = [
            ("technical", "technical implementation and architecture"),
            ("business", "business implications and ROI"),
            ("user", "user experience and adoption"),
            ("comparison", "alternatives and comparisons"),
            ("challenges", "challenges and limitations"),
            ("future", "future trends and evolution"),
            ("examples", "real-world examples and case studies"),
            ("best_practices", "best practices and recommendations"),
        ]
        sub_queries = [
            {
                "query": f"{topic} - {p[1]}",
                "focus": p[0],
                "index": i,
            }
            for i, p in enumerate(perspectives[:num_sub_queries])
        ]

    elif strategy == "timeline":
        timeline_aspects = [
            ("history", "historical background and evolution of"),
            ("current", "current state and recent developments in"),
            ("trends", "emerging trends and innovations in"),
            ("future", "future predictions and roadmap for"),
        ]
        sub_queries = [
            {
                "query": f"{t[1]} {topic}",
                "focus": t[0],
                "index": i,
            }
            for i, t in enumerate(timeline_aspects[:num_sub_queries])
        ]

    elif strategy == "depth":
        depth_levels = [
            ("overview", f"high-level overview of {topic}"),
            ("fundamentals", f"core concepts and fundamentals of {topic}"),
            ("details", f"detailed technical aspects of {topic}"),
            ("advanced", f"advanced topics and edge cases in {topic}"),
        ]
        sub_queries = [
            {
                "query": d[1],
                "focus": d[0],
                "index": i,
            }
            for i, d in enumerate(depth_levels[:num_sub_queries])
        ]

    else:  # Default: "aspects"
        aspect_templates = [
            ("definition", f"What is {topic} and how does it work?"),
            ("benefits", f"What are the key benefits and advantages of {topic}?"),
            ("challenges", f"What are the main challenges and limitations of {topic}?"),
            ("implementation", f"How to implement or use {topic} effectively?"),
            ("comparison", f"How does {topic} compare to alternatives?"),
            ("examples", f"What are real-world examples and use cases of {topic}?"),
            ("best_practices", f"What are best practices for {topic}?"),
            ("future", f"What is the future outlook for {topic}?"),
        ]
        sub_queries = [
            {
                "query": a[1],
                "focus": a[0],
                "index": i,
            }
            for i, a in enumerate(aspect_templates[:num_sub_queries])
        ]

    return {
        "original_topic": topic,
        "strategy": strategy,
        "num_sub_queries": len(sub_queries),
        "sub_queries": sub_queries,
        "decomposition_timestamp": datetime.now(timezone.utc).isoformat(),
    }


async def lookup_research_agents(
    ecosystem_id: int,
    num_agents: int = 4,
    agent_slug: str = "bot",
    use_system_agents: bool = True,
    **kwargs,
) -> Dict[str, Any]:
    """
    Look up agent IDs for parallel research swarm.

    Finds Bot agents (or specified agents) that can perform research tasks.
    For multi-tenancy, checks both ecosystem-specific and system agents.

    Args:
        ecosystem_id: Ecosystem context for agent lookup
        num_agents: Number of agent instances needed
        agent_slug: Slug of agent to use (default: "bot")
        use_system_agents: Include system agents from admin ecosystem

    Returns:
        Dict with agent_ids list and lookup metadata
    """
    from modules.database import SessionLocal
    from modules.models import Agent, Ecosystem

    db = SessionLocal()
    try:
        # Find the Bot agent - check ecosystem first, then admin (system agents)
        agent_ids = []

        # 1. Look for agent in the target ecosystem
        ecosystem_agent = db.query(Agent).filter(
            Agent.slug == agent_slug,
            Agent.ecosystem_id == ecosystem_id,
            Agent.enabled == True,
        ).first()

        if ecosystem_agent:
            agent_ids.append(ecosystem_agent.id)

        # 2. Look for system agent in admin ecosystem
        if use_system_agents and len(agent_ids) < num_agents:
            admin_ecosystem = db.query(Ecosystem).filter(
                Ecosystem.slug == "admin"
            ).first()

            if admin_ecosystem:
                system_agent = db.query(Agent).filter(
                    Agent.slug == agent_slug,
                    Agent.ecosystem_id == admin_ecosystem.id,
                    Agent.is_platform_agent == True,
                    Agent.enabled == True,
                ).first()

                if system_agent and system_agent.id not in agent_ids:
                    agent_ids.append(system_agent.id)

        # 3. For parallel execution, we'll use the same agent ID multiple times
        # (LangGraph handles spawning separate execution contexts)
        if agent_ids:
            primary_agent_id = agent_ids[0]
            # Replicate for parallel execution
            agent_ids = [primary_agent_id] * num_agents

        return {
            "agent_ids": agent_ids,
            "primary_agent_id": agent_ids[0] if agent_ids else None,
            "num_agents": len(set(agent_ids)),  # Unique count
            "num_parallel_instances": len(agent_ids),
            "agent_slug": agent_slug,
            "ecosystem_id": ecosystem_id,
            "found": len(agent_ids) > 0,
        }

    finally:
        db.close()


def aggregate_parallel_research(
    results: List[Dict[str, Any]],
    original_topic: str,
    include_metadata: bool = True,
    **kwargs,
) -> Dict[str, Any]:
    """
    Aggregate results from parallel research agents.

    Combines findings from multiple parallel research queries into
    a structured collection for synthesis.

    Args:
        results: List of parallel agent responses
        original_topic: The original research topic
        include_metadata: Include timing and source metadata

    Returns:
        Dict with aggregated findings, statistics, and errors
    """
    if not results:
        return {
            "findings": [],
            "total_results": 0,
            "successful": 0,
            "failed": 0,
            "aggregation_status": "empty",
        }

    successful_results = []
    failed_results = []

    for i, result in enumerate(results):
        if isinstance(result, dict):
            if result.get("parallel_error"):
                failed_results.append({
                    "index": result.get("parallel_index", i),
                    "error": result.get("parallel_error"),
                })
            else:
                response = result.get("parallel_result") or result.get("value", "")
                successful_results.append({
                    "index": result.get("parallel_index", i),
                    "agent_id": result.get("parallel_agent_id") or result.get("agent_id"),
                    "content": response if isinstance(response, str) else str(response),
                    "duration_ms": result.get("parallel_duration_ms", 0),
                })
        elif isinstance(result, str):
            successful_results.append({
                "index": i,
                "content": result,
            })

    # Calculate statistics
    total_duration = sum(r.get("duration_ms", 0) for r in successful_results)
    avg_duration = total_duration // len(successful_results) if successful_results else 0

    return {
        "findings": successful_results,
        "original_topic": original_topic,
        "total_results": len(results),
        "successful": len(successful_results),
        "failed": len(failed_results),
        "errors": failed_results if failed_results else None,
        "aggregation_status": "complete" if not failed_results else "partial",
        "total_duration_ms": total_duration,
        "avg_duration_ms": avg_duration,
    }


def format_findings_for_synthesis(
    aggregated: Dict[str, Any],
    max_tokens_per_finding: int = 1000,
    **kwargs,
) -> Dict[str, Any]:
    """
    Format aggregated findings into a prompt-ready context for synthesis.

    Args:
        aggregated: Output from aggregate_parallel_research
        max_tokens_per_finding: Maximum tokens per finding section

    Returns:
        Dict with formatted context string and metadata
    """
    findings = aggregated.get("findings", [])
    topic = aggregated.get("original_topic", "Unknown topic")

    if not findings:
        return {
            "synthesis_context": f"No research findings available for: {topic}",
            "findings_count": 0,
            "truncated": False,
        }

    max_chars = max_tokens_per_finding * 4

    context_parts = [
        f"# Research Findings: {topic}\n",
        f"_Aggregated from {len(findings)} parallel research queries_\n\n",
    ]

    truncated_count = 0
    for finding in findings:
        content = finding.get("content", "")
        index = finding.get("index", 0)

        # Truncate if needed
        if len(content) > max_chars:
            content = content[:max_chars] + "... [truncated]"
            truncated_count += 1

        context_parts.append(f"## Finding {index + 1}\n{content}\n\n")

    return {
        "synthesis_context": "".join(context_parts),
        "findings_count": len(findings),
        "truncated": truncated_count > 0,
        "truncated_count": truncated_count,
    }


# Workflow-callable parallel swarm functions
def workflow_decompose_query(
    topic: str,
    num_sub_queries: int = 4,
    strategy: str = "aspects",
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for query decomposition."""
    return decompose_research_query(
        topic=topic,
        num_sub_queries=num_sub_queries,
        strategy=strategy,
    )


async def workflow_lookup_research_agents(
    ecosystem_id: int,
    num_agents: int = 4,
    agent_slug: str = "bot",
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for agent lookup."""
    return await lookup_research_agents(
        ecosystem_id=ecosystem_id,
        num_agents=num_agents,
        agent_slug=agent_slug,
    )


def workflow_aggregate_research(
    results: List[Dict[str, Any]],
    original_topic: str,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for result aggregation."""
    return aggregate_parallel_research(
        results=results,
        original_topic=original_topic,
    )


def workflow_format_for_synthesis(
    aggregated: Dict[str, Any],
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for synthesis formatting."""
    return format_findings_for_synthesis(aggregated=aggregated)


async def workflow_save_research(
    query: str,
    synthesis: str,
    citations: List[Dict[str, Any]],
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    save_to_memory: bool = True,
    **kwargs,
) -> Dict[str, Any]:
    """
    Save research results to memory and/or as a document.

    Routes through ``LaborForgeMemoryStore.put()`` so the write
    participates in the embedding pipeline, write classifier
    (duplicate/supersedes/contradicts), tsvector indexing, and cache
    invalidation. ``AdminSessionLocal`` is required because
    ``agent_memories`` is RLS-protected and the store fails fast under a
    non-BYPASSRLS session.

    Args:
        query: Original research query
        synthesis: Synthesized research findings
        citations: List of citations
        ecosystem_id: Ecosystem context
        agent_id: Agent that performed the research
        save_to_memory: Whether to save to agent memory
    """
    import uuid as _uuid

    from modules.database import AdminSessionLocal
    from modules.providers.memory import get_memory_provider

    results: Dict[str, Any] = {"saved": [], "errors": []}

    if save_to_memory and agent_id:
        admin_db = None
        try:
            admin_db = AdminSessionLocal()
            store = get_memory_provider(admin_db, ecosystem_id)

            # Namespace: (ecosystem_id, entity_type, entity_id, category).
            # entity_type="agent" + entity_id=agent_id means "this memory
            # belongs to this agent", consistent with every other
            # agent-driven write in the codebase.
            namespace = (ecosystem_id, "agent", agent_id, "research")
            memory_id = str(_uuid.uuid4())

            memory_content = f"Research on: {query}\n\nKey findings:\n{synthesis[:1000]}"
            value = {
                "text": memory_content,
                "importance": 0.7,
                "memory_type": "semantic_fact",
                "structured_data": {
                    "query": query,
                    "citation_count": len(citations),
                    "research_date": datetime.now(timezone.utc).isoformat(),
                },
            }

            store.put(
                namespace,
                memory_id,
                value,
                creator_agent_id=agent_id,
            )
            admin_db.commit()

            results["saved"].append({
                "type": "memory",
                "memory_id": memory_id,
            })

        except Exception as e:
            logger.error(f"Failed to save research to memory: {e}")
            results["errors"].append(str(e))
            if admin_db is not None:
                try:
                    admin_db.rollback()
                except Exception:
                    pass
        finally:
            if admin_db is not None:
                try:
                    admin_db.close()
                except Exception:
                    pass

    return {
        "status": "success" if not results["errors"] else "partial",
        **results,
    }
