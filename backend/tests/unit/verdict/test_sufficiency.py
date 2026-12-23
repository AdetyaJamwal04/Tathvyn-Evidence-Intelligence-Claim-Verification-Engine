"""Tests for Evidence Sufficiency Gate."""

from uuid import uuid4

from tathvyn.common.enums import AuthorityClass, EvidenceRelationship, PassageOrigin
from tathvyn.common.models.evidence import Evidence
from tathvyn.verdict.sufficiency import calculate_evidence_sufficiency


def test_empty_evidence_insufficient() -> None:
    """Verify empty evidence returns Q_suff = 0.0."""
    result = calculate_evidence_sufficiency([])
    assert result.is_sufficient is False
    assert result.sufficiency_score == 0.0


def test_sufficient_evidence_calculation() -> None:
    """Verify corroborating FULL_TEXT_EXTRACT evidence exceeds sufficiency threshold."""
    ev1 = Evidence(
        atomic_claim_id=uuid4(),
        passage_id=uuid4(),
        passage_origin=PassageOrigin.FULL_TEXT_EXTRACT,
        relationship=EvidenceRelationship.SUPPORTS,
        relevance_score=0.95,
        source_quality_score=0.90,
        independence_score=1.0,
    )
    ev2 = Evidence(
        atomic_claim_id=uuid4(),
        passage_id=uuid4(),
        passage_origin=PassageOrigin.FULL_TEXT_EXTRACT,
        relationship=EvidenceRelationship.SUPPORTS,
        relevance_score=0.90,
        source_quality_score=0.85,
        independence_score=1.0,
    )

    result = calculate_evidence_sufficiency([ev1, ev2])
    assert result.is_sufficient is True
    assert result.sufficiency_score >= 0.60


def test_primary_source_no_unconditional_floor_and_ignores_neutral() -> None:
    """Verify off-topic neutral or low-relevance primary sources never trigger a 0.85 floor."""
    neutral_primary = Evidence(
        atomic_claim_id=uuid4(),
        passage_id=uuid4(),
        passage_origin=PassageOrigin.FULL_TEXT_EXTRACT,
        relationship=EvidenceRelationship.NEUTRAL,
        relevance_score=0.95,
        source_quality_score=0.98,
        independence_score=1.0,
    )
    res_neutral = calculate_evidence_sufficiency([neutral_primary])
    assert res_neutral.is_sufficient is False
    assert res_neutral.sufficiency_score == 0.0

    weak_primary = Evidence(
        atomic_claim_id=uuid4(),
        passage_id=uuid4(),
        passage_origin=PassageOrigin.FULL_TEXT_EXTRACT,
        relationship=EvidenceRelationship.SUPPORTS,
        relevance_score=0.25,
        source_quality_score=0.98,
        independence_score=1.0,
    )
    res_weak = calculate_evidence_sufficiency([weak_primary])
    assert res_weak.is_sufficient is False
    assert res_weak.sufficiency_score < 0.60


def test_snippet_and_duplicate_cluster_cannot_pass_sufficiency() -> None:
    """Verify snippet-only items fail provenance gate and duplicate clusters saturate at single-origin weight."""
    snippet_items = [
        Evidence(
            atomic_claim_id=uuid4(),
            passage_id=uuid4(),
            passage_origin=PassageOrigin.SEARCH_SNIPPET,
            relationship=EvidenceRelationship.SUPPORTS,
            relevance_score=0.95,
            source_quality_score=0.90,
            independence_score=1.0,
        )
        for _ in range(4)
    ]
    res_snip = calculate_evidence_sufficiency(snippet_items)
    assert res_snip.is_sufficient is False

    cluster_id = uuid4()
    single = Evidence(
        atomic_claim_id=uuid4(),
        passage_id=uuid4(),
        passage_origin=PassageOrigin.FULL_TEXT_EXTRACT,
        provenance_group_id=cluster_id,
        relationship=EvidenceRelationship.SUPPORTS,
        relevance_score=0.50,
        source_quality_score=0.70,
        independence_score=1.0,
    )
    duplicates = [single.model_copy(update={"evidence_id": uuid4()}) for _ in range(10)]
    res_single = calculate_evidence_sufficiency([single])
    res_dup = calculate_evidence_sufficiency(duplicates)
    assert res_dup.total_evidence_weight == res_single.total_evidence_weight
    assert AuthorityClass.PRIMARY is not None


def test_claim_relative_sufficiency_primary_vs_high_stakes_and_rejection_reasons() -> None:
    """Routine factual accepts single authenticated primary source; contested/high-stakes requires stronger backing."""
    from tathvyn.common.enums import ClaimType

    primary_ev = Evidence(
        atomic_claim_id=uuid4(),
        passage_id=uuid4(),
        passage_origin=PassageOrigin.FULL_TEXT_EXTRACT,
        relationship=EvidenceRelationship.SUPPORTS,
        relevance_score=0.55,
        source_quality_score=0.97,
        independence_score=1.0,
    )

    routine = calculate_evidence_sufficiency([primary_ev], claim_types={ClaimType.FACTUAL})
    assert routine.is_sufficient is True
    assert routine.rejection_reasons == ()

    contested = calculate_evidence_sufficiency([primary_ev], claim_types={ClaimType.POLITICAL}, has_conflict=True)
    assert contested.is_sufficient is False
    assert "CONTESTED_REQUIRES_MULTI_SOURCE" in contested.rejection_reasons

    unrecognized = Evidence(
        atomic_claim_id=uuid4(),
        passage_id=uuid4(),
        passage_origin=PassageOrigin.FULL_TEXT_EXTRACT,
        relationship=EvidenceRelationship.SUPPORTS,
        relevance_score=0.95,
        source_quality_score=0.50,
        independence_score=1.0,
    )
    res_unk = calculate_evidence_sufficiency([unrecognized], claim_types={ClaimType.FACTUAL})
    assert res_unk.is_sufficient is False
    assert "BELOW_SUFFICIENCY_MASS_THRESHOLD" in res_unk.rejection_reasons
