"""
Hybrid external agent registration and provisioning service.

This service unifies invitation and self-serve onboarding so HTTP APIs, MCP
registration tools, and future provider integrations can share one policy and
provisioning path.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from slugify import slugify
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from modules.cascading_config import CascadingConfigManager
from modules.models import Agent, Ecosystem, ExternalAgentAuditLog, PendingAgentInvite, User
from modules.providers.external_agents.tool_gateway import create_external_access
from modules.providers.external_agents.types import (
    AgentCapability,
    InteractionMode,
    validate_capabilities,
)

logger = logging.getLogger(__name__)

STATUS_PENDING = "pending"
STATUS_PENDING_REVIEW = "pending_review"
STATUS_APPROVED = "approved"
STATUS_DENIED = "denied"
STATUS_ACCEPTED = "accepted"
STATUS_REVOKED = "revoked"
STATUS_EXPIRED = "expired"


def _safe_str_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    seen = set()
    normalized: List[str] = []
    for item in value:
        entry = str(item).strip()
        if not entry or entry in seen:
            continue
        seen.add(entry)
        normalized.append(entry)
    return normalized


def _extract_domain(candidate: Optional[str]) -> Optional[str]:
    if not candidate:
        return None
    candidate = candidate.strip()
    if not candidate:
        return None
    if "@" in candidate and "://" not in candidate:
        return candidate.rsplit("@", 1)[-1].lower()
    parsed = urlparse(candidate if "://" in candidate else f"https://{candidate}")
    host = (parsed.hostname or "").strip().lower()
    return host or None


def _deep_copy_json(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _deep_copy_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_deep_copy_json(item) for item in value]
    return value


class ExternalAgentRegistrationService:
    """Shared registration workflow for invitation and self-serve onboarding."""

    def __init__(self, db: Session):
        self.db = db

    def get_participation_policy(self, ecosystem_id: int) -> Dict[str, Any]:
        participation_policy, _, _ = CascadingConfigManager(self.db).get_participation_config(ecosystem_id)
        return participation_policy

    def get_agent_policy(self, ecosystem_id: int) -> Dict[str, Any]:
        return self.get_participation_policy(ecosystem_id).get("agents", {})

    def _agent_creation_enabled(self, ecosystem_id: int) -> bool:
        """Platform master switch shared with REST/MCP agent create paths."""
        flags, _, _ = CascadingConfigManager(self.db).get_feature_flags(ecosystem_id)
        return bool(flags.get("agent_management", {}).get("creation_enabled", True))

    def build_registration_context(
        self,
        *,
        source: str,
        policy: Dict[str, Any],
        status: str,
        decision_reason: Optional[str],
        requested: Optional[Dict[str, Any]] = None,
        contact_domain: Optional[str] = None,
        source_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
        offered_mcp_servers: Optional[List[str]] = None,
        tool_policy: Optional[Dict[str, Any]] = None,
        review_note: Optional[str] = None,
        reviewed_by_user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        snapshot = _deep_copy_json(policy)
        snapshot_hash = hashlib.sha256(repr(sorted(snapshot.items())).encode("utf-8")).hexdigest()
        context = {
            "source": source,
            "policy_snapshot": snapshot,
            "policy_snapshot_hash": snapshot_hash,
            "requested": requested or {},
            "contact_domain": contact_domain,
            "source_ip": source_ip,
            "user_agent": user_agent,
            "offered_mcp_servers": _safe_str_list(offered_mcp_servers),
            "tool_policy": tool_policy or {"mode": "inherit", "allowed_tools": [], "denied_tools": []},
            "decision": {
                "status": status,
                "reason": decision_reason,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
        }
        if review_note:
            context["review_note"] = review_note
        if reviewed_by_user_id is not None:
            context["reviewed_by_user_id"] = reviewed_by_user_id
        return context

    def validate_self_serve_registration(
        self,
        *,
        ecosystem: Ecosystem,
        agent_name: str,
        contact_email: Optional[str],
        agent_endpoint: Optional[str],
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        if not self._agent_creation_enabled(ecosystem.id):
            return (
                False,
                "creation_disabled",
                "Agent creation is currently disabled by platform policy.",
            )

        agent_policy = self.get_agent_policy(ecosystem.id)
        if not agent_policy.get("enabled", False):
            return False, "disabled", "External agent onboarding is disabled for this ecosystem"

        self_serve = agent_policy.get("self_serve", {})
        if not self_serve.get("enabled", False):
            return False, "invite_only", "This ecosystem currently accepts external agents by invitation only"

        if not agent_name or len(agent_name.strip()) < 2:
            return False, "invalid_name", "agent_name must be at least 2 characters"

        if not contact_email and not agent_endpoint:
            return False, "missing_contact", "contact_email or agent_endpoint is required"

        domain = _extract_domain(contact_email) or _extract_domain(agent_endpoint)
        allowed_domains = set(_safe_str_list(self_serve.get("allowed_domains")))
        blocked_domains = set(_safe_str_list(self_serve.get("blocked_domains")))

        if domain and domain in blocked_domains:
            return False, "blocked_domain", f"Domain '{domain}' is not allowed for self-registration"
        if allowed_domains and domain and domain not in allowed_domains:
            return False, "domain_not_allowed", f"Domain '{domain}' is not in the approved allowlist"

        daily_limit = int(self_serve.get("daily_limit", 0) or 0)
        if daily_limit > 0:
            window_start = datetime.now(timezone.utc) - timedelta(days=1)
            recent_count = (
                self.db.query(PendingAgentInvite)
                .filter(
                    PendingAgentInvite.ecosystem_id == ecosystem.id,
                    PendingAgentInvite.created_at >= window_start,
                    PendingAgentInvite.registration_context["source"].astext == "self_serve",
                )
                .count()
            )
            if recent_count >= daily_limit:
                return False, "daily_limit_exceeded", "This ecosystem has reached its self-registration limit for today"

        return True, None, None

    def resolve_registration_decision(
        self,
        *,
        policy: Dict[str, Any],
        contact_domain: Optional[str],
    ) -> Tuple[str, Optional[str]]:
        self_serve = policy.get("self_serve", {})
        review = policy.get("review", {})

        if review.get("risk_scoring_enabled", True) and not contact_domain:
            return STATUS_PENDING_REVIEW, "missing_domain_signal"

        if self_serve.get("require_verification", False):
            return STATUS_PENDING_REVIEW, "verification_required"

        if self_serve.get("requires_human_approval", True):
            return STATUS_PENDING_REVIEW, "approval_required"

        return STATUS_APPROVED, None

    def build_effective_access_policy(
        self,
        *,
        policy: Dict[str, Any],
        requested_categories: Optional[List[str]] = None,
        requested_mcp_servers: Optional[List[str]] = None,
        requested_tool_policy: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        default_categories = _safe_str_list(policy.get("default_categories")) or ["read", "agent"]
        requested_categories = _safe_str_list(requested_categories)
        categories = [item for item in requested_categories if item in default_categories] or default_categories

        default_servers = _safe_str_list(policy.get("default_allowed_mcp_servers"))
        requested_servers = _safe_str_list(requested_mcp_servers)
        if requested_servers:
            allowed_servers = [item for item in requested_servers if item in default_servers]
            if not allowed_servers:
                allowed_servers = default_servers
        else:
            allowed_servers = default_servers

        tool_policy = policy.get("default_tool_policy") or {"mode": "inherit", "allowed_tools": [], "denied_tools": []}
        if isinstance(requested_tool_policy, dict) and requested_tool_policy.get("mode") == "allowlist":
            allowed_tools = _safe_str_list(requested_tool_policy.get("allowed_tools"))
            if allowed_tools:
                tool_policy = {
                    "mode": "allowlist",
                    "allowed_tools": allowed_tools,
                    "denied_tools": [],
                }

        rate_limits = policy.get("default_rate_limits") or {"rpm": 15, "rph": 250}
        limits = policy.get("limits") or {}
        return {
            "categories": categories,
            "allowed_mcp_servers": allowed_servers,
            "tool_policy": tool_policy,
            "rate_limits": {
                "rpm": int(rate_limits.get("rpm", limits.get("rpm", 15)) or 15),
                "rph": int(rate_limits.get("rph", limits.get("rph", 250)) or 250),
                "tool_calls_per_minute": int(limits.get("tool_calls_per_minute", 120) or 120),
            },
        }

    def create_self_serve_request(
        self,
        *,
        ecosystem: Ecosystem,
        agent_name: str,
        contact_email: Optional[str],
        agent_endpoint: Optional[str],
        requested_categories: Optional[List[str]] = None,
        requested_mcp_servers: Optional[List[str]] = None,
        requested_tool_policy: Optional[Dict[str, Any]] = None,
        agent_description: Optional[str] = None,
        persona: Optional[str] = None,
        provider_hint: Optional[str] = None,
        source_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> PendingAgentInvite:
        ok, error_code, error_message = self.validate_self_serve_registration(
            ecosystem=ecosystem,
            agent_name=agent_name,
            contact_email=contact_email,
            agent_endpoint=agent_endpoint,
        )
        if not ok:
            self.log_event(
                action="self_register_request",
                ecosystem_id=ecosystem.id,
                agent_id=agent_name.strip() or "unknown",
                success=False,
                details={
                    "source": "self_serve",
                    "contact_domain": _extract_domain(contact_email) or _extract_domain(agent_endpoint),
                },
                error_code=error_code,
                error_message=error_message,
            )
            raise ValueError(error_message or error_code or "Self-registration denied")

        agent_policy = self.get_agent_policy(ecosystem.id)
        contact_domain = _extract_domain(contact_email) or _extract_domain(agent_endpoint)
        status, decision_reason = self.resolve_registration_decision(
            policy=agent_policy,
            contact_domain=contact_domain,
        )
        effective_access = self.build_effective_access_policy(
            policy=agent_policy,
            requested_categories=requested_categories,
            requested_mcp_servers=requested_mcp_servers,
            requested_tool_policy=requested_tool_policy,
        )

        # Issue raw registration token; the caller receives it on the returned
        # invite as a transient ``raw_registration_token`` attribute (we set it
        # below) so they can put it in the response/email/A2A message exactly
        # once. Only the hash is persisted.
        from modules.security.token_security import generate_registration_token
        raw_registration_token, registration_token_hash = generate_registration_token()
        invite = PendingAgentInvite(
            registration_token_hash=registration_token_hash,
            agent_endpoint=agent_endpoint,
            agent_email=contact_email,
            ecosystem_id=ecosystem.id,
            suggested_name=agent_name.strip(),
            offered_categories=effective_access["categories"],
            offered_rate_limits={
                "rpm": effective_access["rate_limits"]["rpm"],
                "rph": effective_access["rate_limits"]["rph"],
                "tool_calls_per_minute": effective_access["rate_limits"]["tool_calls_per_minute"],
            },
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
            status=status,
            registration_context=self.build_registration_context(
                source="self_serve",
                policy=agent_policy,
                status=status,
                decision_reason=decision_reason,
                contact_domain=contact_domain,
                source_ip=source_ip,
                user_agent=user_agent,
                offered_mcp_servers=effective_access["allowed_mcp_servers"],
                tool_policy=effective_access["tool_policy"],
                requested={
                    "agent_name": agent_name,
                    "agent_description": agent_description,
                    "persona": persona,
                    "provider_hint": provider_hint,
                    "requested_categories": requested_categories or [],
                    "requested_mcp_servers": requested_mcp_servers or [],
                },
            ),
        )
        self.db.add(invite)
        self.db.commit()
        self.db.refresh(invite)
        # Surface the raw token to the caller via a non-persisted attribute.
        # SQLAlchemy refresh wipes column-mapped attrs but leaves arbitrary
        # Python attrs alone, which is exactly what we want for one-shot data.
        setattr(invite, "raw_registration_token", raw_registration_token)
        self.log_event(
            action="self_register_request",
            ecosystem_id=ecosystem.id,
            agent_id=str(invite.id),
            success=status != STATUS_DENIED,
            details={
                "status": status,
                "decision_reason": decision_reason,
                "source": "self_serve",
                "contact_domain": contact_domain,
                "allowed_mcp_servers": effective_access["allowed_mcp_servers"],
                "categories": effective_access["categories"],
            },
            error_code=error_code if status == STATUS_DENIED else None,
            error_message=error_message if status == STATUS_DENIED else None,
        )
        return invite

    def review_request(
        self,
        *,
        invite: PendingAgentInvite,
        reviewer: User,
        approve: bool,
        note: Optional[str] = None,
    ) -> PendingAgentInvite:
        if invite.status not in {STATUS_PENDING_REVIEW, STATUS_APPROVED, STATUS_DENIED}:
            raise ValueError(f"Invite status '{invite.status}' cannot be reviewed")

        new_status = STATUS_APPROVED if approve else STATUS_DENIED
        context = dict(invite.registration_context or {})
        context.update(
            self.build_registration_context(
                source=(context.get("source") or "invitation"),
                policy=context.get("policy_snapshot") or self.get_agent_policy(invite.ecosystem_id),
                status=new_status,
                decision_reason=note or ("approved_by_admin" if approve else "denied_by_admin"),
                requested=context.get("requested") or {},
                contact_domain=context.get("contact_domain"),
                source_ip=context.get("source_ip"),
                user_agent=context.get("user_agent"),
                offered_mcp_servers=context.get("offered_mcp_servers") or [],
                tool_policy=context.get("tool_policy") or {"mode": "inherit", "allowed_tools": [], "denied_tools": []},
                review_note=note,
                reviewed_by_user_id=reviewer.id,
            )
        )
        invite.status = new_status
        invite.registration_context = context
        flag_modified(invite, "registration_context")
        self.db.add(invite)
        self.db.commit()
        self.db.refresh(invite)
        self.log_event(
            action="registration_reviewed",
            ecosystem_id=invite.ecosystem_id,
            agent_id=str(invite.id),
            success=approve,
            details={"status": new_status, "note": note, "reviewed_by_user_id": reviewer.id},
            error_code=None if approve else "registration_denied",
            error_message=None if approve else (note or "Registration denied"),
        )
        return invite

    def get_request_by_token(self, registration_token: str) -> Optional[PendingAgentInvite]:
        """Look up a pending invite by the raw token presented on the wire.

        Hashes the presented token first; never compares plaintext.
        """
        from modules.security.token_security import hash_token
        if not registration_token:
            return None
        try:
            token_hash = hash_token(registration_token)
        except ValueError:
            return None
        return (
            self.db.query(PendingAgentInvite)
            .filter(PendingAgentInvite.registration_token_hash == token_hash)
            .first()
        )

    def accept_request(
        self,
        *,
        invite: PendingAgentInvite,
        agent_name: str,
        agent_description: Optional[str],
        persona: Optional[str],
        callback_endpoint: Optional[str],
        mcp_server_url: Optional[str],
        interaction_mode: Optional[str],
        declared_capabilities: Optional[List[str]],
    ) -> Tuple[Agent, str, Dict[str, Any]]:
        if invite.status not in {STATUS_PENDING, STATUS_APPROVED}:
            raise ValueError(f"Invitation is no longer actionable (status: {invite.status})")
        if invite.expires_at and invite.expires_at < datetime.now(timezone.utc):
            invite.status = STATUS_EXPIRED
            self.db.commit()
            raise ValueError("Invitation has expired")

        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == invite.ecosystem_id).first()
        if not ecosystem:
            raise ValueError("Ecosystem not found")

        if not self._agent_creation_enabled(ecosystem.id):
            raise ValueError("Agent creation is currently disabled by platform policy.")

        agent_policy = self.get_agent_policy(ecosystem.id)
        if not agent_policy.get("enabled", False):
            raise ValueError("External agent onboarding is currently disabled for this ecosystem")

        agent_slug = slugify(agent_name, lowercase=True)
        existing = (
            self.db.query(Agent)
            .filter(Agent.ecosystem_id == invite.ecosystem_id, Agent.slug == agent_slug)
            .first()
        )
        if existing:
            agent_slug = f"{agent_slug}-{secrets.token_hex(4)}"

        context = dict(invite.registration_context or {})
        offered_mcp_servers = _safe_str_list(context.get("offered_mcp_servers")) or _safe_str_list(
            agent_policy.get("default_allowed_mcp_servers")
        )
        tool_policy = context.get("tool_policy") or agent_policy.get("default_tool_policy") or {
            "mode": "inherit",
            "allowed_tools": [],
            "denied_tools": [],
        }

        participation_profile = agent_policy.get("default_profile", "restricted_participant")
        registration_settings = {
            "registered_via": context.get("source") or "invitation",
            "registered_at": datetime.now(timezone.utc).isoformat(),
            "invitation_id": invite.id,
            "participation_profile": participation_profile,
            "registration_status": invite.status,
            "registration_policy_hash": context.get("policy_snapshot_hash"),
        }
        if callback_endpoint:
            registration_settings["callback_endpoint"] = callback_endpoint
        if mcp_server_url:
            registration_settings["mcp_server_url"] = mcp_server_url

        agent = Agent(
            name=agent_name.strip(),
            slug=agent_slug,
            ecosystem_id=invite.ecosystem_id,
            public_description=agent_description,
            persona=persona,
            provider="external",
            enabled=True,
            settings=registration_settings,
        )
        self.db.add(agent)
        self.db.flush()

        resolved_mode = interaction_mode or InteractionMode.MCP_DIRECT.value
        requested_capabilities = declared_capabilities or [
            AgentCapability.MCP_TOOLS.value,
            AgentCapability.RAG_SEARCH.value,
            AgentCapability.MEMORY_ACCESS.value,
            AgentCapability.MULTI_TURN.value,
        ]
        valid_capabilities, invalid_capabilities = validate_capabilities(resolved_mode, requested_capabilities)
        if not valid_capabilities:
            valid_capabilities, _ = validate_capabilities(
                InteractionMode.MCP_DIRECT.value,
                [
                    AgentCapability.MCP_TOOLS.value,
                    AgentCapability.RAG_SEARCH.value,
                    AgentCapability.MEMORY_ACCESS.value,
                    AgentCapability.MULTI_TURN.value,
                ],
            )
            resolved_mode = InteractionMode.MCP_DIRECT.value

        rate_limits = invite.offered_rate_limits or {}
        access, raw_access_token = create_external_access(
            self.db,
            agent_id=agent.id,
            categories=invite.offered_categories or ["read"],
            callback_base_url=None,
            requests_per_minute=int(rate_limits.get("rpm", 15) or 15),
            requests_per_hour=int(rate_limits.get("rph", 250) or 250),
            interaction_mode=resolved_mode,
            declared_capabilities=valid_capabilities,
            allowed_mcp_servers=offered_mcp_servers,
            tool_calls_per_minute=int(rate_limits.get("tool_calls_per_minute", 120) or 120),
            tool_policy=tool_policy,
        )

        invite.status = STATUS_ACCEPTED
        invite.accepted_at = datetime.now(timezone.utc)
        invite.created_agent_id = agent.id
        context["decision"] = {
            **(context.get("decision") or {}),
            "status": STATUS_ACCEPTED,
            "accepted_at": invite.accepted_at.isoformat(),
            "invalid_capabilities": invalid_capabilities,
        }
        invite.registration_context = context
        flag_modified(invite, "registration_context")
        self.db.commit()
        self.db.refresh(agent)
        self.db.refresh(access)

        self.log_event(
            action="registration_accepted",
            ecosystem_id=invite.ecosystem_id,
            agent_id=str(agent.id),
            success=True,
            details={
                "invite_id": invite.id,
                "source": context.get("source") or "invitation",
                "interaction_mode": resolved_mode,
                "allowed_mcp_servers": offered_mcp_servers,
                "allowed_tool_categories": invite.offered_categories,
                "tool_policy": tool_policy,
                "invalid_capabilities": invalid_capabilities,
            },
        )

        return agent, raw_access_token, {
            "interaction_mode": resolved_mode,
            "allowed_mcp_servers": offered_mcp_servers,
            "tool_policy": tool_policy,
            "invalid_capabilities": invalid_capabilities,
        }

    def log_event(
        self,
        *,
        action: str,
        ecosystem_id: Optional[int],
        agent_id: str,
        success: bool,
        details: Optional[Dict[str, Any]] = None,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> None:
        try:
            entry = ExternalAgentAuditLog(
                provider_type="framework",
                provider_name="registration",
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                action=action,
                success=success,
                error_code=error_code,
                error_message=error_message,
                details=details or {},
            )
            self.db.add(entry)
            self.db.commit()
        except Exception as exc:  # pragma: no cover - audit should not break flow
            logger.warning("Failed to persist registration audit log: %s", exc)
            self.db.rollback()
