"""Benchmark Evaluation Runner.

Loads benchmark datasets, executes batch verification through AdaptiveResearchEngine,
computes statistical metrics, and generates evaluation reports.
"""

import json
import time
from pathlib import Path
from typing import Any

from tathvyn.common.enums import ResearchDepth
from tathvyn.common.logging import get_logger
from tathvyn.evaluation.metrics import BenchmarkMetricsResult, evaluate_benchmark_predictions
from tathvyn.evaluation.reporter import BenchmarkReporter
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.retrieval.interfaces import (
    SearchProvider,
    SearchResponse,
    SearchResultItem,
)
from tathvyn.retrieval.providers.mock import MockDocumentFetcher

logger = get_logger("benchmark_runner")


class _FixedBenchmarkSearchProvider(SearchProvider):
    """Returns only the explicit evidence passages for the active benchmark claim."""

    def __init__(self, items: list[SearchResultItem]) -> None:
        self._items = items

    @property
    def provider_name(self) -> str:
        return "benchmark_static"

    async def search(
        self,
        query: str,
        max_results: int = 5,
        domain_filter: list[str] | None = None,
    ) -> SearchResponse:
        selected = self._items[:max_results]
        return SearchResponse(
            query=query,
            provider_name=self.provider_name,
            results=selected,
            latency_ms=1,
            raw_results_count=len(selected),
        )


class BenchmarkRunner:
    """Automated benchmark dataset execution and evaluation engine."""

    def __init__(self, engine: AdaptiveResearchEngine | None = None) -> None:
        self.engine = engine
        self.reporter = BenchmarkReporter()
        self._shared_evidence_engine: EvidenceAssessmentEngine | None = None

    def _build_pipeline_for_claim(self, claim_item: dict[str, Any]) -> AdaptiveResearchEngine:
        """Construct an engine backed only by explicit claim evidence passages (never expected_verdict)."""
        if self.engine is not None:
            return self.engine

        if self._shared_evidence_engine is None:
            self._shared_evidence_engine = EvidenceAssessmentEngine()

        custom_urls_map: dict[str, str] = {}
        search_items: list[SearchResultItem] = []
        passages = claim_item.get("evidence_passages")
        ground_truth_context = str(claim_item.get("ground_truth_context", "")).strip()

        if isinstance(passages, list) and passages:
            clean_passages = [str(p).strip() for p in passages if str(p).strip()]
        elif ground_truth_context:
            clean_passages = [ground_truth_context]
        else:
            clean_passages = [
                "General commentary without specific corroborating or contradicting evidence."
            ]

        explicit_urls = claim_item.get("passage_urls")
        for idx, passage in enumerate(clean_passages, start=1):
            url = (
                str(explicit_urls[idx - 1])
                if isinstance(explicit_urls, list) and idx - 1 < len(explicit_urls)
                else f"https://en.wikipedia.org/wiki/Reference_{idx}"
            )
            custom_urls_map[url] = passage
            search_items.append(
                SearchResultItem(
                    url=url,
                    title=f"Reference Source {idx}",
                    snippet=passage[:240],
                    provider_score=max(0.5, 0.95 - (idx - 1) * 0.05),
                    published_date="2024-05-31",
                )
            )

        default_template = clean_passages[0]
        search_provider = _FixedBenchmarkSearchProvider(search_items)
        document_fetcher = MockDocumentFetcher(
            custom_content_by_url=custom_urls_map,
            default_template=default_template,
        )

        return AdaptiveResearchEngine(
            search_provider=search_provider,
            document_fetcher=document_fetcher,
            evidence_engine=self._shared_evidence_engine,
        )

    async def run_benchmark(
        self,
        benchmark_file: str | Path,
        max_claims: int | None = None,
    ) -> tuple[BenchmarkMetricsResult, list[dict[str, Any]]]:
        """Execute all claims in the benchmark file and return computed metrics.

        Args:
            benchmark_file: Path to benchmark JSON file.
            max_claims: Optional limit on number of claims to evaluate.

        Returns:
            tuple: (BenchmarkMetricsResult, list[dict])
        """
        path = Path(benchmark_file)
        if not path.exists():
            raise FileNotFoundError(f"Benchmark file not found at: {path}")

        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        claims: list[dict[str, Any]] = data if isinstance(data, list) else data.get("claims", [])
        if max_claims:
            claims = claims[:max_claims]

        logger.info("Starting benchmark evaluation", count=len(claims), file=str(path))

        y_true: list[str] = []
        y_pred: list[str] = []
        confidences: list[float] = []
        stop_reasons: list[str] = []
        claim_results: list[dict[str, Any]] = []

        for idx, item in enumerate(claims, start=1):
            claim_id = item.get("claim_id") or item.get("benchmark_id", f"claim_{idx}")
            raw_text = item.get("raw_text") or item.get("claim", "")
            expected_verdict = item.get("expected_verdict", "INSUFFICIENT_EVIDENCE")
            category = item.get("category") or item.get("domain", "GENERAL")

            start_t = time.perf_counter()
            engine = self._build_pipeline_for_claim(item)

            try:
                decision, _ = await engine.verify(raw_text, depth=ResearchDepth.FAST)
                pred_verdict = decision.verdict.value
                confidence = decision.confidence
                suff = decision.evidence_sufficiency
                stop_reason = decision.stop_reason
                cit_count = len(decision.citations)
            except Exception as e:
                logger.error("Error evaluating claim in benchmark", claim_id=claim_id, error=str(e))
                pred_verdict = "INSUFFICIENT_EVIDENCE"
                confidence = 0.30
                suff = 0.0
                stop_reason = f"ERROR: {e}"
                cit_count = 0

            latency_ms = round((time.perf_counter() - start_t) * 1000, 2)
            is_correct = pred_verdict == expected_verdict

            y_true.append(expected_verdict)
            y_pred.append(pred_verdict)
            confidences.append(confidence)
            stop_reasons.append(stop_reason)

            result_entry = {
                "claim_id": claim_id,
                "raw_text": raw_text,
                "category": category,
                "expected_verdict": expected_verdict,
                "predicted_verdict": pred_verdict,
                "confidence": confidence,
                "evidence_sufficiency": suff,
                "is_correct": is_correct,
                "latency_ms": latency_ms,
                "citations_count": cit_count,
                "stop_reason": stop_reason,
            }
            claim_results.append(result_entry)

            logger.info(
                "Benchmark claim evaluated",
                index=idx,
                claim_id=claim_id,
                expected=expected_verdict,
                predicted=pred_verdict,
                is_correct=is_correct,
                latency_ms=latency_ms,
            )

        metrics = evaluate_benchmark_predictions(
            y_true=y_true,
            y_pred=y_pred,
            confidences=confidences,
            stop_reasons=stop_reasons,
        )

        return metrics, claim_results
