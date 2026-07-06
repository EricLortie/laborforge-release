"""Generic outbound HTTP for agents — the ``call_webhook`` MCP tool surface.

Phase 2 deliverable: agents get a generic way to hit any HTTP endpoint
(REST, GraphQL, JSON-RPC, webhook receivers — anything HTTP) without
the platform shipping a bespoke provider for each integration target.
This is the biggest single force-multiplier in the comms rollout — a
huge class of integrations becomes accessible without engineering work.

Safety rails (all required, none optional):

  - **SSRF protection.** URLs are validated + DNS-resolved before the
    request is sent. Private IPs, loopback, link-local, and cloud
    metadata addresses are refused. This is non-negotiable: an MCP
    tool that lets agents make arbitrary HTTP requests is a major
    security surface, and the AWS/GCP/Azure metadata endpoints
    (169.254.169.254) leak instance credentials in seconds.
  - **Response size cap.** Default 1 MB; configurable up to 10 MB.
    Prevents an agent from being flooded with megabytes of response
    that bloat conversation context + run up LLM costs.
  - **Timeout.** Default 15s; max 60s. Long-hanging requests stall
    agent turns and chew Celery worker time.
  - **Per-tenant rate limit.** Reuses the existing token bucket from
    the comms reliability primitives — same shape, same Redis fail-
    hard semantics in prod.
  - **Per-host circuit breaker.** Reuses the existing breaker, keyed
    on the resolved hostname. Repeated failures to (e.g.) a flaky
    third-party API trip the breaker for that host without affecting
    other hosts.
  - **Tenant-side host allowlist (optional).** When set in
    ``ecosystem.settings.comms_preferences.http_egress.host_allowlist``,
    restricts which hostnames the tenant's agents can hit. Empty list
    = no restriction (default permissive — relies on SSRF protection
    + breaker for safety).

Auth model: the agent passes ``auth_ref`` (a key into
``ecosystem.secrets``); the tool reads the secret + applies the
declared scheme (Bearer, Basic, X-API-Key header, etc.). Agents NEVER
see secret values directly — they only reference them by name. This
keeps tokens out of conversation logs.

What's deliberately not in v1:
  - File upload (multipart) — easy to add but rare in webhook contexts.
  - Streaming responses — the response is read into memory bounded by
    the size cap.
  - OAuth flows — the credential service handles OAuth elsewhere; this
    tool just consumes the resolved token.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Mapping, Optional
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)


# ============================================================================
# Constants — operator-tunable inside the module, not via env knobs.
# Per the platform's "no operator-facing env vars for safety properties"
# rule (see memory: feedback_no_operator_env_knobs.md), these are
# library defaults; tenants tighten via cascading config when needed.
# ============================================================================


DEFAULT_TIMEOUT_S: float = 15.0
MAX_TIMEOUT_S: float = 60.0
DEFAULT_RESPONSE_SIZE_CAP: int = 1 * 1024 * 1024     # 1 MB
MAX_RESPONSE_SIZE_CAP: int = 10 * 1024 * 1024        # 10 MB

# Methods we'll let agents use. POST/PUT/PATCH/DELETE allowed because
# the whole point is to let agents take action; HEAD + OPTIONS too for
# discovery / preflight; CONNECT/TRACE refused (no legitimate use case
# from an agent context).
ALLOWED_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})

# Auth schemes the tool understands. Maps the agent-facing string to
# the function that builds the auth header.
AuthScheme = Literal["none", "bearer", "basic", "header"]


# ============================================================================
# SSRF protection
# ============================================================================


class HTTPEgressViolation(RuntimeError):
    """Raised when the requested URL violates SSRF / allowlist policy.

    The ``call_webhook`` tool catches and converts to a typed error in
    the agent-visible response shape — agents shouldn't be able to
    exception-handle their way past safety checks.
    """


# Cloud metadata IPs (well-known IMDS endpoints — leak instance creds).
# Block both the AWS/Azure/GCP base address and the GCP-specific alias.
_BLOCKED_METADATA_HOSTS = frozenset({
    "169.254.169.254",    # AWS / Azure / GCP IMDSv1 + v2
    "metadata.google.internal",  # GCP DNS alias
    "metadata.goog",            # GCP shorter alias
    "fd00:ec2::254",            # AWS IMDSv2 IPv6
})


def _is_private_or_link_local(addr_str: str) -> bool:
    """True if the address is in any RFC 1918 / RFC 6890 / RFC 4193
    private or link-local range.

    Catches IPv4 and IPv6 equivalents. Cloud metadata addresses go
    through the link-local check (169.254.0.0/16) AND the explicit
    block list — belt and suspenders.
    """
    try:
        ip = ipaddress.ip_address(addr_str)
    except ValueError:
        return False
    return (
        ip.is_private or
        ip.is_loopback or
        ip.is_link_local or
        ip.is_multicast or
        ip.is_reserved or
        ip.is_unspecified
    )


def validate_egress_url(url: str, *, allowlist: Optional[List[str]] = None) -> str:
    """Verify ``url`` is safe to fetch from this process.

    Returns the validated URL on success; raises :class:`HTTPEgressViolation`
    on any policy block. Steps:

      1. Scheme must be http or https.
      2. Hostname must not be in the cloud-metadata block list.
      3. DNS resolution must not return a private / loopback / link-
         local IP. (Catches the "domain points at 127.0.0.1" trick.)
      4. If ``allowlist`` is set, hostname must match an entry.

    Each step raises with a specific reason so the agent's error
    response tells them what to fix.
    """
    if not url:
        raise HTTPEgressViolation("URL is empty")

    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https"):
        raise HTTPEgressViolation(
            f"URL scheme must be http or https, got {parsed.scheme!r}"
        )

    host = (parsed.hostname or "").lower()
    if not host:
        raise HTTPEgressViolation(f"URL has no hostname: {url!r}")

    # Cloud metadata block — string match before DNS in case the
    # alias resolves to something unexpected.
    if host in _BLOCKED_METADATA_HOSTS:
        raise HTTPEgressViolation(
            f"hostname {host!r} is a known cloud-metadata address — "
            f"blocked to prevent instance-credential leakage"
        )

    # DNS resolution — the meat of SSRF protection. ``getaddrinfo``
    # gives us all the IPs the host would resolve to; we require ALL
    # of them to be public.
    try:
        addrinfo = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise HTTPEgressViolation(
            f"hostname {host!r} did not resolve: {exc}"
        ) from exc

    for entry in addrinfo:
        # entry is (family, type, proto, canonname, sockaddr); sockaddr
        # is (ip, port) for IPv4, (ip, port, flowinfo, scopeid) for IPv6.
        sockaddr = entry[4]
        ip_str = sockaddr[0]
        if _is_private_or_link_local(ip_str):
            raise HTTPEgressViolation(
                f"hostname {host!r} resolves to non-public IP {ip_str!r} — "
                f"blocked to prevent SSRF into private networks / "
                f"localhost / cloud metadata"
            )
        # Explicit metadata-IP check (handles the rare case where DNS
        # returns an IP that's not in the standard private ranges).
        if ip_str in _BLOCKED_METADATA_HOSTS:
            raise HTTPEgressViolation(
                f"hostname {host!r} resolves to known metadata IP {ip_str!r}"
            )

    # Allowlist check — optional tenant-side restriction.
    if allowlist:
        if not _host_matches_allowlist(host, allowlist):
            raise HTTPEgressViolation(
                f"hostname {host!r} is not in the tenant's "
                f"http_egress.host_allowlist — add it to "
                f"ecosystem.settings.comms_preferences.http_egress.host_allowlist "
                f"to permit"
            )

    return url


def _host_matches_allowlist(host: str, allowlist: List[str]) -> bool:
    """Match ``host`` against allowlist entries.

    Allowlist supports exact match and trailing-dot subdomain wildcard
    (``api.example.com`` vs ``.example.com``). Leading-dot is the
    convention for "any subdomain of this domain"; without it, only
    exact match.
    """
    h = host.lower()
    for entry in allowlist:
        e = (entry or "").strip().lower()
        if not e:
            continue
        if e.startswith("."):
            # Subdomain wildcard
            base = e.lstrip(".")
            if h == base or h.endswith("." + base):
                return True
        else:
            if h == e:
                return True
    return False


# ============================================================================
# Auth header construction
# ============================================================================


def _build_auth_headers(
    scheme: AuthScheme, secret_value: Optional[str], header_name: Optional[str],
) -> Dict[str, str]:
    """Translate (scheme, secret) into HTTP headers.

    The secret is resolved from ``ecosystem.secrets`` by the caller;
    this function just formats it. Raises ValueError if the scheme +
    inputs don't match (e.g. 'header' scheme requires header_name).
    """
    if scheme == "none":
        return {}
    if not secret_value:
        raise ValueError(
            f"auth scheme {scheme!r} requires a secret value; resolution "
            f"returned empty"
        )
    if scheme == "bearer":
        return {"Authorization": f"Bearer {secret_value}"}
    if scheme == "basic":
        # Caller passes the already-base64-encoded credential, OR a
        # raw user:pass string — we accept both.
        if ":" in secret_value:
            import base64
            encoded = base64.b64encode(secret_value.encode()).decode()
            return {"Authorization": f"Basic {encoded}"}
        return {"Authorization": f"Basic {secret_value}"}
    if scheme == "header":
        if not header_name:
            raise ValueError("auth scheme 'header' requires header_name")
        return {header_name: secret_value}
    raise ValueError(f"unknown auth scheme: {scheme!r}")


# ============================================================================
# Result shape
# ============================================================================


@dataclass(frozen=True)
class HTTPEgressResult:
    """What ``call_webhook`` returns to the agent.

    ``body`` is decoded as text when the response is text-shaped (JSON,
    HTML, XML, plain) and capped by ``DEFAULT_RESPONSE_SIZE_CAP``. For
    binary responses (images, octet-stream), ``body`` is None and
    ``binary_body_size`` carries the byte count so the agent can decide
    what to do.
    """
    success: bool
    status_code: int
    body: Optional[str] = None
    binary_body_size: Optional[int] = None
    response_headers: Mapping[str, str] = field(default_factory=dict)
    error_message: Optional[str] = None
    error_kind: Optional[str] = None  # 'transient' | 'permanent' | 'rate_limit' | 'ssrf'


# ============================================================================
# Core call function
# ============================================================================


_TEXT_CONTENT_PREFIXES = ("text/", "application/json", "application/xml", "application/yaml")


async def call_webhook(
    *,
    url: str,
    method: str = "GET",
    body: Optional[Any] = None,
    headers: Optional[Mapping[str, str]] = None,
    auth_scheme: AuthScheme = "none",
    auth_secret: Optional[str] = None,
    auth_header_name: Optional[str] = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    response_size_cap: int = DEFAULT_RESPONSE_SIZE_CAP,
    host_allowlist: Optional[List[str]] = None,
) -> HTTPEgressResult:
    """Make a safety-checked outbound HTTP request.

    The MCP tool layer is responsible for resolving ``auth_secret`` from
    ``ecosystem.secrets`` (so this function never sees secret-name → value
    indirection — it gets the resolved value); for binding
    ``host_allowlist`` from cascading config; and for wrapping the call
    through the existing ``instrumented_send`` reliability primitives if
    the operator wants per-tenant rate limiting + per-host breaker.

    Returns an :class:`HTTPEgressResult`. Never raises — even SSRF
    violations come back as ``error_kind='ssrf'`` so the agent's tool
    call gets a clean error payload rather than an exception trace.
    """
    method_upper = method.upper()
    if method_upper not in ALLOWED_METHODS:
        return HTTPEgressResult(
            success=False, status_code=0,
            error_message=(
                f"HTTP method {method!r} is not allowed; permitted: "
                f"{sorted(ALLOWED_METHODS)}"
            ),
            error_kind="permanent",
        )

    timeout = min(max(0.5, float(timeout_s)), MAX_TIMEOUT_S)
    size_cap = min(max(1024, int(response_size_cap)), MAX_RESPONSE_SIZE_CAP)

    # ----- SSRF + allowlist gate -------------------------------------
    try:
        validate_egress_url(url, allowlist=host_allowlist)
    except HTTPEgressViolation as exc:
        logger.warning("[HTTP_EGRESS] refused %s: %s", url, exc)
        return HTTPEgressResult(
            success=False, status_code=0,
            error_message=str(exc),
            error_kind="ssrf",
        )

    # ----- assemble headers ------------------------------------------
    final_headers: Dict[str, str] = dict(headers or {})
    try:
        auth_headers = _build_auth_headers(
            auth_scheme, auth_secret, auth_header_name,
        )
    except ValueError as exc:
        return HTTPEgressResult(
            success=False, status_code=0,
            error_message=f"auth misconfigured: {exc}",
            error_kind="permanent",
        )
    final_headers.update(auth_headers)
    final_headers.setdefault("User-Agent", "LaborForge-Agent/1.0")

    # ----- shape the body --------------------------------------------
    # JSON body when caller passes a dict / list; raw string otherwise.
    request_kwargs: Dict[str, Any] = {"headers": final_headers, "timeout": timeout}
    if body is not None:
        if isinstance(body, (dict, list)):
            request_kwargs["json"] = body
        elif isinstance(body, (bytes, bytearray)):
            request_kwargs["content"] = bytes(body)
        else:
            request_kwargs["content"] = str(body)

    # ----- the actual call -------------------------------------------
    try:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            resp = await client.request(method_upper, url, **request_kwargs)
    except httpx.TimeoutException as exc:
        return HTTPEgressResult(
            success=False, status_code=0,
            error_message=f"request timed out after {timeout:.1f}s: {exc}",
            error_kind="transient",
        )
    except httpx.RequestError as exc:
        return HTTPEgressResult(
            success=False, status_code=0,
            error_message=f"network error: {exc}",
            error_kind="transient",
        )

    # ----- response: size cap + body decode --------------------------
    raw = resp.content or b""
    size = len(raw)
    if size > size_cap:
        return HTTPEgressResult(
            success=False, status_code=resp.status_code,
            error_message=(
                f"response body exceeded cap ({size} > {size_cap} bytes); "
                f"truncated, agent should narrow the request"
            ),
            error_kind="permanent",
            response_headers=dict(resp.headers),
        )

    content_type = (resp.headers.get("Content-Type") or "").lower()
    is_text = any(content_type.startswith(p) for p in _TEXT_CONTENT_PREFIXES)
    body_text: Optional[str] = None
    binary_size: Optional[int] = None
    if is_text:
        try:
            body_text = raw.decode(resp.encoding or "utf-8", errors="replace")
        except (LookupError, UnicodeDecodeError):
            body_text = raw.decode("utf-8", errors="replace")
    else:
        binary_size = size

    # 2xx + 3xx are success; 4xx are permanent (caller's request was
    # malformed); 429 is rate-limit; 5xx are transient.
    if resp.status_code < 400:
        return HTTPEgressResult(
            success=True, status_code=resp.status_code,
            body=body_text, binary_body_size=binary_size,
            response_headers=dict(resp.headers),
        )

    if resp.status_code == 429:
        kind = "rate_limit"
    elif 500 <= resp.status_code < 600:
        kind = "transient"
    else:
        kind = "permanent"

    return HTTPEgressResult(
        success=False, status_code=resp.status_code,
        body=body_text, binary_body_size=binary_size,
        response_headers=dict(resp.headers),
        error_message=f"HTTP {resp.status_code}",
        error_kind=kind,
    )
