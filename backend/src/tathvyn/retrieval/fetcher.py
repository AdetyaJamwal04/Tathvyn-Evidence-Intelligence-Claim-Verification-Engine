"""Resilient Async HTTP Document Fetcher with Modern Browser Headers, Fast Timeouts, and Streaming Size Limits."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections import OrderedDict
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

import httpx

from tathvyn.common.config import get_settings
from tathvyn.common.exceptions import DocumentFetchError, SecurityViolationError
from tathvyn.common.logging import get_logger
from tathvyn.retrieval.interfaces import DocumentFetcher, FetchedContent
from tathvyn.retrieval.parsers.html_parser import parse_html_content
from tathvyn.retrieval.parsers.pdf_parser import parse_pdf_content
from tathvyn.retrieval.security import validate_and_resolve_url

logger = get_logger("http_fetcher")

MAX_DOCUMENT_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB payload cap
DEFAULT_TIMEOUT_SECONDS = 8.0  # Matches Settings.max_document_fetch_timeout_seconds default
MAX_REDIRECTS = 3
MAX_FETCH_CACHE_SIZE = 200
DEFAULT_CACHE_TTL_SECONDS = 1800

# Modern browser User-Agent and headers to bypass anti-bot blocks and 403 Forbidden errors
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)

BROWSER_HEADERS = {
    "User-Agent": BROWSER_USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Sec-Ch-Ua": '"Chromium";v="128", "Not;A=Brand";v="24", "Google Chrome";v="128"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}


class HTTPDocumentFetcher(DocumentFetcher):
    """Async HTTP document acquisition engine with SSRF defense, fast timeouts, and streaming size caps."""

    def __init__(
        self,
        timeout: float | None = None,
        max_size_bytes: int = MAX_DOCUMENT_SIZE_BYTES,
        max_cache_size: int = MAX_FETCH_CACHE_SIZE,
        cache_ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
    ) -> None:
        settings = get_settings()
        self.timeout = (
            timeout
            if timeout is not None
            else float(settings.max_document_fetch_timeout_seconds or DEFAULT_TIMEOUT_SECONDS)
        )
        self.max_size_bytes = max_size_bytes
        self.max_cache_size = max_cache_size
        self.cache_ttl_seconds = cache_ttl_seconds
        self._cache: OrderedDict[str, tuple[float, FetchedContent]] = OrderedDict()
        self._client: httpx.AsyncClient | None = None
        self._client_loop: asyncio.AbstractEventLoop | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        if self._client is None or self._client.is_closed or self._client_loop is not loop:
            if (
                self._client is not None
                and not self._client.is_closed
                and self._client_loop is loop
            ):
                await self._client.aclose()
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=min(self.timeout, 4.0)),
                follow_redirects=False,
                headers=BROWSER_HEADERS,
                limits=httpx.Limits(max_keepalive_connections=20, max_connections=50),
            )
            self._client_loop = loop
        return self._client

    async def fetch(self, url: str) -> FetchedContent:
        """Download and parse a web document securely with fast timeout."""
        now = time.monotonic()
        cached = self._cache.get(url)
        if cached is not None:
            cached_at, content = cached
            if now - cached_at <= self.cache_ttl_seconds:
                self._cache.move_to_end(url)
                return content
            del self._cache[url]

        current_url = url
        redirect_count = 0
        client = await self._get_client()

        while redirect_count <= MAX_REDIRECTS:
            try:
                current_url, pinned_ip = await validate_and_resolve_url(current_url)
                parsed = urlparse(current_url)
                hostname = parsed.hostname or ""
                if pinned_ip and hostname:
                    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
                    port_suffix = f":{parsed.port}" if parsed.port else ""
                    request_url = urlunparse(parsed._replace(netloc=f"{ip_host}{port_suffix}"))
                    req_headers = {"Host": parsed.netloc}
                    req_extensions: dict[str, Any] = (
                        {"sni_hostname": hostname} if parsed.scheme.lower() == "https" else {}
                    )
                else:
                    request_url = current_url
                    req_headers = {}
                    req_extensions = {}

                async with client.stream(
                    "GET",
                    request_url,
                    headers=req_headers,
                    extensions=req_extensions,
                ) as response:
                    if response.is_redirect:
                        location = response.headers.get("Location")
                        if not location:
                            raise DocumentFetchError(
                                current_url, "Redirect received without Location header."
                            )
                        current_url = urljoin(current_url, location)
                        redirect_count += 1
                        continue

                    if response.status_code != 200:
                        raise DocumentFetchError(
                            current_url,
                            f"HTTP {response.status_code}: {response.reason_phrase}",
                            status_code=response.status_code,
                        )

                    content_length = response.headers.get("Content-Length")
                    if content_length:
                        try:
                            if int(content_length) > self.max_size_bytes:
                                raise SecurityViolationError(
                                    f"Document from '{current_url}' exceeds maximum size limit of {self.max_size_bytes} bytes."
                                )
                        except ValueError:
                            pass

                    chunks = []
                    total_bytes = 0
                    async for chunk in response.aiter_bytes():
                        total_bytes += len(chunk)
                        if total_bytes > self.max_size_bytes:
                            raise SecurityViolationError(
                                f"Downloaded payload exceeds maximum size limit of {self.max_size_bytes} bytes."
                            )
                        chunks.append(chunk)

                    content_bytes = b"".join(chunks)
                    content_type = response.headers.get("Content-Type", "").lower()

                    if "application/pdf" in content_type or current_url.lower().endswith(".pdf"):
                        parsed_pdf = parse_pdf_content(content_bytes)
                        main_text = parsed_pdf.main_text
                        title = parsed_pdf.title
                        author = parsed_pdf.author
                        published_at = None
                    else:
                        raw_html = content_bytes.decode("utf-8", errors="replace")
                        parsed_html = parse_html_content(raw_html, url=current_url)
                        main_text = parsed_html.main_text
                        title = parsed_html.title
                        author = parsed_html.author
                        published_at = parsed_html.published_date

                    if not main_text.strip():
                        main_text = content_bytes.decode("utf-8", errors="replace")[:10000]

                    content_hash = hashlib.sha256(main_text.encode("utf-8")).hexdigest()

                    result = FetchedContent(
                        url=url,
                        canonical_url=current_url,
                        title=title,
                        author=author,
                        published_at=published_at,
                        main_text=main_text,
                        content_hash=content_hash,
                        http_status=response.status_code,
                    )

                    if len(self._cache) >= self.max_cache_size:
                        self._cache.popitem(last=False)
                    self._cache[url] = (time.monotonic(), result)
                    return result

            except httpx.RequestError as e:
                err_detail = str(e) or type(e).__name__
                logger.warning("HTTP request failed", url=current_url, error=err_detail)
                raise DocumentFetchError(current_url, f"Network request error: {err_detail}") from e

        raise DocumentFetchError(url, f"Exceeded maximum allowed redirects ({MAX_REDIRECTS}).")
