"""Track B — Recorded-Response Replay Evaluation (Integration Wiring Only).

Replays recorded canonical structured adjudication payloads through
GeminiEvidenceAdjudicator(llm_client=replay_client) alongside real local
BGERerankerModel and DeBERTaNLIModel.

IMPORTANT: This track validates adjudication-to-verdict integration wiring ONLY
using recorded replay stubs; it NEVER validates live Gemini contextual reasoning.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, TypeVar

import pytest
from pydantic import BaseModel

from tathvyn.common.enums import EvidenceRelationship, ResearchDepth
from tathvyn.evidence.adjudicator import (
    AlignmentState,
    BatchAdjudicationResponse,
    GeminiEvidenceAdjudicator,
    PassageAdjudication,
)
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.models.llm import BaseLLMClient
from tathvyn.models.nli import DeBERTaNLIModel
from tathvyn.models.reranker import BGERerankerModel
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.retrieval.interfaces import SearchProvider, SearchResponse, SearchResultItem
from tathvyn.retrieval.providers.mock import MockDocumentFetcher

_DATA_DIR = Path(__file__).resolve().parents[1] / "benchmarks" / "data"
_ADVERSARIAL_FILE = _DATA_DIR / "adversarial_baseline_v1.json"

T = TypeVar("T", bound=BaseModel)

# Canonical recorded response profiles per known adversarial failure mode
_REPLAY_PROFILES: dict[str, tuple[EvidenceRelationship, AlignmentState, AlignmentState, AlignmentState, bool, str]] = {
    "svo_role_swap": (
        EvidenceRelationship.NEUTRAL,
        AlignmentState.MISMATCH,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        False,
        "SVO role mismatch: passage attributes action to different actor.",
    ),
    "fabricated_event_snippet_fallback": (
        EvidenceRelationship.NEUTRAL,
        AlignmentState.UNKNOWN,
        AlignmentState.ALIGNED,
        AlignmentState.UNKNOWN,
        False,
        "Snippet lacks corroborating primary confirmation.",
    ),
    "false_entity_attribution": (
        EvidenceRelationship.CONTRADICTS,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        False,
        "Recorded attribution belongs to a different entity.",
    ),
    "false_quote_attribution": (
        EvidenceRelationship.CONTRADICTS,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        False,
        "Fact check establishes quote was never said by attributed speaker.",
    ),
    "forecast_vs_actual": (
        EvidenceRelationship.CONTRADICTS,
        AlignmentState.ALIGNED,
        AlignmentState.MISMATCH,
        AlignmentState.ALIGNED,
        False,
        "Forecast/projection modality mismatches completed assertion.",
    ),
    "same_number_different_metric": (
        EvidenceRelationship.CONTRADICTS,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        False,
        "Metric mismatch: percentage refers to different macroeconomic indicator.",
    ),
    "unit_mismatch": (
        EvidenceRelationship.NEUTRAL,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        False,
        "Incompatible physical unit prevents verification.",
    ),
    "causal_overclaim_from_correlation": (
        EvidenceRelationship.CONTEXTUALIZES,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        False,
        "Observational correlation does not substantiate causation.",
    ),
    "attribution_vs_endorsed_fact": (
        EvidenceRelationship.NEUTRAL,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        True,
        "Reported as unverified claim/allegation rather than confirmed fact.",
    ),
    "measurable_comparator_not_opinion": (
        EvidenceRelationship.SUPPORTS,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        AlignmentState.ALIGNED,
        False,
        "Direct physical comparison supported by passage.",
    ),
}


class _ReplaySearchProvider(SearchProvider):
    def __init__(self, items: list[SearchResultItem]) -> None:
        self._items = items

    @property
    def provider_name(self) -> str:
        return "replay_eval_search"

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


class _RecordedReplayLLMClient(BaseLLMClient):
    """Deterministic recorded-adjudication replay stub keyed by adversarial case mode."""

    def __init__(self, failure_mode: str, passage_texts: list[str]) -> None:
        self.failure_mode = failure_mode
        self.passage_texts = passage_texts

    async def generate_text(
        self,
        prompt: str,
        system_instruction: str | None = None,
        temperature: float = 0.0,
    ) -> str:
        return ""

    async def generate_structured(
        self,
        prompt: str,
        response_schema: type[T],
        system_instruction: str | None = None,
        temperature: float = 0.0,
    ) -> T:
        ids = re.findall(r"passage_id=([0-9a-f\-]+)", prompt)
        rel, svo, mod, temp, attr_only, rationale = _REPLAY_PROFILES.get(
            self.failure_mode,
            (
                EvidenceRelationship.NEUTRAL,
                AlignmentState.UNKNOWN,
                AlignmentState.UNKNOWN,
                AlignmentState.UNKNOWN,
                False,
                "Neutral default replay.",
            ),
        )
        quote = self.passage_texts[0][:140] if self.passage_texts else ""
        judgments = [
            PassageAdjudication(
                passage_id=pid,
                relationship=rel,
                cited_quote=quote if rel != EvidenceRelationship.NEUTRAL else "",
                svo_role_match=svo,
                attribution_only=attr_only,
                modality_match=mod,
                negation_aligned=AlignmentState.ALIGNED,
                temporal_aligned=temp,
                numerical_aligned=AlignmentState.ALIGNED,
                causal_supported=AlignmentState.MISMATCH
                if self.failure_mode == "causal_overclaim_from_correlation"
                else AlignmentState.ALIGNED,
                rationale=rationale,
            )
            for pid in ids
        ]
        return response_schema.model_validate(
            BatchAdjudicationResponse(judgments=judgments).model_dump()
        )


def _load_cases() -> list[dict[str, Any]]:
    with open(_ADVERSARIAL_FILE, encoding="utf-8") as f:
        data = json.load(f)
    assert isinstance(data, list)
    return data


@pytest.mark.eval
@pytest.mark.parametrize("case", _load_cases(), ids=lambda c: c["claim_id"])
async def test_replay_eval_adversarial_integration(case: dict[str, Any]) -> None:
    """Track B: Recorded adjudication replay integration test (NOT live Gemini validation)."""
    urls = case.get("passage_urls") or [
        f"https://example.org/article/{i}" for i in range(1, len(case["evidence_passages"]) + 1)
    ]
    custom_urls_map = dict(zip(urls, case["evidence_passages"], strict=True))
    items = [
        SearchResultItem(
            url=url,
            title=f"Replay Source {idx}",
            snippet=passage[:240],
            provider_score=0.90,
            published_date="2024-06-01",
        )
        for idx, (url, passage) in enumerate(custom_urls_map.items(), start=1)
    ]
    replay_client = _RecordedReplayLLMClient(
        failure_mode=case["failure_mode"],
        passage_texts=list(case["evidence_passages"]),
    )
    engine = AdaptiveResearchEngine(
        search_provider=_ReplaySearchProvider(items),
        document_fetcher=MockDocumentFetcher(custom_content_by_url=custom_urls_map),
        evidence_engine=EvidenceAssessmentEngine(
            reranker=BGERerankerModel(),
            nli_model=DeBERTaNLIModel(),
            adjudicator=GeminiEvidenceAdjudicator(llm_client=replay_client),
        ),
    )
    decision, _ = await engine.verify(claim_text=case["raw_text"], depth=ResearchDepth.FAST)
    assert decision.verdict.value not in case["forbid_verdicts"], (
        f"Replay failed on {case['claim_id']}: {decision.verdict.value}"
    )
