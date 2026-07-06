# modules/security/url_validator.py
"""
URL validation utilities for SSRF (Server-Side Request Forgery) prevention.

This module provides functions to validate URLs before making server-side requests,
blocking access to internal networks, cloud metadata endpoints, and other dangerous targets.
"""

import ipaddress
import socket
import re
from urllib.parse import urlparse
from typing import Optional, List, Tuple
from functools import lru_cache
import logging

logger = logging.getLogger(__name__)

# Blocked hostnames (case-insensitive)
BLOCKED_HOSTNAMES = frozenset([
    'localhost',
    'localhost.localdomain',
    '127.0.0.1',
    '0.0.0.0',
    '::1',
    '[::1]',
    # AWS metadata
    '169.254.169.254',
    'metadata.google.internal',
    'metadata',
    # Kubernetes
    'kubernetes',
    'kubernetes.default',
    'kubernetes.default.svc',
    'kubernetes.default.svc.cluster.local',
])

# Blocked IP networks (private, link-local, loopback, cloud metadata)
BLOCKED_NETWORKS = [
    ipaddress.ip_network('0.0.0.0/8'),        # "This" network
    ipaddress.ip_network('10.0.0.0/8'),       # Private-Use (Class A)
    ipaddress.ip_network('100.64.0.0/10'),    # Shared Address Space (CGN)
    ipaddress.ip_network('127.0.0.0/8'),      # Loopback
    ipaddress.ip_network('169.254.0.0/16'),   # Link-local / AWS metadata
    ipaddress.ip_network('172.16.0.0/12'),    # Private-Use (Class B)
    ipaddress.ip_network('192.0.0.0/24'),     # IETF Protocol Assignments
    ipaddress.ip_network('192.0.2.0/24'),     # Documentation (TEST-NET-1)
    ipaddress.ip_network('192.88.99.0/24'),   # 6to4 Relay Anycast
    ipaddress.ip_network('192.168.0.0/16'),   # Private-Use (Class C)
    ipaddress.ip_network('198.18.0.0/15'),    # Benchmarking
    ipaddress.ip_network('198.51.100.0/24'),  # Documentation (TEST-NET-2)
    ipaddress.ip_network('203.0.113.0/24'),   # Documentation (TEST-NET-3)
    ipaddress.ip_network('224.0.0.0/4'),      # Multicast
    ipaddress.ip_network('240.0.0.0/4'),      # Reserved for future use
    ipaddress.ip_network('255.255.255.255/32'),  # Broadcast
    # IPv6 equivalents
    ipaddress.ip_network('::1/128'),          # Loopback
    ipaddress.ip_network('::/128'),           # Unspecified
    ipaddress.ip_network('::ffff:0:0/96'),    # IPv4-mapped
    ipaddress.ip_network('64:ff9b::/96'),     # IPv4/IPv6 translation
    ipaddress.ip_network('100::/64'),         # Discard-only
    ipaddress.ip_network('2001::/32'),        # Teredo
    ipaddress.ip_network('2001:10::/28'),     # ORCHID
    ipaddress.ip_network('2001:db8::/32'),    # Documentation
    ipaddress.ip_network('2002::/16'),        # 6to4
    ipaddress.ip_network('fc00::/7'),         # Unique Local
    ipaddress.ip_network('fe80::/10'),        # Link-Local
    ipaddress.ip_network('ff00::/8'),         # Multicast
]

# Allowed schemes for URL fetching
ALLOWED_SCHEMES = frozenset(['http', 'https'])

# Blocked ports (commonly abused)
BLOCKED_PORTS = frozenset([
    22,    # SSH
    23,    # Telnet
    25,    # SMTP
    445,   # SMB
    3306,  # MySQL
    5432,  # PostgreSQL
    6379,  # Redis
    27017, # MongoDB
])

# Pattern for detecting URL-encoded localhost variants
ENCODED_LOCALHOST_PATTERNS = [
    re.compile(r'%2[fF]%2[fF]localhost', re.IGNORECASE),
    re.compile(r'%00', re.IGNORECASE),  # Null byte injection
    re.compile(r'\\x00', re.IGNORECASE),
]


class SSRFValidationError(Exception):
    """Raised when a URL fails SSRF validation."""

    def __init__(self, message: str, url: str, reason: str):
        super().__init__(message)
        self.url = url
        self.reason = reason


def _is_ip_blocked(ip_str: str) -> Tuple[bool, Optional[str]]:
    """
    Check if an IP address is in a blocked network.

    Returns:
        Tuple of (is_blocked, reason)
    """
    try:
        ip = ipaddress.ip_address(ip_str)
        for network in BLOCKED_NETWORKS:
            if ip in network:
                return True, f"IP {ip_str} is in blocked network {network}"
        return False, None
    except ValueError:
        # Not a valid IP address
        return False, None


@lru_cache(maxsize=1024)
def _resolve_hostname(hostname: str) -> Optional[str]:
    """
    Resolve a hostname to its IP address with caching.

    Returns None if resolution fails.
    """
    try:
        return socket.gethostbyname(hostname)
    except (socket.gaierror, socket.herror, socket.timeout):
        return None


def validate_url_for_ssrf(
    url: str,
    allow_private_networks: bool = False,
    allowed_domains: Optional[List[str]] = None,
    blocked_domains: Optional[List[str]] = None,
    resolve_dns: bool = True,
) -> Tuple[bool, Optional[str]]:
    """
    Validate a URL for SSRF safety.

    Args:
        url: The URL to validate
        allow_private_networks: If True, allow private network access (dangerous!)
        allowed_domains: If provided, only these domains are allowed
        blocked_domains: Additional domains to block
        resolve_dns: If True, resolve hostnames to check IP addresses

    Returns:
        Tuple of (is_valid, error_message)
    """
    if not url:
        return False, "URL is empty"

    # Check for encoded bypass attempts
    for pattern in ENCODED_LOCALHOST_PATTERNS:
        if pattern.search(url):
            return False, "URL contains encoded bypass attempt"

    # Parse URL
    try:
        parsed = urlparse(url)
    except Exception as e:
        return False, f"Failed to parse URL: {e}"

    # Validate scheme
    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        return False, f"Scheme '{scheme}' is not allowed. Use http or https."

    # Get hostname
    hostname = parsed.hostname
    if not hostname:
        return False, "URL has no hostname"

    hostname_lower = hostname.lower()

    # Check blocked hostnames
    if hostname_lower in BLOCKED_HOSTNAMES:
        return False, f"Hostname '{hostname}' is blocked"

    # Check if hostname ends with blocked patterns
    if hostname_lower.endswith('.local') or hostname_lower.endswith('.internal'):
        return False, f"Hostname '{hostname}' matches blocked pattern"

    # Check blocked domains
    if blocked_domains:
        for blocked in blocked_domains:
            if hostname_lower == blocked.lower() or hostname_lower.endswith('.' + blocked.lower()):
                return False, f"Domain '{hostname}' is blocked"

    # Check allowed domains (whitelist mode)
    if allowed_domains:
        is_allowed = False
        for allowed in allowed_domains:
            if hostname_lower == allowed.lower() or hostname_lower.endswith('.' + allowed.lower()):
                is_allowed = True
                break
        if not is_allowed:
            return False, f"Domain '{hostname}' is not in allowed list"

    # Check port
    port = parsed.port
    if port is None:
        port = 443 if scheme == 'https' else 80

    if port in BLOCKED_PORTS:
        return False, f"Port {port} is blocked"

    # Check if hostname is an IP address
    try:
        ip = ipaddress.ip_address(hostname)
        if not allow_private_networks:
            is_blocked, reason = _is_ip_blocked(str(ip))
            if is_blocked:
                return False, reason
    except ValueError:
        # It's a hostname, not an IP - resolve it
        if resolve_dns and not allow_private_networks:
            resolved_ip = _resolve_hostname(hostname)
            if resolved_ip:
                is_blocked, reason = _is_ip_blocked(resolved_ip)
                if is_blocked:
                    return False, f"Hostname '{hostname}' resolves to blocked IP: {reason}"

    return True, None


def validate_url_strict(url: str) -> str:
    """
    Validate a URL strictly for SSRF and raise an exception if invalid.

    Args:
        url: The URL to validate

    Returns:
        The validated URL (unchanged if valid)

    Raises:
        SSRFValidationError: If the URL fails validation
    """
    is_valid, error = validate_url_for_ssrf(url)
    if not is_valid:
        logger.warning(f"SSRF validation failed for URL: {url} - {error}")
        raise SSRFValidationError(
            f"URL validation failed: {error}",
            url=url,
            reason=error or "Unknown"
        )
    return url


def is_url_safe(url: str) -> bool:
    """
    Simple boolean check if a URL is safe for server-side requests.

    Args:
        url: The URL to check

    Returns:
        True if safe, False otherwise
    """
    is_valid, _ = validate_url_for_ssrf(url)
    return is_valid


def sanitize_url_for_logging(url: str) -> str:
    """
    Sanitize a URL for safe logging (remove credentials, truncate).

    Args:
        url: The URL to sanitize

    Returns:
        Sanitized URL safe for logging
    """
    try:
        parsed = urlparse(url)
        # Remove credentials
        if parsed.username or parsed.password:
            netloc = parsed.hostname or ''
            if parsed.port:
                netloc += f':{parsed.port}'
            sanitized = parsed._replace(netloc=netloc)
            url = sanitized.geturl()

        # Truncate if too long
        if len(url) > 200:
            url = url[:200] + '...'

        return url
    except Exception:
        return '<invalid-url>'
