"""Brave Search API Provider Implementation."""

import time
from typing import Any

import httpx

from tathvyn.common.config import get_settings
from tathvyn.common.exceptions import ProviderError, ProviderRateLimitError
from tathvyn.common.logging import get_logger
from tathvyn.retrieval.interfaces import SearchProvider, SearchResponse, SearchResultItem
from tathvyn.retrieval.providers._http import LoopBoundAsyncClient

logger = get_logger("brave_provider")

BRAVE_API_URL = "https://api.search.brave.com/res/v1/web/search"


class BraveSearchProvider(SearchProvider):
    """SearchProvider implementing Brave Search API."""

    def __init__(self, api_key: str | None = None) -> None:
        settings = get_settings()
        raw_key = (
            api_key if api_key is not None else settings.brave_search_api_key.get_secret_value()
        )
        self.api_key = raw_key.strip().strip("'\"").strip() if raw_key else ""
        self._http = LoopBoundAsyncClient(timeout=10.0, follow_redirects=True)

    @property
    def provider_name(self) -> str:
        return "brave"

    async def search(
        self,
        query: str,
        max_results: int = 5,
        domain_filter: list[str] | None = None,
    ) -> SearchResponse:
        if not self.api_key:
            raise ProviderError(
                self.provider_name, "Brave Search API key is not configured.", status_code=500
            )

        start_time = time.perf_counter()
        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "X-Subscription-Token": self.api_key,
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
            ),
        }
        effective_query = query
        if domain_filter:
            domains_str = " OR ".join(f"site:{d}" for d in domain_filter)
            effective_query = f"{query} ({domains_str})"

        params: dict[str, Any] = {
            "q": effective_query,
            "count": min(max_results, 20),
        }

        client = await self._http.get()
        try:
            response = await client.get(BRAVE_API_URL, headers=headers, params=params)
            if response.status_code == 429:
                raise ProviderRateLimitError(self.provider_name)
            if response.status_code != 200:
                raise ProviderError(
                    self.provider_name,
                    f"HTTP {response.status_code}: {response.text}",
                    status_code=response.status_code,
                )

            data = response.json()
            latency_ms = int((time.perf_counter() - start_time) * 1000)

            items: list[SearchResultItem] = []
            web_results = data.get("web", {}).get("results", [])
            for res in web_results:
                items.append(
                    SearchResultItem(
                        url=res.get("url", ""),
                        title=res.get("title", ""),
                        snippet=res.get("description", ""),
                        provider_score=0.85,
                        published_date=res.get("page_age"),
                    )
                )

            logger.info(
                "Brave search executed successfully",
                query=query,
                results_count=len(items),
                latency_ms=latency_ms,
            )

            return SearchResponse(
                query=query,
                provider_name=self.provider_name,
                results=items,
                latency_ms=latency_ms,
                raw_results_count=len(items),
            )

        except httpx.HTTPError as e:
            raise ProviderError(
                self.provider_name, f"Network error during Brave search: {e}", status_code=502
            ) from e
