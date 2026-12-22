"""Search Provider Manager with Automatic Fallback.

Coordinates multi-provider execution across Tavily, Brave Search, and Mocks.
"""

import asyncio

from tathvyn.common.config import get_settings
from tathvyn.common.exceptions import ProviderError, ProviderRateLimitError
from tathvyn.common.logging import get_logger
from tathvyn.evidence.provenance import is_low_authority_domain
from tathvyn.retrieval.fusion import fuse_search_results_rrf
from tathvyn.retrieval.interfaces import SearchProvider, SearchResponse, SearchResultItem
from tathvyn.retrieval.providers.brave_provider import BraveSearchProvider
from tathvyn.retrieval.providers.ddg_provider import DuckDuckGoSearchProvider
from tathvyn.retrieval.providers.gemini_search_provider import GeminiSearchProvider
from tathvyn.retrieval.providers.mock import MockSearchProvider
from tathvyn.retrieval.providers.tavily_provider import TavilySearchProvider
from tathvyn.storage.cache import get_cache_manager

logger = get_logger("search_manager")


class SearchProviderManager:
    """Manages search provider selection, caching, retries, failover, and selective RRF fusion."""

    def __init__(self, primary_provider: SearchProvider | None = None) -> None:
        settings = get_settings()
        self.settings = settings
        self.providers: list[SearchProvider] = []
        self.cache_manager = get_cache_manager()

        if primary_provider:
            self.providers.append(primary_provider)
        else:
            if settings.tavily_api_key.get_secret_value():
                self.providers.append(TavilySearchProvider())
            if settings.gemini_api_key.get_secret_value():
                self.providers.append(GeminiSearchProvider())
            if settings.brave_search_api_key.get_secret_value():
                self.providers.append(BraveSearchProvider())
            self.providers.append(DuckDuckGoSearchProvider())

    def _cache_namespace(self, max_results: int, diverse: bool = False) -> str:
        chain = ",".join(p.provider_name for p in self.providers) or "none"
        mode = "diverse" if diverse else "single"
        return f"{chain}|{mode}|max={max_results}"

    async def search(
        self,
        query: str,
        max_results: int = 5,
        domain_filter: list[str] | None = None,
        use_multi_provider: bool = False,
    ) -> SearchResponse:
        """Execute search with accurate provider attribution, empty failover, and optional RRF fusion."""
        domain_key = (
            ",".join(sorted(d.strip().lower() for d in domain_filter if d.strip()))
            if domain_filter
            else ""
        )
        scoped_query = f"{query.strip()}|domains={domain_key}" if domain_key else query
        cache_ns = self._cache_namespace(max_results, diverse=use_multi_provider)

        cached_results = await self.cache_manager.get_cached_search_results(
            scoped_query, cache_ns
        )
        if cached_results is not None:
            actual_provs = list(
                dict.fromkeys(
                    p
                    for item in cached_results
                    for p in (item.discovered_by or [])
                    if p
                )
            )
            cached_name = (
                f"{'+'.join(actual_provs)}_cached"
                if actual_provs
                else f"{self.providers[0].provider_name if self.providers else 'search'}_cached"
            )
            logger.info("Search query served from cache", query=query, results_count=len(cached_results))
            return SearchResponse(
                query=query,
                results=cached_results[:max_results],
                raw_results_count=len(cached_results),
                provider_name=cached_name,
                latency_ms=1,
            )

        if use_multi_provider and len(self.providers) > 1:
            return await self._search_multi_provider_rrf(
                query=query,
                scoped_query=scoped_query,
                cache_ns=cache_ns,
                max_results=max_results,
                domain_filter=domain_filter,
            )

        had_empty_success = False
        last_empty_provider = self.providers[0].provider_name if self.providers else "none"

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
                if response.results:
                    credible = [
                        r for r in response.results if not is_low_authority_domain(r.url)
                    ]
                    filtered = credible if credible else response.results
                    tagged = [
                        r.model_copy(
                            update={"discovered_by": list(dict.fromkeys([*r.discovered_by, provider.provider_name]))}
                        )
                        for r in filtered
                    ]
                    response = response.model_copy(
                        update={"results": tagged, "raw_results_count": len(tagged)}
                    )
                    await self.cache_manager.set_cached_search_results(
                        scoped_query, cache_ns, tagged
                    )
                    return response

                had_empty_success = True
                last_empty_provider = provider.provider_name
                logger.info(
                    "Search provider returned empty results, attempting next provider",
                    provider=provider.provider_name,
                    query=query,
                )
                continue
            except (ProviderRateLimitError, ProviderError, TimeoutError) as e:
                logger.warning(
                    "Search provider failed or timed out, attempting fallback",
                    provider=provider.provider_name,
                    error=str(e),
                )
                continue

        if had_empty_success:
            return SearchResponse(
                query=query,
                provider_name=last_empty_provider,
                results=[],
                latency_ms=1,
                raw_results_count=0,
            )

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

    async def _search_multi_provider_rrf(
        self,
        query: str,
        scoped_query: str,
        cache_ns: str,
        max_results: int,
        domain_filter: list[str] | None,
    ) -> SearchResponse:
        """Query top diverse providers in parallel and fuse rankings with RRF."""
        selected = self.providers[:2]
        tasks = [
            asyncio.wait_for(
                p.search(query, max_results=max_results, domain_filter=domain_filter),
                timeout=10.0,
            )
            for p in selected
        ]
        raw_responses = await asyncio.gather(*tasks, return_exceptions=True)
        valid: list[SearchResponse] = []
        for resp in raw_responses:
            if isinstance(resp, SearchResponse) and resp.results:
                credible = [r for r in resp.results if not is_low_authority_domain(r.url)]
                items = credible if credible else resp.results
                valid.append(resp.model_copy(update={"results": items}))

        if valid:
            fused_items, contrib = fuse_search_results_rrf(valid, max_results=max_results)
            await self.cache_manager.set_cached_search_results(
                scoped_query, cache_ns, fused_items
            )
            return SearchResponse(
                query=query,
                provider_name="+".join(contrib),
                results=fused_items,
                latency_ms=max((r.latency_ms for r in valid), default=1),
                raw_results_count=len(fused_items),
            )

        return await self.search(
            query=query,
            max_results=max_results,
            domain_filter=domain_filter,
            use_multi_provider=False,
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
