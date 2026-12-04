"""Tests for HTTP Document Fetcher with SSRF and Size Limits."""

import time

import httpx
import pytest

from tathvyn.common.exceptions import SSRFAttemptError
from tathvyn.retrieval.fetcher import HTTPDocumentFetcher


@pytest.mark.asyncio
async def test_fetcher_blocks_ssrf() -> None:
    """Verify HTTPDocumentFetcher aborts before connecting to blocked endpoints."""
    fetcher = HTTPDocumentFetcher()

    with pytest.raises(SSRFAttemptError):
        await fetcher.fetch("http://127.0.0.1:8000/internal")

    with pytest.raises(SSRFAttemptError):
        await fetcher.fetch("http://169.254.169.254/latest/meta-data")


def test_fetcher_init_defaults() -> None:
    """Verify fetcher configuration defaults."""
    fetcher = HTTPDocumentFetcher(timeout=5.0, max_size_bytes=1000)
    assert fetcher.timeout == 5.0
    assert fetcher.max_size_bytes == 1000


@pytest.mark.asyncio
async def test_fetcher_ignores_malformed_content_length(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify non-numeric Content-Length from remote server falls back to streaming cap instead of crashing."""
    import tathvyn.retrieval.fetcher as fetcher_mod

    async def fake_resolve(url: str) -> tuple[str, str]:
        return url, "93.184.216.34"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Length": "not-a-number", "Content-Type": "text/html"},
            text="<html><body><article><p>Valid article content for testing.</p></article></body></html>",
        )

    monkeypatch.setattr(fetcher_mod, "validate_and_resolve_url", fake_resolve)
    fetcher = HTTPDocumentFetcher()
    fetcher._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    fetcher._client_loop = __import__("asyncio").get_running_loop()

    res = await fetcher.fetch("https://example.com/malformed-header")
    assert "Valid article content" in res.main_text


@pytest.mark.asyncio
async def test_fetcher_cache_expires_after_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify HTTPDocumentFetcher._cache evicts entries past cache_ttl_seconds."""
    import tathvyn.retrieval.fetcher as fetcher_mod

    async def fake_resolve(url: str) -> tuple[str, str]:
        return url, "93.184.216.34"

    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            text=f"<html><body><p>Body version {calls}</p></body></html>",
        )

    monkeypatch.setattr(fetcher_mod, "validate_and_resolve_url", fake_resolve)
    now = 1000.0
    monkeypatch.setattr(time, "monotonic", lambda: now)

    fetcher = HTTPDocumentFetcher(cache_ttl_seconds=10)
    fetcher._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    fetcher._client_loop = __import__("asyncio").get_running_loop()

    first = await fetcher.fetch("https://example.com/ttl-page")
    second = await fetcher.fetch("https://example.com/ttl-page")
    assert calls == 1
    assert first.main_text == second.main_text

    now = 1020.0
    third = await fetcher.fetch("https://example.com/ttl-page")
    assert calls == 2
    assert "version 2" in third.main_text


@pytest.mark.asyncio
async def test_fetcher_pins_resolved_ip_and_preserves_redirect_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify fetcher connects to pinned IP with Host/SNI headers and keeps original host on relative redirect."""
    import asyncio

    import tathvyn.retrieval.fetcher as fetcher_mod

    seen_requests: list[tuple[str, str | None, object]] = []

    async def fake_resolve(url: str) -> tuple[str, str]:
        return url, "93.184.216.34"

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            (str(request.url), request.headers.get("host"), request.extensions.get("sni_hostname"))
        )
        if request.url.path == "/start":
            return httpx.Response(302, headers={"Location": "/final"})
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            text="<html><body><article><p>Pinned fetch ok.</p></article></body></html>",
        )

    monkeypatch.setattr(fetcher_mod, "validate_and_resolve_url", fake_resolve)
    fetcher = HTTPDocumentFetcher()
    fetcher._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    fetcher._client_loop = asyncio.get_running_loop()

    res = await fetcher.fetch("https://example.com/start")
    assert res.canonical_url == "https://example.com/final"
    assert "Pinned fetch ok." in res.main_text
    assert seen_requests == [
        ("https://93.184.216.34/start", "example.com", "example.com"),
        ("https://93.184.216.34/final", "example.com", "example.com"),
    ]


@pytest.mark.asyncio
async def test_fetcher_uses_configured_timeout_default() -> None:
    """Verify HTTPDocumentFetcher defaults timeout from Settings (8.0s) and sets 4.0s connect cap."""
    fetcher = HTTPDocumentFetcher()
    assert fetcher.timeout == 8.0
    client = await fetcher._get_client()
    assert client.timeout.read == 8.0
    assert client.timeout.connect == 4.0


@pytest.mark.asyncio
async def test_fetcher_reports_exception_class_on_empty_timeout_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify empty-string httpx TimeoutException still records exception class name in DocumentFetchError."""
    import asyncio

    import tathvyn.retrieval.fetcher as fetcher_mod
    from tathvyn.common.exceptions import DocumentFetchError

    async def fake_resolve(url: str) -> tuple[str, str]:
        return url, "93.184.216.34"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("", request=request)

    monkeypatch.setattr(fetcher_mod, "validate_and_resolve_url", fake_resolve)
    fetcher = HTTPDocumentFetcher()
    fetcher._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    fetcher._client_loop = asyncio.get_running_loop()

    with pytest.raises(DocumentFetchError) as exc_info:
        await fetcher.fetch("https://example.com/slow-page")
    assert "ReadTimeout" in str(exc_info.value)
