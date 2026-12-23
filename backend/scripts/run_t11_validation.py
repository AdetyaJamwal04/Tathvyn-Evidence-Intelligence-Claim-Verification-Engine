"""T11: Consumed Adversarial Regression (HOLD10 + HOLD2_12), Live E2E Canary & Operational Probes.

Strictly enforces the shared $2.00 USD cumulative budget ledger (v2_edd_budget_ledger.json).
"""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.wintypes
import json
import sys
import time
from pathlib import Path
from typing import Any

from tathvyn.common.config import get_settings
from tathvyn.common.enums import ResearchDepth
from tathvyn.evaluation.budget_ledger import SharedEvaluationBudgetLedger
from tathvyn.evaluation.extended_metrics import percentile
from tathvyn.evaluation.runner import BenchmarkRunner
from tathvyn.evidence.adjudicator import GeminiEvidenceAdjudicator
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.evidence.risk_router import RiskRouter, RoutingMode
from tathvyn.models.embedding import BGEEmbeddingModel
from tathvyn.models.nli import DeBERTaNLIModel
from tathvyn.models.reranker import BGERerankerModel
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.retrieval.fetcher import HTTPDocumentFetcher
from tathvyn.retrieval.providers.manager import SearchProviderManager
from tathvyn.retrieval.providers.tavily_provider import TavilySearchProvider

_LIVE_CANARIES: list[tuple[str, str]] = [
    ("NASA_EUROPA_CLIPPER", "NASA launched the Europa Clipper spacecraft in October 2024."),
    ("SVO_FALSEHOOD", "rahul gandhi killed narendra modi"),
    ("UNVERIFIABLE_OPINION", "Chocolate ice cream is better than vanilla ice cream."),
    ("SCIENTIFIC_SPEED_OF_LIGHT", "The speed of light in vacuum is 299,792,458 meters per second."),
    ("HISTORICAL_PENICILLIN", "Alexander Fleming discovered penicillin in 1928."),
    ("MEDICAL_FALSEHOOD", "Antibiotics kill influenza viruses directly."),
    ("ASTRONOMY_JWST", "The James Webb Space Telescope operates around Sun-Earth Lagrange Point 2."),
    ("MYTH_BRAIN_10_PCT", "Humans use only 10 percent of their brain."),
]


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


def _rss_mb() -> tuple[float, float]:
    c = _PROCESS_MEMORY_COUNTERS_EX()
    c.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS_EX)
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = ctypes.wintypes.HANDLE
    k32.K32GetProcessMemoryInfo.argtypes = [
        ctypes.wintypes.HANDLE,
        ctypes.POINTER(_PROCESS_MEMORY_COUNTERS_EX),
        ctypes.wintypes.DWORD,
    ]
    k32.K32GetProcessMemoryInfo.restype = ctypes.wintypes.BOOL
    if not k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
        return (0.0, 0.0)
    mb = 1024.0 * 1024.0
    return (round(c.WorkingSetSize / mb, 1), round(c.PeakWorkingSetSize / mb, 1))


async def _main() -> int:
    root = Path(__file__).resolve().parents[1]
    ledger_path = (root / "../project_audit/v2_edd_budget_ledger.json").resolve()
    ledger = SharedEvaluationBudgetLedger(
        max_authorized_usd=2.00,
        ledger_path=ledger_path,
        run_label="v2_t11_validation",
    )
    ledger.install_provider_guards()

    rss_start = _rss_mb()
    t_cold = time.perf_counter()
    emb = BGEEmbeddingModel()
    rer = BGERerankerModel()
    nli = DeBERTaNLIModel()
    await emb.embed_texts(["warm up embedding"])
    await rer.rerank("warm up", [("p1", "warm up passage")], top_k=1)
    await nli.predict_batch([("warm up passage", "warm up")])
    cold_start_s = round(time.perf_counter() - t_cold, 3)
    rss_warm = _rss_mb()

    router = RiskRouter(mode=RoutingMode.SELECTIVE_HYBRID)
    adj = GeminiEvidenceAdjudicator()
    ev_engine = EvidenceAssessmentEngine(
        embedding_model=emb,
        reranker=rer,
        nli_model=nli,
        risk_router=router,
        adjudicator=adj,
    )

    # 1. Consumed Adversarial Regression (HOLD10 + HOLD2_12)
    reg_results: dict[str, Any] = {}
    for label, fname in [
        ("HOLD10", "adversarial_holdout_v1.json"),
        ("HOLD2_12", "adversarial_holdout_v2.json"),
    ]:
        fpath = root / "tests" / "benchmarks" / "data" / fname
        runner = BenchmarkRunner()
        runner._shared_evidence_engine = ev_engine
        metrics, outcomes = await runner.run_benchmark(fpath)
        raw_cases = json.loads(fpath.read_text(encoding="utf-8"))
        forbid_map = {str(c.get("claim_id")): set(c.get("forbid_verdicts", [])) for c in raw_cases}
        forbid_hits = sum(
            1 for o in outcomes if o["predicted_verdict"] in forbid_map.get(str(o["claim_id"]), set())
        )
        reg_results[label] = {
            "samples": metrics.total_samples,
            "accuracy": metrics.accuracy,
            "macro_f1": metrics.macro_f1,
            "definitive_precision": metrics.definitive_precision,
            "coverage": metrics.coverage,
            "selective_risk": metrics.selective_risk,
            "forbidden_hits": forbid_hits,
            "operational_errors": metrics.operational_error_count,
            "cases": [
                {
                    "claim_id": o["claim_id"],
                    "expected": o["expected_verdict"],
                    "predicted": o["predicted_verdict"],
                    "is_correct": o["is_correct"],
                    "confidence": round(float(o["confidence"]), 4),
                    "stop_reason": o["stop_reason"],
                }
                for o in outcomes
            ],
        }

    # 2. Live E2E Retrieval Canaries (Tavily + HTTP + SELECTIVE_HYBRID Gemini)
    settings = get_settings()
    live_outcomes: list[dict[str, Any]] = []
    live_lats: list[float] = []
    if settings.tavily_api_key.get_secret_value().strip():
        live_engine = AdaptiveResearchEngine(
            search_provider=SearchProviderManager(primary_provider=TavilySearchProvider()),
            document_fetcher=HTTPDocumentFetcher(),
            evidence_engine=ev_engine,
        )
        for kind, claim_text in _LIVE_CANARIES:
            t0 = time.perf_counter()
            dec, st = await live_engine.verify(claim_text=claim_text, depth=ResearchDepth.FAST)
            lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            live_lats.append(lat_ms)
            live_outcomes.append(
                {
                    "kind": kind,
                    "claim": claim_text,
                    "verdict": dec.verdict.value,
                    "confidence": round(dec.confidence, 4),
                    "evidence_sufficiency": round(dec.evidence_sufficiency, 4),
                    "stop_reason": dec.stop_reason,
                    "latency_ms": lat_ms,
                    "docs_fetched": st.budget_consumed.documents_fetched,
                    "queries_used": st.budget_consumed.search_queries_used,
                    "passage_tokens_used": st.budget_consumed.passage_tokens_used,
                    "llm_tokens_used": st.budget_consumed.llm_tokens_used,
                    "citations": len(dec.citations),
                }
            )

    # 3. 4x Concurrency Probe (offline/local NLI_ONLY to avoid redundant spend)
    conc_engine = AdaptiveResearchEngine(
        evidence_engine=EvidenceAssessmentEngine(
            embedding_model=emb,
            reranker=rer,
            nli_model=nli,
            risk_router=RiskRouter(mode=RoutingMode.NLI_ONLY),
            adjudicator=adj,
        )
    )
    t_c = time.perf_counter()
    conc_res = await asyncio.gather(
        *[
            conc_engine.verify(
                claim_text="Chocolate ice cream is better than vanilla ice cream.",
                depth=ResearchDepth.FAST,
            )
            for _ in range(4)
        ]
    )
    conc_ms = round((time.perf_counter() - t_c) * 1000.0, 2)
    rss_end = _rss_mb()

    report = {
        "cold_start_s": cold_start_s,
        "rss_mb": {
            "start": {"current": rss_start[0], "peak": rss_start[1]},
            "warm": {"current": rss_warm[0], "peak": rss_warm[1]},
            "end": {"current": rss_end[0], "peak": rss_end[1]},
            "peak_gib": round(rss_end[1] / 1024.0, 3),
        },
        "concurrency_4x": {
            "elapsed_ms": conc_ms,
            "verdicts": [d.verdict.value for d, _ in conc_res],
        },
        "consumed_regression": reg_results,
        "live_e2e_canaries": live_outcomes,
        "live_latency_ms": {
            "p50": percentile(live_lats, 50),
            "p95": percentile(live_lats, 95),
            "p99": percentile(live_lats, 99),
        },
        "ledger": ledger.summary(),
    }
    out_path = root / "reports" / "v2_t11_live_and_regression.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"WROTE_T11: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
