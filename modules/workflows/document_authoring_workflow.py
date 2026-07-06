"""
Document Authoring Workflow

Multi-step LangGraph workflow for autonomous document creation with:
- Research phase (RAG + web search + memory query)
- Citation tracking and source attribution
- Style profiles (academic, technical, casual, journalistic, professional)
- Document templates for 14 document types
- Human-in-the-loop checkpoints (optional)
"""

from typing import TypedDict, List, Dict, Optional, Any
from langgraph.graph import StateGraph, END
from modules.cascading_config import CascadingConfigManager
from modules.providers.factory import get_llm_client
from modules.database import SessionLocal
import logging
import json
from datetime import datetime, timezone
from dataclasses import dataclass, asdict

logger = logging.getLogger(__name__)


# =============================================================================
# CITATIONS & SOURCES
# =============================================================================

@dataclass
class SourceCitation:
    """Represents a source used in research."""
    source_type: str  # "rag", "web", "memory", "internal"
    title: str
    url_or_id: str
    excerpt: str
    relevance_score: float
    retrieved_at: str
    metadata: Dict[str, Any] = None

    def to_dict(self) -> Dict:
        return asdict(self)

    def format_citation(self, style: str = "inline") -> str:
        """Format citation for inclusion in document."""
        if style == "inline":
            return f"[{self.title}]"
        elif style == "footnote":
            return f"[^{self.title[:20]}]"
        elif style == "academic":
            return f"({self.title}, {self.retrieved_at[:4]})"
        return f"[{self.title}]"


# =============================================================================
# STYLE PROFILES
# =============================================================================

STYLE_PROFILES = {
    "academic": {
        "tone": "formal",
        "voice": "third_person",
        "citations": "required",
        "structure": "thesis-evidence-conclusion",
        "vocabulary": "domain-specific",
        "sentence_style": "complex",
        "guidance": """
Write in formal academic style:
- Use third person perspective (avoid "I", "we", "you")
- Include citations for claims (use [Source Title] format)
- Follow thesis-evidence-conclusion structure
- Use precise, domain-specific vocabulary
- Employ complex sentence structures with subordinate clauses
- Maintain objective tone throughout
"""
    },
    "technical": {
        "tone": "precise",
        "voice": "second_person_instructional",
        "citations": "when_relevant",
        "structure": "problem-solution",
        "vocabulary": "technical",
        "sentence_style": "clear",
        "guidance": """
Write in clear technical style:
- Address reader directly when giving instructions ("you", "your")
- Be precise and unambiguous
- Use code examples where appropriate
- Define technical terms on first use
- Structure as problem → solution → implementation
- Include warnings, notes, and tips where helpful
"""
    },
    "casual": {
        "tone": "conversational",
        "voice": "first_person",
        "citations": "minimal",
        "structure": "narrative",
        "vocabulary": "accessible",
        "sentence_style": "varied",
        "guidance": """
Write in approachable casual style:
- Use first person ("I", "we") naturally
- Write as if talking to a friend
- Keep vocabulary accessible - explain jargon
- Vary sentence length for rhythm
- Include personal observations and opinions
- Use contractions and conversational phrases
"""
    },
    "journalistic": {
        "tone": "objective",
        "voice": "third_person",
        "citations": "attributed",
        "structure": "inverted_pyramid",
        "vocabulary": "clear",
        "sentence_style": "concise",
        "guidance": """
Write in journalistic style:
- Lead with the most important information (inverted pyramid)
- Use active voice and strong verbs
- Attribute claims to sources explicitly
- Keep paragraphs short (2-3 sentences)
- Answer who, what, when, where, why, how early
- Maintain objectivity - present multiple perspectives
"""
    },
    "professional": {
        "tone": "businesslike",
        "voice": "first_person_plural",
        "citations": "when_relevant",
        "structure": "executive_summary_first",
        "vocabulary": "professional",
        "sentence_style": "clear",
        "guidance": """
Write in professional business style:
- Use "we" for organizational voice
- Lead with executive summary / key takeaways
- Be direct and action-oriented
- Use bullet points for lists and recommendations
- Quantify claims where possible
- End sections with clear next steps
"""
    }
}


# =============================================================================
# DOCUMENT TEMPLATES
# =============================================================================

DOCUMENT_TEMPLATES = {
    "blog_post": {
        "sections": ["hook", "introduction", "body", "conclusion", "cta"],
        "guidance": "Create an engaging blog post with a hook, clear sections, and strong CTA.",
        "default_length": 1000,
        "style_default": "casual"
    },
    "newsletter": {
        "sections": ["subject_line", "greeting", "main_stories", "updates", "signoff"],
        "guidance": "Create a newsletter with compelling subject, brief intro, 3-5 updates, and sign-off.",
        "default_length": 800,
        "style_default": "casual"
    },
    "documentation": {
        "sections": ["overview", "prerequisites", "steps", "examples", "troubleshooting"],
        "guidance": "Create technical docs with overview, prerequisites, step-by-step instructions, examples.",
        "default_length": 1500,
        "style_default": "technical"
    },
    "report": {
        "sections": ["executive_summary", "methodology", "findings", "analysis", "recommendations"],
        "guidance": "Create a formal report with executive summary, methodology, findings, and recommendations.",
        "default_length": 2000,
        "style_default": "professional"
    },
    "proposal": {
        "sections": ["problem_statement", "solution", "benefits", "timeline", "next_steps"],
        "guidance": "Create a business proposal with problem, solution, benefits, timeline, and next steps.",
        "default_length": 1500,
        "style_default": "professional"
    },
    "article": {
        "sections": ["introduction", "background", "analysis", "implications", "conclusion"],
        "guidance": "Create an in-depth article with engaging intro, researched body, and thoughtful conclusion.",
        "default_length": 1500,
        "style_default": "journalistic"
    },
    "tutorial": {
        "sections": ["learning_objectives", "prerequisites", "lesson_content", "exercises", "summary", "next_steps"],
        "guidance": "Create a step-by-step tutorial with learning objectives, hands-on exercises, and clear progression.",
        "default_length": 2000,
        "style_default": "technical"
    },
    "how_to_guide": {
        "sections": ["goal", "what_you_need", "steps", "tips", "common_issues"],
        "guidance": "Create a practical how-to guide focused on achieving a specific goal with clear steps.",
        "default_length": 1000,
        "style_default": "technical"
    },
    "case_study": {
        "sections": ["overview", "challenge", "approach", "solution", "results", "lessons_learned"],
        "guidance": "Create a case study showing problem → approach → solution → measurable results.",
        "default_length": 1500,
        "style_default": "professional"
    },
    "whitepaper": {
        "sections": ["abstract", "introduction", "problem_analysis", "proposed_solution", "evidence", "conclusion", "references"],
        "guidance": "Create a research-backed whitepaper with abstract, thorough analysis, evidence, and citations.",
        "default_length": 3000,
        "style_default": "academic"
    },
    "runbook": {
        "sections": ["purpose", "scope", "prerequisites", "procedures", "rollback", "contacts"],
        "guidance": "Create an operational runbook with clear procedures, rollback steps, and escalation contacts.",
        "default_length": 1200,
        "style_default": "technical"
    },
    "faq": {
        "sections": ["overview", "general_questions", "technical_questions", "troubleshooting", "resources"],
        "guidance": "Create a comprehensive FAQ organized by category with clear, concise answers.",
        "default_length": 1500,
        "style_default": "technical"
    },
    "release_notes": {
        "sections": ["version_summary", "new_features", "improvements", "bug_fixes", "breaking_changes", "upgrade_guide"],
        "guidance": "Create release notes with clear categorization of changes and upgrade instructions.",
        "default_length": 800,
        "style_default": "technical"
    },
    "research_synthesis": {
        "sections": ["research_question", "methodology", "source_analysis", "findings", "synthesis", "gaps", "recommendations"],
        "guidance": "Create a research synthesis that analyzes multiple sources, identifies patterns, and synthesizes insights.",
        "default_length": 2500,
        "style_default": "academic"
    }
}


# =============================================================================
# WORKFLOW STATE
# =============================================================================

class DocumentAuthoringState(TypedDict):
    """State for document authoring workflow with research and citations."""
    # Input (required)
    document_type: str
    topic: str
    target_audience: str
    length_target: int  # words
    agent_id: int
    ecosystem_id: int

    # Style and template configuration
    style_profile: str  # "academic", "technical", "casual", "journalistic", "professional"
    custom_style_guidance: Optional[str]  # Override default style
    template_override: Optional[Dict]  # Custom template structure

    # Authoring config from cascading config
    authoring_config: Dict[str, Any]  # Loaded from ecosystem settings

    # Research phase
    research_queries: List[str]  # Generated sub-questions for research
    research_results: Dict[str, Any]  # RAG, web, memory results
    citations: List[Dict]  # List of SourceCitation as dicts
    research_summary: str  # Synthesized research findings
    research_complete: bool

    # Human-in-the-loop
    require_outline_approval: bool
    outline_feedback: Optional[str]
    require_draft_review: bool
    draft_feedback: Optional[str]

    # Workflow state
    outline: Optional[List[Dict]]
    outline_approved: bool
    outline_revision_count: int
    sections: Dict[str, str]
    current_section_index: int
    sections_completed: List[str]
    draft: str
    quality_score: int
    quality_issues: List[str]
    revision_count: int

    # Output
    final_document: str
    file_id: Optional[int]
    vector_collection_id: Optional[int]
    storage_location: Optional[str]
    word_count: int
    citations_used: List[Dict]  # Citations actually referenced in final doc

    # Error handling
    error: Optional[str]
    retry_count: int


# =============================================================================
# RESEARCH PHASE NODES
# =============================================================================

def generate_research_queries_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """Generate focused research queries based on topic and document type."""
    logger.info(f"[DocWorkflow] Generating research queries for '{state['topic']}'")

    db = SessionLocal()
    try:
        config_manager = CascadingConfigManager()
        settings = config_manager.get_all_settings_for_ecosystem(state["ecosystem_id"])

        llm_model = settings.get("capability_models", {}).get("text_generation")
        if not llm_model or ":" not in llm_model:
            state["error"] = "No text generation model configured"
            return state

        from modules.services.model_name_parser import ModelNameParser
        provider, model = ModelNameParser.parse_provider_model(llm_model)
        llm_client = get_llm_client(provider, settings, state["ecosystem_id"])

        template = DOCUMENT_TEMPLATES.get(state["document_type"], DOCUMENT_TEMPLATES["article"])

        prompt = f"""You are a research strategist. Generate 3-5 focused research queries to gather information for this document:

**Document Type**: {state['document_type']}
**Topic**: {state['topic']}
**Target Audience**: {state['target_audience']}
**Document Structure**: {', '.join(template['sections'])}

Generate research queries that will:
1. Establish foundational knowledge about the topic
2. Find recent developments or current state
3. Gather supporting evidence, examples, or data
4. Identify expert perspectives or authoritative sources
5. Find relevant context for the target audience

Return as JSON array of query strings:
["query 1", "query 2", "query 3", ...]

Respond ONLY with the JSON array."""

        response = llm_client.generate(
            prompt=prompt,
            model=model,
            temperature=0.5,
            max_tokens=500
        )

        # Parse queries
        try:
            if "```" in response:
                json_str = response.split("```")[1].replace("json", "").strip()
            else:
                json_str = response.strip()
            queries = json.loads(json_str)
        except json.JSONDecodeError:
            # Fallback: generate basic queries
            queries = [
                f"What is {state['topic']}?",
                f"{state['topic']} best practices",
                f"{state['topic']} examples and case studies",
                f"Recent developments in {state['topic']}"
            ]

        state["research_queries"] = queries[:5]  # Limit to 5 queries
        logger.info(f"[DocWorkflow] Generated {len(state['research_queries'])} research queries")

        return state

    except Exception as e:
        logger.error(f"[DocWorkflow] Research query generation failed: {e}", exc_info=True)
        # Non-fatal: continue with basic queries
        state["research_queries"] = [
            f"{state['topic']} overview",
            f"{state['topic']} for {state['target_audience']}"
        ]
        return state
    finally:
        db.close()


def conduct_research_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """
    Conduct research using RAG, web search, and memory.

    Integration points:
    - RAG: Uses ecosystem vector collections via content_vector_service
    - Web: Uses Tavily search via search MCP tools
    - Memory: Queries agent memories for past insights

    Uses authoring_config from state for research parameters.
    """
    logger.info(f"[DocWorkflow] Conducting research with {len(state.get('research_queries', []))} queries")

    db = SessionLocal()
    citations = []
    research_results = {
        "rag_results": [],
        "web_results": [],
        "memory_results": []
    }

    # Get research config from authoring_config
    authoring_config = state.get("authoring_config", {})
    research_config = authoring_config.get("research", {})
    research_enabled = research_config.get("enabled", True)
    max_rag_results = research_config.get("max_rag_results", 10)
    max_web_results = research_config.get("max_web_results", 5)
    max_memory_results = research_config.get("max_memory_results", 5)
    min_relevance_score = research_config.get("min_relevance_score", 0.6)
    web_search_enabled = research_config.get("web_search_enabled", True)
    memory_query_enabled = research_config.get("memory_query_enabled", True)

    if not research_enabled:
        logger.info("[DocWorkflow] Research disabled by config, skipping")
        return {
            **state,
            "research_complete": True,
            "citations": [],
            "research_results": research_results,
            "research_summary": ""
        }

    try:
        ecosystem_id = state["ecosystem_id"]
        agent_id = state["agent_id"]
        queries = state.get("research_queries", [state["topic"]])

        # 1. RAG Search (ecosystem documents)
        try:
            from modules.services.content_vector_service import ContentVectorService
            vector_service = ContentVectorService(db, ecosystem_id)

            # Limit queries but use config for results per query
            rag_queries = queries[:3]
            results_per_query = max(1, max_rag_results // len(rag_queries)) if rag_queries else max_rag_results

            for query in rag_queries:
                try:
                    results = vector_service.search_content(
                        query=query,
                        top_k=results_per_query,
                        include_metadata=True
                    )

                    for result in results:
                        score = result.get("score", 0.0)
                        if score >= min_relevance_score:
                            citation = SourceCitation(
                                source_type="rag",
                                title=result.get("title", result.get("filename", "Internal Document")),
                                url_or_id=str(result.get("content_id", result.get("id", ""))),
                                excerpt=result.get("content", "")[:500],
                                relevance_score=score,
                                retrieved_at=datetime.now(timezone.utc).isoformat(),
                                metadata={"query": query, "collection": result.get("collection_name")}
                            )
                            citations.append(citation.to_dict())
                            research_results["rag_results"].append({
                                "query": query,
                                "content": result.get("content", ""),
                                "source": citation.title,
                                "score": score
                            })
                except Exception as e:
                    logger.warning(f"[DocWorkflow] RAG search failed for query '{query}': {e}")

        except ImportError:
            logger.warning("[DocWorkflow] ContentVectorService not available, skipping RAG")
        except Exception as e:
            logger.warning(f"[DocWorkflow] RAG search setup failed: {e}")

        # 2. Web Search (Tavily) - only if enabled in config
        if web_search_enabled:
            try:
                from modules.providers.search.tavily import TavilySearchProvider

                # Get Tavily API key from config
                config_manager = CascadingConfigManager()
                settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)

                tavily_key = settings.get("api_keys", {}).get("tavily")
                if tavily_key:
                    tavily = TavilySearchProvider(api_key=tavily_key)

                    # Limit queries but use config for results per query
                    web_queries = queries[:2]
                    results_per_query = max(1, max_web_results // len(web_queries)) if web_queries else max_web_results

                    for query in web_queries:
                        try:
                            web_results = tavily.search(query, max_results=results_per_query)

                            for result in web_results:
                                score = result.get("score", 0.5)
                                if score >= min_relevance_score:
                                    citation = SourceCitation(
                                        source_type="web",
                                        title=result.get("title", "Web Source"),
                                        url_or_id=result.get("url", ""),
                                        excerpt=result.get("content", result.get("snippet", ""))[:500],
                                        relevance_score=score,
                                        retrieved_at=datetime.now(timezone.utc).isoformat(),
                                        metadata={"query": query, "domain": result.get("domain", "")}
                                    )
                                    citations.append(citation.to_dict())
                                    research_results["web_results"].append({
                                        "query": query,
                                        "content": result.get("content", result.get("snippet", "")),
                                        "source": citation.title,
                                        "url": result.get("url", "")
                                    })
                        except Exception as e:
                            logger.warning(f"[DocWorkflow] Web search failed for query '{query}': {e}")
                else:
                    logger.info("[DocWorkflow] No Tavily API key, skipping web search")

            except ImportError:
                logger.warning("[DocWorkflow] Tavily provider not available, skipping web search")
            except Exception as e:
                logger.warning(f"[DocWorkflow] Web search setup failed: {e}")
        else:
            logger.info("[DocWorkflow] Web search disabled by config")

        # 3. Memory Query (agent memories) - only if enabled in config
        if memory_query_enabled:
            try:
                from modules.conversations.memory_store import MemoryStore
                memory_store = MemoryStore(db)

                # Limit queries but use config for results per query
                memory_queries = queries[:2]
                results_per_query = max(1, max_memory_results // len(memory_queries)) if memory_queries else max_memory_results

                for query in memory_queries:
                    try:
                        memories = memory_store.search(
                            ecosystem_id=ecosystem_id,
                            entity_type="agent",
                            entity_id=agent_id,
                            query=query,
                            top_k=results_per_query
                        )

                        for memory in memories:
                            score = memory.get("score", 0.5)
                            if score >= min_relevance_score:
                                citation = SourceCitation(
                                    source_type="memory",
                                    title=f"Agent Memory: {memory.get('category', 'insight')}",
                                    url_or_id=str(memory.get("id", "")),
                                    excerpt=memory.get("content", "")[:500],
                                    relevance_score=score,
                                    retrieved_at=datetime.now(timezone.utc).isoformat(),
                                    metadata={"query": query, "category": memory.get("category")}
                                )
                                citations.append(citation.to_dict())
                                research_results["memory_results"].append({
                                    "query": query,
                                    "content": memory.get("content", ""),
                                    "category": memory.get("category", "")
                                })
                    except Exception as e:
                        logger.warning(f"[DocWorkflow] Memory search failed for query '{query}': {e}")

            except ImportError:
                logger.warning("[DocWorkflow] MemoryStore not available, skipping memory search")
            except Exception as e:
                logger.warning(f"[DocWorkflow] Memory search setup failed: {e}")
        else:
            logger.info("[DocWorkflow] Memory query disabled by config")

        state["citations"] = citations
        state["research_results"] = research_results
        state["research_complete"] = True

        logger.info(
            f"[DocWorkflow] Research complete: {len(research_results['rag_results'])} RAG, "
            f"{len(research_results['web_results'])} web, {len(research_results['memory_results'])} memory"
        )

        return state

    except Exception as e:
        logger.error(f"[DocWorkflow] Research phase failed: {e}", exc_info=True)
        state["research_results"] = {"rag_results": [], "web_results": [], "memory_results": []}
        state["citations"] = []
        state["research_complete"] = True  # Continue anyway
        return state
    finally:
        db.close()


def synthesize_research_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """Synthesize research findings into a coherent summary for outline generation."""
    logger.info("[DocWorkflow] Synthesizing research findings")

    research_results = state.get("research_results", {})
    citations = state.get("citations", [])

    if not any([
        research_results.get("rag_results"),
        research_results.get("web_results"),
        research_results.get("memory_results")
    ]):
        state["research_summary"] = "No research sources found. Proceeding with general knowledge."
        return state

    db = SessionLocal()
    try:
        config_manager = CascadingConfigManager()
        settings = config_manager.get_all_settings_for_ecosystem(state["ecosystem_id"])

        llm_model = settings.get("capability_models", {}).get("text_generation")
        if not llm_model or ":" not in llm_model:
            state["error"] = "No text generation model configured"
            return state

        from modules.services.model_name_parser import ModelNameParser
        provider, model = ModelNameParser.parse_provider_model(llm_model)
        llm_client = get_llm_client(provider, settings, state["ecosystem_id"])

        # Compile research excerpts
        excerpts = []
        for result in research_results.get("rag_results", [])[:5]:
            excerpts.append(f"[Internal Doc] {result.get('content', '')[:300]}")
        for result in research_results.get("web_results", [])[:5]:
            excerpts.append(f"[Web: {result.get('source', 'Unknown')}] {result.get('content', '')[:300]}")
        for result in research_results.get("memory_results", [])[:3]:
            excerpts.append(f"[Memory] {result.get('content', '')[:200]}")

        prompt = f"""Synthesize the following research findings into a coherent summary for a {state['document_type']} about "{state['topic']}":

**Target Audience**: {state['target_audience']}

**Research Findings**:
{chr(10).join(excerpts)}

**Number of Sources**: {len(citations)} total

Provide a synthesis (200-400 words) that:
1. Identifies the key themes and patterns across sources
2. Notes any conflicting information or gaps
3. Highlights the most relevant points for the target audience
4. Suggests what angles to emphasize in the document

Write the synthesis directly (no JSON needed)."""

        response = llm_client.generate(
            prompt=prompt,
            model=model,
            temperature=0.5,
            max_tokens=800
        )

        state["research_summary"] = response.strip()
        logger.info(f"[DocWorkflow] Research synthesis complete ({len(state['research_summary'])} chars)")

        return state

    except Exception as e:
        logger.error(f"[DocWorkflow] Research synthesis failed: {e}", exc_info=True)
        state["research_summary"] = "Research synthesis failed. Proceeding with available sources."
        return state
    finally:
        db.close()


# =============================================================================
# OUTLINE GENERATION (with research context)
# =============================================================================

def generate_outline_with_research_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """Generate document outline informed by research and style profile."""
    logger.info(f"[DocWorkflow] Generating outline for {state['document_type']} with style '{state.get('style_profile', 'professional')}'")

    db = SessionLocal()
    try:
        config_manager = CascadingConfigManager()
        settings = config_manager.get_all_settings_for_ecosystem(state["ecosystem_id"])

        llm_model = settings.get("capability_models", {}).get("text_generation")
        if not llm_model or ":" not in llm_model:
            state["error"] = "No text generation model configured"
            return state

        from modules.services.model_name_parser import ModelNameParser
        provider, model = ModelNameParser.parse_provider_model(llm_model)
        llm_client = get_llm_client(provider, settings, state["ecosystem_id"])

        # Get template and style
        template = DOCUMENT_TEMPLATES.get(state["document_type"], DOCUMENT_TEMPLATES["article"])
        style_name = state.get("style_profile") or template.get("style_default", "professional")
        style = STYLE_PROFILES.get(style_name, STYLE_PROFILES["professional"])

        # Build research context
        research_context = state.get("research_summary", "")
        citation_list = ""
        if state.get("citations"):
            citation_list = "\n".join([
                f"- [{c['source_type'].upper()}] {c['title']}"
                for c in state["citations"][:10]
            ])

        prompt = f"""You are an expert content strategist. Create a detailed outline for a {state['document_type']} on this topic:

**Topic**: {state['topic']}
**Target Audience**: {state['target_audience']}
**Target Length**: {state['length_target']} words
**Writing Style**: {style_name}

**Document Template Sections**: {', '.join(template['sections'])}
**Template Guidance**: {template['guidance']}

**Style Requirements**:
{style['guidance']}

**Research Summary**:
{research_context if research_context else "No research available - use general knowledge."}

**Available Sources for Citation**:
{citation_list if citation_list else "No sources available."}

Create a structured outline that:
1. Follows the template sections as a guide (adapt as needed)
2. Incorporates insights from the research summary
3. Notes where citations should be used (reference source titles)
4. Matches the specified writing style

Format your response as valid JSON:
{{
  "title": "Compelling Title Here",
  "sections": [
    {{
      "name": "Section Name",
      "purpose": "What this section achieves",
      "key_points": ["Point 1", "Point 2"],
      "suggested_citations": ["Source Title 1"]
    }}
  ]
}}

Respond ONLY with the JSON."""

        response = llm_client.generate(
            prompt=prompt,
            model=model,
            temperature=0.7,
            max_tokens=2000
        )

        # Parse outline
        outline_data = None
        try:
            if "```json" in response:
                json_start = response.find("```json") + 7
                json_end = response.find("```", json_start)
                json_str = response[json_start:json_end].strip()
                outline_data = json.loads(json_str)
            elif "```" in response:
                json_start = response.find("```") + 3
                json_end = response.find("```", json_start)
                json_str = response[json_start:json_end].strip()
                outline_data = json.loads(json_str)
            else:
                outline_data = json.loads(response.strip())

            state["outline"] = outline_data.get("sections", [])
            if "title" in outline_data and outline_data["title"]:
                state["topic"] = outline_data["title"]

        except json.JSONDecodeError as e:
            logger.warning(f"[DocWorkflow] Failed to parse JSON outline: {e}")
            state["outline"] = _parse_text_outline(response, state["length_target"], template)

        if not state["outline"]:
            state["error"] = "Failed to generate valid outline structure"
            return state

        state["outline_revision_count"] = 0

        # Check if approval required
        if state.get("require_outline_approval"):
            state["outline_approved"] = False
            logger.info("[DocWorkflow] Outline requires approval - pausing workflow")
        else:
            state["outline_approved"] = True
            logger.info(f"[DocWorkflow] Generated outline with {len(state['outline'])} sections (auto-approved)")

        return state

    except Exception as e:
        logger.error(f"[DocWorkflow] Outline generation failed: {e}", exc_info=True)
        state["error"] = f"Failed to generate outline: {str(e)}"
        return state
    finally:
        db.close()


# =============================================================================
# SECTION EXPANSION (with citations)
# =============================================================================

def expand_section_with_citations_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """Expand current section with research context and citations."""
    logger.info(f"[DocWorkflow] Expanding section {state['current_section_index'] + 1} of {len(state['outline'])}")

    if state["current_section_index"] >= len(state["outline"]):
        return state

    db = SessionLocal()
    try:
        config_manager = CascadingConfigManager()
        settings = config_manager.get_all_settings_for_ecosystem(state["ecosystem_id"])

        llm_model = settings.get("capability_models", {}).get("text_generation")
        if not llm_model or ":" not in llm_model:
            state["error"] = "Text generation model not configured"
            return state

        from modules.services.model_name_parser import ModelNameParser
        provider, model = ModelNameParser.parse_provider_model(llm_model)
        llm_client = get_llm_client(provider, settings, state["ecosystem_id"])

        # Get current section
        section = state["outline"][state["current_section_index"]]
        section_name = section.get("name", f"Section {state['current_section_index'] + 1}")
        key_points = section.get("key_points", [])
        section_purpose = section.get("purpose", "")
        suggested_citations = section.get("suggested_citations", [])

        # Get style
        style_name = state.get("style_profile", "professional")
        style = STYLE_PROFILES.get(style_name, STYLE_PROFILES["professional"])

        # Calculate target words
        total_sections = len(state["outline"])
        words_per_section = state["length_target"] // total_sections

        # Build context from research
        relevant_research = ""
        if state.get("research_results"):
            all_results = (
                state["research_results"].get("rag_results", []) +
                state["research_results"].get("web_results", []) +
                state["research_results"].get("memory_results", [])
            )
            for result in all_results[:5]:
                content_preview = result.get("content", "")[:200]
                source = result.get("source", "Unknown")
                relevant_research += f"\n[{source}]: {content_preview}..."

        # Build citation guidance
        citation_guidance = ""
        if suggested_citations and state.get("citations"):
            citation_map = {c["title"]: c for c in state["citations"]}
            for title in suggested_citations:
                if title in citation_map:
                    c = citation_map[title]
                    citation_guidance += f"\n- [{c['title']}]: {c['excerpt'][:150]}..."

        # Previous sections context
        previous_context = ""
        if state["sections"]:
            for prev_name, prev_content in list(state["sections"].items())[-2:]:
                preview = prev_content[:200] + "..." if len(prev_content) > 200 else prev_content
                previous_context += f"\n**{prev_name}**: {preview}\n"

        prompt = f"""You are writing the "{section_name}" section for a {state['document_type']} about:

**Topic**: {state['topic']}
**Target Audience**: {state['target_audience']}
**Section Purpose**: {section_purpose}
**Target Length**: {words_per_section} words

**Writing Style**: {style_name}
{style['guidance']}

**Key Points to Cover**:
{chr(10).join(f"- {point}" for point in key_points)}

**Research Context (use for accuracy and citations)**:
{relevant_research if relevant_research else "No specific research for this section."}

**Sources to Cite (use [Source Title] format)**:
{citation_guidance if citation_guidance else "No specific citations suggested."}

**Previously Written Sections**:
{previous_context if previous_context else "This is the first section."}

Write the section content now. Guidelines:
- Use markdown format, starting with ## {section_name}
- Match the specified writing style
- Include citations where appropriate using [Source Title] format
- Cover all key points naturally
- Target approximately {words_per_section} words"""

        response = llm_client.generate(
            prompt=prompt,
            model=model,
            temperature=0.8,
            max_tokens=min(4000, words_per_section * 2)
        )

        section_content = response.strip()
        if not section_content.startswith("#"):
            section_content = f"## {section_name}\n\n{section_content}"

        state["sections"][section_name] = section_content
        state["sections_completed"].append(section_name)
        state["current_section_index"] += 1

        word_count = len(section_content.split())
        logger.info(f"[DocWorkflow] Expanded section '{section_name}': {word_count} words")

        return state

    except Exception as e:
        logger.error(f"[DocWorkflow] Section expansion failed: {e}", exc_info=True)
        state["error"] = f"Failed to expand section: {str(e)}"
        return state
    finally:
        db.close()


# =============================================================================
# POLISH AND QUALITY
# =============================================================================

def polish_with_style_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """Polish draft with style consistency checks."""
    logger.info("[DocWorkflow] Polishing draft with style consistency")

    if not state.get("draft"):
        sections_text = "\n\n".join(content for content in state["sections"].values())
        state["draft"] = f"# {state['topic']}\n\n{sections_text}"

    db = SessionLocal()
    try:
        config_manager = CascadingConfigManager()
        settings = config_manager.get_all_settings_for_ecosystem(state["ecosystem_id"])

        llm_model = settings.get("capability_models", {}).get("text_generation")
        if not llm_model or ":" not in llm_model:
            state["error"] = "Text generation model not configured"
            return state

        from modules.services.model_name_parser import ModelNameParser
        provider, model = ModelNameParser.parse_provider_model(llm_model)
        llm_client = get_llm_client(provider, settings, state["ecosystem_id"])

        style_name = state.get("style_profile", "professional")
        style = STYLE_PROFILES.get(style_name, STYLE_PROFILES["professional"])

        current_word_count = len(state["draft"].split())

        prompt = f"""You are an expert editor. Review and polish this {state['document_type']}:

{state['draft']}

**Target Audience**: {state['target_audience']}
**Target Length**: {state['length_target']} words (current: {current_word_count})
**Required Style**: {style_name}

**Style Checklist**:
- Tone: {style['tone']}
- Voice: {style['voice']}
- Citations: {style['citations']}
- Vocabulary: {style['vocabulary']}

**Your tasks**:
1. Ensure consistent {style_name} style throughout
2. Verify all citations are properly formatted [Source Title]
3. Smooth transitions between sections
4. Fix grammar and spelling
5. Adjust length toward target (±10%)
6. Strengthen introduction and conclusion

Return the polished version in markdown format. Preserve all citations."""

        response = llm_client.generate(
            prompt=prompt,
            model=model,
            temperature=0.5,
            max_tokens=state["length_target"] * 2
        )

        state["draft"] = response.strip()
        state["word_count"] = len(state["draft"].split())

        logger.info(f"[DocWorkflow] Draft polished: {state['word_count']} words")
        return state

    except Exception as e:
        logger.error(f"[DocWorkflow] Polish failed: {e}", exc_info=True)
        state["error"] = f"Failed to polish draft: {str(e)}"
        return state
    finally:
        db.close()


def quality_check_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """Quality checks including citation verification."""
    logger.info("[DocWorkflow] Performing quality checks")

    try:
        draft = state["draft"]
        word_count = len(draft.split())
        target = state["length_target"]

        issues = []
        score = 100

        # Length check (within 20%)
        length_diff = abs(word_count - target)
        if length_diff > target * 0.2:
            issues.append(f"Length mismatch: {word_count} words vs {target} target")
            score -= 10

        # Structure check
        if not draft.startswith("#"):
            issues.append("Missing title heading")
            score -= 5

        section_count = draft.count("##")
        if section_count < 2:
            issues.append(f"Insufficient sections ({section_count}, expected >= 2)")
            score -= 10

        # Citation check
        citation_count = draft.count("[") - draft.count("](")  # Exclude markdown links
        available_citations = len(state.get("citations", []))
        if available_citations > 0 and citation_count == 0:
            issues.append("No citations used despite available sources")
            score -= 15
        elif citation_count > 0:
            score += 5  # Bonus for using citations

        # Readability check
        sentences = draft.count(".") + draft.count("!") + draft.count("?")
        if sentences > 0:
            avg_words = word_count / sentences
            if avg_words > 35:
                issues.append(f"Sentences too long (avg {avg_words:.1f} words)")
                score -= 5

        # Style consistency check (basic)
        style_name = state.get("style_profile", "professional")
        if style_name == "academic" and "I " in draft[:500]:
            issues.append("Academic style should avoid first person")
            score -= 5
        if style_name == "casual" and draft[:500].count("I ") == 0:
            issues.append("Casual style could use more first person voice")
            score -= 3

        score = max(0, min(100, score))

        state["quality_score"] = score
        state["quality_issues"] = issues

        # Extract citations used
        import re
        citation_pattern = r'\[([^\]]+)\](?!\()'
        used_citations = re.findall(citation_pattern, draft)
        state["citations_used"] = [
            c for c in state.get("citations", [])
            if c["title"] in used_citations
        ]

        logger.info(f"[DocWorkflow] Quality check: score={score}/100, issues={len(issues)}, citations_used={len(state['citations_used'])}")

        return state

    except Exception as e:
        logger.error(f"[DocWorkflow] Quality check failed: {e}", exc_info=True)
        state["error"] = f"Quality check failed: {str(e)}"
        return state


# =============================================================================
# SAVE AND VECTORIZE
# =============================================================================

async def save_and_vectorize_node(state: DocumentAuthoringState) -> DocumentAuthoringState:
    """Save document with citations metadata and trigger vectorization."""
    logger.info("[DocWorkflow] Saving document with enhanced metadata")

    from modules.services.file_storage_service import FileStorageService
    from modules.services.rag_task_service import RAGTaskService
    from modules.models import EcosystemVectorCollection, Agent
    import io

    db = SessionLocal()
    try:
        # Get or create agent-specific collection
        collection = db.query(EcosystemVectorCollection).filter(
            EcosystemVectorCollection.agent_id == state["agent_id"],
            EcosystemVectorCollection.is_agent_specific == True,
            EcosystemVectorCollection.ecosystem_id == state["ecosystem_id"],
        ).first()

        if not collection:
            agent = db.query(Agent).filter(Agent.id == state["agent_id"]).first()
            if not agent:
                state["error"] = f"Agent {state['agent_id']} not found"
                return state

            collection_name = f"{agent.name.lower().replace(' ', '_')}_authored_documents"
            collection = EcosystemVectorCollection(
                ecosystem_id=state["ecosystem_id"],
                collection_name=collection_name,
                description=f"Documents authored by {agent.name}",
                agent_id=state["agent_id"],
                is_agent_specific=True,
                settings={
                    "auto_vectorize": True,
                    "chunk_strategy": "semantic",
                    "purpose": "agent_knowledge_base",
                },
            )
            db.add(collection)
            db.commit()
            db.refresh(collection)

        state["vector_collection_id"] = collection.id

        # Save to storage
        storage_service = FileStorageService(db, state["ecosystem_id"])

        document_content = state.get("final_document") or state["draft"]

        # Append citations section if we have used citations
        if state.get("citations_used"):
            citations_section = "\n\n---\n\n## Sources\n\n"
            for c in state["citations_used"]:
                if c["source_type"] == "web" and c.get("url_or_id"):
                    citations_section += f"- [{c['title']}]({c['url_or_id']})\n"
                else:
                    citations_section += f"- {c['title']} ({c['source_type']})\n"
            document_content += citations_section

        content_io = io.BytesIO(document_content.encode("utf-8"))

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        clean_topic = "".join(
            c if c.isalnum() or c in (" ", "_", "-") else "_"
            for c in state["topic"]
        )[:30].replace(" ", "_").lower()
        filename = f"{state['document_type']}_{clean_topic}_{timestamp}.md"

        upload_result = await storage_service.upload_file(
            file_obj=content_io,
            filename=filename,
            content_type="text/markdown",
            agent_id=state["agent_id"],
            kind="agent_authored_document",
            file_metadata={
                "document_type": state["document_type"],
                "topic": state["topic"],
                "target_audience": state["target_audience"],
                "style_profile": state.get("style_profile", "professional"),
                "word_count": state.get("word_count"),
                "quality_score": state.get("quality_score"),
                "quality_issues": state.get("quality_issues"),
                "citations_count": len(state.get("citations_used", [])),
                "research_sources_count": len(state.get("citations", [])),
                "created_by": "agent",
                "workflow": "document_authoring",
                "collection_id": collection.id,
                "sections_count": len(state.get("sections") or {}),
            },
        )

        if not upload_result.get("success"):
            state["error"] = f"File upload failed: {upload_result.get('error', 'Unknown')}"
            return state

        file_record = upload_result["file_record"]
        state["file_id"] = file_record.id
        state["storage_location"] = file_record.canonical_key
        state["final_document"] = document_content

        # =================================================================
        # Post-processing: Extract embeds, headings, content stats
        # =================================================================
        try:
            from modules.services.content_extraction_service import ContentExtractionService

            extraction_service = ContentExtractionService(db, state["ecosystem_id"])

            # Run extraction on the markdown content
            embed_urls = []
            content_structure = {}
            content_stats = {}

            if hasattr(extraction_service, '_extract_embed_urls'):
                embed_urls = await extraction_service._extract_embed_urls(document_content)

            if hasattr(extraction_service, '_extract_headings'):
                content_structure = await extraction_service._extract_headings(document_content)

            if hasattr(extraction_service, '_calculate_content_stats'):
                content_stats = await extraction_service._calculate_content_stats(document_content)

            # Queue post-processing task if we have anything to process
            if embed_urls or content_structure.get('headings') or content_stats:
                from modules.tasks.content_post_processing_tasks import process_content_metadata

                process_content_metadata.delay(
                    file_id=file_record.id,
                    ecosystem_id=state["ecosystem_id"],
                    embed_urls=embed_urls,
                    content_structure=content_structure,
                    content_stats=content_stats,
                )
                logger.info(
                    f"[DocWorkflow] Queued post-processing for document {file_record.id}: "
                    f"{len(embed_urls)} embeds, {len(content_structure.get('headings', []))} headings"
                )
        except Exception as e:
            # Log but don't fail the save operation
            logger.warning(f"[DocWorkflow] Failed to queue post-processing: {e}")

        # Create RAG task
        rag_service = RAGTaskService(db, state["ecosystem_id"])
        rag_service.create_document_processing_task(
            content_id=file_record.id,
            chunking_strategy="semantic",
            created_by_agent_id=state["agent_id"],
            priority="normal",
        )

        logger.info(f"[DocWorkflow] Document saved: id={file_record.id}, citations={len(state.get('citations_used', []))}")

        return state

    except Exception as e:
        logger.error(f"[DocWorkflow] Save failed: {e}", exc_info=True)
        state["error"] = f"Failed to save document: {str(e)}"
        return state
    finally:
        db.close()


# =============================================================================
# ROUTING FUNCTIONS
# =============================================================================

def route_after_research(state: DocumentAuthoringState) -> str:
    if state.get("error"):
        return "end"
    return "outline"


def route_after_outline(state: DocumentAuthoringState) -> str:
    if state.get("error"):
        return "end"
    if state.get("require_outline_approval") and not state.get("outline_approved"):
        return "await_approval"  # Would need external trigger
    if state.get("outline_approved"):
        return "expand"
    return "retry"


def route_after_expansion(state: DocumentAuthoringState) -> str:
    if state.get("error"):
        return "end"
    if state["current_section_index"] < len(state["outline"]):
        return "continue"
    return "polish"


def route_after_quality(state: DocumentAuthoringState) -> str:
    if state.get("error"):
        return "end"
    if state["quality_score"] >= 70 or state["revision_count"] >= 2:
        return "save"
    state["revision_count"] = state.get("revision_count", 0) + 1
    return "revise"


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def _parse_text_outline(text: str, length_target: int, template: Dict) -> List[Dict]:
    """Parse text outline with template awareness."""
    sections = []
    lines = text.strip().split("\n")

    current_section = None
    for line in lines:
        line = line.strip()
        if not line:
            continue

        if (line[0].isdigit() and "." in line[:5]) or \
           line.startswith("##") or line.startswith("**"):
            if current_section:
                sections.append(current_section)
            section_name = line.lstrip("#*-0123456789. ").rstrip("*:")
            current_section = {
                "name": section_name,
                "purpose": f"Cover {section_name.lower()}",
                "key_points": [],
                "suggested_citations": []
            }
        elif current_section and (line.startswith("-") or line.startswith("•")):
            point = line.lstrip("-•* ").strip()
            if point:
                current_section["key_points"].append(point)

    if current_section:
        sections.append(current_section)

    if not sections:
        # Use template sections as fallback
        for section_name in template.get("sections", ["Introduction", "Body", "Conclusion"]):
            sections.append({
                "name": section_name.replace("_", " ").title(),
                "purpose": f"Cover {section_name.replace('_', ' ')}",
                "key_points": [],
                "suggested_citations": []
            })

    return sections


# =============================================================================
# WORKFLOW CREATION
# =============================================================================

def create_document_authoring_workflow() -> StateGraph:
    """Create document authoring workflow with research and citations."""
    logger.info("[DocWorkflow] Creating workflow graph")

    graph = StateGraph(DocumentAuthoringState)

    # Research phase nodes
    graph.add_node("generate_queries", generate_research_queries_node)
    graph.add_node("conduct_research", conduct_research_node)
    graph.add_node("synthesize_research", synthesize_research_node)

    # Authoring nodes
    graph.add_node("generate_outline", generate_outline_with_research_node)
    graph.add_node("expand_section", expand_section_with_citations_node)
    graph.add_node("polish_draft", polish_with_style_node)
    graph.add_node("quality_check", quality_check_node)
    graph.add_node("save_and_vectorize", save_and_vectorize_node)

    # Research phase edges
    graph.add_edge("generate_queries", "conduct_research")
    graph.add_edge("conduct_research", "synthesize_research")
    graph.add_conditional_edges(
        "synthesize_research",
        route_after_research,
        {"outline": "generate_outline", "end": END}
    )

    # Outline to expansion
    graph.add_conditional_edges(
        "generate_outline",
        route_after_outline,
        {"expand": "expand_section", "retry": "generate_outline", "end": END}
    )

    # Section expansion loop
    graph.add_conditional_edges(
        "expand_section",
        route_after_expansion,
        {"continue": "expand_section", "polish": "polish_draft", "end": END}
    )

    # Polish and quality
    graph.add_edge("polish_draft", "quality_check")
    graph.add_conditional_edges(
        "quality_check",
        route_after_quality,
        {"save": "save_and_vectorize", "revise": "polish_draft", "end": END}
    )

    # Final
    graph.add_edge("save_and_vectorize", END)

    # Entry point
    graph.set_entry_point("generate_queries")

    logger.info("[DocWorkflow] Workflow graph created")
    return graph


def run_document_authoring_workflow(
    document_type: str,
    topic: str,
    target_audience: str,
    length_target: int,
    agent_id: int,
    ecosystem_id: int,
    style_profile: str = None,
    require_outline_approval: bool = False,
    require_draft_review: bool = False
) -> Dict[str, Any]:
    """
    Run the document authoring workflow.

    Args:
        document_type: Type of document (see DOCUMENT_TEMPLATES keys)
        topic: Main topic or title
        target_audience: Who the document is for
        length_target: Target word count
        agent_id: Agent ID creating the document
        ecosystem_id: Ecosystem context
        style_profile: Writing style (academic, technical, casual, journalistic, professional)
        require_outline_approval: Pause for human approval of outline
        require_draft_review: Pause for human review of draft

    Returns:
        Dict with document details and metadata
    """
    # Load authoring config from cascading config
    authoring_config = {}
    try:
        db = SessionLocal()
        try:
            config_mgr = CascadingConfigManager(db)
            authoring_config = config_mgr.get_config(
                ecosystem_id=ecosystem_id,
                config_key="authoring_config",
                default={}
            )
            logger.debug(f"[DocWorkflow] Loaded authoring_config: {authoring_config}")
        finally:
            db.close()
    except Exception as e:
        logger.warning(f"[DocWorkflow] Failed to load authoring_config: {e}")

    # Validate document type
    if document_type not in DOCUMENT_TEMPLATES:
        return {
            "error": f"Invalid document_type '{document_type}'",
            "valid_types": list(DOCUMENT_TEMPLATES.keys())
        }

    template = DOCUMENT_TEMPLATES[document_type]

    # Determine style profile (priority: explicit param > config doc type style > template default > config default)
    if not style_profile:
        # Check config for document type specific style
        doc_type_styles = authoring_config.get("document_type_styles", {})
        if document_type in doc_type_styles:
            style_profile = doc_type_styles[document_type]
        else:
            # Fall back to template default, then config default
            style_profile = template.get("style_default") or authoring_config.get("default_style_profile", "professional")

    # Validate style
    if style_profile not in STYLE_PROFILES:
        style_profile = authoring_config.get("default_style_profile", "professional")

    # Initialize state
    initial_state: DocumentAuthoringState = {
        "document_type": document_type,
        "topic": topic,
        "target_audience": target_audience,
        "length_target": length_target or template.get("default_length", 1000),
        "agent_id": agent_id,
        "ecosystem_id": ecosystem_id,
        "style_profile": style_profile,
        "custom_style_guidance": None,
        "template_override": None,
        "authoring_config": authoring_config,
        "research_queries": [],
        "research_results": {},
        "citations": [],
        "research_summary": "",
        "research_complete": False,
        "require_outline_approval": require_outline_approval,
        "outline_feedback": None,
        "require_draft_review": require_draft_review,
        "draft_feedback": None,
        "outline": None,
        "outline_approved": False,
        "outline_revision_count": 0,
        "sections": {},
        "current_section_index": 0,
        "sections_completed": [],
        "draft": "",
        "quality_score": 0,
        "quality_issues": [],
        "revision_count": 0,
        "final_document": "",
        "file_id": None,
        "vector_collection_id": None,
        "storage_location": None,
        "word_count": 0,
        "citations_used": [],
        "error": None,
        "retry_count": 0,
    }

    try:
        workflow = create_document_authoring_workflow()
        compiled = workflow.compile()

        import asyncio
        import concurrent.futures

        def _run_in_new_loop(coro):
            """Run a coroutine in a fresh event loop (thread-safe)."""
            loop = asyncio.new_event_loop()
            try:
                asyncio.set_event_loop(loop)
                return loop.run_until_complete(coro)
            finally:
                try:
                    # Clean up pending tasks
                    pending = asyncio.all_tasks(loop)
                    for task in pending:
                        task.cancel()
                    if pending:
                        loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                    loop.run_until_complete(loop.shutdown_asyncgens())
                finally:
                    asyncio.set_event_loop(None)
                    loop.close()

        # Check if we're already in an async context
        try:
            running_loop = asyncio.get_running_loop()
            has_running_loop = True
        except RuntimeError:
            has_running_loop = False

        if not has_running_loop:
            # No running loop - safe to use asyncio.run()
            final_state = _run_in_new_loop(compiled.ainvoke(initial_state))
        else:
            # Running loop exists - execute in a separate thread to avoid
            # nested event loop issues. This is the safest approach.
            with concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="doc_workflow_") as executor:
                future = executor.submit(_run_in_new_loop, compiled.ainvoke(initial_state))
                # 10 minute timeout for document workflows (can be long-running)
                final_state = future.result(timeout=600)

        if final_state.get("error"):
            return {
                "error": final_state["error"],
                "document_type": document_type,
                "topic": topic
            }

        return {
            "document_type": final_state.get("document_type"),
            "topic": final_state.get("topic"),
            "style_profile": final_state.get("style_profile"),
            "word_count": final_state.get("word_count", 0),
            "quality_score": final_state.get("quality_score", 0),
            "quality_issues": final_state.get("quality_issues", []),
            "sections_count": len(final_state.get("sections", {})),
            "file_id": final_state.get("file_id"),
            "storage_location": final_state.get("storage_location"),
            "vector_collection_id": final_state.get("vector_collection_id"),
            "citations_count": len(final_state.get("citations_used", [])),
            "research_sources_count": len(final_state.get("citations", [])),
            "citations": final_state.get("citations_used", []),
            "research_summary": final_state.get("research_summary"),
        }

    except Exception as e:
        logger.error(f"[DocWorkflow] Workflow execution failed: {e}", exc_info=True)
        return {
            "error": str(e),
            "document_type": document_type,
            "topic": topic
        }


# Export for MCP tool
__all__ = [
    "DocumentAuthoringState",
    "STYLE_PROFILES",
    "DOCUMENT_TEMPLATES",
    "SourceCitation",
    "create_document_authoring_workflow",
    "run_document_authoring_workflow",
]
