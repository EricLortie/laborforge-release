"""
Tests for message-based LLM cost repair behavior.
"""

from unittest.mock import MagicMock, patch
from decimal import Decimal

from modules.services.llm_cost_service import (
    aggregate_workflow_execution_costs,
    upsert_llm_cost_record_for_message,
)


def test_repair_does_not_overwrite_runtime_metered_usage():
    db = MagicMock()

    message = MagicMock()
    message.id = 55
    message.conversation_id = 12
    message.provider_used = "openrouter"
    message.model_used = "google/gemini-2.5-flash"

    conversation = MagicMock()
    conversation.ecosystem_id = 3
    conversation.agent_id = 9

    existing = MagicMock()
    existing.request_metadata = {"authoritative_source": "runtime_metered"}
    existing.input_tokens = 111
    existing.output_tokens = 22
    existing.cost_usd = None
    existing.pricing_status = "unknown"

    query = db.query.return_value
    filter_result = query.filter.return_value
    filter_result.first.side_effect = [conversation, existing]

    computed = MagicMock()
    computed.input_tokens = 999
    computed.output_tokens = 888
    computed.total_tokens = 1887
    computed.cost_usd = 0.123
    computed.status = "known"
    computed.pricing_source = "provider_model"
    computed.metadata = {"token_split_estimated": False}

    with patch("modules.services.llm_cost_service.cost_records_table_available", return_value=True):
        with patch("modules.services.llm_cost_service.compute_llm_cost_for_message", return_value=computed):
            result = upsert_llm_cost_record_for_message(db, message)

    assert result is existing
    assert existing.input_tokens == 111
    assert existing.output_tokens == 22
    assert existing.cost_usd == 0.123
    assert existing.pricing_status == "known"
    assert existing.request_metadata["authoritative_source"] == "runtime_metered"
    assert existing.request_metadata["reconciliation_mode"] == "repair"


def test_workflow_aggregation_prefers_ucr_execution_attribution():
    """Workflow totals are aggregated from UCR rows tied to the execution, without provider calls."""
    db = MagicMock()

    execution = MagicMock()
    execution.id = 7
    execution.total_input_tokens = 0
    execution.total_output_tokens = 0
    execution.total_tokens = 0
    execution.total_cost_usd = None

    direct_record = MagicMock()
    direct_record.id = 101
    direct_record.input_tokens = 100
    direct_record.output_tokens = 40
    direct_record.cost_usd = Decimal("0.012")
    direct_record.pricing_status = "known"

    conversation_record = MagicMock()
    conversation_record.id = 102
    conversation_record.input_tokens = 50
    conversation_record.output_tokens = 10
    conversation_record.cost_usd = Decimal("0.004")
    conversation_record.pricing_status = "estimated"

    conversation = MagicMock()
    conversation.id = 44

    class QueryResult:
        def __init__(self, *, first_value=None, all_value=None):
            self.first_value = first_value
            self.all_value = all_value if all_value is not None else []

        def filter(self, *_, **__):
            return self

        def first(self):
            return self.first_value

        def all(self):
            return self.all_value

    db.query.side_effect = [
        QueryResult(first_value=execution),
        QueryResult(all_value=[direct_record]),
        QueryResult(all_value=[conversation]),
        QueryResult(all_value=[conversation_record]),
    ]

    result = aggregate_workflow_execution_costs(db, 7)

    assert result["success"] is True
    assert result["cost_records_found"] == 2
    assert result["total_cost_usd"] == 0.016
    assert execution.total_input_tokens == 150
    assert execution.total_output_tokens == 50
    assert execution.total_cost_usd == Decimal("0.016")
