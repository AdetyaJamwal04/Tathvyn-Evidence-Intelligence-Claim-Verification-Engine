"""End-to-End Tests for Tathvyn Adaptive Verification Engine."""

import pytest

from tathvyn.common.enums import InternalVerdict, PublicVerdict, ResearchDepth
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.models.mock import MockNLIModel, MockRerankerModel
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.retrieval.providers.mock import MockDocumentFetcher, MockSearchProvider


@pytest.mark.asyncio
async def test_pipeline_e2e_supported_claim(unit_adjudicator: object) -> None:
    """Verify end-to-end flow from raw claim to SUPPORTED VerdictDecision."""
    search_mock = MockSearchProvider()
    fetch_mock = MockDocumentFetcher()
    reranker_mock = MockRerankerModel()
    nli_mock = MockNLIModel()
    ev_engine = EvidenceAssessmentEngine(
        reranker=reranker_mock,
        nli_model=nli_mock,
        adjudicator=unit_adjudicator,  # type: ignore[arg-type]
    )

    engine = AdaptiveResearchEngine(
        search_provider=search_mock,
        document_fetcher=fetch_mock,
        evidence_engine=ev_engine,
    )

    decision, _ = await engine.verify(
        "Is it true that the James Webb Space Telescope operates at Sun-Earth L2?",
        depth=ResearchDepth.FAST,
    )

    assert decision.verdict == InternalVerdict.SUPPORTED
    assert decision.public_label == PublicVerdict.LIKELY_TRUE
    assert decision.confidence > 0.60
    assert len(decision.citations) >= 1
    assert "James Webb" in decision.summary_text


@pytest.mark.asyncio
async def test_pipeline_e2e_unverifiable_opinion() -> None:
    """Verify opinion fast-path produces UNVERIFIABLE without network calls."""
    engine = AdaptiveResearchEngine()
    decision, _ = await engine.verify(
        "Vanilla ice cream tastes significantly better than chocolate ice cream.",
        depth=ResearchDepth.FAST,
    )

    assert decision.verdict == InternalVerdict.UNVERIFIABLE
    assert decision.public_label == PublicVerdict.UNVERIFIABLE
    assert decision.evidence_sufficiency == 0.0
    assert decision.sufficiency_applicable is False
    assert decision.abstention_confidence is not None
    assert 0.50 <= decision.confidence <= 0.92
    assert decision.stop_reason == "UNVERIFIABLE"
