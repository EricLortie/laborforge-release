"""Unit tests for the Phase 2 HTTP egress (call_webhook) tool.

Two big concerns:
  - SSRF protection (cloud metadata, private IPs, loopback).
  - Response handling (size cap, text vs binary, error classification).

httpx is mocked at the AsyncClient level so no real network. The DNS
lookup in the SSRF check is mocked via a monkey-patched `getaddrinfo`.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from modules.comms import http_egress
from modules.comms.http_egress import (
    DEFAULT_RESPONSE_SIZE_CAP,
    HTTPEgressResult,
    HTTPEgressViolation,
    _build_auth_headers,
    _host_matches_allowlist,
    call_webhook,
    validate_egress_url,
)


# ============================================================================
# DNS-mock helper — every test that calls validate_egress_url needs this
# ============================================================================


def _patch_getaddrinfo(monkeypatch, host_to_ip: Dict[str, str]):
    """Stub getaddrinfo to return a fixed IP for known hosts; raise for others."""
    def fake_getaddrinfo(host, *args, **kwargs):
        if host in host_to_ip:
            return [(0, 0, 0, "", (host_to_ip[host], 0))]
        import socket as real_socket
        raise real_socket.gaierror(f"unknown host {host}")
    monkeypatch.setattr("modules.comms.http_egress.socket.getaddrinfo", fake_getaddrinfo)


# ============================================================================
# SSRF protection
# ============================================================================


def test_validate_url_passes_for_public_host(monkeypatch):
    _patch_getaddrinfo(monkeypatch, {"api.example.com": "8.8.8.42"})
    result = validate_egress_url("https://api.example.com/foo")
    assert result == "https://api.example.com/foo"


@pytest.mark.parametrize("scheme", ["ftp", "file", "gopher", "javascript"])
def test_validate_url_refuses_non_http_schemes(scheme, monkeypatch):
    _patch_getaddrinfo(monkeypatch, {"example.com": "8.8.8.1"})
    with pytest.raises(HTTPEgressViolation, match="scheme"):
        validate_egress_url(f"{scheme}://example.com/")


def test_validate_url_refuses_empty():
    with pytest.raises(HTTPEgressViolation, match="empty"):
        validate_egress_url("")


def test_validate_url_refuses_missing_hostname():
    with pytest.raises(HTTPEgressViolation, match="no hostname"):
        validate_egress_url("https:///path-only")


@pytest.mark.parametrize("metadata_host", [
    "169.254.169.254",
    "metadata.google.internal",
    "metadata.goog",
])
def test_validate_url_refuses_cloud_metadata_hosts(metadata_host, monkeypatch):
    _patch_getaddrinfo(monkeypatch, {metadata_host: "8.8.8.99"})
    with pytest.raises(HTTPEgressViolation, match="metadata"):
        validate_egress_url(f"http://{metadata_host}/latest/meta-data")


@pytest.mark.parametrize("private_ip", [
    "10.0.0.1",         # RFC 1918
    "172.16.0.1",       # RFC 1918
    "192.168.1.1",      # RFC 1918
    "127.0.0.1",        # loopback
    "169.254.169.254",  # link-local + cloud metadata
    "0.0.0.0",          # unspecified
    "224.0.0.1",        # multicast
])
def test_validate_url_refuses_dns_resolves_to_private(private_ip, monkeypatch):
    """Catches the 'public-looking domain points at private IP' SSRF trick."""
    _patch_getaddrinfo(monkeypatch, {"sneaky.example.com": private_ip})
    with pytest.raises(HTTPEgressViolation, match="non-public"):
        validate_egress_url("https://sneaky.example.com/secrets")


def test_validate_url_refuses_unresolvable_host(monkeypatch):
    """A bogus host should be refused, not crash. Better than a fail-
    open default that lets agents probe DNS."""
    _patch_getaddrinfo(monkeypatch, {})
    with pytest.raises(HTTPEgressViolation, match="did not resolve"):
        validate_egress_url("https://nonexistent.invalid/")


# ============================================================================
# Tenant allowlist
# ============================================================================


def test_allowlist_exact_match_passes(monkeypatch):
    _patch_getaddrinfo(monkeypatch, {"api.example.com": "8.8.8.1"})
    validate_egress_url(
        "https://api.example.com/x",
        allowlist=["api.example.com"],
    )


def test_allowlist_subdomain_wildcard(monkeypatch):
    """Leading dot means 'any subdomain of'."""
    _patch_getaddrinfo(monkeypatch, {"api.example.com": "8.8.8.1"})
    validate_egress_url(
        "https://api.example.com/x",
        allowlist=[".example.com"],
    )


def test_allowlist_apex_with_subdomain_pattern(monkeypatch):
    """``.example.com`` should match the apex too."""
    _patch_getaddrinfo(monkeypatch, {"example.com": "8.8.8.1"})
    validate_egress_url(
        "https://example.com/x",
        allowlist=[".example.com"],
    )


def test_allowlist_refuses_unmatched_host(monkeypatch):
    _patch_getaddrinfo(monkeypatch, {"other.com": "8.8.8.2"})
    with pytest.raises(HTTPEgressViolation, match="allowlist"):
        validate_egress_url(
            "https://other.com/x",
            allowlist=["api.example.com"],
        )


def test_allowlist_empty_is_permissive(monkeypatch):
    """Empty / None allowlist means no restriction — relies on SSRF."""
    _patch_getaddrinfo(monkeypatch, {"anywhere.com": "8.8.8.3"})
    validate_egress_url("https://anywhere.com/", allowlist=None)
    validate_egress_url("https://anywhere.com/", allowlist=[])


def test_host_matches_allowlist_helper():
    assert _host_matches_allowlist("api.example.com", ["api.example.com"]) is True
    assert _host_matches_allowlist("api.example.com", [".example.com"]) is True
    assert _host_matches_allowlist("evil.com", ["api.example.com"]) is False
    assert _host_matches_allowlist("api.example.com", ["api.example.org"]) is False
    # Strip + case-insensitive
    assert _host_matches_allowlist("API.EXAMPLE.COM", [" api.example.com "]) is True


# ============================================================================
# Auth header construction
# ============================================================================


def test_auth_none_returns_no_headers():
    assert _build_auth_headers("none", None, None) == {}


def test_auth_bearer_formats_token():
    h = _build_auth_headers("bearer", "tok123", None)
    assert h == {"Authorization": "Bearer tok123"}


def test_auth_basic_with_already_encoded():
    """A pre-base64-encoded value is passed through unchanged."""
    encoded = "dXNlcjpwYXNz"  # "user:pass"
    h = _build_auth_headers("basic", encoded, None)
    assert h["Authorization"] == f"Basic {encoded}"


def test_auth_basic_with_raw_user_pass_encodes():
    h = _build_auth_headers("basic", "user:pass", None)
    import base64
    expected = base64.b64encode(b"user:pass").decode()
    assert h["Authorization"] == f"Basic {expected}"


def test_auth_header_uses_specified_header_name():
    h = _build_auth_headers("header", "secret123", "X-API-Key")
    assert h == {"X-API-Key": "secret123"}


def test_auth_header_requires_header_name():
    with pytest.raises(ValueError, match="header_name"):
        _build_auth_headers("header", "secret", None)


def test_auth_unknown_scheme_raises():
    with pytest.raises(ValueError, match="unknown auth scheme"):
        _build_auth_headers("totally-fake", "x", None)


def test_auth_requires_secret_when_scheme_set():
    with pytest.raises(ValueError, match="requires a secret"):
        _build_auth_headers("bearer", None, None)


# ============================================================================
# call_webhook — happy paths
# ============================================================================


def _mock_response(status: int, body: bytes = b"", headers: Optional[Dict[str, str]] = None):
    request = httpx.Request("GET", "https://api.example.com/x")
    return httpx.Response(
        status_code=status,
        content=body,
        headers=headers or {"Content-Type": "application/json"},
        request=request,
    )


@pytest.mark.asyncio
async def test_call_webhook_returns_decoded_text_body(monkeypatch):
    _patch_getaddrinfo(monkeypatch, {"api.example.com": "8.8.8.42"})
    fake = _mock_response(200, b'{"ok": true}', {"Content-Type": "application/json"})
    with patch("modules.comms.http_egress.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.request = AsyncMock(return_value=fake)

        result = await call_webhook(url="https://api.example.com/x", method="GET")

    assert result.success is True
    assert result.status_code == 200
    assert result.body == '{"ok": true}'
    assert result.binary_body_size is None


@pytest.mark.asyncio
async def test_call_webhook_handles_binary_response_via_size(monkeypatch):
    _patch_getaddrinfo(monkeypatch, {"img.example.com": "8.8.8.42"})
    fake = _mock_response(200, b"\x89PNG\r\n\x1a\n" * 100,
                          {"Content-Type": "image/png"})
    with patch("modules.comms.http_egress.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.request = AsyncMock(return_value=fake)

        result = await call_webhook(url="https://img.example.com/x")

    assert result.success is True
    # Binary content: body is None, size is reported.
    assert result.body is None
    assert result.binary_body_size == 800


@pytest.mark.asyncio
async def test_call_webhook_post_with_dict_body_sends_json(monkeypatch):
    _patch_getaddrinfo(monkeypatch, {"api.example.com": "8.8.8.42"})
    fake = _mock_response(201, b"{}")
    with patch("modules.comms.http_egress.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.request = AsyncMock(return_value=fake)

        await call_webhook(
            url="https://api.example.com/x",
            method="POST",
            body={"name": "Eric", "count": 3},
        )

    call_args = client_inst.request.call_args
    assert call_args.kwargs["json"] == {"name": "Eric", "count": 3}


# ============================================================================
# call_webhook — failure paths
# ============================================================================


@pytest.mark.asyncio
async def test_call_webhook_refuses_disallowed_method():
    """Methods we don't permit (CONNECT, TRACE) are refused before any
    SSRF check or network call."""
    result = await call_webhook(url="https://api.example.com/x", method="CONNECT")
    assert result.success is False
    assert result.error_kind == "permanent"
    assert "CONNECT" in result.error_message


@pytest.mark.asyncio
async def test_call_webhook_refuses_ssrf_violation_without_calling_network(monkeypatch):
    """SSRF refusals never make a network call — no httpx mock needed."""
    _patch_getaddrinfo(monkeypatch, {"sneaky.example.com": "10.0.0.1"})
    # No httpx patch — if the check fails to short-circuit, the test
    # would hit the real network and probably fail/hang differently.
    result = await call_webhook(url="https://sneaky.example.com/")
    assert result.success is False
    assert result.error_kind == "ssrf"
    assert "non-public" in result.error_message


@pytest.mark.asyncio
async def test_call_webhook_response_size_cap_truncates_with_error(monkeypatch):
    _patch_getaddrinfo(monkeypatch, {"api.example.com": "8.8.8.42"})
    huge_body = b"x" * (DEFAULT_RESPONSE_SIZE_CAP + 100)
    fake = _mock_response(200, huge_body, {"Content-Type": "text/plain"})
    with patch("modules.comms.http_egress.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.request = AsyncMock(return_value=fake)

        result = await call_webhook(
            url="https://api.example.com/x",
            response_size_cap=DEFAULT_RESPONSE_SIZE_CAP,
        )

    assert result.success is False
    assert result.error_kind == "permanent"
    assert "exceeded cap" in result.error_message


@pytest.mark.asyncio
async def test_call_webhook_5xx_classifies_transient(monkeypatch):
    _patch_getaddrinfo(monkeypatch, {"api.example.com": "8.8.8.42"})
    fake = _mock_response(503, b"Service Unavailable")
    with patch("modules.comms.http_egress.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.request = AsyncMock(return_value=fake)

        result = await call_webhook(url="https://api.example.com/x")
    assert result.success is False
    assert result.error_kind == "transient"
    assert result.status_code == 503


@pytest.mark.asyncio
async def test_call_webhook_429_classifies_rate_limit(monkeypatch):
    _patch_getaddrinfo(monkeypatch, {"api.example.com": "8.8.8.42"})
    fake = _mock_response(429, b"slow down")
    with patch("modules.comms.http_egress.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.request = AsyncMock(return_value=fake)

        result = await call_webhook(url="https://api.example.com/x")
    assert result.error_kind == "rate_limit"


@pytest.mark.asyncio
async def test_call_webhook_4xx_classifies_permanent(monkeypatch):
    _patch_getaddrinfo(monkeypatch, {"api.example.com": "8.8.8.42"})
    fake = _mock_response(404, b"not found")
    with patch("modules.comms.http_egress.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.request = AsyncMock(return_value=fake)

        result = await call_webhook(url="https://api.example.com/x")
    assert result.error_kind == "permanent"


@pytest.mark.asyncio
async def test_call_webhook_timeout_classifies_transient(monkeypatch):
    _patch_getaddrinfo(monkeypatch, {"api.example.com": "8.8.8.42"})
    with patch("modules.comms.http_egress.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.request = AsyncMock(side_effect=httpx.TimeoutException("slow"))

        result = await call_webhook(url="https://api.example.com/x", timeout_s=1.0)
    assert result.success is False
    assert result.error_kind == "transient"
    assert "timed out" in result.error_message
