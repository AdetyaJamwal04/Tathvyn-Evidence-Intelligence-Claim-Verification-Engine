"""Tests for Passage Segmenter and Token Chunking."""

from uuid import uuid4

from tathvyn.retrieval.segmenter import segment_document_text


def test_short_document_single_passage() -> None:
    """Verify short documents produce a single passage with correct offsets."""
    doc_id = uuid4()
    text = "The James Webb Space Telescope operates around the Sun-Earth Lagrange Point 2."
    passages = segment_document_text(doc_id, text, target_token_size=300)

    assert len(passages) == 1
    assert passages[0].document_id == doc_id
    assert passages[0].char_start == 0
    assert passages[0].char_end == len(text)
    assert passages[0].sequence_order == 0
    assert len(passages[0].content_hash) == 64


def test_long_document_overlapping_passages() -> None:
    """Verify long documents are sliced into multiple overlapping passages."""
    doc_id = uuid4()
    words = [f"word{i}" for i in range(500)]
    long_text = " ".join(words)

    passages = segment_document_text(
        doc_id,
        long_text,
        target_token_size=100,
        overlap_tokens=20,
    )

    assert len(passages) > 1
    assert passages[0].sequence_order == 0
    assert passages[1].sequence_order == 1
    # Check that sequence orders are monotonically increasing
    for idx, p in enumerate(passages):
        assert p.sequence_order == idx
        assert p.char_end > p.char_start


def test_empty_text_segmentation() -> None:
    """Verify empty text returns an empty list."""
    assert segment_document_text(uuid4(), "") == []


def test_short_sub_10_char_text_filtered() -> None:
    """Verify sub-10-character noise strings return no passages."""
    assert segment_document_text(uuid4(), "OK 404!") == []


def test_passage_defaults_to_unknown_origin() -> None:
    """Missing provenance defaults to UNKNOWN, never FULL_TEXT_EXTRACT."""
    from tathvyn.common.enums import PassageOrigin
    from tathvyn.common.models.source import Passage

    p = Passage(
        document_id=uuid4(),
        sequence_order=0,
        text="Valid passage content of sufficient length.",
        char_start=0,
        char_end=43,
        token_count=6,
        content_hash="abc",
    )
    assert p.origin == PassageOrigin.UNKNOWN


def test_segmenter_snaps_sentence_boundaries_and_preserves_trailing_correction() -> None:
    """Sentence snapping keeps clauses intact and retains short trailing correction."""
    from tathvyn.common.enums import PassageOrigin

    doc_id = uuid4()
    body = " ".join([f"Context word{i} builds background detail." for i in range(25)])
    tail = "However, independent audits completely refuted the rumor."
    full_text = f"{body} {tail}"

    passages = segment_document_text(
        doc_id,
        full_text,
        target_token_size=40,
        overlap_tokens=10,
        origin=PassageOrigin.FULL_TEXT_EXTRACT,
    )
    assert len(passages) >= 2
    assert all(p.origin == PassageOrigin.FULL_TEXT_EXTRACT for p in passages)
    assert "completely refuted the rumor." in passages[-1].text
    for p in passages:
        assert full_text[p.char_start : p.char_end] == p.text
