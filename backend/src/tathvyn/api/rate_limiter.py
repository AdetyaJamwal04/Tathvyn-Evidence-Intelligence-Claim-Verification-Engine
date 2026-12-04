"""Sliding-Window Rate Limiting Subsystem and Middleware.

Enforces per-client IP request ceilings with RFC-7807 problem details,
standard HTTP rate-limiting headers, trusted proxy validation, and LRU pruning.
"""

from __future__ import annotations

import time
from collections import OrderedDict, deque

from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from tathvyn.api.schemas import RFC7807ProblemDetails
from tathvyn.common.logging import get_logger

logger = get_logger("rate_limiter")

DEFAULT_MAX_CLIENTS = 10000
DEFAULT_TRUSTED_PROXIES = {"127.0.0.1", "::1", "localhost"}


class RateLimiter:
    """In-memory sliding-window log rate limiter with bounded LRU eviction."""

    def __init__(self, max_clients: int = DEFAULT_MAX_CLIENTS) -> None:
        # client_id -> deque of request timestamps
        self._clients: OrderedDict[str, deque[float]] = OrderedDict()
        self.max_clients = max_clients

    def is_allowed(
        self,
        client_id: str,
        max_requests: int = 60,
        window_seconds: int = 60,
    ) -> tuple[bool, int, int]:
        """Check if request is permitted under sliding window.

        Args:
            client_id: Client identifier (IP address or API token).
            max_requests: Maximum allowable requests within window.
            window_seconds: Window duration in seconds.

        Returns:
            tuple[bool, int, int]: (is_allowed, remaining_requests, retry_after_seconds)
        """
        now = time.time()
        window_start = now - window_seconds

        timestamps = self._clients.get(client_id)
        if timestamps is None:
            # Enforce max client capacity to prevent unbounded memory growth
            if len(self._clients) >= self.max_clients:
                self._clients.popitem(last=False)
            timestamps = deque()
            self._clients[client_id] = timestamps

        # Purge timestamps outside the active sliding window
        while timestamps and timestamps[0] <= window_start:
            timestamps.popleft()

        # Move client to end for LRU recency
        self._clients.move_to_end(client_id)

        if len(timestamps) >= max_requests:
            oldest = timestamps[0]
            retry_after = max(1, int(oldest + window_seconds - now))
            return False, 0, retry_after

        # Record current request timestamp
        timestamps.append(now)
        remaining = max(0, max_requests - len(timestamps))
        return True, remaining, 0

    def clear(self) -> None:
        """Clear all rate limit state."""
        self._clients.clear()


class RateLimitMiddleware:
    """Pure ASGI middleware enforcing rate limits on mutating verification endpoints without buffering streams."""

    def __init__(
        self,
        app: ASGIApp,
        rate_limiter: RateLimiter | None = None,
        max_requests: int = 60,
        window_seconds: int = 60,
        trusted_proxies: set[str] | None = None,
    ) -> None:
        self.app = app
        self.rate_limiter = rate_limiter or RateLimiter()
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.trusted_proxies = trusted_proxies or DEFAULT_TRUSTED_PROXIES

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", ""))
        is_limited_route = method in ("POST", "PUT", "PATCH") and (
            path.startswith("/api/v1/check")
            or path.startswith("/api/v1/research")
            or path.startswith("/api/v1/verify")
        )
        if not is_limited_route:
            await self.app(scope, receive, send)
            return

        client_info = scope.get("client")
        direct_ip = client_info[0] if client_info else "127.0.0.1"
        headers = Headers(scope=scope)
        if direct_ip in self.trusted_proxies and "x-forwarded-for" in headers:
            forwarded_hops = [h.strip() for h in headers.get("x-forwarded-for", "").split(",") if h.strip()]
            client_ip = next(
                (hop for hop in reversed(forwarded_hops) if hop not in self.trusted_proxies),
                direct_ip,
            )
        else:
            client_ip = direct_ip

        allowed, remaining, retry_after = self.rate_limiter.is_allowed(
            client_id=client_ip,
            max_requests=self.max_requests,
            window_seconds=self.window_seconds,
        )

        if not allowed:
            logger.warning(
                "Rate limit exceeded",
                client_ip=client_ip,
                path=path,
                retry_after=retry_after,
            )
            problem = RFC7807ProblemDetails(
                type="https://Tathvyn.org/errors/rate-limit-exceeded",
                title="Too Many Requests",
                status=429,
                detail=f"Rate limit exceeded. Please retry after {retry_after} seconds.",
                instance=path,
                error_code="RATE_LIMIT_EXCEEDED",
            )
            error_response = JSONResponse(
                status_code=429,
                content=problem.model_dump(mode="json", exclude_none=True),
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(self.max_requests),
                    "X-RateLimit-Remaining": "0",
                },
            )
            await error_response(scope, receive, send)
            return

        async def send_with_rate_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                resp_headers = MutableHeaders(scope=message)
                resp_headers["X-RateLimit-Limit"] = str(self.max_requests)
                resp_headers["X-RateLimit-Remaining"] = str(remaining)
            await send(message)

        await self.app(scope, receive, send_with_rate_headers)
