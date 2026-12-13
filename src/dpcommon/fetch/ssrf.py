"""
The SSRF guard: refuse to fetch anything on a private network.

DataPoints and Composer both fetch URLs that users and feeds supply. Without a guard, a URL
naming `localhost`, a private address, or a cloud metadata endpoint makes the server fetch from
its own network on the user's behalf. Each app carried its own copy of this guard; this is the
one copy, with three gaps in those copies closed:

1. **IPv4 inside IPv6.** `::ffff:127.0.0.1` (IPv4-mapped), `2002:7f00:1::` (6to4) and
   `64:ff9b::7f00:1` (NAT64) are loopback in disguise, but an IPv6 address is never "in" an
   IPv4 network, so the old checks let them through. The embedded IPv4 address is now checked.
2. **Missing ranges.** Carrier-grade NAT (100.64.0.0/10), benchmarking (198.18.0.0/15),
   multicast, and the reserved 240.0.0.0/4 are blocked, as are the unspecified addresses.
3. **Redirects.** Checking the URL a caller passes in says nothing about where a redirect then
   goes. `aiohttp_guard()` checks every connection an aiohttp session makes, redirects
   included, at the moment it resolves the host, which also defeats DNS rebinding (a name that
   resolves to a public address when checked and a private one when fetched). `httpx_guard`
   checks every request an httpx client sends, redirects included.

`validate_url` stays the right first check on a URL a user typed: it gives a clear error before
anything is fetched.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Any
from urllib.parse import urlparse


class SSRFError(ValueError):
    """The URL points somewhere the server must not fetch from."""


BLOCKED_NETWORKS = [
    # IPv4: private, loopback, link-local (cloud metadata lives at 169.254.169.254)
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    # "This network", carrier-grade NAT, benchmarking, documentation
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    # Multicast, reserved, broadcast
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
    # IPv6: loopback, unique local (Railway's private network is fd12::/16), link-local
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("ff00::/8"),
]

BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata",
    "metadata.google.internal",
    "kubernetes.default",
    "kubernetes.default.svc",
}

BLOCKED_SUFFIXES = (".local", ".internal", ".localhost")

ALLOWED_SCHEMES = {"http", "https"}

_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address an IPv6 address carries, if it carries one."""
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip.sixtofour is not None:
        return ip.sixtofour
    if ip in _NAT64:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return None


def ip_blocked(ip_str: str) -> bool:
    """Whether an address is one the server must not connect to. Not an address: False."""
    try:
        ip = ipaddress.ip_address(ip_str.split("%", 1)[0])  # drop an IPv6 zone id
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        inner = _embedded_ipv4(ip)
        if inner is not None and ip_blocked(str(inner)):
            return True
    return any(ip in net for net in BLOCKED_NETWORKS)


def check_host(hostname: str) -> None:
    """Raise SSRFError for a blocked name or literal address. Does no DNS."""
    hostname = hostname.lower().rstrip(".")
    if hostname in BLOCKED_HOSTNAMES:
        raise SSRFError(f"Access to '{hostname}' is not allowed")
    try:
        ip = ipaddress.ip_address(hostname.strip("[]").split("%", 1)[0])
    except ValueError:
        if hostname.endswith(BLOCKED_SUFFIXES):
            raise SSRFError(f"Access to '{hostname}' is not allowed") from None
        return
    if ip_blocked(str(ip)):
        raise SSRFError(f"Access to IP address '{ip}' is not allowed")


def validate_url(url: str, *, resolve_dns: bool = True) -> str:
    """
    Raise SSRFError if `url` isn't plain http(s) to a public host. Returns `url`.

    With `resolve_dns`, the hostname is resolved and every address it resolves to is checked.
    A name that doesn't resolve passes: the fetch fails on its own.
    """
    try:
        parsed = urlparse(url)
    except ValueError as e:
        raise SSRFError(f"Invalid URL format: {e}") from None

    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise SSRFError(f"URL scheme '{parsed.scheme}' is not allowed. Use http or https.")
    if not parsed.hostname:
        raise SSRFError("URL must include a hostname")

    check_host(parsed.hostname)

    if resolve_dns:
        try:
            port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
            infos = socket.getaddrinfo(parsed.hostname, port, proto=socket.IPPROTO_TCP)
        except (socket.gaierror, UnicodeError, ValueError):
            return url
        for *_, sockaddr in infos:
            if ip_blocked(sockaddr[0]):
                raise SSRFError(
                    f"Hostname '{parsed.hostname}' resolves to blocked IP address '{sockaddr[0]}'"
                )
    return url


# ---------------------------------------------------------------------------
# Guards for HTTP clients: every request and every redirect
# ---------------------------------------------------------------------------


def aiohttp_guard() -> dict[str, Any]:
    """
    Keyword arguments for `aiohttp.ClientSession` that refuse private addresses on every
    connection the session makes, redirects included::

        async with aiohttp.ClientSession(**aiohttp_guard()) as session: ...

    Two parts: a resolver that checks every address a hostname resolves to, at connect time
    (so DNS rebinding can't slip past), and a trace hook that checks every URL the session
    requests, since aiohttp doesn't consult the resolver for a literal IP address.
    """
    import aiohttp
    from aiohttp.resolver import ThreadedResolver

    class GuardedResolver(ThreadedResolver):
        async def resolve(self, host: str, port: int = 0, family: int = socket.AF_INET):
            infos = await super().resolve(host, port, family)
            for info in infos:
                if ip_blocked(info["host"]):
                    raise SSRFError(f"Hostname '{host}' resolves to blocked IP address '{info['host']}'")
            return infos

    def check(url) -> None:
        if url.scheme.lower() not in ALLOWED_SCHEMES:
            raise SSRFError(f"URL scheme '{url.scheme}' is not allowed. Use http or https.")
        if url.host:
            check_host(url.host)

    async def check_request(session, context, params) -> None:
        check(params.url)

    async def check_redirect(session, context, params) -> None:
        # Fires once per redirect, with the URL that redirected; the hop it is about to
        # follow is the response's Location, read relative to that URL.
        location = params.response.headers.get("Location") or params.response.headers.get("URI")
        if location:
            from yarl import URL

            check(params.url.join(URL(location)))

    trace = aiohttp.TraceConfig()
    trace.on_request_start.append(check_request)
    trace.on_request_redirect.append(check_redirect)
    return {
        "connector": aiohttp.TCPConnector(resolver=GuardedResolver()),
        "trace_configs": [trace],
    }


async def httpx_guard(request) -> None:
    """
    An httpx request hook that applies `validate_url` to every request the client sends,
    redirects included::

        httpx.AsyncClient(event_hooks={"request": [httpx_guard]}, follow_redirects=True)

    The DNS check runs in a thread. httpx offers no resolver hook, so unlike `aiohttp_guard`
    this resolves the name itself and can't rule out DNS rebinding between its check and the
    connection.
    """
    await asyncio.to_thread(validate_url, str(request.url))
