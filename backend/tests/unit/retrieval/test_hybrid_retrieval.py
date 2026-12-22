"""Unit tests for Hybrid BM25 + Dense Embedding RRF and Multi-Provider Search Fusion."""

from __future__ import annotations

from uuid import uuid4

import pytest

from tathvyn.common.enums import PassageOrigin
from tathvyn.common.models.source import Passage
from tathvyn.models.interfaces import EmbeddingModel
from tathvyn.retrieval.interfaces import SearchResponse, SearchResultItem


class _SemanticFakeEmbedder(EmbeddingModel):
    """Deterministic embedder giving high cosine similarity to semantic synonym passage."""

    @property
    def embedding_dimension(self) -> int:
        return 2

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for t in texts:
            tl = t.lower()
            if "monetary policy" in tl or "interest rates" in tl or "central bank" in tl:
                vectors.append([0.99, 0.14])
            else:
                vectors.append([0.14, 0.99])
        return vectors


@pytest.mark.asyncio
async def test_hybrid_bm25_dense_rrf_surfaces_semantic_candidate() -> None:
    """RRF fusion of BM25 + dense embeddings promotes semantic match lacking exact query tokens."""
    from tathvyn.retrieval.fusion import fuse_passages_hybrid_rrf

    doc_id = uuid4()
    p_lexical_noise = Passage(
        document_id=doc_id,
        sequence_order=0,
        text="Random blog mentioned central bank building architecture in Zurich.",
        char_start=0,
        char_end=64,
        token_count=9,
        content_hash="h1",
        origin=PassageOrigin.FULL_TEXT_EXTRACT,
    )
    p_semantic_target = Passage(
        document_id=doc_id,
        sequence_order=1,
        text="Monetary policy tightening raised benchmark interest rates by 25 bps.",
        char_start=65,
        char_end=133,
        token_count=10,
        content_hash="h2",
        origin=PassageOrigin.FULL_TEXT_EXTRACT,
    )
    p_distractor = Passage(
        document_id=doc_id,
        sequence_order=2,
        text="Sports scores from Sunday afternoon football matches.",
        char_start=134,
        char_end=187,
        token_count=7,
        content_hash="h3",
        origin=PassageOrigin.FULL_TEXT_EXTRACT,
    )

    fused = await fuse_passages_hybrid_rrf(
        query="Did the central bank change interest rates?",
        passages=[p_distractor, p_lexical_noise, p_semantic_target],
        embedding_model=_SemanticFakeEmbedder(),
        top_n=2,
    )
    assert len(fused) == 2
    assert p_semantic_target in fused


def test_search_result_rrf_canonicalizes_urls_and_tracks_contributing_providers() -> None:
    """Multi-provider RRF deduplicates UTM/fragment URL variants and preserves all origins."""
    from tathvyn.retrieval.fusion import fuse_search_results_rrf

    r1 = SearchResponse(
        query="q",
        provider_name="tavily",
        results=[
            SearchResultItem(
                url="https://reuters.com/world/item-1/?utm_source=x#top",
                title="Reuters",
                snippet="Detailed report body.",
                provider_score=0.9,
            ),
            SearchResultItem(url="https://apnews.com/a", title="AP", snippet="AP snippet"),
        ],
        latency_ms=10,
        raw_results_count=2,
    )
    r2 = SearchResponse(
        query="q",
        provider_name="ddg",
        results=[
            SearchResultItem(
                url="https://reuters.com/world/item-1",
                title="Reuters",
                snippet="Short.",
                provider_score=0.7,
            ),
        ],
        latency_ms=12,
        raw_results_count=1,
    )

    fused_items, providers = fuse_search_results_rrf([r1, r2], max_results=5)
    assert providers == ["tavily", "ddg"]
    assert len(fused_items) == 2
    assert fused_items[0].url == "https://reuters.com/world/item-1"
    assert set(fused_items[0].discovered_by) == {"tavily", "ddg"}
