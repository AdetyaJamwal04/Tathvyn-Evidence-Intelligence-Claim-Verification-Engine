"""Tests for Search Provider Manager and Search Providers."""

from typing import Any

import pytest

from tathvyn.common.exceptions import ProviderError
from tathvyn.retrieval.interfaces import SearchResponse
from tathvyn.retrieval.providers.brave_provider import BraveSearchProvider
from tathvyn.retrieval.providers.manager import SearchProviderManager
from tathvyn.retrieval.providers.mock import MockSearchProvider
from tathvyn.retrieval.providers.tavily_provider import TavilySearchProvider


@pytest.mark.asyncio
async def test_search_provider_manager_with_mock() -> None:
    """Verify SearchProviderManager executes search and returns normalized results."""
    mock = MockSearchProvider()
    manager = SearchProviderManager(primary_provider=mock)

    response = await manager.search("JWST orbital position L2", max_results=3)
    assert response.provider_name == "mock_search"
    assert len(response.results) == 3
    assert response.latency_ms >= 0


@pytest.mark.asyncio
async def test_missing_api_keys_raise_provider_error() -> None:
    """Verify providers raise ProviderError if initialized without API key."""
    tavily = TavilySearchProvider(api_key="")
    with pytest.raises(ProviderError) as exc_info:
        await tavily.search("query")
    assert "Tavily API key is not configured" in str(exc_info.value)

    brave = BraveSearchProvider(api_key="")
    with pytest.raises(ProviderError) as exc_info:
        await brave.search("query")
    assert "Brave Search API key is not configured" in str(exc_info.value)


@pytest.mark.asyncio
async def test_tavily_provider_sends_hardened_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify TavilySearchProvider sends User-Agent, Accept, and Authorization headers."""
    import httpx

    captured_request: dict[str, Any] = {}

    async def mock_post(self: Any, url: str, **kwargs: Any) -> httpx.Response:
        captured_request["url"] = url
        captured_request["json"] = kwargs.get("json")
        captured_request["headers"] = kwargs.get("headers")
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "url": "https://isro.gov.in/chandrayaan3",
                        "title": "Chandrayaan-3 Mission",
                        "content": "Mission successful",
                        "score": 0.99,
                        "published_date": "2023-08-23",
                    }
                ]
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)

    provider = TavilySearchProvider(api_key="tvly-mock-test-key")
    res = await provider.search("Chandrayaan-3", max_results=1)

    assert len(res.results) == 1
    assert captured_request["headers"] is not None
    assert captured_request["headers"]["X-Client-Source"] == "tavily-python"
    assert captured_request["headers"]["Accept"] == "application/json"
    assert captured_request["headers"]["Authorization"] == "Bearer tvly-mock-test-key"
    assert captured_request["json"]["api_key"] == "tvly-mock-test-key"


@pytest.mark.asyncio
async def test_tavily_provider_handles_html_403(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify TavilySearchProvider detects Cloudflare HTML 403 blocks."""
    import httpx

    async def mock_post(self: Any, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            403,
            text="<html><head><title>403 Forbidden</title></head><body><h1>403 Forbidden</h1></body></html>",
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)

    provider = TavilySearchProvider(api_key="tvly-mock-test-key")
    with pytest.raises(ProviderError) as exc_info:
        await provider.search("query")

    assert "Cloudflare/WAF blocked" in str(exc_info.value)
    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_manager_refuses_mock_fallback_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify SearchProviderManager raises ProviderError in production when providers fail."""
    from tathvyn.common.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "production")

    class FailingProvider(TavilySearchProvider):
        @property
        def provider_name(self) -> str:
            return "failing_tavily"

        async def search(
            self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
        ) -> SearchResponse:
            raise ProviderError("failing_tavily", "Provider is unavailable", status_code=503)

    manager = SearchProviderManager(primary_provider=FailingProvider(api_key="key"))

    with pytest.raises(ProviderError) as exc_info:
        await manager.search("Chandrayaan-3")

    assert "Refusing mock fallback" in str(exc_info.value) or "All configured search providers failed" in str(exc_info.value)
    assert exc_info.value.status_code == 502


@pytest.mark.asyncio
async def test_manager_permits_mock_fallback_in_testing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify SearchProviderManager falls back to mock only in testing or explicit opt-in."""
    from tathvyn.common.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "testing")

    class FailingProvider(TavilySearchProvider):
        @property
        def provider_name(self) -> str:
            return "failing_tavily"

        async def search(
            self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
        ) -> SearchResponse:
            raise ProviderError("failing_tavily", "Provider is unavailable", status_code=503)

    manager = SearchProviderManager(primary_provider=FailingProvider(api_key="key"))
    res = await manager.search("Chandrayaan-3", max_results=2)

    assert res.provider_name == "mock_search"
    assert len(res.results) == 2


@pytest.mark.asyncio
async def test_manager_refuses_silent_mock_fallback_in_development(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify SearchProviderManager does not fabricate example.org mock results in development."""
    from tathvyn.common.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "development")

    class FailingProvider(TavilySearchProvider):
        @property
        def provider_name(self) -> str:
            return "failing_tavily"

        async def search(
            self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
        ) -> SearchResponse:
            raise ProviderError("failing_tavily", "Provider is unavailable", status_code=503)

    manager = SearchProviderManager(primary_provider=FailingProvider(api_key="key"))
    with pytest.raises(ProviderError) as exc_info:
        await manager.search("Chicago meet conflict check")
    assert exc_info.value.status_code == 502


@pytest.mark.asyncio
async def test_providers_strip_quotes_and_whitespace() -> None:
    """Verify Tavily and Brave providers strip whitespace, newlines, and quotes from API keys."""
    tavily = TavilySearchProvider(api_key="  \'\"tvly-stripped-key\"\' \r\n")
    assert tavily.api_key == "tvly-stripped-key"

    brave = BraveSearchProvider(api_key="  \'\"brave-stripped-key\"\' \r\n")
    assert brave.api_key == "brave-stripped-key"


@pytest.mark.asyncio
async def test_search_manager_cache_separates_domain_filter_and_hits_on_fallback() -> None:
    """Verify domain_filter is keyed in cache and fallback provider results populate cache hits."""
    from tathvyn.retrieval.interfaces import SearchProvider, SearchResultItem

    class SpyProvider(SearchProvider):
        def __init__(self, name: str, should_fail: bool = False) -> None:
            self._name = name
            self._should_fail = should_fail
            self.calls: list[tuple[str, list[str] | None]] = []

        @property
        def provider_name(self) -> str:
            return self._name

        async def search(
            self,
            query: str,
            max_results: int = 5,
            domain_filter: list[str] | None = None,
        ) -> SearchResponse:
            self.calls.append((query, domain_filter))
            if self._should_fail:
                raise ProviderError(self._name, "down", status_code=503)
            domain = (domain_filter or ["example.com"])[0]
            return SearchResponse(
                query=query,
                results=[
                    SearchResultItem(
                        url=f"https://{domain}/article",
                        title=f"Title for {domain}",
                        snippet="Verified snippet",
                        provider_score=0.9,
                    )
                ],
                raw_results_count=1,
                provider_name=self._name,
                latency_ms=5,
            )

    primary = SpyProvider("primary_spy", should_fail=True)
    fallback = SpyProvider("fallback_spy", should_fail=False)
    manager = SearchProviderManager()
    manager.providers = [primary, fallback]

    res1 = await manager.search("rbi rate 2025", domain_filter=["rbi.org.in"])
    res2 = await manager.search("rbi rate 2025", domain_filter=["imf.org"])
    assert res1.results[0].url == "https://rbi.org.in/article"
    assert res2.results[0].url == "https://imf.org/article"
    assert len(fallback.calls) == 2

    # Repeating the exact domain_filter query must hit cache without calling primary or fallback again
    res1_cached = await manager.search("rbi rate 2025", domain_filter=["rbi.org.in"])
    assert res1_cached.results[0].url == "https://rbi.org.in/article"
    assert len(primary.calls) == 2
    assert len(fallback.calls) == 2


@pytest.mark.asyncio
async def test_brave_provider_applies_domain_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify BraveSearchProvider encodes domain_filter as site: operators."""
    import httpx

    captured_params: dict[str, Any] = {}

    async def mock_get(self: Any, url: str, **kwargs: Any) -> httpx.Response:
        captured_params.update(kwargs.get("params") or {})
        return httpx.Response(
            200,
            json={"web": {"results": []}},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", mock_get)
    provider = BraveSearchProvider(api_key="brave-key")
    await provider.search("repo rate", domain_filter=["rbi.org.in", "imf.org"])
    assert "site:rbi.org.in" in captured_params["q"]
    assert "site:imf.org" in captured_params["q"]


@pytest.mark.asyncio
async def test_ddg_provider_unescapes_html_and_flags_bot_challenge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify DuckDuckGoSearchProvider decodes HTML entities and rejects bot challenge pages."""
    import httpx

    from tathvyn.retrieval.providers.ddg_provider import DuckDuckGoSearchProvider

    html_ok = (
        '<div class="result"><h2 class="result__title">'
        '<a href="/l/?uddg=https%3A%2F%2Fexample.com%2Fatt">AT&amp;T&#x27;s &quot;5G&quot; rollout</a>'
        '</h2><a class="result__snippet">Revenue rose &gt; 10% &amp; counting.</a></div>'
    )

    async def mock_post_ok(self: Any, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(200, text=html_ok, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post_ok)
    ddg = DuckDuckGoSearchProvider()
    ok_res = await ddg.search("AT&T 5G")
    assert ok_res.results[0].title == 'AT&T\'s "5G" rollout'
    assert ok_res.results[0].snippet == "Revenue rose > 10% & counting."

    async def mock_post_bot(self: Any, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            200,
            text="<html><body><form id='challenge-form'><script src='/anomaly.js'></script></form></body></html>",
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post_bot)
    with pytest.raises(ProviderError):
        await ddg.search("AT&T 5G")


@pytest.mark.asyncio
async def test_gemini_provider_maps_grounding_supports_per_chunk() -> None:
    """Verify GeminiSearchProvider attaches chunk-specific grounding_supports text instead of response.text[:300]."""
    from types import SimpleNamespace

    from tathvyn.retrieval.providers.gemini_search_provider import GeminiSearchProvider

    class FakeModels:
        async def generate_content(self, **kwargs: Any) -> Any:
            chunks = [
                SimpleNamespace(web=SimpleNamespace(uri="https://rbi.org.in/pr", title="RBI Release")),
                SimpleNamespace(web=SimpleNamespace(uri="https://imf.org/weo", title="IMF WEO")),
            ]
            supports = [
                SimpleNamespace(
                    grounding_chunk_indices=[0],
                    segment=SimpleNamespace(text="RBI kept the repo rate at 6.5%."),
                ),
                SimpleNamespace(
                    grounding_chunk_indices=[1],
                    segment=SimpleNamespace(text="IMF projected 6.8% growth."),
                ),
            ]
            meta = SimpleNamespace(grounding_chunks=chunks, grounding_supports=supports)
            return SimpleNamespace(
                text="Overall summary that should not overwrite individual chunk snippets.",
                candidates=[SimpleNamespace(grounding_metadata=meta)],
            )

    provider = GeminiSearchProvider(api_key="gem-key")
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=FakeModels()))

    res = await provider.search("India growth and RBI rate")
    assert len(res.results) == 2
    assert res.results[0].snippet == "RBI kept the repo rate at 6.5%."
    assert res.results[1].snippet == "IMF projected 6.8% growth."


@pytest.mark.asyncio
async def test_search_manager_filters_low_authority_social_and_meta_domains() -> None:
    """Verify social reels and aggregator meta pages are filtered when credible results exist."""
    from tathvyn.retrieval.interfaces import SearchProvider, SearchResultItem

    class MixedResultsProvider(SearchProvider):
        @property
        def provider_name(self) -> str:
            return "mixed"

        async def search(
            self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
        ) -> SearchResponse:
            return SearchResponse(
                query=query,
                provider_name=self.provider_name,
                results=[
                    SearchResultItem(
                        url="https://www.instagram.com/reel/abc123",
                        title="Moon Reel",
                        snippet="Moon 3D model reel",
                    ),
                    SearchResultItem(
                        url="https://tavily.com/knowledge/company/xyz",
                        title="Tavily Knowledge",
                        snippet="Meta page",
                    ),
                    SearchResultItem(
                        url="https://www.isro.gov.in/chandrayaan3",
                        title="ISRO Official",
                        snippet="Chandrayaan-3 landed on 23 August 2023.",
                    ),
                ],
                latency_ms=10,
                raw_results_count=3,
            )

    manager = SearchProviderManager(primary_provider=MixedResultsProvider())
    res = await manager.search("Chandrayaan-3 landing date")
    urls = [item.url for item in res.results]
    assert urls == ["https://www.isro.gov.in/chandrayaan3"]


@pytest.mark.asyncio
async def test_gemini_search_provider_does_not_assign_whole_answer_to_unmatched_chunk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unmatched grounding chunks retain discovery URL only without pasting response.text as snippet."""
    from types import SimpleNamespace

    from tathvyn.common.enums import PassageOrigin
    from tathvyn.retrieval.providers.gemini_search_provider import GeminiSearchProvider

    fake_response = SimpleNamespace(
        text="Generated overall answer summary that must not attach to unmatched URL.",
        candidates=[
            SimpleNamespace(
                grounding_metadata=SimpleNamespace(
                    grounding_chunks=[
                        SimpleNamespace(web=SimpleNamespace(uri="https://matched.org/1", title="Matched")),
                        SimpleNamespace(web=SimpleNamespace(uri="https://unmatched.org/2", title="Unmatched")),
                    ],
                    grounding_supports=[
                        SimpleNamespace(
                            segment=SimpleNamespace(text="Matched exact grounding segment."),
                            grounding_chunk_indices=[0],
                        )
                    ],
                )
            )
        ],
    )

    class _FakeAioModels:
        async def generate_content(self, **kwargs: object) -> object:
            return fake_response

    provider = GeminiSearchProvider(api_key="fake-gemini-key")
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=_FakeAioModels()))

    resp = await provider.search("test query", max_results=5)
    assert len(resp.results) == 2
    assert resp.results[0].snippet == "Matched exact grounding segment."
    assert resp.results[0].origin == PassageOrigin.GROUNDING_SEGMENT
    assert resp.results[1].snippet == ""
    assert resp.results[1].origin == PassageOrigin.UNKNOWN


@pytest.mark.asyncio
async def test_search_manager_empty_primary_falls_back_and_preserves_provider_namespace() -> None:
    """Empty results from primary provider trigger fallback and do not falsely attribute primary_name."""
    from tathvyn.retrieval.interfaces import SearchProvider, SearchResultItem

    class EmptyProvider(SearchProvider):
        @property
        def provider_name(self) -> str:
            return "empty_primary"

        async def search(
            self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
        ) -> SearchResponse:
            return SearchResponse(
                query=query, provider_name=self.provider_name, results=[], latency_ms=5, raw_results_count=0
            )

    class SecondaryProvider(SearchProvider):
        @property
        def provider_name(self) -> str:
            return "secondary_live"

        async def search(
            self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
        ) -> SearchResponse:
            return SearchResponse(
                query=query,
                provider_name=self.provider_name,
                results=[
                    SearchResultItem(
                        url="https://apnews.com/story-1",
                        title="AP Story",
                        snippet="Verified wire report.",
                        provider_score=0.9,
                    )
                ],
                latency_ms=8,
                raw_results_count=1,
            )

    manager = SearchProviderManager()
    manager.providers = [EmptyProvider(), SecondaryProvider()]

    res = await manager.search("unique empty fallback query 123", max_results=3)
    assert res.provider_name == "secondary_live"
    assert len(res.results) == 1
    cached_res = await manager.search("unique empty fallback query 123", max_results=3)
    assert "empty_primary" not in cached_res.provider_name
    assert "secondary_live" in cached_res.provider_name
