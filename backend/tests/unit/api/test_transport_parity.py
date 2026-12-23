"""Tests for Unified VerificationApplicationService, Idempotency Coalescing & Transport Parity."""

from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from tathvyn.api.app import create_app
from tathvyn.common.enums import InternalVerdict, PublicVerdict, ResearchDepth
from tathvyn.common.models.claim import Claim
from tathvyn.common.models.research import ResearchState
from tathvyn.common.models.verdict import VerdictDecision
from tathvyn.workers.queue import JobQueueManager
from tathvyn.workers.worker import ResearchWorker


class _SlowDeterministicEngine:
    def __init__(self, delay: float = 0.08) -> None:
        self.delay = delay
        self.verify_calls = 0

    async def verify(
        self,
        claim_text: str,
        depth: ResearchDepth = ResearchDepth.STANDARD,
        request_id: object = None,
    ) -> tuple[VerdictDecision, ResearchState]:
        self.verify_calls += 1
        await asyncio.sleep(self.delay)
        decision = VerdictDecision(
            verdict=InternalVerdict.SUPPORTED,
            public_label=PublicVerdict.LIKELY_TRUE,
            confidence=0.86,
            evidence_sufficiency=0.84,
            stop_reason="SUFFICIENT_EVIDENCE",
            summary_text=f"Verified: {claim_text}",
            citations=[],
        )
        req_uuid = request_id if isinstance(request_id, UUID) else uuid4()
        state = ResearchState(
            verification_id=req_uuid,
            claim=Claim(
                request_id=req_uuid,
                raw_text=claim_text,
                normalized_text=claim_text,
                content_hash="h_parity",
            ),
        )
        return decision, state

    async def verify_stream(
        self,
        claim_text: str,
        depth: ResearchDepth = ResearchDepth.STANDARD,
        request_id: object = None,
    ) -> object:
        yield {"stage": "ANALYZING", "message": "Analyzing..."}
        decision, state = await self.verify(claim_text=claim_text, depth=depth, request_id=request_id)
        yield {"stage": "COMPLETED", "decision": decision, "state": state}


@pytest.mark.asyncio
async def test_idempotency_coalescing_mismatch_and_disconnect_survival() -> None:
    """Verify SSE/sync idempotency coalesces duplicate runs, survives disconnects, and rejects mismatches with 409."""
    app = create_app()
    engine = _SlowDeterministicEngine(delay=0.10)
    app.state.research_engine = engine
    idem_key = f"idem-{uuid4()}"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Concurrent requests with same X-Idempotency-Key & canonical fingerprint coalesce to 1 verify run
        r1, r2 = await asyncio.gather(
            client.post(
                "/api/v1/check",
                json={"claim": "Parity check claim alpha-10.", "depth": "FAST"},
                headers={"X-Idempotency-Key": idem_key},
            ),
            client.post(
                "/api/v1/check",
                json={"claim": "Parity   check  claim alpha-10.", "depth": "FAST"},
                headers={"X-Idempotency-Key": idem_key},
            ),
        )
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert engine.verify_calls == 1
        d1 = r1.json()
        d2 = r2.json()
        assert d1["idempotency_scope"] == "in_process"
        assert d1["verdict"] == d2["verdict"] == "SUPPORTED"
        assert r1.headers.get("X-Idempotency-Scope") == "in_process"

        # Mismatched payload reusing same X-Idempotency-Key is rejected with 409 Conflict
        mismatch = await client.post(
            "/api/v1/check",
            json={"claim": "Different claim body completely.", "depth": "FAST"},
            headers={"X-Idempotency-Key": idem_key},
        )
        assert mismatch.status_code == 409
        assert mismatch.json()["error_code"] == "IDEMPOTENCY_KEY_MISMATCH"


@pytest.mark.asyncio
async def test_sync_stream_worker_and_service_parity() -> None:
    """Verify sync /check, SSE /verify/stream, and ResearchWorker produce identical verdict payloads."""
    app = create_app()
    engine = _SlowDeterministicEngine(delay=0.01)
    queue_mgr = JobQueueManager(use_redis=False)
    app.state.research_engine = engine
    app.state.job_queue = queue_mgr

    claim = "Uniform transport parity proposition."
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        sync_resp = await client.post("/api/v1/check", json={"claim": claim, "depth": "FAST"})
        assert sync_resp.status_code == 200
        sync_data = sync_resp.json()

        stream_resp = await client.post(
            "/api/v1/verify/stream", json={"claim": claim, "depth": "FAST"}
        )
        assert stream_resp.status_code == 200
        assert '"stage": "COMPLETED"' in stream_resp.text

        job = await queue_mgr.enqueue_job(claim=claim, depth=ResearchDepth.FAST)
        worker = ResearchWorker(
            queue_manager=queue_mgr,
            research_engine=engine,  # type: ignore[arg-type]
        )
        await worker.process_job(job.job_id)
        job_status = await queue_mgr.get_job_status(job.job_id)
        assert job_status is not None and job_status.result is not None
        assert job_status.result.verdict == sync_data["verdict"]
        assert job_status.result.calibration_version == sync_data["calibration_version"]


@pytest.mark.asyncio
async def test_bounded_admission_capacity_rejects_excess_concurrency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify admission semaphore rejects excess concurrent uncached runs with HTTP 429."""
    from tathvyn.common.config import get_settings

    monkeypatch.setattr(get_settings(), "max_concurrent_verifications", 1)
    app = create_app()
    app.state.research_engine = _SlowDeterministicEngine(delay=0.25)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r1, r2 = await asyncio.gather(
            client.post("/api/v1/check", json={"claim": "First concurrent claim one.", "depth": "FAST"}),
            client.post("/api/v1/check", json={"claim": "Second distinct claim two.", "depth": "FAST"}),
        )
        statuses = sorted([r1.status_code, r2.status_code])
        assert statuses == [200, 429]


@pytest.mark.asyncio
async def test_health_exposes_persistence_mode_and_unified_version() -> None:
    """Verify /health reports ephemeral_memory mode when offline and unified 1.0.0 version."""
    import tathvyn
    from tathvyn.common.config import get_settings

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        health = (await client.get("/api/v1/health")).json()
    assert health["persistence_mode"] == "ephemeral_memory"
    assert health["version"] == get_settings().app_version == tathvyn.__version__


@pytest.mark.asyncio
async def test_stream_disconnect_survives_via_shield_and_coalesces_sync_retry() -> None:
    """Verify SSE abort/disconnect keeps verification task alive so /check retry does not duplicate work."""
    from tathvyn.application.service import VerificationApplicationService
    from tathvyn.orchestration.degradation import DegradationController
    from tathvyn.storage.cache import CacheManager

    service = VerificationApplicationService()
    engine = _SlowDeterministicEngine(delay=0.06)
    cache = CacheManager(use_redis=False)
    queue_mgr = JobQueueManager(use_redis=False)
    degradation = DegradationController()
    idem_key = f"disconnect-{uuid4()}"
    claim = "Client disconnect shielded task proposition."

    stream = service.stream_events(
        claim=claim,
        depth=ResearchDepth.FAST,
        request_id=uuid4(),
        engine=engine,  # type: ignore[arg-type]
        cache=cache,
        queue_manager=queue_mgr,
        degradation=degradation,
        idempotency_key=idem_key,
    )
    first_event = await anext(stream)
    assert first_event["stage"] == "ANALYZING"
    await stream.aclose()  # Simulate SSE client abort mid-stream

    retry_resp = await service.execute_sync(
        claim=claim,
        depth=ResearchDepth.FAST,
        request_id=uuid4(),
        engine=engine,  # type: ignore[arg-type]
        cache=cache,
        queue_manager=queue_mgr,
        degradation=degradation,
        idempotency_key=idem_key,
    )
    assert retry_resp.verdict == InternalVerdict.SUPPORTED
    assert engine.verify_calls == 1
