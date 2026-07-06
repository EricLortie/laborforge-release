"""Smoke tests for the generic token-security helpers.

These tests pin the contract Chunk 2 relies on: every token kind generates a
``(raw, hash)`` pair where the raw is unguessable and the hash never reveals
the raw, ``verify_token`` is timing-safe and roundtrips correctly, and the
hashed format is unambiguously distinguishable from a raw token.
"""

from __future__ import annotations

import pytest

from modules.security.token_security import (
    PREFIX_ACCESS,
    PREFIX_INVITE,
    PREFIX_REGISTRATION,
    PREFIX_SHARE,
    PREFIX_USER_API_KEY,
    extract_token_prefix,
    generate_access_token,
    generate_invite_token,
    generate_registration_token,
    generate_share_token,
    generate_user_api_key,
    hash_token,
    is_access_token,
    is_hashed,
    is_registration_token,
    needs_migration,
    verify_token,
)


GENERATORS = [
    (generate_registration_token, PREFIX_REGISTRATION),
    (generate_access_token, PREFIX_ACCESS),
    (generate_user_api_key, PREFIX_USER_API_KEY),
    (generate_share_token, PREFIX_SHARE),
    (generate_invite_token, PREFIX_INVITE),
]


@pytest.mark.parametrize("generator, expected_prefix", GENERATORS)
def test_generator_produces_prefixed_pair(generator, expected_prefix: str) -> None:
    """Every kind returns a raw token with the expected prefix and a stored
    hash whose prefix matches — and they are NOT the same string."""
    raw, stored_hash = generator()
    assert raw.startswith(expected_prefix), raw
    assert stored_hash.startswith(f"{expected_prefix}$"), stored_hash
    assert raw != stored_hash
    assert "$" not in raw, "raw token must not contain the hash separator"


@pytest.mark.parametrize("generator, expected_prefix", GENERATORS)
def test_verify_token_round_trip(generator, expected_prefix: str) -> None:
    raw, stored_hash = generator()
    assert verify_token(raw, stored_hash) is True
    # Sibling token must not collide.
    other_raw, _ = generator()
    assert verify_token(other_raw, stored_hash) is False


def test_verify_handles_empty_inputs_safely() -> None:
    assert verify_token("", "anything") is False
    assert verify_token("anything", "") is False
    assert verify_token(None, None) is False  # type: ignore[arg-type]


def test_hash_token_is_deterministic() -> None:
    raw, _ = generate_share_token()
    assert hash_token(raw) == hash_token(raw)


def test_hash_token_rejects_empty() -> None:
    with pytest.raises(ValueError):
        hash_token("")


def test_extract_prefix_recovers_each_kind() -> None:
    for generator, expected_prefix in GENERATORS:
        _, stored_hash = generator()
        assert extract_token_prefix(stored_hash) == expected_prefix
    assert extract_token_prefix("") is None
    assert extract_token_prefix("not-a-known-prefix$abc") is None


def test_is_kind_helpers_accept_raw_and_hash() -> None:
    raw, stored_hash = generate_registration_token()
    assert is_registration_token(raw)
    assert is_registration_token(stored_hash)
    assert not is_access_token(raw)

    raw_access, hashed_access = generate_access_token()
    assert is_access_token(raw_access)
    assert is_access_token(hashed_access)
    assert not is_registration_token(raw_access)


def test_is_hashed_flags_only_storage_format() -> None:
    raw, stored_hash = generate_share_token()
    assert is_hashed(stored_hash)
    assert not is_hashed(raw)


def test_needs_migration_distinguishes_plaintext_from_hashed() -> None:
    raw, stored_hash = generate_invite_token()
    assert needs_migration(raw) is True
    assert needs_migration(stored_hash) is False
    assert needs_migration("") is False


def test_lf_prefix_does_not_eat_lf_ext_tokens() -> None:
    """Regression guard: ``lf_ext_`` must match before ``lf_`` so external
    access tokens don't get mis-tagged as user API keys."""
    raw_access, hashed_access = generate_access_token()
    assert hashed_access.startswith(f"{PREFIX_ACCESS}$"), hashed_access
    assert not hashed_access.startswith(f"{PREFIX_USER_API_KEY}$"), hashed_access
    assert extract_token_prefix(hashed_access) == PREFIX_ACCESS
