"""Shared unit-test fixtures for offline contract verification (never autouse)."""

from __future__ import annotations

from uuid import UUID

import pytest

from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.source import Document, Passage
from tathvyn.evidence.adjudicator import (
    AdjudicationBatchResult,
    AdjudicationStatus,
    AlignmentState,
    GeminiEvidenceAdjudicator,
    PassageAdjudication,
)
from tathvyn.models.interfaces import StanceScoreResult
from tathvyn.orchestration.budget import BudgetTracker


class _UnitPassthroughAdjudicator(GeminiEvidenceAdjudicator):
    """Test-only adjudicator preserving injected MockNLI stances for offline plumbing tests."""

    async def adjudicate_batch(
        self,
        atomic_claim: AtomicClaim,
        candidates: list[tuple[Passage, Document | None, StanceScoreResult, str]],
        budget: BudgetTracker | None = None,
    ) -> AdjudicationBatchResult:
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
                rationale="Unit passthrough fixture.",
            )
        return AdjudicationBatchResult(
            status=AdjudicationStatus.ADJUDICATED,
            judgments_by_passage_id=judgments,
        )


@pytest.fixture
def unit_adjudicator() -> GeminiEvidenceAdjudicator:
    """Explicit unit-test adjudicator fixture for offline mocked NLI contract tests."""
    return _UnitPassthroughAdjudicator()
