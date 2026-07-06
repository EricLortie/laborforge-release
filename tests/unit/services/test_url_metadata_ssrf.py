"""SSRF-hardening tests for URLMetadataService's host guard.

Covers the gaps the old string-prefix blocklist missed: cloud metadata
(169.254/16), Docker ranges (172.16/12 beyond .16.0.0), IPv6 loopback, and
internal hostnames — plus the async resolve check used as the redirect /
DNS-rebinding backstop.
"""

import pytest

from modules.services.url_metadata_service import URLMetadataService


@pytest.fixture
def svc():
    return URLMetadataService(redis_client=None)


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
    assert svc._is_blocked_domain(f"http://{host}/path") is True


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/x",
        "https://ko-fi.com/laborforge",
        "http://8.8.8.8/",
    ],
)
def test_is_blocked_domain_allows_public(svc, url):
    assert svc._is_blocked_domain(url) is False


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
