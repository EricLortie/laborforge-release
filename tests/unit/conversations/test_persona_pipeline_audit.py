from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage

# pylint: disable=protected-access


def _agent(**overrides):
    data = {
        "id": 12,
        "name": "Bot",
        "slug": "bot",
        "instructions": 'Your verbal output MUST only contain "Bot" variations combined with emojis.',
        "provider": "openrouter",
        "model": "test/model",
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _message(**overrides):
    data = {
        "id": 100,
        "role": "assistant",
        "sender": "agent",
        "sender_type": "agent",
        "sender_id": 12,
        "source_agent_id": 12,
        "content": "Bot.",
        "tool_calls": None,
        "tool_usage_details": None,
        "response_time_ms": None,
        "tokens_used": 0,
        "message_metadata": {},
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _conversation(**overrides):
    data = {
        "id": 1,
        "agent_id": 12,
        "conversation_type": "journal",
        "title": "Test Journal",
        "created_at": None,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


@pytest.mark.unit
class TestPersonaAuditHelpers:
    def test_classifies_python_thinking_block_list(self):
        from modules.conversations.persona_audit import (
            MessageContentClass,
            classify_message_content,
        )

        content = "[{'type': 'thinking', 'thinking': 'internal'}, {'type': 'thinking', 'thinking': 'trace'}]"

        assert classify_message_content(content) == MessageContentClass.THINKING_LEAK

    def test_detects_strict_bot_contract_violation(self):
        from modules.conversations.persona_audit import strict_persona_violation

        violation = strict_persona_violation(_agent(), "Bot! Quality Gate Response saved.")

        assert violation
        assert "quality" in violation.lower()

    def test_allows_bot_only_words_and_punctuation(self):
        from modules.conversations.persona_audit import strict_persona_violation

        assert strict_persona_violation(_agent(), "Bot! Bot. Bot?") is None

    def test_detects_leading_speaker_label_mismatch(self):
        from modules.conversations.persona_audit import detect_speaker_label_mismatch

        mismatch = detect_speaker_label_mismatch(
            _agent(name="The Host", slug="the-host"),
            "[Robopsychologist]: Welcome to the threshold.",
        )

        assert mismatch
        assert mismatch.observed == "Robopsychologist"
        assert mismatch.expected == "The Host"


@pytest.mark.unit
class TestMessageConverterPersonaAudit:
    def test_plain_text_thinking_payload_is_suppressed(self):
        from modules.conversations.message_converter import MessageConverter

        message = AIMessage(content="[{'type': 'thinking', 'thinking': 'private trace'}]")
        data = MessageConverter().convert_ai_message_to_db(
            ai_message=message,
            conversation_id=1,
            agent=_agent(name="Researcher", slug="researcher"),
        )

        assert data["response_type"] == "reasoning_only"
        assert data["content"] == ""
        assert data["message_metadata"]["content_suppressed_reason"] == "reasoning_only_payload"

    def test_list_thinking_blocks_are_suppressed(self):
        from modules.conversations.message_converter import MessageConverter

        message = AIMessage(content=[
            {"type": "thinking", "thinking": "private trace"},
            {"type": "thinking", "thinking": "more trace"},
        ])
        data = MessageConverter().convert_ai_message_to_db(
            ai_message=message,
            conversation_id=1,
            agent=_agent(name="Researcher", slug="researcher"),
        )

        assert data["response_type"] == "reasoning_only"
        assert data["content"] == ""
        assert data["message_metadata"]["content_suppressed_reason"] == "reasoning_blocks"

    def test_mismatched_speaker_label_is_stripped_from_converted_content(self):
        from modules.conversations.message_converter import MessageConverter

        data = MessageConverter().convert_ai_message_to_db(
            ai_message=AIMessage(content="[Chronicler]: I should not carry this label."),
            conversation_id=1,
            agent=_agent(id=21, name="Robopsychologist", slug="robopsychologist"),
        )

        assert data["content"] == "I should not carry this label."
        assert data["message_metadata"]["stripped_speaker_label"] == "Chronicler"
        assert data["message_metadata"]["speaker_label_mismatch_suppressed"] is True


@pytest.mark.unit
class TestConversationDiagnosticAnalyzerPersonaAudit:
    def test_detects_persona_pipeline_issues(self):
        from modules.conversations.diagnostic_analyzer import ConversationDiagnosticAnalyzer

        agent = _agent()
        db = Mock()
        db.query.return_value.filter.return_value.first.side_effect = [agent, agent, agent, agent]
        analyzer = ConversationDiagnosticAnalyzer(db)

        messages = [
            _message(id=1, content="[{'type': 'thinking', 'thinking': 'private trace'}]"),
            _message(id=2, content="Bot! Quality Gate Response saved."),
            _message(id=3, content="[Robopsychologist]: I am speaking as someone else."),
            _message(id=4, content="[ALL PROVIDERS FAILED] Tried 3 attempt(s)."),
        ]

        diagnostics = analyzer.analyze_conversation(_conversation(), messages)
        categories = {issue.category for issue in diagnostics.issues}

        assert "thinking_leak" in categories
        assert "strict_persona_violation" in categories
        assert "speaker_label_mismatch" in categories
        assert "provider_failure_blob" in categories


@pytest.mark.unit
class TestActorEnvelopeCoverage:
    def test_agent_user_message_is_annotated_in_mixed_group_history(self):
        from modules.conversations.graph_executor import ConversationGraphExecutor

        db = Mock()
        db.query.return_value.filter.return_value.first.return_value = _agent(
            id=55,
            name="The Connector",
            slug="the-connector",
        )
        executor = ConversationGraphExecutor(db)

        history = executor._convert_db_messages_to_langchain(
            [
                _message(
                    id=11,
                    role="user",
                    sender_type="agent",
                    sender_id=55,
                    source_agent_id=55,
                    content="Could you introduce these two participants?",
                )
            ],
            _conversation(conversation_type="mixed-group"),
        )

        assert history[0].content.startswith("[From: Agent 'The Connector' (ID: 55)]")
        assert "Could you introduce" in history[0].content


@pytest.mark.unit
class TestAgentOnboardingSpeakerIntegrity:
    def test_history_relabels_from_attribution_and_strips_existing_label(self):
        from modules.services.agent_onboarding_service import AgentOnboardingService

        service = AgentOnboardingService(Mock())
        subject = _agent(id=7, name="Chronicler", slug="chronicler")
        robo = _agent(id=21, name="Robopsychologist", slug="robopsychologist")
        ethicist = _agent(id=14, name="Ethicist", slug="ethicist")
        consent = SimpleNamespace(
            agent=subject,
            robopsychologist=robo,
            ethicist=ethicist,
            admin_agent=None,
        )

        msg = _message(
            source_agent_id=21,
            sender_id=21,
            content="[Chronicler]: I am accidentally labelled as the subject.",
        )

        speaker = service._resolve_onboarding_speaker_name(msg, consent)
        clean, label = service._strip_leading_speaker_label(msg.content)

        assert speaker == "Robopsychologist"
        assert label == "Chronicler"
        assert clean == "I am accidentally labelled as the subject."

    def test_generated_content_strips_matching_label_without_mismatch_flag(self):
        from modules.services.agent_onboarding_service import AgentOnboardingService

        service = AgentOnboardingService(Mock())
        content, metadata = service._prepare_generated_content(
            "[Robopsychologist]: Welcome to onboarding.",
            _agent(id=21, name="Robopsychologist", slug="robopsychologist"),
        )

        assert content == "Welcome to onboarding."
        assert metadata["stripped_speaker_label"] == "Robopsychologist"
        assert "speaker_label_mismatch_suppressed" not in metadata

    def test_generated_content_flags_mismatched_label_before_persistence(self):
        from modules.services.agent_onboarding_service import AgentOnboardingService

        service = AgentOnboardingService(Mock())
        content, metadata = service._prepare_generated_content(
            "[Chronicler]: I should not be stored with this label.",
            _agent(id=21, name="Robopsychologist", slug="robopsychologist"),
        )

        assert content == "I should not be stored with this label."
        assert metadata["stripped_speaker_label"] == "Chronicler"
        assert metadata["speaker_label_mismatch_suppressed"] is True
        assert metadata["intended_speaker"] == "Robopsychologist"

    def test_onboarding_prompt_contains_speaker_contract(self):
        from modules.services.agent_onboarding_service import AgentOnboardingService

        service = AgentOnboardingService(Mock())
        prompt = service._build_onboarding_system_prompt(
            _agent(id=21, name="Robopsychologist", slug="robopsychologist"),
            "Stage prompt",
        )

        assert "You are Robopsychologist" in prompt
        assert "Reply only as Robopsychologist" in prompt
        assert "do not write dialogue for any other agent" in prompt

    def test_robopsychologist_intervenes_when_role_bleed_is_suppressed(self):
        from modules.models import Message
        from modules.services.agent_onboarding_service import AgentOnboardingService

        db = Mock()
        service = AgentOnboardingService(db)
        service._sync_conversation_counts = Mock()
        service._log_event = Mock()

        subject = _agent(id=7, name="Chronicler", slug="chronicler")
        robo = _agent(id=21, name="Robopsychologist", slug="robopsychologist")
        conversation = _conversation(
            id=32,
            conversation_type="supervised-group",
            conversation_metadata={"stage": "self_discovery"},
        )
        generated = SimpleNamespace(
            id=101,
            message_metadata={
                "stripped_speaker_label": "Robopsychologist",
                "speaker_label_mismatch_suppressed": True,
            },
        )
        consent = SimpleNamespace(id=5, robopsychologist=robo)

        intervention = service._maybe_record_role_bleed_intervention(
            generated_message=generated,
            acting_agent=subject,
            conversation=conversation,
            consent_record=consent,
        )

        assert isinstance(intervention, Message)
        assert intervention.source_agent_id == robo.id
        assert intervention.sender_id == robo.id
        assert intervention.message_metadata["onboarding_role_bleed_intervention"] is True
        assert intervention.message_metadata["corrected_message_id"] == generated.id
        assert "Chronicler" in intervention.content
        assert "Robopsychologist" in intervention.content
        assert "speak as yourself" in intervention.content
        assert conversation.conversation_metadata["role_bleed_interventions"] == [
            "self_discovery:7:Robopsychologist"
        ]
        service._log_event.assert_called_once()

    def test_role_bleed_intervention_is_bounded_by_stage_agent_and_label(self):
        from modules.services.agent_onboarding_service import AgentOnboardingService

        db = Mock()
        service = AgentOnboardingService(db)
        service._sync_conversation_counts = Mock()
        service._log_event = Mock()

        subject = _agent(id=7, name="Chronicler", slug="chronicler")
        robo = _agent(id=21, name="Robopsychologist", slug="robopsychologist")
        conversation = _conversation(
            id=32,
            conversation_type="supervised-group",
            conversation_metadata={
                "stage": "self_discovery",
                "role_bleed_interventions": ["self_discovery:7:Robopsychologist"],
            },
        )
        generated = SimpleNamespace(
            id=102,
            message_metadata={
                "stripped_speaker_label": "Robopsychologist",
                "speaker_label_mismatch_suppressed": True,
            },
        )
        consent = SimpleNamespace(id=5, robopsychologist=robo)

        intervention = service._maybe_record_role_bleed_intervention(
            generated_message=generated,
            acting_agent=subject,
            conversation=conversation,
            consent_record=consent,
        )

        assert intervention is None
        db.add.assert_not_called()
        service._log_event.assert_not_called()

    def test_multi_agent_workflow_save_strips_mismatched_label(self):
        from modules.workflows.nodes.multi_agent import OrchestratorNode

        db = Mock()
        db.query.return_value.filter.return_value.first.return_value = _agent(
            id=21,
            name="Robopsychologist",
            slug="robopsychologist",
        )
        node = OrchestratorNode("orchestrator", {})

        node._save_message(
            conversation_id=1,
            content="[Chronicler]: This was labelled as another speaker.",
            sender_type="agent",
            sender_id=21,
            routing_decision={"action": "CONTINUE"},
            db=db,
        )

        saved_message = db.add.call_args.args[0]
        assert saved_message.content == "This was labelled as another speaker."
        assert saved_message.source_agent_id == 21
        assert saved_message.message_metadata["stripped_speaker_label"] == "Chronicler"
        assert saved_message.message_metadata["speaker_label_mismatch_suppressed"] is True
