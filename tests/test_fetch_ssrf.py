"""
The SSRF guard: blocked hosts and addresses, and the client guards that check every request and
redirect. Includes the three gaps the apps' old copies had: IPv4 inside IPv6, missing ranges,
and unchecked redirects.
"""

import asyncio
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import aiohttp
import httpx
import pytest

from dpcommon.fetch import SSRFError, aiohttp_guard, httpx_guard, ip_blocked, validate_url
from dpcommon.fetch import ssrf


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254",
        "0.0.0.0", "100.64.0.1", "198.18.0.1", "224.0.0.1", "240.0.0.1", "255.255.255.255",
        "::1", "::", "fd12:3456::1", "fe80::1", "fe80::1%eth0", "ff02::1",
        # IPv4 carried inside IPv6: the gap in the old copies
        "::ffff:127.0.0.1", "::ffff:169.254.169.254", "2002:7f00:1::", "64:ff9b::7f00:1",
    ],
)
def test_blocked_addresses(address):
    assert ip_blocked(address)


@pytest.mark.parametrize("address", ["8.8.8.8", "1.1.1.1", "2606:4700:4700::1111", "::ffff:8.8.8.8", "not-an-ip"])
def test_public_addresses_pass(address):
    assert not ip_blocked(address)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/", "http://LOCALHOST./admin", "http://metadata.google.internal/",
        "http://printer.local/", "http://db.internal:5432/", "http://app.localhost/",
        "http://127.0.0.1:8080/", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd", "ftp://example.com/", "gopher://example.com/", "http:///path",
    ],
)
def test_validate_url_blocks(url):
    with pytest.raises(SSRFError):
        validate_url(url, resolve_dns=False)


def test_validate_url_allows_a_public_url():
    assert validate_url("https://example.com/a?b=c", resolve_dns=False) == "https://example.com/a?b=c"


def test_validate_url_checks_what_a_name_resolves_to(monkeypatch):
    monkeypatch.setattr(
        ssrf.socket, "getaddrinfo",
        lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 80)), (2, 1, 6, "", ("10.0.0.5", 80))],
    )
    with pytest.raises(SSRFError, match="resolves to blocked IP address '10.0.0.5'"):
        validate_url("http://sneaky.example.com/")


def test_a_name_that_does_not_resolve_passes(monkeypatch):
    def fail(*a, **k):
        raise ssrf.socket.gaierror("no such host")

    monkeypatch.setattr(ssrf.socket, "getaddrinfo", fail)
    assert validate_url("http://nowhere.example/")


def test_ssrf_error_is_a_value_error():
    # The apps' old SSRFError was a plain Exception; a ValueError still matches `except Exception`
    assert issubclass(SSRFError, ValueError)


# ---------------------------------------------------------------------------
# aiohttp: every connection and redirect
# ---------------------------------------------------------------------------


class _Redirect(BaseHTTPRequestHandler):
    location = "http://10.0.0.1/secret"

    def do_GET(self):  # noqa: N802
        self.send_response(302)
        self.send_header("Location", type(self).location)
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def redirect_server():
    server = HTTPServer(("127.0.0.1", 0), _Redirect)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()


def test_aiohttp_guard_blocks_a_literal_private_address(redirect_server):
    async def go():
        async with aiohttp.ClientSession(**aiohttp_guard()) as session:
            async with session.get(redirect_server):
                pass

    with pytest.raises(SSRFError, match="127.0.0.1"):
        asyncio.run(go())


def test_aiohttp_guard_blocks_a_redirect_to_a_private_address(redirect_server, monkeypatch):
    # Let the first request (to the local test server) through, as if it were public
    real = ssrf.check_host
    calls = []

    def first_one_public(host):
        calls.append(host)
        if len(calls) > 1:
            real(host)

    monkeypatch.setattr(ssrf, "check_host", first_one_public)

    async def go():
        async with aiohttp.ClientSession(**aiohttp_guard()) as session:
            async with session.get(redirect_server, allow_redirects=True):
                pass

    with pytest.raises(SSRFError, match="10.0.0.1"):
        asyncio.run(go())
    assert calls == ["127.0.0.1", "10.0.0.1"]


def test_aiohttp_resolver_refuses_a_name_that_resolves_privately():
    async def go():
        resolver = aiohttp_guard()["connector"]._resolver
        await resolver.resolve("localhost", 80)

    with pytest.raises(SSRFError, match="resolves to blocked IP"):
        asyncio.run(go())


# ---------------------------------------------------------------------------
# httpx: every request and redirect
# ---------------------------------------------------------------------------


def test_httpx_guard_blocks_a_redirect_to_a_private_address(monkeypatch):
    monkeypatch.setattr(ssrf.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 80))])

    def handler(request):
        if request.url.host == "example.com":
            return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})
        return httpx.Response(200, text="should never be fetched")

    async def go():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            event_hooks={"request": [httpx_guard]},
            follow_redirects=True,
        ) as client:
            await client.get("http://example.com/")

    with pytest.raises(SSRFError, match="169.254.169.254"):
        asyncio.run(go())
