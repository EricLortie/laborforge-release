"""Contract-registry tests for Instinct output models."""

import pytest

from modules.services.instinct_contracts import (
    INSTINCT_CONTRACTS,
    GoNoGoOutput,
    GroundedOutput,
    SentimentOutput,
    get_contract,
)

EXPECTED_KINDS = {
    "gonogo", "gatekeeper", "onvoice", "shipit", "router",
    "loveit", "tldr", "sentiment", "duplicate", "grounded", "metric",
}


def test_registry_has_exactly_the_launch_kinds():
    assert set(INSTINCT_CONTRACTS) == EXPECTED_KINDS


def test_every_contract_is_wellformed():
    for kind, contract in INSTINCT_CONTRACTS.items():
        assert contract.kind == kind
        assert contract.directive, f"{kind} missing directive"
        assert contract.output_model is not None
        assert contract.description


def test_get_contract_resolution():
    assert get_contract("gonogo").kind == "gonogo"
    assert get_contract("GoNoGo".lower()).kind == "gonogo"
    assert get_contract(None) is None
    # Bot is the capable-end Instinct — it has no reflex contract.
    assert get_contract("bot") is None
    assert get_contract("unknown_kind") is None


def test_gonogo_enum_enforced():
    GoNoGoOutput.model_validate({"decision": "go", "reason": "ok"})
    GoNoGoOutput.model_validate({"decision": "no_go", "reason": ""})
    with pytest.raises(Exception):
        GoNoGoOutput.model_validate({"decision": "maybe"})


def test_sentiment_confidence_bounds():
    SentimentOutput.model_validate({"polarity": "neg", "confidence": 0.0})
    with pytest.raises(Exception):
        SentimentOutput.model_validate({"polarity": "pos", "confidence": 1.5})
    with pytest.raises(Exception):
        SentimentOutput.model_validate({"polarity": "sideways", "confidence": 0.5})


def test_grounded_score_bounds_and_defaults():
    out = GroundedOutput.model_validate({"grounded": True, "groundedness_score": 1.0})
    assert out.unsupported_claims == []
    GroundedOutput.model_validate(
        {"grounded": False, "groundedness_score": 0.0, "unsupported_claims": ["x"]}
    )
    with pytest.raises(Exception):
        GroundedOutput.model_validate({"grounded": True, "groundedness_score": 1.5})
