"""Grounded Explanation Generator and Citation Builder.

Assembles verifiable human-readable summaries and structured Citation objects
with deduplication-before-capping, balanced direction interleaving, and
exact evidence span verification.
"""

from __future__ import annotations

import hashlib
from urllib.parse import urlparse
from uuid import UUID

from tathvyn.common.enums import (
    CitationAssessmentStatus,
    EvidenceRelationship,
    InternalVerdict,
    PassageOrigin,
)
from tathvyn.common.models.evidence import Evidence
from tathvyn.common.models.source import Document, Passage
from tathvyn.common.models.verdict import Citation
from tathvyn.evidence.provenance import evaluate_source_authority

_SUPPORT_RELS = frozenset({EvidenceRelationship.SUPPORTS, EvidenceRelationship.PARTIALLY_SUPPORTS})
_CONTRADICT_RELS = frozenset({
    EvidenceRelationship.CONTRADICTS,
    EvidenceRelationship.PARTIALLY_CONTRADICTS,
})


def _normalize_ws(text: str) -> str:
    return " ".join(text.split())


def _extract_domain(raw_url: str) -> str:
    host = urlparse(raw_url).hostname or ""
    return host.removeprefix("www.") or "source.org"


class GroundedExplanationBuilder:
    """Constructs grounded summaries and balanced, span-verified citations."""

    def _resolve_span(self, ev: Evidence, passage_text: str) -> tuple[str, bool]:
        """Verify cited_quote against passage_text after whitespace normalization."""
        raw_quote = (ev.cited_quote or "").strip()
        if not raw_quote:
            return passage_text, True
        if _normalize_ws(raw_quote).lower() in _normalize_ws(passage_text).lower():
            return raw_quote, True
        return passage_text, False

    def build_citations(
        self,
        evidence_items: list[Evidence],
        passages_by_id: dict[UUID, Passage],
        documents_by_id: dict[UUID, Document],
        max_citations: int = 5,
    ) -> list[Citation]:
        """Build balanced, deduplicated citations preserving contradicting evidence."""
        seen_keys: set[tuple[str, str]] = set()
        support_pool: list[tuple[Evidence, Passage, Document | None, str, str]] = []
        contradict_pool: list[tuple[Evidence, Passage, Document | None, str, str]] = []
        other_pool: list[tuple[Evidence, Passage, Document | None, str, str]] = []

        ranked_items = sorted(
            evidence_items,
            key=lambda e: (e.source_quality_score * e.relevance_score, e.relevance_score),
            reverse=True,
        )

        for ev in ranked_items:
            passage = passages_by_id.get(ev.passage_id)
            if not passage:
                continue
            doc = documents_by_id.get(passage.document_id)
            url = doc.url if doc else "https://unknown.source"
            canonical_url = (doc.canonical_url if doc and doc.canonical_url else url).split("#")[0]
            excerpt_hash = hashlib.sha256(_normalize_ws(passage.text).lower().encode("utf-8")).hexdigest()[:16]
            dedup_key = (canonical_url, excerpt_hash)
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            entry = (ev, passage, doc, url, canonical_url)
            if ev.relationship in _SUPPORT_RELS:
                support_pool.append(entry)
            elif ev.relationship in _CONTRADICT_RELS:
                contradict_pool.append(entry)
            else:
                other_pool.append(entry)

        # Round-robin interleave so contradicting evidence is never crowded out
        selected: list[tuple[Evidence, Passage, Document | None, str, str]] = []
        pools = [support_pool, contradict_pool, other_pool]
        round_idx = 0
        while len(selected) < max_citations and any(round_idx < len(pool) for pool in pools):
            for pool in pools:
                if round_idx < len(pool) and len(selected) < max_citations:
                    selected.append(pool[round_idx])
            round_idx += 1

        citations: list[Citation] = []
        for idx, (ev, passage, doc, url, canonical_url) in enumerate(selected, start=1):
            domain = _extract_domain(canonical_url)
            title = doc.title if doc and doc.title else domain

            if ev.relationship in _SUPPORT_RELS:
                assess_status = CitationAssessmentStatus.SUBSTANTIATED_SUPPORT.value
            elif ev.relationship in _CONTRADICT_RELS:
                assess_status = CitationAssessmentStatus.SUBSTANTIATED_CONTRADICTION.value
            elif ev.relationship in (EvidenceRelationship.QUALIFIES, EvidenceRelationship.CONTEXTUALIZES):
                assess_status = CitationAssessmentStatus.QUALIFIED_CONTEXT.value
            else:
                assess_status = CitationAssessmentStatus.UNVERIFIED.value

            authority = evaluate_source_authority(url=url, domain=domain)
            span_text, verified_span = self._resolve_span(ev, passage.text)
            citations.append(
                Citation(
                    citation_id=idx,
                    source_name=title,
                    domain=domain,
                    url=url,
                    authority_class=authority.authority_class.value,
                    evidence_origin=ev.passage_origin.value,
                    assessment_status=assess_status,
                    relationship=ev.relationship.value,
                    verified_span=verified_span,
                    atom_id=str(ev.atomic_claim_id),
                    publication_date=doc.published_at if doc else None,
                    supporting_passage=span_text,
                )
            )

        if not citations and documents_by_id:
            seen_consulted_urls: set[str] = set()
            for idx, doc in enumerate(list(documents_by_id.values())[:max_citations], start=1):
                if not doc or not doc.url or doc.url in seen_consulted_urls:
                    continue
                seen_consulted_urls.add(doc.url)
                canonical_url = doc.canonical_url or doc.url
                domain = _extract_domain(canonical_url)
                title = doc.title if doc.title else domain
                citations.append(
                    Citation(
                        citation_id=idx,
                        source_name=title,
                        domain=domain,
                        url=doc.url,
                        authority_class="CONSULTED",
                        evidence_origin=PassageOrigin.UNKNOWN.value,
                        assessment_status=CitationAssessmentStatus.CONSULTED_NO_MATCH.value,
                        relationship="CONSULTED",
                        verified_span=False,
                        atom_id=None,
                        publication_date=doc.published_at if doc else None,
                        supporting_passage=(
                            "Inspected during search; no verified passage in this source "
                            "corroborated or refuted the claim."
                        ),
                    )
                )

        return citations

    def generate_summary(
        self,
        claim_text: str,
        verdict: InternalVerdict,
        citations: list[Citation],
        rationale: str,
    ) -> str:
        """Generate a grounded, provenance-faithful natural language summary paragraph."""
        substantiated = [
            c for c in citations
            if c.authority_class != "CONSULTED"
            and c.assessment_status in (
                CitationAssessmentStatus.SUBSTANTIATED_SUPPORT.value,
                CitationAssessmentStatus.SUBSTANTIATED_CONTRADICTION.value,
            )
        ]
        has_primary = any(c.authority_class == "PRIMARY" for c in substantiated)
        source_desc = (
            "official and authoritative sources"
            if has_primary
            else "retrieved full-text sources"
        )

        if verdict == InternalVerdict.SUPPORTED:
            summary = f"The claim '{claim_text}' is verified as accurate based on corroborating {source_desc}."
        elif verdict == InternalVerdict.REFUTED:
            summary = f"The claim '{claim_text}' is directly contradicted by {source_desc}."
        elif verdict == InternalVerdict.PARTIALLY_SUPPORTED:
            summary = (
                f"The claim '{claim_text}' combines verified elements with unsupported, qualified, "
                f"or contradicted assertions ({rationale})."
            )
        elif verdict == InternalVerdict.UNVERIFIABLE:
            summary = (
                f"The claim '{claim_text}' is unverifiable because it expresses a subjective "
                f"opinion, aesthetic preference, or normative value judgment."
            )
        else:
            summary = (
                f"The claim '{claim_text}' cannot be definitively verified due to insufficient "
                f"verified evidence or unresolved adjudication/retrieval constraints."
            )

        non_consulted = [c for c in citations if c.authority_class != "CONSULTED"]
        if non_consulted:
            citation_refs = ", ".join(f"[{c.citation_id}] ({c.domain})" for c in non_consulted[:3])
            summary += f" Key sources: {citation_refs}."

        return summary
