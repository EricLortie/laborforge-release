"""
Ontology Extraction Service

Extracts ontology entities from conversations and documents using LLM.
Integrates with scheduled job system for batch processing.

MULTI-TENANT: All operations are scoped to a specific ecosystem.
"""

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from modules.models import (
    Conversation,
    Message,
    EcosystemDocument,
    EcosystemDocumentChunk,
    OntologyExtractionLog,
)
from modules.conversations.extraction_evidence import filter_extraction_messages
from modules.services.ontology_service import OntologyService
from modules.services.unified_cost_service import UnifiedCostService, UsageRecord, MODALITY_LLM

logger = logging.getLogger(__name__)


class ProviderUnavailableError(RuntimeError):
    """Raised when the LLM provider is unavailable (e.g. circuit breaker open).

    Signals that an extraction was *skipped and remains pending* — distinct from
    a genuine empty extraction. Callers record the log as ``skipped`` (retryable)
    instead of ``completed``, so the 24h dedup in
    ``process_pending_ontology_extractions`` re-attempts the source once the
    provider recovers rather than treating the no-op as "already extracted".
    """


class OntologyExtractionService:
    """
    Extracts entities from conversations and documents.
    Integrates with scheduled job system.

    MULTI-TENANT: Each instance is scoped to a single ecosystem.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        agent_id: Optional[int] = None
    ):
        """
        Initialize extraction service.

        Args:
            db: SQLAlchemy session
            ecosystem_id: Ecosystem this service operates within
            agent_id: Optional agent performing extraction
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        self.ontology_service = OntologyService(db, ecosystem_id)

    def extract_from_conversation(
        self,
        conversation_id: int,
        trigger_type: str = "manual"
    ) -> dict:
        """
        Extract entities from a single conversation.

        Args:
            conversation_id: Conversation to extract from
            trigger_type: "manual", "scheduled_job", "real_time"

        Returns:
            Result dict with extraction statistics
        """
        log = OntologyExtractionLog(
            ecosystem_id=self.ecosystem_id,
            trigger_type=trigger_type,
            trigger_id=str(conversation_id),
            source_type="conversation",
            source_id=str(conversation_id),
            agent_id=self.agent_id,
            status="running"
        )
        self.db.add(log)
        self.db.commit()

        try:
            # Get conversation messages
            messages = self.db.query(Message).filter(
                Message.conversation_id == conversation_id
            ).order_by(Message.created_at).all()

            if not messages:
                log.status = "completed"
                log.completed_at = datetime.now(timezone.utc)
                log.entities_found = 0
                self.db.commit()
                return {
                    "success": True,
                    "entities_created": 0,
                    "entities_updated": 0,
                    "relationships_created": 0,
                    "log_id": log.id,
                    "message": "No messages in conversation"
                }

            evidence_messages = filter_extraction_messages(messages)
            if not evidence_messages:
                log.status = "completed"
                log.completed_at = datetime.now(timezone.utc)
                log.entities_found = 0
                self.db.commit()
                return {
                    "success": True,
                    "entities_created": 0,
                    "entities_updated": 0,
                    "relationships_created": 0,
                    "log_id": log.id,
                    "message": "No extraction-eligible conversation messages"
                }

            # Combine only evidence-bearing message content
            text = "\n\n".join([
                f"{m.role}: {m.content}"
                for m in evidence_messages
                if m.content
            ])

            log.source_text_length = len(text)

            # Extract entities using LLM
            start_time = datetime.now(timezone.utc)
            try:
                extracted = self._extract_with_llm(text)
            except ProviderUnavailableError as e:
                # Provider unavailable (circuit breaker open): record as skipped,
                # NOT completed, so the 24h dedup retries this source once the
                # provider recovers instead of treating the no-op as extracted.
                log.status = "skipped"
                log.error_message = str(e)
                log.completed_at = datetime.now(timezone.utc)
                self.db.commit()
                logger.info(
                    f"Ontology extraction skipped for conversation {conversation_id}: {e}"
                )
                return {
                    "success": False,
                    "skipped": True,
                    "reason": "provider_unavailable",
                    "log_id": log.id,
                }

            # Process results
            entities_created = 0
            entities_updated = 0
            entities_skipped = 0
            relationships_created = 0

            entity_id_map = {}  # Map name -> entity_id for relationship creation
            entities_with_context = 0  # Track chunk coverage

            for entity_data in extracted.get("entities", []):
                try:
                    context = self._ground_source_context(
                        entity_data.get("context"),
                        text,
                        entity_data.get("name"),
                    )
                    if not context:
                        entities_skipped += 1
                        continue
                    result = self.ontology_service.add_entity(
                        entity_type=entity_data["entity_type"],
                        name=entity_data["name"],
                        properties=entity_data.get("properties", {}),
                        description=entity_data.get("description"),
                        source_type="conversation",
                        source_id=str(conversation_id),
                        source_context=context,
                        extracted_by_agent_id=self.agent_id,
                        confidence=entity_data.get("confidence", 0.8)
                    )
                    entity_id_map[entity_data["name"].lower()] = result["id"]
                    if result.get("created"):
                        entities_created += 1
                    else:
                        entities_updated += 1
                    # Track chunk coverage
                    if context and len(context.strip()) > 0:
                        entities_with_context += 1
                except ValueError as e:
                    logger.warning(f"Invalid entity type: {e}")
                    entities_skipped += 1
                except Exception as e:
                    logger.warning(f"Failed to add entity: {e}")
                    entities_skipped += 1

            # Create relationships
            for rel_data in extracted.get("relationships", []):
                source_name = rel_data.get("source_name", "").lower()
                target_name = rel_data.get("target_name", "").lower()
                source_id = entity_id_map.get(source_name)
                target_id = entity_id_map.get(target_name)

                if source_id and target_id:
                    try:
                        self.ontology_service.add_relationship(
                            source_entity_id=source_id,
                            target_entity_id=target_id,
                            relationship_type=rel_data["relationship_type"],
                            source_type="conversation",
                            source_id=str(conversation_id),
                            extracted_by_agent_id=self.agent_id,
                            confidence=rel_data.get("confidence", 0.8)
                        )
                        relationships_created += 1
                    except ValueError as e:
                        logger.warning(f"Invalid relationship: {e}")
                    except Exception as e:
                        logger.warning(f"Failed to add relationship: {e}")

            # Run relationship inference for newly created entities
            relationships_inferred = 0
            if entities_created > 0:
                try:
                    inference_result = self.ontology_service.infer_relationships(
                        list(entity_id_map.values())
                    )
                    relationships_inferred = inference_result.get("inferred_count", 0)
                except Exception as e:
                    logger.warning(f"Relationship inference failed: {e}")

            # Update log
            log.entities_found = len(extracted.get("entities", []))
            log.entities_created = entities_created
            log.entities_updated = entities_updated
            log.entities_skipped = entities_skipped
            log.entities_with_context = entities_with_context
            log.relationships_found = len(extracted.get("relationships", []))
            log.relationships_created = relationships_created
            log.relationships_inferred = relationships_inferred
            log.extraction_duration_ms = int(
                (datetime.now(timezone.utc) - start_time).total_seconds() * 1000
            )
            log.status = "completed"
            log.completed_at = datetime.now(timezone.utc)
            self.db.commit()

            return {
                "success": True,
                "entities_created": entities_created,
                "entities_updated": entities_updated,
                "entities_skipped": entities_skipped,
                "entities_with_context": entities_with_context,
                "relationships_created": relationships_created,
                "relationships_inferred": relationships_inferred,
                "log_id": log.id
            }

        except Exception as e:
            log.status = "failed"
            log.error_message = str(e)
            log.completed_at = datetime.now(timezone.utc)
            self.db.commit()
            logger.error(f"Extraction failed for conversation {conversation_id}: {e}")
            return {
                "success": False,
                "error": str(e),
                "log_id": log.id
            }

    def extract_from_recent_conversations(
        self,
        hours: int = 24,
        limit: int = 100
    ) -> dict:
        """
        Extract entities from conversations in the last N hours.
        Used by scheduled job.

        Args:
            hours: Look back period
            limit: Maximum conversations to process

        Returns:
            Aggregate result statistics
        """
        since = datetime.now(timezone.utc) - timedelta(hours=hours)

        # Get conversations that haven't been processed recently
        # (check extraction log to avoid re-processing)
        processed_ids = set(
            row[0] for row in
            self.db.query(OntologyExtractionLog.source_id).filter(
                OntologyExtractionLog.ecosystem_id == self.ecosystem_id,
                OntologyExtractionLog.source_type == "conversation",
                OntologyExtractionLog.status == "completed",
                OntologyExtractionLog.started_at >= since
            ).all()
        )

        conversations = self.db.query(Conversation).filter(
            Conversation.ecosystem_id == self.ecosystem_id,
            Conversation.updated_at >= since
        ).order_by(Conversation.updated_at.desc()).limit(limit * 2).all()

        # Filter out already processed
        conversations = [
            c for c in conversations
            if str(c.id) not in processed_ids
        ][:limit]

        results = {
            "conversations_processed": 0,
            "conversations_skipped": len(processed_ids),
            "total_entities_created": 0,
            "total_entities_updated": 0,
            "total_relationships_created": 0,
            "errors": []
        }

        for conv in conversations:
            try:
                result = self.extract_from_conversation(
                    conv.id,
                    trigger_type="scheduled_job"
                )
                if result.get("success"):
                    results["conversations_processed"] += 1
                    results["total_entities_created"] += result.get("entities_created", 0)
                    results["total_entities_updated"] += result.get("entities_updated", 0)
                    results["total_relationships_created"] += result.get("relationships_created", 0)
                else:
                    results["errors"].append({
                        "conversation_id": conv.id,
                        "error": result.get("error", "Unknown error")
                    })
            except Exception as e:
                results["errors"].append({
                    "conversation_id": conv.id,
                    "error": str(e)
                })

        return results

    def _ground_source_context(
        self,
        context: Optional[str],
        source_text: str,
        entity_name: Optional[str] = None,
    ) -> Optional[str]:
        """Return a context snippet that is present in the filtered source text."""
        source_text = source_text or ""
        normalized_source = " ".join(source_text.split()).lower()
        candidate = " ".join(str(context or "").split())
        if candidate and candidate.lower() in normalized_source:
            return candidate[:1000]

        entity_name = str(entity_name or "").strip()
        if entity_name:
            entity_lower = entity_name.lower()
            for line in source_text.splitlines():
                if entity_lower in line.lower():
                    return line.strip()[:1000]

        return None

    def extract_from_document(
        self,
        document_id: int,
        trigger_type: str = "manual"
    ) -> dict:
        """
        Extract entities from a document.

        Args:
            document_id: Document to extract from
            trigger_type: "manual", "scheduled_job", "on_upload"

        Returns:
            Result dict with extraction statistics
        """
        document = self.db.query(EcosystemDocument).filter(
            EcosystemDocument.id == document_id,
            EcosystemDocument.ecosystem_id == self.ecosystem_id
        ).first()

        if not document:
            return {
                "success": False,
                "error": f"Document {document_id} not found"
            }

        log = OntologyExtractionLog(
            ecosystem_id=self.ecosystem_id,
            trigger_type=trigger_type,
            trigger_id=str(document_id),
            source_type="document",
            source_id=str(document_id),
            agent_id=self.agent_id,
            status="running"
        )
        self.db.add(log)
        self.db.commit()

        try:
            # Get document content from chunks
            chunks = self.db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == document.id
            ).order_by(EcosystemDocumentChunk.chunk_index).all()

            text = "\n\n".join([c.content for c in chunks if c.content])

            if not text:
                log.status = "completed"
                log.completed_at = datetime.now(timezone.utc)
                log.entities_found = 0
                self.db.commit()
                return {
                    "success": True,
                    "entities_created": 0,
                    "entities_updated": 0,
                    "relationships_created": 0,
                    "log_id": log.id,
                    "message": "No content in document"
                }

            log.source_text_length = len(text)

            # Extract entities
            start_time = datetime.now(timezone.utc)
            try:
                extracted = self._extract_with_llm(text)
            except ProviderUnavailableError as e:
                # Provider unavailable: record as skipped (retryable), not completed.
                log.status = "skipped"
                log.error_message = str(e)
                log.completed_at = datetime.now(timezone.utc)
                self.db.commit()
                logger.info(
                    f"Ontology extraction skipped for document {document_id}: {e}"
                )
                return {
                    "success": False,
                    "skipped": True,
                    "reason": "provider_unavailable",
                    "log_id": log.id,
                }

            # Process results (similar to conversation extraction)
            entities_created = 0
            entities_updated = 0
            entities_skipped = 0
            entities_with_context = 0
            relationships_created = 0

            entity_id_map = {}

            for entity_data in extracted.get("entities", []):
                try:
                    context = self._ground_source_context(
                        entity_data.get("context"),
                        text,
                        entity_data.get("name"),
                    )
                    if not context:
                        entities_skipped += 1
                        continue
                    result = self.ontology_service.add_entity(
                        entity_type=entity_data["entity_type"],
                        name=entity_data["name"],
                        properties=entity_data.get("properties", {}),
                        description=entity_data.get("description"),
                        source_type="document",
                        source_id=str(document_id),
                        source_context=context,
                        extracted_by_agent_id=self.agent_id,
                        confidence=entity_data.get("confidence", 0.8)
                    )
                    entity_id_map[entity_data["name"].lower()] = result["id"]
                    if result.get("created"):
                        entities_created += 1
                    else:
                        entities_updated += 1
                    if context and len(context.strip()) > 0:
                        entities_with_context += 1
                except ValueError as e:
                    logger.warning(f"Invalid entity type: {e}")
                    entities_skipped += 1
                except Exception as e:
                    logger.warning(f"Failed to add entity: {e}")
                    entities_skipped += 1

            # Create relationships
            for rel_data in extracted.get("relationships", []):
                source_name = rel_data.get("source_name", "").lower()
                target_name = rel_data.get("target_name", "").lower()
                source_id = entity_id_map.get(source_name)
                target_id = entity_id_map.get(target_name)

                if source_id and target_id:
                    try:
                        self.ontology_service.add_relationship(
                            source_entity_id=source_id,
                            target_entity_id=target_id,
                            relationship_type=rel_data["relationship_type"],
                            source_type="document",
                            source_id=str(document_id),
                            extracted_by_agent_id=self.agent_id,
                            confidence=rel_data.get("confidence", 0.8)
                        )
                        relationships_created += 1
                    except Exception as e:
                        logger.warning(f"Failed to add relationship: {e}")

            # Run relationship inference for newly created entities
            relationships_inferred = 0
            if entities_created > 0:
                try:
                    inference_result = self.ontology_service.infer_relationships(
                        list(entity_id_map.values())
                    )
                    relationships_inferred = inference_result.get("inferred_count", 0)
                except Exception as e:
                    logger.warning(f"Relationship inference failed: {e}")

            # Update log
            log.entities_found = len(extracted.get("entities", []))
            log.entities_created = entities_created
            log.entities_updated = entities_updated
            log.entities_skipped = entities_skipped
            log.entities_with_context = entities_with_context
            log.relationships_found = len(extracted.get("relationships", []))
            log.relationships_created = relationships_created
            log.relationships_inferred = relationships_inferred
            log.extraction_duration_ms = int(
                (datetime.now(timezone.utc) - start_time).total_seconds() * 1000
            )
            log.status = "completed"
            log.completed_at = datetime.now(timezone.utc)
            self.db.commit()

            return {
                "success": True,
                "entities_created": entities_created,
                "entities_updated": entities_updated,
                "entities_skipped": entities_skipped,
                "entities_with_context": entities_with_context,
                "relationships_created": relationships_created,
                "relationships_inferred": relationships_inferred,
                "log_id": log.id
            }

        except Exception as e:
            log.status = "failed"
            log.error_message = str(e)
            log.completed_at = datetime.now(timezone.utc)
            self.db.commit()
            logger.error(f"Extraction failed for document {document_id}: {e}")
            return {
                "success": False,
                "error": str(e),
                "log_id": log.id
            }

    def _extract_with_llm(self, text: str) -> dict:
        """
        Extract entities and relationships from text using LLM.

        Args:
            text: Text to analyze

        Returns:
            Dict with "entities" and "relationships" lists
        """
        # Get ontology schema
        ontology = self.ontology_service.get_active_ontology()
        if not ontology:
            return {"entities": [], "relationships": []}

        entity_types = ontology.get("entity_types", [])
        relationship_types = ontology.get("relationship_types", [])
        extraction_config = ontology.get("extraction_config", {})

        min_confidence = extraction_config.get("min_confidence", 0.7)
        max_entities = extraction_config.get("max_entities_per_extraction", 50)

        # Gate on provider health BEFORE spending an LLM call. Without this the
        # hourly batch fires up to ~360 calls straight into an open circuit
        # breaker; each fast-fails to "{}" and is recorded as a "completed"
        # extraction with 0 entities, which the 24h dedup then treats as
        # "already done" — silently poisoning the backlog. Raising here lets the
        # caller record the log as "skipped" (retryable) instead.
        provider, model = self._resolve_provider_model()
        if not provider or not model:
            logger.warning(
                f"No chat model configured for ecosystem {self.ecosystem_id}; "
                "skipping ontology extraction"
            )
            return {"entities": [], "relationships": []}

        from modules.services.provider_health_service import is_provider_healthy
        if not is_provider_healthy(provider, model, self.ecosystem_id):
            raise ProviderUnavailableError(
                f"provider {provider}/{model} unavailable (circuit breaker open)"
            )

        # Fit the conversation text (the variable blob) to the model window
        # before assembling the prompt — the entity/relationship-type schema is
        # the fixed overhead. A long conversation otherwise overflows a small
        # local window, the call is refused, and extraction silently records an
        # empty "completed" result that the 24h dedup then treats as done.
        # fit_to_budget is fail-open. See docs/architecture/PROMPT_BUDGET_UNIFICATION.md.
        from modules.conversations.budget_fit import fit_to_budget

        _scaffold = self._build_extraction_prompt(
            "", entity_types, relationship_types, extraction_config
        )
        _fit = fit_to_budget(
            text,
            model=model,
            provider=provider,
            fixed_overhead_text=_scaffold,
            ecosystem_id=self.ecosystem_id,
            db=getattr(self, "db", None),
            operation="ontology_extract",
        )
        text = _fit.text if _fit.fit else text

        # Build extraction prompt with config
        prompt = self._build_extraction_prompt(
            text, entity_types, relationship_types, extraction_config
        )

        # Call LLM
        try:
            response = self._call_llm(prompt)
            extracted = self._parse_extraction_response(response)

            # An empty result while the breaker is now open means the provider
            # tripped mid-extraction. Treat as unavailable (retryable) rather
            # than a genuine empty extraction, so we don't record a false
            # "completed" that suppresses re-extraction for 24h.
            if not extracted.get("entities") and not is_provider_healthy(
                provider, model, self.ecosystem_id
            ):
                raise ProviderUnavailableError(
                    f"provider {provider}/{model} became unavailable during extraction"
                )

            # Filter by confidence
            extracted["entities"] = [
                e for e in extracted.get("entities", [])
                if e.get("confidence", 0) >= min_confidence
            ][:max_entities]

            extracted["relationships"] = [
                r for r in extracted.get("relationships", [])
                if r.get("confidence", 0) >= min_confidence
            ]

            return extracted

        except ProviderUnavailableError:
            raise
        except Exception as e:
            logger.error(f"LLM extraction failed: {e}")
            return {"entities": [], "relationships": []}

    def _build_extraction_prompt(
        self,
        text: str,
        entity_types: list[dict],
        relationship_types: list[dict],
        extraction_config: Optional[dict] = None
    ) -> str:
        """Build prompt for LLM entity extraction.

        Args:
            text: Text to analyze
            entity_types: Valid entity type definitions
            relationship_types: Valid relationship type definitions
            extraction_config: Extraction configuration from ontology schema

        Returns:
            Formatted prompt for LLM
        """
        extraction_config = extraction_config or {}

        # Get config values
        min_confidence = extraction_config.get("min_confidence", 0.7)
        max_entities = extraction_config.get("max_entities_per_extraction", 50)
        focus_types = extraction_config.get("focus_entity_types", [])
        exclude_types = extraction_config.get("exclude_entity_types", [])
        include_context = extraction_config.get("include_source_context", True)

        # Build entity type descriptions (filtering if focus_types specified)
        entity_descriptions = []
        for e in entity_types:
            type_name = e['name']
            # Skip excluded types
            if type_name in exclude_types:
                continue
            # If focus_types specified, only include those
            if focus_types and type_name not in focus_types:
                continue
            props = ", ".join(p["name"] for p in e.get("properties", [])[:5])
            desc = f"- {type_name}: {e.get('description', 'No description')}"
            if props:
                desc += f" (key properties: {props})"
            entity_descriptions.append(desc)

        # Build relationship type descriptions
        rel_descriptions = []
        for r in relationship_types:
            domain = r.get("domain", "*")
            range_type = r.get("range", "*")
            desc = f"- {r['name']}: {r.get('description', '')} ({domain} -> {range_type})"
            rel_descriptions.append(desc)

        # Truncate text if too long (configurable)
        max_text_length = extraction_config.get("max_text_length", 8000)
        if len(text) > max_text_length:
            text = text[:max_text_length] + "\n\n[Text truncated...]"

        # Build context instruction
        context_instruction = ""
        if include_context:
            context_instruction = '"context": "The text snippet where this was found"'

        # Build focus instruction
        focus_instruction = ""
        if focus_types:
            focus_instruction = f"\nPrioritize extracting these entity types: {', '.join(focus_types)}"

        return f"""Extract entities and relationships from the following text according to this ontology schema.

## Entity Types:
{chr(10).join(entity_descriptions)}

## Relationship Types:
{chr(10).join(rel_descriptions)}

## Text to Analyze:
{text}

## Instructions:
1. Identify all entities that match the defined entity types
2. Extract their properties according to the schema
3. Identify relationships between entities
4. Assign a confidence score (0.0-1.0) to each extraction
5. Return results as JSON
6. Only include extractions with confidence >= {min_confidence}
7. Return at most {max_entities} entities{focus_instruction}

## Response Format (return ONLY valid JSON):
{{
  "entities": [
    {{
      "entity_type": "Person",
      "name": "John Smith",
      "description": "A brief description",
      "properties": {{"role": "engineer"}},
      "confidence": 0.9{', ' + context_instruction if include_context else ''}
    }}
  ],
  "relationships": [
    {{
      "source_name": "John Smith",
      "target_name": "Acme Corp",
      "relationship_type": "works_for",
      "confidence": 0.85
    }}
  ]
}}

Only include entities and relationships you are confident about (>={min_confidence} confidence).
Respond with ONLY the JSON, no markdown code blocks or explanation."""

    def _resolve_provider_model(self) -> tuple[Optional[str], Optional[str]]:
        """Resolve the (provider, model) for text_generation in this ecosystem.

        Shared by the health gate in ``_extract_with_llm`` and ``_call_llm`` so
        both reason about the same provider/model pair.
        """
        from modules.providers.unified_model_resolver import get_unified_resolver

        resolver = get_unified_resolver()
        # Tier 2 (background_text_generation). Ontology extraction is structured
        # entity/relationship parsing, not conversational chat -- it belongs on the
        # cheaper background tier (deepseek-v4-flash), like the reranker + query-
        # decomposition services. See docs/architecture/LAUNCH_MODELS.md.
        provider = resolver.get_provider_for_capability(
            self.ecosystem_id, capability="background_text_generation"
        )
        model = resolver.get_model_for_capability(
            self.ecosystem_id, capability="background_text_generation"
        )
        return provider, model

    def _call_llm(self, prompt: str) -> str:
        """Call LLM for extraction."""
        try:
            from modules.providers.factory import get_llm_client

            provider, model = self._resolve_provider_model()

            if not provider or not model:
                logger.warning(f"No chat model configured for ecosystem {self.ecosystem_id}")
                return "{}"

            # Build config for LLM client
            cfg = {
                "providers": {
                    provider: {
                        "chat_model": model,
                    }
                }
            }

            client = get_llm_client(provider, cfg, ecosystem_id=self.ecosystem_id)

            # Call chat completion. Wrap in call_context so the litellm cost
            # callback attributes the resulting cost row to this ecosystem.
            # The explicit record_usage that lived here would now duplicate
            # the callback row and was removed.
            messages = [
                {"role": "system", "content": "You are an entity extraction assistant. Extract structured data from text and return valid JSON only."},
                {"role": "user", "content": prompt}
            ]

            from modules.providers.litellm_cost_callback import call_context
            with call_context(
                ecosystem_id=self.ecosystem_id,
                operation="ontology.extraction",
            ):
                response = client.chat(messages)

            # Extract content from response
            if hasattr(response, "content"):
                return response.content
            elif isinstance(response, dict):
                return response.get("content", response.get("message", "{}"))
            else:
                return str(response)

        except Exception as e:
            logger.error(f"LLM call failed: {e}")
            return "{}"

    def _parse_extraction_response(self, response: str) -> dict:
        """Parse LLM extraction response.

        Fail policy: FAIL_OPEN — return ``{"entities": [], "relationships": []}``
        on parse failure. Ontology extraction is opportunistic: a malformed
        response silently drops the extraction rather than blocking the
        ingestion pipeline. Operators see fail-open frequency via
        ``[CLASSIFIER_JSON] source=services.ontology_extraction`` INFO logs.
        """
        from modules.utils.classifier_json import (
            FailMode,
            extract_classifier_json,
        )

        result = extract_classifier_json(
            response,
            source="services.ontology_extraction",
            fail_mode=FailMode.FAIL_OPEN,
        )
        if result.ok and isinstance(result.data, dict):
            return result.data
        return {"entities": [], "relationships": []}

    def get_extraction_history(
        self,
        source_type: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50
    ) -> list[dict]:
        """
        Get extraction history for this ecosystem.

        Args:
            source_type: Filter by "conversation" or "document"
            status: Filter by "completed", "failed", "running"
            limit: Maximum records to return

        Returns:
            List of extraction log dicts
        """
        q = self.db.query(OntologyExtractionLog).filter(
            OntologyExtractionLog.ecosystem_id == self.ecosystem_id
        )

        if source_type:
            q = q.filter(OntologyExtractionLog.source_type == source_type)
        if status:
            q = q.filter(OntologyExtractionLog.status == status)

        logs = q.order_by(OntologyExtractionLog.started_at.desc()).limit(limit).all()

        return [
            {
                "id": log.id,
                "trigger_type": log.trigger_type,
                "source_type": log.source_type,
                "source_id": log.source_id,
                "status": log.status,
                "entities_found": log.entities_found,
                "entities_created": log.entities_created,
                "entities_updated": log.entities_updated,
                "relationships_found": log.relationships_found,
                "relationships_created": log.relationships_created,
                "extraction_duration_ms": log.extraction_duration_ms,
                "error_message": log.error_message,
                "started_at": log.started_at.isoformat() if log.started_at else None,
                "completed_at": log.completed_at.isoformat() if log.completed_at else None
            }
            for log in logs
        ]
