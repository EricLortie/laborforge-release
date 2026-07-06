"""Canonical client-IP extraction.

Single implementation of the proxy-aware client-IP lookup that was
previously copy-pasted across six routers with drifting header support.
Order: X-Forwarded-For (first hop) -> X-Real-IP -> direct peer.
"""

from fastapi import Request


def get_client_ip(request: Request) -> str:
    """Extract the client IP from a request, handling proxy headers."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    return request.client.host if request.client else "unknown"
