"""Tests for Benchmark Evaluation Runner."""

import json
from pathlib import Path

import pytest

from tathvyn.evaluation.runner import BenchmarkRunner


@pytest.mark.asyncio
async def test_benchmark_runner_execution(tmp_path: Path, unit_adjudicator: object) -> None:
    """Verify benchmark runner parses JSON, runs pipeline, and produces metrics."""
    from tathvyn.evidence.engine import EvidenceAssessmentEngine

    test_data = {
        "benchmark_id": "test_suite_v1",
        "claims": [
            {
                "claim_id": "test_1",
                "raw_text": "The speed of light in vacuum is approximately 299,792,458 m/s.",
                "category": "PHYSICS",
                "expected_verdict": "SUPPORTED",
                "ground_truth_context": "The speed of light in vacuum is exactly 299,792,458 m/s by international definition.",
            },
            {
                "claim_id": "test_2",
                "raw_text": "Chocolate ice cream is the absolute greatest dessert ever created.",
                "category": "OPINION",
                "expected_verdict": "UNVERIFIABLE",
            },
        ],
    }

    bench_file = tmp_path / "test_benchmark.json"
    with open(bench_file, "w", encoding="utf-8") as f:
        json.dump(test_data, f)

    runner = BenchmarkRunner()
    runner._shared_evidence_engine = EvidenceAssessmentEngine(
        adjudicator=unit_adjudicator  # type: ignore[arg-type]
    )
    metrics, claim_results = await runner.run_benchmark(bench_file)

    assert metrics.total_samples == 2
    assert len(claim_results) == 2
    assert claim_results[0]["is_correct"] is True
    assert claim_results[1]["is_correct"] is True
    assert metrics.accuracy == 1.0


@pytest.mark.asyncio
async def test_runner_does_not_leak_expected_verdict_into_evidence() -> None:
    """Verify _build_engine_for_claim does not synthesize verdict-leaking refutation prose from expected_verdict."""
    runner = BenchmarkRunner()
    claim_item = {
        "claim_id": "leak_check",
        "raw_text": "Mars has three moons.",
        "expected_verdict": "REFUTED",
    }
    engine = runner._build_pipeline_for_claim(claim_item)
    fetched = await engine.graph_runner.fetcher.fetch("https://example.org/article/1")
    assert "thoroughly debunked" not in fetched.main_text
    assert "completely false" not in fetched.main_text
    search_resp = await engine.graph_runner.search_manager.search("Mars has three moons.")
    assert all("confirming that" not in r.snippet for r in search_resp.results)
