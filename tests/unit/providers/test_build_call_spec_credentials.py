"""UnifiedModelResolver.build_call_spec_with_credentials matches resolve_model overrides shape."""

from __future__ import annotations

from unittest.mock import patch

from modules.providers.unified_model_resolver import UnifiedModelResolver


def test_build_call_spec_uses_compose_overrides():
    resolver = UnifiedModelResolver()
    merged = {"api_key": "k", "extra_headers": {"HTTP-Referer": "https://x", "X-Title": "T"}}

    with patch.object(
        UnifiedModelResolver,
        "_compose_overrides",
        return_value=dict(merged),
    ) as compose:
        spec = resolver.build_call_spec_with_credentials(
            ecosystem_id=2,
            provider="openrouter",
            native_model="anthropic/claude-3-5-haiku-20241022",
        )

    compose.assert_called_once()
    scope_arg, prov_arg = compose.call_args[0]
    assert scope_arg.ecosystem_id == 2
    assert scope_arg.provider == "openrouter"
    assert prov_arg == "openrouter"
    assert spec.provider_key == "openrouter"
    assert spec.litellm_model.startswith("openrouter/")
    assert spec.overrides.get("api_key") == "k"
    assert spec.overrides.get("extra_headers") == merged["extra_headers"]
