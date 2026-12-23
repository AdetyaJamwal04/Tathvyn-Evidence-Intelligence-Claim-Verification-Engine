"""Tests for End-to-End EvidenceAssessmentEngine."""

from uuid import uuid4

import pytest

from tathvyn.common.enums import EvidenceRelationship
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.source import Document, Passage
from tathvyn.evidence.adjudicator import AdjudicationStatus
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.models.interfaces import NLIModel, StanceScoreResult
from tathvyn.models.mock import MockNLIModel, MockRerankerModel


@pytest.mark.asyncio
async def test_evidence_engine_evaluation_flow(unit_adjudicator: object) -> None:
    """Verify evidence engine reranks, evaluates stance, clusters, and returns EvidenceState."""
    reranker = MockRerankerModel()
    nli = MockNLIModel(default_relationship=EvidenceRelationship.SUPPORTS)
    engine = EvidenceAssessmentEngine(
        reranker=reranker,
        nli_model=nli,
        adjudicator=unit_adjudicator,  # type: ignore[arg-type]
    )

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
async def test_www_domain_authority_and_high_entailment_preserved(
    unit_adjudicator: object,
) -> None:
    """Verify www. domains match _DOMAIN_QUALITY_MAP and strong entailment is not flipped by 'myth' text."""

    class HighEntailmentNLI(NLIModel):
        async def predict_stance(self, premise: str, hypothesis: str) -> StanceScoreResult:
            return StanceScoreResult(
                relationship=EvidenceRelationship.SUPPORTS,
                entailment_prob=0.92,
                contradiction_prob=0.03,
                neutral_prob=0.05,
            )

    engine = EvidenceAssessmentEngine(
        reranker=MockRerankerModel(),
        nli_model=HighEntailmentNLI(),
        adjudicator=unit_adjudicator,  # type: ignore[arg-type]
    )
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
async def test_timeless_claim_has_true_temporal_validity(unit_adjudicator: object) -> None:
    """Verify timeless claims / undated evidence do not trigger false temporal discrepancy penalties."""
    from uuid import uuid4

    from tathvyn.common.models.claim import AtomicClaim
    from tathvyn.common.models.source import Document, Passage

    reranker = MockRerankerModel()
    nli = MockNLIModel()
    engine = EvidenceAssessmentEngine(
        reranker=reranker,
        nli_model=nli,
        adjudicator=unit_adjudicator,  # type: ignore[arg-type]
    )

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


@pytest.mark.asyncio
async def test_location_mismatch_and_mcq_distractor_do_not_support(
    unit_adjudicator: object,
) -> None:
    """Verify location-copula contradiction and MCQ option snippets cannot falsely support claims."""

    class FalseSupportNLI(NLIModel):
        async def predict_stance(self, premise: str, hypothesis: str) -> StanceScoreResult:
            return StanceScoreResult(
                relationship=EvidenceRelationship.SUPPORTS,
                entailment_prob=0.78,
                contradiction_prob=0.08,
                neutral_prob=0.14,
            )

    engine = EvidenceAssessmentEngine(
        reranker=MockRerankerModel(),
        nli_model=FalseSupportNLI(),
        adjudicator=unit_adjudicator,  # type: ignore[arg-type]
    )
    atomic = AtomicClaim(
        claim_id=uuid4(),
        text="The Eiffel Tower is located in Rome, Italy.",
        entities=["Eiffel Tower", "Rome", "Italy"],
    )
    doc_loc = Document(
        source_id=uuid4(),
        url="https://edu.example.edu/landmarks",
        canonical_url="https://edu.example.edu/landmarks",
        content_hash="h_loc",
    )
    p_loc = Passage(
        document_id=doc_loc.document_id,
        sequence_order=0,
        text="The Eiffel Tower which is located in France, and the Leaning Tower of Pisa is in Italy.",
        char_start=0,
        char_end=88,
        token_count=16,
        content_hash="p_loc",
    )
    doc_mcq = Document(
        source_id=uuid4(),
        url="https://www.instagram.com/reel/trivia123",
        canonical_url="https://www.instagram.com/reel/trivia123",
        content_hash="h_mcq",
    )
    p_mcq = Passage(
        document_id=doc_mcq.document_id,
        sequence_order=0,
        text="Where is the Eiffel Tower located? A) Rome, Italy B) Paris, France C) Berlin D) Madrid",
        char_start=0,
        char_end=86,
        token_count=16,
        content_hash="p_mcq",
    )
    doc_tbl = Document(
        source_id=uuid4(),
        url="https://tech.example.org/benchmark-table",
        canonical_url="https://tech.example.org/benchmark-table",
        content_hash="h_tbl",
    )
    p_tbl = Passage(
        document_id=doc_tbl.document_id,
        sequence_order=0,
        text="| Prompt | Correct | Distractor | Note |\n| Eiffel Tower is in | Paris, France | Rome, Italy | QA |",
        char_start=0,
        char_end=96,
        token_count=20,
        content_hash="p_tbl",
    )

    state, _, _ = await engine.evaluate_atomic_claim_evidence(
        atomic_claim=atomic,
        passages=[p_loc, p_mcq, p_tbl],
        documents_by_id={
            doc_loc.document_id: doc_loc,
            doc_mcq.document_id: doc_mcq,
            doc_tbl.document_id: doc_tbl,
        },
        top_k=5,
    )
    assert len(state.supporting_evidence) == 0
    assert len(state.contradicting_evidence) == 1
    assert any(ev.source_quality_score <= 0.35 for ev in state.context_evidence)


@pytest.mark.asyncio
async def test_neutral_nli_with_numerical_scale_mismatch_contradicts(
    unit_adjudicator: object,
) -> None:
    """Verify severe numerical scale mismatches promote NEUTRAL NLI results to CONTRADICTS."""

    class NeutralNLI(NLIModel):
        async def predict_stance(self, premise: str, hypothesis: str) -> StanceScoreResult:
            return StanceScoreResult(
                relationship=EvidenceRelationship.NEUTRAL,
                entailment_prob=0.10,
                contradiction_prob=0.15,
                neutral_prob=0.75,
            )

    engine = EvidenceAssessmentEngine(
        reranker=MockRerankerModel(),
        nli_model=NeutralNLI(),
        adjudicator=unit_adjudicator,  # type: ignore[arg-type]
    )
    atomic = AtomicClaim(
        claim_id=uuid4(),
        text="Apple reached a market capitalization of 3 million dollars.",
        entities=["Apple"],
    )
    doc = Document(
        source_id=uuid4(),
        url="https://www.reuters.com/tech/apple-cap",
        canonical_url="https://www.reuters.com/tech/apple-cap",
        content_hash="h_num",
    )
    passage = Passage(
        document_id=doc.document_id,
        sequence_order=0,
        text="Apple became the first company to reach a market capitalization of $3 trillion in 2022.",
        char_start=0,
        char_end=87,
        token_count=15,
        content_hash="p_num",
    )

    state, _, _ = await engine.evaluate_atomic_claim_evidence(
        atomic_claim=atomic,
        passages=[passage],
        documents_by_id={doc.document_id: doc},
        top_k=1,
    )
    assert len(state.contradicting_evidence) == 1
    assert len(state.supporting_evidence) == 0


@pytest.mark.asyncio
async def test_inline_event_year_mismatch_downgrades_support(
    unit_adjudicator: object,
) -> None:
    """Verify explicit conflicting event years in evidence text downgrade SUPPORTS to CONTRADICTS."""

    class WeakSupportNLI(NLIModel):
        async def predict_stance(self, premise: str, hypothesis: str) -> StanceScoreResult:
            return StanceScoreResult(
                relationship=EvidenceRelationship.SUPPORTS,
                entailment_prob=0.72,
                contradiction_prob=0.10,
                neutral_prob=0.18,
            )

    engine = EvidenceAssessmentEngine(
        reranker=MockRerankerModel(),
        nli_model=WeakSupportNLI(),
        adjudicator=unit_adjudicator,  # type: ignore[arg-type]
    )
    atomic = AtomicClaim(
        claim_id=uuid4(),
        text="Chandrayaan-3 landed on the Moon in 2019.",
        entities=["Chandrayaan-3", "Moon"],
    )
    doc = Document(
        source_id=uuid4(),
        url="https://www.isro.gov.in/chandrayaan3",
        canonical_url="https://www.isro.gov.in/chandrayaan3",
        content_hash="h_yr",
    )
    passage = Passage(
        document_id=doc.document_id,
        sequence_order=0,
        text="ISRO confirmed Chandrayaan-3 successfully landed on the Moon in August 2023.",
        char_start=0,
        char_end=76,
        token_count=12,
        content_hash="p_yr",
    )

    state, _, _ = await engine.evaluate_atomic_claim_evidence(
        atomic_claim=atomic,
        passages=[passage],
        documents_by_id={doc.document_id: doc},
        top_k=1,
    )
    assert len(state.supporting_evidence) == 0
    assert len(state.contradicting_evidence) == 1


@pytest.mark.asyncio
async def test_missing_gemini_key_fails_closed_excluding_unadjudicated_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify high-risk evidence without Gemini credentials stays unadjudicated and never promotes to SUPPORTED/CONTRADICTS."""
    from pydantic import SecretStr

    from tathvyn.common.config import Settings

    no_key_settings = Settings(GEMINI_API_KEY=SecretStr(""), enable_gemini_adjudication=True)
    monkeypatch.setattr("tathvyn.evidence.adjudicator.get_settings", lambda: no_key_settings)

    class WeakSupportNLI(NLIModel):
        async def predict_stance(self, premise: str, hypothesis: str) -> StanceScoreResult:
            return StanceScoreResult(
                relationship=EvidenceRelationship.SUPPORTS,
                entailment_prob=0.72,
                contradiction_prob=0.10,
                neutral_prob=0.18,
            )

    engine = EvidenceAssessmentEngine(reranker=MockRerankerModel(), nli_model=WeakSupportNLI())
    atomic = AtomicClaim(
        claim_id=uuid4(),
        text="Chandrayaan-3 landed on the Moon in August 2023.",
        entities=["Chandrayaan-3", "Moon"],
    )
    doc = Document(
        source_id=uuid4(),
        url="https://www.isro.gov.in/chandrayaan3",
        canonical_url="https://www.isro.gov.in/chandrayaan3",
        content_hash="h_fail_closed",
    )
    passage = Passage(
        document_id=doc.document_id,
        sequence_order=0,
        text="ISRO confirmed Chandrayaan-3 successfully landed on the Moon in August 2023.",
        char_start=0,
        char_end=76,
        token_count=12,
        content_hash="p_fail_closed",
    )

    state, _, _ = await engine.evaluate_atomic_claim_evidence(
        atomic_claim=atomic,
        passages=[passage],
        documents_by_id={doc.document_id: doc},
        top_k=1,
    )
    assert state.adjudication_required_but_unavailable is True
    assert state.adjudication_status == AdjudicationStatus.UNAVAILABLE_NO_KEY.value
    assert len(state.supporting_evidence) == 0
    assert len(state.contradicting_evidence) == 0
