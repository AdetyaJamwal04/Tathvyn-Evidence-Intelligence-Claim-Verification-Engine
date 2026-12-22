"""Local Deterministic Cost & Epistemic Risk Router.

Evaluates whether a candidate passage batch for an atomic claim requires
hosted Gemini contextual adjudication, keeping clear low-risk neutral
results strictly local (0 LLM calls) while rescuing high-relevance neutral
matches and symmetrically verifying both support and contradiction candidates.
"""

from __future__ import annotations

from dataclasses import dataclass, field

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


class RiskRouter:
    """Zero-LLM deterministic router gating GeminiEvidenceAdjudicator invocations."""

    HIGH_RELEVANCE_RESCUE_THRESHOLD = 0.35
    MARGIN_UNCERTAINTY_THRESHOLD = 0.25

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

        reasons: list[str] = []
        types_set = claim_types or set()

        for cand in candidates:
            rel = cand.stance.relationship
            # 1. Symmetric non-neutral screening: every candidate support or refutation needs semantic check
            if (
                rel in (
                    EvidenceRelationship.SUPPORTS,
                    EvidenceRelationship.PARTIALLY_SUPPORTS,
                    EvidenceRelationship.CONTRADICTS,
                    EvidenceRelationship.PARTIALLY_CONTRADICTS,
                )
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
            max_rel >= 0.25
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
