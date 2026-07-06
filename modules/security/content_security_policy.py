"""Content-Security-Policy builders and GA4 host allowlists.

GA4 loads gtag.js from Google Tag Manager and posts events to Google
Analytics collect endpoints. Browsers enforce CSP on the document response,
so the public nginx configs must allow these hosts in ``script-src`` (and
``connect-src`` when not using a broad ``https:`` wildcard).

When editing GA4 host constants, keep these nginx files in sync:
  - ``frontend/nginx-prod.conf``
  - ``docker/nginx-https.conf``
"""

from __future__ import annotations

# GA4 / gtag.js (https://developers.google.com/tag-platform/security/guides/csp)
GA4_SCRIPT_SRC_HOSTS: tuple[str, ...] = (
    "https://www.googletagmanager.com",
)

GA4_CONNECT_SRC_HOSTS: tuple[str, ...] = (
    "https://www.google-analytics.com",
    "https://*.google-analytics.com",
    "https://*.analytics.google.com",
    "https://www.googletagmanager.com",
)

GA4_IMG_SRC_HOSTS: tuple[str, ...] = (
    "https://www.google-analytics.com",
    "https://www.googletagmanager.com",
)

# Nginx configs that must include ``GA4_SCRIPT_SRC_HOSTS``.
NGINX_FRONTEND_CSP_FILES: tuple[str, ...] = (
    "frontend/nginx-prod.conf",
    "docker/nginx-https.conf",
)


def _join_hosts(hosts: tuple[str, ...]) -> str:
    return " ".join(hosts)


def frontend_nginx_content_security_policy() -> str:
    """CSP for the public SPA shell (edge nginx + web container)."""
    return (
        "default-src 'self'; "
        f"script-src 'self' 'unsafe-inline' 'unsafe-eval' {_join_hosts(GA4_SCRIPT_SRC_HOSTS)}; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        f"img-src 'self' data: https: blob: {_join_hosts(GA4_IMG_SRC_HOSTS)}; "
        "font-src 'self' data: https://fonts.gstatic.com; "
        f"connect-src 'self' ws: wss: https: {_join_hosts(GA4_CONNECT_SRC_HOSTS)}; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self';"
    )


def development_api_content_security_policy() -> str:
    """Relaxed CSP for local API responses (rarely enforced on JSON)."""
    return (
        "default-src 'self'; "
        f"script-src 'self' 'unsafe-inline' 'unsafe-eval' {_join_hosts(GA4_SCRIPT_SRC_HOSTS)}; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        f"img-src 'self' data: blob: https: {_join_hosts(GA4_IMG_SRC_HOSTS)}; "
        "font-src 'self' data: https://fonts.gstatic.com; "
        f"connect-src 'self' ws: wss: http: https: {_join_hosts(GA4_CONNECT_SRC_HOSTS)}; "
        "frame-ancestors 'self'; "
        "form-action 'self'"
    )


def production_api_content_security_policy() -> str:
    """Production CSP for API-served HTML (e.g. /discover SEO shell)."""
    return (
        "default-src 'self'; "
        f"script-src 'self' 'unsafe-inline' {_join_hosts(GA4_SCRIPT_SRC_HOSTS)}; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        f"img-src 'self' data: blob: https: {_join_hosts(GA4_IMG_SRC_HOSTS)}; "
        "font-src 'self' https://fonts.gstatic.com; "
        f"connect-src 'self' wss: https: {_join_hosts(GA4_CONNECT_SRC_HOSTS)}; "
        "frame-ancestors 'none'; "
        "form-action 'self'; "
        "base-uri 'self'; "
        "upgrade-insecure-requests"
    )
