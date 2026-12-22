"""Evidence Sufficiency Gate (Q_suff) Calculation.

Computes cluster-saturated, provenance-aware evidence sufficiency based on
independent corroboration, stance relevance, and primary authority quality.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple
from uuid import UUID

from tathvyn.common.enums import AuthorityClass, EvidenceRelationship, PassageOrigin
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


SUFFICIENCY_THRESHOLD = 1.0


def calculate_evidence_sufficiency(
    evidence_items: list[Evidence],
    threshold: float = SUFFICIENCY_THRESHOLD,
) -> SufficiencyResult:
    """Calculate provenance-aware, cluster-saturated evidence sufficiency Q_suff."""
    substance_items = [
        e for e in evidence_items if e.relationship in _SUBSTANCE_RELATIONSHIPS
    ]
    if not substance_items:
        return SufficiencyResult(
            sufficiency_score=0.0,
            is_sufficient=False,
            total_evidence_weight=0.0,
            reason="No stance-bearing supporting or contradicting evidence items retrieved.",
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
    q_suff = min(1.0, total_weight / threshold)
    is_sufficient = (q_suff >= 0.60) and has_full_text_extract

    if is_sufficient:
        reason = f"Evidence mass of {total_weight:.2f} satisfies sufficiency threshold (Q_suff = {q_suff:.2f})."
    elif not has_full_text_extract:
        reason = (
            f"Insufficient verified provenance: no FULL_TEXT_EXTRACT passage (Q_suff = {q_suff:.2f})."
        )
    else:
        reason = f"Insufficient evidence mass ({total_weight:.2f} < threshold {threshold}). Q_suff = {q_suff:.2f}."

    return SufficiencyResult(
        sufficiency_score=round(q_suff, 4),
        is_sufficient=is_sufficient,
        total_evidence_weight=round(total_weight, 4),
        reason=reason,
    )
