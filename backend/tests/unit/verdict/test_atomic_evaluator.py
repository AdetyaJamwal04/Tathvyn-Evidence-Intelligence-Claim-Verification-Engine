"""Tests for Atomic Claim Verdict Evaluator."""

from uuid import uuid4

from tathvyn.common.enums import (
    AtomicClaimVerdict,
    EvidenceRelationship,
    PassageOrigin,
)
from tathvyn.common.models.evidence import Evidence, EvidenceState
from tathvyn.verdict.atomic_evaluator import AtomicClaimVerdictEvaluator


def test_atomic_evaluation_supported() -> None:
    """Verify strong supporting FULL_TEXT_EXTRACT evidence leads to SUPPORTED atomic verdict."""
    evaluator = AtomicClaimVerdictEvaluator()
    atomic_id = uuid4()

    ev = Evidence(
        atomic_claim_id=atomic_id,
        passage_id=uuid4(),
        passage_origin=PassageOrigin.FULL_TEXT_EXTRACT,
        relationship=EvidenceRelationship.SUPPORTS,
        entailment_score=0.92,
        relevance_score=0.95,
        independence_score=1.0,
    )

    state = EvidenceState(
        atomic_claim_id=atomic_id,
        supporting_evidence=[ev],
        contradicting_evidence=[],
        context_evidence=[],
    )

    result = evaluator.evaluate_atomic_claim(state)
    assert result.verdict == AtomicClaimVerdict.SUPPORTED
    assert result.confidence > 0.60


def test_atomic_evaluation_refuted() -> None:
    """Verify strong refuting FULL_TEXT_EXTRACT evidence leads to REFUTED atomic verdict."""
    evaluator = AtomicClaimVerdictEvaluator()
    atomic_id = uuid4()

    ev = Evidence(
        atomic_claim_id=atomic_id,
        passage_id=uuid4(),
        passage_origin=PassageOrigin.FULL_TEXT_EXTRACT,
        relationship=EvidenceRelationship.CONTRADICTS,
        contradiction_score=0.94,
        relevance_score=0.95,
        independence_score=1.0,
    )

    state = EvidenceState(
        atomic_claim_id=atomic_id,
        supporting_evidence=[],
        contradicting_evidence=[ev],
        context_evidence=[],
    )

    result = evaluator.evaluate_atomic_claim(state)
    assert result.verdict == AtomicClaimVerdict.REFUTED
    assert result.confidence > 0.60


def test_atomic_evaluation_conflicted() -> None:
    """Verify unresolved conflict leads to CONFLICTED atomic verdict."""
    evaluator = AtomicClaimVerdictEvaluator()
    atomic_id = uuid4()

    state = EvidenceState(
        atomic_claim_id=atomic_id,
        supporting_evidence=[],
        contradicting_evidence=[],
        unresolved_conflict=True,
    )

    result = evaluator.evaluate_atomic_claim(state)
    assert result.verdict == AtomicClaimVerdict.CONFLICTED


def test_atomic_evaluation_zero_support_without_contradiction_is_insufficient() -> None:
    """Verify neutral context passages without contradiction stay INSUFFICIENT, not REFUTED."""
    evaluator = AtomicClaimVerdictEvaluator()
    atomic_id = uuid4()
    neutral_items = [
        Evidence(
            atomic_claim_id=atomic_id,
            passage_id=uuid4(),
            relationship=EvidenceRelationship.NEUTRAL,
            relevance_score=0.70,
            independence_score=1.0,
        )
        for _ in range(3)
    ]

    state = EvidenceState(
        atomic_claim_id=atomic_id,
        supporting_evidence=[],
        contradicting_evidence=[],
        context_evidence=neutral_items,
        coverage_score=0.50,
    )

    result = evaluator.evaluate_atomic_claim(state)
    assert result.verdict == AtomicClaimVerdict.INSUFFICIENT


def test_symmetric_provenance_cluster_saturation_and_adjudication_gates() -> None:
    """Verify snippet-only/duplicate/unadjudicated inputs symmetrically fail closed to INSUFFICIENT."""
    evaluator = AtomicClaimVerdictEvaluator()
    atomic_id = uuid4()

    # 1. Snippet-only & UNKNOWN-origin cannot certify either SUPPORTED or REFUTED
    for rel in (EvidenceRelationship.SUPPORTS, EvidenceRelationship.CONTRADICTS):
        for origin in (PassageOrigin.SEARCH_SNIPPET, PassageOrigin.UNKNOWN):
            ev = Evidence(
                atomic_claim_id=atomic_id,
                passage_id=uuid4(),
                passage_origin=origin,
                relationship=rel,
                entailment_score=0.95 if rel == EvidenceRelationship.SUPPORTS else 0.0,
                contradiction_score=0.95 if rel == EvidenceRelationship.CONTRADICTS else 0.0,
                relevance_score=0.95,
                source_quality_score=0.85,
                independence_score=1.0,
            )
            st = EvidenceState(
                atomic_claim_id=atomic_id,
                supporting_evidence=[ev] if rel == EvidenceRelationship.SUPPORTS else [],
                contradicting_evidence=[ev] if rel == EvidenceRelationship.CONTRADICTS else [],
            )
            assert evaluator.evaluate_atomic_claim(st).verdict == AtomicClaimVerdict.INSUFFICIENT

    # 2. Cluster saturation: 10 syndicated duplicates equal weight of 1 copy (below 0.55 threshold)
    cluster_id = uuid4()
    weak_copies = [
        Evidence(
            atomic_claim_id=atomic_id,
            passage_id=uuid4(),
            passage_origin=PassageOrigin.FULL_TEXT_EXTRACT,
            provenance_group_id=cluster_id,
            relationship=EvidenceRelationship.CONTRADICTS,
            contradiction_score=0.60,
            relevance_score=0.65,
            source_quality_score=0.70,
            independence_score=1.0,
        )
        for _ in range(10)
    ]
    st_dup = EvidenceState(atomic_claim_id=atomic_id, contradicting_evidence=weak_copies)
    res_dup = evaluator.evaluate_atomic_claim(st_dup)
    assert res_dup.verdict == AtomicClaimVerdict.INSUFFICIENT
    assert res_dup.contradiction_weight < 0.55

    # 3. Unavailability of required Gemini adjudication blocks definitive verdicts
    strong_ev = Evidence(
        atomic_claim_id=atomic_id,
        passage_id=uuid4(),
        passage_origin=PassageOrigin.FULL_TEXT_EXTRACT,
        relationship=EvidenceRelationship.SUPPORTS,
        entailment_score=0.95,
        relevance_score=0.95,
        source_quality_score=0.85,
        independence_score=1.0,
    )
    st_unadj = EvidenceState(
        atomic_claim_id=atomic_id,
        supporting_evidence=[strong_ev],
        adjudication_required_but_unavailable=True,
    )
    assert evaluator.evaluate_atomic_claim(st_unadj).verdict == AtomicClaimVerdict.INSUFFICIENT


def test_partial_contradiction_requires_affirmative_support_for_partial_truth() -> None:
    """PARTIALLY_CONTRADICTS without affirmative support abstains (INSUFFICIENT); with support preserves CONFLICTED."""
    evaluator = AtomicClaimVerdictEvaluator()
    atomic_id = uuid4()

    partial_ev = Evidence(
        atomic_claim_id=atomic_id,
        passage_id=uuid4(),
        passage_origin=PassageOrigin.FULL_TEXT_EXTRACT,
        relationship=EvidenceRelationship.PARTIALLY_CONTRADICTS,
        contradiction_score=0.90,
        relevance_score=0.90,
        source_quality_score=0.95,
        independence_score=1.0,
    )
    # Without affirmative supporting evidence -> INSUFFICIENT (never CONFLICTED/PARTIALLY_SUPPORTED)
    st_no_sup = EvidenceState(atomic_claim_id=atomic_id, contradicting_evidence=[partial_ev])
    assert evaluator.evaluate_atomic_claim(st_no_sup).verdict == AtomicClaimVerdict.INSUFFICIENT

    # With qualified affirmative supporting evidence -> CONFLICTED (not full REFUTED)
    affirmative_ev = Evidence(
        atomic_claim_id=atomic_id,
        passage_id=uuid4(),
        passage_origin=PassageOrigin.FULL_TEXT_EXTRACT,
        relationship=EvidenceRelationship.PARTIALLY_SUPPORTS,
        entailment_score=0.45,
        relevance_score=0.55,
        source_quality_score=0.90,
        independence_score=1.0,
    )
    st_with_sup = EvidenceState(
        atomic_claim_id=atomic_id,
        supporting_evidence=[affirmative_ev],
        contradicting_evidence=[partial_ev],
    )
    assert evaluator.evaluate_atomic_claim(st_with_sup).verdict == AtomicClaimVerdict.CONFLICTED
