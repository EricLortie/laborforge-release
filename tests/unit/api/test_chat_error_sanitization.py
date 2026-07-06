from pathlib import Path

from modules.api.conversations import _build_safe_error_message
from modules.api.public import _build_safe_public_error

_PUBLIC_API_SRC_FILES = (
    "modules/api/public/utils.py",
    "modules/api/public/status.py",
    "modules/api/public/discovery.py",
    "modules/api/public/content.py",
    "modules/api/public/activity.py",
    "modules/api/public/chat.py",
    "modules/api/public/catalogs.py",
    "modules/api/public/router.py",
)


def test_build_safe_error_message_includes_reference() -> None:
    msg = _build_safe_error_message("Request failed. Please try again.", "abc123def456")
    assert msg == "Request failed. Please try again. (ref: abc123def456)"


def test_build_safe_public_error_includes_reference() -> None:
    msg = _build_safe_public_error("Diagnostics unavailable", "abcdef123456")
    assert msg == "Diagnostics unavailable (ref: abcdef123456)"


def test_no_raw_exception_payloads_in_chat_stream_handlers() -> None:
    """
    Ensure chat/streaming endpoints don't expose raw exception messages to users.

    Note: Diagnostic endpoints intentionally expose truncated error info ([:100])
    for admin visibility, which is excluded from this check.
    """
    conversations_src = Path("modules/api/conversations.py").read_text(encoding="utf-8")
    public_src = "\n".join(Path(p).read_text(encoding="utf-8") for p in _PUBLIC_API_SRC_FILES)

    # Check conversations.py for raw exceptions
    assert '"error": str(e)' not in conversations_src
    assert "detail=str(e)" not in conversations_src
    assert "HTTPException(status_code=500, detail=str(e))" not in conversations_src

    # For public endpoints, check for dangerous patterns but allow truncated
    # diagnostic errors like `{"error": str(e)[:100]}` which are admin-facing
    # and intentionally provide limited error visibility
    assert "detail=str(e)" not in public_src
    assert "HTTPException(status_code=500, detail=str(e))" not in public_src

    # Check for raw (non-truncated) exception exposure in public endpoints
    # Truncated versions like str(e)[:100] are OK for diagnostics
    raw_error_pattern = '"error": str(e)}'  # Without truncation
    assert raw_error_pattern not in public_src, "Raw exception exposed without truncation"
