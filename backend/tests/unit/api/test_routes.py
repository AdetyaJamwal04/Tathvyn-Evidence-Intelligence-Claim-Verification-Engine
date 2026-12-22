"""Tests for Synchronous Claim Verification REST Route."""

import pytest
from httpx import ASGITransport, AsyncClient

from tathvyn.api.app import create_app
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.models.mock import MockNLIModel, MockRerankerModel
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.retrieval.providers.mock import MockDocumentFetcher, MockSearchProvider


@pytest.mark.asyncio
async def test_sync_check_claim_fast_mode(unit_adjudicator: object) -> None:
    """Verify POST /api/v1/check returns valid verification response."""
    app = create_app()

    # Inject deterministic mock engine into app state
    search_mock = MockSearchProvider()
    fetch_mock = MockDocumentFetcher(
        custom_content_by_url={
            "https://example.org/article/1": (
                "CODATA archive: the speed of light in vacuum is 299,792,458 meters per second."
            ),
            "https://example.net/article/2": (
                "Bureau of standards states light travels in vacuum at 299,792,458 meters per second."
            ),
        },
        default_template="The speed of light in vacuum is exactly 299,792,458 meters per second.",
    )
    ev_engine = EvidenceAssessmentEngine(
        reranker=MockRerankerModel(),
        nli_model=MockNLIModel(),
        adjudicator=unit_adjudicator,  # type: ignore[arg-type]
    )
    app.state.research_engine = AdaptiveResearchEngine(
        search_provider=search_mock,
        document_fetcher=fetch_mock,
        evidence_engine=ev_engine,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        payload = {
            "claim": "The speed of light in vacuum is 299,792,458 meters per second.",
            "depth": "FAST",
        }
        response = await client.post("/api/v1/check", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["verdict"] == "SUPPORTED"
        assert data["public_label"] == "LIKELY TRUE"
        assert data["confidence"] > 0.5
        assert len(data["citations"]) >= 1
        assert data["latency_ms"] >= 0


@pytest.mark.asyncio
async def test_sync_check_unverifiable_opinion() -> None:
    """Verify POST /api/v1/check handles subjective opinion claims."""
    app = create_app()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        payload = {
            "claim": "Vanilla ice cream tastes significantly better than chocolate ice cream.",
            "depth": "FAST",
        }
        response = await client.post("/api/v1/check", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["verdict"] == "UNVERIFIABLE"
        assert data["public_label"] == "UNVERIFIABLE"
        assert data["evidence_sufficiency"] == 0.0
        assert data["sufficiency_applicable"] is False
        assert data["abstention_confidence"] is not None
        assert 0.50 <= data["confidence"] <= 0.92


@pytest.mark.asyncio
async def test_check_route_separates_cache_by_depth() -> None:
    """Verify cached FAST verdict is not returned for subsequent DEEP request on same claim."""
    from uuid import UUID

    from tathvyn.common.enums import InternalVerdict, PublicVerdict, ResearchDepth
    from tathvyn.common.models.verdict import VerdictDecision
    from tathvyn.storage.cache import CacheManager

    class CountingEngine:
        def __init__(self) -> None:
            self.calls: list[ResearchDepth] = []

        async def verify(
            self,
            claim_text: str,
            depth: ResearchDepth = ResearchDepth.STANDARD,
            request_id: UUID | None = None,
        ) -> tuple[VerdictDecision, object]:
            self.calls.append(depth)
            decision = VerdictDecision(
                verdict=InternalVerdict.SUPPORTED,
                public_label=PublicVerdict.LIKELY_TRUE,
                confidence=0.9,
                evidence_sufficiency=0.9,
                stop_reason="SUFFICIENT_EVIDENCE",
                summary_text=f"Evaluated at {depth.value}",
                citations=[],
            )
            return decision, object()

    app = create_app()
    engine = CountingEngine()
    app.state.research_engine = engine
    app.state.cache_manager = CacheManager(use_redis=False)

    claim = "Jupiter has 95 officially recognized moons in 2025."
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r1 = await client.post("/api/v1/check", json={"claim": claim, "depth": "FAST"})
        r2 = await client.post("/api/v1/check", json={"claim": claim, "depth": "DEEP"})

    assert r1.status_code == 200 and r2.status_code == 200
    assert engine.calls == [ResearchDepth.FAST, ResearchDepth.DEEP]


@pytest.mark.asyncio
async def test_lifespan_populates_shared_app_state_singletons(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify FastAPI lifespan exposes all four shared singletons on app.state."""
    from tathvyn.api.app import lifespan
    from tathvyn.api.v1 import routes
    from tathvyn.models.nli import DeBERTaNLIModel
    from tathvyn.models.reranker import BGERerankerModel
    from tathvyn.orchestration.degradation import get_degradation_controller
    from tathvyn.storage.cache import get_cache_manager

    async def noop(*args: object, **kwargs: object) -> list[object]:
        return []

    monkeypatch.setattr(DeBERTaNLIModel, "predict_batch", noop)
    monkeypatch.setattr(BGERerankerModel, "rerank", noop)

    app = create_app()
    async with lifespan(app):
        assert app.state.cache_manager is get_cache_manager()
        assert app.state.degradation_controller is get_degradation_controller()
        assert app.state.job_queue is routes.get_default_job_queue()
        assert app.state.research_engine is routes.get_default_engine()


@pytest.mark.asyncio
async def test_check_returns_503_when_circuit_breaker_open() -> None:
    """Verify /api/v1/check rejects traffic with 503 when DegradationController circuit is open."""
    from tathvyn.orchestration.degradation import DegradationController
    from tathvyn.storage.cache import CacheManager

    degradation = DegradationController()
    for _ in range(10):
        degradation.record_request(latency_seconds=1.0, success=False)
    assert degradation.is_circuit_open() is True

    app = create_app()
    app.state.degradation_controller = degradation
    app.state.cache_manager = CacheManager(use_redis=False)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/check",
            json={"claim": "Circuit breaker test claim.", "depth": "FAST"},
        )
    assert resp.status_code == 503


@pytest.mark.asyncio
async def test_stream_verify_sanitizes_internal_errors() -> None:
    """Verify /api/v1/verify/stream does not leak internal exception strings to SSE clients."""
    from collections.abc import AsyncGenerator

    from tathvyn.storage.cache import CacheManager

    class ExplodingEngine:
        async def verify_stream(self, **kwargs: object) -> AsyncGenerator[dict[str, object], None]:
            raise RuntimeError("sensitive_internal_token_xyz")
            yield {}

    app = create_app()
    app.state.research_engine = ExplodingEngine()
    app.state.cache_manager = CacheManager(use_redis=False)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/verify/stream",
            json={"claim": "Stream error sanitization check.", "depth": "FAST"},
        )
    assert resp.status_code == 200
    assert "sensitive_internal_token_xyz" not in resp.text
    assert '"stage": "FAILED"' in resp.text


@pytest.mark.asyncio
async def test_stream_verify_surfaces_client_tathvyn_error() -> None:
    """Verify /api/v1/verify/stream exposes 4xx TathvynError messages like UnsupportedLanguageError."""
    from collections.abc import AsyncGenerator

    from tathvyn.common.exceptions import UnsupportedLanguageError
    from tathvyn.storage.cache import CacheManager

    class LanguageRejectingEngine:
        async def verify_stream(self, **kwargs: object) -> AsyncGenerator[dict[str, object], None]:
            raise UnsupportedLanguageError("es", 0.96)
            yield {}

    app = create_app()
    app.state.research_engine = LanguageRejectingEngine()
    app.state.cache_manager = CacheManager(use_redis=False)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/verify/stream",
            json={"claim": "La velocidad de la luz.", "depth": "FAST"},
        )
    assert resp.status_code == 200
    assert "English claims only" in resp.text
    assert '"error_code": "UNSUPPORTED_LANGUAGE"' in resp.text


@pytest.mark.asyncio
async def test_wildcard_cors_disables_credentials_and_optional_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify wildcard CORS disables allow_credentials and optional TATHVYN_API_KEY gates verification routes."""
    from pydantic import SecretStr

    from tathvyn.common.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "cors_origins", ["*"])
    monkeypatch.setattr(settings, "api_key", SecretStr("my-secret-api-key"))

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        cors_resp = await client.options(
            "/api/v1/health/live",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
        )
        assert cors_resp.headers.get("access-control-allow-origin") == "*"
        assert cors_resp.headers.get("access-control-allow-credentials") != "true"

        live = await client.get("/api/v1/health/live")
        assert live.status_code == 200

        unauth = await client.post(
            "/api/v1/check",
            json={"claim": "Auth check claim", "depth": "FAST"},
        )
        assert unauth.status_code == 401

        auth_poll = await client.get(
            "/api/v1/research/00000000-0000-0000-0000-000000000000",
            headers={"Authorization": "Bearer my-secret-api-key"},
        )
        assert auth_poll.status_code == 404
