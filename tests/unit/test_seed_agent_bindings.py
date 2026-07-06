"""Tests for the agent-bindings seeder.

The seeder reads a gitignored YAML file and applies every declared
binding via UnifiedCredentialService + AgentInboxProvisioningService.
The tests below cover the surface deliberately: malformed YAML,
missing ecosystems / agents, idempotency, preset expansion, dry-run
mode, and the integration between the three steps (credential store,
provider create/match, agent binding).

Pluggable factories let the tests inject fakes for the credential
service and the provisioning service, so we exercise the seeder's
orchestration logic without dragging in the full ORM machinery.
"""

from __future__ import annotations

import textwrap
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock

import pytest

from modules.seed_agent_bindings import (
    AgentBindingSeeder,
    BindingResult,
    SeedResult,
    _PROVIDER_PRESETS,
    _credential_values_match,
    _oauth_status_for_credential_shape,
    seed_agent_bindings_from_config,
)


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class _FakeCredentialService:
    def __init__(self, db, ecosystem_id):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.stored: List[Dict[str, Any]] = []
        # Pre-existing credentials the operator left behind from prior
        # seeds. Keyed by (namespace, identifier). Tests populate this
        # to exercise the rotation-detection path.
        self.existing: Dict[tuple, Dict[str, Any]] = {}

    def store_credential(self, *, namespace, identifier, shape_type, values, **_kwargs):
        self.stored.append({
            "namespace": namespace,
            "identifier": identifier,
            "shape_type": shape_type,
            "values": dict(values),
            "ecosystem_id": self.ecosystem_id,
        })
        # Update the pre-existing map so a subsequent get_credential in
        # the same run sees the freshly-stored value.
        self.existing[(namespace, identifier)] = {
            **dict(values),
            "__shape__": shape_type,
            "__stored_at__": "2026-05-24T00:00:00+00:00",
        }
        return True

    def get_credential(self, *, namespace, identifier, expected_shape=None):
        return self.existing.get((namespace, identifier))


class _FakeProvisioningInfo:
    def __init__(self, *, newly_provisioned=True, email_address="x@y.com", binding_id=1):
        self.newly_provisioned = newly_provisioned
        self.email_address = email_address
        self.binding_id = binding_id


class _FakeProvisioningService:
    def __init__(self, db, ecosystem_id):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.provisioned: List[Dict[str, Any]] = []

    def provision_agent_inbox(self, *, agent_id, external_address=None, email_provider_id=None, **_kwargs):
        self.provisioned.append({
            "agent_id": agent_id,
            "external_address": external_address,
            "email_provider_id": email_provider_id,
            "ecosystem_id": self.ecosystem_id,
        })
        # Return newly_provisioned=True on first call, False on re-call
        already = sum(
            1 for p in self.provisioned[:-1]
            if p["agent_id"] == agent_id and p["email_provider_id"] == email_provider_id
        )
        return _FakeProvisioningInfo(
            newly_provisioned=(already == 0),
            email_address=external_address or "",
            binding_id=len(self.provisioned),
        )


class _FakeDB:
    """Tracks Ecosystem / Agent / EmailProvider lookups by slug / id.

    Tracks ``commits`` count so tests can assert the seeder commits
    per-binding (regression guard against the silent-rollback bug
    where the seeder modified rows but relied on downstream services
    to commit, which only worked on first-create runs).
    """

    def __init__(self, ecosystems=None, agents=None, providers=None):
        self.ecosystems = list(ecosystems or [])
        self.agents = list(agents or [])
        self.providers = list(providers or [])
        self.commit_count = 0
        self.rollback_count = 0
        self.added: List[Any] = []
        self._next_id = 5000

    def add(self, obj):
        if obj.__class__.__name__ == "EmailProvider":
            if not getattr(obj, "id", None):
                obj.id = self._next_id
                self._next_id += 1
            self.providers.append(obj)
        self.added.append(obj)

    def flush(self):
        pass

    def commit(self):
        self.commit_count += 1

    def rollback(self):
        self.rollback_count += 1

    def query(self, model):
        return _FakeQuery(self, model)


class _FakeQuery:
    def __init__(self, db, model):
        self.db = db
        self.model = model
        self._filters = []

    def filter(self, *args):
        self._filters.extend(args)
        return self

    def first(self):
        rows = self._resolve()
        return rows[0] if rows else None

    def all(self):
        return self._resolve()

    def _resolve(self):
        name = getattr(self.model, "__name__", str(self.model))
        if "Ecosystem" in name and "Subscription" not in name and "Membership" not in name:
            rows = list(self.db.ecosystems)
        elif "Agent" in name:
            rows = list(self.db.agents)
        elif "EmailProvider" in name:
            rows = list(self.db.providers)
        else:
            rows = []
        for clause in self._filters:
            rows = self._apply(rows, clause)
        return rows

    @staticmethod
    def _apply(rows, clause):
        text = str(clause).lower()
        try:
            right = clause.right.value
        except AttributeError:
            right = None
        if "ecosystems.slug" in text and right is not None:
            return [r for r in rows if getattr(r, "slug", None) == right]
        if "ecosystems.id" in text and right is not None:
            return [r for r in rows if getattr(r, "id", None) == right]
        if "agents.slug" in text and right is not None:
            return [r for r in rows if getattr(r, "slug", None) == right]
        if "agents.ecosystem_id" in text and right is not None:
            return [r for r in rows if getattr(r, "ecosystem_id", None) == right]
        if "email_providers.ecosystem_id" in text and right is not None:
            return [r for r in rows if getattr(r, "ecosystem_id", None) == right]
        if "email_providers.display_name" in text and right is not None:
            return [r for r in rows if getattr(r, "display_name", None) == right]
        return rows


def _make_ecosystem(*, ecosystem_id=42, slug="sonder-uncertainly"):
    return SimpleNamespace(id=ecosystem_id, slug=slug)


def _make_agent(*, agent_id=10, slug="uncertain-eric", ecosystem_id=42):
    return SimpleNamespace(id=agent_id, slug=slug, ecosystem_id=ecosystem_id)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write_yaml(tmp_path: Path, content: str) -> Path:
    cfg = tmp_path / "agent_bindings.yaml"
    cfg.write_text(textwrap.dedent(content), encoding="utf-8")
    return cfg


def _make_seeder(db, *, dry_run=False) -> AgentBindingSeeder:
    return AgentBindingSeeder(
        db=db,
        dry_run=dry_run,
        credential_service_factory=_FakeCredentialService,
        provisioning_service_factory=_FakeProvisioningService,
    )


# ---------------------------------------------------------------------------
# File-loading edge cases
# ---------------------------------------------------------------------------

class TestFileLoading:

    def test_missing_file_is_not_an_error(self, tmp_path):
        """The file is gitignored and optional. Missing file = no-op
        with success."""
        seeder = _make_seeder(_FakeDB())
        result = seeder.run(tmp_path / "nope.yaml")
        assert result.success
        assert result.total_entries == 0

    def test_empty_file_is_no_op(self, tmp_path):
        cfg = _write_yaml(tmp_path, "")
        seeder = _make_seeder(_FakeDB())
        result = seeder.run(cfg)
        assert result.success
        assert result.total_entries == 0

    def test_malformed_yaml_returns_load_error(self, tmp_path):
        cfg = _write_yaml(tmp_path, "ecosystems:\n  - this isn't a mapping")
        # Actually that's valid YAML — let me make truly malformed.
        cfg.write_text("ecosystems: {[", encoding="utf-8")
        seeder = _make_seeder(_FakeDB())
        result = seeder.run(cfg)
        assert not result.success
        assert result.load_error
        assert "Failed to parse" in result.load_error

    def test_non_mapping_root_rejected(self, tmp_path):
        cfg = _write_yaml(tmp_path, "- 1\n- 2\n")
        seeder = _make_seeder(_FakeDB())
        result = seeder.run(cfg)
        assert not result.success
        assert "mapping at the root" in result.load_error

    def test_unknown_schema_version_warns_but_continues(self, tmp_path, caplog):
        cfg = _write_yaml(tmp_path, """
            version: 99
            ecosystems: {}
        """)
        seeder = _make_seeder(_FakeDB())
        result = seeder.run(cfg)
        assert result.success
        assert any("version" in rec.message.lower() for rec in caplog.records)


# ---------------------------------------------------------------------------
# Ecosystem / agent resolution
# ---------------------------------------------------------------------------

class TestSlugResolution:

    def test_missing_ecosystem_skips_entries_with_skipped_status(self, tmp_path):
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              ghost-tenant:
                agents:
                  ghost-agent:
                    email_bindings:
                      - external_address: "ghost@example.com"
                        credential:
                          shape: username_password
                          values:
                            username: "ghost@example.com"
                            password: "x"
                        provider:
                          display_name: "Ghost"
        """)
        seeder = _make_seeder(_FakeDB())
        result = seeder.run(cfg)
        assert result.total_entries == 1
        assert result.skipped == 1
        assert result.errors == 0
        assert result.per_binding[0].status == "skipped"
        assert "ecosystem not found" in result.per_binding[0].detail

    def test_missing_agent_skips_with_clear_detail(self, tmp_path):
        eco = _make_ecosystem()
        db = _FakeDB(ecosystems=[eco])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  no-such-agent:
                    email_bindings:
                      - external_address: "x@example.com"
                        credential:
                          shape: username_password
                          values:
                            username: "x@example.com"
                            password: "y"
                        provider:
                          display_name: "X"
        """)
        seeder = _make_seeder(db)
        result = seeder.run(cfg)
        assert result.skipped == 1
        assert result.per_binding[0].detail == "agent not found"

    def test_happy_path_applies_credential_provider_and_binding(self, tmp_path):
        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "uncertaineric@gmail.com"
                        credential:
                          shape: username_password
                          namespace: gmail
                          identifier: uncertain-eric
                          values:
                            username: "uncertaineric@gmail.com"
                            password: "app-password"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail — Uncertain Eric"
                          is_default: false
                          supports_inbound: true
        """)
        seeder = _make_seeder(db)
        result = seeder.run(cfg)

        assert result.success
        assert result.applied == 1
        bind = result.per_binding[0]
        assert bind.status == "applied"
        assert bind.credential_stored is True
        assert bind.provider_created is True
        assert bind.binding_created is True
        # EmailProvider row was created.
        assert any(p.display_name == "Gmail — Uncertain Eric" for p in db.providers)


# ---------------------------------------------------------------------------
# Preset expansion
# ---------------------------------------------------------------------------

class TestPresetExpansion:

    def test_gmail_preset_fills_standard_hosts(self):
        spec = {"preset": "gmail-imap", "display_name": "G"}
        merged = AgentBindingSeeder._merge_preset(spec)
        assert merged["imap_host"] == "imap.gmail.com"
        assert merged["imap_port"] == 993
        assert merged["smtp_host"] == "smtp.gmail.com"
        assert merged["smtp_port"] == 587
        assert merged["display_name"] == "G"  # operator override preserved

    def test_explicit_overrides_preset(self):
        """Explicit fields after the preset win — operators can use
        gmail-imap defaults but override one field (e.g., a custom
        polling_interval)."""
        spec = {
            "preset": "gmail-imap",
            "display_name": "G",
            "polling_interval": 30,  # override the 60s default
        }
        merged = AgentBindingSeeder._merge_preset(spec)
        assert merged["polling_interval"] == 30

    def test_unknown_preset_warns_and_continues(self, caplog):
        spec = {"preset": "not-a-real-preset", "display_name": "X"}
        merged = AgentBindingSeeder._merge_preset(spec)
        assert any("unknown" in rec.message.lower() for rec in caplog.records)
        # No preset fields applied; display_name still passes through.
        assert merged["display_name"] == "X"

    def test_no_preset_is_pass_through(self):
        spec = {
            "provider_name": "smtp",
            "imap_host": "imap.example.com",
            "imap_port": 1993,
            "display_name": "Custom",
        }
        merged = AgentBindingSeeder._merge_preset(spec)
        assert merged == spec


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------

class TestIdempotency:

    def test_existing_provider_matched_by_display_name(self, tmp_path):
        """Re-running the seeder with an existing matching provider
        updates the row in place, doesn't create a duplicate."""
        eco = _make_ecosystem()
        agent = _make_agent()
        existing_provider = SimpleNamespace(
            id=200,
            ecosystem_id=eco.id,
            provider_name="smtp",
            display_name="Gmail — Uncertain Eric",
            provider_config={},
            inbound_config={},
            is_active=True,
            is_default=False,
            supports_inbound=True,
            # oauth_status is read by the resolver on the existing-row
            # path to decide whether to transition. Pre-existing fixture
            # was missing this attribute, which made the test fail
            # against any branch that exercises that path.
            oauth_status="not_required",
        )
        db = _FakeDB(ecosystems=[eco], agents=[agent], providers=[existing_provider])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "uncertaineric@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "uncertaineric@gmail.com"
                            password: "p"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail — Uncertain Eric"
        """)
        seeder = _make_seeder(db)
        result = seeder.run(cfg)
        assert result.applied == 1
        bind = result.per_binding[0]
        assert bind.provider_created is False  # matched, not created
        # No new provider added to the DB.
        assert len(db.providers) == 1


# ---------------------------------------------------------------------------
# Dry-run
# ---------------------------------------------------------------------------

class TestDryRun:

    def test_dry_run_skips_mutations(self, tmp_path):
        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])

        cred_calls = []
        prov_calls = []

        def _track_cred(db, ecosystem_id):
            svc = _FakeCredentialService(db, ecosystem_id)
            cred_calls.append(svc)
            return svc

        def _track_prov(db, ecosystem_id):
            svc = _FakeProvisioningService(db, ecosystem_id)
            prov_calls.append(svc)
            return svc

        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "x@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "x@gmail.com"
                            password: "p"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail dry"
        """)
        seeder = AgentBindingSeeder(
            db=db, dry_run=True,
            credential_service_factory=_track_cred,
            provisioning_service_factory=_track_prov,
        )
        result = seeder.run(cfg)

        # Reports what *would* have happened, but no service calls
        # actually went out.
        assert result.applied == 1
        assert cred_calls == []  # credential service never instantiated
        assert prov_calls == []  # provisioning service never instantiated
        # No EmailProvider row landed in the DB either.
        assert db.providers == []


# ---------------------------------------------------------------------------
# Bad input cases
# ---------------------------------------------------------------------------

class TestBadEntries:

    def test_missing_external_address_records_error(self, tmp_path):
        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - credential:
                          shape: username_password
                          values:
                            username: "x@gmail.com"
                            password: "p"
                        provider:
                          display_name: "X"
        """)
        seeder = _make_seeder(db)
        result = seeder.run(cfg)
        assert result.errors == 1
        assert "external_address is required" in result.per_binding[0].detail

    def test_missing_credential_block_records_error(self, tmp_path):
        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "x@gmail.com"
                        provider:
                          display_name: "X"
        """)
        seeder = _make_seeder(db)
        result = seeder.run(cfg)
        assert result.errors == 1
        assert "credential block missing" in result.per_binding[0].detail

    def test_missing_provider_display_name_skipped(self, tmp_path):
        """display_name is the idempotency key for the EmailProvider
        row — without it, the seeder refuses to create a row."""
        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "x@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "x@gmail.com"
                            password: "p"
                        provider:
                          preset: gmail-imap
        """)
        seeder = _make_seeder(db)
        result = seeder.run(cfg)
        assert result.errors == 1
        assert "could not be resolved or created" in result.per_binding[0].detail

    def test_one_bad_entry_doesnt_break_the_rest(self, tmp_path):
        """A bad binding in the middle of a file shouldn't prevent the
        other bindings from being applied."""
        eco = _make_ecosystem()
        agent_a = _make_agent(agent_id=10, slug="agent-a")
        agent_b = _make_agent(agent_id=11, slug="agent-b")
        db = _FakeDB(ecosystems=[eco], agents=[agent_a, agent_b])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  agent-a:
                    email_bindings:
                      - external_address: "a@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "a@gmail.com"
                            password: "p"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail A"
                  agent-b:
                    email_bindings:
                      - external_address: "b@gmail.com"
                        # missing credential block — should error
                        provider:
                          display_name: "Gmail B"
                  agent-a:
                    email_bindings:
                      - external_address: "a2@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "a2@gmail.com"
                            password: "p"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail A2"
        """)
        # Note: YAML doesn't allow duplicate keys in strict mode but
        # PyYAML's default loader takes the LAST occurrence. So the
        # above file collapses agent-a to one entry. Adjust by using
        # one entry per agent and showing one good + one bad sibling
        # in agent-a's email_bindings list.
        cfg.write_text(textwrap.dedent("""
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  agent-a:
                    email_bindings:
                      - external_address: "a@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "a@gmail.com"
                            password: "p"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail A"
                      - external_address: "a2@gmail.com"
                        # missing credential — this one errors
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail A2"
                      - external_address: "a3@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "a3@gmail.com"
                            password: "p"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail A3"
        """), encoding="utf-8")
        seeder = _make_seeder(db)
        result = seeder.run(cfg)
        # Three entries: two applied, one errored.
        assert result.total_entries == 3
        assert result.applied == 2
        assert result.errors == 1
        # Bad entry is in the middle — confirm both flanking entries succeeded.
        statuses = [b.status for b in result.per_binding]
        assert "applied" in statuses
        assert "error" in statuses


# ---------------------------------------------------------------------------
# Result projection invariants
# ---------------------------------------------------------------------------

class TestResultShape:

    def test_success_property_reflects_load_and_per_entry(self):
        clean = SeedResult(config_path="x", schema_version=1, total_entries=3, applied=3)
        assert clean.success is True

        load_failed = SeedResult(config_path="x", schema_version=1, load_error="boom")
        assert load_failed.success is False

        one_errored = SeedResult(config_path="x", schema_version=1, total_entries=3, applied=2, errors=1)
        assert one_errored.success is False


# ---------------------------------------------------------------------------
# Schema-version mismatch tolerance
# ---------------------------------------------------------------------------

def test_version_zero_treated_as_unknown(tmp_path, caplog):
    cfg = _write_yaml(tmp_path, """
        version: not-an-int
        ecosystems: {}
    """)
    seeder = _make_seeder(_FakeDB())
    result = seeder.run(cfg)
    assert result.success
    # Warning was logged about the unknown version
    assert any("version" in rec.message.lower() for rec in caplog.records)


# ---------------------------------------------------------------------------
# Preset registry sanity
# ---------------------------------------------------------------------------

def test_registered_presets_have_required_fields():
    """Every preset must declare the host/port pairs the EmailProvider
    expects. This guards against typos in the preset dict that would
    only surface when an operator tries to use one."""
    required = {"provider_name", "imap_host", "imap_port", "smtp_host", "smtp_port"}
    for name, preset in _PROVIDER_PRESETS.items():
        missing = required - set(preset.keys())
        assert not missing, f"preset {name!r} missing fields: {missing}"


# ---------------------------------------------------------------------------
# oauth_status mapping per credential shape
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("shape,expected", [
    ("oauth_token", "needs_auth"),
    ("username_password", "not_required"),
    ("api_key", "not_required"),
    ("session_cookie", "not_required"),
    ("browser_profile_ref", "not_required"),
    (None, "not_required"),
    ("", "not_required"),
    ("unknown_shape_added_later", "not_required"),
])
def test_oauth_status_mapping(shape, expected):
    """The seeder maps credential shape → oauth_status so the
    existing OAuth notification service correctly distinguishes
    'this provider needs OAuth' (notify) from 'this provider's
    auth is handled outside OAuth' (no-op).

    Only ``oauth_token`` should trigger the OAuth notification flow.
    Every other shape — including unknown future ones — defaults to
    ``not_required`` so non-OAuth providers don't surface spurious
    'Authorization Required' notifications."""
    assert _oauth_status_for_credential_shape(shape) == expected


# ---------------------------------------------------------------------------
# OAuth status set correctly on created provider rows
# ---------------------------------------------------------------------------

class TestOAuthStatusOnProviderCreate:
    """The EmailProvider row created by the seeder must carry the
    right ``oauth_status`` for its credential shape. This is what
    keeps the existing AgentOAuthNotificationService from firing
    'Authorization Required' on a Gmail-app-password provider."""

    def test_username_password_yields_not_required(self, tmp_path):
        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "x@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "x@gmail.com"
                            password: "p"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail X"
        """)
        seeder = _make_seeder(db)
        seeder.run(cfg)
        # Find the EmailProvider row that landed in the DB
        provider = next(p for p in db.providers if p.display_name == "Gmail X")
        assert provider.oauth_status == "not_required"

    def test_oauth_token_yields_needs_auth(self, tmp_path):
        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "x@gmail.com"
                        credential:
                          shape: oauth_token
                          values:
                            access_token: "ya29.abc"
                        provider:
                          provider_name: google_mail
                          display_name: "Gmail OAuth"
        """)
        seeder = _make_seeder(db)
        seeder.run(cfg)
        provider = next(p for p in db.providers if p.display_name == "Gmail OAuth")
        assert provider.oauth_status == "needs_auth"

    def test_authenticated_oauth_provider_not_clobbered_on_re_seed(self, tmp_path):
        """If an OAuth-backed provider has already had its OAuth flow
        completed (oauth_status='authenticated'), re-running the seeder
        must NOT reset it back to 'needs_auth' even when the credential
        shape implies OAuth."""
        eco = _make_ecosystem()
        agent = _make_agent()
        existing = SimpleNamespace(
            id=200,
            ecosystem_id=eco.id,
            provider_name="google_mail",
            display_name="Gmail OAuth",
            provider_config={},
            inbound_config={},
            is_active=True,
            is_default=False,
            supports_inbound=True,
            oauth_status="authenticated",
        )
        db = _FakeDB(ecosystems=[eco], agents=[agent], providers=[existing])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "x@gmail.com"
                        credential:
                          shape: oauth_token
                          values:
                            access_token: "ya29.abc"
                        provider:
                          provider_name: google_mail
                          display_name: "Gmail OAuth"
        """)
        seeder = _make_seeder(db)
        seeder.run(cfg)
        # Existing 'authenticated' state preserved.
        assert existing.oauth_status == "authenticated"


# ---------------------------------------------------------------------------
# OAuth notification sync invoked after binding
# ---------------------------------------------------------------------------

class TestOAuthNotificationSync:
    """The seeder fires AgentOAuthNotificationService.sync_provider_oauth_notifications
    after each successful binding. For OAuth-backed providers that
    creates the 'Authorization Required' notification; for non-OAuth
    providers (oauth_status='not_required') it cleanly no-ops."""

    def test_notification_sync_called_after_binding(self, tmp_path, monkeypatch):
        sync_calls: List[Dict[str, Any]] = []

        class _FakeNotifSvc:
            def __init__(self, db, ecosystem_id):
                self.db = db
                self.ecosystem_id = ecosystem_id

            def sync_provider_oauth_notifications(self, *, provider_type, provider):
                sync_calls.append({
                    "kind": "oauth",
                    "ecosystem_id": self.ecosystem_id,
                    "provider_type": provider_type,
                    "provider_id": getattr(provider, "id", None),
                    "oauth_status": getattr(provider, "oauth_status", None),
                })
                return []

            def sync_provider_verification_notifications(self, *, provider_type, provider):
                sync_calls.append({
                    "kind": "verification",
                    "ecosystem_id": self.ecosystem_id,
                    "provider_type": provider_type,
                    "provider_id": getattr(provider, "id", None),
                    "verification_status": getattr(provider, "verification_status", None),
                })
                return []

        monkeypatch.setattr(
            "modules.services.agent_oauth_notification_service.AgentOAuthNotificationService",
            _FakeNotifSvc,
        )

        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "x@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "x@gmail.com"
                            password: "p"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail Notif Test"
        """)
        seeder = _make_seeder(db)
        result = seeder.run(cfg)
        assert result.applied == 1
        # BOTH oauth and verification syncs called per binding.
        assert len(sync_calls) == 2
        kinds = sorted(c["kind"] for c in sync_calls)
        assert kinds == ["oauth", "verification"]
        for call in sync_calls:
            assert call["provider_type"] == "email"
            assert call["ecosystem_id"] == eco.id
        # Provider was non-OAuth, so oauth_status is "not_required"
        # and verification_status is "unverified".
        oauth_call = next(c for c in sync_calls if c["kind"] == "oauth")
        assert oauth_call["oauth_status"] == "not_required"
        verif_call = next(c for c in sync_calls if c["kind"] == "verification")
        assert verif_call["verification_status"] == "unverified"

    def test_notification_sync_failure_does_not_abort_binding(self, tmp_path, monkeypatch):
        """A broken notification path can't prevent a real binding from
        committing. Notifications are an operator-side convenience; the
        binding itself is the load-bearing artifact."""
        class _BrokenNotifSvc:
            def __init__(self, db, ecosystem_id):
                pass
            def sync_provider_oauth_notifications(self, **_kw):
                raise RuntimeError("notification service is down")
            def sync_provider_verification_notifications(self, **_kw):
                raise RuntimeError("verification notification service is also down")

        monkeypatch.setattr(
            "modules.services.agent_oauth_notification_service.AgentOAuthNotificationService",
            _BrokenNotifSvc,
        )

        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "x@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "x@gmail.com"
                            password: "p"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail Broken Notif"
        """)
        seeder = _make_seeder(db)
        result = seeder.run(cfg)
        # Binding succeeded despite notification failure.
        assert result.applied == 1
        assert result.errors == 0

    def test_dry_run_skips_notification_sync(self, tmp_path, monkeypatch):
        """Dry-run shouldn't touch the notification service either —
        it's a mutation just like writing the EmailProvider row."""
        sync_calls = []

        class _CountingNotifSvc:
            def __init__(self, db, ecosystem_id):
                pass
            def sync_provider_oauth_notifications(self, **_kw):
                sync_calls.append(("oauth", _kw))
            def sync_provider_verification_notifications(self, **_kw):
                sync_calls.append(("verification", _kw))

        monkeypatch.setattr(
            "modules.services.agent_oauth_notification_service.AgentOAuthNotificationService",
            _CountingNotifSvc,
        )

        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "x@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "x@gmail.com"
                            password: "p"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail Dry Notif"
        """)
        seeder = AgentBindingSeeder(
            db=db, dry_run=True,
            credential_service_factory=_FakeCredentialService,
            provisioning_service_factory=_FakeProvisioningService,
        )
        seeder.run(cfg)
        assert sync_calls == []


# ---------------------------------------------------------------------------
# Verification status on freshly-created providers
# ---------------------------------------------------------------------------

class TestVerificationStatusOnProviderCreate:
    """Freshly-seeded EmailProvider rows must land with
    verification_status='unverified' so the verification-notification
    surface immediately flags them as needing an operator to run the
    connection test. Existing rows preserve their state (an operator
    who already ran verification doesn't get bounced back to
    'unverified' on the next re-seed)."""

    def test_unverified_on_fresh_create(self, tmp_path):
        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "x@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "x@gmail.com"
                            password: "p"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail VerifTest"
        """)
        seeder = _make_seeder(db)
        seeder.run(cfg)
        provider = next(p for p in db.providers if p.display_name == "Gmail VerifTest")
        assert provider.verification_status == "unverified"

    def test_verified_state_preserved_on_re_seed(self, tmp_path):
        """If an operator ran verification and got 'verified', a
        subsequent reset+seed cycle must not clobber that back to
        'unverified'. The seeder updates other fields but leaves
        verification_status alone when the credential value is
        unchanged. (Rotation case is in TestRotationResetsVerification.)"""
        eco = _make_ecosystem()
        agent = _make_agent()
        existing = SimpleNamespace(
            id=200, ecosystem_id=eco.id,
            provider_name="smtp", display_name="Gmail VerifTest",
            provider_config={}, inbound_config={},
            is_active=True, is_default=False, supports_inbound=True,
            oauth_status="not_required",
            verification_status="verified",
            verification_error=None,
        )
        db = _FakeDB(ecosystems=[eco], agents=[agent], providers=[existing])

        # Pre-populate the credential service with the SAME values
        # we're about to seed. In production this state is what an
        # idempotent re-run looks like — the previous seed stored the
        # credential, verification ran and passed, now we re-run.
        cred_service = _FakeCredentialService(db, eco.id)
        cred_service.existing[("agent_external", "uncertain-eric")] = {
            "username": "x@gmail.com",
            "password": "p",
            "__shape__": "username_password",
            "__stored_at__": "2026-05-23T00:00:00+00:00",
        }

        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "x@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "x@gmail.com"
                            password: "p"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail VerifTest"
        """)
        seeder = AgentBindingSeeder(
            db=db, dry_run=False,
            credential_service_factory=lambda d, e: cred_service,
            provisioning_service_factory=_FakeProvisioningService,
        )
        seeder.run(cfg)
        assert existing.verification_status == "verified"


# ---------------------------------------------------------------------------
# Secrets_ref write behavior — credential never lands in JSONB plaintext
# ---------------------------------------------------------------------------
#
# These tests prove the at-rest contract: after the seeder runs, the
# EmailProvider row's ``provider_config`` and ``inbound_config`` JSONB
# columns hold a ``secrets_ref`` pointer instead of the raw password.
# The actual credential lives in ``UnifiedCredentialService`` (encrypted)
# and is hydrated to plaintext at runtime by ``hydrate_secrets_ref``.

class TestSecretsRefAtRest:

    def test_fresh_provider_has_secrets_ref_not_plaintext_password(self, tmp_path):
        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "uncertaineric@gmail.com"
                        credential:
                          shape: username_password
                          namespace: gmail
                          identifier: uncertain-eric
                          values:
                            username: "uncertaineric@gmail.com"
                            password: "app-password-secret"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail — Uncertain Eric"
                          supports_inbound: true
        """)
        seeder = _make_seeder(db)
        result = seeder.run(cfg)
        assert result.success

        provider = next(p for p in db.providers if p.display_name == "Gmail — Uncertain Eric")

        # Credential is NOT in either JSONB column.
        assert "imap_password" not in provider.inbound_config
        assert "smtp_password" not in provider.provider_config
        # The literal password string never appears anywhere in the row.
        # Stringify both blobs to catch any nested-dict surprises.
        assert "app-password-secret" not in str(provider.inbound_config)
        assert "app-password-secret" not in str(provider.provider_config)

        # secrets_ref pointer IS in both columns, with the right namespace
        # + identifier + shape.
        for jsonb in (provider.inbound_config, provider.provider_config):
            assert "secrets_ref" in jsonb
            ref = jsonb["secrets_ref"]
            assert ref["namespace"] == "gmail"
            assert ref["identifier"] == "uncertain-eric"
            assert ref["shape"] == "username_password"

    def test_username_still_stored_plaintext_in_jsonb(self, tmp_path):
        """Usernames are non-sensitive (they're already in
        AgentEmailBinding.email_address). They stay in JSONB so legacy
        provider classes don't break."""
        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "user@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "user@gmail.com"
                            password: "secret"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail"
        """)
        seeder = _make_seeder(db)
        seeder.run(cfg)
        provider = db.providers[0]
        assert provider.inbound_config["imap_username"] == "user@gmail.com"
        assert provider.provider_config["smtp_username"] == "user@gmail.com"

    def test_reseed_strips_existing_plaintext_password(self, tmp_path):
        """A pre-existing row with plaintext password in JSONB (the
        pre-this-PR state) is migrated by re-running the seeder. The
        seeder overwrites both JSONB columns wholesale; any plaintext
        from a prior seed is dropped."""
        eco = _make_ecosystem()
        agent = _make_agent()
        existing = SimpleNamespace(
            id=200,
            ecosystem_id=eco.id,
            provider_name="smtp",
            display_name="Gmail — Legacy",
            # Pre-PR state: plaintext password sitting in JSONB.
            provider_config={
                "smtp_host": "smtp.gmail.com",
                "smtp_password": "old-leaked-plaintext",
                "smtp_username": "user@gmail.com",
            },
            inbound_config={
                "method": "imap",
                "imap_host": "imap.gmail.com",
                "imap_password": "old-leaked-plaintext",
                "imap_username": "user@gmail.com",
            },
            is_active=True,
            is_default=False,
            supports_inbound=True,
            oauth_status="not_required",
            verification_status="verified",
            verification_error=None,
        )
        db = _FakeDB(ecosystems=[eco], agents=[agent], providers=[existing])
        cfg = _write_yaml(tmp_path, """
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "user@gmail.com"
                        credential:
                          shape: username_password
                          values:
                            username: "user@gmail.com"
                            password: "rotated-fresh"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail — Legacy"
        """)
        seeder = _make_seeder(db)
        seeder.run(cfg)

        # Plaintext from the old state is gone.
        assert "imap_password" not in existing.inbound_config
        assert "smtp_password" not in existing.provider_config
        assert "old-leaked-plaintext" not in str(existing.inbound_config)
        assert "old-leaked-plaintext" not in str(existing.provider_config)
        assert "rotated-fresh" not in str(existing.inbound_config)
        assert "rotated-fresh" not in str(existing.provider_config)

        # secrets_ref now in place.
        assert "secrets_ref" in existing.inbound_config
        assert "secrets_ref" in existing.provider_config

    def test_build_provider_configs_with_secrets_ref_omits_password_fields(self):
        """Direct unit test of the static helper — easier to lock down
        the contract than going through the full seeder."""
        provider_cfg, inbound_cfg = AgentBindingSeeder._build_provider_configs(
            merged_spec={
                "imap_host": "imap.gmail.com",
                "imap_port": 993,
                "smtp_host": "smtp.gmail.com",
                "smtp_port": 587,
                "use_ssl": True,
                "use_tls": True,
                "polling_interval": 60,
            },
            credential_values={
                "username": "user@gmail.com",
                "password": "should-not-appear-anywhere",
            },
            secrets_ref={
                "namespace": "agent_external",
                "identifier": "uncertain-eric",
                "shape": "username_password",
            },
        )
        assert "smtp_password" not in provider_cfg
        assert "imap_password" not in inbound_cfg
        assert "should-not-appear-anywhere" not in str(provider_cfg)
        assert "should-not-appear-anywhere" not in str(inbound_cfg)
        assert provider_cfg["secrets_ref"]["identifier"] == "uncertain-eric"
        assert inbound_cfg["secrets_ref"]["identifier"] == "uncertain-eric"
        # Non-sensitive fields preserved.
        assert provider_cfg["smtp_username"] == "user@gmail.com"
        assert inbound_cfg["imap_username"] == "user@gmail.com"
        assert inbound_cfg["imap_host"] == "imap.gmail.com"

    def test_build_provider_configs_without_secrets_ref_uses_legacy_path(self):
        """Backward-compat: callers that don't pass a secrets_ref still
        get the legacy plaintext shape. Production never hits this path
        (the seeder always passes one), but tests / direct callers can."""
        provider_cfg, inbound_cfg = AgentBindingSeeder._build_provider_configs(
            merged_spec={
                "imap_host": "imap.gmail.com",
                "smtp_host": "smtp.gmail.com",
            },
            credential_values={"username": "u", "password": "p"},
            secrets_ref=None,
        )
        assert provider_cfg["smtp_password"] == "p"
        assert inbound_cfg["imap_password"] == "p"
        assert "secrets_ref" not in provider_cfg
        assert "secrets_ref" not in inbound_cfg


# ---------------------------------------------------------------------------
# Credential rotation — verification_status flips on password change
# ---------------------------------------------------------------------------
#
# Contract this section locks in:
#
#   - When the seeder finds a different credential value at the
#     credential-service key, the EmailProvider's verification_status
#     flips from "verified" back to "unverified" so the connection-
#     test action re-fires. The new password may not work; never let
#     a stale verified-state imply it does.
#   - When the credential value matches what's stored (idempotent
#     re-seed of unchanged YAML), the verified-state is preserved.
#   - When no credential exists yet (fresh-store on first seed),
#     it's treated as a rotation — same handling as a password change.

class TestCredentialValuesMatch:

    def test_identical_dicts_match(self):
        a = {"username": "u", "password": "p"}
        b = {"username": "u", "password": "p"}
        assert _credential_values_match(a, b) is True

    def test_reserved_fields_ignored(self):
        """``__shape__`` and ``__stored_at__`` are tacked on by the
        credential service after store; we ignore them for rotation
        detection because they change on every store without the
        operator having actually rotated."""
        a = {"username": "u", "password": "p", "__shape__": "username_password", "__stored_at__": "t1"}
        b = {"username": "u", "password": "p"}
        assert _credential_values_match(a, b) is True

    def test_different_password_does_not_match(self):
        a = {"username": "u", "password": "old"}
        b = {"username": "u", "password": "new"}
        assert _credential_values_match(a, b) is False

    def test_different_username_does_not_match(self):
        a = {"username": "old-user", "password": "p"}
        b = {"username": "new-user", "password": "p"}
        assert _credential_values_match(a, b) is False

    def test_extra_field_does_not_match(self):
        """If the new credential carries a field the old didn't, that's
        a change."""
        a = {"username": "u", "password": "p"}
        b = {"username": "u", "password": "p", "totp_secret": "x"}
        assert _credential_values_match(a, b) is False

    def test_none_existing_is_mismatch(self):
        """No prior credential → treat as a fresh-store rotation."""
        assert _credential_values_match(None, {"username": "u"}) is False

    def test_empty_new_against_empty_existing_matches(self):
        assert _credential_values_match({}, {}) is True


class TestRotationResetsVerification:

    def _bindings_yaml(self, password: str) -> str:
        return f"""
            version: 1
            ecosystems:
              sonder-uncertainly:
                agents:
                  uncertain-eric:
                    email_bindings:
                      - external_address: "user@gmail.com"
                        credential:
                          shape: username_password
                          namespace: gmail
                          identifier: uncertain-eric
                          values:
                            username: "user@gmail.com"
                            password: "{password}"
                        provider:
                          preset: gmail-imap
                          display_name: "Gmail RotationTest"
            """

    def test_rotation_flips_verified_to_unverified(self, tmp_path):
        """Operator rotates the password — verification_status should
        reset so the connection test re-runs against the new creds."""
        eco = _make_ecosystem()
        agent = _make_agent()
        existing = SimpleNamespace(
            id=200, ecosystem_id=eco.id,
            provider_name="smtp",
            display_name="Gmail RotationTest",
            provider_config={}, inbound_config={},
            is_active=True, is_default=False, supports_inbound=True,
            oauth_status="not_required",
            # Was verified against the OLD password.
            verification_status="verified",
            verification_error=None,
            verification_last_checked_at="2026-05-23T00:00:00+00:00",
        )
        db = _FakeDB(ecosystems=[eco], agents=[agent], providers=[existing])

        # Build a credential service factory that returns the SAME
        # instance across calls, so the "previously stored" credential
        # persists for the rotation comparison.
        cred_service = _FakeCredentialService(db, eco.id)
        # Seed the prior state: an older password was stored last time.
        cred_service.existing[("gmail", "uncertain-eric")] = {
            "username": "user@gmail.com",
            "password": "old-password",
            "__shape__": "username_password",
            "__stored_at__": "2026-05-23T00:00:00+00:00",
        }

        cfg = _write_yaml(tmp_path, self._bindings_yaml("new-rotated-password"))
        seeder = AgentBindingSeeder(
            db=db, dry_run=False,
            credential_service_factory=lambda db, eco_id: cred_service,
            provisioning_service_factory=_FakeProvisioningService,
        )
        result = seeder.run(cfg)

        assert result.success
        # Verification state was reset because the credential changed.
        assert existing.verification_status == "unverified"
        assert existing.verification_error is None
        assert existing.verification_last_checked_at is None

    def test_idempotent_reseed_preserves_verified(self, tmp_path):
        """Same YAML re-run → credential matches what's already stored
        → verified-state preserved. (Operator can re-run the seeder
        without losing verification across every binding.)"""
        eco = _make_ecosystem()
        agent = _make_agent()
        existing = SimpleNamespace(
            id=200, ecosystem_id=eco.id,
            provider_name="smtp",
            display_name="Gmail RotationTest",
            provider_config={}, inbound_config={},
            is_active=True, is_default=False, supports_inbound=True,
            oauth_status="not_required",
            verification_status="verified",
            verification_error=None,
            verification_last_checked_at="2026-05-23T00:00:00+00:00",
        )
        db = _FakeDB(ecosystems=[eco], agents=[agent], providers=[existing])

        cred_service = _FakeCredentialService(db, eco.id)
        # Prior state matches what we're about to seed (idempotent re-run).
        cred_service.existing[("gmail", "uncertain-eric")] = {
            "username": "user@gmail.com",
            "password": "unchanged-password",
            "__shape__": "username_password",
            "__stored_at__": "2026-05-23T00:00:00+00:00",
        }

        cfg = _write_yaml(tmp_path, self._bindings_yaml("unchanged-password"))
        seeder = AgentBindingSeeder(
            db=db, dry_run=False,
            credential_service_factory=lambda db, eco_id: cred_service,
            provisioning_service_factory=_FakeProvisioningService,
        )
        result = seeder.run(cfg)

        assert result.success
        # Verified-state preserved across the no-op re-seed.
        assert existing.verification_status == "verified"
        assert existing.verification_last_checked_at == "2026-05-23T00:00:00+00:00"

    def test_seeder_commits_on_successful_apply(self, tmp_path):
        """Regression guard: the seeder must commit its own changes
        per-binding. Previously the seeder modified rows in-session
        but relied on downstream services to commit, which only
        worked on first-create runs — idempotent re-runs (no new
        provider/binding to create) silently rolled back JSONB
        migrations like the secrets_ref shape change.

        Surfaced live on 2026-05-24 against the rebuilt stack: re-
        running the seeder reported ``applied=1`` but the
        EmailProvider row still contained plaintext ``imap_password``
        because no downstream service triggered a commit.
        """
        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])

        cfg = _write_yaml(tmp_path, self._bindings_yaml("any-password-value"))
        seeder = AgentBindingSeeder(
            db=db, dry_run=False,
            credential_service_factory=_FakeCredentialService,
            provisioning_service_factory=_FakeProvisioningService,
        )
        seeder.run(cfg)

        # The seeder must call commit at least once on a successful
        # apply. Downstream services may also call commit; we don't
        # care about exact count, only that the seeder itself drives
        # the commit.
        assert db.commit_count >= 1, (
            f"Seeder didn't commit (commits={db.commit_count}). The "
            f"per-binding commit is what guarantees JSONB shape changes "
            f"like the secrets_ref migration land for idempotent re-runs."
        )

    def test_seeder_does_not_commit_on_dry_run(self, tmp_path):
        """Dry-run mode never mutates — must not commit either."""
        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])

        cfg = _write_yaml(tmp_path, self._bindings_yaml("any"))
        seeder = AgentBindingSeeder(
            db=db, dry_run=True,
            credential_service_factory=_FakeCredentialService,
            provisioning_service_factory=_FakeProvisioningService,
        )
        seeder.run(cfg)

        assert db.commit_count == 0
        assert db.rollback_count == 0

    def test_fresh_store_treated_as_rotation(self, tmp_path):
        """First-ever store of this credential key — no prior credential
        exists. Treated as a rotation (status stays "unverified" on
        fresh provider create; doesn't accidentally upgrade to "verified"
        because there's no rotation-comparison to short-circuit)."""
        eco = _make_ecosystem()
        agent = _make_agent()
        db = _FakeDB(ecosystems=[eco], agents=[agent])

        cred_service = _FakeCredentialService(db, eco.id)
        # No prior credential — get_credential returns None.
        assert cred_service.existing == {}

        cfg = _write_yaml(tmp_path, self._bindings_yaml("first-ever-password"))
        seeder = AgentBindingSeeder(
            db=db, dry_run=False,
            credential_service_factory=lambda db, eco_id: cred_service,
            provisioning_service_factory=_FakeProvisioningService,
        )
        result = seeder.run(cfg)

        assert result.success
        # Fresh provider always starts at unverified anyway, but this
        # confirms the rotation-detection codepath doesn't accidentally
        # override that.
        new_provider = next(p for p in db.providers if p.display_name == "Gmail RotationTest")
        assert new_provider.verification_status == "unverified"

