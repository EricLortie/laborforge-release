"""
Agent email routing helpers.

Resolves inbound and outbound mailbox routing from canonical email provider
records plus agent mailbox bindings.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from modules.models import Agent, AgentEmailBinding, EmailProvider


def _normalize_mailbox(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    normalized = value.strip().lower()
    return normalized or None


@dataclass
class ResolvedAgentEmailRoute:
    agent: Agent
    binding: AgentEmailBinding
    provider: EmailProvider


def get_effective_email_provider(db: Session, binding: AgentEmailBinding) -> Optional[EmailProvider]:
    provider_id = binding.effective_provider_id
    if not provider_id:
        return None

    return db.query(EmailProvider).filter(EmailProvider.id == provider_id).first()


def find_inbound_email_route(
    db: Session,
    ecosystem_id: int,
    to_email: str,
    provider_name: Optional[str] = None,
) -> Optional[ResolvedAgentEmailRoute]:
    """
    Resolve an inbound email to an agent mailbox binding.

    Matching order:
    1. Exact `email_address`
    2. Exact `mailbox_id`
    3. Primary binding wins ties
    """

    normalized_to = _normalize_mailbox(to_email)
    if not normalized_to:
        return None

    bindings = (
        db.query(AgentEmailBinding)
        .join(Agent, Agent.id == AgentEmailBinding.agent_id)
        .filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.enabled == True,  # noqa: E712
        )
        .order_by(AgentEmailBinding.is_primary.desc(), AgentEmailBinding.created_at.asc())
        .all()
    )

    for binding in bindings:
        provider = get_effective_email_provider(db, binding)
        if not provider or not provider.is_active or provider.ecosystem_id != ecosystem_id:
            continue
        if provider_name and provider.provider_name != provider_name:
            continue

        binding_addresses = {
            _normalize_mailbox(binding.email_address),
            _normalize_mailbox(binding.mailbox_id),
        }
        binding_addresses.discard(None)

        if normalized_to in binding_addresses:
            return ResolvedAgentEmailRoute(agent=binding.agent, binding=binding, provider=provider)

    return None


def resolve_outbound_email_route(
    db: Session,
    ecosystem_id: int,
    agent_id: int,
    *,
    binding_id: Optional[int] = None,
    mailbox_address: Optional[str] = None,
    mailbox_id: Optional[str] = None,
    provider_id: Optional[int] = None,
) -> Optional[ResolvedAgentEmailRoute]:
    """
    Resolve the best mailbox binding for sending outbound email.

    Matching order:
    1. Explicit binding ID
    2. Exact email address
    3. Exact mailbox ID
    4. Primary binding
    5. First active binding
    """

    query = (
        db.query(AgentEmailBinding)
        .join(Agent, Agent.id == AgentEmailBinding.agent_id)
        .filter(
            AgentEmailBinding.agent_id == agent_id,
            Agent.ecosystem_id == ecosystem_id,
            Agent.enabled == True,  # noqa: E712
        )
        .order_by(AgentEmailBinding.is_primary.desc(), AgentEmailBinding.created_at.asc())
    )
    bindings = query.all()
    if not bindings:
        return None

    normalized_address = _normalize_mailbox(mailbox_address)
    normalized_mailbox_id = _normalize_mailbox(mailbox_id)

    def _route_for(binding: AgentEmailBinding) -> Optional[ResolvedAgentEmailRoute]:
        provider = get_effective_email_provider(db, binding)
        if not provider or not provider.is_active or provider.ecosystem_id != ecosystem_id:
            return None
        if provider_id and provider.id != provider_id:
            return None
        return ResolvedAgentEmailRoute(agent=binding.agent, binding=binding, provider=provider)

    if binding_id:
        for binding in bindings:
            if binding.id == binding_id:
                return _route_for(binding)

    if normalized_address:
        for binding in bindings:
            if _normalize_mailbox(binding.email_address) == normalized_address:
                route = _route_for(binding)
                if route:
                    return route

    if normalized_mailbox_id:
        for binding in bindings:
            if _normalize_mailbox(binding.mailbox_id) == normalized_mailbox_id:
                route = _route_for(binding)
                if route:
                    return route

    for binding in bindings:
        route = _route_for(binding)
        if route:
            return route

    return None
