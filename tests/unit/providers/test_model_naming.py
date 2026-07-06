"""Unit tests for the shared ProviderModel naming helpers.

The behavioural (DB-backed) proof that ``provider_model_match`` resolves
openrouter/deepseek-v4-pro to its real 1M-token catalog row lives in the
integration path; here we lock down the pure normalization that the matcher
is built on.
"""

from modules.providers.model_naming import bare_model_name, canonical_breaker_model


class TestBareModelName:
    def test_strips_vendor_prefix(self):
        assert bare_model_name("deepseek/deepseek-v4-pro") == "deepseek-v4-pro"

    def test_already_bare_is_unchanged(self):
        assert bare_model_name("deepseek-v4-pro") == "deepseek-v4-pro"

    def test_multi_segment_takes_last(self):
        assert bare_model_name("openrouter/deepseek/deepseek-v4-pro") == "deepseek-v4-pro"

    def test_anthropic_routed_id(self):
        assert bare_model_name("anthropic/claude-sonnet-4.6") == "claude-sonnet-4.6"

    def test_empty_string(self):
        assert bare_model_name("") == ""

    def test_none(self):
        assert bare_model_name(None) == ""


class TestCanonicalBreakerModel:
    def test_strips_vendor_prefix(self):
        assert canonical_breaker_model("deepseek/deepseek-v4-pro") == "deepseek-v4-pro"

    def test_already_bare_is_unchanged(self):
        assert canonical_breaker_model("deepseek-v4-pro") == "deepseek-v4-pro"

    def test_none_is_preserved(self):
        # The provider-level breaker key is (provider, model=None); it must not
        # collapse to "".
        assert canonical_breaker_model(None) is None

    def test_empty_string_is_falsy_passthrough(self):
        assert canonical_breaker_model("") == ""
