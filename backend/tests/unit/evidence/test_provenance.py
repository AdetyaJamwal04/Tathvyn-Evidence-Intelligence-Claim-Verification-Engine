"""Tests for Provenance Clustering and Independence Scoring."""

from uuid import uuid4

from tathvyn.common.enums import EvidenceRelationship
from tathvyn.common.models.evidence import Evidence
from tathvyn.common.models.source import Document, Passage
from tathvyn.evidence.provenance import ProvenanceClusterer


def test_domain_clustering_and_independence_discounting() -> None:
    """Verify documents from same domain are grouped and discounted."""
    clusterer = ProvenanceClusterer()

    doc1 = Document(
        source_id=uuid4(),
        url="https://reuters.com/article1",
        canonical_url="https://reuters.com/article1",
        content_hash="h1",
    )
    doc2 = Document(
        source_id=uuid4(),
        url="https://reuters.com/article2",
        canonical_url="https://reuters.com/article2",
        content_hash="h2",
    )

    p1 = Passage(
        document_id=doc1.document_id,
        sequence_order=0,
        text="First passage text from Reuters.",
        char_start=0,
        char_end=31,
        token_count=5,
        content_hash="ph1",
    )
    p2 = Passage(
        document_id=doc2.document_id,
        sequence_order=0,
        text="Second passage text from Reuters.",
        char_start=0,
        char_end=32,
        token_count=5,
        content_hash="ph2",
    )

    ev1 = Evidence(
        atomic_claim_id=uuid4(),
        passage_id=p1.passage_id,
        relationship=EvidenceRelationship.SUPPORTS,
    )
    ev2 = Evidence(
        atomic_claim_id=uuid4(),
        passage_id=p2.passage_id,
        relationship=EvidenceRelationship.SUPPORTS,
    )

    passages_map = {p1.passage_id: p1, p2.passage_id: p2}
    docs_map = {doc1.document_id: doc1, doc2.document_id: doc2}

    clusters, updated_ev = clusterer.cluster_evidence([ev1, ev2], passages_map, docs_map)

    assert len(clusters) == 1
    assert len(clusters[0].member_evidence_ids) == 2
    assert updated_ev[0].independence_score == 1.0
    assert updated_ev[1].independence_score == 0.25  # Discounted for duplicate domain


def test_cluster_representative_prefers_substance_and_quality_over_alphabetical_neutral() -> None:
    """A NEUTRAL distractor earlier alphabetically on the same domain cannot take rank 0 from substantive evidence."""
    clusterer = ProvenanceClusterer()
    doc_neutral = Document(
        source_id=uuid4(),
        url="https://example.org/aaa-distractor",
        canonical_url="https://example.org/aaa-distractor",
        content_hash="h_n",
    )
    doc_primary = Document(
        source_id=uuid4(),
        url="https://example.org/zzz-registry",
        canonical_url="https://example.org/zzz-registry",
        content_hash="h_p",
    )
    p_n = Passage(
        document_id=doc_neutral.document_id,
        sequence_order=0,
        text="Unrelated archive briefing.",
        char_start=0,
        char_end=27,
        token_count=3,
        content_hash="pn",
    )
    p_p = Passage(
        document_id=doc_primary.document_id,
        sequence_order=0,
        text="Official registry filing confirming the asserted event.",
        char_start=0,
        char_end=55,
        token_count=7,
        content_hash="pp",
    )
    ev_n = Evidence(
        atomic_claim_id=uuid4(),
        passage_id=p_n.passage_id,
        relationship=EvidenceRelationship.NEUTRAL,
        source_quality_score=0.72,
        relevance_score=0.10,
    )
    ev_p = Evidence(
        atomic_claim_id=uuid4(),
        passage_id=p_p.passage_id,
        relationship=EvidenceRelationship.SUPPORTS,
        source_quality_score=0.90,
        relevance_score=0.95,
    )
    clusters, updated = clusterer.cluster_evidence(
        [ev_n, ev_p],
        {p_n.passage_id: p_n, p_p.passage_id: p_p},
        {doc_neutral.document_id: doc_neutral, doc_primary.document_id: doc_primary},
    )
    assert len(clusters) == 1
    assert updated[0].independence_score == 0.25  # NEUTRAL distractor discounted
    assert updated[1].independence_score == 1.0   # Substantive primary holds representative slot


def test_provenance_clustering_is_permutation_invariant_and_merges_syndication() -> None:
    """Reordering evidence produces identical per-doc weights and merges syndicated copies into one origin."""
    clusterer = ProvenanceClusterer()
    shared_text = (
        "Central bank policy committee voted unanimously to hold benchmark interest rates steady at six percent."
    )
    doc_a = Document(
        source_id=uuid4(),
        url="https://apnews.com/article/rates",
        canonical_url="https://apnews.com/article/rates",
        content_hash="ha",
    )
    doc_b = Document(
        source_id=uuid4(),
        url="https://yahoo.com/news/rates-wire",
        canonical_url="https://yahoo.com/news/rates-wire",
        content_hash="hb",
    )
    p_a = Passage(
        document_id=doc_a.document_id,
        sequence_order=0,
        text=shared_text,
        char_start=0,
        char_end=len(shared_text),
        token_count=15,
        content_hash="pa",
    )
    p_b = Passage(
        document_id=doc_b.document_id,
        sequence_order=0,
        text=shared_text,
        char_start=0,
        char_end=len(shared_text),
        token_count=15,
        content_hash="pb",
    )
    atom_id = uuid4()
    ev_a = Evidence(atomic_claim_id=atom_id, passage_id=p_a.passage_id, relationship=EvidenceRelationship.SUPPORTS)
    ev_b = Evidence(atomic_claim_id=atom_id, passage_id=p_b.passage_id, relationship=EvidenceRelationship.SUPPORTS)

    passages = {p_a.passage_id: p_a, p_b.passage_id: p_b}
    docs = {doc_a.document_id: doc_a, doc_b.document_id: doc_b}

    c1, u1 = clusterer.cluster_evidence([ev_a.model_copy(), ev_b.model_copy()], passages, docs)
    c2, u2 = clusterer.cluster_evidence([ev_b.model_copy(), ev_a.model_copy()], passages, docs)

    assert len(c1) == 1
    assert len(c2) == 1
    by_id_1 = {e.evidence_id: e.independence_score for e in u1}
    by_id_2 = {e.evidence_id: e.independence_score for e in u2}
    assert by_id_1 == by_id_2


def test_unified_claim_relative_source_authority() -> None:
    """Single source-authority evaluator handles unknown domains conservatively and demotes medical preprints."""
    from tathvyn.common.enums import AuthorityClass
    from tathvyn.evidence.provenance import evaluate_source_authority

    unk = evaluate_source_authority("https://random-personal-blog.xyz/post", claim_text="GDP grew 5%")
    assert unk.authority_class == AuthorityClass.UNKNOWN
    assert unk.quality_score <= 0.55

    preprint = evaluate_source_authority(
        "https://medrxiv.org/content/10.1101/2024",
        claim_text="Drug X cures stage-4 cancer.",
    )
    assert preprint.authority_class == AuthorityClass.SECONDARY
    assert preprint.quality_score < 0.85

    rbi = evaluate_source_authority("https://www.rbi.org.in/macro", claim_text="Repo rate was held.")
    assert rbi.authority_class == AuthorityClass.PRIMARY
    assert rbi.quality_score >= 0.90
