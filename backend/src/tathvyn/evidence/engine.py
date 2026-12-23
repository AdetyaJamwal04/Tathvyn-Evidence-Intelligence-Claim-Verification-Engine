"""Evidence Assessment Engine and Epistemic State Aggregator.

Coordinates passage reranking, NLI stance scoring, numerical/temporal validation,
provenance clustering, and conflict detection into an EvidenceState object.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any
from uuid import UUID

from tathvyn.common.enums import ClaimComplexity, ClaimType, EvidenceRelationship
from tathvyn.common.logging import get_logger
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.conflict import Conflict
from tathvyn.common.models.evidence import Evidence, EvidenceState
from tathvyn.common.models.provenance import ProvenanceGroup
from tathvyn.common.models.source import Document, Passage
from tathvyn.evidence.adjudicator import (
    AdjudicationStatus,
    GeminiEvidenceAdjudicator,
)
from tathvyn.evidence.conflict_detector import ConflictDetector
from tathvyn.evidence.provenance import (
    ProvenanceClusterer,
    evaluate_source_authority,
)
from tathvyn.evidence.risk_router import CandidateForRouting, RiskRouter
from tathvyn.evidence.validators.numerical_validator import validate_numerical_consistency
from tathvyn.evidence.validators.temporal_validator import validate_temporal_alignment
from tathvyn.models.embedding import BGEEmbeddingModel
from tathvyn.models.interfaces import EmbeddingModel, NLIModel, RerankerModel, StanceScoreResult
from tathvyn.models.nli import DeBERTaNLIModel
from tathvyn.models.reranker import BGERerankerModel
from tathvyn.retrieval.fusion import fuse_passages_hybrid_rrf

if TYPE_CHECKING:
    from tathvyn.orchestration.budget import BudgetTracker


def _get_source_quality_score(doc: Document | None, claim_text: str = "") -> float:
    """Derive claim-relative quality score from the unified source authority evaluator."""
    if doc is None:
        return 0.50
    url = getattr(doc, "canonical_url", None) or getattr(doc, "url", "") or ""
    return evaluate_source_authority(url=url, claim_text=claim_text).quality_score

logger = get_logger("evidence_engine")

_LOCATED_CLAIM_RE = re.compile(
    r"^(.+?)\s+(?:is|are|was|were)\s+(?:located|situated)\s+in\s+([A-Z][A-Za-z0-9\s,'-]+)\.?$",
    re.IGNORECASE,
)
_LOCATED_PASSAGE_RE = re.compile(r"\b(?:located|situated)\s+in\s+([A-Z][A-Za-z\s'-]{1,40})")
_MCQ_OPTION_RE = re.compile(r"(?:^|\s)[A-Da-d]\)\s+\S+")
_LOCATION_STOPWORDS = {"the", "and", "city", "town", "country", "state"}


def _has_location_contradiction(claim_text: str, passage_text: str) -> bool:
    """Detect when a 'Subject is located in X' claim conflicts with 'Subject ... located in Y'."""
    claim_match = _LOCATED_CLAIM_RE.match(claim_text.strip())
    if not claim_match:
        return False
    subject_tokens = {
        w
        for w in re.findall(r"\b[a-z]{3,}\b", claim_match.group(1).lower())
        if w not in _LOCATION_STOPWORDS
    }
    claimed_places = {
        w
        for w in re.findall(r"\b[a-z]{3,}\b", claim_match.group(2).lower())
        if w not in _LOCATION_STOPWORDS
    }
    if not subject_tokens or not claimed_places:
        return False

    for m in _LOCATED_PASSAGE_RE.finditer(passage_text):
        prefix = passage_text[max(0, m.start() - 80) : m.start()].lower()
        if not any(tok in prefix for tok in subject_tokens):
            continue
        actual_places = {
            w
            for w in re.findall(r"\b[a-z]{3,}\b", m.group(1).lower())
            if w not in _LOCATION_STOPWORDS
        }
        if actual_places and claimed_places.isdisjoint(actual_places):
            return True
    return False


class EvidenceAssessmentEngine:
    """Orchestrates end-to-end evidence evaluation for atomic propositions."""

    def __init__(
        self,
        reranker: RerankerModel | None = None,
        nli_model: NLIModel | None = None,
        embedding_model: EmbeddingModel | None = None,
        adjudicator: GeminiEvidenceAdjudicator | None = None,
        risk_router: RiskRouter | None = None,
    ) -> None:
        self.reranker = reranker or BGERerankerModel()
        self.nli_model = nli_model or DeBERTaNLIModel()
        self.embedding_model = embedding_model or BGEEmbeddingModel()
        self.adjudicator = adjudicator or GeminiEvidenceAdjudicator()
        self.risk_router = risk_router or RiskRouter()
        self.provenance_clusterer = ProvenanceClusterer()
        self.conflict_detector = ConflictDetector()

    async def evaluate_atomic_claim_evidence(
        self,
        atomic_claim: AtomicClaim,
        passages: list[Passage],
        documents_by_id: dict[UUID, Document],
        top_k: int = 5,
        claim_complexity: ClaimComplexity = ClaimComplexity.MODERATE,
        claim_types: set[ClaimType] | None = None,
        budget: BudgetTracker | None = None,
    ) -> tuple[EvidenceState, list[ProvenanceGroup], list[Conflict]]:
        """Evaluate raw candidate passages against an atomic claim proposition.

        Args:
            atomic_claim: The proposition being assessed.
            passages: Candidate passages retrieved from search.
            documents_by_id: Map of document_id to Document object.
            top_k: Max passages to evaluate with expensive NLI inference.

        Returns:
            tuple: (EvidenceState, list[ProvenanceGroup], list[Conflict])
        """
        if not passages:
            empty_state = EvidenceState(
                atomic_claim_id=atomic_claim.atomic_claim_id,
                supporting_evidence=[],
                contradicting_evidence=[],
                context_evidence=[],
                coverage_score=0.0,
                temporal_validity=True,
                unresolved_conflict=False,
            )
            return empty_state, [], []

        # 1. Hybrid BM25 + Dense Embedding RRF candidate selection before CrossEncoder reranking
        candidate_passages = passages
        if len(passages) > 6:
            candidate_passages = await fuse_passages_hybrid_rrf(
                query=atomic_claim.text,
                passages=passages,
                embedding_model=self.embedding_model,
                top_n=max(24, top_k * 3),
            )
        passages_by_id = {p.passage_id: p for p in candidate_passages}

        passage_tuples = [(str(p.passage_id), p.text) for p in candidate_passages]
        reranked_items = await self.reranker.rerank(
            query=atomic_claim.text,
            passages=passage_tuples,
            top_k=top_k,
        )

        evidence_items: list[Evidence] = []

        # 2. Batch NLI Stance Prediction for all reranked passages
        pairs = [
            (passages_by_id[UUID(item.passage_id)].text, atomic_claim.text)
            for item in reranked_items
        ]
        if budget is not None and pairs:
            budget.record_local_tokens(
                sum(len(p_txt.split()) + len(c_txt.split()) for p_txt, c_txt in pairs)
            )
        stances = await self.nli_model.predict_batch(pairs)

        # Precompute symbolic constraints and route risky/high-relevance batches
        precomputed: list[tuple[Any, Passage, Document | None, StanceScoreResult, Any, Any, str]] = []
        routing_candidates: list[CandidateForRouting] = []
        adj_input: list[tuple[Passage, Document | None, StanceScoreResult, str]] = []

        for item, stance in zip(reranked_items, stances, strict=False):
            p_uuid = UUID(item.passage_id)
            passage = passages_by_id[p_uuid]
            doc = documents_by_id.get(passage.document_id)
            num_val = validate_numerical_consistency(atomic_claim.text, passage.text)
            temp_val = validate_temporal_alignment(
                claim_text=atomic_claim.text,
                evidence_text=passage.text,
                evidence_published_year=doc.published_at.year if doc and doc.published_at else None,
            )
            sym_hint = f"num={num_val.validation_status}(bound={num_val.is_entity_metric_bound}),temp={temp_val.status}(superseded={temp_val.superseded})"
            precomputed.append((item, passage, doc, stance, num_val, temp_val, sym_hint))
            routing_candidates.append(
                CandidateForRouting(
                    passage=passage,
                    stance=stance,
                    relevance_score=max(0.0, min(1.0, float(item.relevance_score))),
                    numerical_status=num_val.validation_status,
                    temporal_status=temp_val.status,
                )
            )
            adj_input.append((passage, doc, stance, sym_hint))

        routing_decision = self.risk_router.assess(
            atomic_claim=atomic_claim,
            candidates=routing_candidates,
            claim_complexity=claim_complexity,
            claim_types=claim_types,
        )

        adjudication_status = AdjudicationStatus.SKIPPED_LOW_RISK
        adjudication_required_but_unavailable = False
        adjudications_by_pid = {}
        if routing_decision.needs_adjudication:
            adj_result = await self.adjudicator.adjudicate_batch(
                atomic_claim=atomic_claim,
                candidates=adj_input,
                budget=budget,
            )
            adjudication_status = adj_result.status
            if adj_result.status == AdjudicationStatus.ADJUDICATED:
                adjudications_by_pid = adj_result.judgments_by_passage_id
            else:
                adjudication_required_but_unavailable = True
                logger.warning(
                    "adjudication_unavailable_excluding_unadjudicated_evidence",
                    atomic_claim_id=str(atomic_claim.atomic_claim_id),
                    status=adj_result.status.value,
                    reason=adj_result.reason,
                )

        for item, passage, doc, stance, num_val, temp_val, _ in precomputed:
            entailment_prob = stance.entailment_prob
            contradiction_prob = stance.contradiction_prob
            relationship = stance.relationship
            adjudicated_flag = False
            cited_quote: str | None = None

            if routing_decision.needs_adjudication:
                if adjudication_required_but_unavailable or passage.passage_id not in adjudications_by_pid:
                    # Amendment 3: Exclude ALL unadjudicated evidence from definitive scoring
                    relationship = EvidenceRelationship.NEUTRAL
                    entailment_prob = 0.0
                    contradiction_prob = 0.0
                else:
                    judged = adjudications_by_pid[passage.passage_id]
                    relationship = judged.relationship
                    adjudicated_flag = True
                    cited_quote = judged.cited_quote or None
                    if relationship in (
                        EvidenceRelationship.SUPPORTS,
                        EvidenceRelationship.PARTIALLY_SUPPORTS,
                    ):
                        entailment_prob = max(entailment_prob, 0.85)
                        contradiction_prob = min(contradiction_prob, 0.05)
                    elif relationship in (
                        EvidenceRelationship.CONTRADICTS,
                        EvidenceRelationship.PARTIALLY_CONTRADICTS,
                    ):
                        contradiction_prob = max(contradiction_prob, 0.85)
                        entailment_prob = min(entailment_prob, 0.05)
                    else:
                        entailment_prob = min(entailment_prob, 0.25)
                        contradiction_prob = min(contradiction_prob, 0.25)

            # Entity/topic relevance gate: ignore generic words so off-topic passages cannot contradict
            topic_terms = [w.lower() for w in atomic_claim.entities if len(w) >= 3]
            if not topic_terms:
                topic_terms = [
                    w.lower()
                    for w in re.findall(r"\b[a-zA-Z]{4,}\b", atomic_claim.text)
                    if w.lower()
                    not in (
                        "that",
                        "this",
                        "with",
                        "were",
                        "been",
                        "from",
                        "most",
                        "among",
                        "have",
                        "will",
                        "they",
                        "their",
                        "what",
                        "when",
                        "where",
                        "which",
                        "about",
                        "many",
                        "world",
                    )
                ]
            passage_lower = passage.text.lower()
            mentions_core_topic = not topic_terms or any(kw in passage_lower for kw in topic_terms)
            if relationship in (EvidenceRelationship.CONTRADICTS, EvidenceRelationship.PARTIALLY_CONTRADICTS) and not mentions_core_topic:
                relationship = EvidenceRelationship.NEUTRAL

            # Downgrade multi-option trivia/MCQ or pipe-table snippets so distractor cells cannot corroborate claims
            if (
                relationship in (EvidenceRelationship.SUPPORTS, EvidenceRelationship.PARTIALLY_SUPPORTS)
                and (len(_MCQ_OPTION_RE.findall(passage.text)) >= 2 or passage.text.count("|") >= 4)
            ):
                relationship = EvidenceRelationship.NEUTRAL
                entailment_prob = min(entailment_prob, 0.25)

            # Downgrade relation-swapped location contradictions ("X located in Rome" vs "X located in France")
            if (
                relationship in (EvidenceRelationship.SUPPORTS, EvidenceRelationship.PARTIALLY_SUPPORTS)
                and _has_location_contradiction(atomic_claim.text, passage.text)
            ):
                relationship = EvidenceRelationship.CONTRADICTS
                contradiction_prob = max(0.88, entailment_prob)
                entailment_prob = 0.05

            # Downgrade support when passage has UNIT_MISMATCH or temporal discrepancy
            if (
                relationship in (EvidenceRelationship.SUPPORTS, EvidenceRelationship.PARTIALLY_SUPPORTS)
                and temp_val.status in ("TEMPORAL_DISCREPANCY", "NO_EVIDENCE_TIMESTAMP")
                and not temp_val.is_temporally_valid
            ):
                if temp_val.status == "TEMPORAL_DISCREPANCY" and (temp_val.evidence_years or temp_val.superseded) and mentions_core_topic:
                    relationship = EvidenceRelationship.CONTRADICTS
                    contradiction_prob = max(0.80, entailment_prob)
                    entailment_prob = 0.05
                else:
                    # Missing/ambiguous timestamp downgrades support to NEUTRAL (never contradicts)
                    relationship = EvidenceRelationship.NEUTRAL
                    entailment_prob = min(entailment_prob, 0.25)

            # Enforce bound numerical mismatches; UNIT_MISMATCH/missing only blocks SUPPORTS (never implies contradiction)
            if not num_val.is_compatible:
                if num_val.validation_status == "UNIT_MISMATCH":
                    if relationship in (
                        EvidenceRelationship.SUPPORTS,
                        EvidenceRelationship.PARTIALLY_SUPPORTS,
                    ):
                        relationship = EvidenceRelationship.NEUTRAL
                        entailment_prob = min(entailment_prob, 0.25)
                elif num_val.validation_status == "NUMERICAL_MISMATCH" and num_val.is_entity_metric_bound:
                    if relationship in (
                        EvidenceRelationship.SUPPORTS,
                        EvidenceRelationship.PARTIALLY_SUPPORTS,
                    ):
                        relationship = EvidenceRelationship.CONTRADICTS
                        contradiction_prob = max(0.82, entailment_prob)
                        entailment_prob = 0.05
                    elif (
                        not adjudication_required_but_unavailable
                        and relationship == EvidenceRelationship.NEUTRAL
                        and num_val.discrepancy_ratio >= 0.50
                        and mentions_core_topic
                        and float(item.relevance_score) >= 0.30
                    ):
                        claim_terms = {
                            w
                            for w in re.findall(r"\b[a-z]{4,}\b", atomic_claim.text.lower())
                            if w not in ("that", "this", "with", "were", "been", "from", "have", "will")
                        }
                        if sum(1 for t in claim_terms if t in passage_lower) >= 2:
                            relationship = EvidenceRelationship.CONTRADICTS
                            contradiction_prob = max(0.80, contradiction_prob)
                elif num_val.validation_status in ("NUMERICAL_MISMATCH", "NO_EVIDENCE_NUMBERS") and relationship in (
                    EvidenceRelationship.SUPPORTS,
                    EvidenceRelationship.PARTIALLY_SUPPORTS,
                ):
                    relationship = EvidenceRelationship.NEUTRAL
                    entailment_prob = min(entailment_prob, 0.30)

            ev = Evidence(
                atomic_claim_id=atomic_claim.atomic_claim_id,
                passage_id=passage.passage_id,
                passage_origin=passage.origin,
                relationship=relationship,
                relevance_score=max(0.0, min(1.0, float(item.relevance_score))),
                entailment_score=entailment_prob,
                contradiction_score=contradiction_prob,
                source_quality_score=_get_source_quality_score(doc, atomic_claim.text),
                independence_score=1.0,
                temporal_validity_status=temp_val.status,
                numerical_validation_status=num_val.validation_status,
                adjudicated=adjudicated_flag,
                cited_quote=cited_quote,
            )
            evidence_items.append(ev)

        # 3. Provenance Clustering & Epistemic Independence Scoring
        clusters, updated_evidence = self.provenance_clusterer.cluster_evidence(
            evidence_items=evidence_items,
            passages_by_id=passages_by_id,
            documents_by_id=documents_by_id,
        )

        # 4. Conflict Detection
        conflicts = self.conflict_detector.detect_conflicts(
            atomic_claim_id=atomic_claim.atomic_claim_id,
            evidence_items=updated_evidence,
        )

        # 5. Build Aggregated EvidenceState
        supporting = [
            e
            for e in updated_evidence
            if e.relationship
            in (EvidenceRelationship.SUPPORTS, EvidenceRelationship.PARTIALLY_SUPPORTS)
        ]
        contradicting = [
            e
            for e in updated_evidence
            if e.relationship
            in (EvidenceRelationship.CONTRADICTS, EvidenceRelationship.PARTIALLY_CONTRADICTS)
        ]
        context = [
            e
            for e in updated_evidence
            if e.relationship
            not in (
                EvidenceRelationship.SUPPORTS,
                EvidenceRelationship.PARTIALLY_SUPPORTS,
                EvidenceRelationship.CONTRADICTS,
                EvidenceRelationship.PARTIALLY_CONTRADICTS,
            )
        ]

        # Calculate coverage score weighted by independence (including topic-relevant context evidence)
        total_ind_support = sum(e.independence_score * e.relevance_score for e in supporting)
        total_ind_contra = sum(e.independence_score * e.relevance_score for e in contradicting)
        total_ind_context = sum(e.independence_score * e.relevance_score for e in context)
        coverage = min(1.0, (total_ind_support + total_ind_contra + 0.40 * total_ind_context) / 2.0)

        evidence_state = EvidenceState(
            atomic_claim_id=atomic_claim.atomic_claim_id,
            supporting_evidence=supporting,
            contradicting_evidence=contradicting,
            context_evidence=context,
            coverage_score=round(coverage, 4),
            temporal_validity=all(
                e.temporal_validity_status != "TEMPORAL_DISCREPANCY" for e in updated_evidence
            ),
            unresolved_conflict=len(conflicts) > 0,
            adjudication_status=adjudication_status.value,
            adjudication_required_but_unavailable=adjudication_required_but_unavailable,
        )

        logger.info(
            "Evaluated atomic claim evidence",
            atomic_claim_id=str(atomic_claim.atomic_claim_id),
            supporting_count=len(supporting),
            contradicting_count=len(contradicting),
            conflicts_count=len(conflicts),
            coverage=coverage,
        )

        return evidence_state, clusters, conflicts
