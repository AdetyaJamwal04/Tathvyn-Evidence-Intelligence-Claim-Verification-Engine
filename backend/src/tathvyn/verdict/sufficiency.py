"""Evidence Sufficiency Gate (Q_suff) Calculation.

Computes cluster-saturated, provenance-aware evidence sufficiency based on
independent corroboration, stance relevance, and primary authority quality.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple
from uuid import UUID

from tathvyn.common.enums import AuthorityClass, ClaimType, EvidenceRelationship, PassageOrigin
from tathvyn.common.models.evidence import Evidence

_SUBSTANCE_RELATIONSHIPS = frozenset({
    EvidenceRelationship.SUPPORTS,
    EvidenceRelationship.PARTIALLY_SUPPORTS,
    EvidenceRelationship.CONTRADICTS,
    EvidenceRelationship.PARTIALLY_CONTRADICTS,
})

_ORIGIN_WEIGHT_MULTIPLIER: dict[PassageOrigin, float] = {
    PassageOrigin.FULL_TEXT_EXTRACT: 1.0,
    PassageOrigin.GROUNDING_SEGMENT: 0.90,
    PassageOrigin.TITLE_GROUNDED_SNIPPET: 0.55,
    PassageOrigin.SEARCH_SNIPPET: 0.35,
    PassageOrigin.UNKNOWN: 0.35,
}


def origin_weight_multiplier(origin: PassageOrigin) -> float:
    """Return conservative provenance multiplier so snippet/unknown origins never match full text."""
    return _ORIGIN_WEIGHT_MULTIPLIER.get(origin, 0.35)


def compute_cluster_saturated_weight(
    items: list[Evidence],
    weight_fn: Callable[[Evidence], float],
) -> float:
    """Aggregate evidence weights bounded to at most one representative weight per provenance cluster."""
    cluster_max: dict[UUID, float] = {}
    for item in items:
        cluster_key = item.provenance_group_id or item.evidence_id
        weight = max(0.0, weight_fn(item))
        if weight > cluster_max.get(cluster_key, 0.0):
            cluster_max[cluster_key] = weight
    return sum(cluster_max.values())


class SufficiencyResult(NamedTuple):
    """Result of evidence sufficiency calculation."""

    sufficiency_score: float
    is_sufficient: bool
    total_evidence_weight: float
    reason: str
    rejection_reasons: tuple[str, ...] = ()


SUFFICIENCY_THRESHOLD = 1.0
_HIGH_STAKES_CLAIM_TYPES = frozenset({
    ClaimType.POLITICAL,
    ClaimType.MEDICAL,
    ClaimType.LEGAL,
    ClaimType.CAUSAL,
})


def calculate_evidence_sufficiency(
    evidence_items: list[Evidence],
    threshold: float = SUFFICIENCY_THRESHOLD,
    claim_types: set[ClaimType] | None = None,
    has_conflict: bool = False,
) -> SufficiencyResult:
    """Calculate claim-relative, provenance-aware, cluster-saturated sufficiency Q_suff."""
    substance_items = [
        e for e in evidence_items if e.relationship in _SUBSTANCE_RELATIONSHIPS
    ]
    if not substance_items:
        return SufficiencyResult(
            sufficiency_score=0.0,
            is_sufficient=False,
            total_evidence_weight=0.0,
            reason="No stance-bearing supporting or contradicting evidence items retrieved.",
            rejection_reasons=("NO_STANCE_EVIDENCE",),
        )

    def _item_weight(e: Evidence) -> float:
        is_primary = (
            getattr(e, "authority_class", None) == AuthorityClass.PRIMARY
            or e.source_quality_score >= 0.90
        )
        origin_mult = origin_weight_multiplier(e.passage_origin)
        primary_boost = (
            1.25
            if is_primary and e.passage_origin == PassageOrigin.FULL_TEXT_EXTRACT
            else 1.0
        )
        return (
            e.independence_score
            * e.source_quality_score
            * e.relevance_score
            * origin_mult
            * primary_boost
        )

    total_weight = compute_cluster_saturated_weight(substance_items, _item_weight)
    has_full_text_extract = any(
        e.passage_origin == PassageOrigin.FULL_TEXT_EXTRACT for e in substance_items
    )
    distinct_clusters = len({e.provenance_group_id or e.evidence_id for e in substance_items})
    has_authenticated_primary = any(
        e.passage_origin == PassageOrigin.FULL_TEXT_EXTRACT
        and (
            getattr(e, "authority_class", None) == AuthorityClass.PRIMARY
            or e.source_quality_score >= 0.90
        )
        and e.relevance_score >= 0.55
        for e in substance_items
    )
    is_high_stakes = has_conflict or bool((claim_types or set()) & _HIGH_STAKES_CLAIM_TYPES)

    q_suff = min(1.0, total_weight / threshold)
    rejection_reasons: list[str] = []

    if not has_full_text_extract:
        is_sufficient = False
        rejection_reasons.append("NO_FULL_TEXT_PROVENANCE")
        reason = (
            f"Insufficient verified provenance: no FULL_TEXT_EXTRACT passage (Q_suff = {q_suff:.2f})."
        )
    elif has_conflict:
        is_sufficient = distinct_clusters >= 2 and q_suff >= 0.65
        if not is_sufficient:
            if distinct_clusters < 2:
                rejection_reasons.append("CONTESTED_REQUIRES_MULTI_SOURCE")
            if q_suff < 0.65:
                rejection_reasons.append("BELOW_SUFFICIENCY_MASS_THRESHOLD")
            reason = (
                f"Contested/conflicted claim requires >= 2 independent sources and Q_suff >= 0.65 "
                f"(clusters={distinct_clusters}, Q_suff={q_suff:.2f})."
            )
        else:
            reason = f"Contested claim corroborated across {distinct_clusters} clusters (Q_suff = {q_suff:.2f})."
    elif is_high_stakes:
        strong_single_primary = (
            has_authenticated_primary
            and q_suff >= 0.65
            and any(
                e.passage_origin == PassageOrigin.FULL_TEXT_EXTRACT
                and (
                    getattr(e, "authority_class", None) == AuthorityClass.PRIMARY
                    or e.source_quality_score >= 0.90
                )
                and e.relevance_score >= 0.70
                for e in substance_items
            )
        )
        is_sufficient = (distinct_clusters >= 2 and q_suff >= 0.60) or strong_single_primary
        if not is_sufficient:
            if distinct_clusters < 2 and not has_authenticated_primary:
                rejection_reasons.append("HIGH_STAKES_REQUIRES_PRIMARY_OR_CORROBORATION")
            if q_suff < 0.60 or (distinct_clusters < 2 and q_suff < 0.65):
                rejection_reasons.append("BELOW_SUFFICIENCY_MASS_THRESHOLD")
            reason = (
                f"High-stakes claim requires >= 2 independent sources or strong primary authority "
                f"(clusters={distinct_clusters}, Q_suff={q_suff:.2f})."
            )
        else:
            reason = f"High-stakes evidence mass ({total_weight:.2f}) satisfies claim-relative gate (Q_suff = {q_suff:.2f})."
    else:
        is_sufficient = (q_suff >= 0.60) or (has_authenticated_primary and q_suff >= 0.55)
        if not is_sufficient:
            rejection_reasons.append("BELOW_SUFFICIENCY_MASS_THRESHOLD")
            reason = f"Insufficient evidence mass ({total_weight:.2f} < threshold {threshold}). Q_suff = {q_suff:.2f}."
        elif has_authenticated_primary and distinct_clusters == 1:
            reason = f"Single authenticated primary source satisfies routine empirical sufficiency (Q_suff = {q_suff:.2f})."
        else:
            reason = f"Evidence mass of {total_weight:.2f} satisfies sufficiency threshold (Q_suff = {q_suff:.2f})."

    return SufficiencyResult(
        sufficiency_score=round(q_suff, 4),
        is_sufficient=is_sufficient,
        total_evidence_weight=round(total_weight, 4),
        reason=reason,
        rejection_reasons=tuple(rejection_reasons),
    )
