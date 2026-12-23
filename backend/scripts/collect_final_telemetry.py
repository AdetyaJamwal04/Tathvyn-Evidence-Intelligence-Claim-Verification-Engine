"""Collect measured Option A+ runtime telemetry, NLI-vs-hybrid comparison, routing, and live eval metrics."""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.wintypes
import json
import statistics
import time
from collections import Counter
from pathlib import Path
from typing import Any, TypeVar, cast
from uuid import UUID

from pydantic import BaseModel

from tathvyn.application.service import VerificationApplicationService
from tathvyn.claims.pipeline import ClaimIntelligencePipeline
from tathvyn.common.config import get_settings
from tathvyn.common.enums import InternalVerdict, ResearchDepth
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.source import Document, Passage
from tathvyn.evaluation.budget_ledger import SharedEvaluationBudgetLedger
from tathvyn.evaluation.runner import BenchmarkRunner
from tathvyn.evidence.adjudicator import (
    AdjudicationBatchResult,
    AdjudicationStatus,
    AlignmentState,
    GeminiEvidenceAdjudicator,
    PassageAdjudication,
)
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.evidence.risk_router import CandidateForRouting, RiskRouter, RiskRoutingDecision
from tathvyn.models.embedding import BGEEmbeddingModel
from tathvyn.models.interfaces import StanceScoreResult
from tathvyn.models.llm import GeminiLLMClient
from tathvyn.models.nli import DeBERTaNLIModel
from tathvyn.models.reranker import BGERerankerModel
from tathvyn.orchestration.budget import BudgetTracker
from tathvyn.orchestration.degradation import DegradationController
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.retrieval.providers.mock import MockDocumentFetcher, MockSearchProvider
from tathvyn.retrieval.providers.tavily_provider import TavilySearchProvider
from tathvyn.storage.cache import CacheManager
from tathvyn.workers.queue import JobQueueManager

_ROOT = Path(__file__).resolve().parents[1]
_DATA = _ROOT / "tests" / "benchmarks" / "data"
_T = TypeVar("_T", bound=BaseModel)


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


class _PassthroughLocalNLIAdjudicator(GeminiEvidenceAdjudicator):
    """NLI-only ablation stub passing local NLI predictions without LLM contextual adjudication."""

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
                rationale="Local NLI-only ablation baseline.",
            )
        return AdjudicationBatchResult(
            status=AdjudicationStatus.ADJUDICATED,
            judgments_by_passage_id=judgments,
        )


class _TelemetryCollector:
    """In-memory telemetry hooks recording routing, adjudicator outcomes, LLM tokens, and search spend."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.router_batches = 0
        self.router_escalated = 0
        self.routing_reasons: Counter[str] = Counter()
        self.adj_statuses: Counter[str] = Counter()
        self.adj_passages = 0
        self.adj_claims_touched: set[UUID] = set()
        self.gemini_calls = 0
        self.prompt_tokens = 0
        self.output_tokens = 0
        self.tavily_calls = 0
        self.suff_rejections: Counter[str] = Counter()


class _InstrumentedRiskRouter(RiskRouter):
    def __init__(self, stats: _TelemetryCollector) -> None:
        super().__init__()
        self._stats = stats

    def assess(
        self,
        atomic_claim: AtomicClaim,
        candidates: list[CandidateForRouting],
        claim_complexity: Any = ...,
        claim_types: Any = None,
    ) -> RiskRoutingDecision:
        if claim_complexity is ...:
            decision = super().assess(atomic_claim, candidates, claim_types=claim_types)
        else:
            decision = super().assess(
                atomic_claim, candidates, claim_complexity=claim_complexity, claim_types=claim_types
            )
        self._stats.router_batches += 1
        if decision.needs_adjudication:
            self._stats.router_escalated += 1
            for r in decision.reasons:
                self._stats.routing_reasons[r] += 1
        return decision


class _InstrumentedAdjudicator(GeminiEvidenceAdjudicator):
    def __init__(self, stats: _TelemetryCollector, llm_client: Any = None) -> None:
        super().__init__(llm_client=llm_client)
        self._stats = stats

    async def adjudicate_batch(
        self,
        atomic_claim: AtomicClaim,
        candidates: list[tuple[Passage, Document | None, StanceScoreResult, str]],
        budget: BudgetTracker | None = None,
    ) -> AdjudicationBatchResult:
        res = await super().adjudicate_batch(atomic_claim, candidates, budget=budget)
        self._stats.adj_statuses[res.status.value] += 1
        if res.status == AdjudicationStatus.ADJUDICATED:
            self._stats.adj_claims_touched.add(atomic_claim.claim_id)
            self._stats.adj_passages += len(res.judgments_by_passage_id)
        return res


def _install_provider_spies(stats: _TelemetryCollector) -> Any:
    """Wrap GeminiLLMClient.generate_structured and TavilySearchProvider.search for exact usage accounting."""
    orig_gen_struct = GeminiLLMClient.generate_structured
    orig_tavily_search = TavilySearchProvider.search

    async def wrapped_gen_struct(
        self: GeminiLLMClient,
        prompt: str,
        response_schema: type[_T],
        system_instruction: str | None = None,
        temperature: float = 0.0,
    ) -> _T:
        stats.gemini_calls += 1
        res = await orig_gen_struct(
            self,
            prompt=prompt,
            response_schema=response_schema,
            system_instruction=system_instruction,
            temperature=temperature,
        )
        if self.last_usage:
            stats.prompt_tokens += self.last_usage[0]
            stats.output_tokens += self.last_usage[1]
        return res

    async def wrapped_tavily_search(
        self: TavilySearchProvider,
        query: str,
        max_results: int = 5,
        domain_filter: list[str] | None = None,
    ) -> Any:
        stats.tavily_calls += 1
        return await orig_tavily_search(self, query=query, max_results=max_results, domain_filter=domain_filter)

    cast(Any, GeminiLLMClient).generate_structured = wrapped_gen_struct
    cast(Any, TavilySearchProvider).search = wrapped_tavily_search

    import tathvyn.orchestration.graph as graph_mod

    g_mod: Any = graph_mod
    orig_suff = g_mod.calculate_evidence_sufficiency

    def wrapped_suff(*args: Any, **kwargs: Any) -> Any:
        res = orig_suff(*args, **kwargs)
        if not res.is_sufficient:
            for r in getattr(res, "rejection_reasons", ()):
                stats.suff_rejections[r] += 1
        return res

    g_mod.calculate_evidence_sufficiency = wrapped_suff
    return orig_gen_struct, orig_tavily_search


def _compute_split_breakdown(
    results: list[dict[str, Any]],
    raw_cases: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Compute definitive precision, false support/refutation denominators, and abstention metrics."""
    def_preds = [
        r for r in results
        if r["predicted_verdict"] in {
            InternalVerdict.SUPPORTED.value,
            InternalVerdict.REFUTED.value,
            InternalVerdict.PARTIALLY_SUPPORTED.value,
        }
    ]
    def_correct = sum(1 for r in def_preds if r["is_correct"])
    def_wrong = len(def_preds) - def_correct

    pred_supp = [
        r for r in results
        if r["predicted_verdict"] in {InternalVerdict.SUPPORTED.value, InternalVerdict.PARTIALLY_SUPPORTED.value}
    ]
    false_supp = sum(1 for r in pred_supp if not r["is_correct"])
    strict_supp = [r for r in results if r["predicted_verdict"] == InternalVerdict.SUPPORTED.value]
    strict_false_supp = sum(1 for r in strict_supp if not r["is_correct"])
    non_supp_true = sum(
        1 for r in results
        if r["expected_verdict"] not in {InternalVerdict.SUPPORTED.value, InternalVerdict.PARTIALLY_SUPPORTED.value}
    )

    pred_ref = [r for r in results if r["predicted_verdict"] == InternalVerdict.REFUTED.value]
    false_ref = sum(1 for r in pred_ref if not r["is_correct"])
    non_ref_true = sum(1 for r in results if r["expected_verdict"] != InternalVerdict.REFUTED.value)

    corr_confs = [float(r["confidence"]) for r in results if r["is_correct"]]
    err_confs = [float(r["confidence"]) for r in results if not r["is_correct"]]

    forbidden_hits = 0
    if raw_cases is not None:
        for case, r in zip(raw_cases, results, strict=True):
            if r["predicted_verdict"] in case.get("forbid_verdicts", []):
                forbidden_hits += 1

    return {
        "definitive_correct": def_correct,
        "definitive_wrong": def_wrong,
        "definitive_total": len(def_preds),
        "definitive_precision": round(def_correct / len(def_preds), 4) if def_preds else None,
        "pred_support_or_partial_total": len(pred_supp),
        "false_support_or_partial_count": false_supp,
        "false_support_rate_given_pred": round(false_supp / len(pred_supp), 4) if pred_supp else None,
        "false_support_rate_given_non_supp": round(false_supp / non_supp_true, 4) if non_supp_true else None,
        "strict_supported_total": len(strict_supp),
        "strict_false_supported_count": strict_false_supp,
        "pred_refuted_total": len(pred_ref),
        "false_refuted_count": false_ref,
        "false_refutation_rate_given_pred": round(false_ref / len(pred_ref), 4) if pred_ref else None,
        "false_refutation_rate_given_non_ref": round(false_ref / non_ref_true, 4) if non_ref_true else None,
        "forbidden_hits": forbidden_hits,
        "mean_conf_correct": round(sum(corr_confs) / len(corr_confs), 4) if corr_confs else None,
        "mean_conf_incorrect": round(sum(err_confs) / len(err_confs), 4) if err_confs else None,
    }


async def eval_split(
    name: str,
    file_path: Path,
    ev_engine: EvidenceAssessmentEngine,
    stats: _TelemetryCollector,
    *,
    is_adversarial: bool = False,
    include_cases: bool = False,
) -> dict[str, Any]:
    stats.reset()
    runner = BenchmarkRunner()
    runner._shared_evidence_engine = ev_engine
    metrics, results = await runner.run_benchmark(file_path)
    settings = get_settings()

    latencies = sorted(float(r["latency_ms"]) for r in results)
    p50 = round(statistics.median(latencies), 2) if latencies else 0.0
    p95 = round(latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))], 2) if latencies else 0.0
    adjudication_unavail = sum(1 for r in results if r["stop_reason"] == "ADJUDICATION_UNAVAILABLE")

    raw_cases: list[dict[str, Any]] | None = None
    if is_adversarial:
        with open(file_path, encoding="utf-8") as f:
            raw_cases = json.load(f)

    breakdown = _compute_split_breakdown(results, raw_cases)
    per_class = {
        k: {
            "precision": v.precision,
            "recall": v.recall,
            "f1": v.f1,
            "support": v.support,
        }
        for k, v in metrics.per_class_metrics.items()
        if v.support > 0 or metrics.confusion_matrix.get(k, {}).get(k, 0) > 0
    }
    gemini_usd = (
        (stats.prompt_tokens / 1_000_000.0) * settings.gemini_input_usd_per_1m
        + (stats.output_tokens / 1_000_000.0) * settings.gemini_output_usd_per_1m
    )

    adj_claims = [r for r in results if r["stop_reason"] != "UNVERIFIABLE"]
    adj_batches_ok = stats.adj_statuses.get(AdjudicationStatus.ADJUDICATED.value, 0)
    adj_claim_acc = (
        round(sum(1 for r in adj_claims if r["is_correct"]) / len(adj_claims), 4)
        if adj_claims and stats.router_escalated > 0
        else None
    )

    out: dict[str, Any] = {
        "name": name,
        "samples": metrics.total_samples,
        "correct_count": sum(1 for r in results if r["is_correct"]),
        "accuracy": metrics.accuracy,
        "wilson_ci_95": metrics.wilson_ci_accuracy,
        "macro_f1": metrics.macro_f1,
        "ece": metrics.expected_calibration_error,
        "brier_correctness": metrics.brier_correctness,
        "selective_risk": metrics.selective_risk,
        "definitive_precision": metrics.definitive_precision,
        "coverage": metrics.coverage,
        "operational_errors": metrics.operational_error_count,
        "adjudication_unavailable": adjudication_unavail,
        "p50_ms": p50,
        "p95_ms": p95,
        "per_class_metrics": per_class,
        "breakdown": breakdown,
        "routing_and_adjudication": {
            "router_batches": stats.router_batches,
            "router_escalated": stats.router_escalated,
            "escalation_rate": round(stats.router_escalated / stats.router_batches, 4)
            if stats.router_batches
            else 0.0,
            "routing_reasons": dict(stats.routing_reasons),
            "adj_statuses": dict(stats.adj_statuses),
            "adj_batches_succeeded": adj_batches_ok,
            "adj_passages_adjudicated": stats.adj_passages,
            "verifiable_claim_accuracy_with_adjudication": adj_claim_acc,
            "sufficiency_rejection_reasons": dict(stats.suff_rejections),
        },
        "provider_usage": {
            "gemini_calls": stats.gemini_calls,
            "prompt_tokens": stats.prompt_tokens,
            "output_tokens": stats.output_tokens,
            "total_tokens": stats.prompt_tokens + stats.output_tokens,
            "estimated_usd": round(gemini_usd, 6),
        },
    }
    if include_cases:
        out["case_outcomes"] = [
            {
                "claim_id": r["claim_id"],
                "expected": r["expected_verdict"],
                "predicted": r["predicted_verdict"],
                "is_correct": r["is_correct"],
                "confidence": r["confidence"],
                "sufficiency": r["evidence_sufficiency"],
                "stop_reason": r["stop_reason"],
                "latency_ms": r["latency_ms"],
            }
            for r in results
        ]
    return out


async def main() -> None:
    rss_start, peak_start = get_rss_mb()
    settings = get_settings()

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

    parser = __import__("argparse").ArgumentParser()
    parser.add_argument("--allow-live", action="store_true", help="Authorize billable Gemini/Tavily API calls.")
    parser.add_argument("--include-holdout-v2", action="store_true", help="Execute frozen adversarial_holdout_v2.json once.")
    parser.add_argument("--max-usd", type=float, default=0.15)
    args = parser.parse_args()
    allow_live = bool(args.allow_live)
    include_h2 = bool(args.include_holdout_v2)

    stats = _TelemetryCollector()
    _install_provider_spies(stats)

    ledger: SharedEvaluationBudgetLedger | None = None
    restore_ledger = None
    if allow_live:
        ledger_file = _ROOT.parent / "project_audit" / "eval_budget_ledger_authorized.json"
        ledger = SharedEvaluationBudgetLedger(
            max_authorized_usd=args.max_usd,
            ledger_path=ledger_file,
            run_label="post_remediation_live_eval",
        )
        restore_ledger = ledger.install_provider_guards()

    try:
        # 1. NLI-Only Baseline on identical evidence
        nli_router = _InstrumentedRiskRouter(stats)
        nli_adj = _PassthroughLocalNLIAdjudicator()
        nli_engine = EvidenceAssessmentEngine(
            reranker=reranker,
            nli_model=nli,
            embedding_model=emb,
            risk_router=nli_router,
            adjudicator=nli_adj,
        )
        nli_only_splits = [
            await eval_split("SEED50_NLI_ONLY", _DATA / "benchmark_seed_v1.json", nli_engine, stats),
            await eval_split("CAL18_NLI_ONLY", _DATA / "calibration_split_v1.json", nli_engine, stats),
            await eval_split(
                "ADV12_NLI_ONLY",
                _DATA / "adversarial_baseline_v1.json",
                nli_engine,
                stats,
                is_adversarial=True,
                include_cases=True,
            ),
        ]
        if include_h2:
            nli_only_splits.append(
                await eval_split(
                    "HOLD2_12_NLI_ONLY",
                    _DATA / "adversarial_holdout_v2.json",
                    nli_engine,
                    stats,
                    is_adversarial=True,
                    include_cases=True,
                )
            )

        # 2. Real Hybrid Inference Engine (only when --allow-live is explicitly approved)
        hybrid_splits: list[dict[str, Any]] = []
        if allow_live:
            hybrid_router = _InstrumentedRiskRouter(stats)
            hybrid_adj = _InstrumentedAdjudicator(stats)
            hybrid_engine = EvidenceAssessmentEngine(
                reranker=reranker,
                nli_model=nli,
                embedding_model=emb,
                risk_router=hybrid_router,
                adjudicator=hybrid_adj,
            )
            hybrid_splits = [
                await eval_split("SEED50_HYBRID", _DATA / "benchmark_seed_v1.json", hybrid_engine, stats),
                await eval_split("CAL18_HYBRID", _DATA / "calibration_split_v1.json", hybrid_engine, stats),
                await eval_split(
                    "ADV12_HYBRID",
                    _DATA / "adversarial_baseline_v1.json",
                    hybrid_engine,
                    stats,
                    is_adversarial=True,
                    include_cases=True,
                ),
            ]
            if include_h2:
                hybrid_splits.append(
                    await eval_split(
                        "HOLD2_12_HYBRID",
                        _DATA / "adversarial_holdout_v2.json",
                        hybrid_engine,
                        stats,
                        is_adversarial=True,
                        include_cases=True,
                    )
                )

        # 3. 4x Concurrency Telemetry (local engine with real NLI)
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
            evidence_engine=nli_engine,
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

        # 4. Live E2E Retrieval Canaries (only with --allow-live authorization)
        live_runs: list[dict[str, Any]] = []
        if allow_live and settings.tavily_api_key.get_secret_value().strip():
            live_engine = AdaptiveResearchEngine(
                evidence_engine=EvidenceAssessmentEngine(
                    reranker=reranker,
                    nli_model=nli,
                    embedding_model=emb,
                    risk_router=_InstrumentedRiskRouter(stats),
                    adjudicator=_InstrumentedAdjudicator(stats),
                )
            )
            for canary_claim, expected_kind in [
                ("rahul gandhi killed narendra modi", "SVO_FALSEHOOD"),
                ("NASA launched the Europa Clipper spacecraft in October 2024.", "SUPPORTED_PRIMARY_FACT"),
                ("Chocolate ice cream is better than vanilla ice cream.", "UNVERIFIABLE_OPINION"),
            ]:
                stats.reset()
                lt0 = time.perf_counter()
                ldec, lstate = await live_engine.verify(
                    claim_text=canary_claim,
                    depth=ResearchDepth.FAST,
                )
                live_runs.append(
                    {
                        "kind": expected_kind,
                        "claim": canary_claim,
                        "verdict": ldec.verdict.value,
                        "confidence": ldec.confidence,
                        "abstention_confidence": ldec.abstention_confidence,
                        "evidence_sufficiency": ldec.evidence_sufficiency,
                        "stop_reason": ldec.stop_reason,
                        "latency_ms": round((time.perf_counter() - lt0) * 1000, 1),
                        "queries_used": lstate.budget_consumed.search_queries_used,
                        "docs_fetched": lstate.budget_consumed.documents_fetched,
                        "tavily_calls": stats.tavily_calls,
                        "gemini_calls": stats.gemini_calls,
                        "prompt_tokens": stats.prompt_tokens,
                        "output_tokens": stats.output_tokens,
                        "estimated_cost_usd": float(lstate.budget_consumed.estimated_cost_usd),
                    }
                )
    finally:
        if restore_ledger is not None:
            restore_ledger()

    rss_end, peak_end = get_rss_mb()

    total_gemini_calls = sum(s["provider_usage"]["gemini_calls"] for s in hybrid_splits) + sum(
        int(r["gemini_calls"]) for r in live_runs
    )
    total_prompt_tokens = sum(s["provider_usage"]["prompt_tokens"] for s in hybrid_splits) + sum(
        int(r["prompt_tokens"]) for r in live_runs
    )
    total_output_tokens = sum(s["provider_usage"]["output_tokens"] for s in hybrid_splits) + sum(
        int(r["output_tokens"]) for r in live_runs
    )
    total_tavily_calls = sum(int(r["tavily_calls"]) for r in live_runs)
    total_hybrid_usd = sum(s["provider_usage"]["estimated_usd"] for s in hybrid_splits) + sum(
        float(r["estimated_cost_usd"]) for r in live_runs
    )

    summary = {
        "model_used": settings.llm_model_name,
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
        "nli_only_splits": nli_only_splits,
        "real_hybrid_splits": hybrid_splits,
        "concurrency_4x": {
            "elapsed_ms": conc_elapsed_ms,
            "verdicts": [r.verdict.value for r in conc_res],
        },
        "live_e2e_runs": live_runs,
        "grand_totals": {
            "gemini_calls": total_gemini_calls,
            "prompt_tokens": total_prompt_tokens,
            "output_tokens": total_output_tokens,
            "total_tokens": total_prompt_tokens + total_output_tokens,
            "tavily_calls": total_tavily_calls,
            "total_estimated_usd": round(total_hybrid_usd, 6),
        },
        "shared_ledger": ledger.summary() if ledger is not None else None,
    }
    out_name = "post_remediation_live_telemetry.json" if allow_live else "post_remediation_offline_telemetry.json"
    out_path = _ROOT.parent / "project_audit" / out_name
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(f"WROTE_TELEMETRY:{out_path}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
