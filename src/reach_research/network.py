"""Public-only HTTP transport, vetted resolver and redirect boundaries."""
from __future__ import annotations
import asyncio
import ipaddress
import math
import socket
from urllib.parse import urlsplit, urlunsplit, urljoin
import aiohttp
from aiohttp.abc import AbstractResolver
from .errors import ResearchError
def _public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value.split("%")[0])
        # Reject mapped addresses, which can bypass IPv4-only checks in connectors.
        if isinstance(ip, ipaddress.IPv6Address) and (ip.ipv4_mapped or ip.sixtofour or ip.teredo):
            return False
        return ip.is_global and not ip.is_multicast and not ip.is_reserved
    except ValueError:
        return False


def validate_public_url(url: str) -> str:
    if not isinstance(url, str) or len(url) > 4096 or any(ord(c) < 33 for c in url) or "\\" in url:
        raise ResearchError("Research URL is invalid")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").lower()
        port = parts.port
    except ValueError:
        raise ResearchError("Research URL is invalid") from None
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
        raise ResearchError("Research only supports public HTTP(S) URLs without credentials")
    if port not in (None, 80, 443):
        raise ResearchError("Research only supports web ports 80 and 443")
    if host == "localhost" or "." not in host and ":" not in host or host.endswith((".localhost", ".local", ".internal", ".lan", ".home", ".test", ".invalid")):
        raise ResearchError("Private and local research destinations are blocked")
    try:
        ipaddress.ip_address(host.split("%")[0])
        if not _public_ip(host) or "%" in host:
            raise ResearchError("Private and special-use IP addresses are blocked")
    except ValueError:
        # Encoded/numeric IP aliases eventually resolve through the public-only resolver.
        if "%" in host:
            raise ResearchError("Encoded hostnames are not supported")
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", parts.query, ""))


class PublicResolver(AbstractResolver):
    """Resolve once and hand only approved IPs directly to aiohttp's connector."""
    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_INET) -> list[dict]:
        try:
            entries = await asyncio.wait_for(
                asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM, family=family), timeout=10,
            )
        except (OSError, TimeoutError):
            raise ResearchError("Public website DNS lookup failed", retryable=True) from None
        addresses = {entry[4][0] for entry in entries}
        if not addresses or not all(_public_ip(ip) for ip in addresses):
            raise ResearchError("Research destination resolved to a private or special-use address")
        resolved = []
        seen = set()
        for fam, _, proto, _, sockaddr in entries:
            address = sockaddr[0]
            if (address, fam) in seen:
                continue
            seen.add((address, fam))
            resolved.append({"hostname": host, "host": address, "port": port, "family": fam,
                             "proto": proto, "flags": socket.AI_NUMERICHOST})
        return resolved

    async def close(self) -> None:
        return None


class ResearchClient:
    """Fetch one public page at a time; no cookies, proxy environment or JS.

    DNS answers are checked and handed directly to the connector. Every redirect
    is validated independently. This is not a crawler; callers manage robots,
    source permissions, attribution and request scheduling for their use case.
    """
    def __init__(self, *, max_bytes: int = 8_000_000, max_redirects: int = 5,
                 timeout: float = 30, user_agent: str = "ReachResearch/0.1"):
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not 1 <= max_bytes <= 8_000_000:
            raise ValueError("max_bytes must be between 1 and 8000000")
        if isinstance(max_redirects, bool) or not isinstance(max_redirects, int) or not 0 <= max_redirects <= 10:
            raise ValueError("max_redirects must be between 0 and 10")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or not 0 < timeout <= 120:
            raise ValueError("timeout must be between 0 and 120 seconds")
        if not isinstance(user_agent, str) or not user_agent or any(ord(c) < 32 or ord(c) > 126 for c in user_agent):
            raise ValueError("user_agent must contain printable ASCII")
        self.max_bytes, self.max_redirects, self.timeout = max_bytes, max_redirects, timeout
        self.user_agent = user_agent

    async def _request(self, url):
        connector = aiohttp.TCPConnector(resolver=PublicResolver(), use_dns_cache=False,
                                         limit=2, family=socket.AF_UNSPEC)
        async with aiohttp.ClientSession(connector=connector,
                cookie_jar=aiohttp.DummyCookieJar(), trust_env=False,
                timeout=aiohttp.ClientTimeout(total=self.timeout),
                headers={"User-Agent": self.user_agent}) as session:
            try:
                async with session.get(url, allow_redirects=False) as response:
                    headers = {k.lower(): v for k, v in response.headers.items()}
                    length = headers.get("content-length")
                    if length and (int(length) < 0 or int(length) > self.max_bytes):
                        raise ResearchError("Response exceeds byte limit")
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(32768):
                        body.extend(chunk)
                        if len(body) > self.max_bytes:
                            raise ResearchError("Response exceeds byte limit")
                    return response.status, headers, bytes(body)
            except (aiohttp.ClientError, TimeoutError, OSError, ValueError) as exc:
                raise ResearchError("Public request failed", retryable=True) from exc

    async def fetch(self, url: str):
        """Return a SourceDocument with the final URL and a SHA-256 of bytes.

        PDF extraction is optional (`pip install reach-research[pdf]`) and runs
        in a bounded child process on Linux/macOS. Network time is bounded per
        request; at most max_redirects+1 requests are made.
        """
        from .parsing import parse_html, parse_text, parse_pdf
        current = validate_public_url(url)
        seen = set()
        for index in range(self.max_redirects + 1):
            if current in seen:
                raise ResearchError("Redirect loop")
            seen.add(current)
            status, headers, body = await self._request(current)
            if len(body) > self.max_bytes:
                raise ResearchError("Response exceeds byte limit")
            headers = {k.lower(): v for k, v in headers.items()}
            if status in (301, 302, 303, 307, 308):
                if index == self.max_redirects:
                    raise ResearchError("Redirect limit exceeded")
                location = headers.get("location")
                if not location:
                    raise ResearchError("Redirect has no destination")
                current = validate_public_url(urljoin(current, location))
                continue
            if status != 200:
                raise ResearchError(f"Public source returned HTTP {status}", retryable=status == 429 or status >= 500)
            kind = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if kind == "application/pdf" or body.startswith(b"%PDF-"):
                return await parse_pdf(body, source_url=current)
            if kind in ("text/html", "application/xhtml+xml"):
                return parse_html(body, source_url=current)
            if kind == "text/plain":
                return parse_text(body, source_url=current)
            raise ResearchError("Expected HTML, plain text or PDF")
        raise ResearchError("Redirect limit exceeded")
