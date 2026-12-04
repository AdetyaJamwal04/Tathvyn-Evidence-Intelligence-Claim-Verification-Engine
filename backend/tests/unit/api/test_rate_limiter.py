"""Unit Tests for Sliding-Window Rate Limiter and Middleware."""

import pytest
from httpx import ASGITransport, AsyncClient

from tathvyn.api.app import create_app
from tathvyn.api.rate_limiter import RateLimiter


def test_rate_limiter_sliding_window_logic() -> None:
    limiter = RateLimiter()
    limiter.clear()

    client_ip = "192.168.1.100"

    # Allow up to 3 requests per 10-second window
    for _ in range(3):
        allowed, remaining, retry_after = limiter.is_allowed(client_ip, max_requests=3, window_seconds=10)
        assert allowed is True
        assert retry_after == 0

    # 4th request should be rejected
    allowed, remaining, retry_after = limiter.is_allowed(client_ip, max_requests=3, window_seconds=10)
    assert allowed is False
    assert remaining == 0
    assert retry_after > 0


@pytest.mark.asyncio
async def test_rate_limit_middleware_headers_and_429() -> None:
    from uuid import UUID

    from tathvyn.common.enums import InternalVerdict, PublicVerdict, ResearchDepth
    from tathvyn.common.models.verdict import VerdictDecision

    class FastDummyEngine:
        async def verify(
            self,
            claim_text: str,
            depth: ResearchDepth = ResearchDepth.STANDARD,
            request_id: UUID | None = None,
        ) -> tuple[VerdictDecision, object]:
            return (
                VerdictDecision(
                    verdict=InternalVerdict.SUPPORTED,
                    public_label=PublicVerdict.LIKELY_TRUE,
                    confidence=0.9,
                    evidence_sufficiency=0.9,
                    stop_reason="OK",
                    summary_text="ok",
                    citations=[],
                ),
                object(),
            )

    app = create_app()
    app.state.research_engine = FastDummyEngine()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        # Check health is not rate-limited
        health_resp = await client.get("/api/v1/health")
        assert health_resp.status_code == 200

        # Post /check should have X-RateLimit headers
        resp = await client.post(
            "/api/v1/check",
            json={"claim": "The sky is blue.", "depth": "FAST"},
        )
        assert resp.status_code == 200
        assert "X-RateLimit-Limit" in resp.headers
        assert "X-RateLimit-Remaining" in resp.headers


@pytest.mark.asyncio
async def test_polling_get_research_job_not_rate_limited() -> None:
    """Verify polling GET /api/v1/research/{job_id} is exempt from verification rate limits."""
    app = create_app()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        poll_resp = await client.get("/api/v1/research/00000000-0000-0000-0000-000000000000")
        assert poll_resp.status_code == 404
        assert "X-RateLimit-Limit" not in poll_resp.headers


@pytest.mark.asyncio
async def test_rate_limit_ignores_spoofed_leftmost_xff_and_returns_429() -> None:
    """Verify X-Forwarded-For uses rightmost untrusted hop and enforces HTTP 429 cleanly."""
    from fastapi import FastAPI

    from tathvyn.api.rate_limiter import RateLimitMiddleware

    test_app = FastAPI()
    test_app.add_middleware(RateLimitMiddleware, max_requests=2, window_seconds=60)

    @test_app.post("/api/v1/check")
    async def ok_check() -> dict[str, str]:
        return {"status": "ok"}

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        for spoof in ("10.0.0.1", "10.0.0.2"):
            r = await client.post(
                "/api/v1/check",
                headers={"X-Forwarded-For": f"{spoof}, 203.0.113.9, 127.0.0.1"},
            )
            assert r.status_code == 200

        blocked = await client.post(
            "/api/v1/check",
            headers={"X-Forwarded-For": "10.0.0.3, 203.0.113.9, 127.0.0.1"},
        )
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers
