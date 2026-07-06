"""
Creation-gate alignment tests.

The ``creation_enabled`` feature flag must be enforced at the SAME
convergence point regardless of which door a caller uses — REST endpoint,
MCP tool, package application, or bulk op all route through
``EcosystemService.create`` / ``AgentService.create``. The gate lives in
``BaseEntityService._refuse_disabled_creation`` so a caller cannot sidestep
it by switching doors.

Trusted platform bootstrap (seeder / package install) sets
``system_bootstrap=True`` and is exempt — otherwise a locked-down platform
could never seed itself. The exemption is an explicit positive capability,
deliberately NOT inferred from ``caller is None`` (some runtime endpoints
pass ``caller=None`` and must stay gated).

External agent self-registration is gated by the same
``agent_management.creation_enabled`` flag via
``ExternalAgentRegistrationService`` and participation config resolution.
"""

from unittest.mock import MagicMock, patch

from modules.services.entity_management import AgentService, EcosystemService


def _flags(creation_enabled: bool) -> tuple:
    """Shape returned by CascadingConfigManager.get_feature_flags()."""
    return (
        {
            "agent_management": {"creation_enabled": creation_enabled},
            "ecosystem_management": {"creation_enabled": creation_enabled},
        },
        "admin",
        True,
    )


def _patch_flags(creation_enabled: bool):
    """Patch the CascadingConfigManager the gate imports inside the method."""
    mgr = MagicMock()
    mgr.get_feature_flags.return_value = _flags(creation_enabled)
    return patch("modules.cascading_config.CascadingConfigManager", return_value=mgr)


class TestAgentCreationGate:
    def test_runtime_caller_refused_when_disabled(self):
        with _patch_flags(False):
            svc = AgentService(db=MagicMock(), ecosystem_id=7)
            err = svc._refuse_disabled_creation("agent_management", "agent", 7)
        assert err is not None
        assert "disabled" in err.lower()

    def test_bootstrap_exempt_when_disabled(self):
        with _patch_flags(False):
            svc = AgentService(db=MagicMock(), ecosystem_id=7, system_bootstrap=True)
            err = svc._refuse_disabled_creation("agent_management", "agent", 7)
        assert err is None

    def test_allowed_when_enabled(self):
        with _patch_flags(True):
            svc = AgentService(db=MagicMock(), ecosystem_id=7)
            err = svc._refuse_disabled_creation("agent_management", "agent", 7)
        assert err is None

    def test_caller_none_is_still_gated(self):
        # A runtime door that forgot to pass a caller must NOT be treated as
        # trusted bootstrap — only system_bootstrap=True earns the exemption.
        with _patch_flags(False):
            svc = AgentService(db=MagicMock(), ecosystem_id=7, caller=None)
            err = svc._refuse_disabled_creation("agent_management", "agent", 7)
        assert err is not None


class TestEcosystemCreationGate:
    def test_runtime_caller_refused_when_disabled(self):
        with _patch_flags(False):
            svc = EcosystemService(db=MagicMock())
            err = svc._refuse_disabled_creation("ecosystem_management", "ecosystem", 1)
        assert err is not None
        assert "disabled" in err.lower()

    def test_bootstrap_exempt_when_disabled(self):
        with _patch_flags(False):
            svc = EcosystemService(db=MagicMock(), system_bootstrap=True)
            err = svc._refuse_disabled_creation("ecosystem_management", "ecosystem", 1)
        assert err is None

    def test_allowed_when_enabled(self):
        with _patch_flags(True):
            svc = EcosystemService(db=MagicMock())
            err = svc._refuse_disabled_creation("ecosystem_management", "ecosystem", 1)
        assert err is None


class TestGateFailsOpenOnLookupError:
    def test_flag_lookup_exception_allows(self):
        # A config glitch must not brick the create path (the seeder is
        # exempt anyway). Matches the REST endpoints' permissive default.
        mgr = MagicMock()
        mgr.get_feature_flags.side_effect = RuntimeError("config boom")
        with patch("modules.cascading_config.CascadingConfigManager", return_value=mgr):
            svc = AgentService(db=MagicMock(), ecosystem_id=7)
            err = svc._refuse_disabled_creation("agent_management", "agent", 7)
        assert err is None
