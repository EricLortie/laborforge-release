"""
Schema Proposal Service

Manages the lifecycle of ontology schema proposals for agential ontology evolution.
Enables agents (primarily Ontologist) to propose schema changes that require
approval before being applied.

Follows the request-approval pattern used by MCP server installation requests.

Workflow:
1. Agent proposes change with evidence and confidence score
2. Task created for approver (Admin or designated role)
3. Approver reviews with natural language reasoning
4. If approved, change applied to ontology schema
5. Schema versioned automatically on change
"""

import logging
import re
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from modules.cache_manager import RedisCacheManager
from modules.models import (
    Agent,
    Ecosystem,
    OntologySchemaProposal,
    OntologyVersion,
    Task,
)

logger = logging.getLogger(__name__)


# Confidence threshold for auto-approval consideration
CONFIDENCE_THRESHOLD_HIGH = 0.9
CONFIDENCE_THRESHOLD_STANDARD = 0.75

# Proposal types
PROPOSAL_TYPE_ENTITY_TYPE = "entity_type"
PROPOSAL_TYPE_RELATIONSHIP_TYPE = "relationship_type"
PROPOSAL_TYPE_TERMINOLOGY = "terminology"
PROPOSAL_TYPE_INFERENCE_RULE = "inference_rule"
PROPOSAL_TYPE_BUNDLE = "bundle"

VALID_PROPOSAL_TYPES = {
    PROPOSAL_TYPE_ENTITY_TYPE,
    PROPOSAL_TYPE_RELATIONSHIP_TYPE,
    PROPOSAL_TYPE_TERMINOLOGY,
    PROPOSAL_TYPE_INFERENCE_RULE,
    PROPOSAL_TYPE_BUNDLE,
}

# Status values
STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
STATUS_WITHDRAWN = "withdrawn"
STATUS_APPLIED = "applied"
STATUS_SUPERSEDED = "superseded"


class SchemaProposalService:
    """
    Manages ontology schema proposals and their lifecycle.

    MULTI-TENANT: Each instance is scoped to a specific ecosystem.
    """

    CACHE_TTL_PROPOSALS = 300  # 5 minutes

    def __init__(
        self,
        db: Session,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ):
        """
        Initialize schema proposal service.

        Args:
            db: SQLAlchemy session
            ecosystem_id: Ecosystem scope (None for platform-wide)
            agent_id: Agent making proposals/reviews
            user_id: User making proposals/reviews
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        self.user_id = user_id
        self.cache = RedisCacheManager()

    # =========================================================================
    # PROPOSAL CREATION
    # =========================================================================

    def propose_entity_type(
        self,
        name: str,
        description: str,
        properties: list[dict],
        confidence: float,
        evidence: list[str],
        extends: Optional[str] = None,
        similar_to: Optional[list[str]] = None,
        priority: str = "medium",
    ) -> dict:
        """
        Propose a new entity type for the ontology schema.

        Args:
            name: Entity type name (e.g., "Platform_Paradigm")
            description: What this entity type represents
            properties: List of property definitions
                [{"name": "...", "type": "string|text|number|boolean|list|date",
                  "required": True/False, "description": "..."}]
            confidence: Proposer's confidence (0.0-1.0)
            evidence: List of evidence strings supporting the proposal
            extends: Parent entity type if extending (optional)
            similar_to: Similar existing types for dedup check
            priority: "low", "medium", "high", "critical"

        Returns:
            Proposal dict with id and status
        """
        # Validate inputs
        if not name or not name.strip():
            return {"success": False, "error": "Entity type name is required"}

        if not 0.0 <= confidence <= 1.0:
            return {"success": False, "error": "Confidence must be between 0.0 and 1.0"}

        if confidence < CONFIDENCE_THRESHOLD_STANDARD:
            return {
                "success": False,
                "error": f"Confidence {confidence} below threshold {CONFIDENCE_THRESHOLD_STANDARD}. "
                         "Only propose entity types you're confident about."
            }

        # Normalize name
        name = self._normalize_type_name(name)

        # Check for duplicate proposals
        existing = self._find_similar_proposal(PROPOSAL_TYPE_ENTITY_TYPE, name)
        if existing:
            return {
                "success": False,
                "error": f"Similar proposal already exists: {existing.title} (id={existing.id})",
                "existing_proposal_id": existing.id,
            }

        # Check if type already exists in schema
        if self._entity_type_exists(name):
            return {
                "success": False,
                "error": f"Entity type '{name}' already exists in the schema",
            }

        # Build proposal content
        proposal_content = {
            "name": name,
            "description": description,
            "properties": properties,
        }
        if extends:
            proposal_content["extends"] = extends

        # Create proposal
        proposal = OntologySchemaProposal(
            ecosystem_id=self.ecosystem_id,
            proposal_type=PROPOSAL_TYPE_ENTITY_TYPE,
            title=f"Add entity type: {name}",
            description=description,
            proposal_content=proposal_content,
            confidence=confidence,
            evidence=evidence or [],
            similar_existing=similar_to or [],
            priority=priority,
            proposed_by_agent_id=self.agent_id,
            proposed_by_user_id=self.user_id,
            status=STATUS_PENDING,
        )

        self.db.add(proposal)
        self.db.flush()

        # Create approval task
        task = self._create_approval_task(proposal)
        if task:
            proposal.task_id = task.id

        self.db.commit()

        logger.info(
            f"[SCHEMA_PROPOSAL] Created entity type proposal: {name} "
            f"(id={proposal.id}, confidence={confidence})"
        )

        return {
            "success": True,
            "proposal_id": proposal.id,
            "title": proposal.title,
            "status": proposal.status,
            "task_id": task.id if task else None,
            "message": f"Proposal created. Awaiting review.",
        }

    def propose_relationship_type(
        self,
        name: str,
        domain: str,
        range_type: str,
        description: str,
        confidence: float,
        evidence: list[str],
        inverse_of: Optional[str] = None,
        similar_to: Optional[list[str]] = None,
        priority: str = "medium",
    ) -> dict:
        """
        Propose a new relationship type for the ontology schema.

        Args:
            name: Relationship type name (e.g., "paradigm_of")
            domain: Source entity type (or "*" for any)
            range_type: Target entity type (or "*" for any)
            description: What this relationship represents
            confidence: Proposer's confidence (0.0-1.0)
            evidence: List of evidence strings
            inverse_of: Inverse relationship name (optional)
            similar_to: Similar existing types for dedup check
            priority: "low", "medium", "high", "critical"

        Returns:
            Proposal dict with id and status
        """
        if not name or not name.strip():
            return {"success": False, "error": "Relationship type name is required"}

        if not 0.0 <= confidence <= 1.0:
            return {"success": False, "error": "Confidence must be between 0.0 and 1.0"}

        if confidence < CONFIDENCE_THRESHOLD_STANDARD:
            return {
                "success": False,
                "error": f"Confidence {confidence} below threshold {CONFIDENCE_THRESHOLD_STANDARD}."
            }

        # Normalize name
        name = self._normalize_relationship_name(name)

        # Check for duplicates
        existing = self._find_similar_proposal(PROPOSAL_TYPE_RELATIONSHIP_TYPE, name)
        if existing:
            return {
                "success": False,
                "error": f"Similar proposal already exists: {existing.title}",
                "existing_proposal_id": existing.id,
            }

        if self._relationship_type_exists(name):
            return {
                "success": False,
                "error": f"Relationship type '{name}' already exists",
            }

        proposal_content = {
            "name": name,
            "domain": domain,
            "range": range_type,
            "description": description,
        }
        if inverse_of:
            proposal_content["inverse_of"] = inverse_of

        proposal = OntologySchemaProposal(
            ecosystem_id=self.ecosystem_id,
            proposal_type=PROPOSAL_TYPE_RELATIONSHIP_TYPE,
            title=f"Add relationship type: {name}",
            description=description,
            proposal_content=proposal_content,
            confidence=confidence,
            evidence=evidence or [],
            similar_existing=similar_to or [],
            priority=priority,
            proposed_by_agent_id=self.agent_id,
            proposed_by_user_id=self.user_id,
            status=STATUS_PENDING,
        )

        self.db.add(proposal)
        self.db.flush()

        task = self._create_approval_task(proposal)
        if task:
            proposal.task_id = task.id

        self.db.commit()

        logger.info(
            f"[SCHEMA_PROPOSAL] Created relationship type proposal: {name} "
            f"(id={proposal.id})"
        )

        return {
            "success": True,
            "proposal_id": proposal.id,
            "title": proposal.title,
            "status": proposal.status,
            "task_id": task.id if task else None,
        }

    def propose_terminology(
        self,
        mappings: dict[str, str],
        confidence: float,
        evidence: list[str],
        preserve_source_term: bool = True,
        priority: str = "medium",
    ) -> dict:
        """
        Propose terminology mappings for the ontology.

        Args:
            mappings: Dict of alias -> canonical mappings
                {"agent platform": "autonomous_ai_ecosystem", ...}
            confidence: Proposer's confidence (0.0-1.0)
            evidence: List of evidence strings
            preserve_source_term: Whether to track original phrasing
            priority: "low", "medium", "high", "critical"

        Returns:
            Proposal dict with id and status
        """
        if not mappings:
            return {"success": False, "error": "At least one mapping is required"}

        if not 0.0 <= confidence <= 1.0:
            return {"success": False, "error": "Confidence must be between 0.0 and 1.0"}

        # Normalize mappings
        normalized_mappings = {}
        for alias, canonical in mappings.items():
            normalized_alias = alias.lower().strip()
            normalized_canonical = canonical.lower().strip()
            normalized_mappings[normalized_alias] = normalized_canonical

        proposal_content = {
            "mappings": normalized_mappings,
            "preserve_source_term": preserve_source_term,
        }

        # Generate descriptive title
        sample_mappings = list(normalized_mappings.items())[:3]
        mapping_preview = ", ".join(f"{a}->{c}" for a, c in sample_mappings)
        if len(normalized_mappings) > 3:
            mapping_preview += f" (+{len(normalized_mappings) - 3} more)"

        proposal = OntologySchemaProposal(
            ecosystem_id=self.ecosystem_id,
            proposal_type=PROPOSAL_TYPE_TERMINOLOGY,
            title=f"Add terminology: {mapping_preview}",
            description=f"Add {len(normalized_mappings)} terminology mapping(s)",
            proposal_content=proposal_content,
            confidence=confidence,
            evidence=evidence or [],
            similar_existing=[],
            priority=priority,
            proposed_by_agent_id=self.agent_id,
            proposed_by_user_id=self.user_id,
            status=STATUS_PENDING,
        )

        self.db.add(proposal)
        self.db.flush()

        task = self._create_approval_task(proposal)
        if task:
            proposal.task_id = task.id

        self.db.commit()

        logger.info(
            f"[SCHEMA_PROPOSAL] Created terminology proposal with "
            f"{len(normalized_mappings)} mappings (id={proposal.id})"
        )

        return {
            "success": True,
            "proposal_id": proposal.id,
            "title": proposal.title,
            "mappings_count": len(normalized_mappings),
            "status": proposal.status,
            "task_id": task.id if task else None,
        }

    def propose_inference_rule(
        self,
        rule_type: str,
        rule_definition: dict,
        confidence: float,
        evidence: list[str],
        priority: str = "medium",
    ) -> dict:
        """
        Propose a new inference rule.

        Args:
            rule_type: "transitive" or "inverse"
            rule_definition: Rule definition
                transitive: {"from": ["rel1", "rel2"], "to": "inferred_rel"}
                inverse: {"relationship": "works_for", "inverse": "employs"}
            confidence: Proposer's confidence (0.0-1.0)
            evidence: List of evidence strings
            priority: "low", "medium", "high", "critical"

        Returns:
            Proposal dict with id and status
        """
        if rule_type not in ("transitive", "inverse"):
            return {"success": False, "error": "Rule type must be 'transitive' or 'inverse'"}

        if not 0.0 <= confidence <= 1.0:
            return {"success": False, "error": "Confidence must be between 0.0 and 1.0"}

        # Validate rule structure
        if rule_type == "transitive":
            if "from" not in rule_definition or "to" not in rule_definition:
                return {"success": False, "error": "Transitive rule requires 'from' and 'to'"}
            if not isinstance(rule_definition["from"], list) or len(rule_definition["from"]) != 2:
                return {"success": False, "error": "'from' must be a list of 2 relationships"}
            title = f"Add transitive rule: {rule_definition['from']} -> {rule_definition['to']}"
        else:
            if "relationship" not in rule_definition or "inverse" not in rule_definition:
                return {"success": False, "error": "Inverse rule requires 'relationship' and 'inverse'"}
            title = f"Add inverse rule: {rule_definition['relationship']} <-> {rule_definition['inverse']}"

        proposal_content = {
            "rule_type": rule_type,
            "rule": rule_definition,
        }

        proposal = OntologySchemaProposal(
            ecosystem_id=self.ecosystem_id,
            proposal_type=PROPOSAL_TYPE_INFERENCE_RULE,
            title=title,
            description=f"Add {rule_type} inference rule",
            proposal_content=proposal_content,
            confidence=confidence,
            evidence=evidence or [],
            similar_existing=[],
            priority=priority,
            proposed_by_agent_id=self.agent_id,
            proposed_by_user_id=self.user_id,
            status=STATUS_PENDING,
        )

        self.db.add(proposal)
        self.db.flush()

        task = self._create_approval_task(proposal)
        if task:
            proposal.task_id = task.id

        self.db.commit()

        logger.info(f"[SCHEMA_PROPOSAL] Created inference rule proposal (id={proposal.id})")

        return {
            "success": True,
            "proposal_id": proposal.id,
            "title": proposal.title,
            "status": proposal.status,
            "task_id": task.id if task else None,
        }

    # =========================================================================
    # PROPOSAL MANAGEMENT
    # =========================================================================

    def get_proposal(self, proposal_id: int) -> Optional[dict]:
        """Get a proposal by ID."""
        proposal = self.db.query(OntologySchemaProposal).filter(
            OntologySchemaProposal.id == proposal_id
        ).first()

        if not proposal:
            return None

        return self._proposal_to_dict(proposal)

    def list_proposals(
        self,
        status: Optional[str] = None,
        proposal_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict]:
        """
        List proposals with optional filters.

        Args:
            status: Filter by status
            proposal_type: Filter by proposal type
            limit: Max results
            offset: Pagination offset

        Returns:
            List of proposal dicts
        """
        query = self.db.query(OntologySchemaProposal)

        # Scope to ecosystem (or platform-wide if ecosystem_id is None)
        if self.ecosystem_id:
            query = query.filter(or_(
                OntologySchemaProposal.ecosystem_id == self.ecosystem_id,
                OntologySchemaProposal.ecosystem_id.is_(None)
            ))
        else:
            query = query.filter(OntologySchemaProposal.ecosystem_id.is_(None))

        if status:
            query = query.filter(OntologySchemaProposal.status == status)
        if proposal_type:
            query = query.filter(OntologySchemaProposal.proposal_type == proposal_type)

        query = query.order_by(OntologySchemaProposal.created_at.desc())
        query = query.limit(limit).offset(offset)

        return [self._proposal_to_dict(p) for p in query.all()]

    def get_pending_proposals(self) -> list[dict]:
        """Get all pending proposals for review."""
        return self.list_proposals(status=STATUS_PENDING)

    def withdraw_proposal(self, proposal_id: int, reason: Optional[str] = None) -> dict:
        """
        Withdraw a pending proposal.

        Only the proposer can withdraw their own proposals.
        """
        proposal = self.db.query(OntologySchemaProposal).filter(
            OntologySchemaProposal.id == proposal_id
        ).first()

        if not proposal:
            return {"success": False, "error": "Proposal not found"}

        if proposal.status != STATUS_PENDING:
            return {"success": False, "error": f"Cannot withdraw proposal in status '{proposal.status}'"}

        # Check ownership
        if self.agent_id and proposal.proposed_by_agent_id != self.agent_id:
            return {"success": False, "error": "Can only withdraw your own proposals"}
        if self.user_id and proposal.proposed_by_user_id != self.user_id:
            return {"success": False, "error": "Can only withdraw your own proposals"}

        proposal.status = STATUS_WITHDRAWN
        proposal.review_reasoning = reason or "Withdrawn by proposer"
        proposal.reviewed_at = datetime.now(timezone.utc)

        self.db.commit()

        logger.info(f"[SCHEMA_PROPOSAL] Proposal {proposal_id} withdrawn")

        return {"success": True, "proposal_id": proposal_id, "status": STATUS_WITHDRAWN}

    # =========================================================================
    # PROPOSAL REVIEW
    # =========================================================================

    def review_proposal(
        self,
        proposal_id: int,
        decision_reasoning: str,
    ) -> dict:
        """
        Review and decide on a proposal using natural language reasoning.

        The decision (approve/reject) is inferred from the reasoning text.

        Args:
            proposal_id: Proposal to review
            decision_reasoning: Natural language explanation of decision

        Returns:
            Review result with inferred decision
        """
        proposal = self.db.query(OntologySchemaProposal).filter(
            OntologySchemaProposal.id == proposal_id
        ).first()

        if not proposal:
            return {"success": False, "error": "Proposal not found"}

        if proposal.status != STATUS_PENDING:
            return {"success": False, "error": f"Proposal already {proposal.status}"}

        # Infer decision from reasoning
        decision = self._infer_decision(decision_reasoning)

        proposal.review_reasoning = decision_reasoning
        proposal.reviewed_at = datetime.now(timezone.utc)
        proposal.reviewed_by_agent_id = self.agent_id
        proposal.reviewed_by_user_id = self.user_id

        if decision == "approve":
            proposal.status = STATUS_APPROVED
            message = "Proposal approved. Ready for application."
        elif decision == "reject":
            proposal.status = STATUS_REJECTED
            message = "Proposal rejected."
        else:
            # Ambiguous - keep pending and ask for clarification
            return {
                "success": False,
                "error": "Could not determine decision from reasoning. "
                         "Please clearly state 'approve' or 'reject' in your reasoning.",
                "inferred_decision": decision,
            }

        self.db.commit()

        logger.info(
            f"[SCHEMA_PROPOSAL] Proposal {proposal_id} {decision}d: "
            f"{decision_reasoning[:100]}..."
        )

        return {
            "success": True,
            "proposal_id": proposal_id,
            "decision": decision,
            "status": proposal.status,
            "message": message,
        }

    def apply_proposal(self, proposal_id: int) -> dict:
        """
        Apply an approved proposal to the ontology schema.

        Creates a new schema version with the changes.
        """
        proposal = self.db.query(OntologySchemaProposal).filter(
            OntologySchemaProposal.id == proposal_id
        ).first()

        if not proposal:
            return {"success": False, "error": "Proposal not found"}

        if proposal.status != STATUS_APPROVED:
            return {
                "success": False,
                "error": f"Proposal must be approved first (current: {proposal.status})"
            }

        # Get current active version
        eco_id = proposal.ecosystem_id or 1  # Default to admin ecosystem for platform
        current_version = self.db.query(OntologyVersion).filter(
            OntologyVersion.ecosystem_id == eco_id,
            OntologyVersion.is_active == True
        ).first()

        if not current_version:
            return {"success": False, "error": "No active ontology version found"}

        # Apply changes to schema
        try:
            new_schema = self._apply_changes_to_schema(
                current_version.schema_json,
                proposal.proposal_type,
                proposal.proposal_content,
            )
        except Exception as e:
            logger.error(f"[SCHEMA_PROPOSAL] Failed to apply proposal: {e}")
            return {"success": False, "error": f"Failed to apply changes: {str(e)}"}

        # Create new version
        old_version = current_version.version
        new_version_number = self._increment_version(old_version)

        new_version = OntologyVersion(
            ecosystem_id=eco_id,
            version=new_version_number,
            base_template=current_version.base_template,
            schema_json=new_schema,
            is_active=True,
            is_draft=False,
            created_by_agent_id=self.agent_id,
            created_by_user_id=self.user_id,
            activated_at=datetime.now(timezone.utc),
        )

        # Deactivate old version
        current_version.is_active = False

        self.db.add(new_version)
        self.db.flush()

        # Update proposal
        proposal.status = STATUS_APPLIED
        proposal.applied_at = datetime.now(timezone.utc)
        proposal.applied_to_version_id = new_version.id
        proposal.rollback_version_id = current_version.id

        self.db.commit()

        # Invalidate schema cache
        cache_key = self.cache.build_key("ontology", "schema", str(eco_id))
        self.cache.delete(cache_key)

        logger.info(
            f"[SCHEMA_PROPOSAL] Applied proposal {proposal_id}: "
            f"v{old_version} -> v{new_version_number}"
        )

        return {
            "success": True,
            "proposal_id": proposal_id,
            "old_version": old_version,
            "new_version": new_version_number,
            "new_version_id": new_version.id,
            "status": STATUS_APPLIED,
        }

    # =========================================================================
    # HELPER METHODS
    # =========================================================================

    def _normalize_type_name(self, name: str) -> str:
        """Normalize entity type name to PascalCase."""
        # Remove special chars, convert to PascalCase
        words = re.split(r'[_\-\s]+', name.strip())
        return ''.join(word.capitalize() for word in words if word)

    def _normalize_relationship_name(self, name: str) -> str:
        """Normalize relationship type name to snake_case."""
        # Convert to snake_case
        name = name.strip().lower()
        name = re.sub(r'[^a-z0-9]+', '_', name)
        name = re.sub(r'_+', '_', name)
        return name.strip('_')

    def _find_similar_proposal(
        self,
        proposal_type: str,
        name: str,
    ) -> Optional[OntologySchemaProposal]:
        """Find existing pending proposal with similar name."""
        name_lower = name.lower()

        proposals = self.db.query(OntologySchemaProposal).filter(
            OntologySchemaProposal.proposal_type == proposal_type,
            OntologySchemaProposal.status == STATUS_PENDING,
        )

        if self.ecosystem_id:
            proposals = proposals.filter(or_(
                OntologySchemaProposal.ecosystem_id == self.ecosystem_id,
                OntologySchemaProposal.ecosystem_id.is_(None)
            ))

        for proposal in proposals.all():
            content = proposal.proposal_content or {}
            existing_name = content.get("name", "").lower()
            if existing_name == name_lower:
                return proposal

        return None

    def _entity_type_exists(self, name: str) -> bool:
        """Check if entity type already exists in schema."""
        eco_id = self.ecosystem_id or 1
        version = self.db.query(OntologyVersion).filter(
            OntologyVersion.ecosystem_id == eco_id,
            OntologyVersion.is_active == True
        ).first()

        if not version:
            return False

        schema = version.schema_json or {}
        entity_types = schema.get("entity_types", [])

        name_lower = name.lower()
        return any(et.get("name", "").lower() == name_lower for et in entity_types)

    def _relationship_type_exists(self, name: str) -> bool:
        """Check if relationship type already exists."""
        eco_id = self.ecosystem_id or 1
        version = self.db.query(OntologyVersion).filter(
            OntologyVersion.ecosystem_id == eco_id,
            OntologyVersion.is_active == True
        ).first()

        if not version:
            return False

        schema = version.schema_json or {}
        rel_types = schema.get("relationship_types", [])

        name_lower = name.lower()
        return any(rt.get("name", "").lower() == name_lower for rt in rel_types)

    def _create_approval_task(self, proposal: OntologySchemaProposal) -> Optional[Task]:
        """Create an approval task for the proposal."""
        import uuid

        try:
            # Find admin agent for the ecosystem
            eco_id = proposal.ecosystem_id or 1
            admin_agent = self.db.query(Agent).filter(
                Agent.ecosystem_id == eco_id,
                Agent.slug == "admin",
                Agent.enabled == True,
            ).first()

            if not admin_agent:
                # Try to find any agent with admin capabilities
                admin_agent = self.db.query(Agent).filter(
                    Agent.ecosystem_id == eco_id,
                    Agent.enabled == True,
                    Agent.is_platform_agent == True,
                ).first()

            if not admin_agent:
                logger.warning(
                    f"[SCHEMA_PROPOSAL] No admin agent found for ecosystem {eco_id}"
                )
                return None

            # Generate unique task ID
            task_id = f"schema_proposal_review_{proposal.id}_{uuid.uuid4().hex[:8]}"

            # Build description
            description = (
                f"Review schema proposal: {proposal.title}\n\n"
                f"From: {'agent' if proposal.proposed_by_agent_id else 'user'}\n"
                f"Type: {proposal.proposal_type}\n"
                f"Confidence: {proposal.confidence}\n"
                f"Priority: {proposal.priority}\n\n"
                f"Evidence:\n" +
                "\n".join(f"- {e}" for e in (proposal.evidence or []))
            )

            # Defensive cap on the embedded content snapshot — store the
            # proposal_id as the source of truth, and only include a small
            # preview directly. Workers can re-fetch full content via
            # SchemaProposal.proposal_content when they actually run.
            _CONTENT_PREVIEW_CHARS = 4000
            proposal_content_preview = proposal.proposal_content
            if isinstance(proposal_content_preview, str) and len(proposal_content_preview) > _CONTENT_PREVIEW_CHARS:
                proposal_content_preview = (
                    proposal_content_preview[:_CONTENT_PREVIEW_CHARS]
                    + f"\n…[truncated; full proposal_content available via proposal_id={proposal.id}]"
                )

            task = Task(
                task_id=task_id,
                ecosystem_id=eco_id,
                created_by="schema_proposal_service",
                provider="internal",
                action_type="schema_proposal_review",
                task_type="agent",
                task_category="workflow",
                description=description,
                input_data={
                    "proposal_id": proposal.id,
                    "proposal_type": proposal.proposal_type,
                    # Preview only — fetch full content from
                    # SchemaProposal.proposal_content via proposal_id.
                    "content_preview": proposal_content_preview,
                },
                priority=proposal.priority or "normal",
                status="pending",
                requires_approval=True,
                created_by_agent_id=proposal.proposed_by_agent_id,
                created_by_user_id=proposal.proposed_by_user_id,
                target_agent_id=admin_agent.id,
            )

            self.db.add(task)
            self.db.flush()

            return task

        except Exception as e:
            logger.error(f"[SCHEMA_PROPOSAL] Failed to create approval task: {e}")
            return None

    def _infer_decision(self, reasoning: str) -> str:
        """Infer approve/reject decision from natural language reasoning."""
        reasoning_lower = reasoning.lower()

        # Strong approval signals
        approve_signals = [
            "i approve", "approve this", "approved", "approving",
            "accept this", "accepting", "accepted",
            "looks good", "makes sense", "well justified",
            "should be added", "recommend approval",
            "the evidence supports", "confident this is needed",
        ]

        # Strong rejection signals
        reject_signals = [
            "i reject", "reject this", "rejected", "rejecting",
            "deny this", "denied", "denying",
            "cannot approve", "should not be added",
            "insufficient evidence", "not convinced",
            "too generic", "already exists", "duplicate",
            "outside scope", "not appropriate",
        ]

        approve_score = sum(1 for s in approve_signals if s in reasoning_lower)
        reject_score = sum(1 for s in reject_signals if s in reasoning_lower)

        if approve_score > reject_score:
            return "approve"
        elif reject_score > approve_score:
            return "reject"
        else:
            return "ambiguous"

    def _apply_changes_to_schema(
        self,
        schema: dict,
        proposal_type: str,
        content: dict,
    ) -> dict:
        """Apply proposal changes to schema, returning new schema."""
        import copy
        new_schema = copy.deepcopy(schema)

        if proposal_type == PROPOSAL_TYPE_ENTITY_TYPE:
            entity_types = new_schema.setdefault("entity_types", [])
            entity_types.append({
                "name": content["name"],
                "description": content.get("description", ""),
                "properties": content.get("properties", []),
                "extends": content.get("extends"),
            })

        elif proposal_type == PROPOSAL_TYPE_RELATIONSHIP_TYPE:
            rel_types = new_schema.setdefault("relationship_types", [])
            rel_types.append({
                "name": content["name"],
                "domain": content.get("domain", "*"),
                "range": content.get("range", "*"),
                "description": content.get("description", ""),
            })

            # Add inverse if specified
            if content.get("inverse_of"):
                rel_types.append({
                    "name": content["inverse_of"],
                    "domain": content.get("range", "*"),
                    "range": content.get("domain", "*"),
                    "description": f"Inverse of {content['name']}",
                })

        elif proposal_type == PROPOSAL_TYPE_TERMINOLOGY:
            terminology = new_schema.setdefault("terminology", {})
            mappings = content.get("mappings", {})
            terminology.update(mappings)

        elif proposal_type == PROPOSAL_TYPE_INFERENCE_RULE:
            inference_rules = new_schema.setdefault("inference_rules", {})
            rule_type = content.get("rule_type")
            rule = content.get("rule", {})

            if rule_type == "transitive":
                transitive_rules = inference_rules.setdefault("transitive_rules", [])
                transitive_rules.append({
                    "from": rule.get("from", []),
                    "to": rule.get("to"),
                })
            elif rule_type == "inverse":
                inverse_rules = inference_rules.setdefault("inverse_rules", {})
                inverse_rules[rule["relationship"]] = rule["inverse"]

        return new_schema

    def _increment_version(self, version: str) -> str:
        """Increment semantic version (patch level)."""
        try:
            parts = version.split(".")
            if len(parts) == 3:
                parts[2] = str(int(parts[2]) + 1)
                return ".".join(parts)
        except (ValueError, IndexError):
            pass
        return f"{version}.1"

    def _proposal_to_dict(self, proposal: OntologySchemaProposal) -> dict:
        """Convert proposal to dict."""
        return {
            "id": proposal.id,
            "ecosystem_id": proposal.ecosystem_id,
            "proposal_type": proposal.proposal_type,
            "title": proposal.title,
            "description": proposal.description,
            "content": proposal.proposal_content,
            "confidence": proposal.confidence,
            "evidence": proposal.evidence,
            "similar_existing": proposal.similar_existing,
            "status": proposal.status,
            "priority": proposal.priority,
            "task_id": proposal.task_id,
            "proposed_by_agent_id": proposal.proposed_by_agent_id,
            "proposed_by_user_id": proposal.proposed_by_user_id,
            "reviewed_by_agent_id": proposal.reviewed_by_agent_id,
            "reviewed_by_user_id": proposal.reviewed_by_user_id,
            "review_reasoning": proposal.review_reasoning,
            "reviewed_at": proposal.reviewed_at.isoformat() if proposal.reviewed_at else None,
            "applied_at": proposal.applied_at.isoformat() if proposal.applied_at else None,
            "applied_to_version_id": proposal.applied_to_version_id,
            "created_at": proposal.created_at.isoformat() if proposal.created_at else None,
        }
