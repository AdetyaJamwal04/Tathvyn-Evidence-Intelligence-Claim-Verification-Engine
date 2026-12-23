"""Atomic Claim Verdict Evaluator.

Evaluates an EvidenceState using symmetric provenance, cluster-saturation,
adjudication availability, and dominance gates before issuing a verdict.
"""

from __future__ import annotations

from typing import NamedTuple

from tathvyn.common.enums import AtomicClaimVerdict, EvidenceRelationship, PassageOrigin
from tathvyn.common.models.evidence import Evidence, EvidenceState
from tathvyn.verdict.sufficiency import (
    compute_cluster_saturated_weight,
    origin_weight_multiplier,
)

_DEFINITIVE_WEIGHT_THRESHOLD = 0.55
_DOMINANCE_RATIO = 1.5
_MIN_DEFINITIVE_SOURCE_QUALITY = 0.45


class AtomicVerdictEvaluation(NamedTuple):
    """Result of atomic claim proposition evaluation."""

    verdict: AtomicClaimVerdict
    support_weight: float
    contradiction_weight: float
    confidence: float
    rationale: str


def _directional_weight(e: Evidence, stance_score: float) -> float:
    origin_mult = origin_weight_multiplier(e.passage_origin)
    primary_boost = (
        1.25
        if e.source_quality_score >= 0.90 and e.passage_origin == PassageOrigin.FULL_TEXT_EXTRACT
        else 1.0
    )
    return e.independence_score * stance_score * e.relevance_score * origin_mult * primary_boost


def _has_qualified_full_text(items: list[Evidence]) -> bool:
    return any(
        e.passage_origin == PassageOrigin.FULL_TEXT_EXTRACT
        and e.source_quality_score >= _MIN_DEFINITIVE_SOURCE_QUALITY
        for e in items
    )


class AtomicClaimVerdictEvaluator:
    """Evaluates the epistemic evidence state for an individual atomic claim proposition."""

    def evaluate_atomic_claim(
        self,
        evidence_state: EvidenceState,
        is_subjective_or_opinion: bool = False,
    ) -> AtomicVerdictEvaluation:
        """Determine truth status symmetrically from supporting and contradicting evidence clusters."""
        if is_subjective_or_opinion:
            return AtomicVerdictEvaluation(
                verdict=AtomicClaimVerdict.UNVERIFIABLE,
                support_weight=0.0,
                contradiction_weight=0.0,
                confidence=1.0,
                rationale="Proposition is a subjective opinion or normative statement.",
            )

        w_sup = compute_cluster_saturated_weight(
            evidence_state.supporting_evidence,
            lambda e: _directional_weight(e, e.entailment_score),
        )
        w_con = compute_cluster_saturated_weight(
            evidence_state.contradicting_evidence,
            lambda e: _directional_weight(e, e.contradiction_score),
        )

        # Fail closed when required contextual adjudication was unavailable
        if evidence_state.adjudication_required_but_unavailable:
            return AtomicVerdictEvaluation(
                verdict=AtomicClaimVerdict.INSUFFICIENT,
                support_weight=round(w_sup, 4),
                contradiction_weight=round(w_con, 4),
                confidence=0.30,
                rationale="Required contextual adjudication or mandatory search obligation unavailable.",
            )

        # Balanced opposing evidence or unresolved empirical conflict
        if evidence_state.unresolved_conflict or (w_sup >= 0.25 and w_con >= 0.25):
            return AtomicVerdictEvaluation(
                verdict=AtomicClaimVerdict.CONFLICTED,
                support_weight=round(w_sup, 4),
                contradiction_weight=round(w_con, 4),
                confidence=0.50,
                rationale=f"Evidence is divided between support ({w_sup:.2f}) and refutation ({w_con:.2f}).",
            )

        sup_qualified = _has_qualified_full_text(evidence_state.supporting_evidence)
        con_qualified = _has_qualified_full_text(evidence_state.contradicting_evidence)

        # Symmetric definitive support gate
        if sup_qualified and w_sup >= _DEFINITIVE_WEIGHT_THRESHOLD and w_sup >= _DOMINANCE_RATIO * max(w_con, 0.01):
            conf = min(0.99, 0.70 + (w_sup / (w_sup + w_con + 0.1)) * 0.25)
            return AtomicVerdictEvaluation(
                verdict=AtomicClaimVerdict.SUPPORTED,
                support_weight=round(w_sup, 4),
                contradiction_weight=round(w_con, 4),
                confidence=round(conf, 4),
                rationale=f"Cluster-saturated supporting mass ({w_sup:.2f}) corroborates proposition.",
            )

        # Partial contradiction preserves partial truth ONLY when affirmative supporting evidence exists
        has_partial_con = any(
            e.relationship == EvidenceRelationship.PARTIALLY_CONTRADICTS
            for e in evidence_state.contradicting_evidence
        )
        has_full_con = any(
            e.relationship == EvidenceRelationship.CONTRADICTS
            for e in evidence_state.contradicting_evidence
        )
        if con_qualified and has_partial_con and not has_full_con and w_con >= _DEFINITIVE_WEIGHT_THRESHOLD:
            if sup_qualified and w_sup >= 0.20:
                return AtomicVerdictEvaluation(
                    verdict=AtomicClaimVerdict.CONFLICTED,
                    support_weight=round(w_sup, 4),
                    contradiction_weight=round(w_con, 4),
                    confidence=0.65,
                    rationale=(
                        f"Mixed partial truth corroborated by affirmative support ({w_sup:.2f}) alongside partial contradiction ({w_con:.2f})."
                    ),
                )
            return AtomicVerdictEvaluation(
                verdict=AtomicClaimVerdict.INSUFFICIENT,
                support_weight=round(w_sup, 4),
                contradiction_weight=round(w_con, 4),
                confidence=0.30,
                rationale=(
                    f"Partial contradiction ({w_con:.2f}) lacks affirmative full-text supporting evidence (sup={w_sup:.2f}); cannot assert PARTIALLY_SUPPORTED."
                ),
            )

        # Symmetric definitive refutation gate (no asymmetrical bypass)
        if con_qualified and w_con >= _DEFINITIVE_WEIGHT_THRESHOLD and w_con >= _DOMINANCE_RATIO * max(w_sup, 0.01):
            conf = min(0.99, 0.70 + (w_con / (w_con + w_sup + 0.1)) * 0.25)
            return AtomicVerdictEvaluation(
                verdict=AtomicClaimVerdict.REFUTED,
                support_weight=round(w_sup, 4),
                contradiction_weight=round(w_con, 4),
                confidence=round(conf, 4),
                rationale=f"Cluster-saturated contradicting mass ({w_con:.2f}) refutes proposition.",
            )

        # Default fail-closed abstention
        return AtomicVerdictEvaluation(
            verdict=AtomicClaimVerdict.INSUFFICIENT,
            support_weight=round(w_sup, 4),
            contradiction_weight=round(w_con, 4),
            confidence=0.30,
            rationale=(
                f"Insufficient qualified full-text evidence mass (sup={w_sup:.2f}, con={w_con:.2f})."
            ),
        )
