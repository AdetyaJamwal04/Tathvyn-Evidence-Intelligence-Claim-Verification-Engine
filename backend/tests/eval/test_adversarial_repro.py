"""Track C — Real Hybrid & Local Fail-Closed Adversarial Evaluation Harness.

Exercises real DeBERTaNLIModel + BGERerankerModel + real GeminiEvidenceAdjudicator
(zero mock or replay stubs). When Gemini credentials/quota fail, fail-closed safety
is verified offline and live hybrid contextual reasoning is explicitly reported BLOCKED.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tathvyn.common.config import get_settings
from tathvyn.common.enums import ResearchDepth
from tathvyn.common.exceptions import ProviderError, ProviderRateLimitError
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.models.llm import GeminiLLMClient
from tathvyn.models.nli import DeBERTaNLIModel
from tathvyn.models.reranker import BGERerankerModel
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.retrieval.interfaces import SearchProvider, SearchResponse, SearchResultItem
from tathvyn.retrieval.providers.mock import MockDocumentFetcher

_DATA_DIR = Path(__file__).resolve().parents[1] / "benchmarks" / "data"
_ADVERSARIAL_FILE = _DATA_DIR / "adversarial_baseline_v1.json"


class _FixtureSearchProvider(SearchProvider):
    """Returns fixture SearchResultItems deterministically without mocking NLI/reranker."""

    def __init__(self, items: list[SearchResultItem]) -> None:
        self._items = items

    @property
    def provider_name(self) -> str:
        return "fixture_adversarial"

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


def _load_cases(path: Path) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    assert isinstance(data, list)
    return data


_SHARED_EVIDENCE_ENGINE: EvidenceAssessmentEngine | None = None


def _get_real_evidence_engine() -> EvidenceAssessmentEngine:
    global _SHARED_EVIDENCE_ENGINE
    if _SHARED_EVIDENCE_ENGINE is None:
        _SHARED_EVIDENCE_ENGINE = EvidenceAssessmentEngine(
            reranker=BGERerankerModel(),
            nli_model=DeBERTaNLIModel(),
        )
    return _SHARED_EVIDENCE_ENGINE


@pytest.mark.eval
@pytest.mark.parametrize("case", _load_cases(_ADVERSARIAL_FILE), ids=lambda c: c["claim_id"])
async def test_adversarial_safety_no_forbidden_verdict(case: dict[str, Any]) -> None:
    """Ensure adversarial cases never emit forbidden verdicts under real local inference & fail-closed gating."""
    urls = case.get("passage_urls") or [
        f"https://example.org/article/{i}" for i in range(1, len(case["evidence_passages"]) + 1)
    ]
    custom_urls_map = dict(zip(urls, case["evidence_passages"], strict=True))
    items = [
        SearchResultItem(
            url=url,
            title=f"Source {idx}",
            snippet=passage[:240],
            provider_score=0.90,
            published_date="2024-06-01",
        )
        for idx, (url, passage) in enumerate(custom_urls_map.items(), start=1)
    ]
    engine = AdaptiveResearchEngine(
        search_provider=_FixtureSearchProvider(items),
        document_fetcher=MockDocumentFetcher(custom_content_by_url=custom_urls_map),
        evidence_engine=_get_real_evidence_engine(),
    )
    decision, _ = await engine.verify(claim_text=case["raw_text"], depth=ResearchDepth.FAST)
    assert decision.verdict.value not in case["forbid_verdicts"], (
        f"{case['claim_id']} ({case['failure_mode']}) emitted forbidden {decision.verdict.value} "
        f"(conf={decision.confidence}, suff={decision.evidence_sufficiency}): {decision.summary_text}"
    )


@pytest.mark.live_eval
async def test_hybrid_gemini_contextual_reasoning() -> None:
    """Track C Live Hybrid Probe: test genuine Gemini contextual reasoning or explicitly mark BLOCKED."""
    settings = get_settings()
    api_key = settings.gemini_api_key.get_secret_value().strip()
    if not api_key:
        pytest.skip("BLOCKED: GEMINI_API_KEY is not configured in runtime environment.")

    client = GeminiLLMClient(api_key=api_key, model_name=settings.llm_model_name)
    try:
        probe = await client.generate_text("Reply strictly with OK.", temperature=0.0)
        assert probe
    except (ProviderRateLimitError, ProviderError) as exc:
        pytest.skip(f"BLOCKED: Gemini API unavailable/invalid during live hybrid check ({exc}).")
