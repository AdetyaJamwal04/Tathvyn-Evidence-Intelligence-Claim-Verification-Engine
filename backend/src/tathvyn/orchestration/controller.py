"""Adaptive Research Loop Controller.

Evaluates evidence convergence, mandatory search obligations, execution failures,
and budget status across iterations.
"""

from typing import NamedTuple
from uuid import UUID

from pydantic import BaseModel

from tathvyn.common.enums import (
    AtomExecutionStatus,
    ObligationStatus,
    ResearchLoopDecision,
)
from tathvyn.common.models.conflict import Conflict
from tathvyn.common.models.evidence import EvidenceState
from tathvyn.orchestration.budget import BudgetTracker


class AtomObligationState(BaseModel):
    """Per-atom verification search obligations and execution health."""

    atomic_claim_id: UUID
    counterevidence_required: bool = True
    counterevidence_status: ObligationStatus = ObligationStatus.PENDING
    primary_source_required: bool = False
    primary_source_status: ObligationStatus = ObligationStatus.PENDING
    execution_status: AtomExecutionStatus = AtomExecutionStatus.PENDING
    error_reason: str | None = None

    @property
    def all_mandatory_satisfied(self) -> bool:
        """True only when atom completed evaluation and every mandatory search obligation succeeded."""
        if self.execution_status != AtomExecutionStatus.COMPLETED:
            return False
        if self.counterevidence_required and self.counterevidence_status != ObligationStatus.SATISFIED:
            return False
        return not (
            self.primary_source_required
            and self.primary_source_status != ObligationStatus.SATISFIED
        )


class LoopDecisionResult(NamedTuple):
    """Decision outcome of the adaptive loop evaluation."""

    decision: ResearchLoopDecision
    rationale: str
    unresolved_atomic_claim_ids: list[UUID]


class AdaptiveLoopController:
    """Decides research iteration transitions using obligations, conflicts, failures, and budget."""

    def evaluate_loop_state(
        self,
        evidence_states: list[EvidenceState],
        conflicts: list[Conflict],
        budget_tracker: BudgetTracker,
        atom_obligations: dict[UUID, AtomObligationState] | None = None,
    ) -> LoopDecisionResult:
        """Determine next action in the research cycle in deterministic priority order."""
        # 1. Hard budget check
        if not budget_tracker.can_execute_iteration():
            return LoopDecisionResult(
                decision=ResearchLoopDecision.TERMINATE,
                rationale=(
                    f"Iteration or budget limit reached (completed={budget_tracker.iterations_completed}, "
                    f"queries={budget_tracker.queries_consumed}, elapsed={budget_tracker.elapsed_seconds:.1f}s)."
                ),
                unresolved_atomic_claim_ids=[],
            )

        # 2. Highest priority: unresolved direct empirical conflicts
        unresolved_conflicts = [c for c in conflicts if c.resolution_status.value == "UNRESOLVED"]
        if unresolved_conflicts:
            conflict_claim_ids = list({c.atomic_claim_id for c in unresolved_conflicts})
            return LoopDecisionResult(
                decision=ResearchLoopDecision.RESOLVE_CONFLICT,
                rationale=(
                    f"Detected {len(unresolved_conflicts)} unresolved empirical conflicts. "
                    "Formulating targeted primary-source queries."
                ),
                unresolved_atomic_claim_ids=conflict_claim_ids,
            )

        obligations = atom_obligations or {}

        # 3. Mandatory counterevidence search obligation
        pending_counter_ids = [
            ac_id
            for ac_id, ob in obligations.items()
            if ob.counterevidence_required and ob.counterevidence_status == ObligationStatus.PENDING
        ]
        if pending_counter_ids:
            return LoopDecisionResult(
                decision=ResearchLoopDecision.SEARCH_CONTRADICTION,
                rationale=(
                    f"{len(pending_counter_ids)} atomic proposition(s) require mandatory "
                    "counterevidence search before convergence."
                ),
                unresolved_atomic_claim_ids=pending_counter_ids,
            )

        # 4. Mandatory primary-source search obligation when applicable
        pending_primary_ids = [
            ac_id
            for ac_id, ob in obligations.items()
            if ob.primary_source_required and ob.primary_source_status == ObligationStatus.PENDING
        ]
        if pending_primary_ids:
            return LoopDecisionResult(
                decision=ResearchLoopDecision.SEARCH_PRIMARY,
                rationale=(
                    f"{len(pending_primary_ids)} atomic proposition(s) require mandatory "
                    "primary-authority verification."
                ),
                unresolved_atomic_claim_ids=pending_primary_ids,
            )

        # 5. Failed/incomplete atom execution or low evidence coverage
        failed_or_pending_ids = [
            ac_id
            for ac_id, ob in obligations.items()
            if ob.execution_status != AtomExecutionStatus.COMPLETED
        ]
        low_coverage_ids = [
            st.atomic_claim_id
            for st in evidence_states
            if st.coverage_score < 0.60
            or (not st.supporting_evidence and not st.contradicting_evidence)
        ]
        unresolved_ids = list(dict.fromkeys([*failed_or_pending_ids, *low_coverage_ids]))

        if unresolved_ids:
            return LoopDecisionResult(
                decision=ResearchLoopDecision.REFINE_SEARCH,
                rationale=f"{len(unresolved_ids)} atomic propositions require additional evidence corroboration.",
                unresolved_atomic_claim_ids=unresolved_ids,
            )

        unfulfilled_failed = [
            ac_id for ac_id, ob in obligations.items() if not ob.all_mandatory_satisfied
        ]
        if unfulfilled_failed:
            return LoopDecisionResult(
                decision=ResearchLoopDecision.TERMINATE,
                rationale=(
                    f"Terminating with {len(unfulfilled_failed)} unfulfilled mandatory obligation(s) "
                    "due to provider failure or exhausted budget."
                ),
                unresolved_atomic_claim_ids=unfulfilled_failed,
            )

        # 6. All propositions executed cleanly, satisfied mandatory obligations, and covered
        return LoopDecisionResult(
            decision=ResearchLoopDecision.TERMINATE,
            rationale="All atomic claims achieved evidence sufficiency threshold without unresolved conflicts.",
            unresolved_atomic_claim_ids=[],
        )
