"""Unit tests for the provider-scaled chat door-wait default (no DB)."""
from modules.providers.litellm_prefix_guard import _default_chat_slot_wait_seconds


def test_local_keyless_backends_get_patient_wait():
    for p in ["ollama", "ollama_chat", "localai", "lmstudio", "ollama_chat:tools"]:
        assert _default_chat_slot_wait_seconds(p) == "300", p


def test_cloud_providers_keep_short_wait():
    for p in ["openrouter", "openai", "anthropic", "openrouter_chat", "deepseek"]:
        assert _default_chat_slot_wait_seconds(p) == "60", p
