"""Tests for Adaptive Research Loop Controller."""

from uuid import uuid4

from tathvyn.common.enums import (
    AtomExecutionStatus,
    ConflictSeverity,
    ConflictType,
    EvidenceRelationship,
    ObligationStatus,
    ResearchDepth,
    ResearchLoopDecision,
)
from tathvyn.common.models.conflict import Conflict
from tathvyn.common.models.evidence import Evidence, EvidenceState
from tathvyn.orchestration.budget import BudgetTracker
from tathvyn.orchestration.controller import AdaptiveLoopController, AtomObligationState


def test_controller_terminates_on_budget_exhaustion() -> None:
    """Verify controller terminates when budget cannot execute further iterations."""
    controller = AdaptiveLoopController()
    budget = BudgetTracker(depth=ResearchDepth.FAST)  # 0 max iterations

    res = controller.evaluate_loop_state(
        evidence_states=[],
        conflicts=[],
        budget_tracker=budget,
    )
    assert res.decision == ResearchLoopDecision.TERMINATE


def test_controller_resolves_conflict() -> None:
    """Verify controller triggers RESOLVE_CONFLICT on unresolved contradictions."""
    controller = AdaptiveLoopController()
    budget = BudgetTracker(depth=ResearchDepth.STANDARD)
    atomic_id = uuid4()

    conf = Conflict(
        conflict_id=uuid4(),
        atomic_claim_id=atomic_id,
        evidence_id_a=uuid4(),
        evidence_id_b=uuid4(),
        conflict_type=ConflictType.DIRECT_CONTRADICTION,
        severity=ConflictSeverity.CRITICAL,
    )

    res = controller.evaluate_loop_state(
        evidence_states=[],
        conflicts=[conf],
        budget_tracker=budget,
    )
    assert res.decision == ResearchLoopDecision.RESOLVE_CONFLICT
    assert atomic_id in res.unresolved_atomic_claim_ids


def test_controller_refines_search_on_low_coverage() -> None:
    """Verify controller triggers REFINE_SEARCH when evidence coverage is low."""
    controller = AdaptiveLoopController()
    budget = BudgetTracker(depth=ResearchDepth.STANDARD)
    atomic_id = uuid4()

    state = EvidenceState(
        atomic_claim_id=atomic_id,
        supporting_evidence=[],
        contradicting_evidence=[],
        coverage_score=0.20,
    )

    res = controller.evaluate_loop_state(
        evidence_states=[state],
        conflicts=[],
        budget_tracker=budget,
    )
    assert res.decision == ResearchLoopDecision.REFINE_SEARCH
    assert atomic_id in res.unresolved_atomic_claim_ids


def test_controller_does_not_terminate_while_counterevidence_or_primary_pending() -> None:
    """Verify controller requires mandatory counterevidence & primary search before terminating."""
    controller = AdaptiveLoopController()
    budget = BudgetTracker(depth=ResearchDepth.STANDARD)
    atomic_id = uuid4()

    ev = Evidence(
        atomic_claim_id=atomic_id,
        passage_id=uuid4(),
        relationship=EvidenceRelationship.SUPPORTS,
        entailment_score=0.92,
        source_quality_score=0.80,
    )
    state = EvidenceState(
        atomic_claim_id=atomic_id,
        supporting_evidence=[ev],
        contradicting_evidence=[],
        coverage_score=0.90,
    )
    obligations = {
        atomic_id: AtomObligationState(
            atomic_claim_id=atomic_id,
            counterevidence_required=True,
            counterevidence_status=ObligationStatus.PENDING,
            primary_source_required=True,
            primary_source_status=ObligationStatus.PENDING,
            execution_status=AtomExecutionStatus.COMPLETED,
        )
    }

    res1 = controller.evaluate_loop_state(
        evidence_states=[state],
        conflicts=[],
        budget_tracker=budget,
        atom_obligations=obligations,
    )
    assert res1.decision == ResearchLoopDecision.SEARCH_CONTRADICTION
    assert atomic_id in res1.unresolved_atomic_claim_ids

    obligations[atomic_id].counterevidence_status = ObligationStatus.SATISFIED
    res2 = controller.evaluate_loop_state(
        evidence_states=[state],
        conflicts=[],
        budget_tracker=budget,
        atom_obligations=obligations,
    )
    assert res2.decision == ResearchLoopDecision.SEARCH_PRIMARY
    assert atomic_id in res2.unresolved_atomic_claim_ids

    obligations[atomic_id].primary_source_status = ObligationStatus.SATISFIED
    res3 = controller.evaluate_loop_state(
        evidence_states=[state],
        conflicts=[],
        budget_tracker=budget,
        atom_obligations=obligations,
    )
    assert res3.decision == ResearchLoopDecision.TERMINATE


def test_controller_blocks_convergence_on_failed_atom_execution() -> None:
    """Verify failed atom execution prevents convergence even if remaining atoms are covered."""
    controller = AdaptiveLoopController()
    budget = BudgetTracker(depth=ResearchDepth.STANDARD)
    a1 = uuid4()
    a2 = uuid4()
    obligations = {
        a1: AtomObligationState(
            atomic_claim_id=a1,
            counterevidence_required=False,
            execution_status=AtomExecutionStatus.COMPLETED,
        ),
        a2: AtomObligationState(
            atomic_claim_id=a2,
            counterevidence_required=False,
            execution_status=AtomExecutionStatus.FAILED,
            error_reason="Model evaluation exception",
        ),
    }

    res = controller.evaluate_loop_state(
        evidence_states=[],
        conflicts=[],
        budget_tracker=budget,
        atom_obligations=obligations,
    )
    assert res.decision == ResearchLoopDecision.REFINE_SEARCH
    assert a2 in res.unresolved_atomic_claim_ids
