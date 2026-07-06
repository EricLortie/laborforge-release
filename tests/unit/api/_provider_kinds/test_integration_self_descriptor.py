"""Unit tests for the ``integration_self`` block on the provider-kind
registry — PR #2 of the Phase 1 sequence in
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``.

The existing ``ProviderKindConfig`` dataclass at
``modules/api/_provider_kinds/kind_config.py`` already drives the
FastAPI CRUD-router surface for the four current kinds (communication,
email, calendar, project). Phase 1 adds an optional ``integration_self``
block to each kind's YAML so the new ``integration_self`` MCP server
knows:

  - whether agents may install this kind on their own behalf
    (``agent_install_safe`` — defaults to False for safety),
  - what credential shapes the install ceremony accepts,
  - whether OAuth runs and via which ``INTEGRATION_OAUTH_CONFIGS`` entry,
  - which sibling rows are co-written in the same transaction
    (``ConnectedAccount`` for Google / Microsoft OAuth kinds),
  - and the ordered state-machine ceremony.

These tests pin the dataclass shape + the YAML parser. Updating the
four existing manifests with real ``integration_self`` blocks is PR #3.
"""

from __future__ import annotations

from pathlib import Path
from textwrap import dedent

import pytest

from modules.api._provider_kinds.kind_config import (
    CoWriteDescriptor,
    CredentialShape,
    CredentialShapeKind,
    IntegrationSelfDescriptor,
    ProviderKindConfig,
)
from modules.api._provider_kinds.registry import (
    _build_from_yaml,
    _build_integration_self,
)


# ---------------------------------------------------------------------------
# Dataclass shape
# ---------------------------------------------------------------------------


class TestIntegrationSelfDescriptorDefaults:
    """The descriptor's defaults are the load-bearing safety contract:
    a kind that doesn't opt in is NOT agent-installable."""

    def test_default_agent_install_safe_is_false(self):
        d = IntegrationSelfDescriptor()
        assert d.agent_install_safe is False

    def test_defaults_are_empty_collections(self):
        d = IntegrationSelfDescriptor()
        assert d.credential_shapes == ()
        assert d.co_writes == ()
        assert d.install_ceremony == ()
        assert d.oauth_config_key is None


class TestCredentialShape:
    def test_required_defaults_true(self):
        shape = CredentialShape(
            kind=CredentialShapeKind.BOT_TOKEN, slot="bot_token"
        )
        assert shape.required is True

    def test_pattern_and_description_optional(self):
        shape = CredentialShape(
            kind=CredentialShapeKind.API_KEY,
            slot="api_key",
            pattern=r"^sk-[A-Za-z0-9]{32}$",
            description="OpenAI-style API key",
        )
        assert shape.pattern == r"^sk-[A-Za-z0-9]{32}$"
        assert shape.description == "OpenAI-style API key"

    def test_unknown_kind_raises_at_enum_construction(self):
        with pytest.raises(ValueError):
            CredentialShapeKind("not_a_real_kind")


class TestCoWriteDescriptor:
    def test_link_field_optional(self):
        cw = CoWriteDescriptor(
            name="connected_account",
            model_cls_path="modules.models.ConnectedAccount",
            dedup_by=("provider_type", "external_account_id"),
        )
        assert cw.link_field_on_primary is None

    def test_dedup_by_is_tuple_for_hashability(self):
        """The descriptor is frozen=True for safety; tuple keeps the
        whole thing hashable so it can land in caches if needed."""
        cw = CoWriteDescriptor(
            name="cw",
            model_cls_path="modules.models.X",
            dedup_by=("a", "b"),
            link_field_on_primary="x_id",
        )
        # Must be hashable.
        hash(cw)


# ---------------------------------------------------------------------------
# YAML parser
# ---------------------------------------------------------------------------


def _build_kind_yaml(integration_self_block: str = "") -> str:
    """Render a minimal valid kind YAML — used to exercise the loader
    without coupling to specific tier-A kinds."""
    base = dedent(
        """
        kind: testkind
        display_name: Test Kind
        description: For tests.
        route_prefix: /test-providers
        tag: test_providers

        model_cls: modules.models.CommunicationProvider
        read_schema_cls: modules.api.communication_schemas.CommunicationProviderRead
        create_schema_cls: modules.api.communication_schemas.CommunicationProviderCreate
        update_schema_cls: modules.api.communication_schemas.CommunicationProviderUpdate

        admin_policy: lax_membership
        sensitive_fields:
          allowlist: [api_key]
        supports_oauth: false
        supports_watch: false
        declared_capabilities: []
        """
    ).strip()
    # The caller builds + strips the integration_self block to col-0 YAML. Append
    # it as a sibling top-level key rather than interpolating it INTO the indented
    # template: an f-string only indents the block's FIRST line, so dedent then
    # miscomputed the common indent and emitted invalid YAML (continuation lines
    # ended up at a different column than line 1).
    if integration_self_block:
        return f"{base}\n{integration_self_block}"
    return base


def _write_kind_yaml(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "testkind.yaml"
    p.write_text(body, encoding="utf-8")
    return p


class TestYamlLoaderBackwardCompat:
    """A kind YAML without an ``integration_self`` block must load
    cleanly with ``integration_self = None`` — protects every existing
    manifest from accidental break."""

    def test_kind_without_integration_self_block_loads_with_none(
        self, tmp_path
    ):
        path = _write_kind_yaml(tmp_path, _build_kind_yaml(""))
        config = _build_from_yaml(path)
        assert isinstance(config, ProviderKindConfig)
        assert config.integration_self is None


class TestYamlLoaderIntegrationSelfBlock:
    def test_minimal_block_loads(self, tmp_path):
        body = _build_kind_yaml(
            dedent(
                """
                integration_self:
                  agent_install_safe: true
                """
            ).strip()
        )
        path = _write_kind_yaml(tmp_path, body)
        config = _build_from_yaml(path)
        assert config.integration_self is not None
        assert config.integration_self.agent_install_safe is True
        assert config.integration_self.credential_shapes == ()

    def test_credential_shapes_load(self, tmp_path):
        body = _build_kind_yaml(
            dedent(
                """
                integration_self:
                  agent_install_safe: true
                  credential_shapes:
                    - kind: bot_token
                      slot: bot_token
                      required: true
                    - kind: public_key
                      slot: public_key
                      pattern: "^[A-Fa-f0-9]{64}$"
                      description: "Discord Ed25519 public key"
                """
            ).strip()
        )
        config = _build_from_yaml(_write_kind_yaml(tmp_path, body))
        shapes = config.integration_self.credential_shapes
        assert len(shapes) == 2
        assert shapes[0].kind is CredentialShapeKind.BOT_TOKEN
        assert shapes[0].slot == "bot_token"
        assert shapes[0].required is True
        assert shapes[1].kind is CredentialShapeKind.PUBLIC_KEY
        assert shapes[1].pattern == r"^[A-Fa-f0-9]{64}$"
        assert shapes[1].description == "Discord Ed25519 public key"

    def test_unknown_credential_kind_raises_loud(self, tmp_path):
        body = _build_kind_yaml(
            dedent(
                """
                integration_self:
                  credential_shapes:
                    - kind: not_a_real_kind
                      slot: x
                """
            ).strip()
        )
        with pytest.raises(ValueError, match="not_a_real_kind"):
            _build_from_yaml(_write_kind_yaml(tmp_path, body))

    def test_credential_shape_missing_slot_raises(self, tmp_path):
        body = _build_kind_yaml(
            dedent(
                """
                integration_self:
                  credential_shapes:
                    - kind: api_key
                """
            ).strip()
        )
        with pytest.raises(ValueError, match="slot is required"):
            _build_from_yaml(_write_kind_yaml(tmp_path, body))

    def test_co_writes_load(self, tmp_path):
        body = _build_kind_yaml(
            dedent(
                """
                integration_self:
                  agent_install_safe: true
                  co_writes:
                    - name: connected_account
                      model_cls_path: modules.models.ConnectedAccount
                      dedup_by: [provider_type, external_account_id]
                      link_field_on_primary: connected_account_id
                """
            ).strip()
        )
        config = _build_from_yaml(_write_kind_yaml(tmp_path, body))
        co_writes = config.integration_self.co_writes
        assert len(co_writes) == 1
        cw = co_writes[0]
        assert cw.name == "connected_account"
        assert cw.model_cls_path == "modules.models.ConnectedAccount"
        assert cw.dedup_by == ("provider_type", "external_account_id")
        assert cw.link_field_on_primary == "connected_account_id"

    def test_co_write_missing_required_fields_raises(self, tmp_path):
        body = _build_kind_yaml(
            dedent(
                """
                integration_self:
                  co_writes:
                    - name: connected_account
                """
            ).strip()
        )
        with pytest.raises(ValueError, match="model_cls_path"):
            _build_from_yaml(_write_kind_yaml(tmp_path, body))

    def test_install_ceremony_loads_as_ordered_tuple(self, tmp_path):
        body = _build_kind_yaml(
            dedent(
                """
                integration_self:
                  agent_install_safe: true
                  install_ceremony:
                    - proposed
                    - awaiting_creds
                    - credentials_stored
                    - provider_created
                    - inbound_routing_configured
                    - verified
                    - active
                """
            ).strip()
        )
        config = _build_from_yaml(_write_kind_yaml(tmp_path, body))
        ceremony = config.integration_self.install_ceremony
        assert ceremony[0] == "proposed"
        assert ceremony[-1] == "active"
        assert "inbound_routing_configured" in ceremony

    def test_oauth_config_key_loads(self, tmp_path):
        body = _build_kind_yaml(
            dedent(
                """
                integration_self:
                  agent_install_safe: true
                  oauth_config_key: google_calendar
                """
            ).strip()
        )
        config = _build_from_yaml(_write_kind_yaml(tmp_path, body))
        assert config.integration_self.oauth_config_key == "google_calendar"


class TestIntegrationSelfBuilderDirect:
    """Direct unit tests for ``_build_integration_self`` so the
    helper's error paths are easy to exercise without writing a full
    kind YAML each time."""

    def test_none_returns_none(self):
        assert _build_integration_self(None) is None

    def test_non_dict_raises(self):
        with pytest.raises(ValueError, match="mapping"):
            _build_integration_self("not a dict")

    def test_credential_shapes_must_be_list(self):
        with pytest.raises(ValueError, match="must be a list"):
            _build_integration_self({"credential_shapes": "string"})

    def test_co_writes_must_be_list(self):
        with pytest.raises(ValueError, match="must be a list"):
            _build_integration_self({"co_writes": {}})

    def test_install_ceremony_must_be_list(self):
        with pytest.raises(ValueError, match="must be a list"):
            _build_integration_self({"install_ceremony": "proposed"})

    def test_oauth_config_key_must_be_string(self):
        with pytest.raises(ValueError, match="oauth_config_key must be a string"):
            _build_integration_self({"oauth_config_key": 42})

    def test_empty_block_returns_safe_defaults(self):
        d = _build_integration_self({})
        assert d.agent_install_safe is False
        assert d.credential_shapes == ()
        assert d.co_writes == ()
        assert d.install_ceremony == ()
        assert d.oauth_config_key is None


# ---------------------------------------------------------------------------
# Existing kind manifests still load cleanly
# ---------------------------------------------------------------------------


class TestExistingManifestsUnchanged:
    """The four existing kind YAMLs (communication, email, calendar,
    project) load cleanly. PR #3 added ``integration_self`` blocks to
    them, so this confirms loading still succeeds and any present block
    parses into a valid descriptor — i.e. the existing CRUD-router
    surface isn't broken by integration_self parsing."""

    @pytest.mark.parametrize(
        "slug",
        ["communication", "email", "calendar", "project"],
    )
    def test_existing_kind_loads_cleanly(self, slug):
        from modules.api._provider_kinds.registry import (
            load_kind,
            reset_cache,
        )

        reset_cache()
        try:
            config = load_kind(slug)
        except FileNotFoundError:
            pytest.skip(
                f"Kind YAML for {slug!r} not present in this environment"
            )
        # Loading must succeed; integration_self may now be present (PR #3) and
        # must parse into a valid descriptor when it is.
        assert isinstance(config, ProviderKindConfig)
        if config.integration_self is not None:
            assert isinstance(config.integration_self, IntegrationSelfDescriptor)
