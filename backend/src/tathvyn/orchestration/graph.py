"""
Adaptive Research Graph Orchestrator implementing high-throughput concurrent DAG execution.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from tathvyn.claims.pipeline import ClaimIntelligencePipeline
from tathvyn.common.config import get_settings
from tathvyn.common.enums import (
    AtomExecutionStatus,
    AtomicClaimVerdict,
    ClaimVerifiability,
    InternalVerdict,
    ObligationStatus,
    PassageOrigin,
    PublicVerdict,
    ResearchDepth,
    ResearchLoopDecision,
    ResearchStateStatus,
    ResearchStopReason,
)
from tathvyn.common.exceptions import BudgetExhaustedError
from tathvyn.common.logging import get_logger
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.evidence import Evidence, EvidenceState
from tathvyn.common.models.provenance import ProvenanceGroup
from tathvyn.common.models.research import BudgetConsumption, ResearchState
from tathvyn.common.models.source import Document, Passage
from tathvyn.common.models.verdict import Citation, VerdictDecision
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.orchestration.budget import BudgetTracker
from tathvyn.orchestration.controller import (
    AdaptiveLoopController,
    AtomObligationState,
    LoopDecisionResult,
)
from tathvyn.orchestration.formulator import QueryFormulator
from tathvyn.retrieval.fetcher import HTTPDocumentFetcher
from tathvyn.retrieval.interfaces import DocumentFetcher, SearchProvider, SearchResultItem
from tathvyn.retrieval.providers.manager import SearchProviderManager
from tathvyn.retrieval.segmenter import segment_document_text
from tathvyn.verdict.aggregator import ParentAggregationResult, ParentVerdictAggregator
from tathvyn.verdict.atomic_evaluator import AtomicClaimVerdictEvaluator
from tathvyn.verdict.calibrator import ConfidenceCalibrator
from tathvyn.verdict.explainer import GroundedExplanationBuilder
from tathvyn.verdict.sufficiency import calculate_evidence_sufficiency

logger = get_logger("research_graph")


def _parse_published_at(raw_date: str | None) -> datetime | None:
    """Parse an ISO/date string into a datetime object when possible."""
    if not raw_date:
        return None
    try:
        return datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
    except ValueError:
        return None


class ResearchGraphRunner:
    """Executes the iterative claim verification loop with parallelized async retrieval and evaluation."""

    def __init__(
        self,
        claims_pipeline: ClaimIntelligencePipeline | None = None,
        search_provider: SearchProvider | None = None,
        search_manager: SearchProviderManager | None = None,
        fetcher: DocumentFetcher | None = None,
        document_fetcher: DocumentFetcher | None = None,
        evidence_engine: EvidenceAssessmentEngine | None = None,
        formulator: QueryFormulator | None = None,
        controller: AdaptiveLoopController | None = None,
        atomic_evaluator: AtomicClaimVerdictEvaluator | None = None,
        aggregator: ParentVerdictAggregator | None = None,
        calibrator: ConfidenceCalibrator | None = None,
        explainer: GroundedExplanationBuilder | None = None,
    ) -> None:
        self.claims_pipeline = claims_pipeline or ClaimIntelligencePipeline()
        if search_manager is not None:
            self.search_manager = search_manager
        elif isinstance(search_provider, SearchProviderManager):
            self.search_manager = search_provider
        elif search_provider is not None:
            self.search_manager = SearchProviderManager(primary_provider=search_provider)
        else:
            self.search_manager = SearchProviderManager()
        self.search_provider = search_provider or self.search_manager
        self.fetcher = fetcher or document_fetcher or HTTPDocumentFetcher()
        self.evidence_engine = evidence_engine or EvidenceAssessmentEngine()
        self.formulator = formulator or QueryFormulator()
        self.controller = controller or AdaptiveLoopController()
        self.atomic_evaluator = atomic_evaluator or AtomicClaimVerdictEvaluator()
        self.aggregator = aggregator or ParentVerdictAggregator()
        self.calibrator = calibrator or ConfidenceCalibrator()
        self.explainer = explainer or GroundedExplanationBuilder()

    async def _fetch_single_doc(
        self,
        item: SearchResultItem,
        semaphore: asyncio.Semaphore,
    ) -> tuple[Document, list[Passage]] | None:
        """Fetch and segment a single URL under concurrency limits with title grounding and snippet fallback."""
        async with semaphore:
            doc_id = uuid4()
            title = getattr(item, "title", "") or ""
            try:
                fetched = await self.fetcher.fetch(item.url)
                doc_title = fetched.title or title or "Web Source"
                doc = Document(
                    document_id=doc_id,
                    source_id=uuid4(),
                    url=fetched.url,
                    canonical_url=fetched.canonical_url,
                    content_hash=fetched.content_hash,
                    title=doc_title,
                    author=fetched.author,
                    published_at=_parse_published_at(fetched.published_at),
                )
                # Preserve exact body text offsets while carrying title in context_prefix
                doc_text = fetched.main_text
                passages = segment_document_text(
                    doc_id,
                    doc_text,
                    target_token_size=120,
                    origin=PassageOrigin.FULL_TEXT_EXTRACT,
                    context_prefix=doc_title,
                )
                snippet = getattr(item, "snippet", "") or ""
                snippet_origin = getattr(item, "origin", PassageOrigin.SEARCH_SNIPPET)
                if not passages and snippet.strip():
                    snippet_text = f"{doc_title}. {snippet}" if doc_title else snippet
                    origin = (
                        PassageOrigin.TITLE_GROUNDED_SNIPPET
                        if doc_title and snippet_origin == PassageOrigin.SEARCH_SNIPPET
                        else snippet_origin
                    )
                    passages = segment_document_text(
                        doc_id,
                        snippet_text,
                        target_token_size=120,
                        origin=origin,
                        context_prefix=doc_title,
                    )

                return doc, passages
            except Exception as e:
                logger.warning("Failed to fetch search document, falling back to snippet", url=item.url, error=str(e))
                snippet = getattr(item, "snippet", "") or ""
                if snippet.strip():
                    import hashlib
                    doc_title = title or "Web Source"
                    snippet_text = f"{doc_title}. {snippet}" if doc_title else snippet
                    snippet_origin = getattr(item, "origin", PassageOrigin.SEARCH_SNIPPET)
                    origin = (
                        PassageOrigin.TITLE_GROUNDED_SNIPPET
                        if doc_title and snippet_origin == PassageOrigin.SEARCH_SNIPPET
                        else snippet_origin
                    )
                    h = hashlib.sha256(snippet_text.encode("utf-8")).hexdigest()
                    doc = Document(
                        document_id=doc_id,
                        source_id=uuid4(),
                        url=item.url,
                        canonical_url=item.url,
                        content_hash=h,
                        title=doc_title,
                        author=None,
                    )
                    passages = segment_document_text(
                        doc_id,
                        snippet_text,
                        target_token_size=120,
                        origin=origin,
                        context_prefix=doc_title,
                    )
                    return doc, passages
                return None

    async def execute_research_stream(
        self,
        claim_text: str,
        depth: ResearchDepth = ResearchDepth.STANDARD,
        request_id: UUID | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Run the full adaptive research graph for a given claim proposition, streaming stage events."""
        req_id = request_id or uuid4()

        yield {
            "stage": "ANALYZING",
            "message": "Analyzing claim syntax and decomposing into atomic propositions...",
        }

        # 1. Claim Intelligence Stage
        analysis = self.claims_pipeline.analyze(
            raw_input=claim_text,
            request_id=req_id,
        )
        claim = analysis.claim
        atomic_claims = analysis.atomic_claims

        state = ResearchState(
            verification_id=req_id,
            claim=claim,
            atomic_claims=atomic_claims,
            current_iteration=0,
            status=ResearchStateStatus.ANALYZING,
        )

        # Fast path for unverifiable subjective/normative claims
        if claim.verifiability == ClaimVerifiability.UNVERIFIABLE:
            unverifiable_citations: list[Citation] = []
            summary = self.explainer.generate_summary(
                claim_text=claim.normalized_text,
                verdict=InternalVerdict.UNVERIFIABLE,
                citations=unverifiable_citations,
                rationale=analysis.verifiability_reasoning,
            )
            unv_conf = self.calibrator.calibrate_unverifiable()
            decision = VerdictDecision(
                verdict=InternalVerdict.UNVERIFIABLE,
                public_label=PublicVerdict.UNVERIFIABLE,
                framing_concerns=False,
                confidence=unv_conf,
                evidence_sufficiency=0.0,
                sufficiency_applicable=False,
                abstention_confidence=unv_conf,
                confidence_target=self.calibrator.confidence_target,
                calibration_version=self.calibrator.calibration_version,
                stop_reason="UNVERIFIABLE",
                summary_text=summary,
                citations=unverifiable_citations,
            )
            state.status = ResearchStateStatus.COMPLETED
            yield {"stage": "COMPLETED", "decision": decision, "state": state}
            return

        state.status = ResearchStateStatus.RESEARCHING
        domain_name = claim.domain.value if hasattr(claim.domain, "value") else str(claim.domain)
        yield {
            "stage": "DECOMPOSED",
            "message": f"Extracted {len(atomic_claims)} atomic proposition(s) in {domain_name} domain.",
            "atomic_claims": [ac.text for ac in atomic_claims],
            "domain": domain_name,
        }

        # Track documents, passages, and mandatory per-atom verification obligations
        docs_by_id: dict[UUID, Document] = {}
        passages_by_id: dict[UUID, Passage] = {}
        executed_queries: list[str] = []
        latest_evidence_states: dict[UUID, EvidenceState] = {}
        latest_clusters_by_claim: dict[UUID, list[ProvenanceGroup]] = {}
        current_conflicts: list[Any] = []
        atomic_claims_by_id = {ac.atomic_claim_id: ac for ac in atomic_claims}
        claim_types_set = {claim.primary_type, *claim.secondary_types}
        atom_states_by_id: dict[UUID, AtomObligationState] = {
            ac.atomic_claim_id: AtomObligationState(
                atomic_claim_id=ac.atomic_claim_id,
                counterevidence_required=True,
                primary_source_required=self.formulator.requires_primary_source(
                    ac, claim_types=claim_types_set
                ),
            )
            for ac in atomic_claims
        }
        has_operational_failure = False
        budget_exhausted_stop = False
        seen_urls: set[str] = set()
        last_loop_decision: LoopDecisionResult | None = None
        budget = BudgetTracker(depth=depth)
        max_claim_queries = min(budget.limits.max_queries, get_settings().max_search_queries_per_claim)

        # 2. Iterative Adaptive Loop
        while True:
            if budget.iterations_completed >= 1:
                try:
                    budget.enforce_limits()
                except BudgetExhaustedError as exc:
                    budget_exhausted_stop = True
                    logger.warning("Research budget hard limit reached, stopping loop", error=str(exc))
                    break

            budget.record_iteration()
            iteration = budget.iterations_completed
            state.current_iteration = iteration

            pending_counter_claims = [
                atomic_claims_by_id[ac_id]
                for ac_id, ob in atom_states_by_id.items()
                if ob.counterevidence_required and ob.counterevidence_status == ObligationStatus.PENDING
            ]
            pending_primary_claims = [
                atomic_claims_by_id[ac_id]
                for ac_id, ob in atom_states_by_id.items()
                if ob.primary_source_required and ob.primary_source_status == ObligationStatus.PENDING
            ]
            remaining_query_budget = max(0, max_claim_queries - budget.queries_consumed)

            # Formulate tagged queries (ac_id, query_str, kind) reserving mandatory obligation slots
            tagged_queries: list[tuple[UUID, str, str]] = []
            if iteration == 1:
                if budget.limits.max_iterations == 0:
                    # Single-pass FAST profile: run initial discovery + mandatory obligations in Pass 1
                    reserved_fast_counter = min(
                        len(pending_counter_claims), max(0, remaining_query_budget - 1)
                    )
                    initial_cap = max(1, remaining_query_budget - reserved_fast_counter)
                    initial_cap = min(len(atomic_claims), initial_cap)
                    init_qs = self.formulator.formulate_initial_queries(
                        atomic_claims, max_queries=initial_cap
                    )
                    tagged_queries.extend((ac_id, q, "INITIAL") for ac_id, q in init_qs)
                    used_after_init = {q.lower() for _, q, _ in tagged_queries}
                    rem_after_init = max(0, remaining_query_budget - len(tagged_queries))
                    if rem_after_init > 0 and pending_counter_claims:
                        c_qs = self.formulator.formulate_counterevidence_queries(
                            pending_counter_claims,
                            past_queries=[*executed_queries, *used_after_init],
                            max_queries=rem_after_init,
                        )
                        tagged_queries.extend((ac_id, q, "COUNTEREVIDENCE") for ac_id, q in c_qs)
                    rem_after_counter = max(0, remaining_query_budget - len(tagged_queries))
                    if rem_after_counter > 0 and pending_primary_claims:
                        used_so_far = {q.lower() for _, q, _ in tagged_queries}
                        p_qs = self.formulator.formulate_primary_source_queries(
                            pending_primary_claims,
                            past_queries=[*executed_queries, *used_so_far],
                            max_queries=rem_after_counter,
                        )
                        tagged_queries.extend((ac_id, q, "PRIMARY_SOURCE") for ac_id, q in p_qs)
                else:
                    reserved_mandatory = len(pending_counter_claims) + len(pending_primary_claims)
                    initial_cap = max(1, remaining_query_budget - reserved_mandatory)
                    init_qs = self.formulator.formulate_initial_queries(
                        atomic_claims, max_queries=min(len(atomic_claims), initial_cap)
                    )
                    tagged_queries.extend((ac_id, q, "INITIAL") for ac_id, q in init_qs)
            elif last_loop_decision and last_loop_decision.decision == ResearchLoopDecision.RESOLVE_CONFLICT:
                conflict_qs = self.formulator.formulate_conflict_resolution_queries(
                    conflicts=current_conflicts,
                    atomic_claims_by_id=atomic_claims_by_id,
                    past_queries=executed_queries,
                    max_queries=min(2, remaining_query_budget) if remaining_query_budget > 0 else 0,
                )
                tagged_queries.extend((ac_id, q, "CONFLICT") for ac_id, q in conflict_qs)
            elif last_loop_decision and last_loop_decision.decision == ResearchLoopDecision.SEARCH_CONTRADICTION:
                c_qs = self.formulator.formulate_counterevidence_queries(
                    atomic_claims=pending_counter_claims,
                    past_queries=executed_queries,
                    max_queries=min(len(pending_counter_claims), remaining_query_budget),
                )
                tagged_queries.extend((ac_id, q, "COUNTEREVIDENCE") for ac_id, q in c_qs)
            elif last_loop_decision and last_loop_decision.decision == ResearchLoopDecision.SEARCH_PRIMARY:
                p_qs = self.formulator.formulate_primary_source_queries(
                    atomic_claims=pending_primary_claims,
                    past_queries=executed_queries,
                    max_queries=min(len(pending_primary_claims), remaining_query_budget),
                )
                tagged_queries.extend((ac_id, q, "PRIMARY_SOURCE") for ac_id, q in p_qs)
            else:
                reserved_mandatory = len(pending_counter_claims) + len(pending_primary_claims)
                refine_cap = min(3, max(0, remaining_query_budget - reserved_mandatory))
                unresolved = [
                    atomic_claims_by_id[ac_id]
                    for ac_id, st in latest_evidence_states.items()
                    if st.coverage_score < 0.60
                ]
                ref_qs = (
                    self.formulator.formulate_refinement_queries(
                        unresolved_atomic_claims=unresolved or atomic_claims,
                        past_queries=executed_queries,
                        max_queries=refine_cap,
                    )
                    if refine_cap > 0
                    else []
                )
                tagged_queries.extend((ac_id, q, "REFINE") for ac_id, q in ref_qs)

            if not tagged_queries:
                break

            # Filter valid queries within budget without waiving blocked mandatory obligations
            dispatched_queries: list[tuple[UUID, str, str]] = []
            for ac_id, q_str, kind in tagged_queries:
                if budget.can_consume_queries(1) and budget.queries_consumed < max_claim_queries:
                    executed_queries.append(q_str)
                    budget.record_query(1)
                    dispatched_queries.append((ac_id, q_str, kind))
                else:
                    budget_exhausted_stop = True
                    ob = atom_states_by_id.get(ac_id)
                    if ob is not None:
                        if kind == "COUNTEREVIDENCE":
                            ob.counterevidence_status = ObligationStatus.BLOCKED_BY_BUDGET
                        elif kind == "PRIMARY_SOURCE":
                            ob.primary_source_status = ObligationStatus.BLOCKED_BY_BUDGET

            if not dispatched_queries:
                break

            valid_queries = [q_str for _, q_str, _ in dispatched_queries]

            yield {
                "stage": "SEARCHING",
                "message": f"Querying multi-source evidence: {', '.join(valid_queries[:2])}...",
                "queries": valid_queries,
            }

            # A. Concurrent Parallel Search Execution
            search_tasks = [
                self.search_manager.search(q, max_results=5) for q in valid_queries
            ]
            search_responses = await asyncio.gather(*search_tasks, return_exceptions=True)

            # Collect unique items across all queries and record obligation outcomes
            items_to_fetch = []
            for (ac_id, _q_str, kind), resp in zip(dispatched_queries, search_responses, strict=True):
                ob = atom_states_by_id.get(ac_id)
                if isinstance(resp, Exception) or resp is None or not hasattr(resp, "results"):
                    has_operational_failure = True
                    if ob is not None:
                        if kind == "COUNTEREVIDENCE":
                            ob.counterevidence_status = ObligationStatus.FAILED
                        elif kind == "PRIMARY_SOURCE":
                            ob.primary_source_status = ObligationStatus.FAILED
                        ob.error_reason = f"Search failed: {resp}"
                    continue

                prov_name = getattr(resp, "provider_name", "")
                if not prov_name.endswith("_cached") and prov_name not in (
                    "mock_search",
                    "benchmark_static",
                    "fixture_adversarial",
                    "fixture_holdout",
                    "replay_eval_search",
                ):
                    extra_calls = 1 + prov_name.count("+")
                    query_usd = extra_calls * get_settings().tavily_usd_per_search
                    res_id = budget.try_reserve(
                        queries=max(0, prov_name.count("+")),
                        estimated_usd=query_usd,
                        provider=prov_name,
                        kind="search_execution",
                    )
                    if res_id is not None:
                        budget.settle_reservation(res_id, actual_usd=query_usd)

                if ob is not None:
                    if kind == "COUNTEREVIDENCE":
                        ob.counterevidence_status = ObligationStatus.SATISFIED
                    elif kind == "PRIMARY_SOURCE":
                        ob.primary_source_status = ObligationStatus.SATISFIED

                for item in resp.results:
                    if item.url not in seen_urls:
                        seen_urls.add(item.url)
                        items_to_fetch.append(item)

            # B. Concurrent Parallel Document Fetching (Semaphore capped at 8)
            fetch_semaphore = asyncio.Semaphore(8)
            fetch_tasks = [
                self._fetch_single_doc(item, fetch_semaphore) for item in items_to_fetch
            ]
            fetch_results = await asyncio.gather(*fetch_tasks, return_exceptions=True)

            new_tokens = 0
            for fetch_res in fetch_results:
                if isinstance(fetch_res, tuple) and fetch_res is not None:
                    doc, passages = fetch_res
                    docs_by_id[doc.document_id] = doc
                    for p in passages:
                        if p.passage_id not in passages_by_id:
                            # Keep retrieved passage storage bounded without exhausting LLM allowance
                            if not budget.can_ingest_passage_tokens(new_tokens + p.token_count):
                                continue
                            new_tokens += p.token_count
                        passages_by_id[p.passage_id] = p

            yield {
                "stage": "RETRIEVING",
                "message": f"Extracted and segmented {len(passages_by_id)} evidence passages from authoritative web sources...",
            }
            yield {
                "stage": "INFERENCE",
                "message": "Evaluating evidence passages with NLI cross-encoders...",
            }

            # C. Concurrent Assessment Node: Evaluate all atomic claims concurrently
            all_passages = list(passages_by_id.values())
            budget.record_passage_tokens(new_tokens)
            eval_top_k = 5 if depth == ResearchDepth.FAST else (8 if depth == ResearchDepth.DEEP else 6)
            claim_types_set = {claim.primary_type, *claim.secondary_types}
            assessment_tasks = [
                self.evidence_engine.evaluate_atomic_claim_evidence(
                    atomic_claim=ac,
                    passages=all_passages,
                    documents_by_id=docs_by_id,
                    top_k=eval_top_k,
                    claim_complexity=claim.complexity,
                    claim_types=claim_types_set,
                    budget=budget,
                )
                for ac in atomic_claims
            ]
            eval_results = await asyncio.gather(*assessment_tasks, return_exceptions=True)

            current_conflicts = []
            for ac, eval_res in zip(atomic_claims, eval_results, strict=True):
                ob = atom_states_by_id[ac.atomic_claim_id]
                if isinstance(eval_res, Exception):
                    has_operational_failure = True
                    ob.execution_status = AtomExecutionStatus.FAILED
                    ob.error_reason = str(eval_res)
                    logger.error("Error evaluating atomic claim", error=str(eval_res))
                    continue
                if isinstance(eval_res, tuple) and len(eval_res) == 3:
                    ev_state, clusters, confs = eval_res
                    latest_evidence_states[ac.atomic_claim_id] = ev_state
                    latest_clusters_by_claim[ac.atomic_claim_id] = clusters
                    current_conflicts.extend(confs)
                    ob.execution_status = AtomExecutionStatus.COMPLETED
                else:
                    has_operational_failure = True
                    ob.execution_status = AtomExecutionStatus.FAILED

            state.unresolved_conflicts = current_conflicts
            state.provenance_clusters = [
                cl for cls in latest_clusters_by_claim.values() for cl in cls
            ]

            # Controller Decision Node
            loop_decision = self.controller.evaluate_loop_state(
                evidence_states=list(latest_evidence_states.values()),
                conflicts=current_conflicts,
                budget_tracker=budget,
                atom_obligations=atom_states_by_id,
            )
            last_loop_decision = loop_decision

            logger.info(
                "Orchestrator loop decision",
                iteration=iteration,
                decision=loop_decision.decision.value,
                rationale=loop_decision.rationale,
            )

            if loop_decision.decision == ResearchLoopDecision.TERMINATE:
                break

        # Mark any remaining pending mandatory obligations as BLOCKED_BY_BUDGET (never waived)
        for ob in atom_states_by_id.values():
            if ob.counterevidence_required and ob.counterevidence_status == ObligationStatus.PENDING:
                ob.counterevidence_status = ObligationStatus.BLOCKED_BY_BUDGET
            if ob.primary_source_required and ob.primary_source_status == ObligationStatus.PENDING:
                ob.primary_source_status = ObligationStatus.BLOCKED_BY_BUDGET

        state.unresolved_obligations_count = sum(
            1 for ob in atom_states_by_id.values() if not ob.all_mandatory_satisfied
        )
        state.failed_atoms_count = sum(
            1 for ob in atom_states_by_id.values() if ob.execution_status == AtomExecutionStatus.FAILED
        )

        all_evidence: list[Evidence] = [
            ev
            for st in latest_evidence_states.values()
            for ev in (st.supporting_evidence + st.contradicting_evidence)
        ]

        # 3. Synthesis Node: Compute final parent verdict
        state.status = ResearchStateStatus.VERDICT
        yield {
            "stage": "SYNTHESIZING",
            "message": "Calibrating truthfulness confidence & synthesizing epistemic verdict...",
        }
        atomic_evaluations: list[tuple[AtomicClaim, AtomicClaimVerdict]] = []
        eval_confidences = []

        for ac in atomic_claims:
            ev_state_item = latest_evidence_states.get(ac.atomic_claim_id)
            ob = atom_states_by_id[ac.atomic_claim_id]
            if ev_state_item is not None and ob.all_mandatory_satisfied:
                atomic_eval = self.atomic_evaluator.evaluate_atomic_claim(ev_state_item)
                atomic_evaluations.append((ac, atomic_eval.verdict))
                eval_confidences.append(atomic_eval.confidence)
            else:
                atomic_evaluations.append((ac, AtomicClaimVerdict.INSUFFICIENT))
                eval_confidences.append(0.30)

        adjudication_unavailable = any(
            st.adjudication_required_but_unavailable for st in latest_evidence_states.values()
        )
        blocked_by_budget = budget_exhausted_stop or any(
            ob.counterevidence_status == ObligationStatus.BLOCKED_BY_BUDGET
            or (
                ob.primary_source_required
                and ob.primary_source_status == ObligationStatus.BLOCKED_BY_BUDGET
            )
            for ob in atom_states_by_id.values()
        )
        if has_operational_failure or state.failed_atoms_count > 0:
            preliminary_abstention: str | None = ResearchStopReason.OPERATIONAL_FAILURE.value
        elif adjudication_unavailable:
            preliminary_abstention = ResearchStopReason.ADJUDICATION_UNAVAILABLE.value
        elif blocked_by_budget and state.unresolved_obligations_count > 0:
            preliminary_abstention = ResearchStopReason.BUDGET_EXHAUSTED.value
        else:
            preliminary_abstention = None

        has_affirmative_support = any(
            e.passage_origin == PassageOrigin.FULL_TEXT_EXTRACT and e.source_quality_score >= 0.45
            for st in latest_evidence_states.values()
            for e in st.supporting_evidence
        )

        agg_result = self.aggregator.aggregate_verdicts(
            atomic_evaluations=atomic_evaluations,
            claim_verifiability=claim.verifiability,
            docs_retrieved=len(docs_by_id),
            logical_operator=claim.logical_operator,
            decomposition_truncated=claim.decomposition_truncated,
            stop_reason_override=preliminary_abstention,
            has_affirmative_support=has_affirmative_support,
        )

        suff_result = calculate_evidence_sufficiency(
            all_evidence,
            claim_types={claim.primary_type, *claim.secondary_types},
            has_conflict=bool(current_conflicts),
        )
        if not suff_result.is_sufficient and suff_result.rejection_reasons:
            logger.info(
                "evidence_sufficiency_gate_rejected",
                claim_id=str(claim.claim_id),
                sufficiency_score=suff_result.sufficiency_score,
                rejection_reasons=list(suff_result.rejection_reasons),
            )
        if (
            agg_result.internal_verdict in (InternalVerdict.SUPPORTED, InternalVerdict.REFUTED)
            and not suff_result.is_sufficient
        ):
            agg_result = ParentAggregationResult(
                internal_verdict=InternalVerdict.INSUFFICIENT_EVIDENCE,
                public_label=PublicVerdict.UNVERIFIED,
                framing_concerns=agg_result.framing_concerns,
                rationale=f"Evidence sufficiency gate blocked definitive verdict: {suff_result.reason}",
            )

        # Dynamic raw confidence based on atomic evaluations
        raw_conf = sum(eval_confidences) / len(eval_confidences) if eval_confidences else 0.50

        avg_source_quality = (
            sum(e.source_quality_score for e in all_evidence) / len(all_evidence)
            if all_evidence
            else 0.65
        )
        has_temporal_discrepancy = any(
            not st.temporal_validity for st in latest_evidence_states.values()
        )
        reported_sufficiency = suff_result.sufficiency_score
        sufficiency_applicable = True
        abstention_cert: float | None = None

        if agg_result.internal_verdict == InternalVerdict.UNVERIFIABLE:
            calibrated_conf = self.calibrator.calibrate_unverifiable()
            abstention_cert = calibrated_conf
            reported_sufficiency = 0.0
            sufficiency_applicable = False
        elif agg_result.internal_verdict == InternalVerdict.INSUFFICIENT_EVIDENCE:
            raw_uncertainty = 1.0 - min(0.90, max(eval_confidences, default=0.30))
            calibrated_conf, abstention_cert = self.calibrator.calibrate_abstention(
                evidence_sufficiency=suff_result.sufficiency_score,
                raw_uncertainty=raw_uncertainty,
                has_operational_failure=has_operational_failure or state.failed_atoms_count > 0,
            )
        else:
            calibrated_conf = self.calibrator.calibrate(
                raw_confidence=raw_conf,
                sufficiency_score=suff_result.sufficiency_score,
                has_temporal_discrepancy=has_temporal_discrepancy,
                has_unresolved_conflict=len(current_conflicts) > 0,
                source_quality_score=avg_source_quality,
            )

        citations = self.explainer.build_citations(
            evidence_items=all_evidence,
            passages_by_id=passages_by_id,
            documents_by_id=docs_by_id,
            max_citations=5,
        )

        summary = self.explainer.generate_summary(
            claim_text=claim.normalized_text,
            verdict=agg_result.internal_verdict,
            citations=citations,
            rationale=agg_result.rationale,
        )

        supporting_ids = [e.evidence_id for e in all_evidence if "SUPPORT" in e.relationship.value]
        contradicting_ids = [
            e.evidence_id for e in all_evidence if "CONTRADICT" in e.relationship.value
        ]

        adjudication_unavailable = any(
            st.adjudication_required_but_unavailable for st in latest_evidence_states.values()
        )
        blocked_by_budget = budget_exhausted_stop or any(
            ob.counterevidence_status == ObligationStatus.BLOCKED_BY_BUDGET
            or (
                ob.primary_source_required
                and ob.primary_source_status == ObligationStatus.BLOCKED_BY_BUDGET
            )
            for ob in atom_states_by_id.values()
        )
        if has_operational_failure or state.failed_atoms_count > 0:
            computed_stop_reason = ResearchStopReason.OPERATIONAL_FAILURE
        elif adjudication_unavailable:
            computed_stop_reason = ResearchStopReason.ADJUDICATION_UNAVAILABLE
        elif blocked_by_budget and state.unresolved_obligations_count > 0:
            computed_stop_reason = ResearchStopReason.BUDGET_EXHAUSTED
        elif suff_result.is_sufficient and state.unresolved_obligations_count == 0:
            computed_stop_reason = ResearchStopReason.SUFFICIENT_EVIDENCE
        else:
            computed_stop_reason = ResearchStopReason.EVALUATION_COMPLETE

        state.stop_reason = computed_stop_reason
        state.budget_consumed = BudgetConsumption(
            iterations_used=budget.iterations_completed,
            search_queries_used=budget.queries_consumed,
            documents_fetched=len(docs_by_id),
            llm_tokens_used=budget.tokens_consumed,
            passage_tokens_used=budget.passage_tokens_consumed,
            local_tokens_used=budget.local_tokens_consumed,
            elapsed_seconds=round(budget.elapsed_seconds, 3),
            estimated_cost_usd=Decimal(str(round(budget.total_effective_usd, 6))),
        )

        final_verdict = VerdictDecision(
            verdict=agg_result.internal_verdict,
            public_label=agg_result.public_label,
            framing_concerns=agg_result.framing_concerns,
            confidence=calibrated_conf,
            evidence_sufficiency=reported_sufficiency,
            sufficiency_applicable=sufficiency_applicable,
            abstention_confidence=abstention_cert,
            confidence_target=self.calibrator.confidence_target,
            calibration_version=self.calibrator.calibration_version,
            stop_reason=computed_stop_reason.value,
            summary_text=summary,
            citations=citations,
            supporting_evidence_ids=supporting_ids,
            contradicting_evidence_ids=contradicting_ids,
            unresolved_atomic_claim_ids=[
                ac.atomic_claim_id
                for ac, v in atomic_evaluations
                if v in (AtomicClaimVerdict.INSUFFICIENT, AtomicClaimVerdict.CONFLICTED)
            ],
        )

        state.status = ResearchStateStatus.COMPLETED
        yield {"stage": "COMPLETED", "decision": final_verdict, "state": state}

    async def execute_research(
        self,
        claim_text: str,
        depth: ResearchDepth = ResearchDepth.STANDARD,
        request_id: UUID | None = None,
    ) -> tuple[VerdictDecision, ResearchState]:
        """Run the full adaptive research graph for a given claim proposition."""
        async for event in self.execute_research_stream(
            claim_text=claim_text, depth=depth, request_id=request_id
        ):
            if event["stage"] == "COMPLETED":
                return event["decision"], event["state"]
        raise RuntimeError("Research stream finished without completion event.")

    execute_verification = execute_research
