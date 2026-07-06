"""Unit tests for failure-text signature detection.

The sniffer is the defense-in-depth gate at the message-persistence boundary.
It must:
- Recognize all platform-emitted failure prefixes that today land in
  `messages.content`.
- Be conservative — never misclassify legitimate model output that happens
  to discuss errors as a failure.
- Extract retry-after hints when the writer included one.
"""

from modules.conversations.failure_signatures import (
    classify_failure_text,
    is_failure_text,
)


# ---------------------------------------------------------------------------
# Positive cases — known failure prefixes platform code emits today
# ---------------------------------------------------------------------------

class TestPositiveDetection:
    def test_all_providers_failed_prefix(self):
        text = (
            "[ALL PROVIDERS FAILED]\n"
            "Tried 3 attempt(s) across 1 provider(s).\n"
            "Models tried: deepseek/deepseek-v4-flash\n"
        )
        assert is_failure_text(text)
        sig = classify_failure_text(text)
        assert sig is not None
        assert sig.failure_class == "all_providers_failed"
        assert sig.sentinel_prefix == "[ALL PROVIDERS FAILED]"

    def test_message_generation_failed_with_rate_limit(self):
        text = "[Message generation failed: LLM rate limited: provider 'openrouter' is unavailable. Retry after 30s.]"
        assert is_failure_text(text)
        sig = classify_failure_text(text)
        assert sig is not None
        assert sig.failure_class == "rate_limited"
        assert sig.retry_after_s == 30.0

    def test_message_generation_failed_generic(self):
        text = "[Message generation failed: ConnectionError: Connection refused by upstream]"
        sig = classify_failure_text(text)
        assert sig is not None
        assert sig.failure_class == "generation_failed"

    def test_message_generation_failed_with_auth_error(self):
        text = "[Message generation failed: AuthenticationError: invalid API key]"
        sig = classify_failure_text(text)
        assert sig is not None
        assert sig.failure_class == "auth_failure"

    def test_no_response_generated(self):
        text = "[No response generated]"
        assert is_failure_text(text)
        sig = classify_failure_text(text)
        assert sig is not None
        assert sig.failure_class == "no_response"

    def test_tools_only_pattern(self):
        # The GRID-class empty-output pattern observed in the audit.
        text = "[Tools used: list_ecosystem_content, rag_search_content, recall_agent_memory]"
        assert is_failure_text(text)
        sig = classify_failure_text(text)
        assert sig is not None
        assert sig.failure_class == "tools_only"

    def test_empty_string_treated_as_no_response(self):
        assert is_failure_text("")
        sig = classify_failure_text("")
        assert sig is not None
        assert sig.failure_class == "no_response"

    def test_whitespace_only_treated_as_no_response(self):
        assert is_failure_text("   \n\t  ")
        sig = classify_failure_text("   \n\t  ")
        assert sig is not None
        assert sig.failure_class == "no_response"

    def test_none_treated_as_failure(self):
        assert is_failure_text(None)

    def test_body_pattern_rate_limited(self):
        # No sentinel prefix, but platform-emitted body still recognized.
        text = "LLM provider 'openrouter' is temporarily rate limited or unavailable. Retry after 30s."
        assert is_failure_text(text)
        sig = classify_failure_text(text)
        assert sig is not None
        assert sig.failure_class == "rate_limited"
        assert sig.retry_after_s == 30.0

    def test_body_pattern_rate_limited_per_model(self):
        # Per-(provider, model) cooldown bucket variant introduced when a
        # 429 on one OpenRouter routing was poisoning every other model on
        # the same provider for 30s. Both shapes must classify as rate_limited.
        text = "LLM model 'openrouter::deepseek/deepseek-v4-flash' is temporarily rate limited or unavailable. Retry after 30s."
        assert is_failure_text(text)
        sig = classify_failure_text(text)
        assert sig is not None
        assert sig.failure_class == "rate_limited"
        assert sig.retry_after_s == 30.0

    def test_body_pattern_auth_disabled(self):
        text = "LLM provider 'openrouter' is temporarily disabled due to recent authentication failures. Retry after 60s."
        assert is_failure_text(text)
        sig = classify_failure_text(text)
        assert sig is not None
        assert sig.failure_class == "auth_failure"
        assert sig.retry_after_s == 60.0


# ---------------------------------------------------------------------------
# Negative cases — content that mentions errors but is real agent thought
# ---------------------------------------------------------------------------

class TestNegativeDetection:
    def test_real_content_that_mentions_failure(self):
        # An agent legitimately reflecting on a failure case in their journal.
        text = (
            "Today I noticed the API call failed for the third time this week. "
            "I should investigate the connection settings and report this to Guard."
        )
        assert not is_failure_text(text)
        assert classify_failure_text(text) is None

    def test_real_content_that_mentions_rate_limited(self):
        text = (
            "We hit the rate limit again on the documentation feed. "
            "I'm going to space out my requests and try again at 14:00 UTC."
        )
        assert not is_failure_text(text)

    def test_real_content_about_retry(self):
        text = "The user asked me to retry after 30s; I'll set a reminder."
        assert not is_failure_text(text)

    def test_real_short_response(self):
        text = "Done."
        assert not is_failure_text(text)
        assert classify_failure_text(text) is None

    def test_normal_assistant_content(self):
        text = (
            "## Outcome\n"
            "Posted full bootstrap status to qa-triage room. Three issues filed.\n"
            "## Verification\n"
            "Confirmed via get_room_messages."
        )
        assert not is_failure_text(text)


# ---------------------------------------------------------------------------
# Robustness — non-string input, retry extraction edge cases
# ---------------------------------------------------------------------------

class TestRobustness:
    def test_non_string_input_returns_false_for_is_failure(self):
        assert not is_failure_text(42)
        assert not is_failure_text({"foo": "bar"})
        assert not is_failure_text(["text"])

    def test_classify_returns_none_for_non_string(self):
        assert classify_failure_text(123) is None

    def test_retry_after_with_decimal(self):
        text = "[Message generation failed: LLM rate limited. Retry after 30.5s.]"
        sig = classify_failure_text(text)
        assert sig is not None
        assert sig.retry_after_s == 30.5

    def test_retry_after_absent(self):
        text = "[ALL PROVIDERS FAILED]\nTried 3 attempts."
        sig = classify_failure_text(text)
        assert sig is not None
        assert sig.retry_after_s is None

    def test_leading_whitespace_does_not_evade_detection(self):
        text = "   [ALL PROVIDERS FAILED]\nDetails here."
        assert is_failure_text(text)
        sig = classify_failure_text(text)
        assert sig is not None
        assert sig.failure_class == "all_providers_failed"
