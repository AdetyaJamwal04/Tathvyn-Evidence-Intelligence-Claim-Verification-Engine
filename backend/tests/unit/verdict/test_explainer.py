"""Tests for Grounded Explanation Builder and Citations."""

from uuid import uuid4

from tathvyn.common.enums import EvidenceRelationship, InternalVerdict
from tathvyn.common.models.evidence import Evidence
from tathvyn.common.models.source import Document, Passage
from tathvyn.verdict.explainer import GroundedExplanationBuilder


def test_citation_building() -> None:
    """Verify structured citations are formatted with quotes and domains."""
    builder = GroundedExplanationBuilder()

    doc = Document(
        source_id=uuid4(),
        url="https://nasa.gov/jwst-mission",
        canonical_url="https://nasa.gov/jwst-mission",
        content_hash="h1",
        title="NASA JWST",
    )
    passage = Passage(
        document_id=doc.document_id,
        sequence_order=0,
        text="The James Webb Space Telescope operates at Sun-Earth L2.",
        char_start=0,
        char_end=58,
        token_count=9,
        content_hash="ph1",
    )
    ev = Evidence(
        atomic_claim_id=uuid4(),
        passage_id=passage.passage_id,
        relationship=EvidenceRelationship.SUPPORTS,
    )

    citations = builder.build_citations(
        evidence_items=[ev],
        passages_by_id={passage.passage_id: passage},
        documents_by_id={doc.document_id: doc},
    )

    assert len(citations) == 1
    assert citations[0].domain == "nasa.gov"
    assert "James Webb" in citations[0].supporting_passage


def test_grounded_summary_generation() -> None:
    """Verify summary includes claim text and key citations."""
    builder = GroundedExplanationBuilder()
    summary = builder.generate_summary(
        claim_text="Speed of light is 299792458 m/s.",
        verdict=InternalVerdict.SUPPORTED,
        citations=[],
        rationale="Verified.",
    )
    assert "verified as accurate" in summary


def test_refuted_secondary_and_consulted_only_summary_wording() -> None:
    """Verify summary does not overstate secondary sources as official or consulted docs as key corroboration."""
    from tathvyn.common.models.verdict import Citation

    builder = GroundedExplanationBuilder()
    sec_summary = builder.generate_summary(
        claim_text="Chandrayaan-3 landed in 2019.",
        verdict=InternalVerdict.REFUTED,
        citations=[
            Citation(
                citation_id=1,
                url="https://blog.example.com/post",
                source_name="Blog Post",
                domain="blog.example.com",
                authority_class="SECONDARY",
                supporting_passage="It landed in 2023.",
            )
        ],
        rationale="Contradicted.",
    )
    assert "official and authoritative" not in sec_summary

    consulted_summary = builder.generate_summary(
        claim_text="Obscure claim.",
        verdict=InternalVerdict.INSUFFICIENT_EVIDENCE,
        citations=[
            Citation(
                citation_id=1,
                url="https://reuters.com/article",
                source_name="Reuters",
                domain="reuters.com",
                authority_class="CONSULTED",
                supporting_passage="Investigated during research; no evidence in this source corroborated the claim.",
            )
        ],
        rationale="Insufficient.",
    )
    assert "Key sources:" not in consulted_summary


def test_citation_separates_evidence_origin_from_assessment_status() -> None:
    """Citations distinguish source origin (SEARCH_SNIPPET vs FULL_TEXT_EXTRACT) from assessment status."""
    from tathvyn.common.enums import PassageOrigin

    builder = GroundedExplanationBuilder()
    doc = Document(
        source_id=uuid4(),
        url="https://reuters.com/world/test",
        canonical_url="https://reuters.com/world/test",
        content_hash="h2",
        title="Reuters Article",
    )
    snippet_passage = Passage(
        document_id=doc.document_id,
        sequence_order=0,
        text="Official press note reported preliminary sales of 10 million units.",
        char_start=0,
        char_end=66,
        token_count=10,
        content_hash="ph2",
        origin=PassageOrigin.SEARCH_SNIPPET,
    )
    ev = Evidence(
        atomic_claim_id=uuid4(),
        passage_id=snippet_passage.passage_id,
        passage_origin=PassageOrigin.SEARCH_SNIPPET,
        relationship=EvidenceRelationship.SUPPORTS,
    )

    citations = builder.build_citations(
        evidence_items=[ev],
        passages_by_id={snippet_passage.passage_id: snippet_passage},
        documents_by_id={doc.document_id: doc},
    )
    assert len(citations) == 1
    assert citations[0].evidence_origin == "SEARCH_SNIPPET"
    assert citations[0].assessment_status == "SUBSTANTIATED_SUPPORT"

    consulted = builder.build_citations(
        evidence_items=[],
        passages_by_id={},
        documents_by_id={doc.document_id: doc},
    )
    assert len(consulted) == 1
    assert consulted[0].authority_class == "CONSULTED"
    assert consulted[0].evidence_origin == "UNKNOWN"
    assert consulted[0].assessment_status == "CONSULTED_NO_MATCH"


def test_dedup_before_cap_and_balanced_direction_selection() -> None:
    """Verify duplicate URL/excerpts dedup before max_citations and contradicting evidence is interleaved."""
    builder = GroundedExplanationBuilder()

    doc_dup = Document(
        source_id=uuid4(),
        url="https://reuters.com/story-a",
        canonical_url="https://reuters.com/story-a",
        content_hash="ha",
        title="Reuters Story A",
    )
    p_dup = Passage(
        document_id=doc_dup.document_id,
        sequence_order=0,
        text="Initial statement claimed target X reached 100 units.",
        char_start=0,
        char_end=53,
        token_count=9,
        content_hash="pa",
    )
    doc_con = Document(
        source_id=uuid4(),
        url="https://apnews.com/story-b",
        canonical_url="https://apnews.com/story-b",
        content_hash="hb",
        title="AP Fact Check B",
    )
    p_con = Passage(
        document_id=doc_con.document_id,
        sequence_order=0,
        text="Official audit proved target X reached only 20 units.",
        char_start=0,
        char_end=53,
        token_count=9,
        content_hash="pb",
    )

    # 6 duplicate supporting items first, contradicting item at tail
    items = [
        Evidence(
            atomic_claim_id=uuid4(),
            passage_id=p_dup.passage_id,
            relationship=EvidenceRelationship.SUPPORTS,
            relevance_score=0.95,
            source_quality_score=0.88,
        )
        for _ in range(6)
    ] + [
        Evidence(
            atomic_claim_id=uuid4(),
            passage_id=p_con.passage_id,
            relationship=EvidenceRelationship.CONTRADICTS,
            relevance_score=0.90,
            source_quality_score=0.88,
        )
    ]

    citations = builder.build_citations(
        evidence_items=items,
        passages_by_id={p_dup.passage_id: p_dup, p_con.passage_id: p_con},
        documents_by_id={doc_dup.document_id: doc_dup, doc_con.document_id: doc_con},
        max_citations=2,
    )
    assert len(citations) == 2
    statuses = {c.assessment_status for c in citations}
    assert "SUBSTANTIATED_SUPPORT" in statuses
    assert "SUBSTANTIATED_CONTRADICTION" in statuses
    assert any(c.relationship == "CONTRADICTS" for c in citations)


def test_cited_quote_span_verification_and_atom_metadata() -> None:
    """Verify exact span checks flag mismatched cited_quote and preserve valid verified spans."""
    builder = GroundedExplanationBuilder()
    atom_id = uuid4()
    doc = Document(
        source_id=uuid4(),
        url="https://isro.gov.in/mission-2023",
        canonical_url="https://isro.gov.in/mission-2023",
        content_hash="hc",
        title="ISRO Release",
    )
    passage = Passage(
        document_id=doc.document_id,
        sequence_order=0,
        text="Chandrayaan-3 Vikram lander touched down on August 23, 2023.",
        char_start=0,
        char_end=60,
        token_count=9,
        content_hash="pc",
    )
    ev_good = Evidence(
        atomic_claim_id=atom_id,
        passage_id=passage.passage_id,
        relationship=EvidenceRelationship.SUPPORTS,
        cited_quote="Vikram lander touched down on August 23, 2023.",
    )
    c_good = builder.build_citations(
        evidence_items=[ev_good],
        passages_by_id={passage.passage_id: passage},
        documents_by_id={doc.document_id: doc},
    )
    assert c_good[0].verified_span is True
    assert c_good[0].atom_id == str(atom_id)
    assert c_good[0].supporting_passage == "Vikram lander touched down on August 23, 2023."

    ev_bad = Evidence(
        atomic_claim_id=atom_id,
        passage_id=passage.passage_id,
        relationship=EvidenceRelationship.SUPPORTS,
        cited_quote="Hallucinated sentence absent from source document.",
    )
    c_bad = builder.build_citations(
        evidence_items=[ev_bad],
        passages_by_id={passage.passage_id: passage},
        documents_by_id={doc.document_id: doc},
    )
    assert c_bad[0].verified_span is False
    assert c_bad[0].supporting_passage == passage.text
