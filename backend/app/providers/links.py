"""HttpLinkChecker: implements core.ports.LinkChecker.

A link passes only if every hop is https on port 443, resolves to public IP addresses only
(no localhost, private or link-local ranges, so model- or web-supplied URLs can't probe
internal services), and the final page answers 2xx. Search-grounding redirect links
(vertexaisearch.cloud.google.com/grounding-api-redirect/...) resolve to the real page.
"""

from __future__ import annotations

import html
import ipaddress
import re
import socket
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from app.core.ports import CheckedLink

Resolver = Callable[[str], list[str]]

_REDIRECTS = {301, 302, 303, 307, 308}
_TITLE = re.compile(rb"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 TrainingAssistantLinkCheck",
    "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8",
}


def system_resolver(host: str) -> list[str]:
    infos: list[Any] = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


class HttpLinkChecker:
    def __init__(
        self,
        *,
        resolver: Resolver = system_resolver,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 6.0,
        max_redirects: int = 5,
        max_bytes: int = 64_000,
    ) -> None:
        self._resolver = resolver
        self._client = httpx.Client(transport=transport, timeout=timeout, headers=_HEADERS,
                                    follow_redirects=False)
        self._max_redirects = max_redirects
        self._max_bytes = max_bytes

    def check(self, url: str) -> CheckedLink | None:
        current = url.strip()
        for _ in range(self._max_redirects + 1):
            if not self._is_public_https(current):
                return None
            try:
                with self._client.stream("GET", current) as resp:
                    if resp.status_code in _REDIRECTS:
                        location = resp.headers.get("location")
                        if not location:
                            return None
                        current = urljoin(current, location)
                        continue
                    if not 200 <= resp.status_code < 300:
                        return None
                    head = self._read_head(resp)
            except httpx.HTTPError:
                return None
            return CheckedLink(url=current, title=_title(head))
        return None  # too many redirects

    def _is_public_https(self, url: str) -> bool:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            return False
        if parts.port not in (None, 443):
            return False
        try:
            addresses = self._resolver(parts.hostname)
        except OSError:
            return False
        try:
            return bool(addresses) and all(ipaddress.ip_address(a).is_global for a in addresses)
        except ValueError:
            return False

    def _read_head(self, resp: httpx.Response) -> bytes:
        if "html" not in resp.headers.get("content-type", ""):
            return b""
        chunks: list[bytes] = []
        size = 0
        for chunk in resp.iter_bytes():
            chunks.append(chunk)
            size += len(chunk)
            if size >= self._max_bytes:
                break
        return b"".join(chunks)


def _title(head: bytes) -> str:
    match = _TITLE.search(head)
    if not match:
        return ""
    text = html.unescape(match.group(1).decode("utf-8", errors="replace"))
    return " ".join(text.split())[:200]
