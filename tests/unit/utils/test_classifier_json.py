"""Tests for the canonical classifier JSON extraction helper.

The helper replaces six near-identical fence-strip-and-parse reimplementations
across the classifier modules. These tests pin its contract so the
consolidated callers stay correct.
"""

import logging

import pytest
from pydantic import BaseModel

from modules.utils.classifier_json import (
    FailMode,
    ParseResult,
    extract_classifier_json,
)


# ---------------------------------------------------------------------------
# Happy-path parsing
# ---------------------------------------------------------------------------


class TestHappyPathParsing:
    def test_parses_bare_json_object(self):
        result = extract_classifier_json('{"verdict": "safe"}', source="test")
        assert result.ok
        assert result.data == {"verdict": "safe"}

    def test_parses_bare_json_array(self):
        result = extract_classifier_json('[1, 2, 3]', source="test")
        assert result.ok
        assert result.data == [1, 2, 3]

    def test_strips_fenced_json_with_language_tag(self):
        raw = "```json\n{\"x\": 1}\n```"
        result = extract_classifier_json(raw, source="test")
        assert result.ok
        assert result.data == {"x": 1}

    def test_strips_fenced_json_without_language_tag(self):
        raw = "```\n{\"x\": 2}\n```"
        result = extract_classifier_json(raw, source="test")
        assert result.ok
        assert result.data == {"x": 2}

    def test_strips_surrounding_whitespace(self):
        raw = "   \n\n  {\"y\": true}  \n  "
        result = extract_classifier_json(raw, source="test")
        assert result.ok
        assert result.data == {"y": True}

    def test_falls_back_to_first_object_block_when_prose_wraps_json(self):
        raw = "Here's my classification: {\"safe\": true} as requested."
        result = extract_classifier_json(raw, source="test")
        assert result.ok
        assert result.data == {"safe": True}

    def test_falls_back_to_first_array_block_when_prose_wraps_json(self):
        raw = "The memories are: [\"a\", \"b\"] please use them."
        result = extract_classifier_json(raw, source="test")
        assert result.ok
        assert result.data == ["a", "b"]


# ---------------------------------------------------------------------------
# Failure modes
# ---------------------------------------------------------------------------


class TestFailureModes:
    def test_empty_string_returns_not_ok(self):
        result = extract_classifier_json("", source="test")
        assert not result.ok
        assert result.error == "empty_response"

    def test_none_returns_not_ok(self):
        result = extract_classifier_json(None, source="test")
        assert not result.ok
        assert result.error == "empty_response"

    def test_whitespace_only_returns_not_ok(self):
        result = extract_classifier_json("   \n\t  ", source="test")
        assert not result.ok
        assert result.error == "empty_response"

    def test_unparseable_returns_not_ok(self):
        result = extract_classifier_json("this is not json at all", source="test")
        assert not result.ok
        assert result.error == "json_decode_failed"

    def test_unbalanced_braces_returns_not_ok(self):
        result = extract_classifier_json("{ this looks like json but isn't", source="test")
        assert not result.ok

    def test_partial_failure_does_not_raise(self):
        # Should never raise regardless of garbage input
        result = extract_classifier_json("{{[]}}><", source="test")
        # may or may not parse depending on JSON tolerance, but must not raise
        assert isinstance(result, ParseResult)


# ---------------------------------------------------------------------------
# Logging behavior — operators grep "[CLASSIFIER_JSON]" to find fail-opens
# ---------------------------------------------------------------------------


class TestFailureLogging:
    def test_fail_open_logs_at_info(self, caplog):
        with caplog.at_level(logging.INFO):
            extract_classifier_json(
                "garbage", source="some.classifier", fail_mode=FailMode.FAIL_OPEN
            )
        msgs = [r.message for r in caplog.records if "[CLASSIFIER_JSON]" in r.message]
        assert any("fail_mode=fail_open" in m for m in msgs)
        # Confirm at INFO level specifically
        info_records = [
            r for r in caplog.records
            if "[CLASSIFIER_JSON]" in r.message and r.levelno == logging.INFO
        ]
        assert len(info_records) >= 1

    def test_fail_closed_logs_at_warning(self, caplog):
        with caplog.at_level(logging.WARNING):
            extract_classifier_json(
                "garbage", source="visibility", fail_mode=FailMode.FAIL_CLOSED
            )
        warn_records = [
            r for r in caplog.records
            if "[CLASSIFIER_JSON]" in r.message and r.levelno == logging.WARNING
        ]
        assert len(warn_records) >= 1

    def test_strict_logs_at_error(self, caplog):
        with caplog.at_level(logging.ERROR):
            extract_classifier_json(
                "garbage", source="strict_caller", fail_mode=FailMode.STRICT
            )
        err_records = [
            r for r in caplog.records
            if "[CLASSIFIER_JSON]" in r.message and r.levelno == logging.ERROR
        ]
        assert len(err_records) >= 1

    def test_source_appears_in_log_line(self, caplog):
        with caplog.at_level(logging.INFO):
            extract_classifier_json("nope", source="memory.write_classifier")
        msgs = [r.message for r in caplog.records if "[CLASSIFIER_JSON]" in r.message]
        assert any("source=memory.write_classifier" in m for m in msgs)

    def test_successful_parse_does_not_log(self, caplog):
        with caplog.at_level(logging.DEBUG):
            extract_classifier_json('{"ok": true}', source="quiet")
        msgs = [r.message for r in caplog.records if "[CLASSIFIER_JSON]" in r.message]
        assert msgs == []


# ---------------------------------------------------------------------------
# Pydantic validation via ParseResult.validated()
# ---------------------------------------------------------------------------


class _Verdict(BaseModel):
    verdict: str
    confidence: float


class TestPydanticValidation:
    def test_validates_against_schema(self):
        result = extract_classifier_json(
            '{"verdict": "safe", "confidence": 0.9}', source="test"
        )
        model = result.validated(_Verdict)
        assert model is not None
        assert model.verdict == "safe"
        assert model.confidence == 0.9

    def test_returns_none_when_schema_does_not_match(self):
        # Missing required `confidence` field
        result = extract_classifier_json('{"verdict": "safe"}', source="test")
        model = result.validated(_Verdict)
        assert model is None

    def test_returns_none_when_parse_already_failed(self):
        result = extract_classifier_json("garbage", source="test")
        model = result.validated(_Verdict)
        assert model is None


# ---------------------------------------------------------------------------
# Regression: real classifier responses captured from live logs
# ---------------------------------------------------------------------------


class TestRealClassifierResponses:
    def test_safety_classifier_response(self):
        raw = (
            "```json\n"
            '{"category": "safe", "confidence": 0.95, '
            '"reasoning": "Standard greeting", "flags": []}\n'
            "```"
        )
        result = extract_classifier_json(raw, source="security.safety_classifier")
        assert result.ok
        assert result.data["category"] == "safe"

    def test_visibility_classifier_response(self):
        raw = '{"visibility": "private", "confidence": 0.85, "reasoning": "Contains PII"}'
        result = extract_classifier_json(raw, source="visibility.classifier")
        assert result.ok
        assert result.data["visibility"] == "private"

    def test_write_classifier_response(self):
        raw = (
            'Looking at the candidates, I conclude: '
            '{"verdict": "supersedes", "candidate_id": "abc-123", '
            '"confidence": 0.7, "reason": "more specific timestamp"}'
        )
        result = extract_classifier_json(raw, source="memory.write_classifier")
        assert result.ok
        assert result.data["verdict"] == "supersedes"

    def test_memory_extractor_array_response(self):
        raw = (
            "```json\n"
            '[{"category": "preference", "content": "likes dark mode"}, '
            '{"category": "fact", "content": "lives in Toronto"}]\n'
            "```"
        )
        result = extract_classifier_json(raw, source="memory.extractor")
        assert result.ok
        assert isinstance(result.data, list)
        assert len(result.data) == 2
