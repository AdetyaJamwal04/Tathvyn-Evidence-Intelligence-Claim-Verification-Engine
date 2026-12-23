"""Cross-Encoder Passage Relevance Reranker.

Wraps sentence-transformers CrossEncoder (defaulting to configured
cross-encoder/ms-marco-MiniLM-L-6-v2) with activation contract detection.
"""

import asyncio
import math
import time
from typing import Any

from tathvyn.common.config import get_settings
from tathvyn.common.logging import get_logger
from tathvyn.models.interfaces import RerankedPassageItem, RerankerModel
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

logger = get_logger("reranker_model")


def _to_prob(val: float) -> float:
    """Safely bound cross-encoder logit output to [0.0, 1.0] using numerically stable sigmoid."""
    try:
        if val >= 0:
            z = math.exp(-val)
            prob = 1.0 / (1.0 + z)
        else:
            z = math.exp(val)
            prob = z / (1.0 + z)
        return max(0.0, min(1.0, round(prob, 4)))
    except OverflowError:
        return 1.0 if val > 0 else 0.0


def _model_outputs_probabilities(model: Any) -> bool:
    """Detect whether CrossEncoder already applies a Sigmoid activation to predict() outputs."""
    act_fn = getattr(model, "activation_fn", None)
    if act_fn is None:
        act_fn = getattr(model, "default_activation_function", None)
    if act_fn is None:
        return False
    name = type(act_fn).__name__.lower()
    return "sigmoid" in name or "softmax" in name


class BGERerankerModel(RerankerModel):
    """Passage relevance reranker wrapping the configured CrossEncoder model."""

    def __init__(self, model_name: str | None = None, device: str | None = None) -> None:
        settings = get_settings()
        self.model_name = model_name or settings.reranker_model_name
        self.device = device or settings.device
        self._key = build_model_key("reranker", self.model_name, self.device)

    def _get_model(self) -> Any:
        """Thread-safe single-flight CrossEncoder loader keyed by (model_name, device)."""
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
                    role="reranker",
                    adapter_name="CrossEncoderRerankerAdapter",
                    model_id=self.model_name,
                    device=self.device,
                    max_length=512,
                    status=ModelStatus.LOADING,
                )
            )
            try:
                from sentence_transformers import CrossEncoder

                logger.info(
                    "Loading CrossEncoder reranker", model=self.model_name, device=self.device
                )
                try:
                    model = CrossEncoder(
                        self.model_name, device=self.device, local_files_only=True
                    )
                except Exception:
                    model = CrossEncoder(self.model_name, device=self.device)
                act = "probabilities" if _model_outputs_probabilities(model) else "logits_sigmoid"
                set_cached_instance(
                    self._key,
                    model,
                    ModelRuntimeEntry(
                        key=self._key,
                        role="reranker",
                        adapter_name="CrossEncoderRerankerAdapter",
                        model_id=self.model_name,
                        device=self.device,
                        max_length=512,
                        activation=act,
                        status=ModelStatus.READY,
                    ),
                )
                return model
            except Exception as e:
                logger.warning(
                    "CrossEncoder unavailable locally, using fast lexical fallback",
                    error=str(e),
                )
                record_model_entry(
                    ModelRuntimeEntry(
                        key=self._key,
                        role="reranker",
                        adapter_name="CrossEncoderRerankerAdapter",
                        model_id=self.model_name,
                        device=self.device,
                        max_length=512,
                        status=ModelStatus.DEGRADED,
                        last_error=str(e),
                        retry_after_ts=time.time() + DEFAULT_RETRY_BACKOFF_SECONDS,
                    )
                )
                return None

    async def rerank(
        self,
        query: str,
        passages: list[tuple[str, str]],
        top_k: int = 5,
    ) -> list[RerankedPassageItem]:
        """Score (query, passage) pairs and return top_k ranked passages."""
        if not passages:
            return []

        if len(passages) > 64:
            q_tokens = set(query.lower().split())
            scored_candidates = []
            for pid, text in passages:
                p_tokens = set(text.lower().split())
                overlap = len(q_tokens & p_tokens) / max(len(q_tokens), 1)
                scored_candidates.append((pid, text, overlap))
            scored_candidates.sort(key=lambda x: x[2], reverse=True)
            eval_passages = [(pid, text) for pid, text, _ in scored_candidates[:64]]
        else:
            eval_passages = passages

        model = await asyncio.to_thread(self._get_model)
        if model is not None:
            pairs = [[query, text] for _, text in eval_passages]
            try:
                async with get_cpu_inference_semaphore():
                    scores = await asyncio.to_thread(model.predict, pairs, batch_size=16)
                scores_list = scores.tolist() if hasattr(scores, "tolist") else list(scores)
                already_probs = _model_outputs_probabilities(model)
                raw_scored = [
                    (
                        pid,
                        text,
                        max(0.0, min(1.0, round(float(score), 4)))
                        if already_probs
                        else _to_prob(float(score)),
                    )
                    for (pid, text), score in zip(eval_passages, scores_list, strict=False)
                ]
                raw_scored.sort(key=lambda item: item[2], reverse=True)
                return [
                    RerankedPassageItem(
                        passage_id=pid,
                        text=text,
                        relevance_score=score,
                        rank=idx + 1,
                    )
                    for idx, (pid, text, score) in enumerate(raw_scored[:top_k])
                ]
            except Exception as e:
                logger.warning("Reranking inference error, falling back to lexical", error=str(e))

        q_tokens = set(query.lower().split())
        scored_lexical = []
        for pid, text in passages:
            p_tokens = set(text.lower().split())
            overlap = len(q_tokens & p_tokens) / max(len(q_tokens), 1)
            scored_lexical.append((pid, text, round(overlap, 4)))
        scored_lexical.sort(key=lambda x: x[2], reverse=True)
        return [
            RerankedPassageItem(
                passage_id=pid,
                text=text,
                relevance_score=score,
                rank=idx + 1,
            )
            for idx, (pid, text, score) in enumerate(scored_lexical[:top_k])
        ]


CrossEncoderRerankerAdapter = BGERerankerModel
