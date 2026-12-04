"""Tests for End-to-End EvidenceAssessmentEngine."""

from uuid import uuid4

import pytest

from tathvyn.common.enums import EvidenceRelationship
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.source import Document, Passage
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.models.interfaces import NLIModel, StanceScoreResult
from tathvyn.models.mock import MockNLIModel, MockRerankerModel


@pytest.mark.asyncio
async def test_evidence_engine_evaluation_flow() -> None:
    """Verify evidence engine reranks, evaluates stance, clusters, and returns EvidenceState."""
    reranker = MockRerankerModel()
    nli = MockNLIModel(default_relationship=EvidenceRelationship.SUPPORTS)
    engine = EvidenceAssessmentEngine(reranker=reranker, nli_model=nli)

    atomic = AtomicClaim(
        claim_id=uuid4(),
        text="Alexander Fleming discovered penicillin in 1928.",
    )

    doc = Document(
        source_id=uuid4(),
        url="https://example.org/fleming",
        canonical_url="https://example.org/fleming",
        content_hash="mock_hash",
    )

    passage = Passage(
        document_id=doc.document_id,
        sequence_order=0,
        text="Alexander Fleming discovered penicillin in 1928 at St. Mary's Hospital.",
        char_start=0,
        char_end=70,
        token_count=10,
        content_hash="phash",
    )

    docs_map = {doc.document_id: doc}

    state, clusters, conflicts = await engine.evaluate_atomic_claim_evidence(
        atomic_claim=atomic,
        passages=[passage],
        documents_by_id=docs_map,
        top_k=3,
    )

    assert state.atomic_claim_id == atomic.atomic_claim_id
    assert len(state.supporting_evidence) == 1
    assert len(state.contradicting_evidence) == 0
    assert state.coverage_score > 0.0
    assert len(clusters) == 1
    assert len(conflicts) == 0


@pytest.mark.asyncio
async def test_www_domain_authority_and_high_entailment_preserved() -> None:
    """Verify www. domains match _DOMAIN_QUALITY_MAP and strong entailment is not flipped by 'myth' text."""

    class HighEntailmentNLI(NLIModel):
        async def predict_stance(self, premise: str, hypothesis: str) -> StanceScoreResult:
            return StanceScoreResult(
                relationship=EvidenceRelationship.SUPPORTS,
                entailment_prob=0.92,
                contradiction_prob=0.03,
                neutral_prob=0.05,
            )

    engine = EvidenceAssessmentEngine(reranker=MockRerankerModel(), nli_model=HighEntailmentNLI())
    atomic = AtomicClaim(claim_id=uuid4(), text="Vaccines are safe and effective.")
    doc = Document(
        source_id=uuid4(),
        url="https://www.reuters.com/health/vaccines",
        canonical_url="https://www.reuters.com/health/vaccines",
        content_hash="h1",
    )
    passage = Passage(
        document_id=doc.document_id,
        sequence_order=0,
        text="Contrary to the myth that vaccines are unsafe, clinical studies prove vaccines are safe.",
        char_start=0,
        char_end=88,
        token_count=14,
        content_hash="p1",
    )

    state, _, _ = await engine.evaluate_atomic_claim_evidence(
        atomic_claim=atomic,
        passages=[passage],
        documents_by_id={doc.document_id: doc},
        top_k=1,
    )

    assert len(state.supporting_evidence) == 1
    assert state.supporting_evidence[0].source_quality_score == 0.88


@pytest.mark.asyncio
async def test_timeless_claim_has_true_temporal_validity() -> None:
    """Verify timeless claims / undated evidence do not trigger false temporal discrepancy penalties."""
    from uuid import uuid4

    from tathvyn.common.models.claim import AtomicClaim
    from tathvyn.common.models.source import Document, Passage

    reranker = MockRerankerModel()
    nli = MockNLIModel()
    engine = EvidenceAssessmentEngine(reranker=reranker, nli_model=nli)

    atomic = AtomicClaim(
        claim_id=uuid4(),
        text="The speed of light in vacuum is exactly 299,792,458 meters per second.",
    )
    doc = Document(
        source_id=uuid4(),
        url="https://physics.example.org/speed-of-light",
        canonical_url="https://physics.example.org/speed-of-light",
        content_hash="h_sol",
    )
    passage = Passage(
        document_id=doc.document_id,
        sequence_order=0,
        text="By definition the speed of light in vacuum is 299,792,458 meters per second.",
        char_start=0,
        char_end=75,
        token_count=13,
        content_hash="p_sol",
    )

    state, _, _ = await engine.evaluate_atomic_claim_evidence(
        atomic_claim=atomic,
        passages=[passage],
        documents_by_id={doc.document_id: doc},
        top_k=1,
    )
    assert state.temporal_validity is True
