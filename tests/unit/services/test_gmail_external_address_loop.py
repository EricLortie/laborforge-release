"""Integration-shape test: the Gmail-bound agent OTP loop.

Composes the primitives shipped across PRs #412 (credential shapes),
#414 (provision_agent_inbox / inbound parser / wait_for_email), and
this PR (external_address) into a single end-to-end flow that mirrors
what happens when a hobby agent on Gmail receives a Substack login code.

This test mocks at the right seams — there's no real IMAP / SendGrid
/ Gmail involved — but every primitive on the agent-facing path runs
for real:

  1. ``AgentInboxProvisioningService.provision_agent_inbox(external_address=...)``
     creates the AgentEmailBinding row pointing at the Gmail address.
  2. A synthetic ``InboundEmail`` (shaped like a Substack login email)
     is handed to the inbound parser, which produces the structured
     auth-extraction metadata that would normally land on the Message
     row.
  3. We assert the parser pulled out the OTP code with high confidence.
  4. We project the parsed result into the shape ``wait_for_email``
     would return and verify the agent-facing contract.

What this proves:

- The external_address path of ``provision_agent_inbox`` produces a
  binding that ``find_inbound_email_route`` can match against.
- The structured extractor (P6) reads the same body it would read in
  a real flow.
- The agent-facing fields (``otp_code``, ``magic_link``) are produced
  by the right composition.

What this does NOT prove (intentionally — those need real creds):

- The IMAP polling actually connects to Gmail.
- The Gmail app password works against `imap.gmail.com:993`.
- Google doesn't throttle the polling.
- The end-to-end latency from "email arrives" to "wait_for_email
  returns" is acceptable.

Those four are what the with-real-creds test phase covers.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from modules.email_providers.base import InboundEmail
from modules.models import Agent
from modules.services.agent_inbox_provisioning_service import (
    AgentInboxProvisioningService,
)
from modules.services.agent_email_routing_service import (
    find_inbound_email_route,
)
from modules.services.inbound_email_parser import extract_auth_signals


# ---------------------------------------------------------------------------
# Reusable fakes — slim versions of the structures the platform passes around.
# ---------------------------------------------------------------------------

class _BindingTrackingDB:
    """A db.query() shim that tracks AgentEmailBindings so both
    provisioning AND routing can see the same rows.

    The existing test files for each primitive have their own narrower
    fakes; this one is sized to support the cross-primitive composition
    by keeping the model→rows mapping coherent.
    """

    def __init__(self, *, agents, providers, bindings=None):
        self.agents = list(agents)
        self.providers = list(providers)
        self.bindings = list(bindings or [])
        self.added: List[Any] = []
        self.deleted: List[Any] = []
        self._next_id = 5000

    def add(self, obj):
        if obj.__class__.__name__ == "AgentEmailBinding":
            if not getattr(obj, "id", None):
                obj.id = self._next_id
                self._next_id += 1
            # Mirror the `agent` relationship a real session lazy-loads, so
            # find_inbound_email_route's ``binding.agent`` resolves. (SQLAlchemy
            # only accepts a real Agent here — hence _make_agent returns one.)
            try:
                if obj.agent is None:
                    obj.agent = next(
                        (a for a in self.agents if getattr(a, "id", None) == obj.agent_id),
                        None,
                    )
            except Exception:
                pass
            self.bindings.append(obj)
        self.added.append(obj)

    def delete(self, obj):
        self.deleted.append(obj)

    def flush(self):
        pass

    def commit(self):
        pass

    def query(self, model):
        return _BindingTrackingQuery(self, model)


class _BindingTrackingQuery:
    def __init__(self, db, model):
        self.db = db
        self.model = model
        self._filters = []

    def filter(self, *args, **kwargs):
        self._filters.extend(args)
        return self

    def join(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def limit(self, _n):
        return self

    def first(self):
        rows = self._resolve()
        return rows[0] if rows else None

    def all(self):
        return self._resolve()

    def _resolve(self):
        name = getattr(self.model, "__name__", str(self.model))
        if "AgentEmailBinding" in name:
            rows = list(self.db.bindings)
            own_table = "agent_email_bindings"
        elif "Agent" == name or name.endswith("Agent"):
            rows = list(self.db.agents)
            own_table = "agents"
        elif "EmailProvider" in name:
            rows = list(self.db.providers)
            own_table = "email_providers"
        else:
            rows = []
            own_table = ""
        for clause in self._filters:
            # Only evaluate clauses on the queried model's OWN table. A
            # joined-table filter (e.g. ``Agent.ecosystem_id`` on a binding
            # query, since find_inbound_email_route joins Agent) can't be
            # applied per-row without modeling the join — and the fixtures are
            # single-ecosystem + all-enabled, so skipping it is correct. (Before
            # this guard the agent-table filter was applied to binding rows,
            # which lack ``ecosystem_id``, dropping every binding.)
            if own_table and own_table not in str(clause).lower():
                continue
            rows = self._apply(rows, clause)
        return rows

    @staticmethod
    def _apply(rows, clause):
        text = str(clause).lower()
        try:
            right = clause.right.value
        except AttributeError:
            right = None

        if "agents.id" in text and right is not None:
            return [r for r in rows if getattr(r, "id", None) == right]
        if "agents.ecosystem_id" in text and right is not None:
            return [r for r in rows if getattr(r, "ecosystem_id", None) == right]
        if "agents.enabled" in text:
            # ``Agent.enabled == True`` filter — keep all by default (our
            # test fixtures don't have a disabled agent).
            return rows
        if "email_providers.id" in text and right is not None:
            return [r for r in rows if getattr(r, "id", None) == right]
        if "email_providers.ecosystem_id" in text and right is not None:
            return [r for r in rows if getattr(r, "ecosystem_id", None) == right]
        if "email_providers.is_active" in text:
            return [r for r in rows if getattr(r, "is_active", True)]
        if "email_providers.is_default" in text:
            return [r for r in rows if getattr(r, "is_default", False)]
        if "agent_email_bindings.agent_id" in text and right is not None:
            return [r for r in rows if getattr(r, "agent_id", None) == right]
        if "agent_email_bindings.email_provider_id" in text and right is not None:
            return [r for r in rows if getattr(r, "email_provider_id", None) == right]
        if "agent_email_bindings.mailbox_id" in text and right is not None:
            return [r for r in rows if getattr(r, "mailbox_id", None) == right]
        return rows


def _make_agent(*, agent_id=10, slug="uncertain-eric", name="Eric", ecosystem_id=42, email=None):
    # A real (transient) Agent ORM instance, not a SimpleNamespace — routing
    # reads ``binding.agent``, and SQLAlchemy's relationship rejects a non-ORM
    # value (needs ``_sa_instance_state``).
    return Agent(id=agent_id, slug=slug, name=name, ecosystem_id=ecosystem_id, enabled=True)


def _make_gmail_imap_provider(*, provider_id=200, ecosystem_id=42):
    return SimpleNamespace(
        id=provider_id,
        ecosystem_id=ecosystem_id,
        provider_name="smtp",  # the IMAP/SMTP provider class
        display_name="Gmail — IMAP",
        provider_config={
            "imap_host": "imap.gmail.com",
            "imap_port": 993,
            "smtp_host": "smtp.gmail.com",
            "smtp_port": 587,
            # Operator could store cred reference here or inline.
        },
        inbound_config={"method": "imap", "domain": "gmail.com"},
        is_active=True,
        is_default=False,
        supports_inbound=True,
        created_at=datetime.now(timezone.utc),
    )


# Patch ``get_effective_email_provider`` so routing can resolve our
# fake provider without going through the full ORM relationship dance.
@pytest.fixture(autouse=True)
def patch_get_effective_email_provider(monkeypatch):
    def _fake_get_effective(db, binding):
        for p in db.providers:
            if p.id == binding.email_provider_id:
                return p
        return None
    monkeypatch.setattr(
        "modules.services.agent_email_routing_service.get_effective_email_provider",
        _fake_get_effective,
    )


# ---------------------------------------------------------------------------
# The end-to-end composition test
# ---------------------------------------------------------------------------

# Realistic Substack login email body. Modeled after the actual
# template Substack uses for passwordless sign-in: explicit 6-digit
# code in monospaced block, magic-link URL with long token, polite
# explanatory copy.
_SUBSTACK_LOGIN_EMAIL_TEXT = """\
Sign in to Substack

Use this code to sign in to your Substack account:

    731924

Or click the link below to sign in instantly:

https://substack.com/sign-in?token=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJtIiwiaWF0IjoxNjM4MzYwMDAwfQ.xyz12345abcdef

This code and link will expire in 1 hour. If you didn't request this,
you can safely ignore this email.

— The Substack Team
"""


def test_gmail_bound_agent_receives_otp_code_end_to_end():
    """Compose external_address provisioning + routing + extraction
    into a single flow. Mirrors what happens when:

      1. Operator binds Eric to mycoolagent@gmail.com.
      2. Substack sends a login code to that address.
      3. Gmail receives it; LaborForge polls via IMAP and gets the
         InboundEmail.
      4. The inbound parser extracts the OTP.
      5. The agent receives the structured field.
    """
    agent = _make_agent(agent_id=10, slug="uncertain-eric", ecosystem_id=42)
    provider = _make_gmail_imap_provider(ecosystem_id=42)
    db = _BindingTrackingDB(agents=[agent], providers=[provider])

    # ── Step 1: provision the external Gmail binding ───────────────
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    info = svc.provision_agent_inbox(
        agent_id=10,
        external_address="mycoolagent@gmail.com",
        email_provider_id=provider.id,
    )
    assert info.newly_provisioned is True
    assert info.email_address == "mycoolagent@gmail.com"
    assert info.local_part == "INBOX"

    # ── Step 2: routing resolves inbound mail to the agent ─────────
    route = find_inbound_email_route(
        db,
        ecosystem_id=42,
        to_email="mycoolagent@gmail.com",
    )
    assert route is not None
    assert route.agent.id == 10
    assert route.binding.email_address == "mycoolagent@gmail.com"

    # ── Step 3: the inbound email arrives via IMAP polling ─────────
    # In production this is what WatchSubscriptionService /
    # InboundEmailService receive from the IMAP poll. We construct
    # the same shape directly to skip the polling layer.
    inbound = InboundEmail(
        from_email="no-reply@substack.com",
        to_email="mycoolagent@gmail.com",
        subject="Sign in to Substack",
        body_text=_SUBSTACK_LOGIN_EMAIL_TEXT,
        provider_name="smtp",
        received_at=datetime.now(timezone.utc),
    )

    # ── Step 4: the inbound parser extracts the structured fields ──
    # This is what runs inside InboundEmailService._add_email_as_message
    # against the same InboundEmail shape — we exercise it directly
    # because the message-creation glue requires a real Conversation
    # which is integration-test territory.
    extraction = extract_auth_signals(
        body_text=inbound.body_text,
        body_html=inbound.body_html,
        sender_email=inbound.from_email,
    )
    assert extraction.signal_detected is True
    assert extraction.otp_candidates, "expected the 6-digit code to be extracted"
    assert extraction.otp_candidates[0].code == "731924"
    assert extraction.otp_candidates[0].confidence >= 0.7
    assert extraction.magic_link_candidates, "expected the substack.com sign-in link to be extracted"
    assert "substack.com/sign-in" in extraction.magic_link_candidates[0].url

    # ── Step 5: the agent-facing response shape ────────────────────
    # This is what wait_for_email projects from the Message metadata.
    # We assemble it inline to assert the contract the agent sees.
    metadata = extraction.to_metadata_dict()
    agent_facing_response = {
        "matched": True,
        "from_email": inbound.from_email,
        "subject": inbound.subject,
        "otp_code": metadata["email_otp_code_best"],
        "magic_link": metadata["email_magic_link_best"],
        "auth_signal_detected": metadata["email_auth_signal_detected"],
    }
    assert agent_facing_response["otp_code"] == "731924"
    assert "substack.com" in agent_facing_response["magic_link"]
    assert agent_facing_response["auth_signal_detected"] is True


def test_external_address_routing_idempotent_re_provision():
    """Re-running provision on the same agent + provider doesn't break
    the routing — the binding is returned, not duplicated."""
    agent = _make_agent()
    provider = _make_gmail_imap_provider()
    db = _BindingTrackingDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)

    first = svc.provision_agent_inbox(
        agent_id=10,
        external_address="mycoolagent@gmail.com",
        email_provider_id=provider.id,
    )
    second = svc.provision_agent_inbox(
        agent_id=10,
        external_address="mycoolagent@gmail.com",
        email_provider_id=provider.id,
    )
    assert second.newly_provisioned is False
    assert second.binding_id == first.binding_id

    # Routing still resolves cleanly.
    route = find_inbound_email_route(
        db,
        ecosystem_id=42,
        to_email="mycoolagent@gmail.com",
    )
    assert route is not None and route.agent.id == 10


def test_external_address_does_not_match_other_addresses():
    """An inbound to ``alice@gmail.com`` doesn't route to the binding
    for ``mycoolagent@gmail.com``. Sanity check on the address-exact
    matching in find_inbound_email_route."""
    agent = _make_agent()
    provider = _make_gmail_imap_provider()
    db = _BindingTrackingDB(agents=[agent], providers=[provider])
    svc = AgentInboxProvisioningService(db, ecosystem_id=42)
    svc.provision_agent_inbox(
        agent_id=10,
        external_address="mycoolagent@gmail.com",
        email_provider_id=provider.id,
    )
    # An unrelated inbound shouldn't route to Eric.
    route = find_inbound_email_route(
        db,
        ecosystem_id=42,
        to_email="alice@gmail.com",
    )
    assert route is None
