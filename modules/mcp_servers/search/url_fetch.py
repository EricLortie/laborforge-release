"""Raw-URL fetch helpers for the search MCP server's ``fetch_url`` tool.

Kept in a dedicated, dependency-light module so the SSRF guard and the
HTML->text extraction can be unit-tested without importing the whole MCP
server. The tool itself (``_fetch_url``) lives in ``server.py`` and wires these
into the agent tool surface.

Why this exists: agents had only *search* tools (Brave/Tavily/Wikipedia) plus a
JSON data-source paginator (``fetch_page``). None of them can open a link the
agent is simply handed — so when given a fresh, unindexed URL an agent had no
way to read it (prod, Uncertain Eric, 2026-06-21).
"""

import ipaddress
import re
import socket
from typing import Optional, Tuple
from urllib.parse import urlparse


def validate_public_url(url: str) -> Tuple[bool, str]:
    """SSRF guard: allow only public http(s) URLs.

    Resolves the host and rejects any address that is private, loopback,
    link-local, reserved, multicast, or unspecified — so an agent (or a prompt
    injected into one) cannot make the server read internal services or a cloud
    metadata endpoint such as ``169.254.169.254``.

    Returns ``(ok, reason)``; ``reason`` is empty when ``ok`` is True.
    """
    if not url or not isinstance(url, str):
        return False, "url is required"
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False, "invalid URL"
    if parsed.scheme not in ("http", "https"):
        return False, "only http and https URLs are allowed"
    host = parsed.hostname
    if not host:
        return False, "URL has no host"
    try:
        addr_infos = socket.getaddrinfo(host, None)
    except Exception:
        return False, f"could not resolve host '{host}'"
    for info in addr_infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except (ValueError, IndexError):
            continue
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return False, "URL resolves to a non-public address (blocked)"
    return True, ""


def html_to_text(html: str) -> Tuple[Optional[str], str]:
    """Extract ``(title, readable_text)`` from an HTML document.

    Prefers BeautifulSoup when it is installed; falls back to a tag-stripping
    regex so the tool still returns usable text without bs4.
    """
    html = html or ""

    title: Optional[str] = None
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    if m:
        title = re.sub(r"\s+", " ", m.group(1)).strip()[:300] or None

    try:
        from bs4 import BeautifulSoup  # type: ignore

        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(
            ["script", "style", "noscript", "template", "svg",
             "header", "footer", "nav", "form", "aside"]
        ):
            tag.decompose()
        if not title and soup.title and soup.title.string:
            title = soup.title.string.strip()[:300] or None
        text = soup.get_text("\n")
    except Exception:
        stripped = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", html)
        stripped = re.sub(r"(?s)<[^>]+>", " ", stripped)
        text = (
            stripped.replace("&nbsp;", " ")
            .replace("&amp;", "&")
            .replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&#39;", "'")
            .replace("&quot;", '"')
        )

    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n[ \t]*\n[ \t]*\n+", "\n\n", text)
    return title, text.strip()
