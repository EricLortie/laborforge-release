"""Unit tests for the OAuth state token (B-4 + B-9 in
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``).

Verifies that:
- The client-visible state token contains only the random_key plus a
  timestamp + HMAC signature — provider_id, ecosystem_id, and agent_id
  never leave the server (B-4).
- The state token is self-verifiable (HMAC + timestamp window) so a
  cache outage doesn't open a window where forged tokens slip through
  the CSRF gate (B-9).
- The two-layer ``_validate_oauth_state`` (signature + cache lookup)
  rejects every well-known failure mode: tamper, expiry, missing
  components, malformed input, cache miss, provider/ecosystem
  mismatch.
"""

from __future__ import annotations

import json
import re
from unittest.mock import MagicMock, patch

import pytest

from modules.services import integration_oauth_service as oauth_svc


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _set_oauth_secret(monkeypatch):
    """Every test in this file gets a deterministic HMAC secret so the
    sign / verify round-trip is stable without depending on operator
    env config."""
    monkeypatch.setenv("INTERNAL_SERVICE_JWT_SECRET", "test-secret-xyz")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_token(random_key: str = "rk-abc") -> str:
    return oauth_svc._build_oauth_state(random_key)


# ---------------------------------------------------------------------------
# Token format (B-4: client state never contains binding context)
# ---------------------------------------------------------------------------


class TestStateTokenFormat:
    def test_token_has_three_dot_separated_parts(self):
        token = _build_token("rk-abc")
        parts = token.split(".")
        assert len(parts) == 3
        random_key, timestamp_str, digest = parts
        assert random_key == "rk-abc"
        assert timestamp_str.isdigit()
        assert re.fullmatch(r"[0-9a-f]{64}", digest)  # sha256 hex

    def test_token_does_not_contain_provider_id_or_ecosystem_id(self):
        """B-4: provider/ecosystem identifiers stay server-side."""
        token = _build_token("rk-abc")
        # The token is opaque hex; check it does not embed obvious
        # binding context that an attacker could read or modify.
        assert "provider" not in token
        assert "ecosystem" not in token
        # Also check it is NOT JSON-shaped (the old, leaky format).
        with pytest.raises(json.JSONDecodeError):
            json.loads(token)

    def test_round_trip_recovers_random_key(self):
        token = _build_token("rk-roundtrip")
        recovered = oauth_svc._parse_oauth_state(token)
        assert recovered == "rk-roundtrip"


# ---------------------------------------------------------------------------
# _parse_oauth_state: structural / TTL / signature checks
# ---------------------------------------------------------------------------


class TestParseOAuthState:
    def test_empty_state_rejected(self):
        with pytest.raises(ValueError, match="required"):
            oauth_svc._parse_oauth_state("")

    def test_non_string_state_rejected(self):
        with pytest.raises(ValueError, match="required"):
            oauth_svc._parse_oauth_state(None)  # type: ignore[arg-type]

    def test_wrong_number_of_parts_rejected(self):
        with pytest.raises(ValueError, match="format"):
            oauth_svc._parse_oauth_state("only.two")
        with pytest.raises(ValueError, match="format"):
            oauth_svc._parse_oauth_state("a.b.c.d")

    def test_missing_random_key_rejected(self):
        with pytest.raises(ValueError, match="missing"):
            oauth_svc._parse_oauth_state(".1234567890.aabb")

    def test_missing_digest_rejected(self):
        with pytest.raises(ValueError, match="missing"):
            oauth_svc._parse_oauth_state("rk-abc.1234567890.")

    def test_malformed_timestamp_rejected(self):
        with pytest.raises(ValueError, match="timestamp"):
            oauth_svc._parse_oauth_state("rk-abc.not-an-int.aabb")

    def test_expired_timestamp_rejected(self):
        """A token older than TTL gets rejected on signature-verify
        path. We build a properly-signed token with a stale timestamp
        so the test isolates the TTL check."""
        # Build a stale signed token by hand using internal helpers.
        import hmac
        import hashlib
        secret = oauth_svc._get_oauth_state_secret()
        stale_ts = 1
        digest = hmac.new(
            secret,
            f"rk-stale.{stale_ts}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        token = f"rk-stale.{stale_ts}.{digest}"
        with pytest.raises(ValueError, match="expired"):
            oauth_svc._parse_oauth_state(token)

    def test_future_timestamp_beyond_skew_rejected(self):
        import hmac
        import hashlib
        from datetime import datetime, timezone

        secret = oauth_svc._get_oauth_state_secret()
        # Beyond the small clock-skew window.
        far_future = int(
            datetime.now(timezone.utc).timestamp()
        ) + oauth_svc._OAUTH_STATE_CLOCK_SKEW_SECONDS + 60
        digest = hmac.new(
            secret,
            f"rk-future.{far_future}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        token = f"rk-future.{far_future}.{digest}"
        with pytest.raises(ValueError, match="expired"):
            oauth_svc._parse_oauth_state(token)

    def test_tampered_signature_rejected(self):
        token = _build_token("rk-abc")
        random_key, timestamp_str, digest = token.split(".")
        # Flip one hex char in the digest.
        tampered_digest = ("0" if digest[0] != "0" else "1") + digest[1:]
        tampered = f"{random_key}.{timestamp_str}.{tampered_digest}"
        with pytest.raises(ValueError, match="signature mismatch"):
            oauth_svc._parse_oauth_state(tampered)

    def test_tampered_random_key_rejected(self):
        """Changing the random_key without re-signing fails verification
        — proves the signature binds (random_key, timestamp) together,
        not just timestamp."""
        token = _build_token("rk-abc")
        _, timestamp_str, digest = token.split(".")
        tampered = f"rk-different.{timestamp_str}.{digest}"
        with pytest.raises(ValueError, match="signature mismatch"):
            oauth_svc._parse_oauth_state(tampered)

    def test_tampered_timestamp_rejected(self):
        """Changing the timestamp without re-signing fails verification."""
        token = _build_token("rk-abc")
        random_key, _, digest = token.split(".")
        # New timestamp that's still inside TTL — so the TTL check
        # would PASS but the signature would not. This isolates the
        # signature check.
        from datetime import datetime, timezone

        new_ts = int(datetime.now(timezone.utc).timestamp()) - 60
        tampered = f"{random_key}.{new_ts}.{digest}"
        with pytest.raises(ValueError, match="signature mismatch"):
            oauth_svc._parse_oauth_state(tampered)

    def test_wrong_secret_rejects_token(self, monkeypatch):
        """A token signed with one secret cannot be verified with
        another — proves the HMAC actually depends on the secret."""
        token = _build_token("rk-abc")
        # Re-bind the secret to a different value.
        monkeypatch.setenv("INTERNAL_SERVICE_JWT_SECRET", "different-secret")
        with pytest.raises(ValueError, match="signature mismatch"):
            oauth_svc._parse_oauth_state(token)


# ---------------------------------------------------------------------------
# _validate_oauth_state: cache-lookup layer
# ---------------------------------------------------------------------------


class TestValidateOAuthState:
    def _patch_cache(
        self,
        *,
        stored=None,
        get_raises=False,
        delete_raises=False,
    ):
        """Patch ``modules.cache_manager.cache_manager`` for the
        ``_validate_oauth_state`` cache calls. Returns the mock so
        callers can inspect ``delete`` invocations."""
        cm = MagicMock()
        cm.build_key.side_effect = lambda namespace, key: f"{namespace}:{key}"
        if get_raises:
            cm.get_json.side_effect = RuntimeError("redis down")
        else:
            cm.get_json.return_value = stored
        if delete_raises:
            cm.delete.side_effect = RuntimeError("delete failed")
        return patch("modules.cache_manager.cache_manager", cm), cm

    def test_success_with_matching_provider_and_ecosystem(self):
        token = _build_token("rk-success")
        patcher, cm = self._patch_cache(
            stored={"p": 42, "e": 7, "a": None, "t": "linear"}
        )
        with patcher:
            oauth_svc._validate_oauth_state(token, provider_id=42, ecosystem_id=7)
        # One-time use: cache delete called after successful match.
        cm.delete.assert_called_once_with("oauth_state:rk-success")

    def test_cache_miss_rejected(self):
        """Cache miss (entry expired, evicted, or never stored) must
        reject — even though the HMAC is valid, the binding context
        is gone."""
        token = _build_token("rk-missing")
        patcher, _ = self._patch_cache(stored=None)
        with patcher:
            with pytest.raises(ValueError, match="expired or invalid"):
                oauth_svc._validate_oauth_state(
                    token, provider_id=42, ecosystem_id=7
                )

    def test_provider_mismatch_rejected(self):
        token = _build_token("rk-mismatch-p")
        patcher, _ = self._patch_cache(
            stored={"p": 42, "e": 7, "a": None, "t": "linear"}
        )
        with patcher:
            with pytest.raises(ValueError, match="provider_id"):
                oauth_svc._validate_oauth_state(
                    token, provider_id=99, ecosystem_id=7
                )

    def test_ecosystem_mismatch_rejected(self):
        token = _build_token("rk-mismatch-e")
        patcher, _ = self._patch_cache(
            stored={"p": 42, "e": 7, "a": None, "t": "linear"}
        )
        with patcher:
            with pytest.raises(ValueError, match="ecosystem_id"):
                oauth_svc._validate_oauth_state(
                    token, provider_id=42, ecosystem_id=99
                )

    def test_cache_get_failure_rejects(self):
        token = _build_token("rk-cache-down")
        patcher, _ = self._patch_cache(get_raises=True)
        with patcher:
            with pytest.raises(ValueError, match="validation failed"):
                oauth_svc._validate_oauth_state(
                    token, provider_id=42, ecosystem_id=7
                )

    def test_cache_delete_failure_does_not_break_success(self):
        token = _build_token("rk-delete-fail")
        patcher, _ = self._patch_cache(
            stored={"p": 42, "e": 7, "a": None, "t": "linear"},
            delete_raises=True,
        )
        with patcher:
            # Should NOT raise — delete failure is best-effort cleanup;
            # the cache entry will expire via TTL anyway.
            oauth_svc._validate_oauth_state(
                token, provider_id=42, ecosystem_id=7
            )

    def test_tampered_token_rejected_before_cache_check(self):
        """Layer 1 (HMAC) runs before Layer 2 (cache lookup). A forged
        token never reaches the cache — defense in depth."""
        token = _build_token("rk-tamper-cache-bypass")
        random_key, timestamp_str, digest = token.split(".")
        tampered_digest = ("0" if digest[0] != "0" else "1") + digest[1:]
        tampered = f"{random_key}.{timestamp_str}.{tampered_digest}"
        patcher, cm = self._patch_cache(
            stored={"p": 42, "e": 7, "a": None, "t": "linear"}
        )
        with patcher:
            with pytest.raises(ValueError, match="signature"):
                oauth_svc._validate_oauth_state(
                    tampered, provider_id=42, ecosystem_id=7
                )
        cm.get_json.assert_not_called()


# ---------------------------------------------------------------------------
# Missing secret is fatal
# ---------------------------------------------------------------------------


class TestSecretMissing:
    def test_build_state_without_secret_raises(self, monkeypatch):
        monkeypatch.delenv("INTERNAL_SERVICE_JWT_SECRET", raising=False)
        with pytest.raises(RuntimeError, match="INTERNAL_SERVICE_JWT_SECRET"):
            oauth_svc._build_oauth_state("rk-abc")

    def test_parse_state_without_secret_raises(self, monkeypatch):
        # Build first with secret present (autouse fixture set it).
        token = _build_token("rk-abc")
        monkeypatch.delenv("INTERNAL_SERVICE_JWT_SECRET", raising=False)
        with pytest.raises(RuntimeError, match="INTERNAL_SERVICE_JWT_SECRET"):
            oauth_svc._parse_oauth_state(token)
