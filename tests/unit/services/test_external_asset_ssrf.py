"""SSRF-hardening tests for ExternalAssetService's host guard.

Mirrors tests/unit/services/test_url_metadata_ssrf.py. Covers the gaps the old
string-prefix blocklist missed: cloud metadata (169.254/16), the full Docker
range (172.16/12 beyond .16.0.0), IPv6 loopback, and internal hostnames — plus
the async resolve check used as the redirect / DNS-rebinding backstop.

The platform hotlink denylist (YouTube, Twitter/X, …) serves a *different*
purpose and is exercised by test_external_asset_service.py; one test here
asserts the SSRF guard and that denylist coexist.
"""

from unittest.mock import MagicMock

import pytest

from modules.services.external_asset_service import ExternalAssetService


@pytest.fixture
def svc():
    # The host guard never touches the DB; a bare mock suffices.
    return ExternalAssetService(MagicMock(), ecosystem_id=1)


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/",
        "http://169.254.169.254/computeMetadata/v1/instance/service-accounts/default/token",
        "http://172.17.0.1/",
        "http://172.20.0.5/",
        "http://172.31.255.255/",
        "http://[::1]/",
        "http://0.0.0.0/",
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://192.168.1.1/",
    ],
)
def test_is_blocked_domain_rejects_internal_ip_literals(svc, url):
    assert svc._is_blocked_domain(url) is True


@pytest.mark.parametrize("host", ["localhost", "metadata.google.internal", "metadata"])
def test_is_blocked_domain_rejects_internal_hostnames(svc, host):
    assert svc._is_blocked_domain(f"http://{host}/image.png") is True


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/image.png",
        "https://cdn.example.com/image.png",
        "http://8.8.8.8/image.png",
    ],
)
def test_is_blocked_domain_allows_public(svc, url):
    assert svc._is_blocked_domain(url) is False


@pytest.mark.parametrize(
    "url",
    [
        "https://youtube.com/thumbnail.jpg",
        "https://www.youtube.com/thumbnail.jpg",
        "https://twitter.com/image.png",
        "https://x.com/image.png",
    ],
)
def test_is_blocked_domain_still_blocks_platforms(svc, url):
    """The hotlink denylist must survive alongside the new SSRF guard."""
    assert svc._is_blocked_domain(url) is True


@pytest.mark.asyncio
async def test_host_is_public_ip_literals(svc):
    assert await svc._host_is_public("169.254.169.254") is False
    assert await svc._host_is_public("172.17.0.1") is False
    assert await svc._host_is_public("127.0.0.1") is False
    assert await svc._host_is_public("[::1]") is False
    assert await svc._host_is_public("8.8.8.8") is True


@pytest.mark.asyncio
async def test_host_is_public_internal_hostnames(svc):
    # localhost resolves to loopback; metadata.google.internal is denylisted.
    # Neither needs external DNS, so these are reliable in CI.
    assert await svc._host_is_public("localhost") is False
    assert await svc._host_is_public("metadata.google.internal") is False
