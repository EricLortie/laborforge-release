import pytest

from modules.agents.voice_profile import (
    format_voice_profile_for_prompt,
    normalize_settings_voice_profile,
    normalize_voice_profile,
)


def test_normalize_voice_profile_drops_empty_values():
    profile = normalize_voice_profile(
        {
            "archetype": " laconic_engineer ",
            "tone": {"directness": " high ", "warmth": ""},
            "diction": {"prefer": ["Fixed.", "", "Implemented."]},
            "examples": [
                {"user": "Bug?", "assistant": "Found it."},
            ],
        }
    )

    assert profile["archetype"] == "laconic_engineer"
    assert profile["tone"] == {"directness": "high"}
    assert profile["diction"]["prefer"] == ["Fixed.", "Implemented."]
    assert profile["examples"][0]["assistant"] == "Found it."


def test_normalize_voice_profile_rejects_empty_object():
    with pytest.raises(ValueError, match="voice_profile"):
        normalize_voice_profile({})


def test_normalize_settings_voice_profile_preserves_tts_voice_config():
    settings = {
        "voice": {"provider": "example", "voice_id": "speaker-1"},
        "voice_profile": {"archetype": "forensic_editorial"},
    }

    normalized = normalize_settings_voice_profile(settings)

    assert normalized["voice"] == settings["voice"]
    assert normalized["voice_profile"]["archetype"] == "forensic_editorial"


def test_format_voice_profile_for_prompt_includes_modality_override():
    prompt = format_voice_profile_for_prompt(
        {
            "voice_profile": {
                "archetype": "studio_editorial",
                "tone": {"warmth": "medium"},
                "modality_overrides": {
                    "sms": {"length": "one sentence"},
                },
            }
        },
        modality="sms",
    )

    assert "Agent Voice Contract" in prompt
    assert "studio_editorial" in prompt
    assert "Sms delivery override" in prompt
    assert "one sentence" in prompt
