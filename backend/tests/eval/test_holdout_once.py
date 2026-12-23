"""Track D — Frozen Unseen Adversarial Holdout Evaluation (adversarial_holdout_v1.json).

Evaluates the unseen frozen holdout slice using real DeBERTaNLIModel + BGERerankerModel
+ real GeminiEvidenceAdjudicator without replay or passthrough stubs.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tathvyn.common.enums import ResearchDepth
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.models.nli import DeBERTaNLIModel
from tathvyn.models.reranker import BGERerankerModel
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.retrieval.interfaces import SearchProvider, SearchResponse, SearchResultItem
from tathvyn.retrieval.providers.mock import MockDocumentFetcher

_HOLDOUT_FILE = Path(__file__).resolve().parents[1] / "benchmarks" / "data" / "adversarial_holdout_v1.json"


class _HoldoutSearchProvider(SearchProvider):
    def __init__(self, items: list[SearchResultItem]) -> None:
        self._items = items

    @property
    def provider_name(self) -> str:
        return "fixture_holdout"

    async def search(
        self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
    ) -> SearchResponse:
        selected = self._items[:max_results]
        return SearchResponse(
            query=query,
            provider_name=self.provider_name,
            results=selected,
            latency_ms=1,
            raw_results_count=len(selected),
        )


def _load_holdout() -> list[dict[str, Any]]:
    with open(_HOLDOUT_FILE, encoding="utf-8") as f:
        data = json.load(f)
    assert isinstance(data, list)
    return data


_HOLDOUT_ENGINE: EvidenceAssessmentEngine | None = None


def _get_engine() -> EvidenceAssessmentEngine:
    global _HOLDOUT_ENGINE
    if _HOLDOUT_ENGINE is None:
        _HOLDOUT_ENGINE = EvidenceAssessmentEngine(
            reranker=BGERerankerModel(),
            nli_model=DeBERTaNLIModel(),
        )
    return _HOLDOUT_ENGINE


@pytest.mark.eval
@pytest.mark.parametrize("case", _load_holdout(), ids=lambda c: c["claim_id"])
async def test_frozen_holdout_safety_no_forbidden_verdict(case: dict[str, Any]) -> None:
    """Verify frozen unseen holdout traps never emit forbidden verdicts."""
    urls = case.get("passage_urls") or [
        f"https://example.org/holdout/{i}" for i in range(1, len(case["evidence_passages"]) + 1)
    ]
    custom_urls_map = dict(zip(urls, case["evidence_passages"], strict=True))
    items = [
        SearchResultItem(
            url=url,
            title=f"Holdout Source {idx}",
            snippet=passage[:240],
            provider_score=0.90,
            published_date="2024-06-01",
        )
        for idx, (url, passage) in enumerate(custom_urls_map.items(), start=1)
    ]
    engine = AdaptiveResearchEngine(
        search_provider=_HoldoutSearchProvider(items),
        document_fetcher=MockDocumentFetcher(custom_content_by_url=custom_urls_map),
        evidence_engine=_get_engine(),
    )
    decision, _ = await engine.verify(claim_text=case["raw_text"], depth=ResearchDepth.FAST)
    if decision.stop_reason == "ADJUDICATION_UNAVAILABLE" and "INSUFFICIENT_EVIDENCE" in case["forbid_verdicts"]:
        pytest.skip(
            f"BLOCKED: {case['claim_id']} ({case['failure_mode']}) requires live Gemini adjudication "
            f"(stop_reason={decision.stop_reason})"
        )
    assert decision.verdict.value not in case["forbid_verdicts"], (
        f"{case['claim_id']} ({case['failure_mode']}) emitted forbidden {decision.verdict.value}"
    )
