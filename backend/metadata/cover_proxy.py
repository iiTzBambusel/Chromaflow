"""SSRF-safe backend cover proxy and bounded LRU cache for external album artwork."""

from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import ipaddress
import re
import time
from typing import Callable, Optional
from urllib.parse import urljoin, urlsplit

import httpx

COVER_ID_PATTERN = re.compile(r"^[a-f0-9]{24}$")
ALLOWED_COVER_EXACT_HOSTS = frozenset({"cdn.shazam.com", "images.shazam.com"})
ALLOWED_COVER_DOMAIN_SUFFIXES = (".mzstatic.com", ".shazam.com")
MAX_COVER_URL_LENGTH = 1024
MAX_COVER_BYTES = 2 * 1024 * 1024  # 2 MiB
DEFAULT_COVER_TTL_SEC = 900.0  # 15 minutes
DEFAULT_COVER_MAX_ENTRIES = 64
DEFAULT_COVER_TIMEOUT_SEC = 5.0
MAX_COVER_REDIRECTS = 2


class CoverProxyError(Exception):
    """Raised when a cover ID is invalid, missing, or upstream fetching fails."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def validate_cover_url(url: Optional[str]) -> Optional[str]:
    """Validates an external artwork URL against strict HTTPS and host allowlist rules."""
    if not isinstance(url, str):
        return None
    candidate = url.strip()
    if not candidate or len(candidate) > MAX_COVER_URL_LENGTH:
        return None

    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return None

    if parsed.scheme.lower() != "https":
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if parsed.port not in (None, 443):
        return None

    host = (parsed.hostname or "").lower().rstrip(".")
    if not host or _is_ip_literal(host):
        return None

    is_allowed_host = host in ALLOWED_COVER_EXACT_HOSTS or any(
        host.endswith(suffix) and len(host) > len(suffix)
        for suffix in ALLOWED_COVER_DOMAIN_SUFFIXES
    )
    if not is_allowed_host:
        return None

    return candidate


def detect_image_mime(data: bytes) -> Optional[str]:
    """Identifies safe raster image MIME types via magic bytes (JPEG, PNG, WebP only)."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@dataclass
class _CoverEntry:
    url: str
    created_at: float
    data: Optional[bytes] = None
    mime: Optional[str] = None


class CoverProxyCache:
    """Bounded LRU cache + SSRF-hardened proxy for album cover thumbnails."""

    def __init__(
        self,
        max_entries: int = DEFAULT_COVER_MAX_ENTRIES,
        ttl_sec: float = DEFAULT_COVER_TTL_SEC,
        max_bytes: int = MAX_COVER_BYTES,
        timeout_sec: float = DEFAULT_COVER_TIMEOUT_SEC,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_entries = max(1, max_entries)
        self.ttl_sec = float(ttl_sec)
        self.max_bytes = max_bytes
        self.timeout_sec = float(timeout_sec)
        self._transport = transport
        self._clock = clock
        self._entries: OrderedDict[str, _CoverEntry] = OrderedDict()

    def _evict_expired(self, now: float) -> None:
        expired = [
            cid
            for cid, entry in self._entries.items()
            if (now - entry.created_at) > self.ttl_sec
        ]
        for cid in expired:
            del self._entries[cid]

    def register_url(self, url: Optional[str]) -> Optional[str]:
        """Validates url and returns an opaque 24-hex cover_id, or None if rejected."""
        validated = validate_cover_url(url)
        if validated is None:
            return None

        now = self._clock()
        self._evict_expired(now)

        cover_id = hashlib.sha256(validated.encode("utf-8")).hexdigest()[:24]
        existing = self._entries.get(cover_id)
        if existing is not None and existing.url == validated:
            existing.created_at = now
            self._entries.move_to_end(cover_id)
            return cover_id

        while len(self._entries) >= self.max_entries:
            self._entries.popitem(last=False)

        self._entries[cover_id] = _CoverEntry(url=validated, created_at=now)
        return cover_id

    async def _download_validated(self, initial_url: str) -> tuple[bytes, str]:
        current_url = initial_url
        async with httpx.AsyncClient(
            timeout=self.timeout_sec,
            follow_redirects=False,
            transport=self._transport,
        ) as client:
            for _ in range(MAX_COVER_REDIRECTS + 1):
                try:
                    async with client.stream("GET", current_url) as resp:
                        if resp.status_code in {301, 302, 303, 307, 308}:
                            location = resp.headers.get("location")
                            if not location:
                                raise CoverProxyError("Upstream redirect missing location.", 502)
                            resolved = urljoin(current_url, location)
                            validated_next = validate_cover_url(resolved)
                            if validated_next is None:
                                raise CoverProxyError("Blocked unsafe cover redirect target.", 502)
                            current_url = validated_next
                            continue

                        if resp.status_code != 200:
                            raise CoverProxyError(
                                f"Upstream cover fetch failed with HTTP {resp.status_code}.",
                                502,
                            )

                        content_type = (resp.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
                        if content_type and not (
                            content_type.startswith("image/")
                            or content_type == "application/octet-stream"
                        ):
                            raise CoverProxyError("Upstream cover returned non-image content-type.", 502)

                        buf = bytearray()
                        async for chunk in resp.aiter_bytes():
                            buf.extend(chunk)
                            if len(buf) > self.max_bytes:
                                raise CoverProxyError("Upstream cover exceeds maximum byte limit.", 502)

                        raw_bytes = bytes(buf)
                        mime = detect_image_mime(raw_bytes)
                        if mime is None:
                            raise CoverProxyError("Upstream cover failed image magic-byte validation.", 502)
                        return raw_bytes, mime
                except CoverProxyError:
                    raise
                except httpx.HTTPError as exc:
                    raise CoverProxyError(f"Upstream cover request failed: {exc}", 502) from exc

        raise CoverProxyError("Too many upstream cover redirects.", 502)

    async def fetch_cover(self, cover_id: str) -> tuple[bytes, str]:
        """Returns cached or freshly fetched (image_bytes, mime_type) for cover_id."""
        if not isinstance(cover_id, str) or not COVER_ID_PATTERN.fullmatch(cover_id):
            raise CoverProxyError("Invalid cover_id format.", 400)

        now = self._clock()
        self._evict_expired(now)

        entry = self._entries.get(cover_id)
        if entry is None:
            raise CoverProxyError("Cover not found or expired.", 404)

        self._entries.move_to_end(cover_id)
        if entry.data is not None and entry.mime is not None:
            return entry.data, entry.mime

        data, mime = await self._download_validated(entry.url)
        entry.data = data
        entry.mime = mime
        entry.created_at = self._clock()
        return data, mime

    def clear(self) -> None:
        """Clears all cached cover entries."""
        self._entries.clear()
