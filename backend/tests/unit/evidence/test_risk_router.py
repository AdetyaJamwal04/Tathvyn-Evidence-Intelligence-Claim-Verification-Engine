"""Unit tests for deterministic local RiskRouter (zero-LLM routing policy)."""

from __future__ import annotations

from uuid import uuid4

from tathvyn.common.enums import (
    ClaimComplexity,
    ClaimType,
    EvidenceRelationship,
    PassageOrigin,
)
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.source import Passage
from tathvyn.evidence.risk_router import CandidateForRouting, RiskRouter, RoutingMode
from tathvyn.models.interfaces import StanceScoreResult


def _make_passage(text: str, origin: PassageOrigin = PassageOrigin.FULL_TEXT_EXTRACT) -> Passage:
    return Passage(
        document_id=uuid4(),
        sequence_order=0,
        text=text,
        char_start=0,
        char_end=len(text),
        token_count=len(text.split()),
        content_hash="h_p",
        origin=origin,
    )


def test_low_risk_irrelevant_neutral_skips_adjudication() -> None:
    """Low-relevance all-neutral candidates without risk signals skip Gemini (0 LLM calls)."""
    router = RiskRouter()
    atom = AtomicClaim(claim_id=uuid4(), text="Water boils at 100 degrees Celsius.")
    p = _make_passage("Gardening tips for spring tomatoes and soil care.")
    stance = StanceScoreResult(
        relationship=EvidenceRelationship.NEUTRAL,
        entailment_prob=0.05,
        contradiction_prob=0.05,
        neutral_prob=0.90,
    )
    decision = router.assess(
        atomic_claim=atom,
        candidates=[CandidateForRouting(passage=p, stance=stance, relevance_score=0.12)],
        claim_complexity=ClaimComplexity.SIMPLE,
        claim_types={ClaimType.FACTUAL},
    )
    assert decision.needs_adjudication is False


def test_general_relevance_rescue_routes_high_relevance_neutral_to_adjudicator() -> None:
    """Strongly relevant neutral NLI prediction is rescued for contextual Gemini adjudication."""
    router = RiskRouter()
    atom = AtomicClaim(claim_id=uuid4(), text="Company Alpha reported $10B in 2024.")
    p = _make_passage("In Q1 Company Alpha projected $10B, but ultimately reported $8B in 2024.")
    stance = StanceScoreResult(
        relationship=EvidenceRelationship.NEUTRAL,
        entailment_prob=0.25,
        contradiction_prob=0.20,
        neutral_prob=0.55,
    )
    decision = router.assess(
        atomic_claim=atom,
        candidates=[CandidateForRouting(passage=p, stance=stance, relevance_score=0.72)],
        claim_complexity=ClaimComplexity.SIMPLE,
        claim_types={ClaimType.FACTUAL},
    )
    assert decision.needs_adjudication is True
    assert "high_relevance_neutral_rescue" in decision.reasons


def test_symmetric_support_and_contradiction_trigger_adjudication() -> None:
    """Both candidate SUPPORTS and candidate CONTRADICTS require symmetric contextual verification."""
    router = RiskRouter()
    atom = AtomicClaim(claim_id=uuid4(), text="Entity A signed Treaty X.")
    p = _make_passage("Entity A signed Treaty X in Geneva.")

    sup_stance = StanceScoreResult(
        relationship=EvidenceRelationship.SUPPORTS,
        entailment_prob=0.82,
        contradiction_prob=0.04,
        neutral_prob=0.14,
    )
    con_stance = StanceScoreResult(
        relationship=EvidenceRelationship.CONTRADICTS,
        entailment_prob=0.04,
        contradiction_prob=0.82,
        neutral_prob=0.14,
    )

    assert router.assess(atom, [CandidateForRouting(passage=p, stance=sup_stance, relevance_score=0.80)]).needs_adjudication is True
    assert router.assess(atom, [CandidateForRouting(passage=p, stance=con_stance, relevance_score=0.80)]).needs_adjudication is True


def test_ablation_routing_modes_behave_deterministically() -> None:
    """Controlled ablation configs behave orthogonally without altering STRICT_HYBRID defaults."""
    atom = AtomicClaim(claim_id=uuid4(), text="Entity A opened Plant B in 2024.")
    p_full = _make_passage("Entity A opened Plant B in 2024.", origin=PassageOrigin.FULL_TEXT_EXTRACT)
    high_sup = StanceScoreResult(
        relationship=EvidenceRelationship.SUPPORTS,
        entailment_prob=0.96,
        contradiction_prob=0.01,
        neutral_prob=0.03,
    )
    low_neut = StanceScoreResult(
        relationship=EvidenceRelationship.NEUTRAL,
        entailment_prob=0.05,
        contradiction_prob=0.05,
        neutral_prob=0.90,
    )

    nli_router = RiskRouter(mode=RoutingMode.NLI_ONLY)
    assert nli_router.assess(atom, [CandidateForRouting(p_full, high_sup, relevance_score=0.85)]).needs_adjudication is False

    gemini_all_router = RiskRouter(mode=RoutingMode.GEMINI_ALL_NO_LOCAL_NLI)
    assert gemini_all_router.assess(atom, [CandidateForRouting(p_full, low_neut, relevance_score=0.05)]).needs_adjudication is True

    selective_router = RiskRouter(mode=RoutingMode.SELECTIVE_HYBRID)
    # High-confidence simple full-text non-neutral skips Gemini in selective ablation
    assert (
        selective_router.assess(
            atom,
            [CandidateForRouting(p_full, high_sup, relevance_score=0.85, numerical_status="NO_NUMERICAL_ASSERTION")],
            claim_complexity=ClaimComplexity.SIMPLE,
            claim_types={ClaimType.FACTUAL},
        ).needs_adjudication
        is False
    )
    # Strict hybrid still verifies every candidate stance
    strict_router = RiskRouter(mode=RoutingMode.STRICT_HYBRID)
    assert (
        strict_router.assess(
            atom,
            [CandidateForRouting(p_full, high_sup, relevance_score=0.85, numerical_status="NO_NUMERICAL_ASSERTION")],
            claim_complexity=ClaimComplexity.SIMPLE,
            claim_types={ClaimType.FACTUAL},
        ).needs_adjudication
        is True
    )
