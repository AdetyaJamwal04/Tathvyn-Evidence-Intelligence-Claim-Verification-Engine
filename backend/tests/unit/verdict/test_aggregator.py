"""Tests for Materiality-Weighted Parent Verdict Aggregator."""

from uuid import uuid4

from tathvyn.common.enums import (
    AtomicClaimVerdict,
    ClaimVerifiability,
    InternalVerdict,
    LogicalOperator,
    Materiality,
    PublicVerdict,
)
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.verdict.aggregator import ParentVerdictAggregator


def test_unverifiable_claim_aggregation() -> None:
    """Verify subjective opinion aggregates to UNVERIFIABLE."""
    aggregator = ParentVerdictAggregator()
    res = aggregator.aggregate_verdicts([], claim_verifiability=ClaimVerifiability.UNVERIFIABLE)
    assert res.internal_verdict == InternalVerdict.UNVERIFIABLE
    assert res.public_label == PublicVerdict.UNVERIFIABLE


def test_unanimous_supported_compound_claim() -> None:
    """Verify all atomic propositions supported aggregates to SUPPORTED."""
    aggregator = ParentVerdictAggregator()
    ac1 = AtomicClaim(claim_id=uuid4(), text="Claim part 1", materiality=Materiality.CRITICAL)
    ac2 = AtomicClaim(claim_id=uuid4(), text="Claim part 2", materiality=Materiality.MATERIAL)

    evals = [(ac1, AtomicClaimVerdict.SUPPORTED), (ac2, AtomicClaimVerdict.SUPPORTED)]
    res = aggregator.aggregate_verdicts(evals)

    assert res.internal_verdict == InternalVerdict.SUPPORTED
    assert res.public_label == PublicVerdict.LIKELY_TRUE


def test_mixed_compound_claim_partially_supported() -> None:
    """Verify supported + refuted parts aggregate to PARTIALLY_SUPPORTED."""
    aggregator = ParentVerdictAggregator()
    ac1 = AtomicClaim(claim_id=uuid4(), text="Claim part 1", materiality=Materiality.CRITICAL)
    ac2 = AtomicClaim(claim_id=uuid4(), text="Claim part 2", materiality=Materiality.MATERIAL)

    evals = [(ac1, AtomicClaimVerdict.SUPPORTED), (ac2, AtomicClaimVerdict.REFUTED)]
    res = aggregator.aggregate_verdicts(evals)

    assert res.internal_verdict == InternalVerdict.PARTIALLY_SUPPORTED
    assert res.public_label == PublicVerdict.PARTIALLY_TRUE
    assert res.framing_concerns is True


def test_all_insufficient_with_docs_retrieved_remains_insufficient_evidence() -> None:
    """Verify INSUFFICIENT atomic verdicts stay INSUFFICIENT_EVIDENCE even when docs were fetched."""
    aggregator = ParentVerdictAggregator()
    ac1 = AtomicClaim(claim_id=uuid4(), text="Private meeting 1", materiality=Materiality.CRITICAL)
    ac2 = AtomicClaim(claim_id=uuid4(), text="Private meeting 2", materiality=Materiality.MATERIAL)

    single_res = aggregator.aggregate_verdicts([(ac1, AtomicClaimVerdict.INSUFFICIENT)], docs_retrieved=5)
    assert single_res.internal_verdict == InternalVerdict.INSUFFICIENT_EVIDENCE
    assert single_res.public_label == PublicVerdict.UNVERIFIED

    multi_res = aggregator.aggregate_verdicts(
        [(ac1, AtomicClaimVerdict.INSUFFICIENT), (ac2, AtomicClaimVerdict.INSUFFICIENT)],
        docs_retrieved=5,
    )
    assert multi_res.internal_verdict == InternalVerdict.INSUFFICIENT_EVIDENCE
    assert multi_res.public_label == PublicVerdict.UNVERIFIED


def test_disjunction_truncation_and_operational_abstention_semantics() -> None:
    """Verify AST DISJUNCTION, decomposition truncation guard, and operational failure abstention."""
    aggregator = ParentVerdictAggregator()
    ac1 = AtomicClaim(claim_id=uuid4(), text="Option A happened", materiality=Materiality.CRITICAL)
    ac2 = AtomicClaim(claim_id=uuid4(), text="Option B happened", materiality=Materiality.MATERIAL)

    disj_res = aggregator.aggregate_verdicts(
        [(ac1, AtomicClaimVerdict.SUPPORTED), (ac2, AtomicClaimVerdict.REFUTED)],
        logical_operator=LogicalOperator.DISJUNCTION,
    )
    assert disj_res.internal_verdict == InternalVerdict.SUPPORTED
    assert disj_res.framing_concerns is True

    trunc_res = aggregator.aggregate_verdicts(
        [(ac1, AtomicClaimVerdict.SUPPORTED), (ac2, AtomicClaimVerdict.SUPPORTED)],
        logical_operator=LogicalOperator.CONJUNCTION,
        decomposition_truncated=True,
    )
    assert trunc_res.internal_verdict == InternalVerdict.PARTIALLY_SUPPORTED
    assert trunc_res.framing_concerns is True

    adj_unavail_res = aggregator.aggregate_verdicts(
        [(ac1, AtomicClaimVerdict.SUPPORTED), (ac2, AtomicClaimVerdict.INSUFFICIENT)],
        stop_reason_override="ADJUDICATION_UNAVAILABLE",
    )
    assert adj_unavail_res.internal_verdict == InternalVerdict.INSUFFICIENT_EVIDENCE


def test_conflicted_without_affirmative_support_never_emits_partially_supported() -> None:
    """Single-atom CONFLICTED without affirmative support or multi-atom CONFLICTED-only must abstain."""
    aggregator = ParentVerdictAggregator()
    ac1 = AtomicClaim(claim_id=uuid4(), text="Compound proposition part A.", materiality=Materiality.CRITICAL)
    ac2 = AtomicClaim(claim_id=uuid4(), text="Compound proposition part B.", materiality=Materiality.MATERIAL)

    single_no_sup = aggregator.aggregate_verdicts(
        [(ac1, AtomicClaimVerdict.CONFLICTED)],
        has_affirmative_support=False,
    )
    assert single_no_sup.internal_verdict == InternalVerdict.INSUFFICIENT_EVIDENCE
    assert single_no_sup.framing_concerns is True

    single_with_sup = aggregator.aggregate_verdicts(
        [(ac1, AtomicClaimVerdict.CONFLICTED)],
        has_affirmative_support=True,
    )
    assert single_with_sup.internal_verdict == InternalVerdict.PARTIALLY_SUPPORTED

    multi_conflicted_only = aggregator.aggregate_verdicts(
        [(ac1, AtomicClaimVerdict.CONFLICTED), (ac2, AtomicClaimVerdict.INSUFFICIENT)],
        has_affirmative_support=False,
    )
    assert multi_conflicted_only.internal_verdict == InternalVerdict.INSUFFICIENT_EVIDENCE
