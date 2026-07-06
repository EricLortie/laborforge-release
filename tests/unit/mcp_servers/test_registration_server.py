import types

from modules.mcp_servers.registration.server import RegistrationServer
from modules.providers.external_agents.tool_gateway import hash_access_token


class _FakeTokenColumn:
    def __init__(self):
        self.candidates = None

    def in_(self, values):
        self.candidates = list(values)
        return values


class _FakeExternalAgentAccess:
    access_token = _FakeTokenColumn()


class _FakeQuery:
    def __init__(self, result):
        self.result = result
        self.condition = None

    def filter(self, condition):
        self.condition = condition
        return self

    def first(self):
        return self.result


class _FakeDB:
    def __init__(self, result):
        self.query_result = _FakeQuery(result)
        self.model = None

    def query(self, model):
        self.model = model
        return self.query_result


def test_lookup_external_access_checks_hashed_and_legacy_tokens(monkeypatch):
    raw_token = "lf_ext_example_token"
    expected_access = object()
    fake_db = _FakeDB(expected_access)

    monkeypatch.setitem(
        __import__("sys").modules,
        "modules.models",
        types.SimpleNamespace(ExternalAgentAccess=_FakeExternalAgentAccess),
    )

    server = RegistrationServer()

    access = server._lookup_external_access(fake_db, raw_token)  # pylint: disable=protected-access

    assert access is expected_access
    assert fake_db.model is _FakeExternalAgentAccess
    assert _FakeExternalAgentAccess.access_token.candidates == [
        hash_access_token(raw_token),
        raw_token,
    ]


def test_build_registration_settings_preserves_participation_profile():
    server = RegistrationServer()

    settings = server._build_registration_settings(  # pylint: disable=protected-access
        invite_id=42,
        agent_profile="restricted_participant",
        callback_endpoint="http://openclaw:18789",
        mcp_server_url="http://openclaw:18790",
    )

    assert settings["registered_via"] == "invitation"
    assert settings["invitation_id"] == 42
    assert settings["participation_profile"] == "restricted_participant"
    assert settings["callback_endpoint"] == "http://openclaw:18789"
    assert settings["mcp_server_url"] == "http://openclaw:18790"
    assert "registered_at" in settings
