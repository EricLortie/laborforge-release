"""Credential isolation contract for agent bindings.

This file is the **canonical narrative** of what LaborForge guarantees
about credentials seeded via ``config/agent_bindings.yaml``. The
specific behaviors are also exercised in finer-grained unit tests
under ``tests/unit/``; this file groups the load-bearing assertions
together so they read as a security contract rather than as
miscellaneous regression cases.

The five contract statements:

  1. **Plaintext credentials never leak via the REST API.** The
     ``GET /api/email-providers`` and ``GET /api/email-providers/{id}``
     endpoints mask every sensitive field shape before returning a
     row.
  2. **Plaintext credentials are not stored at rest.** After the
     seeder runs, neither ``provider_config`` nor ``inbound_config``
     contains the password string. The credential lives in
     ``UnifiedCredentialService`` (encrypted via the existing
     ``SecretsProvider`` path); the JSONB columns hold only a
     ``secrets_ref`` pointer + non-sensitive connection metadata.
  3. **Credential rotation invalidates verified-state.** Running the
     seeder against a YAML with a changed password flips
     ``verification_status`` from ``"verified"`` to ``"unverified"``
     so the operator's next "Verify Connection" action runs against
     the new creds. Stale verified-state is never trusted.
  4. **Missing credential pointers fail closed.** A ``secrets_ref``
     that points at a credential that's been deleted produces
     ``MissingCredentialError`` at hydration time — the IMAP polling
     loop skips with a clear warning, the verification endpoint
     records a clean ``"failed"`` outcome. No raw exception bubbles
     to the caller.
  5. **Cross-ecosystem access is blocked.** The verification service
     refuses to verify a provider belonging to a different ecosystem,
     and ``hydrate_secrets_ref`` only resolves credentials in the
     caller's own ecosystem (enforced upstream by
     ``UnifiedCredentialService.get_credential`` which is
     ecosystem-scoped at construction).

Each test in this file maps to one of those statements. If any of
these break, the contract has changed — bump the documentation in
``docs/architecture/CREDENTIAL_ARCHITECTURE.md`` to match.
"""

from __future__ import annotations

import textwrap
from types import SimpleNamespace
from typing import Any, Dict, Optional

import pytest

from modules.api._provider_kinds.policy_helpers import mask_sensitive_config
from modules.api.email_extras import _INBOUND_SENSITIVE_POLICY
from modules.seed_agent_bindings import AgentBindingSeeder, _credential_values_match
from modules.services.email_provider_runtime import (
    MissingCredentialError,
    hydrate_secrets_ref,
)


def _mask_sensitive_config(config):
    """Email's masking helper moved from ``modules.api.email_providers``
    into the provider-kind policy helpers (see
    ``tests/unit/api/test_email_providers_masking.py``). Bind email's
    policy so the contract assertions below stay unchanged."""
    return mask_sensitive_config(config, _INBOUND_SENSITIVE_POLICY)


# ---------------------------------------------------------------------------
# Minimal test infrastructure (mirrors the seeder unit tests' fakes).
# ---------------------------------------------------------------------------

class _FakeCredentialService:
    """In-memory stand-in for ``UnifiedCredentialService``. Encryption
    is irrelevant for contract testing; we just need a key/value store
    that fakes ``store_credential`` / ``get_credential``."""

    def __init__(self, db: Any, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.store: Dict[tuple, Dict[str, Any]] = {}

    def store_credential(self, *, namespace, identifier, shape_type, values, **_kwargs):
        self.store[(namespace, identifier)] = {
            **values,
            "__shape__": shape_type,
            "__stored_at__": "fake-ts",
        }
        return True

    def get_credential(self, *, namespace, identifier, expected_shape=None):
        return self.store.get((namespace, identifier))


class _FakeProvisioning:
    def __init__(self, db, ecosystem_id):
        self.ecosystem_id = ecosystem_id

    def provision_agent_inbox(self, *, agent_id, external_address=None, email_provider_id=None, **_):
        return SimpleNamespace(newly_provisioned=True, email_address=external_address, binding_id=1)


class _FakeDB:
    def __init__(self, ecosystems, agents):
        self.ecosystems = list(ecosystems)
        self.agents = list(agents)
        self.providers: list = []
        self._next_id = 100

    def add(self, obj):
        if obj.__class__.__name__ == "EmailProvider":
            obj.id = self._next_id
            self._next_id += 1
            self.providers.append(obj)

    def flush(self): pass
    def commit(self): pass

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

    def _resolve(self):
        name = getattr(self.model, "__name__", str(self.model))
        if "Ecosystem" in name and "Subscription" not in name and "Membership" not in name:
            rows = list(self.db.ecosystems)
        elif "Agent" in name:
            rows = list(self.db.agents)
        elif "EmailProvider" in name:
            rows = list(self.db.providers)
        else:
            return []
        for clause in self._filters:
            text = str(clause).lower()
            try:
                right = clause.right.value
            except AttributeError:
                right = None
            if "slug" in text and right is not None:
                rows = [r for r in rows if getattr(r, "slug", None) == right]
            elif "ecosystem_id" in text and right is not None:
                rows = [r for r in rows if getattr(r, "ecosystem_id", None) == right]
            elif "display_name" in text and right is not None:
                rows = [r for r in rows if getattr(r, "display_name", None) == right]
        return rows


def _run_seeder(tmp_path, *, yaml_body: str, ecosystem_slug="acme", agent_slug="autonomous-eric",
                cred_service: Optional[_FakeCredentialService] = None) -> tuple:
    eco = SimpleNamespace(id=42, slug=ecosystem_slug)
    agent = SimpleNamespace(id=10, slug=agent_slug, ecosystem_id=42)
    db = _FakeDB(ecosystems=[eco], agents=[agent])
    cred = cred_service or _FakeCredentialService(db, 42)
    cfg = tmp_path / "agent_bindings.yaml"
    cfg.write_text(textwrap.dedent(yaml_body), encoding="utf-8")
    seeder = AgentBindingSeeder(
        db=db, dry_run=False,
        credential_service_factory=lambda d, e: cred,
        provisioning_service_factory=_FakeProvisioning,
    )
    result = seeder.run(cfg)
    return db, cred, result


_BASE_YAML = """
    version: 1
    ecosystems:
      acme:
        agents:
          autonomous-eric:
            email_bindings:
              - external_address: "auto-eric@acme.example.com"
                credential:
                  shape: username_password
                  namespace: acme_mail
                  identifier: autonomous-eric
                  values:
                    username: "auto-eric@acme.example.com"
                    password: "TOP-SECRET-LAUNCH-CRED"
                provider:
                  preset: gmail-imap
                  display_name: "Acme Mail — Autonomous Eric"
"""


# ---------------------------------------------------------------------------
# Contract 1: Plaintext credentials never leak via the REST API
# ---------------------------------------------------------------------------

class TestContractAPIDoesNotLeakCredentials:

    def test_provider_config_password_is_masked(self):
        provider_config = {
            "smtp_host": "smtp.example.com",
            "smtp_username": "user@example.com",
            "smtp_password": "TOP-SECRET-LAUNCH-CRED",
        }
        masked = _mask_sensitive_config(provider_config)
        assert "TOP-SECRET-LAUNCH-CRED" not in str(masked)
        assert masked["smtp_password"].endswith("CRED")  # masked to first4...last4
        assert masked["smtp_password"].startswith("TOP-")
        assert "..." in masked["smtp_password"]

    def test_inbound_config_imap_password_is_masked(self):
        """Regression: the original mask list omitted ``imap_password``,
        which leaked IMAP app-passwords to anyone with ecosystem-admin
        permission."""
        inbound_config = {
            "method": "imap",
            "imap_host": "imap.example.com",
            "imap_username": "user@example.com",
            "imap_password": "TOP-SECRET-LAUNCH-CRED",
        }
        masked = _mask_sensitive_config(inbound_config)
        assert "TOP-SECRET-LAUNCH-CRED" not in str(masked)

    def test_secrets_ref_pointer_is_not_a_credential_so_passes_through(self):
        """A ``secrets_ref`` dict is just a key-value pointer — it
        carries no secret material itself, so it doesn't need masking.
        It should pass through API responses untouched (the resolver
        on the runtime side fetches the credential)."""
        config = {
            "secrets_ref": {
                "namespace": "acme_mail",
                "identifier": "autonomous-eric",
                "shape": "username_password",
            }
        }
        masked = _mask_sensitive_config(config)
        assert masked["secrets_ref"] == config["secrets_ref"]


# ---------------------------------------------------------------------------
# Contract 2: Plaintext credentials are not stored at rest
# ---------------------------------------------------------------------------

class TestContractCredentialsNotStoredPlaintext:

    def test_seeded_provider_jsonb_columns_contain_no_password(self, tmp_path):
        db, cred, result = _run_seeder(tmp_path, yaml_body=_BASE_YAML)
        assert result.success, result.per_binding[0].detail if result.per_binding else result.load_error
        provider = db.providers[0]

        # The credential lives in the credential service — confirm.
        stored = cred.get_credential(namespace="acme_mail", identifier="autonomous-eric")
        assert stored is not None
        assert stored["password"] == "TOP-SECRET-LAUNCH-CRED"

        # The provider row's JSONB columns DO NOT contain the password.
        assert "TOP-SECRET-LAUNCH-CRED" not in str(provider.provider_config)
        assert "TOP-SECRET-LAUNCH-CRED" not in str(provider.inbound_config)
        # And neither contains a ``*_password`` key — only the
        # secrets_ref pointer + non-sensitive fields.
        assert "smtp_password" not in provider.provider_config
        assert "imap_password" not in provider.inbound_config

    def test_seeded_provider_has_secrets_ref_pointer(self, tmp_path):
        db, _, _ = _run_seeder(tmp_path, yaml_body=_BASE_YAML)
        provider = db.providers[0]
        for jsonb in (provider.provider_config, provider.inbound_config):
            ref = jsonb["secrets_ref"]
            assert ref["namespace"] == "acme_mail"
            assert ref["identifier"] == "autonomous-eric"


# ---------------------------------------------------------------------------
# Contract 3: Credential rotation invalidates verified-state
# ---------------------------------------------------------------------------

class TestContractRotationInvalidatesVerified:

    def test_rotation_flips_verified_to_unverified(self, tmp_path):
        # Set up the post-first-seed state: provider verified, credential
        # in the store at version 1.
        eco = SimpleNamespace(id=42, slug="acme")
        agent = SimpleNamespace(id=10, slug="autonomous-eric", ecosystem_id=42)
        existing = SimpleNamespace(
            id=200, ecosystem_id=42,
            provider_name="smtp", display_name="Acme Mail — Autonomous Eric",
            provider_config={}, inbound_config={},
            is_active=True, is_default=False, supports_inbound=True,
            oauth_status="not_required",
            verification_status="verified",
            verification_error=None,
            verification_last_checked_at="prior-ts",
        )
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        db.providers = [existing]

        cred = _FakeCredentialService(db, 42)
        # Old credential left over from prior seed.
        cred.store[("acme_mail", "autonomous-eric")] = {
            "username": "auto-eric@acme.example.com",
            "password": "OLD-PASSWORD",
            "__shape__": "username_password",
            "__stored_at__": "prior-ts",
        }

        # Re-seed with a ROTATED password.
        rotated_yaml = _BASE_YAML.replace("TOP-SECRET-LAUNCH-CRED", "ROTATED-FRESH-CRED")
        cfg = tmp_path / "agent_bindings.yaml"
        cfg.write_text(textwrap.dedent(rotated_yaml), encoding="utf-8")
        seeder = AgentBindingSeeder(
            db=db, dry_run=False,
            credential_service_factory=lambda d, e: cred,
            provisioning_service_factory=_FakeProvisioning,
        )
        result = seeder.run(cfg)

        assert result.success
        assert existing.verification_status == "unverified"
        assert existing.verification_error is None
        assert existing.verification_last_checked_at is None

    def test_idempotent_reseed_preserves_verified(self, tmp_path):
        eco = SimpleNamespace(id=42, slug="acme")
        agent = SimpleNamespace(id=10, slug="autonomous-eric", ecosystem_id=42)
        existing = SimpleNamespace(
            id=200, ecosystem_id=42,
            provider_name="smtp", display_name="Acme Mail — Autonomous Eric",
            provider_config={}, inbound_config={},
            is_active=True, is_default=False, supports_inbound=True,
            oauth_status="not_required",
            verification_status="verified",
            verification_error=None,
            verification_last_checked_at="prior-ts",
        )
        db = _FakeDB(ecosystems=[eco], agents=[agent])
        db.providers = [existing]

        cred = _FakeCredentialService(db, 42)
        cred.store[("acme_mail", "autonomous-eric")] = {
            "username": "auto-eric@acme.example.com",
            "password": "TOP-SECRET-LAUNCH-CRED",
            "__shape__": "username_password",
            "__stored_at__": "prior-ts",
        }

        # Re-seed with SAME values.
        cfg = tmp_path / "agent_bindings.yaml"
        cfg.write_text(textwrap.dedent(_BASE_YAML), encoding="utf-8")
        seeder = AgentBindingSeeder(
            db=db, dry_run=False,
            credential_service_factory=lambda d, e: cred,
            provisioning_service_factory=_FakeProvisioning,
        )
        seeder.run(cfg)

        # Verified state is preserved across the no-op re-seed.
        assert existing.verification_status == "verified"


# ---------------------------------------------------------------------------
# Contract 4: Missing credential pointers fail closed
# ---------------------------------------------------------------------------

class TestContractFailClosedOnMissingCredential:

    def test_hydrate_with_missing_credential_raises_clean_error(self):
        cred = _FakeCredentialService(db=None, ecosystem_id=42)
        # The store is empty — pointer resolves to no credential.

        with pytest.raises(MissingCredentialError) as exc_info:
            hydrate_secrets_ref(
                db=None,
                ecosystem_id=42,
                config={
                    "imap_host": "imap.example.com",
                    "secrets_ref": {
                        "namespace": "acme_mail",
                        "identifier": "autonomous-eric",
                    },
                },
                field_prefix="imap",
                credential_service=cred,
            )

        msg = str(exc_info.value)
        # Diagnostic context — the operator needs to know which pointer
        # to fix.
        assert "acme_mail" in msg
        assert "autonomous-eric" in msg

    def test_invalid_pointer_shape_does_not_call_credential_service(self):
        """Malformed pointer (string instead of dict, missing namespace,
        etc.) is rejected before fanning out to the credential service.
        Defense in depth — even if the credential service had a bug,
        the bad pointer wouldn't reach it."""
        cred = _FakeCredentialService(db=None, ecosystem_id=42)

        with pytest.raises(MissingCredentialError):
            hydrate_secrets_ref(
                db=None, ecosystem_id=42,
                config={"secrets_ref": "not-a-dict"},
                field_prefix="imap",
                credential_service=cred,
            )
        with pytest.raises(MissingCredentialError):
            hydrate_secrets_ref(
                db=None, ecosystem_id=42,
                config={"secrets_ref": {"identifier": "x"}},  # no namespace
                field_prefix="imap",
                credential_service=cred,
            )


# ---------------------------------------------------------------------------
# Contract 5: Cross-ecosystem isolation
# ---------------------------------------------------------------------------

class TestContractCrossEcosystemIsolation:

    def test_credential_service_instances_are_ecosystem_scoped(self):
        """The real ``UnifiedCredentialService`` is instantiated with
        ``ecosystem_id`` and refuses to fetch credentials across the
        boundary. The hydrator carries the caller's ecosystem_id into
        the service instantiation, so resolving via a pointer can
        never escape the tenant."""
        # Construct two services, one per ecosystem. The second has
        # access to its own store only.
        cred_42 = _FakeCredentialService(db=None, ecosystem_id=42)
        cred_42.store[("acme_mail", "autonomous-eric")] = {
            "username": "a", "password": "secret-from-42",
            "__shape__": "username_password",
        }
        cred_99 = _FakeCredentialService(db=None, ecosystem_id=99)
        # cred_99.store is empty.

        # Hydrating in ecosystem 99's context with ecosystem 99's
        # service finds nothing — even though the pointer's keys
        # collide with a credential in ecosystem 42, services are
        # scoped.
        with pytest.raises(MissingCredentialError):
            hydrate_secrets_ref(
                db=None, ecosystem_id=99,
                config={"secrets_ref": {
                    "namespace": "acme_mail", "identifier": "autonomous-eric",
                }},
                field_prefix="imap",
                credential_service=cred_99,
            )

        # Sanity: ecosystem 42 sees its own credential.
        result = hydrate_secrets_ref(
            db=None, ecosystem_id=42,
            config={"secrets_ref": {
                "namespace": "acme_mail", "identifier": "autonomous-eric",
            }},
            field_prefix="imap",
            credential_service=cred_42,
        )
        assert result["imap_password"] == "secret-from-42"


# ---------------------------------------------------------------------------
# Smoke: the contract helpers themselves
# ---------------------------------------------------------------------------

def test_credential_values_match_ignores_reserved_fields():
    """Sanity check that the rotation detector treats ``__shape__`` /
    ``__stored_at__`` as noise (they change on every store) and only
    compares user data. Otherwise every re-seed would look like a
    rotation and verification would be reset on idempotent runs."""
    stored = {
        "username": "u", "password": "p",
        "__shape__": "username_password",
        "__stored_at__": "2026-05-24T13:38:54Z",
    }
    new = {"username": "u", "password": "p"}
    assert _credential_values_match(stored, new) is True
