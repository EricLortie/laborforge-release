"""Unit tests for the donation checkout redirect guard (open-redirect fix).

`success_url`/`cancel_url` are where Stripe sends the donor AFTER payment, so a
client-supplied foreign URL is a phishing open-redirect. These cover the
trusted-base resolution + the same-host validation.
"""

from modules.services.donation_checkout_service import (
    _resolve_trusted_base,
    _same_host_redirect,
)


def test_same_host_redirect_accepts_same_host():
    assert (
        _same_host_redirect("https://laborforge.io/donate?status=success", "laborforge.io")
        == "https://laborforge.io/donate?status=success"
    )


def test_same_host_redirect_rejects_foreign_host():
    assert _same_host_redirect("https://evil.com/phish", "laborforge.io") is None


def test_same_host_redirect_rejects_non_http_scheme():
    assert _same_host_redirect("javascript:alert(1)", "laborforge.io") is None
    assert _same_host_redirect("data:text/html,<script>", "laborforge.io") is None


def test_same_host_redirect_none_without_base_or_candidate():
    assert _same_host_redirect("https://laborforge.io/x", "") is None
    assert _same_host_redirect(None, "laborforge.io") is None


def test_resolve_trusted_base_prefers_env_over_spoofed_origin(monkeypatch):
    monkeypatch.setenv("LABORFORGE_PUBLIC_BASE_URL", "https://laborforge.io")
    monkeypatch.delenv("BASE_URL", raising=False)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    # A spoofed foreign Origin must NOT win over the configured platform base.
    assert _resolve_trusted_base("https://evil.com") == "https://laborforge.io"


def test_resolve_trusted_base_allows_trusted_subdomain(monkeypatch):
    monkeypatch.setenv("LABORFORGE_PUBLIC_BASE_URL", "https://laborforge.io")
    monkeypatch.delenv("BASE_URL", raising=False)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    assert (
        _resolve_trusted_base("https://hipster.laborforge.io")
        == "https://hipster.laborforge.io"
    )


def test_resolve_trusted_base_rejects_lookalike_domain(monkeypatch):
    monkeypatch.setenv("LABORFORGE_PUBLIC_BASE_URL", "https://laborforge.io")
    monkeypatch.delenv("BASE_URL", raising=False)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    # "evillaborforge.io" must not be treated as a subdomain of "laborforge.io".
    assert _resolve_trusted_base("https://evillaborforge.io") == "https://laborforge.io"


def test_resolve_trusted_base_dev_fallback_to_origin(monkeypatch):
    monkeypatch.delenv("LABORFORGE_PUBLIC_BASE_URL", raising=False)
    monkeypatch.delenv("BASE_URL", raising=False)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    assert _resolve_trusted_base("https://localhost:3000") == "https://localhost:3000"
