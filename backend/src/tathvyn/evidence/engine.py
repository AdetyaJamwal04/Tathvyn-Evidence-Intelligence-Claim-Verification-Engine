"""Evidence Assessment Engine and Epistemic State Aggregator.

Coordinates passage reranking, NLI stance scoring, numerical/temporal validation,
provenance clustering, and conflict detection into an EvidenceState object.
"""

import re
from uuid import UUID

from tathvyn.common.enums import EvidenceRelationship
from tathvyn.common.logging import get_logger
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.conflict import Conflict
from tathvyn.common.models.evidence import Evidence, EvidenceState
from tathvyn.common.models.provenance import ProvenanceGroup
from tathvyn.common.models.source import Document, Passage
from tathvyn.evidence.conflict_detector import ConflictDetector
from tathvyn.evidence.provenance import (
    ProvenanceClusterer,
    _extract_domain,
    is_low_authority_domain,
)
from tathvyn.evidence.validators.numerical_validator import validate_numerical_consistency
from tathvyn.evidence.validators.temporal_validator import validate_temporal_alignment
from tathvyn.models.embedding import BGEEmbeddingModel
from tathvyn.models.interfaces import EmbeddingModel, NLIModel, RerankerModel
from tathvyn.models.nli import DeBERTaNLIModel
from tathvyn.models.reranker import BGERerankerModel
from tathvyn.retrieval.fusion import fuse_passages_hybrid_rrf

# Domain-authority quality score mapping
_DOMAIN_QUALITY_MAP: dict[str, float] = {
    # Tier 1: Official government & institutional sources
    "isro.gov.in": 0.97,
    "nasa.gov": 0.97,
    "jpl.nasa.gov": 0.97,
    "esa.int": 0.95,
    "pib.gov.in": 0.95,
    "rbi.org.in": 0.95,
    "sansad.in": 0.93,
    "whitehouse.gov": 0.95,
    "federalreserve.gov": 0.95,
    "who.int": 0.95,
    "cdc.gov": 0.95,
    "fda.gov": 0.93,
    "nih.gov": 0.95,
    ".gov": 0.92,
    ".gov.in": 0.92,
    "cnsa.gov.cn": 0.90,
    # Tier 2: Authoritative news & research
    "reuters.com": 0.88,
    "bbc.com": 0.87,
    "bbc.co.uk": 0.87,
    "apnews.com": 0.88,
    "thehindu.com": 0.85,
    "ndtv.com": 0.82,
    "hindustantimes.com": 0.81,
    "indianexpress.com": 0.83,
    "timesofindia.indiatimes.com": 0.81,
    "nature.com": 0.92,
    "science.org": 0.92,
    "pubmed.ncbi.nlm.nih.gov": 0.93,
    "arxiv.org": 0.85,
    "scholar.google.com": 0.83,
    "wikipedia.org": 0.72,
}


def _get_source_quality_score(doc: Document | None) -> float:
    """Derive a quality score [0.72, 0.97] from the document's domain."""
    if doc is None:
        return 0.75
    url = getattr(doc, "canonical_url", None) or getattr(doc, "url", "") or ""
    domain = _extract_domain(url).split(":")[0]
    if domain == "unknown":
        return 0.75
    if is_low_authority_domain(url):
        return 0.30
    # Exact match
    if domain in _DOMAIN_QUALITY_MAP:
        return _DOMAIN_QUALITY_MAP[domain]
    # Suffix match (e.g. any .gov or .gov.in)
    for suffix, score in _DOMAIN_QUALITY_MAP.items():
        if suffix.startswith(".") and domain.endswith(suffix):
            return score
    return 0.75  # Default for unrecognized sources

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
    ) -> None:
        self.reranker = reranker or BGERerankerModel()
        self.nli_model = nli_model or DeBERTaNLIModel()
        self.embedding_model = embedding_model or BGEEmbeddingModel()
        self.provenance_clusterer = ProvenanceClusterer()
        self.conflict_detector = ConflictDetector()

    async def evaluate_atomic_claim_evidence(
        self,
        atomic_claim: AtomicClaim,
        passages: list[Passage],
        documents_by_id: dict[UUID, Document],
        top_k: int = 5,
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
        stances = await self.nli_model.predict_batch(pairs)

        for item, stance in zip(reranked_items, stances, strict=False):
            p_uuid = UUID(item.passage_id)
            passage = passages_by_id[p_uuid]
            doc = documents_by_id.get(passage.document_id)

            # Numerical & Temporal Deterministic Validation
            num_val = validate_numerical_consistency(atomic_claim.text, passage.text)
            temp_val = validate_temporal_alignment(
                claim_text=atomic_claim.text,
                evidence_text=passage.text,
                evidence_published_year=doc.published_at.year if doc and doc.published_at else None,
            )

            # Entity/topic relevance gate: ignore generic words so off-topic passages cannot contradict
            relationship = stance.relationship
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

            entailment_prob = stance.entailment_prob
            contradiction_prob = stance.contradiction_prob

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
                        relationship == EvidenceRelationship.NEUTRAL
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
                source_quality_score=_get_source_quality_score(doc),
                independence_score=1.0,
                temporal_validity_status=temp_val.status,
                numerical_validation_status=num_val.validation_status,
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
