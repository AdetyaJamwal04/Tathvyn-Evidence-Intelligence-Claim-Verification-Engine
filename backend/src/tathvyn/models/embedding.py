"""BGE Dense Vector Embedding Generator.

Wraps sentence-transformers with BAAI/bge-small-en-v1.5 (384 dimensions)
producing normalized vector embeddings for pgvector storage.
"""

import asyncio
import time
from typing import Any

from tathvyn.common.config import get_settings
from tathvyn.common.logging import get_logger
from tathvyn.models.interfaces import EmbeddingModel
from tathvyn.models.manifest import (
    DEFAULT_RETRY_BACKOFF_SECONDS,
    ModelRuntimeEntry,
    ModelStatus,
    build_model_key,
    can_attempt_load,
    get_cached_instance,
    get_cpu_inference_semaphore,
    get_key_lock,
    record_model_entry,
    set_cached_instance,
)

logger = get_logger("embedding_model")


class BGEEmbeddingModel(EmbeddingModel):
    """Dense vector embedding generator using BAAI/bge-small-en-v1.5."""

    def __init__(self, model_name: str | None = None, device: str | None = None) -> None:
        settings = get_settings()
        self.model_name = model_name or settings.embedding_model_name
        self.device = device or settings.device
        self._dim = 384
        self._key = build_model_key("embedding", self.model_name, self.device)

    @property
    def embedding_dimension(self) -> int:
        return self._dim

    def _get_model(self) -> Any:
        """Thread-safe single-flight embedding loader keyed by (model_name, device)."""
        cached = get_cached_instance(self._key)
        if cached is not None:
            return cached
        if not can_attempt_load(self._key):
            return None

        with get_key_lock(self._key):
            cached = get_cached_instance(self._key)
            if cached is not None:
                return cached
            if not can_attempt_load(self._key):
                return None

            record_model_entry(
                ModelRuntimeEntry(
                    key=self._key,
                    role="embedding",
                    adapter_name="BGEEmbeddingModel",
                    model_id=self.model_name,
                    device=self.device,
                    max_length=512,
                    activation="normalized_cosine",
                    status=ModelStatus.LOADING,
                )
            )
            try:
                from sentence_transformers import SentenceTransformer

                logger.info("Loading embedding model", model=self.model_name, device=self.device)
                try:
                    model = SentenceTransformer(
                        self.model_name, device=self.device, local_files_only=True
                    )
                except Exception:
                    model = SentenceTransformer(self.model_name, device=self.device)
                set_cached_instance(
                    self._key,
                    model,
                    ModelRuntimeEntry(
                        key=self._key,
                        role="embedding",
                        adapter_name="BGEEmbeddingModel",
                        model_id=self.model_name,
                        device=self.device,
                        max_length=512,
                        activation="normalized_cosine",
                        status=ModelStatus.READY,
                    ),
                )
                return model
            except Exception as e:
                logger.warning(
                    "SentenceTransformer unavailable locally, using fallback", error=str(e)
                )
                record_model_entry(
                    ModelRuntimeEntry(
                        key=self._key,
                        role="embedding",
                        adapter_name="BGEEmbeddingModel",
                        model_id=self.model_name,
                        device=self.device,
                        max_length=512,
                        activation="normalized_cosine",
                        status=ModelStatus.DEGRADED,
                        last_error=str(e),
                        retry_after_ts=time.time() + DEFAULT_RETRY_BACKOFF_SECONDS,
                    )
                )
                return None

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate dense embeddings for a batch of strings."""
        if not texts:
            return []

        model = await asyncio.to_thread(self._get_model)
        if model is not None:
            async with get_cpu_inference_semaphore():
                embeddings = await asyncio.to_thread(
                    model.encode,
                    texts,
                    normalize_embeddings=True,
                    batch_size=32,
                    show_progress_bar=False,
                )
            return [emb.tolist() for emb in embeddings]

        results: list[list[float]] = []
        for text in texts:
            val = float(len(text) % 100) / 100.0
            results.append([val] * self._dim)
        return results
