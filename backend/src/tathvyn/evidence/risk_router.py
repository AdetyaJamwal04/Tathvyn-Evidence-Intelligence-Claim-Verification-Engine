"""Local Deterministic Cost & Epistemic Risk Router.

Evaluates whether a candidate passage batch for an atomic claim requires
hosted Gemini contextual adjudication, keeping clear low-risk neutral
results strictly local (0 LLM calls) while rescuing high-relevance neutral
matches and symmetrically verifying both support and contradiction candidates.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from tathvyn.common.enums import (
    ClaimComplexity,
    ClaimType,
    EvidenceRelationship,
    PassageOrigin,
)
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.source import Passage
from tathvyn.models.interfaces import StanceScoreResult


@dataclass(frozen=True)
class CandidateForRouting:
    """Candidate passage and local screening outputs evaluated by RiskRouter."""

    passage: Passage
    stance: StanceScoreResult
    relevance_score: float
    numerical_status: str = "UNCHECKED"
    temporal_status: str = "VALID"


@dataclass(frozen=True)
class RiskRoutingDecision:
    """Deterministic routing outcome indicating whether Gemini adjudication is required."""

    needs_adjudication: bool
    reasons: list[str] = field(default_factory=list)


class RoutingMode(StrEnum):
    """Controlled routing configurations for deterministic RiskRouter execution & ablations."""

    STRICT_HYBRID = "STRICT_HYBRID"
    NLI_ONLY = "NLI_ONLY"
    GEMINI_ALL_NO_LOCAL_NLI = "GEMINI_ALL_NO_LOCAL_NLI"
    SELECTIVE_HYBRID = "SELECTIVE_HYBRID"


class RiskRouter:
    """Zero-LLM deterministic router gating GeminiEvidenceAdjudicator invocations."""

    HIGH_RELEVANCE_RESCUE_THRESHOLD = 0.35
    MARGIN_UNCERTAINTY_THRESHOLD = 0.25
    SELECTIVE_LOCAL_CONFIDENCE_THRESHOLD = 0.92

    def __init__(self, mode: RoutingMode = RoutingMode.STRICT_HYBRID) -> None:
        self.mode = mode

    def assess(
        self,
        atomic_claim: AtomicClaim,
        candidates: list[CandidateForRouting],
        claim_complexity: ClaimComplexity = ClaimComplexity.MODERATE,
        claim_types: set[ClaimType] | None = None,
    ) -> RiskRoutingDecision:
        """Determine whether the candidate batch requires contextual Gemini adjudication."""
        if not candidates:
            return RiskRoutingDecision(needs_adjudication=False, reasons=[])

        if self.mode == RoutingMode.NLI_ONLY:
            return RiskRoutingDecision(needs_adjudication=False, reasons=["ablation_nli_only"])

        if self.mode == RoutingMode.GEMINI_ALL_NO_LOCAL_NLI:
            return RiskRoutingDecision(
                needs_adjudication=True,
                reasons=["ablation_gemini_all_no_local_nli"],
            )

        reasons: list[str] = []
        types_set = claim_types or set()

        for cand in candidates:
            rel = cand.stance.relationship
            is_non_neutral = rel in (
                EvidenceRelationship.SUPPORTS,
                EvidenceRelationship.PARTIALLY_SUPPORTS,
                EvidenceRelationship.CONTRADICTS,
                EvidenceRelationship.PARTIALLY_CONTRADICTS,
            )
            high_local_conf = (
                self.mode == RoutingMode.SELECTIVE_HYBRID
                and is_non_neutral
                and cand.passage.origin == PassageOrigin.FULL_TEXT_EXTRACT
                and not cand.stance.truncated
                and cand.stance.inference_mode != "UNAVAILABLE"
                and max(cand.stance.entailment_prob, cand.stance.contradiction_prob)
                >= self.SELECTIVE_LOCAL_CONFIDENCE_THRESHOLD
                and cand.numerical_status in ("VALID", "NO_NUMERICAL_ASSERTION", "UNCHECKED")
                and cand.temporal_status != "TEMPORAL_DISCREPANCY"
                and not atomic_claim.is_causal
                and atomic_claim.modality == "ASSERTED"
                and not bool(types_set & {ClaimType.ATTRIBUTION, ClaimType.CAUSAL, ClaimType.COMPARATIVE})
            )
            # 1. Symmetric non-neutral screening: every candidate support or refutation needs semantic check
            if (
                is_non_neutral
                and not high_local_conf
                and "non_neutral_stance_verification" not in reasons
            ):
                reasons.append("non_neutral_stance_verification")

            # 2. General relevance-based rescue of strongly relevant NEUTRAL NLI predictions
            if (
                rel == EvidenceRelationship.NEUTRAL
                and cand.relevance_score >= self.HIGH_RELEVANCE_RESCUE_THRESHOLD
            ) and "high_relevance_neutral_rescue" not in reasons:
                reasons.append("high_relevance_neutral_rescue")

            # 3. Tight probability margin between entailment and contradiction
            top_p = max(cand.stance.entailment_prob, cand.stance.contradiction_prob)
            margin = abs(cand.stance.entailment_prob - cand.stance.contradiction_prob)
            if (
                top_p >= 0.25 and margin < self.MARGIN_UNCERTAINTY_THRESHOLD
            ) and "tight_nli_margin" not in reasons:
                reasons.append("tight_nli_margin")

            # 4. Unavailable NLI model or truncated tokenizer input (>512 tokens)
            if (
                cand.stance.inference_mode == "UNAVAILABLE" or cand.stance.truncated
            ) and "nli_unavailable_or_truncated" not in reasons:
                reasons.append("nli_unavailable_or_truncated")

            # 5. Symbolic mismatch or snippet-only non-trivial evidence
            if (
                cand.numerical_status in ("NUMERICAL_MISMATCH", "UNIT_MISMATCH")
                or cand.temporal_status == "TEMPORAL_DISCREPANCY"
            ) and "symbolic_discrepancy" not in reasons:
                reasons.append("symbolic_discrepancy")

            if (
                cand.passage.origin != PassageOrigin.FULL_TEXT_EXTRACT
                and cand.relevance_score >= self.HIGH_RELEVANCE_RESCUE_THRESHOLD
            ) and "non_full_text_candidate" not in reasons:
                reasons.append("non_full_text_candidate")

        # 6. Complex / high-risk semantic structure with moderate candidate overlap
        max_rel = max((c.relevance_score for c in candidates), default=0.0)
        semantic_risk_types = {
            ClaimType.ATTRIBUTION,
            ClaimType.CAUSAL,
            ClaimType.COMPARATIVE,
            ClaimType.NUMERICAL,
            ClaimType.POLITICAL,
            ClaimType.MEDICAL,
            ClaimType.LEGAL,
        }
        if (
            self.mode != RoutingMode.SELECTIVE_HYBRID
            and max_rel >= 0.25
            and (
                atomic_claim.is_causal
                or atomic_claim.modality != "ASSERTED"
                or claim_complexity in (ClaimComplexity.COMPLEX, ClaimComplexity.HIGHLY_COMPLEX)
                or bool(types_set & semantic_risk_types)
            )
            and "semantic_risk_profile" not in reasons
        ):
            reasons.append("semantic_risk_profile")

        return RiskRoutingDecision(needs_adjudication=len(reasons) > 0, reasons=reasons)
