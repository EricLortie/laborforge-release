"""
Conversation Memory Extractor

Automatically analyzes conversations and extracts memorable information
using LLM-powered analysis. Identifies user preferences, important facts,
context, and goals without requiring explicit memory tool usage.

Features:
- LLM-powered fact extraction
- Automatic categorization (preferences/facts/context/goals)
- Importance scoring (0.0-1.0)
- JSON schema validation with Pydantic
- Retry logic for extraction failures
- Deduplication and consolidation
- Multi-tenant support

Based on LangGraph best practices for autonomous memory management.
"""

import logging
import json
import uuid
import re
import time
import hashlib
from typing import List, Dict, Any, Optional, Literal
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field, field_validator

from modules.models import Conversation, Message, AgentMemory
from modules.conversations.extraction_evidence import (
    filter_extraction_messages,
    find_best_source_message_id,
)
from modules.providers.memory import get_memory_provider
from modules.log_handlers.database_handler import LoggingContext
from modules.services.unified_cost_service import UnifiedCostService, UsageRecord, MODALITY_LLM

logger = logging.getLogger(__name__)


# --- Custom Exceptions ---

class MemoryExtractionConfigError(Exception):
    """Raised when memory extraction fails due to missing or invalid model configuration."""
    pass


# --- Pydantic Models for Validation ---

class ExtractedMemory(BaseModel):
    """Schema for a single extracted memory."""
    content: str = Field(..., min_length=5, max_length=500)
    category: Literal["preferences", "facts", "context", "goals"]
    importance: float = Field(..., ge=0.0, le=1.0)
    # Attribution: who/what is this memory ABOUT (may differ from who extracted it)
    about_entity_type: Optional[str] = Field(default=None, description="Who/what this memory is about: 'user', 'agent', 'ecosystem', etc.")
    about_entity_id: Optional[int] = Field(default=None, description="ID of the entity this memory is about")
    is_institutional: bool = Field(default=False, description="True if this is ecosystem-wide knowledge")

    @field_validator('content')
    @classmethod
    def clean_content(cls, v):
        """Clean and normalize content."""
        if v:
            v = v.strip()
            # Remove excessive whitespace
            v = re.sub(r'\s+', ' ', v)
        return v

    @field_validator('importance', mode='before')
    @classmethod
    def clamp_importance(cls, v):
        """Ensure importance is within bounds."""
        try:
            v = float(v)
            return max(0.0, min(1.0, v))
        except (ValueError, TypeError):
            return 0.5  # Default if conversion fails

    @field_validator('about_entity_type', mode='before')
    @classmethod
    def normalize_entity_type(cls, v):
        """Normalize entity type strings."""
        if v is None:
            return None
        v = str(v).lower().strip()
        # Map common variations
        if v in ("user", "human", "person", "customer"):
            return "user"
        if v in ("agent", "bot", "assistant", "ai"):
            return "agent"
        if v in ("ecosystem", "org", "organization", "company", "team"):
            return "ecosystem"
        return v if v else None


class ExtractionResult(BaseModel):
    """Schema for LLM extraction response."""
    memories: List[ExtractedMemory] = Field(default_factory=list)


# --- Constants ---

MAX_EXTRACTION_RETRIES = 2
VALID_CATEGORIES = ["preferences", "facts", "context", "goals"]


class ConversationMemoryExtractor:
    """
    Analyzes conversations and automatically extracts memorable information.
    
    Uses LLM to identify:
    - User preferences and likes/dislikes
    - Important facts about the user
    - Context for future reference (projects, goals, etc.)
    - Patterns and insights
    
    Usage:
        extractor = ConversationMemoryExtractor(db)
        memories = await extractor.extract_from_conversation(conversation, messages)
    """
    
    EXTRACTION_PROMPT = """
You are a memory extraction system. Analyze this conversation and extract ONLY high-value, durable information worth remembering long-term.

WHAT TO EXTRACT (importance 0.7+):
1. **Preferences**: Strong likes/dislikes, communication style preferences, working patterns
2. **Facts**: Important facts about users, projects, systems, or domains
3. **Context**: Ongoing projects, technologies in use, team structures, domain knowledge
4. **Goals**: Stated objectives, priorities, things being worked toward

IMPORTANCE SCORING (be strict - most conversations have 0-2 memories worth saving):
- 1.0 = Critical: Safety issues, hard requirements, breaking changes, security concerns
- 0.8 = High value: Strong preferences, key architectural decisions, recurring patterns
- 0.7 = Worth saving: Useful context that will inform future interactions
- 0.5 or below = DO NOT EXTRACT (not durable enough)

STRICT EXCLUSIONS - Never extract these:
- Transient operational states ("set presence to available", "task status is pending")
- Instructions or constraints from system prompts ("must never return empty response")
- One-time actions ("created a placeholder", "verified the status")
- Tool availability lists or capability inventories
- Error states or temporary failures
- Generic workflow descriptions ("follows a maintenance loop")
- Anything the agent already knows from its instructions
- Routine acknowledgments or status updates

QUALITY CRITERIA - Each memory must be:
- Durable: Will still be relevant in weeks/months
- Actionable: Would change how to approach future interactions
- Specific: Contains concrete details, not vague generalizations
- Novel: Information not derivable from instructions or common knowledge

ATTRIBUTION - For each memory, identify WHO/WHAT it's ABOUT:
- "about_entity_type": The type of entity the memory describes ("user", "agent", "ecosystem", "project", null)
- "about_entity_id": The ID if known from context, otherwise null
- Examples:
  - "User prefers dark mode" → about_entity_type: "user" (about the user in the conversation)
  - "Agent 5 handles billing questions" → about_entity_type: "agent" (about another agent)
  - "Company uses PostgreSQL for all projects" → is_institutional: true (ecosystem-wide knowledge)

INSTITUTIONAL KNOWLEDGE - Mark as is_institutional: true if the fact:
- Applies to the entire organization/ecosystem
- Would be valuable to ALL agents, not just one
- Examples: tech stack decisions, company policies, domain-wide standards

Conversation:
{conversation_text}

Return ONLY valid JSON array. If nothing meets the bar, return empty array [].
Extract at most 3 memories per conversation - quality over quantity.

Format:
[
    {{"content": "User prefers direct technical responses without caveats", "category": "preferences", "importance": 0.8, "about_entity_type": "user", "about_entity_id": null, "is_institutional": false}},
    {{"content": "Project uses PostgreSQL 15 with pgvector for RAG", "category": "facts", "importance": 0.8, "about_entity_type": null, "about_entity_id": null, "is_institutional": true}}
]
"""
    
    # Default minimum importance to save (memories below this are discarded)
    DEFAULT_MIN_SAVE_IMPORTANCE = 0.6

    def __init__(self, db: Session):
        """
        Initialize memory extractor.

        Args:
            db: SQLAlchemy database session
        """
        self.db = db
        # Note: Memory provider is initialized per-conversation with proper ecosystem_id
        # in extract_from_conversation() since ecosystem comes from conversation
        self.memory_provider = None

    def _get_min_save_importance(self, ecosystem_id: int) -> float:
        """
        Get minimum importance threshold for saving memories.

        Checks ecosystem settings for processing.memory.min_save_importance,
        falls back to DEFAULT_MIN_SAVE_IMPORTANCE.

        Args:
            ecosystem_id: Ecosystem to check settings for

        Returns:
            Minimum importance score (0.0-1.0)
        """
        try:
            from modules.cascading_config import CascadingConfigManager
            config_manager = CascadingConfigManager(self.db)

            # Check new processing config first
            processing = config_manager.get_setting(ecosystem_id, "processing") or {}
            memory_config = processing.get("memory", {})
            if isinstance(memory_config, dict) and "min_save_importance" in memory_config:
                return float(memory_config["min_save_importance"])

            # Fall back to memory.formation.min_importance
            memory_settings = config_manager.get_setting(ecosystem_id, "memory") or {}
            formation = memory_settings.get("formation", {})
            if isinstance(formation, dict) and "min_importance" in formation:
                return float(formation["min_importance"])

        except Exception as e:
            logger.debug(f"Could not get min_save_importance from settings: {e}")

        return self.DEFAULT_MIN_SAVE_IMPORTANCE
    
    async def extract_from_conversation(
        self,
        conversation: Conversation,
        messages: List[Message],
        min_messages: int = 3
    ) -> List[str]:
        """
        Extract memories from a conversation.

        Args:
            conversation: Conversation model instance
            messages: List of Message models from the conversation
            min_messages: Minimum messages before extracting (default: 3)

        Returns:
            List of memory IDs that were created
        """
        start_time = time.time()

        evidence_messages = filter_extraction_messages(messages)

        # Skip if too few evidence-bearing messages
        if len(evidence_messages) < min_messages:
            logger.debug(
                f"Skipping extraction for conversation {conversation.id}: "
                f"only {len(evidence_messages)} eligible messages"
            )
            return []

        # Determine the entity to save memories to:
        # - User-initiated conversations: save to user's namespace
        # - Agent-only conversations: save to the agent's namespace
        if conversation.created_by_user_id:
            entity_type = "user"
            entity_id = conversation.created_by_user_id
        elif conversation.agent_id:
            entity_type = "agent"
            entity_id = conversation.agent_id
        else:
            logger.debug(f"Skipping extraction for conversation {conversation.id}: no user or agent")
            return []

        # Initialize memory provider with conversation's ecosystem
        self.memory_provider = get_memory_provider(self.db, conversation.ecosystem_id)

        # Check if provider handles extraction internally (e.g., Mem0)
        # If so, skip LaborForge's extraction to avoid duplicates
        capabilities = self.memory_provider.get_capabilities()
        if not capabilities.get("embedding_ownership", True):
            logger.info(
                f"Memory provider handles extraction internally, skipping LLM extraction "
                f"for conversation {conversation.id}"
            )
            return []

        with LoggingContext(
            ecosystem_id=conversation.ecosystem_id,
            conversation_id=conversation.id,
            agent_id=conversation.agent_id,
            user_id=conversation.created_by_user_id,
        ):
            try:
                logger.info(
                    f"Memory extraction started for conversation {conversation.id}",
                    extra={
                        "message_count": len(evidence_messages),
                        "raw_message_count": len(messages),
                        "entity_type": entity_type,
                        "entity_id": entity_id,
                        "category": "memory",
                    }
                )

                # Format conversation for LLM
                conversation_text = self._format_messages(evidence_messages)

                # Extract memories using LLM (with ecosystem's configured model)
                extracted_memories = await self._extract_with_llm(
                    conversation_text,
                    ecosystem_id=conversation.ecosystem_id
                )

                if not extracted_memories:
                    duration_ms = int((time.time() - start_time) * 1000)
                    logger.info(
                        f"Memory extraction completed: 0 memories",
                        extra={
                            "memories_extracted": 0,
                            "memories_saved": 0,
                            "duration_ms": duration_ms,
                            "category": "memory",
                        }
                    )
                    return []

                # Get minimum importance threshold from ecosystem settings
                min_save_importance = self._get_min_save_importance(conversation.ecosystem_id)

                # Filter memories below importance threshold
                filtered_memories = [
                    mem for mem in extracted_memories
                    if mem.get("importance", 0) >= min_save_importance
                ]

                if len(filtered_memories) < len(extracted_memories):
                    logger.info(
                        f"Filtered {len(extracted_memories) - len(filtered_memories)} memories "
                        f"below importance threshold {min_save_importance}"
                    )

                if not filtered_memories:
                    duration_ms = int((time.time() - start_time) * 1000)
                    logger.info(
                        f"Memory extraction completed: {len(extracted_memories)} extracted, 0 above threshold",
                        extra={
                            "memories_extracted": len(extracted_memories),
                            "memories_saved": 0,
                            "min_importance_threshold": min_save_importance,
                            "duration_ms": duration_ms,
                            "category": "memory",
                        }
                    )
                    return []

                # Save memories to store with idempotency check
                # Skip memories that are very similar to existing ones to prevent duplicates
                # when extraction runs multiple times on the same conversation
                saved_memory_ids = []
                skipped_duplicates = 0

                # Category-based similarity thresholds:
                # - facts/context: Lower threshold (0.88) - more aggressive dedup for redundant observations
                # - preferences/goals: Higher threshold (0.92) - more nuanced, keep distinct versions
                CATEGORY_SIMILARITY_THRESHOLDS = {
                    "facts": 0.88,
                    "context": 0.88,
                    "preferences": 0.92,
                    "goals": 0.92,
                }
                DEFAULT_SIMILARITY_THRESHOLD = 0.90

                for mem in filtered_memories:
                    namespace = (
                        conversation.ecosystem_id,
                        entity_type,
                        entity_id,
                        mem["category"]
                    )

                    # Compute content hash for exact duplicate detection
                    content_hash = hashlib.sha256(mem["content"].encode()).hexdigest()

                    # Check for exact duplicate by content hash first (fast path)
                    try:
                        exact_duplicate = self.db.query(AgentMemory).filter(
                            AgentMemory.ecosystem_id == conversation.ecosystem_id,
                            AgentMemory.entity_type == entity_type,
                            AgentMemory.entity_id == entity_id,
                            AgentMemory.memory_category == mem["category"],
                            AgentMemory.content_hash == content_hash
                        ).first()

                        if exact_duplicate:
                            skipped_duplicates += 1
                            logger.debug(
                                f"Skipping exact duplicate memory (hash match): "
                                f"'{mem['content'][:40]}...'"
                            )
                            continue
                    except Exception as hash_error:
                        logger.debug(f"Content hash check failed: {hash_error}")

                    # Check for near-duplicate memories using embedding similarity
                    try:
                        similarity_threshold = CATEGORY_SIMILARITY_THRESHOLDS.get(
                            mem["category"], DEFAULT_SIMILARITY_THRESHOLD
                        )
                        similar_existing = self.memory_provider.find_similar_memories(
                            namespace,
                            mem["content"],
                            similarity_threshold=similarity_threshold,
                            limit_days=90,  # Increased from 30 for better duplicate detection
                            max_results=10  # Increased from 3 to catch more duplicates
                        )
                        if similar_existing:
                            # Skip this memory - very similar one already exists
                            skipped_duplicates += 1
                            logger.debug(
                                f"Skipping duplicate memory (similarity={similar_existing[0]['similarity']:.3f}): "
                                f"'{mem['content'][:40]}...'"
                            )
                            continue
                    except Exception as sim_error:
                        # Don't block extraction on similarity check errors
                        logger.debug(f"Similarity check failed, proceeding with save: {sim_error}")

                    mem_id = str(uuid.uuid4())

                    # Get attribution fields from extracted memory
                    about_entity_type = mem.get("about_entity_type")
                    about_entity_id = mem.get("about_entity_id")
                    is_institutional = mem.get("is_institutional", False)

                    # If about_entity_type is "user" and we have user_id, use it
                    if about_entity_type == "user" and about_entity_id is None and conversation.created_by_user_id:
                        about_entity_id = conversation.created_by_user_id

                    self.memory_provider.put(
                        namespace,
                        mem_id,
                        {
                            "text": mem["content"],
                            "importance": mem["importance"],
                            "source_conversation_id": conversation.id,
                            "extracted_at": datetime.now(timezone.utc).isoformat(),
                            "extraction_method": "automatic_llm"
                        },
                        source_conversation_id=conversation.id,
                        source_message_id=find_best_source_message_id(
                            mem["content"],
                            evidence_messages,
                        ),
                        content_hash=content_hash,  # For deduplication
                        about_entity_type=about_entity_type,
                        about_entity_id=about_entity_id,
                        is_institutional=is_institutional
                    )

                    saved_memory_ids.append(mem_id)
                    attribution_info = ""
                    if about_entity_type:
                        attribution_info = f", about: {about_entity_type}"
                        if about_entity_id:
                            attribution_info += f":{about_entity_id}"
                    if is_institutional:
                        attribution_info += ", institutional"
                    logger.debug(
                        f"Extracted memory: '{mem['content'][:60]}...' "
                        f"(category: {mem['category']}, importance: {mem['importance']}{attribution_info})"
                    )

                if skipped_duplicates > 0:
                    logger.info(
                        f"Skipped {skipped_duplicates} duplicate memories during extraction"
                    )

                duration_ms = int((time.time() - start_time) * 1000)
                logger.info(
                    f"Memory extraction completed: {len(saved_memory_ids)} memories saved",
                    extra={
                        "memories_extracted": len(extracted_memories),
                        "memories_saved": len(saved_memory_ids),
                        "memories_filtered": len(extracted_memories) - len(filtered_memories),
                        "min_importance_threshold": min_save_importance,
                        "duration_ms": duration_ms,
                        "category": "memory",
                    }
                )

                return saved_memory_ids

            except MemoryExtractionConfigError:
                # Re-raise config errors so the caller can see why extraction failed
                raise
            except Exception as e:
                duration_ms = int((time.time() - start_time) * 1000)
                logger.error(
                    f"Memory extraction failed for conversation {conversation.id}: {e}",
                    extra={
                        "error": str(e),
                        "duration_ms": duration_ms,
                        "category": "memory",
                    }
                )
                return []

    async def _extract_with_llm(
        self,
        conversation_text: str,
        ecosystem_id: int = 1
    ) -> List[Dict[str, Any]]:
        """
        Use LLM to extract memories from conversation text.
        
        Uses the ecosystem's configured model for 'chat' capability.
        Falls back to system default if no model configured.
        
        Features:
        - Pydantic schema validation
        - Retry logic for JSON parsing failures
        - Automatic content cleaning
        
        Args:
            conversation_text: Formatted conversation
            ecosystem_id: Ecosystem ID for model configuration
        
        Returns:
            List of extracted memories with content, category, importance
        """
        from modules.cascading_config import CascadingConfigManager
        from modules.providers.factory import get_llm_client

        try:
            # Get ecosystem's default model for text generation capability
            # Pass self.db to avoid creating new database connections
            config_manager = CascadingConfigManager(self.db)
            cfg = config_manager.get_all_settings_for_ecosystem(ecosystem_id)

            try:
                # Tier 2 (background_text_generation). Memory extraction is
                # structured fact classification (category/importance), not
                # conversational chat -- it belongs on the cheaper background tier
                # (deepseek-v4-flash), like the reranker + query-decomposition
                # services. See docs/architecture/LAUNCH_MODELS.md.
                model_config = config_manager.get_default_model_config(
                    ecosystem_id=ecosystem_id,
                    capability="background_text_generation"
                )
                if not model_config:
                    raise MemoryExtractionConfigError(
                        f"Ecosystem {ecosystem_id} has no background_text_generation model "
                        "configured. Set model_config.background_text_generation in ecosystem settings."
                    )
                provider = model_config.get("provider")
                model_name = model_config.get("model")
                if not provider or not model_name:
                    raise MemoryExtractionConfigError(
                        f"Ecosystem {ecosystem_id} has invalid model_config: {model_config}. "
                        "Both 'provider' and 'model' must be set."
                    )
            except MemoryExtractionConfigError:
                # Re-raise our custom error to be caught by the caller
                raise
            except RuntimeError as e:
                logger.error(f"No default model configured for text_generation capability: {e}")
                raise MemoryExtractionConfigError(str(e))
            
            # Initialize LLM client using provider factory
            llm_client = get_llm_client(
                provider=provider,
                cfg=cfg,
                ecosystem_id=ecosystem_id
            )

            # Convert to LangChain model (temperature=0 for consistent extraction)
            llm = llm_client.to_langchain_model(
                model=model_name,
                temperature=0
            )

            # Tag every litellm.completion that fires inside this method with
            # the ecosystem so the global cost callback's row is attributed
            # correctly. Without this, memory-extraction LLM spend lands
            # against the admin ecosystem.
            from modules.providers.litellm_cost_callback import call_context

            # Fit the conversation history (the large variable contributor) to
            # the model's context window before assembling the extraction
            # prompt. A long conversation on a small local window (qwen3:8b
            # 16,384) otherwise overflows, the guardrail refuses, and extraction
            # silently returns nothing. fit_to_budget is fail-open (no
            # regression if the window can't be resolved). See
            # docs/architecture/PROMPT_BUDGET_UNIFICATION.md.
            from modules.conversations.budget_fit import fit_to_budget

            _extract_scaffold = self.EXTRACTION_PROMPT.format(conversation_text="")
            _fit = fit_to_budget(
                conversation_text,
                model=model_name,
                provider=provider,
                fixed_overhead_text=_extract_scaffold,
                ecosystem_id=ecosystem_id,
                db=self.db,
                operation="memory_extract",
            )
            if _fit.fit:
                conversation_text = _fit.text

            # Retry loop for extraction
            last_error = None
            for attempt in range(MAX_EXTRACTION_RETRIES + 1):
                try:
                    # Build extraction prompt (with retry hint if needed)
                    prompt = self.EXTRACTION_PROMPT.format(conversation_text=conversation_text)
                    
                    if attempt > 0:
                        # Add retry hint for subsequent attempts
                        prompt += f"\n\nNOTE: Previous attempt failed with: {last_error}. Please ensure your response is ONLY valid JSON."
                    
                    # Invoke LLM. The litellm cost callback fires inside
                    # ChatLiteLLM.invoke and writes a per-call cost row tagged
                    # with the call_context attribution below. We deliberately
                    # do NOT record_usage manually here — that would
                    # double-count against the callback's row. The `operation`
                    # tag lands in request_metadata.task_id so the
                    # attribution-quality check accepts memory-extraction
                    # background runs as attributed.
                    with call_context(
                        ecosystem_id=ecosystem_id,
                        operation="memory.extract",
                    ):
                        response = llm.invoke([
                            {"role": "system", "content": "You are a precise memory extraction system. Output only valid JSON array."},
                            {"role": "user", "content": prompt}
                        ])

                    # Parse and validate response
                    validated_memories = self._parse_and_validate_response(response.content)
                    
                    if validated_memories is not None:
                        return validated_memories
                    
                    last_error = "Response validation failed"
                    
                except json.JSONDecodeError as e:
                    last_error = f"JSON parse error: {str(e)[:100]}"
                    logger.warning(f"Extraction attempt {attempt + 1} failed: {last_error}")
                    
                except Exception as e:
                    last_error = f"Error: {str(e)[:100]}"
                    logger.warning(f"Extraction attempt {attempt + 1} failed: {last_error}")
            
            # All retries exhausted
            logger.error(f"Memory extraction failed after {MAX_EXTRACTION_RETRIES + 1} attempts. Last error: {last_error}")
            return []
            
        except Exception as e:
            logger.error(f"Error in LLM extraction setup: {e}")
            return []
    
    def _parse_and_validate_response(self, content: str) -> Optional[List[Dict[str, Any]]]:
        """
        Parse LLM response and validate using Pydantic schemas.

        Args:
            content: Raw LLM response content

        Returns:
            List of validated memory dicts, or None if parsing fails

        Fail policy: FAIL_OPEN — return ``None`` on parse failure. The
        memory-extractor caller treats None as "no memories this turn"
        and proceeds. Operators see fail-open frequency via
        ``[CLASSIFIER_JSON] source=conversations.memory_extractor`` INFO logs.
        """
        from modules.utils.classifier_json import (
            FailMode,
            extract_classifier_json,
        )

        result = extract_classifier_json(
            content,
            source="conversations.memory_extractor",
            fail_mode=FailMode.FAIL_OPEN,
        )

        if not result.ok:
            return None

        raw_memories = result.data

        # Validate structure
        if not isinstance(raw_memories, list):
            logger.warning(f"LLM returned non-list response: {type(raw_memories)}")
            return None
        
        # Validate each memory using Pydantic
        validated = []
        for i, mem in enumerate(raw_memories):
            if not isinstance(mem, dict):
                logger.warning(f"Memory {i} is not a dict: {type(mem)}")
                continue
            
            try:
                # Validate using Pydantic model
                validated_mem = ExtractedMemory(**mem)
                validated.append(validated_mem.model_dump())
                
            except Exception as e:
                # Try to salvage with category fallback
                if "content" in mem:
                    try:
                        # Attempt with default category and preserve attribution fields
                        mem_fixed = {
                            "content": str(mem.get("content", ""))[:500],
                            "category": mem.get("category", "context") if mem.get("category") in VALID_CATEGORIES else "context",
                            "importance": float(mem.get("importance", 0.5)),
                            # Preserve attribution fields if provided
                            "about_entity_type": mem.get("about_entity_type"),
                            "about_entity_id": mem.get("about_entity_id"),
                            "is_institutional": bool(mem.get("is_institutional", False))
                        }
                        validated_mem = ExtractedMemory(**mem_fixed)
                        validated.append(validated_mem.model_dump())
                        logger.debug(f"Fixed memory {i} with fallback values")
                    except Exception as e2:
                        logger.warning(f"Memory {i} failed validation even with fallback: {e2}")
                else:
                    logger.warning(f"Memory {i} failed validation: {e}")
        
        logger.debug(f"Validated {len(validated)}/{len(raw_memories)} memories from LLM response")
        return validated
    
    def _format_messages(self, messages: List[Message]) -> str:
        """
        Format messages for LLM analysis.
        
        Args:
            messages: List of Message models
        
        Returns:
            Formatted conversation text
        """
        formatted = []
        
        for msg in messages:
            # Determine speaker
            if msg.sender_type == "user":
                speaker = "User"
            elif msg.sender_type == "agent":
                speaker = "Agent"
            else:
                speaker = "System"
            
            # Add message
            formatted.append(f"{speaker}: {msg.content}")
        
        return "\n".join(formatted)
    
    def extract_from_recent_messages(
        self,
        conversation: Conversation,
        message_limit: int = 20
    ) -> List[str]:
        """
        Extract memories from recent messages in a conversation.
        
        Useful for periodic extraction or when conversation is ongoing.
        
        Args:
            conversation: Conversation model
            message_limit: Number of recent messages to analyze
        
        Returns:
            List of created memory IDs
        """
        from sqlalchemy import desc
        
        # Get recent messages
        messages = self.db.query(Message).filter(
            Message.conversation_id == conversation.id
        ).order_by(desc(Message.created_at)).limit(message_limit).all()
        
        # Reverse to get chronological order
        messages = list(reversed(messages))

        # Extract - handle both sync and async contexts
        import asyncio
        try:
            loop = asyncio.get_running_loop()
            # Already in async context - create a new thread to run
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(
                    asyncio.run,
                    self.extract_from_conversation(conversation, messages)
                )
                return future.result()
        except RuntimeError:
            # No running loop - safe to use asyncio.run()
            return asyncio.run(self.extract_from_conversation(conversation, messages))


# Global extractor instance (singleton pattern)
_memory_extractor: Optional[ConversationMemoryExtractor] = None


def get_memory_extractor(db: Session = None) -> ConversationMemoryExtractor:
    """
    Get or create global memory extractor instance.

    IMPORTANT: The db session is refreshed on every call to prevent stale session
    issues in Celery worker environments where tasks close their sessions after
    completion but the singleton persists across tasks.

    Args:
        db: SQLAlchemy session (required)

    Returns:
        ConversationMemoryExtractor instance
    """
    global _memory_extractor

    if db is None:
        raise ValueError("Database session required for memory extractor")

    if _memory_extractor is None:
        _memory_extractor = ConversationMemoryExtractor(db)
        logger.info("Initialized global memory extractor")
    else:
        # Always refresh the db session to prevent stale session errors
        # in Celery workers where tasks close their sessions after completion
        _memory_extractor.db = db

    return _memory_extractor


def reset_memory_extractor():
    """Reset global memory extractor (for testing)."""
    global _memory_extractor
    _memory_extractor = None

