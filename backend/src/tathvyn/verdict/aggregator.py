"""
Parent Verdict Aggregator module with nuanced compound claim arbitration.
"""

from __future__ import annotations

from dataclasses import dataclass

from tathvyn.common.enums import (
    INTERNAL_TO_PUBLIC_VERDICT,
    AtomicClaimVerdict,
    ClaimVerifiability,
    InternalVerdict,
    LogicalOperator,
    Materiality,
    PublicVerdict,
)
from tathvyn.common.models.claim import AtomicClaim

_HARD_ABSTENTION_STOP_REASONS = frozenset({
    "OPERATIONAL_FAILURE",
    "ADJUDICATION_UNAVAILABLE",
    "BUDGET_EXHAUSTED",
})


@dataclass
class ParentAggregationResult:
    """The synthetic outcome of aggregating atomic propositions into a parent claim verdict."""

    internal_verdict: InternalVerdict
    public_label: PublicVerdict
    framing_concerns: bool
    rationale: str


class ParentVerdictAggregator:
    """Aggregates atomic claim proposition evaluations using AST operators and abstention gates."""

    def aggregate_verdicts(
        self,
        atomic_evaluations: list[tuple[AtomicClaim, AtomicClaimVerdict]],
        claim_verifiability: ClaimVerifiability = ClaimVerifiability.VERIFIABLE,
        docs_retrieved: int = 0,
        logical_operator: LogicalOperator = LogicalOperator.SINGLE,
        decomposition_truncated: bool = False,
        stop_reason_override: str | None = None,
        has_affirmative_support: bool | None = None,
    ) -> ParentAggregationResult:
        """Aggregate atomic claim truth states into a canonical parent verdict."""
        if claim_verifiability == ClaimVerifiability.UNVERIFIABLE:
            return ParentAggregationResult(
                internal_verdict=InternalVerdict.UNVERIFIABLE,
                public_label=PublicVerdict.UNVERIFIABLE,
                framing_concerns=False,
                rationale="Claim is intrinsically subjective, opinion-based, or normative.",
            )

        if not atomic_evaluations:
            return ParentAggregationResult(
                internal_verdict=InternalVerdict.INSUFFICIENT_EVIDENCE,
                public_label=PublicVerdict.UNVERIFIED,
                framing_concerns=False,
                rationale="No atomic claims evaluated.",
            )

        all_verdicts = [v for _, v in atomic_evaluations]
        support_count = all_verdicts.count(AtomicClaimVerdict.SUPPORTED)
        refute_count = all_verdicts.count(AtomicClaimVerdict.REFUTED)
        insufficient_count = all_verdicts.count(AtomicClaimVerdict.INSUFFICIENT)
        conflicted_count = all_verdicts.count(AtomicClaimVerdict.CONFLICTED)

        if stop_reason_override in _HARD_ABSTENTION_STOP_REASONS and insufficient_count > 0:
            return ParentAggregationResult(
                internal_verdict=InternalVerdict.INSUFFICIENT_EVIDENCE,
                public_label=PublicVerdict.UNVERIFIED,
                framing_concerns=support_count > 0,
                rationale=(
                    f"Abstaining due to {stop_reason_override}: "
                    f"{insufficient_count}/{len(all_verdicts)} atomic proposition(s) could not complete full verification."
                ),
            )

        # Single atomic claim case
        if len(atomic_evaluations) == 1:
            _, verdict = atomic_evaluations[0]
            if verdict == AtomicClaimVerdict.SUPPORTED and not decomposition_truncated:
                iv = InternalVerdict.SUPPORTED
            elif verdict == AtomicClaimVerdict.SUPPORTED and decomposition_truncated:
                iv = InternalVerdict.PARTIALLY_SUPPORTED
            elif verdict == AtomicClaimVerdict.REFUTED:
                iv = InternalVerdict.REFUTED
            elif verdict == AtomicClaimVerdict.UNVERIFIABLE:
                iv = InternalVerdict.UNVERIFIABLE
            elif verdict == AtomicClaimVerdict.CONFLICTED:
                # Never emit PARTIALLY_SUPPORTED without affirmative evidence supporting a material proposition
                if has_affirmative_support is False:
                    iv = InternalVerdict.INSUFFICIENT_EVIDENCE
                else:
                    iv = InternalVerdict.PARTIALLY_SUPPORTED
            else:
                iv = InternalVerdict.INSUFFICIENT_EVIDENCE

            pub = INTERNAL_TO_PUBLIC_VERDICT[iv]
            rationale = f"Single atomic proposition evaluated as {verdict.value}."

            return ParentAggregationResult(
                internal_verdict=iv,
                public_label=pub,
                framing_concerns=decomposition_truncated or verdict == AtomicClaimVerdict.CONFLICTED,
                rationale=rationale,
            )

        # Disjunction (A OR B): any corroborated branch supports the parent disjunction
        if logical_operator == LogicalOperator.DISJUNCTION:
            if support_count > 0:
                has_issues = (refute_count + insufficient_count + conflicted_count) > 0 or decomposition_truncated
                return ParentAggregationResult(
                    internal_verdict=InternalVerdict.SUPPORTED,
                    public_label=PublicVerdict.LIKELY_TRUE,
                    framing_concerns=has_issues,
                    rationale=f"Disjunctive claim supported by {support_count}/{len(all_verdicts)} corroborated branch(es).",
                )
            if all(v == AtomicClaimVerdict.REFUTED for v in all_verdicts):
                return ParentAggregationResult(
                    internal_verdict=InternalVerdict.REFUTED,
                    public_label=PublicVerdict.LIKELY_FALSE,
                    framing_concerns=False,
                    rationale="All disjunctive alternatives refuted by evidence.",
                )
            return ParentAggregationResult(
                internal_verdict=InternalVerdict.INSUFFICIENT_EVIDENCE,
                public_label=PublicVerdict.UNVERIFIED,
                framing_concerns=False,
                rationale="Insufficient evidence to establish or refute disjunctive branches.",
            )

        # Multi-claim conjunction / causal-link aggregation
        critical_evals = [
            v for ac, v in atomic_evaluations if ac.materiality == Materiality.CRITICAL
        ]

        # 1. Unanimous Support across all propositions (blocked by truncation)
        if all(v == AtomicClaimVerdict.SUPPORTED for v in all_verdicts):
            if decomposition_truncated:
                return ParentAggregationResult(
                    internal_verdict=InternalVerdict.PARTIALLY_SUPPORTED,
                    public_label=PublicVerdict.PARTIALLY_TRUE,
                    framing_concerns=True,
                    rationale="Evaluated propositions supported, but additional claim clauses were truncated.",
                )
            return ParentAggregationResult(
                internal_verdict=InternalVerdict.SUPPORTED,
                public_label=PublicVerdict.LIKELY_TRUE,
                framing_concerns=False,
                rationale="All atomic propositions independently corroborated.",
            )

        # 2. Unanimous Refutation
        if all(v == AtomicClaimVerdict.REFUTED for v in all_verdicts):
            return ParentAggregationResult(
                internal_verdict=InternalVerdict.REFUTED,
                public_label=PublicVerdict.LIKELY_FALSE,
                framing_concerns=False,
                rationale="All atomic propositions decisively refuted by evidence.",
            )

        # 3. Mixed Truth Values (true premises combined with unproven, conflicted, or refuted parts)
        unverifiable_count = all_verdicts.count(AtomicClaimVerdict.UNVERIFIABLE)
        if support_count > 0 and (
            refute_count > 0
            or insufficient_count > 0
            or conflicted_count > 0
            or (claim_verifiability == ClaimVerifiability.PARTIALLY_VERIFIABLE and unverifiable_count > 0)
        ):
            return ParentAggregationResult(
                internal_verdict=InternalVerdict.PARTIALLY_SUPPORTED,
                public_label=PublicVerdict.PARTIALLY_TRUE,
                framing_concerns=True,
                rationale=(
                    f"Compound claim combines verified factual elements ({support_count}/{len(all_verdicts)}) "
                    f"with unproven, misleading, or contradicted inferences ({len(all_verdicts) - support_count}/{len(all_verdicts)})."
                ),
            )

        # 4. Critical proposition refuted with no support
        if any(v == AtomicClaimVerdict.REFUTED for v in critical_evals) and support_count == 0:
            return ParentAggregationResult(
                internal_verdict=InternalVerdict.REFUTED,
                public_label=PublicVerdict.LIKELY_FALSE,
                framing_concerns=False,
                rationale="Critical core proposition refuted by evidence.",
            )

        # 5. Default to INSUFFICIENT_EVIDENCE
        _ = docs_retrieved
        return ParentAggregationResult(
            internal_verdict=InternalVerdict.INSUFFICIENT_EVIDENCE,
            public_label=PublicVerdict.UNVERIFIED,
            framing_concerns=False,
            rationale="Insufficient evidence retrieved to establish truth or falsity.",
        )
