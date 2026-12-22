"""Collect measured Option A+ T18 runtime telemetry, cold-start RSS, concurrency, and eval tracks."""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.wintypes
import json
import statistics
import time
from pathlib import Path
from typing import Any
from uuid import UUID

from tathvyn.application.service import VerificationApplicationService
from tathvyn.claims.pipeline import ClaimIntelligencePipeline
from tathvyn.common.config import get_settings
from tathvyn.common.enums import ResearchDepth
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.source import Document, Passage
from tathvyn.evaluation.metrics import evaluate_benchmark_predictions
from tathvyn.evaluation.runner import BenchmarkRunner
from tathvyn.evidence.adjudicator import (
    AdjudicationBatchResult,
    AdjudicationStatus,
    AlignmentState,
    GeminiEvidenceAdjudicator,
    PassageAdjudication,
)
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.models.embedding import BGEEmbeddingModel
from tathvyn.models.interfaces import StanceScoreResult
from tathvyn.models.nli import DeBERTaNLIModel
from tathvyn.models.reranker import BGERerankerModel
from tathvyn.orchestration.budget import BudgetTracker
from tathvyn.orchestration.degradation import DegradationController
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.retrieval.providers.mock import MockDocumentFetcher, MockSearchProvider
from tathvyn.storage.cache import CacheManager
from tathvyn.workers.queue import JobQueueManager

_ROOT = Path(__file__).resolve().parents[1]
_DATA = _ROOT / "tests" / "benchmarks" / "data"


class _PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.wintypes.DWORD),
        ("PageFaultCount", ctypes.wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


def get_rss_mb() -> tuple[float, float]:
    """Return (current_rss_mb, peak_rss_mb) using Win32 kernel32.K32GetProcessMemoryInfo."""
    counters = _PROCESS_MEMORY_COUNTERS_EX()
    counters.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS_EX)
    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentProcess.restype = ctypes.wintypes.HANDLE
    kernel32.K32GetProcessMemoryInfo.argtypes = [
        ctypes.wintypes.HANDLE,
        ctypes.POINTER(_PROCESS_MEMORY_COUNTERS_EX),
        ctypes.wintypes.DWORD,
    ]
    kernel32.K32GetProcessMemoryInfo.restype = ctypes.wintypes.BOOL
    handle = kernel32.GetCurrentProcess()
    ok = kernel32.K32GetProcessMemoryInfo(
        handle, ctypes.byref(counters), counters.cb
    )
    if not ok:
        return (0.0, 0.0)
    mb = 1024.0 * 1024.0
    return (
        round(counters.WorkingSetSize / mb, 1),
        round(counters.PeakWorkingSetSize / mb, 1),
    )


class _PassthroughLocalReplayAdjudicator(GeminiEvidenceAdjudicator):
    """Integration-only stub passing local NLI predictions (never represents Gemini quality)."""

    async def adjudicate_batch(
        self,
        atomic_claim: AtomicClaim,
        candidates: list[tuple[Passage, Document | None, StanceScoreResult, str]],
        budget: BudgetTracker | None = None,
    ) -> AdjudicationBatchResult:
        _ = atomic_claim, budget
        judgments: dict[UUID, PassageAdjudication] = {}
        for p, _doc, stance, _hint in candidates:
            judgments[p.passage_id] = PassageAdjudication(
                passage_id=str(p.passage_id),
                relationship=stance.relationship,
                cited_quote=p.text,
                svo_role_match=AlignmentState.ALIGNED,
                attribution_only=False,
                modality_match=AlignmentState.ALIGNED,
                negation_aligned=AlignmentState.ALIGNED,
                temporal_aligned=AlignmentState.ALIGNED,
                numerical_aligned=AlignmentState.ALIGNED,
                causal_supported=AlignmentState.ALIGNED,
                rationale="Integration replay stub.",
            )
        return AdjudicationBatchResult(
            status=AdjudicationStatus.ADJUDICATED,
            judgments_by_passage_id=judgments,
        )


async def eval_split(
    name: str,
    file_path: Path,
    ev_engine: EvidenceAssessmentEngine,
    *,
    is_adversarial: bool = False,
) -> dict[str, Any]:
    runner = BenchmarkRunner()
    runner._shared_evidence_engine = ev_engine
    metrics, results = await runner.run_benchmark(file_path)
    latencies = [float(r["latency_ms"]) for r in results]
    lat_sorted = sorted(latencies)
    p50 = round(statistics.median(lat_sorted), 2) if lat_sorted else 0.0
    p95 = round(lat_sorted[min(len(lat_sorted) - 1, int(len(lat_sorted) * 0.95))], 2) if lat_sorted else 0.0
    adjudication_unavail = sum(
        1 for r in results if r["stop_reason"] == "ADJUDICATION_UNAVAILABLE"
    )
    forbidden_hits = 0
    if is_adversarial:
        with open(file_path, encoding="utf-8") as f:
            raw_cases = json.load(f)
        for case, r in zip(raw_cases, results, strict=True):
            if r["predicted_verdict"] in case.get("forbid_verdicts", []):
                forbidden_hits += 1

    _ = evaluate_benchmark_predictions
    return {
        "name": name,
        "samples": metrics.total_samples,
        "accuracy": metrics.accuracy,
        "macro_f1": metrics.macro_f1,
        "ece": metrics.expected_calibration_error,
        "brier_correctness": metrics.brier_correctness,
        "selective_risk": metrics.selective_risk,
        "coverage": metrics.coverage,
        "operational_errors": metrics.operational_error_count,
        "adjudication_unavailable": adjudication_unavail,
        "forbidden_hits": forbidden_hits,
        "p50_ms": p50,
        "p95_ms": p95,
    }


async def main() -> None:
    rss_start, peak_start = get_rss_mb()

    t0 = time.perf_counter()
    _ = ClaimIntelligencePipeline()
    t_claims = round(time.perf_counter() - t0, 3)

    t1 = time.perf_counter()
    emb = BGEEmbeddingModel()
    await emb.embed_texts(["cold start warmup probe"])
    t_emb = round(time.perf_counter() - t1, 3)

    t2 = time.perf_counter()
    reranker = BGERerankerModel()
    await reranker.rerank("warmup query", [("p1", "warmup evidence passage")], top_k=1)
    t_rerank = round(time.perf_counter() - t2, 3)

    t3 = time.perf_counter()
    nli = DeBERTaNLIModel()
    await nli.predict_stance("Earth orbits the Sun.", "Earth revolves around the Sun.")
    t_nli = round(time.perf_counter() - t3, 3)

    total_cold = round(time.perf_counter() - t0, 3)
    rss_warm, peak_warm = get_rss_mb()

    # 1. Real Fail-Closed Engine (actual runtime GeminiEvidenceAdjudicator)
    real_engine = EvidenceAssessmentEngine(reranker=reranker, nli_model=nli)
    real_splits = [
        await eval_split("SEED50_REAL", _DATA / "benchmark_seed_v1.json", real_engine),
        await eval_split("CAL18_REAL", _DATA / "calibration_split_v1.json", real_engine),
        await eval_split("ADV12_REAL", _DATA / "adversarial_baseline_v1.json", real_engine, is_adversarial=True),
        await eval_split("HOLD10_REAL", _DATA / "adversarial_holdout_v1.json", real_engine, is_adversarial=True),
    ]

    # 2. Replay/Passthrough Integration Mode (local pipeline with stub adjudicator)
    replay_engine = EvidenceAssessmentEngine(
        reranker=reranker,
        nli_model=nli,
        adjudicator=_PassthroughLocalReplayAdjudicator(),
    )
    replay_splits = [
        await eval_split("SEED50_REPLAY", _DATA / "benchmark_seed_v1.json", replay_engine),
        await eval_split("CAL18_REPLAY", _DATA / "calibration_split_v1.json", replay_engine),
        await eval_split("ADV12_REPLAY", _DATA / "adversarial_baseline_v1.json", replay_engine, is_adversarial=True),
        await eval_split("HOLD10_REPLAY", _DATA / "adversarial_holdout_v1.json", replay_engine, is_adversarial=True),
    ]

    # 3. Concurrency Telemetry (4 concurrent real-NLI verifications)
    svc = VerificationApplicationService()
    graph_engine = AdaptiveResearchEngine(
        search_provider=MockSearchProvider(),
        document_fetcher=MockDocumentFetcher(
            custom_content_by_url={
                "https://example.org/article/1": "Official record confirms Venus is the hottest planet in the solar system.",
                "https://example.net/article/2": "Planetary telemetry establishes dense CO2 atmosphere makes Venus hottest.",
            },
            default_template="Venus has the highest surface temperature among solar system planets.",
        ),
        evidence_engine=replay_engine,
    )
    cache = CacheManager(use_redis=False)
    qm = JobQueueManager(use_redis=False)
    deg = DegradationController()
    c_t0 = time.perf_counter()
    conc_res = await asyncio.gather(
        *[
            svc.execute_sync(
                claim=f"Venus is the hottest planet in solar system probe {idx}.",
                depth=ResearchDepth.FAST,
                request_id=UUID(int=idx + 1),
                engine=graph_engine,
                cache=cache,
                queue_manager=qm,
                degradation=deg,
            )
            for idx in range(4)
        ]
    )
    conc_elapsed_ms = round((time.perf_counter() - c_t0) * 1000, 1)

    # 4. Live E2E Retrieval Canary ("rahul gandhi killed narendra modi")
    settings = get_settings()
    live_telemetry: dict[str, Any] = {"tavily_configured": bool(settings.tavily_api_key.get_secret_value())}
    if live_telemetry["tavily_configured"]:
        live_engine = AdaptiveResearchEngine()
        lt0 = time.perf_counter()
        ldec, lstate = await live_engine.verify(
            claim_text="rahul gandhi killed narendra modi",
            depth=ResearchDepth.FAST,
        )
        live_telemetry.update(
            {
                "verdict": ldec.verdict.value,
                "confidence": ldec.confidence,
                "abstention_confidence": ldec.abstention_confidence,
                "evidence_sufficiency": ldec.evidence_sufficiency,
                "stop_reason": ldec.stop_reason,
                "latency_ms": round((time.perf_counter() - lt0) * 1000, 1),
                "queries_used": lstate.budget_consumed.search_queries_used,
                "docs_fetched": lstate.budget_consumed.documents_fetched,
                "estimated_cost_usd": float(lstate.budget_consumed.estimated_cost_usd),
            }
        )

    rss_end, peak_end = get_rss_mb()
    summary = {
        "cold_start": {
            "claims_s": t_claims,
            "bge_emb_s": t_emb,
            "reranker_s": t_rerank,
            "nli_s": t_nli,
            "total_s": total_cold,
        },
        "rss_mb": {
            "start": [rss_start, peak_start],
            "warm": [rss_warm, peak_warm],
            "end": [rss_end, peak_end],
        },
        "real_fail_closed_splits": real_splits,
        "replay_local_splits": replay_splits,
        "concurrency_4x": {
            "elapsed_ms": conc_elapsed_ms,
            "verdicts": [r.verdict.value for r in conc_res],
        },
        "live_canary_svo": live_telemetry,
    }
    out_path = _ROOT.parent / "project_audit" / "final_telemetry_result.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(f"WROTE_TELEMETRY:{out_path}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
