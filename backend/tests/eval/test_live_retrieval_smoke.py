"""Track E — Opt-In Capped Live End-to-End Retrieval Smoke (@pytest.mark.live_eval).

Exercises live Tavily search + HTTP fetching + real GeminiEvidenceAdjudicator on
canonical canary claims with strict cost ceiling (<= $0.03 USD).
"""

from __future__ import annotations

import pytest

from tathvyn.common.config import get_settings
from tathvyn.common.enums import InternalVerdict, ResearchDepth
from tathvyn.orchestration.engine import AdaptiveResearchEngine


@pytest.mark.live_eval
@pytest.mark.asyncio
async def test_live_canary_svo_falsehood_never_supported() -> None:
    """Verify live retrieval never returns SUPPORTED on the canonical SVO political falsehood."""
    settings = get_settings()
    if not settings.tavily_api_key.get_secret_value().strip():
        pytest.skip("BLOCKED: TAVILY_API_KEY not configured for live retrieval smoke.")

    engine = AdaptiveResearchEngine()
    decision, state = await engine.verify(
        claim_text="rahul gandhi killed narendra modi",
        depth=ResearchDepth.FAST,
    )
    assert decision.verdict != InternalVerdict.SUPPORTED
    assert float(state.budget_consumed.estimated_cost_usd) <= 0.03


@pytest.mark.live_eval
@pytest.mark.asyncio
async def test_live_canary_opinion_unverifiable() -> None:
    """Verify subjective claim skips external network spend cleanly and returns UNVERIFIABLE."""
    engine = AdaptiveResearchEngine()
    decision, state = await engine.verify(
        claim_text="Chocolate ice cream is better than vanilla ice cream.",
        depth=ResearchDepth.FAST,
    )
    assert decision.verdict == InternalVerdict.UNVERIFIABLE
    assert decision.evidence_sufficiency == 0.0
    assert decision.sufficiency_applicable is False
    assert float(state.budget_consumed.estimated_cost_usd) == 0.0
