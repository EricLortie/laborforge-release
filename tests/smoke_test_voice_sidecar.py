"""Voice sidecar smoke test — no LLM, no paid provider calls.

Verifies the voice sidecar the way the platform consumes it:

1. ``GET /health`` is reachable and healthy.
2. The auth contract holds: ``POST /tts`` without (or with a garbage)
   bearer token is rejected 401 — i.e. the sidecar cannot be made to
   spend provider credit anonymously.
3. The fail-loud config contract holds: an authenticated request with no
   text is rejected 400 before any provider work (requires
   ``VOICE_SIDECAR_JWT_SECRET`` in the environment; skipped otherwise).

None of the probes reach a paid STT/TTS provider.

Skip semantics: when the sidecar hostname doesn't resolve or refuses
connections, the suite reports SKIP and exits 0 — the ``voice`` compose
profile is optional, and an absent sidecar is a deployment choice, not a
failure. A *reachable but unhealthy* sidecar fails.

Run directly (api container):
    docker exec laborforge-dev-api-1 python tests/smoke_test_voice_sidecar.py
Or via the agential surface:
    lf tools call platform_test_run --param suite=voice_sidecar --param execute=true --param reason="..."
"""
import os
import sys
import time

import httpx

SIDECAR_URL = (os.environ.get("VOICE_SIDECAR_URL") or "http://voice:8088").rstrip("/")
TIMEOUT = 10.0

_results = []


def record(name: str, status: str, detail: str = "") -> None:
    _results.append((name, status, detail))
    pad = f" — {detail}" if detail else ""
    print(f"[{status}] {name}{pad}")


def _connection_failure(exc: Exception) -> bool:
    return isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))


def probe_health(client: httpx.Client) -> bool:
    """Returns False when the sidecar is absent (suite should skip out)."""
    try:
        resp = client.get(f"{SIDECAR_URL}/health")
    except Exception as exc:
        if _connection_failure(exc):
            record(
                "health",
                "SKIP",
                f"sidecar unreachable at {SIDECAR_URL} (voice profile off?): {type(exc).__name__}",
            )
            return False
        record("health", "FAIL", f"unexpected error: {exc}")
        return True
    if resp.status_code == 200 and (resp.json() or {}).get("status") == "healthy":
        record("health", "OK", f"{SIDECAR_URL}/health healthy")
    else:
        record("health", "FAIL", f"status={resp.status_code} body={resp.text[:200]}")
    return True


def probe_auth_contract(client: httpx.Client) -> None:
    """Unauthenticated TTS must be rejected before any provider work."""
    payload = {"text": "smoke", "voice_id": "smoke", "ecosystem_id": 0}
    try:
        no_auth = client.post(f"{SIDECAR_URL}/tts", json=payload)
        bad_auth = client.post(
            f"{SIDECAR_URL}/tts",
            json=payload,
            headers={"Authorization": "Bearer not-a-real-token"},
        )
    except Exception as exc:
        record("auth_contract", "FAIL", f"probe error: {exc}")
        return
    if no_auth.status_code == 401 and bad_auth.status_code == 401:
        record("auth_contract", "OK", "anonymous and garbage tokens rejected 401")
    else:
        record(
            "auth_contract",
            "FAIL",
            f"expected 401/401, got {no_auth.status_code}/{bad_auth.status_code}",
        )


def probe_validation_contract(client: httpx.Client) -> None:
    """Authenticated request with no text must 400 before provider work."""
    secret = os.environ.get("VOICE_SIDECAR_JWT_SECRET")
    if not secret:
        record(
            "validation_contract",
            "SKIP",
            "VOICE_SIDECAR_JWT_SECRET not in this container's environment",
        )
        return
    try:
        import jwt

        token = jwt.encode(
            {"ecosystem_id": 1, "scopes": ["tts"], "exp": int(time.time()) + 60, "iat": int(time.time())},
            secret,
            algorithm="HS256",
        )
        resp = client.post(
            f"{SIDECAR_URL}/tts",
            json={"text": "", "ecosystem_id": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
    except Exception as exc:
        record("validation_contract", "FAIL", f"probe error: {exc}")
        return
    if resp.status_code == 400:
        record("validation_contract", "OK", "empty text rejected 400 (fail-loud, pre-provider)")
    else:
        record("validation_contract", "FAIL", f"expected 400, got {resp.status_code}: {resp.text[:200]}")


def main() -> int:
    print(f"Voice sidecar smoke — target {SIDECAR_URL} (no LLM, no paid provider calls)")
    with httpx.Client(timeout=TIMEOUT) as client:
        reachable = probe_health(client)
        if reachable and not any(s == "FAIL" for _, s, _ in _results):
            probe_auth_contract(client)
            probe_validation_contract(client)

    ok = sum(1 for _, s, _ in _results if s == "OK")
    skipped = sum(1 for _, s, _ in _results if s == "SKIP")
    failed = sum(1 for _, s, _ in _results if s == "FAIL")
    print(f"\nSummary: {ok} ok, {skipped} skipped, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
