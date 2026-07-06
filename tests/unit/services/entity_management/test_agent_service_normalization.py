"""Unit tests for AgentService normalization helpers + update merge semantics.

These tests pin the contracts that ``api/agents.py:update_agent`` previously
duplicated inline. After A2/A3/A4 land, every door (REST / MCP / Seeder /
Importer) flows through the same code paths covered here.
"""

from unittest.mock import MagicMock, patch

import pytest

from modules.services.entity_management.agent_service import AgentService
from modules.services.entity_management.types import EntityResult


# ---------------------------------------------------------------------------
# _normalize_model_provider
# ---------------------------------------------------------------------------


class TestNormalizeModelProvider:
    @pytest.fixture
    def service(self):
        # ecosystem_id=None means the detector won't be consulted -- the
        # parser-fallback path is what we want to pin in these tests.
        return AgentService(db=MagicMock(), ecosystem_id=None)

    def test_strips_models_slash_prefix(self, service):
        # Pre-existing bug closed by A2: the service used to strip a
        # backslash-prefixed ``"models\\"`` (typo); REST stripped the
        # correct ``"models/"``. Seed/MCP callers got rows with the
        # ``models/`` prefix still on the model id.
        model, _ = service._normalize_model_provider("models/gemini-2.0-flash", None)
        assert model == "gemini-2.0-flash"

    def test_splits_provider_slash_model_composite(self, service):
        # No provider given -- the parser should pull it out of the
        # composite. Use a well-known shape that ModelNameParser handles.
        model, provider = service._normalize_model_provider(
            "openrouter/anthropic/claude-3.5-sonnet", None
        )
        # The exact split depends on ModelNameParser; we just want to
        # confirm the helper didn't blow up and returned non-None
        # for at least one of (model, provider).
        assert model is not None
        assert provider is not None or model != "openrouter/anthropic/claude-3.5-sonnet"

    def test_keeps_explicit_provider(self, service):
        # An explicit provider must not be overwritten by the parser.
        model, provider = service._normalize_model_provider(
            "claude-3.5-sonnet", "anthropic"
        )
        assert provider == "anthropic"

    def test_no_op_when_model_is_none(self, service):
        model, provider = service._normalize_model_provider(None, None)
        assert model is None
        assert provider is None

    def test_returns_value_when_model_is_empty(self, service):
        model, provider = service._normalize_model_provider("", "anthropic")
        assert model == ""
        assert provider == "anthropic"


# ---------------------------------------------------------------------------
# _normalize_voice_in_settings
# ---------------------------------------------------------------------------


class TestNormalizeVoiceInSettings:
    @pytest.fixture
    def service(self):
        return AgentService(db=MagicMock(), ecosystem_id=None)

    def test_no_voice_key_is_passthrough(self, service):
        settings = {"typing_indicator": {"style": "dots"}}
        result = service._normalize_voice_in_settings(settings)
        assert result == {"typing_indicator": {"style": "dots"}}

    def test_voice_settings_legacy_nested_is_flattened(self, service):
        # The legacy shape carried provider/model under a redundant
        # ``voice_settings`` nested key. Flatten it onto ``voice`` and
        # drop the nested key so we don't persist the redundancy.
        settings = {
            "voice": {
                "voice_settings": {
                    "provider": "elevenlabs",
                    "model": "eleven_turbo_v2",
                },
            },
        }
        result = service._normalize_voice_in_settings(settings)
        assert result["voice"]["provider"] == "elevenlabs"
        assert result["voice"]["model"] == "eleven_turbo_v2"
        assert "voice_settings" not in result["voice"]

    def test_voice_settings_does_not_clobber_top_level(self, service):
        # If top-level voice.provider is already set, the nested key
        # MUST NOT overwrite it -- top-level wins.
        settings = {
            "voice": {
                "provider": "openai",
                "voice_settings": {"provider": "elevenlabs"},
            },
        }
        result = service._normalize_voice_in_settings(settings)
        assert result["voice"]["provider"] == "openai"
        assert "voice_settings" not in result["voice"]

    def test_voice_model_with_models_prefix_is_stripped(self, service):
        # Same Gemini "models/" prefix strip applies to voice models too.
        settings = {"voice": {"model": "models/gemini-2.0-flash-tts"}}
        result = service._normalize_voice_in_settings(settings)
        assert result["voice"]["model"] == "gemini-2.0-flash-tts"

    def test_non_dict_settings_is_passthrough(self, service):
        assert service._normalize_voice_in_settings(None) is None
        assert service._normalize_voice_in_settings("not a dict") == "not a dict"


# ---------------------------------------------------------------------------
# update() -- merge_settings semantics
# ---------------------------------------------------------------------------


class TestUpdateMergeSettings:
    @pytest.fixture
    def mock_agent(self):
        agent = MagicMock()
        agent.id = 1
        agent.ecosystem_id = 1
        agent.enabled = True
        agent.settings = {
            "typing_indicator": {"style": "dots"},
            "voice": {"provider": "openai", "model": "tts-1"},
            "legacy_key": "keep_me",
        }
        agent.name = "Test"
        agent.slug = "test"
        return agent

    def _build_db(self, agent):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = agent
        return db

    def test_default_merge_preserves_untouched_keys(self, mock_agent):
        # Update only typing_indicator; the legacy_key + voice keys must
        # stay on the agent. This is the REST PUT semantic.
        db = self._build_db(mock_agent)
        service = AgentService(
            db, ecosystem_id=1, skip_versioning=True, auto_commit=False
        )

        result = service.update(
            agent_id=1,
            settings={"typing_indicator": {"style": "pulse"}},
        )
        # success_no_change vs success_updated depends on changed_fields;
        # at minimum the merge must have happened.
        assert result.success
        assert mock_agent.settings.get("legacy_key") == "keep_me"
        assert mock_agent.settings.get("voice") == {"provider": "openai", "model": "tts-1"}
        assert mock_agent.settings.get("typing_indicator") == {"style": "pulse"}

    def test_merge_disabled_replaces_settings(self, mock_agent):
        # Importers / blob writers can pass merge_settings=False to
        # replace the whole dict (no preservation of untouched keys).
        db = self._build_db(mock_agent)
        service = AgentService(
            db, ecosystem_id=1, skip_versioning=True, auto_commit=False
        )

        result = service.update(
            agent_id=1,
            merge_settings=False,
            settings={"typing_indicator": {"style": "pulse"}},
        )
        assert result.success
        assert mock_agent.settings == {"typing_indicator": {"style": "pulse"}}
        assert "legacy_key" not in mock_agent.settings

    def test_voice_normalization_runs_inside_update(self, mock_agent):
        # The voice_settings legacy nested shape must be flattened
        # regardless of which door called update().
        db = self._build_db(mock_agent)
        service = AgentService(
            db, ecosystem_id=1, skip_versioning=True, auto_commit=False
        )

        result = service.update(
            agent_id=1,
            settings={
                "voice": {
                    "voice_settings": {
                        "provider": "elevenlabs",
                        "model": "eleven_turbo_v2",
                    }
                }
            },
        )
        assert result.success
        # Voice settings flattened.
        assert "voice_settings" not in mock_agent.settings["voice"]
