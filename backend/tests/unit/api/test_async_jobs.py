"""Tests for Asynchronous Deep Research Dispatch and Polling."""

import contextlib

import pytest
from httpx import ASGITransport, AsyncClient

from tathvyn.api.app import create_app
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.models.mock import MockNLIModel, MockRerankerModel
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.retrieval.providers.mock import MockDocumentFetcher, MockSearchProvider


@pytest.mark.asyncio
async def test_async_job_dispatch_and_polling() -> None:
    """Verify POST /api/v1/research enqueues job and GET /api/v1/research/{id} polls status."""
    app = create_app()

    search_mock = MockSearchProvider()
    fetch_mock = MockDocumentFetcher(
        default_template="Alexander Fleming discovered penicillin in 1928 at St. Mary's Hospital."
    )
    ev_engine = EvidenceAssessmentEngine(
        reranker=MockRerankerModel(),
        nli_model=MockNLIModel(),
    )
    app.state.research_engine = AdaptiveResearchEngine(
        search_provider=search_mock,
        document_fetcher=fetch_mock,
        evidence_engine=ev_engine,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Enqueue Job
        payload = {
            "claim": "Alexander Fleming discovered penicillin in 1928.",
            "depth": "DEEP",
        }
        dispatch_resp = await client.post("/api/v1/research", json=payload)
        assert dispatch_resp.status_code == 202
        dispatch_data = dispatch_resp.json()
        job_id = dispatch_data["job_id"]
        assert dispatch_data["status"] == "QUEUED"
        assert f"/api/v1/research/{job_id}" in dispatch_data["polling_url"]

        # 2. Poll Job Status
        poll_resp = await client.get(f"/api/v1/research/{job_id}")
        assert poll_resp.status_code == 200
        poll_data = poll_resp.json()
        assert poll_data["job_id"] == job_id
        assert poll_data["status"] in ("QUEUED", "PROCESSING", "COMPLETED")


@pytest.mark.asyncio
async def test_nonexistent_job_returns_404() -> None:
    """Verify polling unknown job ID returns HTTP 404."""
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/research/00000000-0000-0000-0000-000000000000")
        assert response.status_code == 404


@pytest.mark.asyncio
async def test_worker_run_loop_and_dequeue() -> None:
    import asyncio

    from tathvyn.common.enums import ResearchDepth
    from tathvyn.workers.queue import JobQueueManager
    from tathvyn.workers.worker import ResearchWorker

    queue_manager = JobQueueManager(use_redis=False)
    worker = ResearchWorker(queue_manager=queue_manager)

    # Test enqueue and dequeue
    job_resp = await queue_manager.enqueue_job(claim="Test loop claim", depth=ResearchDepth.FAST)
    assert job_resp.job_id is not None

    dequeued_id = await queue_manager.dequeue_job(timeout=0.1)
    assert dequeued_id == job_resp.job_id

    # Test run_loop stop and cancellation
    loop_task = asyncio.create_task(worker.run_loop(poll_interval=0.05))
    await asyncio.sleep(0.1)
    worker.stop()
    await asyncio.sleep(0.1)
    loop_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await loop_task
    assert worker._running is False


@pytest.mark.asyncio
async def test_concurrent_try_claim_job_allows_only_one_worker() -> None:
    """Verify atomic job claim ensures duplicate workers cannot run the same job twice."""
    import asyncio
    from uuid import UUID

    from tathvyn.common.enums import InternalVerdict, PublicVerdict, ResearchDepth
    from tathvyn.common.models.verdict import VerdictDecision
    from tathvyn.workers.queue import JobQueueManager
    from tathvyn.workers.worker import ResearchWorker

    queue_manager = JobQueueManager(use_redis=False)
    job = await queue_manager.enqueue_job(claim="Claim for atomic lock", depth=ResearchDepth.FAST)

    claims = await asyncio.gather(
        queue_manager.try_claim_job(job.job_id),
        queue_manager.try_claim_job(job.job_id),
    )
    assert sorted(claims) == [False, True]

    # Reset via second job to verify ResearchWorker.process_job executes verify() only once
    job2 = await queue_manager.enqueue_job(claim="Second atomic claim", depth=ResearchDepth.FAST)

    class SpyEngine:
        def __init__(self) -> None:
            self.runs = 0

        async def verify(
            self,
            claim_text: str,
            depth: ResearchDepth = ResearchDepth.STANDARD,
            request_id: UUID | None = None,
        ) -> tuple[VerdictDecision, object]:
            self.runs += 1
            await asyncio.sleep(0.05)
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

    spy = SpyEngine()
    worker1 = ResearchWorker(queue_manager=queue_manager, research_engine=spy)  # type: ignore[arg-type]
    worker2 = ResearchWorker(queue_manager=queue_manager, research_engine=spy)  # type: ignore[arg-type]
    await asyncio.gather(worker1.process_job(job2.job_id), worker2.process_job(job2.job_id))
    assert spy.runs == 1


@pytest.mark.asyncio
async def test_dispatch_skips_background_task_in_external_worker_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify worker_mode='external' enqueues job without running inline BackgroundTasks."""
    from tathvyn.common.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "worker_mode", "external")

    class SpyEngine:
        def __init__(self) -> None:
            self.called = False

        async def verify(self, *args: object, **kwargs: object) -> tuple[object, object]:
            self.called = True
            raise AssertionError("Inline worker should not run in external worker_mode")

    app = create_app()
    spy = SpyEngine()
    app.state.research_engine = spy

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/research",
            json={"claim": "External worker queued claim test.", "depth": "DEEP"},
        )
    assert resp.status_code == 202
    assert spy.called is False


@pytest.mark.asyncio
async def test_enqueue_job_skips_in_memory_queue_when_redis_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify enqueue_job does not leak UUIDs into _in_memory_queue when Redis persists the job."""
    import tathvyn.workers.queue as queue_mod

    class FakeRedis:
        def __init__(self) -> None:
            self.items: dict[str, str] = {}
            self.pushed: list[str] = []

        async def set(self, key: str, value: str, ex: int | None = None) -> bool:
            self.items[key] = value
            return True

        async def lpush(self, key: str, value: str) -> int:
            self.pushed.append(value)
            return len(self.pushed)

    fake = FakeRedis()
    monkeypatch.setattr(queue_mod, "get_redis_client", lambda: fake)
    qm = queue_mod.JobQueueManager(use_redis=True)
    await qm.enqueue_job(claim="Redis-persisted job should not duplicate locally.")
    assert len(fake.pushed) == 1
    assert qm._in_memory_queue.qsize() == 0


@pytest.mark.asyncio
async def test_queue_eviction_never_drops_active_queued_or_processing_jobs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify bounded in-memory eviction removes COMPLETED/FAILED jobs and protects active jobs."""
    import tathvyn.workers.queue as queue_mod
    from tathvyn.common.enums import ResearchDepth

    monkeypatch.setattr(queue_mod, "MAX_IN_MEMORY_JOBS", 3)
    qm = queue_mod.JobQueueManager(use_redis=False)

    j1 = await qm.enqueue_job(claim="Active queued job 1", depth=ResearchDepth.FAST)
    j2 = await qm.enqueue_job(claim="Completed job 2", depth=ResearchDepth.FAST)
    j3 = await qm.enqueue_job(claim="Active processing job 3", depth=ResearchDepth.FAST)

    await qm.update_job_status(j2.job_id, status="COMPLETED")
    await qm.update_job_status(j3.job_id, status="PROCESSING")

    j4 = await qm.enqueue_job(claim="New queued job 4", depth=ResearchDepth.FAST)
    assert await qm.get_job_status(j1.job_id) is not None
    assert await qm.get_job_status(j3.job_id) is not None
    assert await qm.get_job_status(j4.job_id) is not None
    assert await qm.get_job_status(j2.job_id) is None
