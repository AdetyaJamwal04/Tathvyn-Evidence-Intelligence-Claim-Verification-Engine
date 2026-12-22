"""Search Provider Manager with Automatic Fallback.

Coordinates multi-provider execution across Tavily, Brave Search, and Mocks.
"""

import asyncio

from tathvyn.common.config import get_settings
from tathvyn.common.exceptions import ProviderError, ProviderRateLimitError
from tathvyn.common.logging import get_logger
from tathvyn.evidence.provenance import is_low_authority_domain
from tathvyn.retrieval.interfaces import SearchProvider, SearchResponse, SearchResultItem
from tathvyn.retrieval.providers.brave_provider import BraveSearchProvider
from tathvyn.retrieval.providers.ddg_provider import DuckDuckGoSearchProvider
from tathvyn.retrieval.providers.gemini_search_provider import GeminiSearchProvider
from tathvyn.retrieval.providers.mock import MockSearchProvider
from tathvyn.retrieval.providers.tavily_provider import TavilySearchProvider
from tathvyn.storage.cache import get_cache_manager

logger = get_logger("search_manager")


class SearchProviderManager:
    """Manages search provider selection, caching, retries, and parallel routing."""

    def __init__(self, primary_provider: SearchProvider | None = None) -> None:
        settings = get_settings()
        self.settings = settings
        self.providers: list[SearchProvider] = []
        self.cache_manager = get_cache_manager()

        if primary_provider:
            self.providers.append(primary_provider)
        else:
            # Register Tavily if API key is present
            if settings.tavily_api_key.get_secret_value():
                self.providers.append(TavilySearchProvider())
            # Register Gemini Google Search Grounding if API key is present
            if settings.gemini_api_key.get_secret_value():
                self.providers.append(GeminiSearchProvider())
            # Register Brave if API key is present
            if settings.brave_search_api_key.get_secret_value():
                self.providers.append(BraveSearchProvider())
            # Always register DuckDuckGo as resilient live web fallback
            self.providers.append(DuckDuckGoSearchProvider())

    async def search(
        self,
        query: str,
        max_results: int = 5,
        domain_filter: list[str] | None = None,
    ) -> SearchResponse:
        """Execute search with caching and automatic fallback to secondary providers."""
        primary_name = self.providers[0].provider_name if self.providers else "mock"
        domain_key = (
            ",".join(sorted(d.strip().lower() for d in domain_filter if d.strip()))
            if domain_filter
            else ""
        )
        scoped_query = f"{query.strip()}|domains={domain_key}" if domain_key else query

        # Check Cache
        cached_results = await self.cache_manager.get_cached_search_results(
            scoped_query, primary_name
        )
        if cached_results is not None:
            logger.info("Search query served from cache", query=query, results_count=len(cached_results))
            return SearchResponse(
                query=query,
                results=cached_results[:max_results],
                raw_results_count=len(cached_results),
                provider_name=f"{primary_name}_cached",
                latency_ms=1,
            )

        for provider in self.providers:
            try:
                logger.info(
                    "Dispatching search query", provider=provider.provider_name, query=query
                )
                response = await asyncio.wait_for(
                    provider.search(
                        query, max_results=max_results, domain_filter=domain_filter
                    ),
                    timeout=10.0,
                )
                # Filter out social/quiz/meta noise when credible results remain
                if response.results:
                    credible = [
                        r for r in response.results if not is_low_authority_domain(r.url)
                    ]
                    if credible:
                        response.results = credible
                # Store under the manager primary namespace so fallback hits populate subsequent lookups
                if response.results:
                    await self.cache_manager.set_cached_search_results(
                        scoped_query, primary_name, response.results
                    )
                return response
            except (ProviderRateLimitError, ProviderError, TimeoutError) as e:
                logger.warning(
                    "Search provider failed or timed out, attempting fallback",
                    provider=provider.provider_name,
                    error=str(e),
                )
                continue

        # If all registered providers failed:
        current_settings = get_settings()
        if current_settings.environment == "testing" or current_settings.allow_mock_fallback:
            logger.warning("All configured search providers failed. Using opt-in mock fallback.")
            mock = MockSearchProvider()
            return await mock.search(query, max_results=max_results, domain_filter=domain_filter)

        logger.error(
            "All configured search providers failed; refusing silent mock fallback.",
            environment=current_settings.environment,
        )
        raise ProviderError(
            "search_manager",
            "All configured search providers failed. Real evidence could not be retrieved.",
            status_code=502,
        )

    async def search_parallel(
        self,
        queries: list[str],
        max_results_per_query: int = 5,
        timeout_seconds: float = 8.0,
    ) -> list[SearchResultItem]:
        """Execute multiple search queries concurrently with partial-result timeout protection."""
        if not queries:
            return []

        tasks = [
            asyncio.create_task(self.search(query=q, max_results=max_results_per_query))
            for q in queries
        ]

        done, pending = await asyncio.wait(tasks, timeout=timeout_seconds)
        if pending:
            logger.warning(
                "Parallel search queries partially timed out",
                timeout_seconds=timeout_seconds,
                completed=len(done),
                timed_out=len(pending),
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

        all_results: list[SearchResultItem] = []
        seen_urls: set[str] = set()

        for task in tasks:
            if task not in done or task.cancelled():
                continue
            exc = task.exception()
            if exc is not None:
                logger.warning("Parallel search task failed", error=str(exc))
                continue
            res = task.result()
            if isinstance(res, SearchResponse):
                for item in res.results:
                    if item.url not in seen_urls:
                        seen_urls.add(item.url)
                        all_results.append(item)

        return all_results
