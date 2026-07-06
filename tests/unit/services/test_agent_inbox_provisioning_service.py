"""Tests for AgentInboxProvisioningService.

This service is critical platform infrastructure — every agent on the
platform will eventually have an inbox provisioned through it, and the
provisioning happens at agent-onboarding time (or via reset/seed paths
that run thousands of times during development). The tests below cover
the full surface deliberately, because integration testing this against
a real Postgres + email-provider is expensive and most failures here
manifest at provisioning time, not at message-delivery time.

Failure modes covered:

- Happy-path provision: new agent gets an inbox bound to the ecosystem
  default provider.
- Idempotent re-provision: calling twice yields the same address; the
  second call signals ``newly_provisioned=False``.
- Explicit provider selection: caller specifies which EmailProvider to
  bind to.
- Provider selection when no default is set: falls back to first active.
- No active provider in ecosystem: clear error, not IntegrityError.
- Cross-ecosystem rejection: agent in ecosystem A can't be provisioned
  by a service scoped to ecosystem B.
- Local-part collision: two agents whose slugs normalize to the same
  local-part get distinct ``<slug>``, ``<slug>-2`` addresses.
- Explicit local-part: caller-supplied value used verbatim (after
  validation).
- Local-part validation: malformed input rejected with clear error.
- Slug normalization: weird-character slugs collapse to a valid
  local-part.
- Agent without a slug: falls back to ``agent-<id>``.
- Domain resolution: provider_config -> inbound_config -> placeholder
  fallback.
- Agent.email column sync: populated when null, not overwritten when set.
- Deprovisioning: removes binding(s); idempotent on already-empty.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import MagicMock, patch

import pytest

from modules.services.agent_inbox_provisioning_service import (
    AgentInboxProvisioningError,
    AgentInboxProvisioningService,
    AgentNotFound,
    InvalidLocalPart,
    LocalPartUnavailable,
    NoEmailProviderConfigured,
    _LOCAL_PART_RE,
)


# ---------------------------------------------------------------------------
# In-memory test fixtures
# ---------------------------------------------------------------------------

class _FakeDB:
    """A minimal in-memory db.query() shim shaped for this service's calls.

    Only models four kinds of queries because that's all the service makes:
      - Agent by id
      - EmailProvider by ecosystem + active (with optional id/is_default filter)
      - AgentEmailBinding existence by (agent_id, email_provider_id)
      - AgentEmailBinding existence by (email_provider_id, mailbox_id)
      - AgentEmailBinding listing for deprovision

    Tracks add/delete/flush/commit so tests can assert the right
    mutations happened.
    """

    def __init__(self, agents=None, providers=None, bindings=None):
        self.agents: List[Any] = list(agents or [])
        self.providers: List[Any] = list(providers or [])
        self.bindings: List[Any] = list(bindings or [])
        self.added: List[Any] = []
        self.deleted: List[Any] = []
        self.flushed = 0
        self.committed = 0
        self._next_binding_id = 100

    def add(self, obj):
        # Stamp the id the way SQLAlchemy would on flush.
        if not getattr(obj, "id", None):
            obj.id = self._next_binding_id
            self._next_binding_id += 1
        self.added.append(obj)
        if obj.__class__.__name__ == "AgentEmailBinding":
            self.bindings.append(obj)
        # Track freshly-created providers so a later query(EmailProvider) (e.g.
        # the connection-mode self-provision path) can resolve them by id.
        if obj.__class__.__name__ == "EmailProvider" and obj not in self.providers:
            self.providers.append(obj)

    def delete(self, obj):
        self.deleted.append(obj)
        if obj in self.bindings:
            self.bindings.remove(obj)

    def flush(self):
        self.flushed += 1

    def commit(self):
        self.committed += 1

    def query(self, model):
        return _FakeQuery(self, model)


class _FakeQuery:
    """Tracks filter() calls so the service can compose them; resolves on .first()/.all()."""

    def __init__(self, db: _FakeDB, model):
        self.db = db
        self.model = model
        self._filters: List[Any] = []
        # SQLAlchemy column-only selections (db.query(Model.col)) — service
        # uses this for AgentEmailBinding.id existence check.
        self._column_select = hasattr(model, "expression")

    def filter(self, *args, **kwargs):
        # Return a fresh query so chained .filter() calls don't mutate a
        # shared base query. Real SQLAlchemy Query is immutable this way; the
        # prior mutate-and-return-self aliased filters across reuse of a base
        # query (e.g. provider resolution's default-then-first-active
        # fallback reuses one base_query), which silently broke once
        # SQLAlchemy 2.0 changed clause stringification so the spurious
        # carried-over filter actually matched.
        clone = _FakeQuery(self.db, self.model)
        clone._filters = list(self._filters) + list(args)
        return clone

    def order_by(self, *args, **kwargs):
        return self

    def first(self):
        rows = self._resolve_rows()
        return rows[0] if rows else None

    def all(self):
        return self._resolve_rows()

    def _resolve_rows(self) -> List[Any]:
        """Apply each filter clause by class-introspection.

        We don't try to evaluate SQLAlchemy ColumnOperators properly —
        instead we infer intent from the clause repr. This is enough for
        the service's filter shapes and keeps the fake small.
        """
        if hasattr(self.model, "__name__"):
            # db.query(Model)
            model_name = self.model.__name__
        else:
            # db.query(Model.column): resolve the owning mapped class.
            # SQLAlchemy 2.0 exposes InstrumentedAttribute.class_ directly;
            # the older `.expression.element.class_` chain raises
            # AttributeError on AnnotatedColumn under SA 2.0.
            owner = getattr(self.model, "class_", None)
            model_name = owner.__name__ if owner is not None else ""
        if model_name == "Agent":
            rows = list(self.db.agents)
        elif model_name == "EmailProvider":
            rows = list(self.db.providers)
        elif model_name in ("AgentEmailBinding", "id"):
            rows = list(self.db.bindings)
        else:
            rows = []

        # Apply filter predicates by sniffing their repr; SQLAlchemy's
        # ColumnElement.__repr__ contains the column name + the bound
        # parameter, which is enough to disambiguate the service's
        # filter shapes.
        for clause in self._filters:
            rows = self._apply_clause(rows, clause)
        return rows

    @staticmethod
    def _apply_clause(rows: List[Any], clause: Any) -> List[Any]:
        """Apply a single SQLAlchemy filter clause to the in-memory rows.

        We match on the clause's repr because constructing a full
        ColumnOperator-aware evaluator just for these tests is overkill.
        """
        text = str(clause).lower()

        def has(row, attr):
            return hasattr(row, attr) and getattr(row, attr) is not None

        try:
            right = clause.right.value
        except AttributeError:
            right = None

        if "agents.id" in text and right is not None:
            return [r for r in rows if getattr(r, "id", None) == right]
        if "agents.ecosystem_id" in text and right is not None:
            return [r for r in rows if getattr(r, "ecosystem_id", None) == right]
        if "email_providers.id" in text and right is not None:
            return [r for r in rows if getattr(r, "id", None) == right]
        if "email_providers.ecosystem_id" in text and right is not None:
            return [r for r in rows if getattr(r, "ecosystem_id", None) == right]
        if "email_providers.is_active" in text:
            return [r for r in rows if getattr(r, "is_active", False) is True]
        if "email_providers.is_default" in text:
            return [r for r in rows if getattr(r, "is_default", False) is True]
        if "agent_email_bindings.agent_id" in text and right is not None:
            return [r for r in rows if getattr(r, "agent_id", None) == right]
        if "agent_email_bindings.email_provider_id" in text and right is not None:
            return [r for r in rows if getattr(r, "email_provider_id", None) == right]
        if "agent_email_bindings.mailbox_id" in text and right is not None:
            return [r for r in rows if getattr(r, "mailbox_id", None) == right]
        # Unknown clause: don't filter (test will assert wider set than expected).
        return rows


def _make_agent(*, agent_id=10, slug="uncertain-eric", name="Uncertain Eric", ecosystem_id=42, email=None):
    return SimpleNamespace(id=agent_id, slug=slug, name=name, ecosystem_id=ecosystem_id, email=email)


def _make_provider(
    *,
    provider_id=200,
    ecosystem_id=42,
    is_active=True,
    is_default=True,
    provider_name="sendgrid",
    provider_config: Optional[Dict[str, Any]] = None,
    inbound_config: Optional[Dict[str, Any]] = None,
    supports_inbound=True,
):
    return SimpleNamespace(
        id=provider_id,
        ecosystem_id=ecosystem_id,
        is_active=is_active,
        is_default=is_default,
        provider_name=provider_name,
        provider_config=provider_config or {},
        inbound_config=inbound_config,
        supports_inbound=supports_inbound,
        created_at=datetime.now(timezone.utc),
    )


def _make_binding(*, binding_id=300, agent_id=10, provider_id=200, mailbox_id="some-mailbox",
                  email_address=None, is_primary=False):
    return SimpleNamespace(
        __class__=type("AgentEmailBinding", (), {}),  # so isinstance checks pass
        id=binding_id,
        agent_id=agent_id,
        email_provider_id=provider_id,
        mailbox_id=mailbox_id,
        email_address=email_address or f"{mailbox_id}@example.com",
        mailbox_name=None,
        is_primary=is_primary,
        can_read=True,
        can_send=True,
        can_reply=True,
        can_forward=False,
        can_manage_labels=True,
        can_manage_drafts=True,
        binding_config={},
        created_at=datetime.now(timezone.utc),
    )


# ---------------------------------------------------------------------------
# Happy paths
# ---------------------------------------------------------------------------

def test_provision_creates_binding_with_default_provider():
    agent = _make_agent()
    provider = _make_provider(provider_config={"inbound_domain": "agents.example.com"})
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    result = svc.provision_agent_inbox(agent_id=10)

    assert result.newly_provisioned is True
    assert result.email_address == "uncertain-eric@agents.example.com"
    assert result.local_part == "uncertain-eric"
    assert result.email_provider_id == 200
    assert result.email_provider_name == "sendgrid"
    assert result.is_primary is True
    assert result.can_read is True
    assert result.can_send is True
    assert result.supports_inbound is True
    # Binding was created (one item in db.added that's an AgentEmailBinding).
    bindings_added = [o for o in db.added if o.__class__.__name__ == "AgentEmailBinding"]
    assert len(bindings_added) == 1
    assert db.committed >= 1


def test_provision_is_idempotent_on_resecond_call():
    """Re-calling provision returns the existing binding without creating a new one."""
    agent = _make_agent()
    provider = _make_provider(provider_config={"inbound_domain": "example.com"})
    existing_binding = _make_binding(
        agent_id=10, provider_id=200, mailbox_id="uncertain-eric",
        email_address="uncertain-eric@example.com", is_primary=True,
    )
    db = _FakeDB(agents=[agent], providers=[provider], bindings=[existing_binding])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    result = svc.provision_agent_inbox(agent_id=10)

    assert result.newly_provisioned is False
    assert result.email_address == "uncertain-eric@example.com"
    assert result.binding_id == existing_binding.id
    # No new binding was added
    bindings_added = [o for o in db.added if o.__class__.__name__ == "AgentEmailBinding"]
    assert len(bindings_added) == 0


def test_provision_with_explicit_provider_id():
    agent = _make_agent()
    primary = _make_provider(provider_id=200, is_default=True, provider_config={"inbound_domain": "primary.example.com"})
    secondary = _make_provider(provider_id=201, is_default=False, provider_config={"inbound_domain": "secondary.example.com"})
    db = _FakeDB(agents=[agent], providers=[primary, secondary])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    result = svc.provision_agent_inbox(agent_id=10, email_provider_id=201)
    assert result.email_provider_id == 201
    assert result.email_address.endswith("@secondary.example.com")


def test_provision_falls_back_to_first_active_when_no_default():
    """When no provider has is_default=True, use the first active provider."""
    agent = _make_agent()
    p1 = _make_provider(provider_id=200, is_default=False, provider_config={"inbound_domain": "first.example.com"})
    p2 = _make_provider(provider_id=201, is_default=False, provider_config={"inbound_domain": "second.example.com"})
    db = _FakeDB(agents=[agent], providers=[p1, p2])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    result = svc.provision_agent_inbox(agent_id=10)
    assert result.email_provider_id in (200, 201)  # whichever is first by created_at


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------

def test_provision_raises_when_agent_not_found():
    db = _FakeDB(agents=[], providers=[_make_provider()])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    with pytest.raises(AgentNotFound):
        svc.provision_agent_inbox(agent_id=999)


def test_provision_raises_when_agent_in_different_ecosystem():
    """Cross-ecosystem provisioning is rejected — tenant isolation."""
    agent = _make_agent(ecosystem_id=99)  # Different ecosystem than the service.
    db = _FakeDB(agents=[agent], providers=[_make_provider(ecosystem_id=42)])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    with pytest.raises(AgentNotFound, match="belongs to ecosystem 99"):
        svc.provision_agent_inbox(agent_id=agent.id)


def test_provision_raises_when_no_email_provider_configured():
    """Clear error, not raw IntegrityError, when ecosystem has no provider."""
    agent = _make_agent()
    db = _FakeDB(agents=[agent], providers=[])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    with pytest.raises(NoEmailProviderConfigured):
        svc.provision_agent_inbox(agent_id=10)


def test_provision_raises_when_explicit_provider_id_not_found():
    agent = _make_agent()
    db = _FakeDB(agents=[agent], providers=[_make_provider(provider_id=200)])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    with pytest.raises(NoEmailProviderConfigured, match="EmailProvider 999"):
        svc.provision_agent_inbox(agent_id=10, email_provider_id=999)


# ---------------------------------------------------------------------------
# Local-part handling
# ---------------------------------------------------------------------------

def test_explicit_local_part_used_verbatim():
    agent = _make_agent()
    provider = _make_provider(provider_config={"inbound_domain": "example.com"})
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    result = svc.provision_agent_inbox(agent_id=10, local_part="eric-the-writer")
    assert result.local_part == "eric-the-writer"
    assert result.email_address == "eric-the-writer@example.com"


@pytest.mark.parametrize("bad", [
    "eric@host",     # contains @
    "eric space",    # whitespace
    "eric/",         # slash
    "",              # empty
    "-leading-dash", # starts with non-alphanumeric
    "x" * 65,        # too long
])
def test_invalid_local_part_rejected(bad):
    agent = _make_agent()
    provider = _make_provider(provider_config={"inbound_domain": "example.com"})
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    with pytest.raises(InvalidLocalPart):
        svc.provision_agent_inbox(agent_id=10, local_part=bad)


def test_uppercase_local_part_is_normalized_not_rejected():
    """Case is normalized, not rejected: ``_compute_local_part`` lowercases a
    requested local-part before validating, so 'Eric' becomes a valid 'eric'.
    (Local-parts are treated case-insensitively for routing/log readability.)"""
    agent = _make_agent()
    provider = _make_provider(provider_config={"inbound_domain": "example.com"})
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    result = svc.provision_agent_inbox(agent_id=10, local_part="Eric")
    assert result.local_part == "eric"
    assert result.email_address == "eric@example.com"


def test_slug_with_invalid_chars_is_normalized():
    """An agent slug with characters outside the local-part charset
    should normalize to a valid local-part."""
    agent = _make_agent(slug="Eric:The/Writer")
    provider = _make_provider(provider_config={"inbound_domain": "example.com"})
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    result = svc.provision_agent_inbox(agent_id=10)
    assert _LOCAL_PART_RE.match(result.local_part)
    assert result.local_part == "eric-the-writer"


def test_empty_slug_falls_back_to_agent_id():
    """No usable slug → use ``agent-<id>`` so provisioning always succeeds."""
    agent = _make_agent(slug="")  # impossible in prod but we want graceful handling
    provider = _make_provider(provider_config={"inbound_domain": "example.com"})
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    result = svc.provision_agent_inbox(agent_id=10)
    assert result.local_part == "agent-10"


def test_local_part_collision_picks_suffix():
    """Two agents whose slugs collide on local-part should get
    ``<slug>`` and ``<slug>-2``."""
    first_agent = _make_agent(agent_id=10, slug="eric")
    second_agent = _make_agent(agent_id=11, slug="eric")  # would collide
    provider = _make_provider(provider_config={"inbound_domain": "example.com"})
    existing_binding = _make_binding(
        agent_id=10, provider_id=provider.id, mailbox_id="eric",
        email_address="eric@example.com",
    )
    db = _FakeDB(
        agents=[first_agent, second_agent],
        providers=[provider],
        bindings=[existing_binding],
    )
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    result = svc.provision_agent_inbox(agent_id=11)
    assert result.local_part == "eric-2"
    assert result.email_address == "eric-2@example.com"


def test_collision_resolution_exhaustion_raises():
    """If somehow all 100 retry slots are taken, raise LocalPartUnavailable
    rather than silently spinning."""
    agent = _make_agent(slug="contested")
    provider = _make_provider(provider_config={"inbound_domain": "example.com"})
    # Pre-fill every variant so resolution exhausts.
    bindings = [_make_binding(agent_id=999, provider_id=provider.id, mailbox_id="contested")]
    for i in range(2, 101):
        bindings.append(_make_binding(agent_id=999, provider_id=provider.id, mailbox_id=f"contested-{i}"))
    db = _FakeDB(agents=[agent], providers=[provider], bindings=bindings)
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    with pytest.raises(LocalPartUnavailable):
        svc.provision_agent_inbox(agent_id=10)


# ---------------------------------------------------------------------------
# Domain resolution
# ---------------------------------------------------------------------------

def test_domain_resolution_prefers_inbound_domain_config():
    agent = _make_agent()
    provider = _make_provider(provider_config={
        "inbound_domain": "inbound.example.com",
        "default_from_domain": "outbound.example.com",
    })
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    result = svc.provision_agent_inbox(agent_id=10)
    assert result.email_address.endswith("@inbound.example.com")


def test_domain_resolution_falls_through_to_default_from_domain():
    agent = _make_agent()
    provider = _make_provider(provider_config={"default_from_domain": "outbound.example.com"})
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    result = svc.provision_agent_inbox(agent_id=10)
    assert result.email_address.endswith("@outbound.example.com")


def test_domain_resolution_falls_through_to_inbound_config():
    agent = _make_agent()
    provider = _make_provider(
        provider_config={},
        inbound_config={"domain": "inbound-only.example.com"},
    )
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    result = svc.provision_agent_inbox(agent_id=10)
    assert result.email_address.endswith("@inbound-only.example.com")


def test_domain_resolution_falls_back_to_placeholder():
    """When no domain config exists, use a placeholder rather than failing.
    This keeps provisioning robust during early ecosystem setup before
    DNS/MX records are wired."""
    agent = _make_agent()
    provider = _make_provider(provider_config={}, inbound_config=None)
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    result = svc.provision_agent_inbox(agent_id=10)
    assert "agents.example.invalid" in result.email_address


# ---------------------------------------------------------------------------
# Agent.email synchronization
# ---------------------------------------------------------------------------

def test_agent_email_populated_when_null():
    """A newly-provisioned agent gets its identity email column synced."""
    agent = _make_agent(email=None)
    provider = _make_provider(provider_config={"inbound_domain": "example.com"})
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    svc.provision_agent_inbox(agent_id=10)
    assert agent.email == "uncertain-eric@example.com"


def test_agent_email_preserved_when_set():
    """An agent that already has an email keeps it — provisioning binding
    lives alongside, doesn't overwrite the identity."""
    agent = _make_agent(email="eric@sonderuncertain.ly")  # existing identity
    provider = _make_provider(provider_config={"inbound_domain": "agents.example.com"})
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    result = svc.provision_agent_inbox(agent_id=10)
    # Agent's identity column unchanged; provisioning created the binding.
    assert agent.email == "eric@sonderuncertain.ly"
    # But the binding has the provisioned address.
    assert result.email_address == "uncertain-eric@agents.example.com"


def test_agent_email_sync_can_be_disabled():
    agent = _make_agent(email=None)
    provider = _make_provider(provider_config={"inbound_domain": "example.com"})
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    svc.provision_agent_inbox(agent_id=10, sync_agent_email_column=False)
    assert agent.email is None


# ---------------------------------------------------------------------------
# get_agent_inbox
# ---------------------------------------------------------------------------

def test_get_agent_inbox_returns_existing_binding():
    agent = _make_agent()
    provider = _make_provider()
    binding = _make_binding(
        agent_id=10, provider_id=200, mailbox_id="uncertain-eric",
        email_address="uncertain-eric@example.com", is_primary=True,
    )
    db = _FakeDB(agents=[agent], providers=[provider], bindings=[binding])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    info = svc.get_agent_inbox(agent_id=10)
    assert info is not None
    assert info.email_address == "uncertain-eric@example.com"
    assert info.newly_provisioned is False  # read-only


def test_get_agent_inbox_returns_none_when_no_binding():
    agent = _make_agent()
    db = _FakeDB(agents=[agent], providers=[_make_provider()])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    assert svc.get_agent_inbox(agent_id=10) is None


# ---------------------------------------------------------------------------
# Deprovisioning
# ---------------------------------------------------------------------------

def test_deprovision_removes_binding():
    agent = _make_agent()
    binding = _make_binding(agent_id=10, provider_id=200, mailbox_id="uncertain-eric")
    db = _FakeDB(agents=[agent], providers=[_make_provider()], bindings=[binding])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    assert svc.deprovision_agent_inbox(agent_id=10) is True
    assert binding in db.deleted


def test_deprovision_returns_false_when_nothing_to_remove():
    """Idempotent: deprovisioning an already-empty binding set is not an error."""
    agent = _make_agent()
    db = _FakeDB(agents=[agent], providers=[_make_provider()], bindings=[])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    assert svc.deprovision_agent_inbox(agent_id=10) is False


def test_deprovision_specific_provider_only():
    """When email_provider_id is specified, only that provider's binding is removed."""
    agent = _make_agent()
    p1_binding = _make_binding(binding_id=300, agent_id=10, provider_id=200)
    p2_binding = _make_binding(binding_id=301, agent_id=10, provider_id=201)
    db = _FakeDB(
        agents=[agent],
        providers=[_make_provider(provider_id=200), _make_provider(provider_id=201)],
        bindings=[p1_binding, p2_binding],
    )
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    svc.deprovision_agent_inbox(agent_id=10, email_provider_id=200)
    assert p1_binding in db.deleted
    assert p2_binding not in db.deleted


# ---------------------------------------------------------------------------
# external_address path: bind-to-existing semantics
#
# This is the Gmail / Outlook / IMAP-on-personal-account case. The agent
# already has an inbox somewhere; provisioning records the binding
# without composing a new address.
# ---------------------------------------------------------------------------

from modules.services.agent_inbox_provisioning_service import (
    InvalidExternalAddress,
    ProvisioningArgumentConflict,
)


def test_external_address_binds_to_existing_gmail():
    """Happy path: tenant has a Gmail account, operator binds the agent
    to it. No local-part composition; the literal address is stored."""
    agent = _make_agent()
    # Provider is the IMAP/Gmail-API one. The inbound_domain in
    # provider_config is irrelevant for external bindings — it'd be
    # used if we were composing addresses, but we're not.
    provider = _make_provider(
        provider_name="gmail",
        provider_config={"imap_host": "imap.gmail.com"},
    )
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    result = svc.provision_agent_inbox(
        agent_id=10,
        external_address="mycoolagent@gmail.com",
    )

    assert result.newly_provisioned is True
    assert result.email_address == "mycoolagent@gmail.com"
    # mailbox_id is "INBOX" (the conventional IMAP folder name),
    # NOT a derived local-part.
    assert result.local_part == "INBOX"
    assert result.email_provider_id == provider.id


def test_external_address_normalizes_case():
    """Email addresses are case-insensitive on the domain side; we
    normalize to lowercase so audit queries / routing matches don't
    care about the operator's typing style."""
    agent = _make_agent()
    provider = _make_provider()
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    result = svc.provision_agent_inbox(
        agent_id=10,
        external_address="MyCoolAgent@GMail.COM",
    )
    assert result.email_address == "mycoolagent@gmail.com"


def test_external_address_strips_whitespace():
    agent = _make_agent()
    provider = _make_provider()
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    result = svc.provision_agent_inbox(
        agent_id=10,
        external_address="  mycoolagent@gmail.com  ",
    )
    assert result.email_address == "mycoolagent@gmail.com"


def test_external_address_idempotent_re_call():
    """Re-provisioning the same agent on the same provider returns the
    existing binding (the idempotent path is unchanged — it keys on
    (agent_id, provider_id) regardless of composition mode)."""
    agent = _make_agent()
    provider = _make_provider()
    existing_binding = _make_binding(
        agent_id=10, provider_id=provider.id, mailbox_id="INBOX",
        email_address="mycoolagent@gmail.com", is_primary=True,
    )
    db = _FakeDB(agents=[agent], providers=[provider], bindings=[existing_binding])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    result = svc.provision_agent_inbox(
        agent_id=10,
        external_address="mycoolagent@gmail.com",
    )
    assert result.newly_provisioned is False
    assert result.email_address == "mycoolagent@gmail.com"


@pytest.mark.parametrize("bad", [
    "",
    "not-an-email",
    "@gmail.com",                  # no local part
    "mycoolagent@",                # no domain
    "mycoolagent@gmail",           # no TLD
    "my coolagent@gmail.com",      # whitespace in local part
    "mycoolagent@gmail .com",      # whitespace in domain
    "two@at@signs.com",            # multiple @
])
def test_external_address_invalid_format_rejected(bad):
    agent = _make_agent()
    db = _FakeDB(agents=[agent], providers=[_make_provider()])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    with pytest.raises(InvalidExternalAddress):
        svc.provision_agent_inbox(agent_id=10, external_address=bad)


def test_external_address_and_local_part_mutually_exclusive():
    """Caller can't have it both ways — pass one or the other."""
    agent = _make_agent()
    db = _FakeDB(agents=[agent], providers=[_make_provider()])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    with pytest.raises(ProvisioningArgumentConflict):
        svc.provision_agent_inbox(
            agent_id=10,
            local_part="eric",
            external_address="mycoolagent@gmail.com",
        )


def test_external_address_marks_binding_config():
    """The binding_config records ``external_binding=True`` so
    downstream code (admin UI, inbound poller setup) can tell at a
    glance whether the address was composed or external."""
    agent = _make_agent()
    provider = _make_provider()
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    svc.provision_agent_inbox(
        agent_id=10,
        external_address="mycoolagent@gmail.com",
    )
    # The binding the service added has external_binding=True in config.
    binding = next(o for o in db.added if o.__class__.__name__ == "AgentEmailBinding")
    assert binding.binding_config["external_binding"] is True
    assert binding.binding_config["external_address_source"] == "mycoolagent@gmail.com"


def test_external_address_syncs_agent_email_when_null():
    """Agent.email column gets populated with the external address —
    same rule as the compose path (fill if null, never overwrite)."""
    agent = _make_agent(email=None)
    provider = _make_provider()
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    svc.provision_agent_inbox(
        agent_id=10,
        external_address="mycoolagent@gmail.com",
    )
    assert agent.email == "mycoolagent@gmail.com"


def test_external_address_preserves_existing_agent_email():
    """If the agent already has an identity email, the external binding
    doesn't overwrite it. The binding still gets the external address;
    Agent.email stays at whatever identity it had."""
    agent = _make_agent(email="eric@sonderuncertain.ly")
    provider = _make_provider()
    db = _FakeDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    result = svc.provision_agent_inbox(
        agent_id=10,
        external_address="mycoolagent@gmail.com",
    )
    assert agent.email == "eric@sonderuncertain.ly"  # unchanged
    assert result.email_address == "mycoolagent@gmail.com"  # binding is the new external one


def test_external_address_bypasses_local_part_collision_check():
    """Two agents binding to *different* external addresses with the
    same provider must both succeed even though they share
    mailbox_id='INBOX'. The unique constraint is (agent_id, provider_id,
    mailbox_id) — different agent_ids satisfies it."""
    a1 = _make_agent(agent_id=10)
    a2 = _make_agent(agent_id=11)
    provider = _make_provider()
    # Pre-existing binding for agent 10 at "INBOX" on this provider
    existing = _make_binding(
        agent_id=10, provider_id=provider.id, mailbox_id="INBOX",
        email_address="alice@gmail.com", is_primary=True,
    )
    db = _FakeDB(agents=[a1, a2], providers=[provider], bindings=[existing])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    # Agent 11 provisions a different Gmail address — should succeed,
    # NOT try to suffix "INBOX-2" the way the compose path would.
    result = svc.provision_agent_inbox(
        agent_id=11,
        external_address="bob@gmail.com",
    )
    assert result.email_address == "bob@gmail.com"
    assert result.local_part == "INBOX"  # NOT INBOX-2


# ---------------------------------------------------------------------------
# Sanity: the regex contract
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("good", [
    "eric",
    "uncertain-eric",
    "agent-10",
    "x",
    "a1.b2-c3_d4",
    "x" * 64,
])
def test_valid_local_parts_pass_regex(good):
    assert _LOCAL_PART_RE.match(good) is not None


# ---------------------------------------------------------------------------
# reconcile_agent_inboxes: the seed/runtime sweep that turns a declared
# ``settings['email_inbox']`` intent into an actual binding once a provider
# exists. Idempotent + non-fatal per agent.
# ---------------------------------------------------------------------------

from modules.services.agent_inbox_provisioning_service import reconcile_agent_inboxes


def _agent_with_inbox(
    *, agent_id=10, slug="support-bot", name="Support Bot",
    ecosystem_id=42, email=None, inbox=None,
):
    """An agent SimpleNamespace carrying a settings['email_inbox'] intent.

    The reconciler reads ``agent.settings`` — the base ``_make_agent`` helper
    doesn't set it, so this builder adds the settings dict the sweep needs.
    """
    return SimpleNamespace(
        id=agent_id, slug=slug, name=name, ecosystem_id=ecosystem_id, email=email,
        settings={"email_inbox": inbox} if inbox is not None else {},
    )


def test_reconcile_provisions_declared_compose_inbox():
    agent = _agent_with_inbox(inbox={"mode": "compose", "primary": True})
    provider = _make_provider(provider_config={"inbound_domain": "agents.example.com"})
    db = _FakeDB(agents=[agent], providers=[provider])

    summary = reconcile_agent_inboxes(db, ecosystem_id=42)

    assert summary["examined"] == 1
    assert summary["provisioned"] == 1
    assert summary["existing"] == 0
    assert summary["errors"] == 0
    added = [o for o in db.added if o.__class__.__name__ == "AgentEmailBinding"]
    assert len(added) == 1
    assert added[0].email_address == "support-bot@agents.example.com"


def test_reconcile_skips_agents_without_intent():
    agent = _agent_with_inbox(inbox=None)  # settings == {}
    db = _FakeDB(agents=[agent], providers=[_make_provider()])

    summary = reconcile_agent_inboxes(db, ecosystem_id=42)

    assert summary["examined"] == 0
    assert summary["provisioned"] == 0


def test_reconcile_is_idempotent_with_existing_binding():
    agent = _agent_with_inbox(inbox={"mode": "compose"})
    provider = _make_provider(provider_config={"inbound_domain": "example.com"})
    existing = _make_binding(
        agent_id=10, provider_id=provider.id, mailbox_id="support-bot",
        email_address="support-bot@example.com", is_primary=True,
    )
    db = _FakeDB(agents=[agent], providers=[provider], bindings=[existing])

    summary = reconcile_agent_inboxes(db, ecosystem_id=42)

    assert summary["existing"] == 1
    assert summary["provisioned"] == 0
    added = [o for o in db.added if o.__class__.__name__ == "AgentEmailBinding"]
    assert len(added) == 0


def test_reconcile_external_intent_binds_literal_address():
    agent = _agent_with_inbox(inbox={"mode": "external", "address": "founder@example.org"})
    provider = _make_provider(provider_name="google_mail")
    db = _FakeDB(agents=[agent], providers=[provider])

    summary = reconcile_agent_inboxes(db, ecosystem_id=42)

    assert summary["provisioned"] == 1
    binding = next(o for o in db.added if o.__class__.__name__ == "AgentEmailBinding")
    assert binding.email_address == "founder@example.org"


def test_reconcile_skips_when_no_provider_configured():
    """Intent declared but the ecosystem has no provider yet → skip (not error).
    The intent stays on the agent so a later reconcile picks it up."""
    agent = _agent_with_inbox(inbox={"mode": "compose"})
    db = _FakeDB(agents=[agent], providers=[])

    summary = reconcile_agent_inboxes(db, ecosystem_id=42)

    assert summary["examined"] == 1
    assert summary["skipped"] == 1
    assert summary["provisioned"] == 0


def test_reconcile_skips_when_named_provider_missing():
    """A named provider that doesn't resolve is a skip with a clear reason,
    never a silent fallback to the default provider."""
    agent = _agent_with_inbox(inbox={"mode": "compose", "provider": "nonexistent"})
    db = _FakeDB(agents=[agent], providers=[])

    summary = reconcile_agent_inboxes(db, ecosystem_id=42)

    assert summary["skipped"] == 1
    assert summary["provisioned"] == 0


def test_reconcile_records_invalid_intent_as_error():
    agent = _agent_with_inbox(inbox={"mode": "carrier-pigeon"})
    db = _FakeDB(agents=[agent], providers=[_make_provider()])

    summary = reconcile_agent_inboxes(db, ecosystem_id=42)

    assert summary["errors"] == 1
    assert summary["provisioned"] == 0


def test_reconcile_honors_primary_false():
    agent = _agent_with_inbox(
        inbox={"mode": "external", "address": "alerts@example.org", "primary": False}
    )
    provider = _make_provider()
    db = _FakeDB(agents=[agent], providers=[provider])

    summary = reconcile_agent_inboxes(db, ecosystem_id=42)

    assert summary["provisioned"] == 1
    binding = next(o for o in db.added if o.__class__.__name__ == "AgentEmailBinding")
    assert binding.is_primary is False


def test_reconcile_single_agent_filter():
    a1 = _agent_with_inbox(agent_id=10, slug="a-one", inbox={"mode": "compose"})
    a2 = _agent_with_inbox(agent_id=11, slug="a-two", inbox={"mode": "compose"})
    provider = _make_provider(provider_config={"inbound_domain": "example.com"})
    db = _FakeDB(agents=[a1, a2], providers=[provider])

    summary = reconcile_agent_inboxes(db, ecosystem_id=42, agent_id=10)

    assert summary["examined"] == 1
    assert summary["provisioned"] == 1


def test_provision_from_intent_honors_explicit_provider_id():
    """An explicit email_provider_id in the intent overrides provider-by-name
    and the ecosystem default — the REST/operator selector path."""
    agent = _make_agent()
    p1 = _make_provider(provider_id=200, is_default=True, provider_config={"inbound_domain": "a.example.com"})
    p2 = _make_provider(provider_id=201, is_default=False, provider_config={"inbound_domain": "b.example.com"})
    db = _FakeDB(agents=[agent], providers=[p1, p2])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    info = svc.provision_from_intent(10, {"mode": "compose", "email_provider_id": 201, "primary": True})

    assert info.email_provider_id == 201
    assert info.email_address.endswith("@b.example.com")


# ---------------------------------------------------------------------------
# connection-mode external inbox: self-provision an awaiting-credential
# per-agent provider (the Gmail app-password path) + fire the notification
# ---------------------------------------------------------------------------

def test_connection_mode_creates_awaiting_credential_provider_and_binds():
    agent = _make_agent(agent_id=10, slug="activist-ally", name="Activist Ally")
    db = _FakeDB(agents=[agent], providers=[])  # no pre-existing provider
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    with patch("modules.services.agent_oauth_notification_service.AgentOAuthNotificationService") as notif:
        info = svc.provision_from_intent(
            10,
            {"mode": "external", "address": "activist.ally.gpt@gmail.com", "connection": "gmail-imap"},
        )

    providers_added = [o for o in db.added if o.__class__.__name__ == "EmailProvider"]
    assert len(providers_added) == 1
    p = providers_added[0]
    assert p.provider_name == "smtp"
    assert p.supports_inbound is True
    assert p.verification_status == "unverified"      # awaiting credential
    assert p.inbound_config["method"] == "imap"
    assert p.inbound_config["imap_host"] == "imap.gmail.com"
    assert p.inbound_config["imap_username"] == "activist.ally.gpt@gmail.com"
    # No credential present yet — that's the whole point (operator supplies it).
    assert "imap_password" not in p.inbound_config
    assert "secrets_ref" not in p.inbound_config

    # Agent bound to the freshly-created provider, on its literal address.
    assert info.email_address == "activist.ally.gpt@gmail.com"
    assert info.email_provider_id == p.id

    # The "needs credential / verify" notification was fired.
    notif.return_value.sync_provider_verification_notifications.assert_called_once()


def test_connection_mode_is_idempotent():
    agent = _make_agent(agent_id=10, slug="activist-ally", name="Activist Ally")
    db = _FakeDB(agents=[agent], providers=[])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    intent = {"mode": "external", "address": "activist.ally.gpt@gmail.com", "connection": "gmail-imap"}

    with patch("modules.services.agent_oauth_notification_service.AgentOAuthNotificationService"):
        svc.provision_from_intent(10, intent)
        svc.provision_from_intent(10, intent)

    # Re-running reuses the existing provider (matched by display_name) — no dup.
    providers_added = [o for o in db.added if o.__class__.__name__ == "EmailProvider"]
    assert len(providers_added) == 1


def test_connection_mode_unknown_preset_raises():
    agent = _make_agent()
    db = _FakeDB(agents=[agent], providers=[])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    with pytest.raises(NoEmailProviderConfigured):
        svc.provision_from_intent(
            10,
            {"mode": "external", "address": "a@x.com", "connection": "carrier-pigeon-imap"},
        )


@pytest.mark.parametrize("bad", [
    "",
    "-leading",
    ".dot-start",
    "_underscore-start",
    "Eric",
    "x" * 65,
    "x@y",
    "x y",
])
def test_invalid_local_parts_fail_regex(bad):
    assert _LOCAL_PART_RE.match(bad) is None
