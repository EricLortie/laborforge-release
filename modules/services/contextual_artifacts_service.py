"""
Contextual Artifacts Service

Powers the "podcast mode" where the Curator agent enriches conversations with 
real-time contextual data displayed in a sidebar column.

This service follows the "agent as code" paradigm:
- The Curator agent uses its LLM to identify relevant keywords and concepts
- The agent uses its MCP tools (vector_search, rag_search, etc.) to find content
- The agent returns structured artifacts that are displayed in the UI

The agent replaces what would traditionally be done with code (regex, hardcoded logic).

Integrations:
- LogEntry: Structured logging for /logging endpoint
- Timeline: Events visible on /timeline
- Monitoring: Cost and performance tracking
- Quota: Action points tracking for Curator invocations
"""

import logging
import json
import time
import re
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
from dataclasses import dataclass, asdict
from enum import Enum
import uuid

from sqlalchemy.orm import Session
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


def _create_log_entry(
    db: Session,
    level: int,
    message: str,
    category: str,
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    operation_name: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None
) -> None:
    """Create a LogEntry for structured logging."""
    try:
        from modules.models import LogEntry
        
        entry = LogEntry(
            log_id=str(uuid.uuid4()),
            timestamp=datetime.now(timezone.utc),
            level=level,
            message=message,
            logger="contextual_artifacts",
            category=category,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            operation_name=operation_name,
            log_scope="ecosystem",
            tenant_isolated=True,
            has_details=bool(metadata),
            context=metadata or {},
        )

        db.add(entry)
        db.commit()
    except Exception as e:
        logger.debug(f"Failed to create log entry: {e}")


def _emit_curator_timeline_event(
    db: Session,
    ecosystem_id: int,
    agent_id: int,
    conversation_id: Optional[int],
    event_type: str,
    title: str,
    summary: str,
    metadata: Dict[str, Any],
    duration_ms: Optional[int] = None,
    status: str = "completed"
) -> Optional[str]:
    """Emit a timeline event for Curator analysis."""
    try:
        from modules.timeline.event_aggregator import emit_timeline_event
        
        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            title=title,
            summary=summary,
            source_type="curator_analysis",
            source_id=conversation_id,
            metadata=metadata,
            duration_ms=duration_ms,
            status=status,
            db=db
        )
        
        return event.event_id if event else None
    except Exception as e:
        logger.debug(f"Failed to emit timeline event: {e}")
        return None


async def _emit_monitoring_event(
    event_type: str,
    ecosystem_id: int,
    agent_id: int,
    conversation_id: Optional[int] = None,
    duration_ms: Optional[int] = None,
    artifacts_count: int = 0,
    keywords_count: int = 0,
    error: Optional[str] = None
) -> None:
    """Emit monitoring event for cost/performance tracking."""
    try:
        from modules.monitoring import emit_agent_event, MonitoringEventType
        
        # Map to appropriate monitoring event type
        if error:
            mon_type = MonitoringEventType.AGENT_ERROR
        else:
            mon_type = MonitoringEventType.AGENT_MESSAGE
        
        await emit_agent_event(
            event_type=mon_type,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            agent_name="Curator",
            conversation_id=conversation_id,
            duration_ms=duration_ms,
            response_tokens=0,  # Curator doesn't count towards user-visible tokens
            artifacts_surfaced=artifacts_count,
            keywords_extracted=keywords_count,
            error=error
        )
    except Exception as e:
        logger.debug(f"Failed to emit monitoring event: {e}")


class ContextualArtifactType(str, Enum):
    """Types of contextual artifacts that can be surfaced."""
    DEFINITION = "definition"
    CONTENT_LINK = "content_link"
    REFERENCE = "reference"
    KEYWORD_MATCH = "keyword_match"
    RELATED_TOPIC = "related_topic"


@dataclass
class ContextualArtifact:
    """A contextual artifact surfaced during conversation analysis."""
    artifact_id: str
    display_type: str
    title: str
    content: str
    source: Optional[str] = None
    source_url: Optional[str] = None
    relevance_score: float = 0.0
    timestamp: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        d = asdict(self)
        if self.metadata is None:
            d['metadata'] = {}
        return d


class ContextualArtifactsService:
    """
    Service for surfacing contextual artifacts from conversation content.
    
    Follows the "agent as code" paradigm:
    - The Curator agent uses its LLM to analyze message content
    - The agent identifies keywords, concepts, and relevant search queries
    - The agent uses its MCP tools to search the knowledge base
    - The agent returns structured artifacts
    
    This service orchestrates the Curator agent invocation and parses responses.
    """
    
    CURATOR_SLUG = "curator"
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._curator_agent = None
    
    def _get_curator_agent(self):
        """Get or cache the Curator agent."""
        if self._curator_agent is None:
            from modules.models import Agent
            
            # First try to find Curator in the current ecosystem
            self._curator_agent = self.db.query(Agent).filter(
                Agent.slug == self.CURATOR_SLUG,
                Agent.ecosystem_id == self.ecosystem_id,
                Agent.enabled == True
            ).first()
            
            # Fall back to admin ecosystem (system agent)
            if self._curator_agent is None:
                self._curator_agent = self.db.query(Agent).filter(
                    Agent.slug == self.CURATOR_SLUG,
                    Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,  # Admin ecosystem
                    Agent.enabled == True
                ).first()
        
        return self._curator_agent
    
    async def get_contextual_artifacts(
        self,
        message_content: str,
        conversation_context: Optional[List[str]] = None,
        max_artifacts: int = 5,
        min_relevance: float = 0.65,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Invoke the Curator agent to analyze message content and return artifacts.
        
        The Curator agent:
        1. Analyzes the message to identify keywords and concepts
        2. Uses its MCP tools to search the knowledge base
        3. Returns structured artifacts
        
        Integrations:
        - Creates LogEntry for structured logging (/logging)
        - Emits timeline event (/timeline)
        - Emits monitoring event (cost/performance tracking)
        - Checks quota before invocation
        
        Args:
            message_content: The message text to analyze
            conversation_context: Optional list of previous messages for context
            max_artifacts: Maximum number of artifacts to return
            min_relevance: Minimum relevance score threshold
            agent_id: Optional agent ID for scoped searches
            conversation_id: Optional conversation ID for context
            
        Returns:
            Dict with 'artifacts' list and 'keywords' list
        """
        start_time = time.time()
        curator = self._get_curator_agent()
        
        if not curator:
            logger.warning("Curator agent not found - falling back to simple search")
            # Log the fallback
            _create_log_entry(
                db=self.db,
                level=30,  # WARNING
                message="Curator agent not found, using fallback search",
                category="curator",
                ecosystem_id=self.ecosystem_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                operation_name="curator_analysis"
            )
            return await self._fallback_search(
                message_content, max_artifacts, min_relevance, agent_id
            )
        
        try:
            # Check quota before invoking Curator
            quota_result = await self._check_curator_quota(curator.id)
            if not quota_result.get("allowed", True):
                logger.warning(f"Curator quota exceeded: {quota_result.get('reason')}")
                _create_log_entry(
                    db=self.db,
                    level=30,  # WARNING
                    message=f"Curator quota exceeded: {quota_result.get('reason')}",
                    category="curator",
                    ecosystem_id=self.ecosystem_id,
                    agent_id=curator.id,
                    conversation_id=conversation_id,
                    operation_name="curator_quota_check"
                )
                return await self._fallback_search(
                    message_content, max_artifacts, min_relevance, agent_id
                )
            
            # Build the curator prompt
            prompt = self._build_curator_prompt(
                message_content=message_content,
                conversation_context=conversation_context,
                max_artifacts=max_artifacts,
                min_relevance=min_relevance
            )
            
            # Invoke the Curator agent
            result = await self._invoke_curator(
                curator=curator,
                prompt=prompt,
                conversation_id=conversation_id
            )

            # A skipped invocation (no conversation_id, conversation not found,
            # tenant mismatch) is not an analysis. Log it as a skip and return —
            # the old path logged "Curator analyzed message: 0 artifacts,
            # 0 keywords" at INFO, indistinguishable from a real empty result.
            if result.get("skipped"):
                _create_log_entry(
                    db=self.db,
                    level=20,  # INFO
                    message=f"Curator analysis skipped: {result.get('reason', 'unknown')}",
                    category="curator",
                    ecosystem_id=self.ecosystem_id,
                    agent_id=curator.id,
                    conversation_id=conversation_id,
                    operation_name="curator_analysis_skipped",
                    metadata={"reason": result.get("reason")},
                )
                return result

            # Calculate duration
            duration_ms = int((time.time() - start_time) * 1000)
            artifacts_count = len(result.get("artifacts", []))
            keywords_count = len(result.get("keywords", []))

            # Log successful analysis
            _create_log_entry(
                db=self.db,
                level=20,  # INFO
                message=f"Curator analyzed message: {artifacts_count} artifacts, {keywords_count} keywords",
                category="curator",
                ecosystem_id=self.ecosystem_id,
                agent_id=curator.id,
                conversation_id=conversation_id,
                operation_name="curator_analysis",
                metadata={
                    "artifacts_count": artifacts_count,
                    "keywords_count": keywords_count,
                    "duration_ms": duration_ms,
                    "message_length": len(message_content)
                }
            )
            
            # Emit timeline event
            _emit_curator_timeline_event(
                db=self.db,
                ecosystem_id=self.ecosystem_id,
                agent_id=curator.id,
                conversation_id=conversation_id,
                event_type="curator_analysis",
                title="Contextual Analysis",
                summary=f"Surfaced {artifacts_count} artifacts for conversation context",
                metadata={
                    "artifacts_count": artifacts_count,
                    "keywords": result.get("keywords", []),
                    "source_conversation_id": conversation_id
                },
                duration_ms=duration_ms,
                status="completed"
            )
            
            # Emit monitoring event
            await _emit_monitoring_event(
                event_type="curator_analysis",
                ecosystem_id=self.ecosystem_id,
                agent_id=curator.id,
                conversation_id=conversation_id,
                duration_ms=duration_ms,
                artifacts_count=artifacts_count,
                keywords_count=keywords_count
            )
            
            # Track action points for Curator invocation
            await self._track_curator_action_points(curator.id, duration_ms)
            
            return result
            
        except Exception as e:
            duration_ms = int((time.time() - start_time) * 1000)
            error_msg = str(e)
            
            logger.error(f"Curator agent invocation failed: {e}", exc_info=True)
            
            # Log error
            _create_log_entry(
                db=self.db,
                level=40,  # ERROR
                message=f"Curator invocation failed: {error_msg}",
                category="curator",
                ecosystem_id=self.ecosystem_id,
                agent_id=curator.id if curator else None,
                conversation_id=conversation_id,
                operation_name="curator_analysis",
                metadata={"error": error_msg, "duration_ms": duration_ms}
            )
            
            # Emit error monitoring event
            await _emit_monitoring_event(
                event_type="curator_error",
                ecosystem_id=self.ecosystem_id,
                agent_id=curator.id if curator else 0,
                conversation_id=conversation_id,
                duration_ms=duration_ms,
                error=error_msg
            )
            
            # Fall back to simple search
            return await self._fallback_search(
                message_content, max_artifacts, min_relevance, agent_id
            )
    
    async def _check_curator_quota(self, curator_id: int) -> Dict[str, Any]:
        """Check if Curator has quota for analysis."""
        try:
            from modules.resource_management.quota_manager import QuotaManager
            
            quota_manager = QuotaManager(self.db)
            result = quota_manager.check_action_allowed_sync(
                agent_id=curator_id,
                action_type="curator_analysis",
                estimated_cost=1  # Low cost for background analysis
            )
            
            return {
                "allowed": result.allowed,
                "reason": result.reason if not result.allowed else None,
                "remaining_quota": result.remaining_quota
            }
        except Exception as e:
            logger.debug(f"Quota check failed, allowing: {e}")
            return {"allowed": True}
    
    async def _track_curator_action_points(self, curator_id: int, duration_ms: int) -> None:
        """Track action points for Curator invocation."""
        try:
            from modules.resource_management.quota_manager import QuotaManager
            
            # Calculate cost based on duration (1 point per 500ms, minimum 1)
            cost = max(1, duration_ms // 500)
            
            quota_manager = QuotaManager(self.db)
            quota_manager.deduct_action_points(
                agent_id=curator_id,
                action_type="curator_analysis",
                cost=cost,
                action_details={"duration_ms": duration_ms}
            )
        except Exception as e:
            logger.debug(f"Failed to track action points: {e}")
    
    def _build_curator_prompt(
        self,
        message_content: str,
        conversation_context: Optional[List[str]] = None,
        max_artifacts: int = 5,
        min_relevance: float = 0.65
    ) -> str:
        """Build the prompt for the Curator agent."""
        alert_context = ""
        try:
            from modules.services.alert_context_service import AlertContextService
            alert_context = AlertContextService(self.db).get_alert_context_for_agent(
                ecosystem_id=self.ecosystem_id,
                min_severity="info",
                max_alerts=4,
                include_instructions=False,
            ) or ""
        except Exception:
            alert_context = ""

        context_section = ""
        if conversation_context:
            context_section = f"""
Previous conversation context:
{chr(10).join(f'- {msg[:200]}...' if len(msg) > 200 else f'- {msg}' for msg in conversation_context[-3:])}

"""

        alert_section = f"""
Current platform/ecosystem operational context:
{alert_context}

""" if alert_context else ""

        return f"""Analyze the following message and surface relevant contextual artifacts to help the user.

{context_section}{alert_section}Current message to analyze:
"{message_content}"

INSTRUCTIONS:
1. Identify key concepts, terms, topics, and entities mentioned or implied
2. Search for relevant content using your available tools:

   KNOWLEDGE SEARCH:
   - vector_search_documents: Find relevant documents in the knowledge base
   - rag_search_content: Find related ecosystem content
   - get_summaries: Find existing summaries on topics

   APP ENTITY DISCOVERY:
   - list_agents / search_agents: Find agents that could help with topics mentioned
   - list_ecosystems / get_ecosystem_info: Find relevant ecosystems
   - recall_agent_memory / search_memories: Find relevant memories
   - get_room_messages / search_social_posts: Find relevant social discussions

   REFERENCE LOOKUP:
   - wikipedia_search: For definitions and background on concepts
   - web_search: For current information and references

3. For each relevant finding, create an artifact with the appropriate type

ARTIFACT TYPES:
- "definition": Term definitions with source attribution
- "content_link": Links to ecosystem content with previews
- "reference": Academic/technical references with citations
- "keyword_match": Semantic matches from vector search
- "related_topic": Topics the user might want to explore
- "agent": Reference to an agent that could help (include agent_id, agent_name, persona)
- "ecosystem": Reference to a relevant ecosystem (include ecosystem_id, ecosystem_name)
- "conversation": Link to a related past conversation (include conversation_id, title)
- "document_ref": Reference to a specific document (include document_id, title)
- "summary": Reference to an existing summary (include summary_id, title)
- "memory": Reference to a relevant agent memory (include memory_id, memory_content)
- "social_post": Link to a relevant social room post (include post_id, room_name)
- "quick_action": Suggested action for the user (include action_label, action_type, action_url)
- "status_brief": Portable operational brief for platform/ecosystem health, notices, and next links

Return your response as a JSON object with this exact structure:
{{
    "keywords": ["keyword1", "keyword2", ...],
    "artifacts": [
        {{
            "artifact_id": "unique_id",
            "display_type": "<one of the types above>",
            "title": "Brief, scannable title",
            "description": "Optional subtitle/description",
            "content": "Main content (max 400 chars)",
            "source": "Where this came from",
            "source_url": "/optional/link/to/resource",
            "source_type": "agent|ecosystem|content|document|memory|social|external",
            "source_id": 123,
            "access_level": "public|authenticated|ecosystem|private",
            "relevance_score": 0.0-1.0,
            "data": {{}},
            "metadata": {{}}
        }}
    ]
}}

For app entity artifacts, populate the "data" field with entity-specific information:
- agent: {{"agent_id": 1, "agent_name": "...", "agent_slug": "...", "persona": "...", "capabilities": []}}
- ecosystem: {{"ecosystem_id": 1, "ecosystem_name": "...", "description": "...", "is_public": true}}
- conversation: {{"conversation_id": 1, "title": "...", "message_count": 5, "status": "active"}}
- document_ref: {{"document_id": 1, "title": "...", "document_type": "pdf", "vectorized": true}}
- memory: {{"memory_id": "...", "memory_type": "fact", "agent_name": "...", "importance": 0.8}}
- social_post: {{"post_id": 1, "room_name": "...", "author_name": "...", "reaction_count": 5}}
- quick_action: {{"action_label": "...", "action_type": "link|api|modal", "action_url": "..."}}
- status_brief: {{"scope": "platform|ecosystem", "scope_label": "...", "status": "ok|warn|fail", "summary": "...", "key_metrics": [{{"label": "...", "value": "..."}}], "highlights": ["..."], "notices": [{{"severity": "warning", "title": "...", "message": "..."}}], "actions": [{{"label": "Open status", "url": "/status"}}]}}

CONSTRAINTS:
- Return at most {max_artifacts} artifacts
- Only include artifacts with relevance_score >= {min_relevance}
- Prioritize ecosystem content and app entities over external sources
- Balance knowledge artifacts with actionable app entity references
- For agents, only surface those truly relevant to the current topic
- Respect access levels - don't surface private content the user can't access
- Use "status_brief" when the message is asking about platform health, incidents, operations, active notices, degradation, or what is currently going on
- If operational context is healthy and irrelevant to the request, omit the status brief

Respond ONLY with the JSON object, no other text."""
    
    async def _invoke_curator(
        self,
        curator,
        prompt: str,
        conversation_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Invoke the Curator agent to process the prompt.
        
        IMPORTANT:
        - This must NOT create standalone "Curator Analysis - ..." conversations.
        - Curator analysis should only happen within an existing conversation context.
          When `conversation_id` is missing, we fall back to non-agent search.
        """
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.models import Conversation, Message
        from modules.providers.llm_priority import LLMPriority
        from modules.curator.artifact_conversion import convert_contextual_artifact_to_structured
        
        if not conversation_id:
            # No stable conversation boundary to attach artifacts to; avoid creating noise conversations.
            return {"keywords": [], "artifacts": [], "skipped": True, "reason": "missing_conversation_id"}

        conversation = self.db.query(Conversation).filter(Conversation.id == int(conversation_id)).first()
        if not conversation:
            return {"keywords": [], "artifacts": [], "skipped": True, "reason": "conversation_not_found"}
        if int(conversation.ecosystem_id or 0) != int(self.ecosystem_id):
            return {"keywords": [], "artifacts": [], "skipped": True, "reason": "conversation_ecosystem_mismatch"}

        # Execute inside the existing conversation without persisting a synthetic "user" message row.
        started_at = datetime.now(timezone.utc)

        try:
            # Execute the agent turn with the Curator agent explicitly
            # IMPORTANT: Use agent_override to ensure the Curator agent responds,
            # not the conversation's primary agent
            executor = ConversationGraphExecutor(self.db)

            full_response = ""
            async for chunk in executor.execute_turn(
                conversation=conversation,
                user_message=prompt,
                user=None,  # System invocation
                priority=LLMPriority.LOW,
                persist_user_message=False,
                agent_override=curator,  # Explicitly use Curator agent
                metadata={
                    "curator_context": True,
                    "curator_analysis": True,
                    "source_conversation_id": int(conversation_id),
                },
            ):
                if isinstance(chunk, dict):
                    if chunk.get("type") == "message" and chunk.get("content"):
                        full_response += chunk["content"]
                    elif chunk.get("type") == "end":
                        if chunk.get("response"):
                            full_response = chunk["response"]
                elif isinstance(chunk, str):
                    full_response += chunk
            
            # Parse the JSON response from the agent. Curator is seeded with
            # response_format='json' so the expected shape is a JSON object
            # with 'keywords' and 'artifacts' arrays. Anything else means
            # Curator failed to produce a valid artifact payload for this
            # turn — the intermediate prose message the graph executor
            # persisted MUST be removed, not left in the transcript.
            parsed = self._parse_curator_response(full_response)
            parse_succeeded = bool(parsed.get("_parse_ok", True))

            # Convert to structured artifacts and attach to the most recent Curator message in this conversation.
            structured = []
            for a in parsed.get("artifacts", []) or []:
                s = convert_contextual_artifact_to_structured(a)
                if s:
                    structured.append(s)

            try:
                curator_msg = (
                    self.db.query(Message)
                    .filter(
                        Message.conversation_id == conversation.id,
                        Message.sender_type == "agent",
                        Message.sender_id == int(curator.id),
                        Message.created_at >= started_at,
                    )
                    .order_by(Message.created_at.desc(), Message.id.desc())
                    .first()
                )
                if curator_msg:
                    if not parse_succeeded:
                        # Curator's output was not parseable JSON. Do NOT
                        # leave the prose in the conversation — it's
                        # almost always off-topic context bleed (see the
                        # "Objective: Restore normal DB transactions"
                        # incident in conversation 42, 2026-04-17). Delete
                        # the stub message outright AND record a loud
                        # diagnostic so operators see this is happening.
                        offending_preview = (curator_msg.content or "")[:200]
                        self.db.delete(curator_msg)
                        self.db.commit()
                        logger.warning(
                            "[CURATOR] Parse failure on conversation %d: intermediate "
                            "prose message deleted (sender_id=%s, started_at=%s). "
                            "Offending output preview: %r",
                            conversation.id, curator.id, started_at,
                            offending_preview,
                        )
                        # Surface via observability: emit a span attribute so
                        # the failure shows up in traces and the diagnostics
                        # MCP tool.
                        try:
                            from modules.observability.otel import get_tracer
                            tracer = get_tracer("curator.contextual_artifacts")
                            with tracer.start_as_current_span("curator_parse_failure") as span:
                                span.set_attribute("curator.conversation_id", conversation.id)
                                span.set_attribute("curator.parse_succeeded", False)
                                span.set_attribute("curator.prose_preview_bytes",
                                                   len(offending_preview))
                        except Exception:
                            pass  # Telemetry is best-effort; the log entry above is the fallback.
                        parsed["curator_message_id"] = None
                        parsed["_deleted_prose_message"] = True
                    else:
                        curator_msg.content = ""  # artifacts carry the value
                        curator_msg.artifacts = structured or None
                        curator_msg.display_hints = {
                            "hide_in_transcript": True,
                            "surface": "context_panel",
                        }
                        curator_msg.message_metadata = {
                            **(curator_msg.message_metadata or {}),
                            "curator_context": True,
                            "curator_analysis": True,
                            "source_conversation_id": int(conversation_id),
                        }
                        self.db.commit()
                        parsed["curator_message_id"] = curator_msg.id
                else:
                    # No Curator message was saved by the graph executor
                    # (could happen if persist_user_message=False and the
                    # graph exited early). Nothing to clean up.
                    if not parse_succeeded:
                        logger.warning(
                            "[CURATOR] Parse failure on conversation %d with no "
                            "intermediate message to clean up", conversation.id,
                        )
            except Exception:
                # Best-effort: never fail the analysis due to post-processing persistence.
                self.db.rollback()
                logger.exception(
                    "[CURATOR] Post-processing failed for conversation %d; "
                    "intermediate message (if any) may remain in transcript",
                    conversation.id,
                )

            return parsed
            
        except Exception as e:
            logger.error(f"Error executing Curator agent: {e}", exc_info=True)
            raise
        finally:
            # Do not mutate the parent conversation lifecycle for background context analysis.
            pass
    
    def _parse_curator_response(self, response: str) -> Dict[str, Any]:
        """Parse the Curator's JSON response into artifacts.

        Returns a dict containing the parsed payload PLUS a ``_parse_ok``
        marker so the caller can distinguish:

          - Parse succeeded, 0 artifacts (empty but valid) → _parse_ok=True
          - Parse failed (prose, malformed JSON, no JSON block) → _parse_ok=False

        The distinction matters: on failure the caller deletes the
        intermediate prose message from the conversation rather than
        leaving it in place.
        """

        # Empty/whitespace response — graph exited without content.
        if not response or not response.strip():
            logger.warning("[CURATOR] Empty response; nothing to parse")
            return {"keywords": [], "artifacts": [], "_parse_ok": False}

        # Try to extract JSON from the response
        try:
            # First try direct parsing
            data = json.loads(response)
        except json.JSONDecodeError:
            # Try to find JSON in the response
            import re
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                try:
                    data = json.loads(json_match.group())
                except json.JSONDecodeError:
                    logger.warning(
                        "[CURATOR] Embedded JSON block failed to parse "
                        "(response length=%d)", len(response),
                    )
                    return {"keywords": [], "artifacts": [], "_parse_ok": False}
            else:
                logger.warning(
                    "[CURATOR] No JSON object found in response "
                    "(response length=%d) — likely prose bleed",
                    len(response),
                )
                return {"keywords": [], "artifacts": [], "_parse_ok": False}
        
        # Validate and normalize artifacts
        keywords = data.get("keywords", [])
        raw_artifacts = data.get("artifacts", [])
        
        artifacts = []
        for artifact in raw_artifacts:
            if not isinstance(artifact, dict):
                continue
            
            # Ensure required fields
            if not artifact.get("title") or not artifact.get("content"):
                continue
            
            # Normalize the artifact
            normalized = ContextualArtifact(
                artifact_id=artifact.get("artifact_id", f"curator_{uuid.uuid4().hex[:8]}"),
                display_type=artifact.get("display_type", "keyword_match"),
                title=artifact.get("title", ""),
                content=artifact.get("content", "")[:500],  # Limit content length
                source=artifact.get("source"),
                source_url=artifact.get("source_url"),
                relevance_score=float(artifact.get("relevance_score", 0.7)),
                timestamp=datetime.now(timezone.utc).isoformat(),
                metadata=artifact.get("metadata", {})
            )
            artifacts.append(normalized.to_dict())
        
        return {
            "keywords": keywords[:10],  # Limit keywords
            "artifacts": artifacts,
            "_parse_ok": True,
        }
    
    async def _fallback_search(
        self,
        message_content: str,
        max_artifacts: int,
        min_relevance: float,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Fallback search when Curator agent is unavailable.
        
        Uses direct vector search without agent intelligence.
        """
        artifacts = []
        keywords = []
        
        try:
            from modules.vector_search import VectorSearchService
            
            service = VectorSearchService(self.db, self.ecosystem_id)
            
            # Use first 200 chars as search query
            search_query = message_content[:200]
            
            results = service.search(
                query=search_query,
                collection_name=None,
                top_k=max_artifacts,
                similarity_threshold=min_relevance,
                filters=None,
                agent_id=agent_id
            )
            
            if hasattr(results, 'results') and results.results:
                for i, result in enumerate(results.results):
                    content = getattr(result, 'content', '') or ''
                    preview = content[:300] + '...' if len(content) > 300 else content
                    
                    source_doc = getattr(result, 'source_document', {}) or {}
                    doc_title = source_doc.get('title') or source_doc.get('filename') or 'Document'
                    
                    artifact = ContextualArtifact(
                        artifact_id=f"fallback_{self.ecosystem_id}_{i}_{datetime.now(timezone.utc).timestamp()}",
                        display_type=ContextualArtifactType.KEYWORD_MATCH.value,
                        title=f"Related: {doc_title}",
                        content=preview,
                        source=doc_title,
                        source_url=source_doc.get('source_url'),
                        relevance_score=getattr(result, 'similarity_score', 0.7),
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        metadata={
                            'document_id': getattr(result, 'document_id', None),
                            'fallback_mode': True
                        }
                    )
                    artifacts.append(artifact.to_dict())
                    
        except Exception as e:
            logger.warning(f"Fallback vector search failed: {e}")
        
        return {
            "keywords": keywords,
            "artifacts": artifacts
        }
    
    async def extract_keywords_with_agent(self, text: str) -> List[str]:
        """
        Use the Curator agent to extract keywords from text.
        
        This is a lightweight invocation that just extracts keywords
        without full artifact search.
        """
        curator = self._get_curator_agent()
        
        if not curator:
            logger.warning("Curator agent not found for keyword extraction")
            return []
        
        try:
            # Build a simple keyword extraction prompt
            prompt = f"""Extract the key concepts, terms, and topics from this text.
Return ONLY a JSON array of keywords, nothing else.

Text: "{text[:500]}"

Example response: ["machine learning", "neural network", "deep learning"]"""
            
            result = await self._invoke_curator(curator, prompt, None)
            return result.get("keywords", [])
            
        except Exception as e:
            logger.error(f"Keyword extraction with Curator failed: {e}")
            return []
