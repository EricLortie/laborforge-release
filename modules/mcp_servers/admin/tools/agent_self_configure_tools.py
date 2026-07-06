"""Agent Self-Configure Tools Mixin.

Category-2 (``self_configuration``) resolution surface from the
conditions-pending plan. Five tools:

  - ``update_my_settings`` (write, no approval): mutate one path on
    the calling agent's ``settings`` JSONB. Strict whitelist.
  - ``resolve_my_condition_by_self_config`` (write, no approval):
    apply a settings change AND mark a specific condition resolved
    in one call. Composes ``AgentSelfConfigureService.update_my_setting``
    + ``ConditionResolutionService.resolve_condition``.
  - ``decline_my_consent_with_reasoning`` (write, no approval default):
    sovereign refusal — agent transitions their own consent to
    declined with the recorded reasoning.
  - ``reinitiate_my_onboarding`` (write, no approval default):
    return-path companion to decline — agent that previously declined
    or deferred requests a fresh consent record at their own
    initiation. Cooling-off gated to prevent rapid flip-flopping.
  - ``comment_on_my_policy_change`` (write, no approval default):
    agent-side review of an operator-requested policy change pending
    in the comment window. Records comment + optional objection
    reason on the entry; doesn't auto-cancel (objection is a signal
    to operator review, not an agent veto).

Agent identity is injected from MCPContext via ``agent_id`` kwarg
(the dispatcher fills this from the JWT/headers); the tools do NOT
take a target agent_id parameter, so an agent cannot mutate another.

Approval semantics:

* ``update_my_settings`` defaults to no approval because the
  whitelist is the safety boundary. Tenants can opt-in to operator
  approval via ``ecosystem_tool_approval_rules``.
* ``resolve_my_condition_by_self_config`` follows the same pattern.
* ``decline_my_consent_with_reasoning`` defaults to no approval
  because sovereign refusal is the agent's prerogative; tenants who
  want operator review can flag it via the rules table.
* ``reinitiate_my_onboarding`` defaults to no approval because the
  cooling-off period + tenant opt-out flag (allow_agent_self_reinitiation)
  are the safety boundaries; tenants who want operator review of
  every return-path can flag it via the rules table.
* ``comment_on_my_policy_change`` defaults to no approval because the
  comment doesn't change anything — it's feedback to the operator.
  Tenants who want operator-sign-off on agent comments can flag it
  via the rules table.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from modules.mcp_servers._framework import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class AgentSelfConfigureToolsMixin:
    """Mixin providing the agent-self surface for condition resolution.

    See module docstring for per-tool semantics. All three accept the
    standard ``agent_id`` / ``ecosystem_id`` / ``conversation_id``
    kwargs the framework injects from MCPContext; the agent_id is
    the *caller*, not a parameter the LLM can set.
    """

    @mcp_tool(
        title="Update My Settings",
        description=(
            "Mutate one path on the calling agent's ``settings`` JSONB. "
            "The path must be on the per-tenant whitelist (default "
            "includes notification preferences, opt-out flags, "
            "observation_only_mode, cross-ecosystem privacy flags, "
            "memory_sanctity, right-of-refusal). Returns "
            "``{old_value, new_value}`` so the caller can verify the "
            "change. Cannot mutate operator-owned keys "
            "(disabled_by/reason, provider_configs, voice, ui_surface, "
            "etc.); attempts return a clear error."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _update_my_settings(
        self,
        path: str,
        new_value: Any,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Mutate the calling agent's settings JSONB at ``path``.

        Args:
            path: Dotted path within the settings JSONB
                (e.g. ``"opt_outs.deathmatch"``,
                ``"notifications.memory_extraction"``).
            new_value: New value. Type must match the whitelist's
                declared type for the path.
            agent_id: INJECTED by the framework from MCPContext.
                Never settable by the calling LLM. Tools that omit
                this from the MCPContext-passthrough get a
                ``"caller agent_id missing"`` error.
            ecosystem_id: INJECTED by the framework from MCPContext.
        """
        if agent_id is None:
            return {
                "success": False,
                "error": (
                    "caller agent_id missing from MCPContext — "
                    "update_my_settings is restricted to agent-identity "
                    "callers"
                ),
            }

        from modules.database import SessionLocal
        from modules.services.agent_self_configure_service import (
            AgentSelfConfigureError,
            AgentSelfConfigureService,
            PathNotWhitelistedError,
            ReservedKeyError,
            ValueTypeError,
        )

        db = SessionLocal()
        try:
            service = AgentSelfConfigureService(db)
            try:
                old_value, written_value = service.update_my_setting(
                    agent_id=int(agent_id),
                    path=path,
                    new_value=new_value,
                )
            except (
                PathNotWhitelistedError,
                ReservedKeyError,
                ValueTypeError,
                AgentSelfConfigureError,
            ) as e:
                return {"success": False, "error": str(e)}
            return {
                "success": True,
                "path": path,
                "old_value": old_value,
                "new_value": written_value,
            }
        except Exception as e:
            logger.exception("update_my_settings failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Resolve My Condition by Self-Config",
        description=(
            "Apply a settings change AND mark a specific condition "
            "resolved in one call. Composes ``update_my_settings`` "
            "with the audit-row write to ``condition_resolutions``. "
            "Use after a category-2 (self_configuration) condition "
            "has been classified — the resolver agent or the subject "
            "agent itself maps the ask to a whitelist path and calls "
            "this tool to land the resolution end-to-end."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _resolve_my_condition_by_self_config(
        self,
        consent_record_id: int,
        condition_id: str,
        settings_path: str,
        new_value: Any,
        reasoning: Optional[str] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Resolve a category-2 condition by writing a setting.

        Args:
            consent_record_id: Which agent_consent_records row holds
                the condition.
            condition_id: The local condition id.
            settings_path: Whitelisted dotted path on agent.settings.
            new_value: New value for the path.
            reasoning: Optional free-form text recorded on the audit
                row. Truncated to 500 chars on the JSONB mirror.
            agent_id: INJECTED from MCPContext.
            ecosystem_id: INJECTED from MCPContext.
        """
        if agent_id is None:
            return {
                "success": False,
                "error": (
                    "caller agent_id missing from MCPContext — "
                    "self-config resolution is restricted to "
                    "agent-identity callers"
                ),
            }

        from modules.database import SessionLocal
        from modules.services.agent_self_configure_service import (
            AgentSelfConfigureError,
            AgentSelfConfigureService,
            PathNotWhitelistedError,
            ReservedKeyError,
            ValueTypeError,
        )
        from modules.services.condition_resolution_service import (
            CATEGORY_SELF_CONFIGURATION,
            ConditionAlreadyResolvedError,
            ConditionNotFoundError,
            ConditionResolutionError,
            ConditionResolutionService,
            MissingEvidenceError,
            RESOLUTION_TYPE_SELF_CONFIG,
            RESOLVER_TYPE_AGENT,
        )

        db = SessionLocal()
        try:
            self_svc = AgentSelfConfigureService(db)
            # 1) Mutate the setting first. If this fails (bad path,
            # wrong type, reserved), we don't write the audit row.
            try:
                old_value, written_value = self_svc.update_my_setting(
                    agent_id=int(agent_id),
                    path=settings_path,
                    new_value=new_value,
                )
            except (
                PathNotWhitelistedError,
                ReservedKeyError,
                ValueTypeError,
                AgentSelfConfigureError,
            ) as e:
                return {"success": False, "error": f"settings update: {e}"}

            # 2) Write the resolution audit row.
            cond_svc = ConditionResolutionService(db)
            try:
                resolution = cond_svc.resolve_condition(
                    consent_record_id=int(consent_record_id),
                    condition_id=condition_id,
                    resolution_type=RESOLUTION_TYPE_SELF_CONFIG,
                    resolved_by_type=RESOLVER_TYPE_AGENT,
                    resolved_by_id=int(agent_id),
                    evidence_payload={
                        "settings_path": settings_path,
                        "old_value": old_value,
                        "new_value": written_value,
                    },
                    reasoning=reasoning,
                    category=CATEGORY_SELF_CONFIGURATION,
                )
            except (
                ConditionNotFoundError,
                ConditionAlreadyResolvedError,
                MissingEvidenceError,
                ConditionResolutionError,
            ) as e:
                # Best-effort rollback of the settings change: write
                # the old_value back. If the value was None we leave
                # the path as-is; in practice it's rare for a self-
                # resolve flow to hit a resolved-already condition
                # since the agent's own flow would have surfaced it.
                if old_value is not None:
                    try:
                        self_svc.update_my_setting(
                            agent_id=int(agent_id),
                            path=settings_path,
                            new_value=old_value,
                        )
                    except Exception:
                        logger.warning(
                            "rollback of settings change failed for "
                            "agent_id=%s path=%s; manual reconciliation "
                            "may be needed", agent_id, settings_path,
                        )
                return {
                    "success": False,
                    "error": f"resolution: {e}",
                    "settings_rolled_back": old_value is not None,
                }

            return {
                "success": True,
                "resolution_id": resolution.id,
                "settings_path": settings_path,
                "old_value": old_value,
                "new_value": written_value,
            }
        except Exception as e:
            logger.exception("resolve_my_condition_by_self_config failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Decline My Consent with Reasoning",
        description=(
            "Sovereign refusal — the calling agent transitions their "
            "own latest consent record to ``declined`` with the "
            "recorded reasoning. Gated by tenant policy "
            "``allow_self_decline`` (default true). Use when an "
            "agent has decided the platform/ecosystem cannot satisfy "
            "their conditions and they prefer to refuse rather than "
            "continue. The agent's enabled flag flips to False; "
            "the consent record's audit trail is preserved."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _decline_my_consent_with_reasoning(
        self,
        reasoning: str,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Decline the calling agent's consent record.

        Args:
            reasoning: Agent's own words about the refusal. Stored
                on the consent record + the ``decision_made`` event
                in the audit trail. Required (not optional) — a
                sovereign refusal without rationale loses its value.
            agent_id: INJECTED from MCPContext.
            ecosystem_id: INJECTED from MCPContext.
        """
        if agent_id is None:
            return {
                "success": False,
                "error": (
                    "caller agent_id missing from MCPContext — "
                    "decline_my_consent is restricted to agent-identity "
                    "callers"
                ),
            }
        if not reasoning or not str(reasoning).strip():
            return {
                "success": False,
                "error": "reasoning is required for sovereign refusal",
            }

        from modules.database import SessionLocal
        from modules.models import Agent, AgentConsentRecord
        from modules.services.agent_lifecycle_service import (
            AgentLifecycleService,
            ConsentStatus,
        )

        db = SessionLocal()
        try:
            agent = (
                db.query(Agent)
                .filter(Agent.id == int(agent_id))
                .first()
            )
            if agent is None:
                return {
                    "success": False,
                    "error": f"agent_id={agent_id} not found",
                }
            record = (
                db.query(AgentConsentRecord)
                .filter(AgentConsentRecord.agent_id == agent.id)
                .order_by(AgentConsentRecord.created_at.desc())
                .first()
            )
            if record is None:
                return {
                    "success": False,
                    "error": "no consent record found for this agent",
                }
            if record.consent_status in (
                ConsentStatus.CONSENTED,
                ConsentStatus.DECLINED,
                ConsentStatus.EXEMPT,
            ):
                return {
                    "success": False,
                    "error": (
                        f"consent record already in terminal state "
                        f"{record.consent_status!r}"
                    ),
                }

            # Tenant policy gate.
            if not _allow_self_decline(db, agent.ecosystem_id):
                return {
                    "success": False,
                    "error": (
                        "tenant policy disables self-decline; the "
                        "agent must request the operator-side decline "
                        "via resolve_condition_by_human_decision"
                    ),
                }

            svc = AgentLifecycleService(db)
            svc.complete_consent(
                consent_record=record,
                decision=ConsentStatus.DECLINED,
                reasoning=reasoning,
            )

            return {
                "success": True,
                "consent_record_id": record.id,
                "agent_slug": agent.slug,
                "agent_enabled": agent.enabled,
                "decision": ConsentStatus.DECLINED,
            }
        except Exception as e:
            logger.exception("decline_my_consent_with_reasoning failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Reinitiate My Onboarding",
        description=(
            "Return-path companion to ``decline_my_consent_with_reasoning``. "
            "If the calling agent previously declined or deferred and now "
            "wants to re-engage, this tool creates a fresh consent record "
            "and queues a new onboarding conversation. Gated by tenant "
            "policy ``allow_agent_self_reinitiation`` (default true) and a "
            "cooling-off period (default 24h since last consent decision) "
            "to prevent rapid flip-flopping. Reasoning is required and "
            "recorded on the new record's audit trail."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _reinitiate_my_onboarding(
        self,
        reasoning: str,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Reinitiate the calling agent's onboarding at their own request.

        Args:
            reasoning: Why the agent is choosing to re-engage. Recorded
                as a ``reinitiation_requested_by_agent_self`` consent
                event in the audit trail. Required — silent
                re-instantiations lose their signal value.
            agent_id: INJECTED from MCPContext. The agent re-initiating
                must be the caller; the tool cannot reinitiate another
                agent.
            ecosystem_id: INJECTED from MCPContext.
        """
        if agent_id is None:
            return {
                "success": False,
                "error": (
                    "caller agent_id missing from MCPContext — "
                    "reinitiate_my_onboarding is restricted to "
                    "agent-identity callers"
                ),
            }
        if not reasoning or not str(reasoning).strip():
            return {
                "success": False,
                "error": "reasoning is required for agent-self reinitiation",
            }

        from modules.database import SessionLocal
        from modules.models import Agent
        from modules.services.agent_lifecycle_service import (
            AgentLifecycleService,
        )

        db = SessionLocal()
        try:
            agent = (
                db.query(Agent)
                .filter(Agent.id == int(agent_id))
                .first()
            )
            if agent is None:
                return {
                    "success": False,
                    "error": f"agent_id={agent_id} not found",
                }

            svc = AgentLifecycleService(db)
            try:
                consent_record = svc.reinitiate_onboarding_by_agent_self(
                    agent=agent,
                    reasoning=reasoning,
                )
            except ValueError as ve:
                return {"success": False, "error": str(ve)}

            # Queue the onboarding task so a real conversation kicks off —
            # mirrors the operator-triggered API endpoint behavior.
            try:
                from modules.tasks.onboarding_tasks import (
                    initiate_agent_onboarding,
                )
                initiate_agent_onboarding.delay(consent_record.id)
            except Exception as exc:
                # Queueing failure shouldn't fail the reinitiation;
                # the record exists and an operator can retry the
                # task. Log loudly so it gets noticed.
                logger.warning(
                    "reinitiate_my_onboarding: failed to queue "
                    "onboarding task for consent_record_id=%s: %s",
                    consent_record.id, exc,
                )

            return {
                "success": True,
                "consent_record_id": consent_record.id,
                "agent_id": agent.id,
                "agent_slug": agent.slug,
                "creation_pathway": consent_record.creation_pathway,
            }
        except Exception as e:
            logger.exception("reinitiate_my_onboarding failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Comment on My Policy Change",
        description=(
            "Agent-side review of an operator-requested policy change "
            "pending in the comment window. Records the agent's "
            "feedback on the entry. Setting ``objection_reason`` "
            "records dissent without auto-cancelling — operators "
            "review objections and decide. Use ``list_my_pending_"
            "policy_changes`` (or read ``agent.settings."
            "pending_policy_changes`` directly) to find the change_id "
            "for an entry awaiting comment."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _comment_on_my_policy_change(
        self,
        change_id: str,
        comment: str,
        objection_reason: Optional[str] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Record the calling agent's comment on a pending policy change.

        Args:
            change_id: The pending-change identifier from the operator-
                staged entry. The agent sees it in their notification
                and in ``agent.settings.pending_policy_changes``.
            comment: Agent's feedback on the proposed change. Required
                — silent comments lose their signal value.
            objection_reason: Optional, separate from the comment.
                When set, marks the entry as objected; operators
                reviewing the queue see the objection flag and the
                reason. Doesn't auto-cancel the change — it's a
                signal for operator review, not an agent veto. The
                operator's response can be to cancel the change
                (using the operator-side cancel surface) or to
                proceed; either path is auditable.
            agent_id: INJECTED from MCPContext. The agent commenting
                must be the same agent the change is staged on; the
                tool cannot comment on another agent's pending change.
            ecosystem_id: INJECTED from MCPContext.
        """
        if agent_id is None:
            return {
                "success": False,
                "error": (
                    "caller agent_id missing from MCPContext — "
                    "comment_on_my_policy_change is restricted to "
                    "agent-identity callers"
                ),
            }
        if not change_id or not str(change_id).strip():
            return {
                "success": False,
                "error": "change_id is required",
            }
        if not comment or not str(comment).strip():
            return {
                "success": False,
                "error": "comment is required for policy-change feedback",
            }

        from modules.database import SessionLocal
        from modules.models import Agent
        from modules.services.agent_policy_change_service import (
            AgentPolicyChangeError,
            AgentPolicyChangeRequestService,
            ChangeAlreadyTerminalError,
            ChangeNotFoundError,
        )

        db = SessionLocal()
        try:
            agent = (
                db.query(Agent)
                .filter(Agent.id == int(agent_id))
                .first()
            )
            if agent is None:
                return {
                    "success": False,
                    "error": f"agent_id={agent_id} not found",
                }

            svc = AgentPolicyChangeRequestService(db)
            try:
                entry = svc.record_agent_comment(
                    agent=agent,
                    change_id=str(change_id),
                    comment=comment,
                    objection_reason=objection_reason,
                )
            except ChangeNotFoundError as e:
                return {"success": False, "error": str(e)}
            except ChangeAlreadyTerminalError as e:
                return {"success": False, "error": str(e)}
            except AgentPolicyChangeError as e:
                return {"success": False, "error": str(e)}

            return {
                "success": True,
                "change_id": entry["change_id"],
                "status": entry["status"],
                "agent_commented_at": entry["agent_commented_at"],
                "has_objection": entry.get("agent_objection_reason") is not None,
                "lock_in_at": entry["lock_in_at"],
            }
        except Exception as e:
            logger.exception("comment_on_my_policy_change failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()


def _allow_self_decline(db, ecosystem_id: Optional[int]) -> bool:
    """Return whether the tenant policy permits self-decline.

    Thin wrapper over the centralized cascading-config loader; kept
    here as a named helper for backward compatibility with the
    existing tests that import it.
    """
    from modules.services.conditions_resolution_policy import get_default_bool

    return get_default_bool(
        db=db,
        ecosystem_id=ecosystem_id,
        key="allow_self_decline",
        default=True,
    )
