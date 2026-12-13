"""
Fetching URLs safely: the SSRF guard both apps apply before fetching anything a user or a feed
supplied. See `ssrf.py`.
"""

from .ssrf import (
    BLOCKED_HOSTNAMES,
    BLOCKED_NETWORKS,
    SSRFError,
    aiohttp_guard,
    check_host,
    httpx_guard,
    ip_blocked,
    validate_url,
)

__all__ = [
    "BLOCKED_HOSTNAMES",
    "BLOCKED_NETWORKS",
    "SSRFError",
    "aiohttp_guard",
    "check_host",
    "httpx_guard",
    "ip_blocked",
    "validate_url",
]
