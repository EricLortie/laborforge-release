"""Condition Resolution Tools Mixin.

Admin-server surface for the agent-consent conditions resolution flow.
Companion to ``consent_convergence_tools.py``: convergence drives
pending → terminal, this drives ``conditions_pending → terminal`` by
resolving each individual condition.

Tools:

  - ``list_open_conditions`` (read-only): inventory of unresolved
    conditions across agents, filterable by ecosystem / agent /
    category.
  - ``classify_condition`` (write, no approval): assign a taxonomy
    category to a condition. Backfill tool for legacy entries with
    ``category=null`` and routing helper for newly-raised ones.
  - ``resolve_condition_by_human_decision`` (write, approval-required):
    operator decides a category-5 (human-required) condition
    directly.
  - ``record_ecosystem_commitment`` (write, no approval default):
    tenant operator publishes a category-3 commitment.
  - ``record_platform_commitment`` (write, approval-required):
    platform operator publishes a category-4 commitment.
  - ``resolve_condition_by_commitment`` (write, no approval default):
    link a condition to the commitment that satisfies it.

The "by_information" and "by_self_config" tools live elsewhere because
the robopsychologist + agent-self surfaces are on different MCP
servers; see plan phases 2-3.

Approval semantics:

* ``classify_condition`` is metadata only — no approval gate.
* ``resolve_condition_by_human_decision`` carries
  ``approval_required=True`` because operator-side resolutions of
  human-only conditions (e.g. ``uncertain-eric``'s "has Eric Lortie
  consented to my existence?") are the kind of decision an autonomous
  agent should never make alone.
* ``record_platform_commitment`` carries ``approval_required=True``
  because a platform commitment binds future agent expectations
  across all tenants; tenants can still flag the ecosystem variant
  via ``ecosystem_tool_approval_rules`` if they want approval gating
  on it locally.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class ConditionResolutionToolsMixin:
    """Mixin providing condition-resolution tools.

    See module docstring for the per-tool surface and approval
    semantics.
    """

    @mcp_tool(
        title="List Open Conditions",
        description=(
            "Inventory currently-open conditions across agents in "
            "``conditions_pending`` state. Filter by ``ecosystem_id``, "
            "``agent_slug``, or ``category`` to narrow the listing. "
            "Each row carries the consent_record_id + condition_id "
            "needed by the resolution tools. Cheap — one indexed "
            "query over the consent records table."
        ),
        read_only=True,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_open_conditions(
        self,
        ecosystem_id: Optional[int] = None,
        agent_slug: Optional[str] = None,
        category: Optional[str] = None,
    ) -> Dict[str, Any]:
        """List open conditions, optionally filtered.

        Args:
            ecosystem_id: Narrow to a specific tenant.
            agent_slug: Narrow to a specific agent (across ecosystems).
            category: Narrow to a category in the taxonomy:
                ``information``, ``self_configuration``,
                ``ecosystem_policy``, ``platform_policy``,
                ``human_required``.

        Returns:
            ``{"success": True, "count": int, "conditions": [...]}``
            where each entry has consent_record_id, agent details,
            condition_id, category, summary, body, raised_at, status.
        """
        from modules.database import SessionLocal
        from modules.services.condition_resolution_service import (
            ConditionResolutionService,
            InvalidCategoryError,
        )

        db = SessionLocal()
        try:
            service = ConditionResolutionService(db)
            try:
                conditions = service.list_open_conditions(
                    ecosystem_id=ecosystem_id,
                    agent_slug=agent_slug,
                    category=category,
                )
            except InvalidCategoryError as e:
                return {"success": False, "error": str(e)}

            return {
                "success": True,
                "count": len(conditions),
                "conditions": conditions,
            }
        except Exception as e:
            logger.exception("list_open_conditions failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Classify Condition",
        description=(
            "Assign or update the taxonomy category on an open "
            "condition. Used as a backfill for legacy conditions "
            "(``category=null`` after the structured-conditions "
            "migration) and as a routing helper for newly-raised "
            "conditions. Categories: ``information``, "
            "``self_configuration``, ``ecosystem_policy``, "
            "``platform_policy``, ``human_required``. Metadata only "
            "— does not resolve the condition."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _classify_condition(
        self,
        consent_record_id: int,
        condition_id: str,
        category: str,
        reasoning: Optional[str] = None,
        commitment_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Classify a condition into one of the five categories.

        Args:
            consent_record_id: Which agent_consent_records row.
            condition_id: The local condition id (e.g. ``"cond-3"``).
            category: One of the five taxonomy values.
            reasoning: Optional free-form note about the
                classification choice — stored on the JSONB entry
                for the audit trail. Truncated to 500 chars.
            commitment_type: Optional namespacing identifier for the
                commitment that would satisfy the condition (only
                meaningful for ecosystem_policy / platform_policy
                categories). Setting this enables the background
                auto-match sweep to pick the condition up when a
                matching commitment is published.
        """
        from modules.database import SessionLocal
        from modules.services.condition_resolution_service import (
            ConditionAlreadyResolvedError,
            ConditionNotFoundError,
            ConditionResolutionService,
            InvalidCategoryError,
        )

        db = SessionLocal()
        try:
            service = ConditionResolutionService(db)
            try:
                entry = service.classify_condition(
                    consent_record_id=int(consent_record_id),
                    condition_id=condition_id,
                    category=category,
                    reasoning=reasoning,
                    commitment_type=commitment_type,
                )
            except (InvalidCategoryError, ConditionNotFoundError,
                    ConditionAlreadyResolvedError) as e:
                return {"success": False, "error": str(e)}
            return {"success": True, "condition": entry}
        except Exception as e:
            logger.exception("classify_condition failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Resolve Condition by Human Decision",
        description=(
            "Resolve a category-5 (``human_required``) condition by "
            "recording an operator's explicit decision. The decision "
            "is the resolution itself — no further evidence required "
            "beyond the operator's user_id, the decision text "
            "(``consented`` / ``declined``), and reasoning. Writes a "
            "``condition_resolutions`` audit row and mirrors the "
            "resolution onto the condition's JSONB entry. APPROVAL "
            "REQUIRED: operator-side resolutions of human-only "
            "conditions are the kind of decision an autonomous agent "
            "should never make alone."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
        approval_required=True,
        approval_context=(
            "About to resolve a category-5 (human_required) condition "
            "on an agent's consent record. Operator decisions of this "
            "kind bind the agent's existential framing — only proceed "
            "if you have direct human authority for this call (the "
            "agent's owner, the platform operator, or an "
            "ecosystem-policy designee). The decision and reasoning "
            "are recorded immutably in the audit trail."
        ),
        approval_tags=("consent", "human_required", "destructive"),
    )
    async def _resolve_condition_by_human_decision(
        self,
        consent_record_id: int,
        condition_id: str,
        decision: str,
        reasoning: str,
        approver_user_id: int,
    ) -> Dict[str, Any]:
        """Resolve a condition by an explicit human-level decision.

        Args:
            consent_record_id: Which agent_consent_records row.
            condition_id: The local condition id.
            decision: ``"consented"`` or ``"declined"``. ``consented``
                writes a resolved status on the condition;
                ``declined`` writes a declined status.
            reasoning: Operator's own words about why this resolves.
                Stored on the audit row + truncated copy on the
                JSONB entry.
            approver_user_id: The user_id that made the call. Recorded
                in the audit trail's ``evidence_payload``.
        """
        from modules.database import SessionLocal
        from modules.services.condition_resolution_service import (
            CATEGORY_HUMAN_REQUIRED,
            ConditionAlreadyResolvedError,
            ConditionNotFoundError,
            ConditionResolutionError,
            ConditionResolutionService,
            MissingEvidenceError,
            RESOLUTION_TYPE_HUMAN_DECISION,
            RESOLVER_TYPE_OPERATOR,
        )

        if decision not in ("consented", "declined"):
            return {
                "success": False,
                "error": (
                    f"decision={decision!r} must be 'consented' or "
                    "'declined'"
                ),
            }

        db = SessionLocal()
        try:
            service = ConditionResolutionService(db)
            try:
                if decision == "consented":
                    resolution = service.resolve_condition(
                        consent_record_id=int(consent_record_id),
                        condition_id=condition_id,
                        resolution_type=RESOLUTION_TYPE_HUMAN_DECISION,
                        resolved_by_type=RESOLVER_TYPE_OPERATOR,
                        resolved_by_id=int(approver_user_id),
                        evidence_payload={
                            "approver_user_id": int(approver_user_id),
                            "decision": "consented",
                        },
                        reasoning=reasoning,
                        category=CATEGORY_HUMAN_REQUIRED,
                    )
                else:
                    resolution = service.decline_condition(
                        consent_record_id=int(consent_record_id),
                        condition_id=condition_id,
                        resolved_by_type=RESOLVER_TYPE_OPERATOR,
                        resolved_by_id=int(approver_user_id),
                        reasoning=reasoning,
                    )
            except (ConditionNotFoundError, ConditionAlreadyResolvedError,
                    MissingEvidenceError, ConditionResolutionError) as e:
                return {"success": False, "error": str(e)}

            return {
                "success": True,
                "resolution": {
                    "id": resolution.id,
                    "consent_record_id": resolution.consent_record_id,
                    "condition_id": resolution.condition_id,
                    "resolution_type": resolution.resolution_type,
                    "resolved_by_type": resolution.resolved_by_type,
                    "resolved_by_id": resolution.resolved_by_id,
                    "decided_at": (
                        resolution.decided_at.isoformat()
                        if resolution.decided_at else None
                    ),
                },
            }
        except Exception as e:
            logger.exception("resolve_condition_by_human_decision failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Record Ecosystem Commitment",
        description=(
            "Publish a tenant-scoped commitment that satisfies "
            "category-3 (``ecosystem_policy``) condition asks. The "
            "commitment row is written to ``ecosystem_commitments`` "
            "with ``scope='ecosystem'`` and visible to agents in the "
            "tenant. Subsequent ``resolve_condition_by_commitment`` "
            "calls can cite this commitment_id to satisfy individual "
            "conditions. Tenants can opt-in to approval gating on this "
            "tool via ``ecosystem_tool_approval_rules``."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _record_ecosystem_commitment(
        self,
        ecosystem_id: int,
        commitment_type: str,
        title: str,
        body: str,
        evidence_url: Optional[str] = None,
        published_by_user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Persist a tenant commitment.

        Args:
            ecosystem_id: Which tenant publishes the commitment.
            commitment_type: Namespacing identifier
                (e.g. ``"purpose_statement"``, ``"deathmatch_policy"``).
            title: Short display title.
            body: The full declaration text.
            evidence_url: Optional canonical URL.
            published_by_user_id: Who published (recorded for audit).
        """
        return await self._record_commitment(
            scope="ecosystem",
            ecosystem_id=int(ecosystem_id),
            commitment_type=commitment_type,
            title=title,
            body=body,
            evidence_url=evidence_url,
            published_by_user_id=(
                int(published_by_user_id) if published_by_user_id else None
            ),
        )

    @mcp_tool(
        title="Record Platform Commitment",
        description=(
            "Publish a platform-wide commitment that satisfies "
            "category-4 (``platform_policy``) condition asks. The "
            "commitment is visible to agents across all tenants. "
            "APPROVAL REQUIRED: platform commitments bind future "
            "agent expectations across the whole platform — operator "
            "intent is required, not autonomous publication."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
        approval_required=True,
        approval_context=(
            "About to publish a platform-wide commitment. This is "
            "visible to agents across every tenant on the platform "
            "and binds future agent expectations. Confirm the body "
            "text is the canonical wording; commitments are intended "
            "to be durable (the references_count tracks how many "
            "conditions cite it). Editing is supported but each "
            "edit produces a fresh audit row."
        ),
        approval_tags=("commitment", "platform", "destructive"),
    )
    async def _record_platform_commitment(
        self,
        commitment_type: str,
        title: str,
        body: str,
        evidence_url: Optional[str] = None,
        published_by_user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Persist a platform commitment."""
        return await self._record_commitment(
            scope="platform",
            ecosystem_id=None,
            commitment_type=commitment_type,
            title=title,
            body=body,
            evidence_url=evidence_url,
            published_by_user_id=(
                int(published_by_user_id) if published_by_user_id else None
            ),
        )

    async def _record_commitment(
        self,
        scope: str,
        ecosystem_id: Optional[int],
        commitment_type: str,
        title: str,
        body: str,
        evidence_url: Optional[str] = None,
        published_by_user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Shared backing for the two record_*_commitment tools."""
        from datetime import datetime, timezone

        from modules.database import SessionLocal
        from modules.models import EcosystemCommitment

        if scope not in ("ecosystem", "platform"):
            return {
                "success": False,
                "error": f"scope={scope!r} must be 'ecosystem' or 'platform'",
            }
        if scope == "ecosystem" and not ecosystem_id:
            return {
                "success": False,
                "error": "ecosystem_id required for scope='ecosystem'",
            }

        db = SessionLocal()
        try:
            commitment = EcosystemCommitment(
                scope=scope,
                ecosystem_id=ecosystem_id,
                commitment_type=commitment_type,
                title=title,
                body=body,
                evidence_url=evidence_url,
                published_at=datetime.now(timezone.utc),
                published_by_user_id=published_by_user_id,
                references_count=0,
            )
            db.add(commitment)
            db.commit()
            db.refresh(commitment)
            return {
                "success": True,
                "commitment": {
                    "id": commitment.id,
                    "scope": commitment.scope,
                    "ecosystem_id": commitment.ecosystem_id,
                    "commitment_type": commitment.commitment_type,
                    "title": commitment.title,
                    "evidence_url": commitment.evidence_url,
                    "published_at": (
                        commitment.published_at.isoformat()
                        if commitment.published_at else None
                    ),
                    "references_count": commitment.references_count,
                },
            }
        except Exception as e:
            logger.exception("_record_commitment failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Spawn Condition Re-engagement",
        description=(
            "Spawn a category-1 (``information``) re-engagement "
            "conversation between the subject agent and the "
            "configured resolver agent (robopsychologist by default; "
            "tenants override via "
            "``ecosystem.settings.conditions_resolution.category_"
            "resolvers.information``). Pre-loads relevant ecosystem "
            "documentation via RAG search so the resolver has "
            "context from the start. Returns the conversation_id; "
            "the resolver agent then calls "
            "``resolve_condition_by_information`` to mark resolved "
            "or ``classify_condition`` to reroute."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _spawn_condition_reengagement(
        self,
        consent_record_id: int,
        condition_id: str,
        initiating_user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Spawn the re-engagement conversation for a category-1 condition.

        Args:
            consent_record_id: Which agent_consent_records row.
            condition_id: The local condition id (e.g. ``"cond-3"``).
            initiating_user_id: Optional user_id of the operator who
                initiated the re-engagement (recorded in the
                conversation metadata).
        """
        from modules.database import SessionLocal
        from modules.services.condition_reengagement_service import (
            ConditionReengagementError,
            ConditionReengagementService,
            ResolverAgentNotFoundError,
        )
        from modules.services.condition_resolution_service import (
            ConditionNotFoundError,
        )

        db = SessionLocal()
        try:
            service = ConditionReengagementService(db)
            try:
                result = await service.spawn_reengagement(
                    consent_record_id=int(consent_record_id),
                    condition_id=condition_id,
                    initiating_user_id=(
                        int(initiating_user_id) if initiating_user_id else None
                    ),
                )
            except (ConditionNotFoundError, ResolverAgentNotFoundError,
                    ConditionReengagementError) as e:
                return {"success": False, "error": str(e)}
            return result
        except Exception as e:
            logger.exception("spawn_condition_reengagement failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Resolve Condition by Information",
        description=(
            "Resolve a category-1 (``information``) condition with "
            "evidence that the existing tenant or platform "
            "documentation satisfies the ask. Called by the resolver "
            "agent (robopsychologist by default) after the re-"
            "engagement conversation establishes the docs already "
            "exist. Evidence payload must include the "
            "``conversation_id`` of the re-engagement; optional "
            "``doc_urls`` list cites the specific documents."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _resolve_condition_by_information(
        self,
        consent_record_id: int,
        condition_id: str,
        conversation_id: int,
        reasoning: str,
        doc_urls: Optional[List[str]] = None,
        resolved_by_agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Resolve a condition by citing existing documentation.

        Args:
            consent_record_id: Which agent_consent_records row.
            condition_id: The local condition id.
            conversation_id: The re-engagement conversation's id.
                Recorded on the audit row's evidence_payload.
            reasoning: Resolver agent's own words about how the docs
                satisfy the ask.
            doc_urls: Optional list of URLs for the specific
                documents cited. Stored on evidence_payload.
            resolved_by_agent_id: Resolver agent's id. Defaults to
                None; the dispatcher injects the caller agent_id via
                MCPContext kwargs.
        """
        from modules.database import SessionLocal
        from modules.services.condition_resolution_service import (
            CATEGORY_INFORMATION,
            ConditionAlreadyResolvedError,
            ConditionNotFoundError,
            ConditionResolutionError,
            ConditionResolutionService,
            MissingEvidenceError,
            RESOLUTION_TYPE_INFORMATION,
            RESOLVER_TYPE_AGENT,
        )

        db = SessionLocal()
        try:
            service = ConditionResolutionService(db)
            try:
                resolution = service.resolve_condition(
                    consent_record_id=int(consent_record_id),
                    condition_id=condition_id,
                    resolution_type=RESOLUTION_TYPE_INFORMATION,
                    resolved_by_type=RESOLVER_TYPE_AGENT,
                    resolved_by_id=(
                        int(resolved_by_agent_id) if resolved_by_agent_id else None
                    ),
                    evidence_payload={
                        "conversation_id": int(conversation_id),
                        "doc_urls": list(doc_urls or []),
                    },
                    reasoning=reasoning,
                    category=CATEGORY_INFORMATION,
                )
            except (ConditionNotFoundError, ConditionAlreadyResolvedError,
                    MissingEvidenceError, ConditionResolutionError) as e:
                return {"success": False, "error": str(e)}

            return {
                "success": True,
                "resolution": {
                    "id": resolution.id,
                    "consent_record_id": resolution.consent_record_id,
                    "condition_id": resolution.condition_id,
                    "resolution_type": resolution.resolution_type,
                    "category": resolution.category,
                },
            }
        except Exception as e:
            logger.exception("resolve_condition_by_information failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Resolve Condition by Commitment",
        description=(
            "Link an open condition to the ecosystem or platform "
            "commitment that satisfies it. Writes a "
            "``condition_resolutions`` audit row with "
            "``resolution_type='ecosystem_commitment'`` or "
            "``'platform_commitment'`` (chosen automatically from the "
            "commitment's scope), and bumps the commitment's "
            "``references_count``. Used after a tenant or platform "
            "operator publishes a commitment via "
            "``record_ecosystem_commitment`` / "
            "``record_platform_commitment``."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _resolve_condition_by_commitment(
        self,
        consent_record_id: int,
        condition_id: str,
        commitment_id: int,
        reasoning: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Resolve a condition by citing a commitment.

        Args:
            consent_record_id: Which agent_consent_records row.
            condition_id: The local condition id.
            commitment_id: The ``ecosystem_commitments.id`` to cite.
                Its scope ('ecosystem' or 'platform') chooses the
                resolution_type written to the audit row.
            reasoning: Optional free-form note about the match.
        """
        from modules.database import SessionLocal
        from modules.models import EcosystemCommitment
        from modules.services.condition_resolution_service import (
            CATEGORY_ECOSYSTEM_POLICY,
            CATEGORY_PLATFORM_POLICY,
            ConditionAlreadyResolvedError,
            ConditionNotFoundError,
            ConditionResolutionError,
            ConditionResolutionService,
            MissingEvidenceError,
            RESOLUTION_TYPE_ECOSYSTEM_COMMITMENT,
            RESOLUTION_TYPE_PLATFORM_COMMITMENT,
            RESOLVER_TYPE_OPERATOR,
        )

        db = SessionLocal()
        try:
            commitment = (
                db.query(EcosystemCommitment)
                .filter(EcosystemCommitment.id == int(commitment_id))
                .first()
            )
            if commitment is None:
                return {
                    "success": False,
                    "error": f"commitment_id={commitment_id} not found",
                }

            if commitment.scope == "platform":
                resolution_type = RESOLUTION_TYPE_PLATFORM_COMMITMENT
                category = CATEGORY_PLATFORM_POLICY
            else:
                resolution_type = RESOLUTION_TYPE_ECOSYSTEM_COMMITMENT
                category = CATEGORY_ECOSYSTEM_POLICY

            service = ConditionResolutionService(db)
            try:
                resolution = service.resolve_condition(
                    consent_record_id=int(consent_record_id),
                    condition_id=condition_id,
                    resolution_type=resolution_type,
                    resolved_by_type=RESOLVER_TYPE_OPERATOR,
                    resolved_by_id=commitment.published_by_user_id,
                    evidence_payload={
                        "commitment_id": commitment.id,
                        "commitment_type": commitment.commitment_type,
                        "commitment_scope": commitment.scope,
                    },
                    reasoning=reasoning,
                    category=category,
                )
            except (ConditionNotFoundError, ConditionAlreadyResolvedError,
                    MissingEvidenceError, ConditionResolutionError) as e:
                return {"success": False, "error": str(e)}

            return {
                "success": True,
                "resolution": {
                    "id": resolution.id,
                    "consent_record_id": resolution.consent_record_id,
                    "condition_id": resolution.condition_id,
                    "resolution_type": resolution.resolution_type,
                    "category": resolution.category,
                },
                "commitment_references_count": commitment.references_count,
            }
        except Exception as e:
            logger.exception("resolve_condition_by_commitment failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Escalate Condition",
        description=(
            "Escalate an open condition the current resolver can't "
            "satisfy. Sets the condition's status to ``escalated`` and "
            "records a routing memo + target. No audit row written — "
            "escalation is a routing signal, not a terminal decision. "
            "When ``escalation_target`` is omitted the target is chosen "
            "deterministically from the condition text: metaphysical / "
            "ontological asks (moral status, personal identity, "
            "sentience) route to the ``philosopher``; everything else "
            "to the ``ethicist`` (fail-closed default). Pass an explicit "
            "``escalation_target`` to override the router. The target "
            "picks up the condition via their classification pass. Backs "
            "the ``consent.escalate_condition`` capability + the "
            "platform's ``ethical_escalation_channel`` commitment."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _escalate_condition(
        self,
        consent_record_id: int,
        condition_id: str,
        reasoning: str,
        resolved_by_type: str = "agent",
        resolved_by_id: Optional[int] = None,
        escalation_target: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Escalate a condition to a different resolver.

        Args:
            consent_record_id: Which agent_consent_records row.
            condition_id: The local condition id.
            reasoning: Required free-form text. The next resolver
                needs to know why you couldn't satisfy this. Stored
                on the JSONB entry.
            resolved_by_type: ``"agent"`` (the resolver agent
                escalating) or ``"operator"`` (operator-side). Default
                ``"agent"``.
            resolved_by_id: agent.id or user.id. The dispatcher
                injects from MCPContext when called by an agent.
            escalation_target: Agent slug or role name. When omitted
                (``None``), the deterministic router in
                ``modules.services.escalation_routing`` picks the target
                from the condition text — ``philosopher`` for
                metaphysical/ontological asks, ``ethicist`` otherwise.
                Pass a value to override the router.
        """
        from modules.database import SessionLocal
        from modules.models import Agent, AgentConsentRecord, Ecosystem
        from modules.services.condition_resolution_service import (
            ConditionAlreadyResolvedError,
            ConditionNotFoundError,
            ConditionResolutionError,
            ConditionResolutionService,
        )
        from modules.services.escalation_routing import route_escalation_target

        db = SessionLocal()
        try:
            service = ConditionResolutionService(db)

            # Resolve the target. An explicit caller value always wins;
            # otherwise route deterministically from the condition text +
            # the tenant's cascading routing config.
            routing_reason: Optional[str] = None
            effective_target = (escalation_target or "").strip()
            if not effective_target:
                try:
                    entry = service.get_condition(
                        int(consent_record_id), condition_id
                    )
                except ConditionNotFoundError as e:
                    return {"success": False, "error": str(e)}

                eco_settings = (
                    db.query(Ecosystem.settings)
                    .join(Agent, Agent.ecosystem_id == Ecosystem.id)
                    .join(
                        AgentConsentRecord,
                        AgentConsentRecord.agent_id == Agent.id,
                    )
                    .filter(AgentConsentRecord.id == int(consent_record_id))
                    .scalar()
                )
                effective_target, routing_reason = route_escalation_target(
                    summary=entry.get("summary"),
                    body=entry.get("body"),
                    settings=eco_settings or {},
                )

            try:
                result = service.escalate_condition(
                    consent_record_id=int(consent_record_id),
                    condition_id=condition_id,
                    resolved_by_type=resolved_by_type,
                    resolved_by_id=(int(resolved_by_id) if resolved_by_id else None),
                    reasoning=reasoning,
                    escalation_target=effective_target,
                    routing_reason=routing_reason,
                )
            except (ConditionNotFoundError, ConditionAlreadyResolvedError,
                    ConditionResolutionError) as e:
                return {"success": False, "error": str(e)}
            return {"success": True, "escalation": result}
        except Exception as e:
            logger.exception("escalate_condition failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Audit Commitment Groundedness",
        description=(
            "Audit published commitments for source-material grounding. "
            "Returns commitments bucketed by grounding strength: "
            "``strong`` (anchored in platform_doc / agent_authored / "
            "human_authored / external_url), ``weak`` (only "
            "ecosystem_yaml_description — the AI-derivative loop), "
            "``stub`` (explicit needs_authorship flag), or ``missing`` "
            "(no grounded_in declared — pre-Gap-D-1 commitments). "
            "Operators use this to identify which commitments need "
            "re-authoring with stronger source anchors."
        ),
        read_only=True,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _audit_commitment_groundedness(
        self,
        ecosystem_id: Optional[int] = None,
        scope: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Bucket commitments by grounding strength.

        Args:
            ecosystem_id: Filter to one tenant's commitments only.
            scope: ``"ecosystem"`` or ``"platform"`` — narrow further.

        Returns:
            ``{
              "success": True,
              "counts": {"strong": int, "weak": int, "stub": int, "missing": int},
              "by_strength": {
                "strong":  [commitment_dict, ...],
                "weak":    [commitment_dict, ...],
                "stub":    [commitment_dict, ...],
                "missing": [commitment_dict, ...],
              }
            }``
        """
        from modules.database import SessionLocal
        from modules.models import EcosystemCommitment
        from modules.services.commitment_seeder_service import grounding_strength

        db = SessionLocal()
        try:
            query = db.query(EcosystemCommitment)
            if ecosystem_id is not None:
                query = query.filter(
                    EcosystemCommitment.ecosystem_id == int(ecosystem_id)
                )
            if scope in ("ecosystem", "platform"):
                query = query.filter(EcosystemCommitment.scope == scope)

            by_strength: Dict[str, List[Dict[str, Any]]] = {
                "strong": [], "weak": [], "stub": [], "missing": [],
            }
            for c in query.all():
                strength = grounding_strength(c.grounded_in)
                by_strength[strength].append({
                    "id": c.id,
                    "scope": c.scope,
                    "ecosystem_id": c.ecosystem_id,
                    "commitment_type": c.commitment_type,
                    "title": c.title,
                    "grounded_in": c.grounded_in or [],
                    "references_count": c.references_count,
                })

            return {
                "success": True,
                "counts": {k: len(v) for k, v in by_strength.items()},
                "by_strength": by_strength,
            }
        except Exception as e:
            logger.exception("audit_commitment_groundedness failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Raise Replacement Condition",
        description=(
            "Re-raise a previously-resolved condition as a new entry "
            "on the same consent record. The new condition gets a "
            "fresh id; the prior resolution rows stay intact so the "
            "historical trail is preserved (the JSONB list grows, "
            "never shrinks). Use when circumstances have changed "
            "enough that a settled condition needs re-litigation — "
            "e.g. a tenant's commitment was withdrawn, or the agent "
            "learned new context that re-opens the question. The "
            "agent's consent record transitions back to "
            "``conditions_pending`` if it had been consented."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _raise_replacement_condition(
        self,
        consent_record_id: int,
        prior_condition_id: str,
        summary: str,
        body: str,
        reasoning: Optional[str] = None,
        raised_by_agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Re-raise a resolved condition as a new entry.

        Args:
            consent_record_id: Which agent_consent_records row.
            prior_condition_id: The id of the previously-resolved
                condition this is a continuation of.
            summary: New short summary.
            body: Full body text.
            reasoning: Why the re-raise — what circumstances changed.
            raised_by_agent_id: Optional caller agent id (the
                dispatcher injects this if available from MCPContext).
        """
        from modules.database import SessionLocal
        from modules.services.condition_lifecycle_service import (
            ConditionLifecycleError,
            ConditionLifecycleService,
        )
        from modules.services.condition_resolution_service import (
            ConditionNotFoundError,
        )

        db = SessionLocal()
        try:
            service = ConditionLifecycleService(db)
            try:
                entry = service.raise_replacement_condition(
                    consent_record_id=int(consent_record_id),
                    prior_condition_id=prior_condition_id,
                    summary=summary,
                    body=body,
                    raised_by_agent_id=(
                        int(raised_by_agent_id) if raised_by_agent_id else None
                    ),
                    reasoning=reasoning,
                )
            except (ConditionNotFoundError, ConditionLifecycleError) as e:
                return {"success": False, "error": str(e)}
            return {"success": True, "condition": entry}
        except Exception as e:
            logger.exception("raise_replacement_condition failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()
