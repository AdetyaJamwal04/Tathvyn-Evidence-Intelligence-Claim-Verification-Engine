"""
Provenance Clustering, Syndication Merging, and Unified Claim-Relative Source Authority.

Uses order-invariant union-find clustering across canonical domains, content hashes,
and quotation overlap, alongside one canonical source-authority evaluator.
"""

from __future__ import annotations

import re
from typing import NamedTuple
from urllib.parse import urlparse
from uuid import UUID, uuid4

from tathvyn.common.enums import AuthorityClass, EvidenceRelationship, ProvenanceDetectionMethod
from tathvyn.common.models.evidence import Evidence
from tathvyn.common.models.provenance import ProvenanceGroup
from tathvyn.common.models.source import Document, Passage

_PRIMARY_INSTITUTIONAL_SCORES: dict[str, float] = {
    "isro.gov.in": 0.97,
    "nasa.gov": 0.97,
    "jpl.nasa.gov": 0.97,
    "esa.int": 0.95,
    "pib.gov.in": 0.95,
    "rbi.org.in": 0.95,
    "sansad.in": 0.93,
    "whitehouse.gov": 0.95,
    "federalreserve.gov": 0.95,
    "ecb.europa.eu": 0.95,
    "sec.gov": 0.95,
    "who.int": 0.95,
    "cdc.gov": 0.95,
    "fda.gov": 0.93,
    "nih.gov": 0.95,
    "pubmed.ncbi.nlm.nih.gov": 0.93,
    "supremecourt.gov": 0.95,
    "sci.gov.in": 0.94,
    "judiciary.uk": 0.94,
    "justice.gov": 0.94,
    "un.org": 0.93,
    "europa.eu": 0.92,
    "gov.uk": 0.92,
    "gov.in": 0.92,
    "nic.in": 0.90,
    "jaxa.jp": 0.94,
    "cnsa.gov.cn": 0.90,
    "dlr.de": 0.93,
    "cnes.fr": 0.93,
}

_PEER_REVIEWED_SCORES: dict[str, float] = {
    "nature.com": 0.92,
    "science.org": 0.92,
    "sciencedirect.com": 0.89,
    "cell.com": 0.92,
    "thelancet.com": 0.93,
    "nejm.org": 0.93,
    "pnas.org": 0.91,
    "ieee.org": 0.90,
    "acm.org": 0.90,
    "springer.com": 0.88,
    "wiley.com": 0.88,
    "oup.com": 0.89,
    "cambridge.org": 0.89,
    "plos.org": 0.87,
    "frontiersin.org": 0.84,
    "mdpi.com": 0.80,
}

_PREPRINT_DOMAINS: frozenset[str] = frozenset({"arxiv.org", "biorxiv.org", "medrxiv.org"})

_REPUTABLE_SECONDARY_SCORES: dict[str, float] = {
    "reuters.com": 0.88,
    "apnews.com": 0.88,
    "bbc.com": 0.87,
    "bbc.co.uk": 0.87,
    "afp.com": 0.87,
    "thehindu.com": 0.85,
    "indianexpress.com": 0.83,
    "ndtv.com": 0.82,
    "hindustantimes.com": 0.81,
    "timesofindia.indiatimes.com": 0.81,
    "nytimes.com": 0.85,
    "wsj.com": 0.85,
    "washingtonpost.com": 0.84,
    "theguardian.com": 0.84,
    "economist.com": 0.85,
    "ft.com": 0.85,
    "bloomberg.com": 0.85,
    "scientificamerican.com": 0.84,
    "newscientist.com": 0.83,
    "docs.python.org": 0.92,
    "winstonchurchill.org": 0.86,
    "ir.tesla.com": 0.90,
    "wikipedia.org": 0.72,
    "britannica.com": 0.82,
    "quoteinvestigator.com": 0.83,
}

LOW_AUTHORITY_DOMAINS: frozenset[str] = frozenset({
    "tavily.com",
    "instagram.com",
    "facebook.com",
    "tiktok.com",
    "pinterest.com",
    "gauthmath.com",
    "brainly.com",
    "brainly.in",
    "chegg.com",
    "quizlet.com",
    "vietjack.com",
})

_MEDICAL_CLINICAL_RE = re.compile(
    r"\b(?:cancer|vaccine|cure|cures|clinical|trial|patients|treatment|disease|drug)\b",
    re.IGNORECASE,
)


class SourceAuthorityProfile(NamedTuple):
    """Unified source authority classification and bounded quality score."""

    authority_class: AuthorityClass
    quality_score: float
    rationale: str


def _extract_domain(url: str) -> str:
    """Extract normalized domain from URL without leading www."""
    try:
        parsed = urlparse(url)
        return parsed.netloc.lower().split(":")[0].removeprefix("www.") or "unknown"
    except Exception:
        return "unknown"


def is_low_authority_domain(url: str) -> bool:
    """Return True if URL belongs to a social, quiz/homework, or search-meta domain."""
    domain = _extract_domain(url)
    return any(domain == low or domain.endswith("." + low) for low in LOW_AUTHORITY_DOMAINS)


def _lookup_domain_map(domain: str, mapping: dict[str, float]) -> float | None:
    if domain in mapping:
        return mapping[domain]
    for key, score in mapping.items():
        if domain.endswith("." + key):
            return score
    return None


def evaluate_source_authority(
    url: str,
    domain: str | None = None,
    claim_text: str = "",
) -> SourceAuthorityProfile:
    """Evaluate claim-relative authority class and quality score consistently."""
    dom = (domain or _extract_domain(url)).lower().split(":")[0].removeprefix("www.")
    if not dom or dom == "unknown":
        return SourceAuthorityProfile(AuthorityClass.UNKNOWN, 0.50, "Unrecognized domain.")

    if any(dom == low or dom.endswith("." + low) for low in LOW_AUTHORITY_DOMAINS):
        return SourceAuthorityProfile(AuthorityClass.DERIVATIVE, 0.30, "Social/quiz/low-authority domain.")

    if any(dom == pre or dom.endswith("." + pre) for pre in _PREPRINT_DOMAINS):
        is_clinical = bool(claim_text and _MEDICAL_CLINICAL_RE.search(claim_text))
        score = 0.60 if is_clinical else 0.72
        return SourceAuthorityProfile(
            AuthorityClass.SECONDARY,
            score,
            "Unreviewed preprint archive; secondary signal rather than peer-reviewed proof.",
        )

    prim_score = _lookup_domain_map(dom, _PRIMARY_INSTITUTIONAL_SCORES)
    if prim_score is not None:
        return SourceAuthorityProfile(AuthorityClass.PRIMARY, prim_score, "Primary official/institutional domain.")

    if dom.endswith((".gov", ".gov.in", ".edu", ".ac.in", ".ac.uk")):
        return SourceAuthorityProfile(AuthorityClass.PRIMARY, 0.91, "Government or academic institutional TLD.")

    acad_score = _lookup_domain_map(dom, _PEER_REVIEWED_SCORES)
    if acad_score is not None:
        return SourceAuthorityProfile(AuthorityClass.PRIMARY, acad_score, "Peer-reviewed scientific publisher.")

    sec_score = _lookup_domain_map(dom, _REPUTABLE_SECONDARY_SCORES)
    if sec_score is not None:
        return SourceAuthorityProfile(AuthorityClass.SECONDARY, sec_score, "Reputable secondary/news/reference domain.")

    return SourceAuthorityProfile(AuthorityClass.UNKNOWN, 0.50, "Unclassified web domain; conservative assurance.")


def classify_authority_class(url: str, domain: str | None = None) -> AuthorityClass:
    """Classify the authority tier of a source domain."""
    return evaluate_source_authority(url=url, domain=domain).authority_class


def _compute_ngram_overlap(text_a: str, text_b: str, n: int = 6) -> float:
    """Compute Jaccard similarity of word n-grams between two text passages."""
    words_a = text_a.lower().split()
    words_b = text_b.lower().split()

    if len(words_a) < n or len(words_b) < n:
        return 0.0

    ngrams_a = {tuple(words_a[i : i + n]) for i in range(len(words_a) - n + 1)}
    ngrams_b = {tuple(words_b[i : i + n]) for i in range(len(words_b) - n + 1)}

    if not ngrams_a or not ngrams_b:
        return 0.0

    intersection = len(ngrams_a.intersection(ngrams_b))
    union = len(ngrams_a.union(ngrams_b))
    return intersection / max(1, union)


class ProvenanceClusterer:
    """Clusters evidence items deterministically (order-invariant) into ProvenanceGroups."""

    def cluster_evidence(
        self,
        evidence_items: list[Evidence],
        passages_by_id: dict[UUID, Passage],
        documents_by_id: dict[UUID, Document],
    ) -> tuple[list[ProvenanceGroup], list[Evidence]]:
        """Group evidence by canonical domain, content hash, and syndication overlap."""
        n = len(evidence_items)
        if n == 0:
            return [], []

        parent = list(range(n))

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: int, b: int) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        domains: list[str] = []
        sort_keys: list[tuple[str, str, str]] = []
        texts: list[str] = []
        docs: list[Document | None] = []

        for ev in evidence_items:
            passage = passages_by_id.get(ev.passage_id)
            doc = documents_by_id.get(passage.document_id) if passage else None
            dom = _extract_domain(doc.url) if doc else "unknown"
            canon = (doc.canonical_url or doc.url or dom) if doc else dom
            p_hash = passage.content_hash if passage else str(ev.passage_id)
            domains.append(dom)
            docs.append(doc)
            texts.append(passage.text if passage else "")
            sort_keys.append((canon, p_hash, texts[-1][:64]))

        merged_via_overlap: set[int] = set()
        for i in range(n):
            for j in range(i + 1, n):
                if domains[i] != "unknown" and domains[i] == domains[j]:
                    union(i, j)
                    continue
                di, dj = docs[i], docs[j]
                if di is not None and dj is not None and di.content_hash and di.content_hash == dj.content_hash:
                    union(i, j)
                    merged_via_overlap.update((i, j))
                    continue
                if texts[i] and texts[j] and _compute_ngram_overlap(texts[i], texts[j], n=6) >= 0.55:
                    union(i, j)
                    merged_via_overlap.update((i, j))

        groups_by_root: dict[int, list[int]] = {}
        for idx in range(n):
            groups_by_root.setdefault(find(idx), []).append(idx)

        # Deterministic ordering of groups & members so permutation of input cannot shift weights
        sorted_roots = sorted(
            groups_by_root.keys(),
            key=lambda r: min(sort_keys[i] for i in groups_by_root[r]),
        )

        clusters: list[ProvenanceGroup] = []
        updated_by_idx: dict[int, Evidence] = {}

        def _member_priority(idx: int) -> tuple[int, float, float, tuple[str, str, str]]:
            ev = evidence_items[idx]
            is_substance = (
                0
                if ev.relationship
                in (
                    EvidenceRelationship.SUPPORTS,
                    EvidenceRelationship.PARTIALLY_SUPPORTS,
                    EvidenceRelationship.CONTRADICTS,
                    EvidenceRelationship.PARTIALLY_CONTRADICTS,
                )
                else 1
            )
            return (is_substance, -ev.source_quality_score, -ev.relevance_score, sort_keys[idx])

        for root in sorted_roots:
            member_indices = sorted(groups_by_root[root], key=_member_priority)
            head_idx = member_indices[0]
            head_doc = docs[head_idx]
            has_overlap = any(idx in merged_via_overlap for idx in member_indices)
            method = (
                ProvenanceDetectionMethod.EXACT_QUOTATION_OVERLAP
                if has_overlap
                else ProvenanceDetectionMethod.URL_DOMAIN_CLUSTERING
            )
            group = ProvenanceGroup(
                provenance_group_id=uuid4(),
                root_source_id=head_doc.source_id if head_doc else None,
                member_evidence_ids=[evidence_items[idx].evidence_id for idx in member_indices],
                detection_method=method,
                cluster_confidence=1.0,
            )
            clusters.append(group)

            for rank_in_cluster, idx in enumerate(member_indices):
                ev_copy = evidence_items[idx].model_copy(
                    update={
                        "provenance_group_id": group.provenance_group_id,
                        "independence_score": 1.0 if rank_in_cluster == 0 else 0.25,
                    }
                )
                updated_by_idx[idx] = ev_copy

        updated_evidence = [updated_by_idx[idx] for idx in range(n)]
        return clusters, updated_evidence
