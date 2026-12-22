"""Unified Application Service coordinating cache, degradation, admission control, and idempotency."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections import OrderedDict
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import UUID
from weakref import WeakKeyDictionary

from tathvyn.api.schemas import CitationSchema, ClaimVerificationResponse
from tathvyn.common.config import get_settings
from tathvyn.common.enums import ResearchDepth
from tathvyn.common.exceptions import (
    AdmissionCapacityError,
    IdempotencyConflictError,
    VeriFactException,
)
from tathvyn.common.logging import get_logger
from tathvyn.common.models.research import ResearchState
from tathvyn.common.models.verdict import VerdictDecision
from tathvyn.orchestration.degradation import DegradationController
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.storage.cache import CacheManager

if TYPE_CHECKING:
    from tathvyn.workers.queue import JobQueueManager

logger = get_logger("application_service")

_MAX_IDEMPOTENCY_ENTRIES = 2000
_IDEMPOTENCY_TTL_SECONDS = 3600.0


def canonical_request_fingerprint(
    claim: str,
    depth: ResearchDepth | str,
    as_of: str | None = None,
) -> str:
    """Compute canonical case-preserving fingerprint binding idempotency keys."""
    canonical_claim = " ".join(claim.strip().split())
    depth_val = depth.value if hasattr(depth, "value") else str(depth)
    raw = f"{canonical_claim}|{depth_val.upper()}|{(as_of or '').strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_verification_response(
    request_id: UUID,
    claim: str,
    decision: VerdictDecision,
    latency_ms: float,
    state: ResearchState | None = None,
) -> ClaimVerificationResponse:
    """Canonical serializer turning VerdictDecision into ClaimVerificationResponse across all transports."""
    citations_schema = [
        CitationSchema(
            citation_id=c.citation_id,
            url=c.url,
            source_name=c.source_name,
            domain=c.domain,
            authority_class=c.authority_class,
            evidence_origin=c.evidence_origin,
            assessment_status=c.assessment_status,
            relationship=c.relationship,
            verified_span=c.verified_span,
            atom_id=c.atom_id,
            supporting_passage=c.supporting_passage,
        )
        for c in decision.citations
    ]
    usage_summary: dict[str, Any] = {}
    if state is not None and hasattr(state, "budget_consumed"):
        bc = state.budget_consumed
        usage_summary = {
            "iterations_used": bc.iterations_used,
            "search_queries_used": bc.search_queries_used,
            "documents_fetched": bc.documents_fetched,
            "llm_tokens_used": bc.llm_tokens_used,
            "elapsed_seconds": bc.elapsed_seconds,
            "estimated_cost_usd": float(bc.estimated_cost_usd),
        }

    return ClaimVerificationResponse(
        request_id=request_id,
        claim=claim,
        verdict=decision.verdict,
        public_label=decision.public_label,
        confidence=decision.confidence,
        evidence_sufficiency=decision.evidence_sufficiency,
        sufficiency_applicable=decision.sufficiency_applicable,
        abstention_confidence=decision.abstention_confidence,
        confidence_target=decision.confidence_target,
        calibration_version=decision.calibration_version,
        framing_concerns=decision.framing_concerns,
        stop_reason=decision.stop_reason,
        summary_text=decision.summary_text,
        citations=citations_schema,
        idempotency_scope="in_process",
        usage_summary=usage_summary,
        latency_ms=latency_ms,
    )


@dataclass
class _IdempotencyRecord:
    """In-process idempotency record tracking in-flight shielded tasks and finished responses."""

    fingerprint: str
    task: asyncio.Task[ClaimVerificationResponse] | None = None
    completed_response: ClaimVerificationResponse | None = None
    subscribers: list[asyncio.Queue[dict[str, Any] | None]] = field(default_factory=list)
    created_at: float = field(default_factory=time.monotonic)


class VerificationApplicationService:
    """Single execution coordinator for REST sync, SSE stream, async worker, and CLI."""

    def __init__(self) -> None:
        self._idempotency: OrderedDict[str, _IdempotencyRecord] = OrderedDict()
        self._locks: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
            WeakKeyDictionary()
        )
        self._semaphores: WeakKeyDictionary[
            asyncio.AbstractEventLoop, tuple[int, asyncio.Semaphore]
        ] = WeakKeyDictionary()

    def _get_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        lock = self._locks.get(loop)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[loop] = lock
        return lock

    def _get_admission_semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        cap = max(1, int(get_settings().max_concurrent_verifications))
        existing = self._semaphores.get(loop)
        if existing is None or existing[0] != cap:
            sem = asyncio.Semaphore(cap)
            self._semaphores[loop] = (cap, sem)
            return sem
        return existing[1]

    def _prune_idempotency_locked(self) -> None:
        now = time.monotonic()
        expired = [
            k
            for k, rec in self._idempotency.items()
            if rec.task is None and (now - rec.created_at) > _IDEMPOTENCY_TTL_SECONDS
        ]
        for k in expired:
            self._idempotency.pop(k, None)
        while len(self._idempotency) >= _MAX_IDEMPOTENCY_ENTRIES:
            evict_key = next(
                (k for k, rec in self._idempotency.items() if rec.task is None),
                None,
            )
            if evict_key is None:
                break
            self._idempotency.pop(evict_key, None)

    @staticmethod
    def _ensure_circuit_closed(degradation: DegradationController) -> None:
        if degradation.is_circuit_open():
            raise VeriFactException(
                message="Verification service is temporarily overloaded; circuit breaker open.",
                error_code="CIRCUIT_BREAKER_OPEN",
                status_code=503,
            )

    async def execute_sync(
        self,
        claim: str,
        depth: ResearchDepth,
        request_id: UUID,
        engine: AdaptiveResearchEngine,
        cache: CacheManager,
        queue_manager: JobQueueManager,
        degradation: DegradationController,
        idempotency_key: str | None = None,
        as_of: str | None = None,
    ) -> ClaimVerificationResponse:
        """Verify claim synchronously with cache lookup, bounded admission, and shielded idempotency."""
        self._ensure_circuit_closed(degradation)

        backlog = await queue_manager.get_queue_backlog()
        effective_depth = degradation.adjust_depth(depth, current_queue_backlog=backlog)
        fingerprint = canonical_request_fingerprint(claim, depth, as_of)
        idem_key = idempotency_key.strip() if (idempotency_key and idempotency_key.strip()) else None

        existing_task: asyncio.Task[ClaimVerificationResponse] | None = None
        record: _IdempotencyRecord | None = None

        if idem_key:
            async with self._get_lock():
                self._prune_idempotency_locked()
                existing = self._idempotency.get(idem_key)
                if existing is not None:
                    if existing.fingerprint != fingerprint:
                        raise IdempotencyConflictError(idem_key)
                    if existing.completed_response is not None:
                        return existing.completed_response.model_copy(
                            update={"request_id": request_id}
                        )
                    if existing.task is not None and not existing.task.done():
                        existing_task = existing.task

            if existing_task is not None:
                res = await asyncio.shield(existing_task)
                return res.model_copy(update={"request_id": request_id})

        cached_payload = await cache.get_cached_verdict(
            claim, depth=effective_depth.value, as_of=as_of
        )
        if cached_payload is not None:
            cached_payload["request_id"] = request_id
            cached_resp = ClaimVerificationResponse.model_validate(cached_payload)
            if idem_key:
                async with self._get_lock():
                    self._idempotency[idem_key] = _IdempotencyRecord(
                        fingerprint=fingerprint, completed_response=cached_resp
                    )
            return cached_resp

        sem = self._get_admission_semaphore()
        try:
            await asyncio.wait_for(sem.acquire(), timeout=0.02)
        except TimeoutError as exc:
            raise AdmissionCapacityError() from exc

        async def _run_verification() -> ClaimVerificationResponse:
            start_time = time.perf_counter()
            try:
                decision, state = await engine.verify(
                    claim_text=claim,
                    depth=effective_depth,
                    request_id=request_id,
                )
                latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
                degradation.record_request(latency_seconds=latency_ms / 1000.0, success=True)
                resp_obj = build_verification_response(
                    request_id=request_id,
                    claim=claim,
                    decision=decision,
                    latency_ms=latency_ms,
                    state=state,
                )
                await cache.set_cached_verdict(
                    claim,
                    resp_obj.model_dump(mode="json"),
                    depth=effective_depth.value,
                    as_of=as_of,
                )
                if record is not None:
                    record.completed_response = resp_obj
                    record.task = None
                return resp_obj
            except Exception:
                degradation.record_request(
                    latency_seconds=time.perf_counter() - start_time, success=False
                )
                if idem_key and record is not None and record.completed_response is None:
                    async with self._get_lock():
                        if self._idempotency.get(idem_key) is record:
                            self._idempotency.pop(idem_key, None)
                raise
            finally:
                sem.release()

        task = asyncio.create_task(_run_verification())
        if idem_key:
            async with self._get_lock():
                recheck = self._idempotency.get(idem_key)
                if recheck is not None:
                    if recheck.fingerprint != fingerprint:
                        task.cancel()
                        raise IdempotencyConflictError(idem_key)
                    if recheck.completed_response is not None:
                        task.cancel()
                        return recheck.completed_response.model_copy(
                            update={"request_id": request_id}
                        )
                    if recheck.task is not None and not recheck.task.done():
                        task.cancel()
                        existing_task = recheck.task
                if existing_task is None:
                    record = _IdempotencyRecord(fingerprint=fingerprint, task=task)
                    self._idempotency[idem_key] = record
            if existing_task is not None:
                res = await asyncio.shield(existing_task)
                return res.model_copy(update={"request_id": request_id})

        return await asyncio.shield(task)

    async def validate_stream_admission(
        self,
        claim: str,
        depth: ResearchDepth,
        degradation: DegradationController,
        idempotency_key: str | None = None,
        as_of: str | None = None,
    ) -> None:
        """Fail fast with HTTP 503 or 409 before opening an SSE stream."""
        self._ensure_circuit_closed(degradation)
        if idempotency_key and idempotency_key.strip():
            idem_key = idempotency_key.strip()
            fingerprint = canonical_request_fingerprint(claim, depth, as_of)
            async with self._get_lock():
                existing = self._idempotency.get(idem_key)
                if existing is not None and existing.fingerprint != fingerprint:
                    raise IdempotencyConflictError(idem_key)

    async def stream_events(
        self,
        claim: str,
        depth: ResearchDepth,
        request_id: UUID,
        engine: AdaptiveResearchEngine,
        cache: CacheManager,
        queue_manager: JobQueueManager,
        degradation: DegradationController,
        idempotency_key: str | None = None,
        as_of: str | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Yield SSE verification stages backed by the same shielded execution & caching path."""
        backlog = await queue_manager.get_queue_backlog()
        effective_depth = degradation.adjust_depth(depth, current_queue_backlog=backlog)
        fingerprint = canonical_request_fingerprint(claim, depth, as_of)
        idem_key = idempotency_key.strip() if (idempotency_key and idempotency_key.strip()) else None

        if idem_key:
            existing_task: asyncio.Task[ClaimVerificationResponse] | None = None
            async with self._get_lock():
                existing = self._idempotency.get(idem_key)
                if existing is not None:
                    if existing.fingerprint != fingerprint:
                        raise IdempotencyConflictError(idem_key)
                    if existing.completed_response is not None:
                        yield {
                            "stage": "CACHED",
                            "message": "Idempotent replay result ready",
                        }
                        yield {
                            "stage": "COMPLETED",
                            "result": existing.completed_response.model_copy(
                                update={"request_id": request_id}
                            ).model_dump(mode="json"),
                        }
                        return
                    if existing.task is not None and not existing.task.done():
                        existing_task = existing.task
            if existing_task is not None:
                yield {"stage": "ANALYZING", "message": "Coalesced with active in-flight verification..."}
                res = await asyncio.shield(existing_task)
                yield {
                    "stage": "COMPLETED",
                    "result": res.model_copy(update={"request_id": request_id}).model_dump(
                        mode="json"
                    ),
                }
                return

        cached_payload = await cache.get_cached_verdict(
            claim, depth=effective_depth.value, as_of=as_of
        )
        if cached_payload is not None:
            cached_payload["request_id"] = str(request_id)
            yield {"stage": "CACHED", "message": "Instant cache retrieval (<50ms)"}
            yield {"stage": "COMPLETED", "result": cached_payload}
            return

        sem = self._get_admission_semaphore()
        try:
            await asyncio.wait_for(sem.acquire(), timeout=0.02)
        except TimeoutError as exc:
            raise AdmissionCapacityError() from exc

        event_queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        record: _IdempotencyRecord | None = None

        async def _stream_runner() -> ClaimVerificationResponse:
            start_time = time.perf_counter()
            completed_resp: ClaimVerificationResponse | None = None
            try:
                async for event in engine.verify_stream(
                    claim_text=claim,
                    depth=effective_depth,
                    request_id=request_id,
                ):
                    stage = event.get("stage", "")
                    if stage == "COMPLETED":
                        decision = event["decision"]
                        state_obj = event.get("state")
                        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
                        degradation.record_request(
                            latency_seconds=latency_ms / 1000.0, success=True
                        )
                        completed_resp = build_verification_response(
                            request_id=request_id,
                            claim=claim,
                            decision=decision,
                            latency_ms=latency_ms,
                            state=state_obj,
                        )
                        await cache.set_cached_verdict(
                            claim,
                            completed_resp.model_dump(mode="json"),
                            depth=effective_depth.value,
                            as_of=as_of,
                        )
                        if record is not None:
                            record.completed_response = completed_resp
                            record.task = None
                        await event_queue.put(
                            {
                                "stage": "COMPLETED",
                                "result": completed_resp.model_dump(mode="json"),
                            }
                        )
                    else:
                        clean_event = {
                            k: v
                            for k, v in event.items()
                            if isinstance(v, (str, int, float, bool, list, dict))
                        }
                        await event_queue.put(clean_event)

                if completed_resp is None:
                    raise RuntimeError("Research stream finished without completion event.")
                return completed_resp
            except Exception as e:
                degradation.record_request(
                    latency_seconds=time.perf_counter() - start_time, success=False
                )
                logger.error("Error in verify_stream", error=str(e), exc_info=True)
                if idem_key and record is not None and record.completed_response is None:
                    async with self._get_lock():
                        if self._idempotency.get(idem_key) is record:
                            self._idempotency.pop(idem_key, None)
                if isinstance(e, VeriFactException) and e.status_code < 500:
                    err_payload = {"stage": "FAILED", "error": e.message, "error_code": e.error_code}
                else:
                    err_payload = {
                        "stage": "FAILED",
                        "error": "Verification failed due to an internal processing error.",
                        "error_code": "STREAM_ERROR",
                    }
                await event_queue.put(err_payload)
                raise
            finally:
                sem.release()
                await event_queue.put(None)

        task = asyncio.create_task(_stream_runner())
        task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
        if idem_key:
            async with self._get_lock():
                self._prune_idempotency_locked()
                record = _IdempotencyRecord(fingerprint=fingerprint, task=task)
                self._idempotency[idem_key] = record

        while True:
            item = await event_queue.get()
            if item is None:
                break
            yield item

        if not task.done():
            await asyncio.shield(task)


_DEFAULT_SERVICE: VerificationApplicationService | None = None


def get_verification_service() -> VerificationApplicationService:
    """Return shared VerificationApplicationService singleton."""
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = VerificationApplicationService()
    return _DEFAULT_SERVICE
