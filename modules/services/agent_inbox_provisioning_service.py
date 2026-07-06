"""Per-agent inbox provisioning.

Gives any agent on the platform a real, addressable email address backed by
an ``AgentEmailBinding`` row pointing at one of the tenant's configured
``EmailProvider`` instances. This is the platform-side substrate for the
2026 "agent has its own inbox" pattern surveyed in
``docs/architecture/EXTERNAL_COMMS_ARCHITECTURE.md``: the inbox is part
of the agent's identity, not a per-flow side channel.

Design constraints (deliberate):

- **Tenant-agnostic.** Nothing in this module mentions Substack, Uncertain
  Eric, or any specific tenant or platform. Provisioning is a generic
  platform capability.
- **Backed by tenant config.** Email provider selection is driven by the
  ecosystem's existing ``EmailProvider`` rows. Tenants who use a hosted
  per-agent inbox service (AgentMail, Nylas, etc.) configure that as an
  ``EmailProvider`` with ``supports_inbound=True``; tenants who use
  Sendgrid/Postmark/Gmail/IMAP do the same. The service doesn't care which.
- **Idempotent.** Re-provisioning an agent that already has a binding
  returns the existing binding rather than creating duplicates or raising.
  The same call from a seed script and from a runtime onboarding flow is
  safe to make.
- **No new DB models.** Uses ``AgentEmailBinding`` + ``Agent.email``
  exactly as designed. The binding model carries ``email_address``,
  ``mailbox_id``, and permissions; the agent's ``email`` column is the
  identity-side anchor. We just compose them through a clean API.

The provisioning result is plain-data (not an ORM row) so callers can pass
it through JSON boundaries (MCP responses, audit logs) without leaking
SQLAlchemy state.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from modules.models import Agent, AgentEmailBinding, EmailProvider

logger = logging.getLogger(__name__)


# Local-part validation: RFC-5321 allows quite a lot, but operational
# constraints (filters, log readability, downstream URL-safety) call for
# a tighter subset. Lowercase ASCII, digits, dot, dash, underscore;
# starts with a letter or digit; max 64 chars (RFC 5321 limit).
_LOCAL_PART_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")

# How many collision-resolution suffixes to try before giving up. With
# the canonical "<slug>-N" scheme this gives 100 distinct slug variants;
# in practice no tenant ever needs more than 1-2 because agent slugs
# are themselves already unique within an ecosystem.
_MAX_COLLISION_RETRIES = 100


# Pragmatic email-validity regex for the external-address path. Not a
# full RFC 5322 implementation (that's a 200+ line state machine and
# we don't need it here) — just enough to reject obvious garbage
# before it lands in storage. Real validation happens upstream
# whenever the provider's API rejects bad addresses.
_EXTERNAL_ADDRESS_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class AgentInboxProvisioningError(RuntimeError):
    """Base class for provisioning failures.

    Subclass of ``RuntimeError`` so callers' existing broad except clauses
    keep working, but specific-enough that the platform error handler can
    map to a structured response.
    """


class AgentNotFound(AgentInboxProvisioningError):
    """Agent ID not found in the target ecosystem."""


class NoEmailProviderConfigured(AgentInboxProvisioningError):
    """The ecosystem has no active ``EmailProvider`` to bind against.

    Includes which ecosystem so the operator-facing error explains the
    remediation: "configure an email provider for ecosystem N first."
    """


class LocalPartUnavailable(AgentInboxProvisioningError):
    """All collision-resolution variants of the requested local-part are taken.

    In practice this should never fire — 100 distinct ``<slug>-N`` variants
    is enormous — but the error exists so the failure mode is named rather
    than surfacing as a generic IntegrityError from the database.
    """


class InvalidLocalPart(AgentInboxProvisioningError):
    """Caller-supplied local-part doesn't pass syntactic validation.

    Distinct from ``LocalPartUnavailable`` because the remediation is
    different — "fix your input" vs "agent name is just too contended."
    """


class InvalidExternalAddress(AgentInboxProvisioningError):
    """Caller-supplied ``external_address`` doesn't pass email-format validation.

    Used by the external-bind path (Gmail / Outlook / IMAP) when the
    caller hands in something that doesn't look like an email address
    at all. Storage would still accept it, but binding a malformed
    address is almost always a programming bug worth surfacing loudly.
    """


class ProvisioningArgumentConflict(AgentInboxProvisioningError):
    """Caller supplied mutually exclusive arguments.

    Currently fires when both ``local_part`` and ``external_address`` are
    passed: the former composes a new address from the provider's
    domain, the latter binds to an already-existing external address —
    the caller has to pick one.
    """


@dataclass
class AgentInboxInfo:
    """Plain-data view of an agent's provisioned inbox.

    Returned by ``provision_agent_inbox`` and ``get_agent_inbox`` so
    callers can serialize without touching ORM objects.
    """

    agent_id: int
    email_address: str
    local_part: str
    email_provider_id: int
    email_provider_name: str
    binding_id: int
    mailbox_id: str
    mailbox_name: Optional[str]
    is_primary: bool
    can_read: bool
    can_send: bool
    can_reply: bool
    supports_inbound: bool
    # Whether this call created a new binding vs returned an existing one.
    # ``False`` on the idempotent path; ``True`` on first-time provisioning.
    # Callers logging "provisioned" vs "looked up" key off this.
    newly_provisioned: bool = False


@dataclass
class _ProviderDomain:
    """The domain to put after the local-part for emails on a given provider.

    Pulled out as its own object because the resolution path is
    non-trivial: per-provider config, fallback to ecosystem default
    domain, fallback to an obvious-placeholder so the binding still
    has a syntactically valid address even before DNS is set up.
    """

    provider_id: int
    provider_name: str
    domain: str
    source: str  # "provider_config" | "ecosystem_default" | "placeholder"
    supports_inbound: bool


class AgentInboxProvisioningService:
    """Programmatic agent-inbox provisioning, scoped to one ecosystem.

    Usage::

        svc = AgentInboxProvisioningService(db, ecosystem_id=42)
        result = svc.provision_agent_inbox(agent_id=10)
        # → AgentInboxInfo(email_address="uncertain-eric@example.com", ...)

        svc.provision_agent_inbox(agent_id=10)  # idempotent re-call
        # → same AgentInboxInfo, newly_provisioned=False

        svc.get_agent_inbox(agent_id=10)
        # → AgentInboxInfo or None

        svc.deprovision_agent_inbox(agent_id=10)
        # → True on cleanup
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)

    # ------------------------------------------------------------------
    # Provisioning
    # ------------------------------------------------------------------
    def provision_agent_inbox(
        self,
        agent_id: int,
        *,
        local_part: Optional[str] = None,
        external_address: Optional[str] = None,
        email_provider_id: Optional[int] = None,
        mailbox_name: Optional[str] = None,
        sync_agent_email_column: bool = True,
    ) -> AgentInboxInfo:
        """Provision (or look up) an addressable inbox for the agent.

        Two operating modes:

        1. **Compose mode (default):** generate ``<local_part>@<domain>``
           from the agent's slug + provider's configured inbound
           domain. Use when the tenant owns the domain and provisions
           multiple agent addresses on it (SendGrid Inbound Parse,
           Postmark, AgentMail-style services). Collisions resolve
           via ``<slug>-N`` suffixes.
        2. **Bind-to-external mode:** caller hands in an existing
           ``external_address`` (e.g. ``mycoolagent@gmail.com``). The
           service binds the agent to that literal address without
           composition. Use for hobby agents on Gmail, Outlook, any
           IMAP-capable service the user already has an account on.

        Args:
            agent_id: Target agent. Must belong to this service's
                ecosystem; cross-ecosystem provisioning is rejected.
            local_part: The bit before the ``@`` for compose mode.
                Defaults to the agent's slug. Mutually exclusive with
                ``external_address``.
            external_address: Existing email address to bind the agent
                to. Switches the service into bind-to-external mode.
                Mutually exclusive with ``local_part``.
            email_provider_id: Which ``EmailProvider`` to bind to.
                Defaults to the ecosystem's primary (``is_default=True``)
                active provider, falling back to the first active one.
                For external bindings, this should be the provider
                that hosts the inbox (e.g. an IMAP provider pointed at
                ``imap.gmail.com``).
            mailbox_name: Human-readable display for the binding (shown
                in admin UI). Defaults to the agent's name.
            sync_agent_email_column: If the agent's ``email`` column is
                currently NULL, populate it with the resolved
                address. Existing values are never overwritten.

        Returns:
            ``AgentInboxInfo`` carrying the resolved address + binding
            metadata. ``newly_provisioned`` indicates whether this call
            created the binding or returned an existing one.

        Raises:
            ProvisioningArgumentConflict: ``local_part`` and
                ``external_address`` both supplied.
            InvalidExternalAddress: ``external_address`` malformed.
            AgentNotFound: agent doesn't exist or isn't in this ecosystem.
            NoEmailProviderConfigured: no active EmailProvider available.
            InvalidLocalPart: caller-supplied local_part malformed.
            LocalPartUnavailable: collision resolution exhausted.
        """
        if local_part is not None and external_address is not None:
            raise ProvisioningArgumentConflict(
                "Pass either local_part (compose mode) OR external_address "
                "(bind-to-external mode), not both."
            )

        agent = self._load_agent(agent_id)
        provider, domain = self._resolve_provider_and_domain(email_provider_id)

        # Idempotent path: if the agent already has a binding to this
        # provider, return it. We deliberately key on (agent_id,
        # provider_id) — not on (agent_id, provider_id, mailbox_id) the
        # way the unique constraint does — because the platform-level
        # provisioning intent is "one inbox per agent per provider," not
        # "one inbox per agent per mailbox alias." Multi-mailbox
        # workflows use the binding model directly.
        existing = (
            self.db.query(AgentEmailBinding)
            .filter(
                AgentEmailBinding.agent_id == agent_id,
                AgentEmailBinding.email_provider_id == provider.id,
            )
            .order_by(AgentEmailBinding.is_primary.desc(), AgentEmailBinding.created_at.asc())
            .first()
        )
        if existing is not None:
            return self._binding_to_info(
                agent=agent,
                binding=existing,
                provider=provider,
                newly_provisioned=False,
            )

        # New provisioning. Branch by mode.
        if external_address is not None:
            (
                resolved_mailbox_id,
                resolved_email_address,
                binding_config_extras,
            ) = self._resolve_external_binding(external_address)
        else:
            candidate_local_part = self._compute_local_part(agent, requested=local_part)
            resolved_mailbox_id = self._pick_available_local_part(
                candidate_local_part, provider.id,
            )
            resolved_email_address = f"{resolved_mailbox_id}@{domain.domain}"
            binding_config_extras = {"domain_source": domain.source}

        binding = AgentEmailBinding(
            agent_id=agent_id,
            email_provider_id=provider.id,
            mailbox_id=resolved_mailbox_id,
            email_address=resolved_email_address,
            mailbox_name=(mailbox_name or agent.name),
            is_primary=True,  # provisioning sets primary; operator can re-rank later
            can_read=True,
            can_send=True,
            can_reply=True,
            can_forward=False,
            can_manage_labels=True,
            can_manage_drafts=True,
            binding_config={
                "provisioned_by": "agent_inbox_provisioning_service",
                **binding_config_extras,
            },
        )
        self.db.add(binding)
        self.db.flush()  # populate binding.id

        # Local alias used in the existing post-create block below
        # (keeps the rest of the method unchanged).
        email_address = resolved_email_address

        if sync_agent_email_column and not agent.email:
            # Only populate if currently NULL — never overwrite an
            # existing identity. Agents that already have an email set
            # may have established external trust on that address; the
            # provisioning binding lives alongside, not on top.
            agent.email = email_address
            self.db.flush()

        self.db.commit()

        logger.info(
            "Provisioned inbox for agent %d (slug=%s): %s via provider %s (binding_id=%d)",
            agent_id, agent.slug, email_address, provider.provider_name, binding.id,
        )
        return self._binding_to_info(
            agent=agent,
            binding=binding,
            provider=provider,
            newly_provisioned=True,
        )

    def get_agent_inbox(
        self,
        agent_id: int,
        *,
        email_provider_id: Optional[int] = None,
    ) -> Optional[AgentInboxInfo]:
        """Return the agent's primary binding (or one specific provider's),
        or ``None`` if no binding exists.

        Pure read — never mutates. Safe to call from request handlers.
        """
        agent = self._load_agent(agent_id)
        query = (
            self.db.query(AgentEmailBinding)
            .filter(AgentEmailBinding.agent_id == agent_id)
        )
        if email_provider_id is not None:
            query = query.filter(AgentEmailBinding.email_provider_id == email_provider_id)
        binding = (
            query
            .order_by(AgentEmailBinding.is_primary.desc(), AgentEmailBinding.created_at.asc())
            .first()
        )
        if binding is None:
            return None
        provider = self.db.query(EmailProvider).filter(EmailProvider.id == binding.email_provider_id).first()
        if provider is None:
            return None
        return self._binding_to_info(
            agent=agent,
            binding=binding,
            provider=provider,
            newly_provisioned=False,
        )

    def deprovision_agent_inbox(
        self,
        agent_id: int,
        *,
        email_provider_id: Optional[int] = None,
    ) -> bool:
        """Remove the agent's binding(s).

        With ``email_provider_id`` specified, removes only that one.
        Without, removes every binding the agent has in this ecosystem.

        Returns True if anything was deleted, False if no bindings
        existed. Never raises on the "nothing to remove" case — the
        caller's intent ("this agent should not have a binding") is
        already satisfied.
        """
        # Confirm the agent belongs to this ecosystem before mutating.
        self._load_agent(agent_id)

        query = self.db.query(AgentEmailBinding).filter(AgentEmailBinding.agent_id == agent_id)
        if email_provider_id is not None:
            query = query.filter(AgentEmailBinding.email_provider_id == email_provider_id)

        bindings = query.all()
        if not bindings:
            return False

        for binding in bindings:
            self.db.delete(binding)
        self.db.commit()

        logger.info(
            "Deprovisioned %d binding(s) for agent %d (provider_id=%s)",
            len(bindings), agent_id, email_provider_id,
        )
        return True

    def provision_from_intent(
        self,
        agent_id: int,
        intent: Dict[str, Any],
    ) -> AgentInboxInfo:
        """Provision an inbox from a canonical ``email_inbox`` intent dict.

        ``intent`` is the shape produced by
        ``modules.agents.email_inbox_intent.normalize_email_inbox_intent`` —
        ``{"mode": "compose"|"external", "local_part"?, "address"?,
        "provider"?, "mailbox_name"?, "primary": bool}``.

        Thin adapter over ``provision_agent_inbox``: it resolves the optional
        ``provider`` name (display_name or provider_name) to an id, picks the
        right provisioning mode, and honors ``primary=False`` for agents that
        intentionally want a non-primary secondary mailbox. Idempotent because
        ``provision_agent_inbox`` is.

        Raises the same ``AgentInboxProvisioningError`` subclasses as
        ``provision_agent_inbox``, plus ``NoEmailProviderConfigured`` when a
        named provider can't be resolved (surfaced rather than silently
        falling back to the default — binding to the wrong provider is worse
        than a clear skip).
        """
        mode = (intent.get("mode") or "compose").lower()
        mailbox_name = intent.get("mailbox_name")
        connection = intent.get("connection")

        # An explicit numeric ``email_provider_id`` (REST/operator path) wins
        # over a provider *name*. A ``connection`` preset means "create a
        # dedicated per-agent provider for this external mailbox" — resolved
        # below — so we don't fall back to name/default in that case.
        provider_id = intent.get("email_provider_id")
        if provider_id is None and not connection:
            provider_id = self._resolve_provider_id_by_name(intent.get("provider"))

        if mode == "external":
            address = intent.get("address")
            if not address:
                raise InvalidExternalAddress(
                    "email_inbox intent mode=external is missing 'address'"
                )
            if connection and provider_id is None:
                # Self-provision a dedicated per-agent IMAP/SMTP provider for
                # this external mailbox in an awaiting-credential (unverified)
                # state, and fire the verify notification so an operator is
                # prompted to supply the app password in-app.
                provider_id = self._ensure_external_account_provider(
                    agent_id, address, connection, mailbox_name
                )
            info = self.provision_agent_inbox(
                agent_id,
                external_address=address,
                email_provider_id=provider_id,
                mailbox_name=mailbox_name,
            )
        else:
            info = self.provision_agent_inbox(
                agent_id,
                local_part=intent.get("local_part"),
                email_provider_id=provider_id,
                mailbox_name=mailbox_name,
            )

        # Respect an explicit primary=False only on a freshly-created binding.
        # provision_agent_inbox always marks new bindings primary; an agent
        # that declared a secondary mailbox gets it demoted here. We never
        # *promote* — re-ranking existing bindings is an operator action.
        if intent.get("primary") is False and info.newly_provisioned and info.is_primary:
            binding = (
                self.db.query(AgentEmailBinding)
                .filter(AgentEmailBinding.id == info.binding_id)
                .first()
            )
            if binding is not None:
                binding.is_primary = False
                self.db.commit()
                info.is_primary = False

        return info

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _load_agent(self, agent_id: int) -> Agent:
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if agent is None:
            raise AgentNotFound(f"Agent {agent_id} not found")
        if agent.ecosystem_id is not None and int(agent.ecosystem_id) != self.ecosystem_id:
            raise AgentNotFound(
                f"Agent {agent_id} belongs to ecosystem {agent.ecosystem_id}, "
                f"not {self.ecosystem_id}"
            )
        return agent

    def _resolve_provider_id_by_name(self, name: Optional[str]) -> Optional[int]:
        """Resolve a provider name to an active EmailProvider id in this ecosystem.

        ``name`` matches either ``display_name`` (operator-facing label) or
        ``provider_name`` (e.g. ``"google_mail"``). Returns ``None`` when no
        name was given — the caller then lets ``provision_agent_inbox`` pick
        the ecosystem default. When a name *is* given but doesn't resolve,
        raises ``NoEmailProviderConfigured`` rather than returning None: a
        named-but-missing provider is an authoring error, and silently
        falling back to the default would bind the agent to the wrong mailbox.
        """
        if not name:
            return None
        provider = (
            self.db.query(EmailProvider)
            .filter(
                EmailProvider.ecosystem_id == self.ecosystem_id,
                EmailProvider.is_active == True,  # noqa: E712
                or_(
                    EmailProvider.display_name == name,
                    EmailProvider.provider_name == name,
                ),
            )
            .order_by(EmailProvider.is_default.desc(), EmailProvider.created_at.asc())
            .first()
        )
        if provider is None:
            raise NoEmailProviderConfigured(
                f"email_inbox requested provider {name!r}, but no active "
                f"EmailProvider with that display_name or provider_name exists "
                f"in ecosystem {self.ecosystem_id}."
            )
        return int(provider.id)

    def _ensure_external_account_provider(
        self,
        agent_id: int,
        address: str,
        connection: str,
        mailbox_name: Optional[str],
    ) -> int:
        """Create-or-find a dedicated per-agent IMAP/SMTP provider for an
        external mailbox, in an **awaiting-credential** (unverified) state.

        Each external account (e.g. a consumer Gmail) has its own credential,
        so it gets its own EmailProvider — created here from a ``connection``
        preset with the non-secret connection settings only (no password). The
        provider is left ``verification_status="unverified"`` with no
        credential, which keeps it out of the poll loop (watch status stays
        ``configured``, not ``watching``) until an operator supplies the app
        password and verifies. A "Verify Connection" notification is fired so
        the operator is prompted to do exactly that.

        Idempotent: matched by ``display_name`` within the ecosystem, so a
        re-seed returns the existing provider rather than duplicating it.

        Returns the provider id to bind the agent to.
        """
        from modules.email_providers.connection_presets import get_connection_preset

        preset = get_connection_preset(connection)
        if preset is None:
            raise NoEmailProviderConfigured(
                f"email_inbox connection {connection!r} is not a known preset "
                f"(known: gmail-imap, outlook-imap, fastmail-imap)."
            )

        agent = self._load_agent(agent_id)
        normalized_addr = (address or "").strip().lower()
        display_name = f"{agent.name} ({normalized_addr})"

        existing = (
            self.db.query(EmailProvider)
            .filter(
                EmailProvider.ecosystem_id == self.ecosystem_id,
                EmailProvider.display_name == display_name,
            )
            .first()
        )
        if existing is not None:
            return int(existing.id)

        provider_config = {
            "smtp_host": preset.get("smtp_host"),
            "smtp_port": preset.get("smtp_port"),
            "smtp_username": normalized_addr,
            "use_tls": bool(preset.get("use_tls", True)),
            "from_address": normalized_addr,
        }
        inbound_config = {
            "method": "imap",
            "imap_host": preset.get("imap_host"),
            "imap_port": preset.get("imap_port", 993),
            "imap_username": normalized_addr,
            "use_ssl": bool(preset.get("use_ssl", True)),
            "polling_interval": int(preset.get("polling_interval", 60)),
        }
        provider = EmailProvider(
            ecosystem_id=self.ecosystem_id,
            provider_name=preset.get("provider_name", "smtp"),
            display_name=display_name,
            provider_config={k: v for k, v in provider_config.items() if v is not None},
            inbound_config={k: v for k, v in inbound_config.items() if v is not None},
            is_active=True,
            is_default=False,
            supports_inbound=True,
            # App-password / IMAP auth, not OAuth — "not_required" so the
            # verification-notification path fires (not the OAuth one).
            oauth_status="not_required",
            verification_status="unverified",
        )
        self.db.add(provider)
        self.db.flush()  # populate provider.id
        self.db.commit()

        self._notify_provider_needs_credential(provider)
        logger.info(
            "Created awaiting-credential provider %d (%s) for agent %d external inbox %s",
            provider.id, display_name, agent_id, normalized_addr,
        )
        return int(provider.id)

    def _notify_provider_needs_credential(self, provider: EmailProvider) -> None:
        """Fire the 'Verify Connection' notification for a provider that has no
        credential yet, prompting an operator to supply the app password.

        Non-fatal: a broken notification path must never block provisioning.
        """
        try:
            from modules.services.agent_oauth_notification_service import (
                AgentOAuthNotificationService,
            )
            AgentOAuthNotificationService(
                self.db, self.ecosystem_id
            ).sync_provider_verification_notifications(
                provider_type="email", provider=provider,
            )
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "Failed to fire needs-credential notification for provider %s: %s",
                getattr(provider, "id", "?"), e,
            )

    def _resolve_external_binding(
        self,
        external_address: str,
    ) -> tuple[str, str, Dict[str, Any]]:
        """Prepare (mailbox_id, email_address, binding_config_extras) for
        the bind-to-external path.

        ``external_address`` is an existing email the agent already owns
        on some upstream provider (Gmail, Outlook, ProtonMail, any
        IMAP-capable service). We don't compose it — the user already
        created the account; we just record the binding.

        Semantics:

        - ``email_address`` on the binding = the literal external
          address. ``find_inbound_email_route`` matches on this when
          mail comes in.
        - ``mailbox_id`` on the binding = the IMAP folder name
          ``"INBOX"`` (the conventional default; an operator can edit
          to point at a subfolder if they want filtering at the IMAP
          layer). This is distinct from the platform-domain mode where
          ``mailbox_id`` carries the local-part — for external bindings
          the address itself is the identifier, not its prefix.
        - ``binding_config`` carries ``external_binding: True`` so
          downstream code (inbound poller config, admin UI) can tell
          the difference between platform-domain and external bindings
          at a glance.

        Raises ``InvalidExternalAddress`` for syntactically bad input.
        """
        normalized = (external_address or "").strip().lower()
        if not normalized or not _EXTERNAL_ADDRESS_RE.match(normalized):
            raise InvalidExternalAddress(
                f"external_address {external_address!r} doesn't look like an email "
                f"(expected ``local@domain.tld``)."
            )
        return (
            "INBOX",
            normalized,
            {
                "external_binding": True,
                # Stash the source the operator handed us so the audit
                # trail can show "they typed Gmail.com; we stored
                # gmail.com" if any normalization is questioned later.
                "external_address_source": external_address,
            },
        )

    def _resolve_provider_and_domain(
        self,
        email_provider_id: Optional[int],
    ) -> tuple[EmailProvider, _ProviderDomain]:
        """Pick the EmailProvider to bind against and resolve its sending domain.

        Selection order:
          1. Caller-specified ``email_provider_id`` (must be active + in this ecosystem)
          2. ``is_default=True`` active provider
          3. First active provider (created_at ascending)
        """
        base_query = self.db.query(EmailProvider).filter(
            EmailProvider.ecosystem_id == self.ecosystem_id,
            EmailProvider.is_active == True,  # noqa: E712
        )

        if email_provider_id is not None:
            provider = (
                base_query.filter(EmailProvider.id == email_provider_id).first()
            )
            if provider is None:
                raise NoEmailProviderConfigured(
                    f"EmailProvider {email_provider_id} not found or not active in "
                    f"ecosystem {self.ecosystem_id}"
                )
        else:
            provider = (
                base_query.filter(EmailProvider.is_default == True)  # noqa: E712
                .order_by(EmailProvider.created_at.asc())
                .first()
            )
            if provider is None:
                provider = base_query.order_by(EmailProvider.created_at.asc()).first()
            if provider is None:
                raise NoEmailProviderConfigured(
                    f"No active EmailProvider configured for ecosystem "
                    f"{self.ecosystem_id}. Configure one before provisioning agent inboxes."
                )

        domain = self._resolve_domain_for_provider(provider)
        return provider, domain

    def _resolve_domain_for_provider(self, provider: EmailProvider) -> _ProviderDomain:
        """Decide what goes after the ``@`` for emails on this provider.

        Resolution order (each falls through to the next if missing):

          1. ``provider.provider_config['inbound_domain']`` — explicit
             per-provider config field (highest authority).
          2. ``provider.provider_config['default_from_domain']`` — outbound
             domain reused for inbound when no explicit inbound domain.
          3. ``provider.inbound_config['domain']`` — if the provider has
             a separate inbound_config block.
          4. ``"agents.example.invalid"`` placeholder — keeps the binding
             syntactically valid even before DNS/MX is set up. Operators
             see the placeholder in the inbox listing and know to
             configure a real domain.
        """
        config = provider.provider_config or {}
        inbound_config = provider.inbound_config or {}

        # Try explicit inbound_domain first
        for key in ("inbound_domain", "default_from_domain", "domain", "from_domain"):
            value = config.get(key)
            if value and isinstance(value, str):
                return _ProviderDomain(
                    provider_id=provider.id,
                    provider_name=provider.provider_name,
                    domain=value.strip().lower(),
                    source=f"provider_config[{key}]",
                    supports_inbound=bool(provider.supports_inbound),
                )

        inbound_value = inbound_config.get("domain")
        if inbound_value and isinstance(inbound_value, str):
            return _ProviderDomain(
                provider_id=provider.id,
                provider_name=provider.provider_name,
                domain=inbound_value.strip().lower(),
                source="inbound_config[domain]",
                supports_inbound=bool(provider.supports_inbound),
            )

        # Placeholder — see docstring for why this is preferable to
        # raising.
        return _ProviderDomain(
            provider_id=provider.id,
            provider_name=provider.provider_name,
            domain="agents.example.invalid",
            source="placeholder",
            supports_inbound=bool(provider.supports_inbound),
        )

    def _compute_local_part(self, agent: Agent, *, requested: Optional[str]) -> str:
        """Resolve a syntactically valid local-part from the agent slug or caller input.

        - If ``requested`` is provided, validate it strictly. A bad value
          is a programming error — fail loudly so callers can fix it.
        - Otherwise derive from ``agent.slug``, normalizing case and
          stripping characters that don't fit the local-part charset.
        """
        if requested is not None:
            normalized = requested.strip().lower()
            if not _LOCAL_PART_RE.match(normalized):
                raise InvalidLocalPart(
                    f"local_part {requested!r} doesn't match {_LOCAL_PART_RE.pattern!r}. "
                    f"Use lowercase letters, digits, dot, dash, underscore (max 64 chars), "
                    f"starting with a letter or digit."
                )
            return normalized

        slug = (agent.slug or "").strip().lower()
        # Slug is generally already URL-safe, but defensive normalization
        # protects against slugs that have characters the local-part
        # rules reject (e.g., uppercase, slash).
        normalized = re.sub(r"[^a-z0-9._-]+", "-", slug).strip("._-")
        if not normalized or not _LOCAL_PART_RE.match(normalized):
            # Last resort: derive from agent id. Always valid, always
            # unique enough.
            normalized = f"agent-{agent.id}"
        return normalized[:64]

    def _pick_available_local_part(self, candidate: str, email_provider_id: int) -> str:
        """Find a local-part that doesn't already exist as a mailbox_id for this provider.

        Collision resolution: ``<candidate>``, ``<candidate>-2``,
        ``<candidate>-3``, etc. We bound the search at
        ``_MAX_COLLISION_RETRIES`` (100) so a pathologically contended
        slug doesn't loop indefinitely; in practice the first call
        nearly always succeeds because agent slugs are themselves
        already unique within an ecosystem.

        Uniqueness is checked against ``mailbox_id`` on
        ``AgentEmailBinding`` rows for the same provider — the
        composite UNIQUE INDEX (agent_id, email_provider_id, mailbox_id)
        on the table is the ultimate guard, but checking up front gives
        a clear ``LocalPartUnavailable`` error rather than the raw
        ``IntegrityError`` SQLAlchemy would emit.
        """
        candidates = self._iter_local_part_candidates(candidate)
        for trial in candidates:
            existing = (
                self.db.query(AgentEmailBinding.id)
                .filter(
                    AgentEmailBinding.email_provider_id == email_provider_id,
                    AgentEmailBinding.mailbox_id == trial,
                )
                .first()
            )
            if existing is None:
                return trial
        raise LocalPartUnavailable(
            f"All variants of local-part {candidate!r} are taken on provider {email_provider_id} "
            f"(tried {_MAX_COLLISION_RETRIES} suffixes). Manually pick a unique local_part."
        )

    @staticmethod
    def _iter_local_part_candidates(base: str) -> List[str]:
        """Yield ``base, base-2, base-3, ..., base-N`` up to the retry cap.

        Static for testability — the order and shape of the collision
        suffixes is part of the contract operators see in their inboxes.
        """
        candidates = [base]
        for i in range(2, _MAX_COLLISION_RETRIES + 1):
            candidates.append(f"{base}-{i}")
        return candidates

    def _binding_to_info(
        self,
        *,
        agent: Agent,
        binding: AgentEmailBinding,
        provider: EmailProvider,
        newly_provisioned: bool,
    ) -> AgentInboxInfo:
        """Project (binding, provider) into the plain-data response dataclass."""
        return AgentInboxInfo(
            agent_id=int(agent.id),
            email_address=binding.email_address or f"{binding.mailbox_id}@unknown",
            local_part=binding.mailbox_id,
            email_provider_id=int(provider.id),
            email_provider_name=str(provider.provider_name),
            binding_id=int(binding.id),
            mailbox_id=binding.mailbox_id,
            mailbox_name=binding.mailbox_name,
            is_primary=bool(binding.is_primary),
            can_read=bool(binding.can_read),
            can_send=bool(binding.can_send),
            can_reply=bool(binding.can_reply),
            supports_inbound=bool(provider.supports_inbound),
            newly_provisioned=newly_provisioned,
        )


def reconcile_agent_inboxes(
    db: Session,
    ecosystem_id: Optional[int] = None,
    *,
    agent_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Provision inboxes for every agent that declared an ``email_inbox`` intent.

    Reads ``agent.settings['email_inbox']`` (stored by the seed/import/runtime
    create paths via ``email_inbox_intent.normalize_email_inbox_intent``) and
    provisions the corresponding ``AgentEmailBinding`` through
    ``AgentInboxProvisioningService``. Designed to run:

      - at the **end of seed** (after both agents and email providers exist —
        agents are created before providers, so inline provisioning at
        agent-create time can't work), and
      - **per-agent at runtime** (pass ``agent_id``) right after an agent is
        created via REST/MCP.

    Idempotent (provisioning returns the existing binding) and non-fatal per
    agent: a missing provider or a malformed intent on one agent is recorded
    and skipped, never aborting the sweep. Returns a structured summary.

    Args:
        db: SQLAlchemy session.
        ecosystem_id: Restrict the sweep to one ecosystem. ``None`` sweeps all.
        agent_id: Restrict to a single agent (runtime create path).

    Returns:
        ``{"examined", "provisioned", "existing", "skipped", "errors",
        "details": [{"agent", "status", ...}]}``.
    """
    # Imported lazily to keep this module's import graph free of the
    # authoring-layer parser (and to avoid any import cycle).
    from modules.agents.email_inbox_intent import (
        EmailInboxIntentError,
        normalize_email_inbox_intent,
    )

    query = db.query(Agent)
    if agent_id is not None:
        query = query.filter(Agent.id == agent_id)
    if ecosystem_id is not None:
        query = query.filter(Agent.ecosystem_id == ecosystem_id)
    agents = query.all()

    summary: Dict[str, Any] = {
        "examined": 0,
        "provisioned": 0,
        "existing": 0,
        "skipped": 0,
        "errors": 0,
        "details": [],
    }

    for agent in agents:
        settings = agent.settings if isinstance(agent.settings, dict) else {}
        raw = settings.get("email_inbox")
        if not raw:
            continue
        summary["examined"] += 1

        try:
            intent = normalize_email_inbox_intent(raw)
        except EmailInboxIntentError as exc:
            summary["errors"] += 1
            summary["details"].append(
                {"agent": agent.slug, "status": "error", "reason": f"invalid email_inbox: {exc}"}
            )
            continue

        if not intent:
            continue

        if agent.ecosystem_id is None:
            summary["skipped"] += 1
            summary["details"].append(
                {"agent": agent.slug, "status": "skipped", "reason": "agent has no ecosystem"}
            )
            continue

        try:
            service = AgentInboxProvisioningService(db, ecosystem_id=int(agent.ecosystem_id))
            info = service.provision_from_intent(agent.id, intent)
            if info.newly_provisioned:
                summary["provisioned"] += 1
                status = "provisioned"
            else:
                summary["existing"] += 1
                status = "existing"
            summary["details"].append(
                {"agent": agent.slug, "status": status, "address": info.email_address}
            )
        except NoEmailProviderConfigured as exc:
            # Expected when the ecosystem has no (matching) provider yet —
            # a skip, not an error. The intent stays on the agent so a later
            # reconcile (once a provider is configured) picks it up.
            summary["skipped"] += 1
            summary["details"].append(
                {"agent": agent.slug, "status": "skipped", "reason": str(exc)}
            )
        except AgentInboxProvisioningError as exc:
            summary["errors"] += 1
            summary["details"].append(
                {"agent": agent.slug, "status": "error", "reason": str(exc)}
            )
        except Exception as exc:  # noqa: BLE001 — one bad agent must not abort the sweep
            db.rollback()
            summary["errors"] += 1
            summary["details"].append(
                {"agent": agent.slug, "status": "error", "reason": f"unexpected: {exc}"}
            )

    logger.info(
        "Agent inbox reconcile: examined=%d provisioned=%d existing=%d skipped=%d errors=%d",
        summary["examined"], summary["provisioned"], summary["existing"],
        summary["skipped"], summary["errors"],
    )
    return summary
