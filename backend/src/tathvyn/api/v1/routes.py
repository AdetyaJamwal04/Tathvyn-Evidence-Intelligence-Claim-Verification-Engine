"""FastAPI v1 Router Endpoints for Tathvyn."""

import asyncio
import json
import time
from collections.abc import AsyncGenerator
from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse

from tathvyn.api.schemas import (
    AsyncResearchJobRequest,
    AsyncResearchJobResponse,
    ClaimVerificationRequest,
    ClaimVerificationResponse,
    HealthCheckResponse,
    ReadinessCheckResponse,
    ResearchJobStatusResponse,
)
from tathvyn.application.service import (
    VerificationApplicationService,
    get_verification_service,
)
from tathvyn.common.config import get_settings
from tathvyn.common.logging import get_logger
from tathvyn.models.nli import probe_nli_model
from tathvyn.orchestration.degradation import get_degradation_controller
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.storage.cache import get_cache_manager
from tathvyn.workers.queue import JobQueueManager
from tathvyn.workers.worker import ResearchWorker

logger = get_logger("api_routes")

router = APIRouter(prefix="/api/v1", tags=["Verification"])

_START_TIME = time.perf_counter()
_DEFAULT_JOB_QUEUE: JobQueueManager | None = None
_DEFAULT_ENGINE: AdaptiveResearchEngine | None = None


def get_default_job_queue() -> JobQueueManager:
    """Return shared lazy JobQueueManager singleton."""
    global _DEFAULT_JOB_QUEUE
    if _DEFAULT_JOB_QUEUE is None:
        _DEFAULT_JOB_QUEUE = JobQueueManager()
    return _DEFAULT_JOB_QUEUE


def get_default_engine() -> AdaptiveResearchEngine:
    """Return shared lazy AdaptiveResearchEngine singleton."""
    global _DEFAULT_ENGINE
    if _DEFAULT_ENGINE is None:
        _DEFAULT_ENGINE = AdaptiveResearchEngine()
    return _DEFAULT_ENGINE


def get_service(req: Request) -> VerificationApplicationService:
    """Return app-scoped or singleton VerificationApplicationService."""
    return getattr(req.app.state, "verification_service", None) or get_verification_service()


@router.post(
    "/check",
    response_model=ClaimVerificationResponse,
    status_code=status.HTTP_200_OK,
    summary="Synchronous Claim Verification",
    description="Verify a natural language claim synchronously using the adaptive research engine.",
)
async def check_claim(
    request: ClaimVerificationRequest,
    req: Request,
    response: Response,
) -> ClaimVerificationResponse:
    service = get_service(req)
    cache = getattr(req.app.state, "cache_manager", None) or get_cache_manager()
    engine = getattr(req.app.state, "research_engine", None) or get_default_engine()
    degradation = getattr(req.app.state, "degradation_controller", None) or get_degradation_controller()
    queue_manager = getattr(req.app.state, "job_queue", None) or get_default_job_queue()
    idempotency_key = req.headers.get("x-idempotency-key")

    result = await service.execute_sync(
        claim=request.claim,
        depth=request.depth,
        request_id=request.request_id,
        engine=engine,
        cache=cache,
        queue_manager=queue_manager,
        degradation=degradation,
        idempotency_key=idempotency_key,
        as_of=request.as_of,
    )
    response.headers["X-Idempotency-Scope"] = "in_process"
    return result


@router.post(
    "/verify/stream",
    summary="Stream Claim Verification Progress",
    description="Stream real-time verification pipeline stages and the final verdict payload via Server-Sent Events.",
)
async def stream_verify_claim(
    request: ClaimVerificationRequest,
    req: Request,
) -> StreamingResponse:
    service = get_service(req)
    cache = getattr(req.app.state, "cache_manager", None) or get_cache_manager()
    engine = getattr(req.app.state, "research_engine", None) or get_default_engine()
    degradation = getattr(req.app.state, "degradation_controller", None) or get_degradation_controller()
    queue_manager = getattr(req.app.state, "job_queue", None) or get_default_job_queue()
    idempotency_key = req.headers.get("x-idempotency-key")

    await service.validate_stream_admission(
        claim=request.claim,
        depth=request.depth,
        degradation=degradation,
        idempotency_key=idempotency_key,
        as_of=request.as_of,
    )

    async def event_generator() -> AsyncGenerator[str, None]:
        try:
            async for event in service.stream_events(
                claim=request.claim,
                depth=request.depth,
                request_id=request.request_id,
                engine=engine,
                cache=cache,
                queue_manager=queue_manager,
                degradation=degradation,
                idempotency_key=idempotency_key,
                as_of=request.as_of,
            ):
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as e:
            from tathvyn.common.exceptions import VeriFactException

            if isinstance(e, VeriFactException) and e.status_code < 500:
                payload = {"stage": "FAILED", "error": e.message, "error_code": e.error_code}
            else:
                payload = {
                    "stage": "FAILED",
                    "error": "Verification failed due to an internal processing error.",
                    "error_code": "STREAM_ERROR",
                }
            yield f"data: {json.dumps(payload)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "X-Idempotency-Scope": "in_process",
        },
    )


@router.post(
    "/research",
    response_model=AsyncResearchJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Asynchronous Deep Research Dispatch",
    description="Dispatch an asynchronous deep research task returning a tracking job_id.",
)
async def dispatch_research_job(
    request: AsyncResearchJobRequest,
    background_tasks: BackgroundTasks,
    req: Request,
) -> AsyncResearchJobResponse:
    queue_manager = getattr(req.app.state, "job_queue", None) or get_default_job_queue()
    engine = getattr(req.app.state, "research_engine", None) or get_default_engine()
    degradation = getattr(req.app.state, "degradation_controller", None) or get_degradation_controller()

    if degradation.is_circuit_open():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Verification service is temporarily overloaded; circuit breaker open.",
        )

    base_url = str(req.base_url).rstrip("/")
    enqueued = await queue_manager.enqueue_job(
        claim=request.claim,
        depth=request.depth,
        base_url=base_url,
    )

    # For standalone single-container deployments without external daemon,
    # attach worker execution to background tasks only when worker_mode == "embedded".
    if get_settings().worker_mode == "embedded":
        worker = ResearchWorker(queue_manager=queue_manager, research_engine=engine)
        background_tasks.add_task(worker.process_job, enqueued.job_id)

    return enqueued


@router.get(
    "/research/{job_id}",
    response_model=ResearchJobStatusResponse,
    summary="Get Research Job Status",
    description="Poll status and retrieve final verdict result for an asynchronous research job.",
)
async def get_research_job(
    job_id: UUID,
    req: Request,
) -> ResearchJobStatusResponse:
    queue_manager = getattr(req.app.state, "job_queue", None) or get_default_job_queue()
    status_data = await queue_manager.get_job_status(job_id)
    if not status_data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Research job '{job_id}' not found.",
        )
    return status_data


@router.get(
    "/health",
    response_model=HealthCheckResponse,
    summary="System Health & Operational Status",
    description="Check API status and backend connectivity with active dependency probing.",
)
async def health_check() -> HealthCheckResponse:
    uptime = round(time.perf_counter() - _START_TIME, 2)

    # Active Redis ping probe (never fabricate connectivity)
    redis_connected = False
    try:
        from tathvyn.storage.redis_client import get_redis_client

        redis = get_redis_client()
        if redis is not None:
            pong = await asyncio.wait_for(redis.ping(), timeout=0.2)
            redis_connected = bool(pong)
    except Exception:
        redis_connected = False

    return HealthCheckResponse(
        status="healthy" if redis_connected else "degraded",
        version=get_settings().app_version,
        uptime_seconds=uptime,
        database_connected=False,
        redis_connected=redis_connected,
        persistence_mode="redis" if redis_connected else "ephemeral_memory",
    )


@router.get(
    "/health/live",
    summary="Kubernetes Liveness Probe",
    description="Immediate non-blocking process liveness verification.",
)
async def liveness_check() -> dict[str, Any]:
    return {
        "status": "live",
        "uptime_seconds": round(time.perf_counter() - _START_TIME, 2),
    }


@router.get(
    "/health/ready",
    response_model=ReadinessCheckResponse,
    summary="Kubernetes Readiness Probe",
    description="Active dependency verification checking Redis and ML inference model readiness.",
)
async def readiness_check() -> ReadinessCheckResponse:
    uptime = round(time.perf_counter() - _START_TIME, 2)
    redis_info: dict[str, Any] = {"available": False}
    try:
        from tathvyn.storage.redis_client import get_redis_client

        redis = get_redis_client()
        if redis is not None:
            pong = await asyncio.wait_for(redis.ping(), timeout=0.2)
            redis_info = {"available": bool(pong), "ping": "PONG"}
    except Exception as e:
        redis_info = {"available": False, "error": str(e)}

    nli_status = probe_nli_model()
    is_ready = (nli_status.get("status") == "READY") and not bool(nli_status.get("fallback"))

    return ReadinessCheckResponse(
        status="ready" if is_ready else "degraded",
        version=get_settings().app_version,
        uptime_seconds=uptime,
        redis=redis_info,
        nli_model=nli_status,
    )
