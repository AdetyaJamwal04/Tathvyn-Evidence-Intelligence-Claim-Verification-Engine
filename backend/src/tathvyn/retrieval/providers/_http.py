"""Shared event-loop-aware httpx.AsyncClient pooling for search providers."""

from __future__ import annotations

import asyncio

import httpx


class LoopBoundAsyncClient:
    """Reuses a pooled httpx.AsyncClient within the active asyncio event loop."""

    def __init__(self, timeout: float = 10.0, follow_redirects: bool = True) -> None:
        self._timeout = timeout
        self._follow_redirects = follow_redirects
        self._client: httpx.AsyncClient | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    async def get(self) -> httpx.AsyncClient:
        """Return an open httpx.AsyncClient bound to the current running loop."""
        loop = asyncio.get_running_loop()
        if self._client is None or self._client.is_closed or self._loop is not loop:
            if self._client is not None and not self._client.is_closed and self._loop is loop:
                await self._client.aclose()
            self._client = httpx.AsyncClient(
                timeout=self._timeout,
                follow_redirects=self._follow_redirects,
                limits=httpx.Limits(max_keepalive_connections=10, max_connections=25),
            )
            self._loop = loop
        return self._client
