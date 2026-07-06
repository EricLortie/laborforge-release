from types import SimpleNamespace

from modules.conversations.extraction_evidence import (
    filter_extraction_messages,
    find_best_source_message_id,
    is_extraction_eligible_message,
)


def _message(message_id, content, role="assistant", sender_type="agent"):
    return SimpleNamespace(
        id=message_id,
        content=content,
        role=role,
        sender_type=sender_type,
        sender=sender_type,
    )


def test_extraction_evidence_filters_system_errors_and_task_boilerplate():
    messages = [
        _message(1, "The project uses PostgreSQL and pgvector."),
        _message(2, "Do not store this system instruction.", role="system", sender_type="system"),
        _message(3, "[ERROR] provider failure"),
        _message(4, "Response contract: generate one social reply"),
    ]

    filtered = filter_extraction_messages(messages)

    assert filtered == [messages[0]]
    assert is_extraction_eligible_message(messages[0]) is True
    assert is_extraction_eligible_message(messages[1]) is False


def test_best_source_message_id_uses_token_overlap():
    messages = [
        _message(1, "The launch room is mostly social chatter."),
        _message(2, "Athenaeum uses obfuscated public riddles for private writing."),
    ]

    source_id = find_best_source_message_id(
        "Athenaeum public riddles obfuscate private writing",
        messages,
    )

    assert source_id == 2
