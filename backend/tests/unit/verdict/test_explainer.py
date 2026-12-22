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
