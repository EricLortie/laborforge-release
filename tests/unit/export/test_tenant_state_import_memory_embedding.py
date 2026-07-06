"""Unit tests for the memory re-embedding hook in tenant_state_import.

The resolver is module-level so it can be tested without spinning up an
admin DB session or an actual AgentMemory row. The full
``_import_memories`` integration path is covered by the tenant-state
integration suite -- here we pin the policy semantics.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from modules.export.tenant_state_import import (
    MEMORY_EMBEDDING_MODES,
    TenantStateImportError,
    _resolve_memory_embedding,
)


@pytest.fixture
def warnings_list():
    return []


def test_mode_skip_returns_none_regardless_of_source(warnings_list):
    """Skip mode leaves the column NULL no matter what the source had."""
    out = _resolve_memory_embedding(
        text="hello",
        source_embedding=[0.1, 0.2, 0.3],
        mode="skip",
        ecosystem_id=1,
        warnings=warnings_list,
    )
    assert out is None
    assert warnings_list == []


def test_mode_keep_source_returns_source_vector_verbatim(warnings_list):
    source = [0.1, 0.2, 0.3]
    out = _resolve_memory_embedding(
        text="hello",
        source_embedding=source,
        mode="keep_source",
        ecosystem_id=1,
        warnings=warnings_list,
    )
    assert out is source
    assert warnings_list == []


def test_mode_re_embed_calls_get_embedding_with_target_ecosystem(warnings_list):
    """The whole point of re-embed: vector comes from the target stack's config."""
    with patch(
        "modules.utils.get_embedding", return_value=[0.9, 0.8, 0.7]
    ) as get_embedding:
        out = _resolve_memory_embedding(
            text="some memory text",
            source_embedding=[0.1, 0.2, 0.3],   # ignored under re_embed
            mode="re_embed",
            ecosystem_id=42,
            warnings=warnings_list,
        )

    assert out == [0.9, 0.8, 0.7]
    get_embedding.assert_called_once()
    call_kwargs = get_embedding.call_args.kwargs
    assert call_kwargs["ecosystem_id"] == 42
    assert call_kwargs["operation"] == "tenant_state_import"
    # Positional first arg is the text payload.
    assert get_embedding.call_args.args[0] == "some memory text"
    assert warnings_list == []


def test_mode_re_embed_empty_text_returns_none_without_calling_embedding(warnings_list):
    """No text -> no embedding call -> no spurious cost row."""
    with patch("modules.utils.get_embedding") as get_embedding:
        out = _resolve_memory_embedding(
            text="",
            source_embedding=None,
            mode="re_embed",
            ecosystem_id=1,
            warnings=warnings_list,
        )
        whitespace_out = _resolve_memory_embedding(
            text="   ",
            source_embedding=None,
            mode="re_embed",
            ecosystem_id=1,
            warnings=warnings_list,
        )

    assert out is None
    assert whitespace_out is None
    get_embedding.assert_not_called()
    assert warnings_list == []


def test_mode_re_embed_swallows_errors_and_warns(warnings_list):
    """Embedding failures must NOT abort the import; we leave NULL and warn."""
    with patch(
        "modules.utils.get_embedding",
        side_effect=RuntimeError("openrouter timed out"),
    ):
        out = _resolve_memory_embedding(
            text="some memory",
            source_embedding=[0.1, 0.2, 0.3],
            mode="re_embed",
            ecosystem_id=42,
            warnings=warnings_list,
        )

    assert out is None, "failure path must leave embedding NULL"
    assert len(warnings_list) == 1
    msg = warnings_list[0]
    assert "memory re-embed failed" in msg
    assert "openrouter timed out" in msg
    assert "backfill required" in msg


def test_unknown_mode_falls_back_to_source_without_raising(warnings_list):
    """Defense in depth: the public API validates mode, but if a caller
    bypasses it the resolver should not raise."""
    source = [0.1, 0.2, 0.3]
    out = _resolve_memory_embedding(
        text="text",
        source_embedding=source,
        mode="not-a-real-mode",
        ecosystem_id=1,
        warnings=warnings_list,
    )
    assert out is source
    assert warnings_list == []


def test_memory_embedding_modes_constant_lists_supported_values():
    assert set(MEMORY_EMBEDDING_MODES) == {"re_embed", "keep_source", "skip"}


def test_public_api_rejects_unknown_memory_embedding_mode(tmp_path):
    """import_tenant_state should reject an unknown mode at the entrypoint."""
    from modules.export.tenant_state_import import import_tenant_state

    with pytest.raises(TenantStateImportError, match="memory_embedding_mode"):
        import_tenant_state(
            tmp_path / "does-not-exist",
            memory_embedding_mode="bogus",
        )
