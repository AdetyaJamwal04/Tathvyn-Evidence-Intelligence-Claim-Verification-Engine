"""Tests for BGE Dense Vector Embedding Generator."""

from typing import Any

import pytest

from tathvyn.models.embedding import BGEEmbeddingModel


@pytest.mark.asyncio
async def test_bge_embedding_model_shape() -> None:
    """Verify BGEEmbeddingModel produces 384-dimensional dense vectors."""
    model = BGEEmbeddingModel()
    assert model.embedding_dimension == 384

    texts = [
        "The James Webb Space Telescope operates around the Sun-Earth L2 point.",
        "Penicillin was discovered by Alexander Fleming in 1928.",
    ]
    embeddings = await model.embed_texts(texts)

    assert len(embeddings) == 2
    assert len(embeddings[0]) == 384
    assert len(embeddings[1]) == 384


@pytest.mark.asyncio
async def test_bge_embedding_empty_batch() -> None:
    """Verify empty input batch returns empty list."""
    model = BGEEmbeddingModel()
    assert await model.embed_texts([]) == []


@pytest.mark.asyncio
async def test_bge_embedding_offloads_to_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify model.encode runs off the asyncio event loop thread."""
    import threading

    import numpy as np

    main_thread_id = threading.get_ident()
    observed_thread_ids: list[int] = []

    class FakeST:
        def encode(self, texts: list[str], **kwargs: object) -> Any:
            observed_thread_ids.append(threading.get_ident())
            return np.zeros((len(texts), 384), dtype=float)

    model = BGEEmbeddingModel()
    monkeypatch.setattr(model, "_get_model", lambda: FakeST())
    out = await model.embed_texts(["test sentence"])
    assert len(out) == 1
    assert observed_thread_ids and observed_thread_ids[0] != main_thread_id
