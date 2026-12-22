"""Transformer Natural Language Inference (NLI) Stance Classifier.

Evaluates directional empirical/logical stance (premise -> hypothesis) between an
evidence passage and an atomic claim using the configured HuggingFace NLI model.
"""

import asyncio
import time
from typing import Any

from tathvyn.common.config import get_settings
from tathvyn.common.enums import EvidenceRelationship
from tathvyn.common.logging import get_logger
from tathvyn.models.interfaces import NLIModel, StanceScoreResult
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

logger = get_logger("nli_model")


def _extract_label_map(pipe: Any) -> dict[int, str]:
    """Read id2label mapping from loaded HF pipeline config when available."""
    raw = getattr(getattr(getattr(pipe, "model", None), "config", None), "id2label", None)
    if not isinstance(raw, dict):
        return {}
    normalized: dict[int, str] = {}
    for k, v in raw.items():
        try:
            normalized[int(k)] = str(v).upper()
        except (TypeError, ValueError):
            continue
    return normalized


def _resolve_nli_probs(
    raw_outputs: list[dict[str, Any]],
    label_map: dict[int, str],
) -> tuple[float, float, float]:
    """Resolve entailment, neutral, and contradiction scores respecting model id2label."""
    scores: dict[str, float] = {}
    for item in raw_outputs:
        lbl = str(item.get("label", "")).upper()
        if lbl.startswith("LABEL_"):
            try:
                idx = int(lbl.split("_", 1)[1])
                lbl = label_map.get(idx, lbl)
            except ValueError:
                pass
        scores[lbl] = float(item.get("score", 0.0))

    ent = scores.get("ENTAILMENT", scores.get("LABEL_0", 0.0))
    neu = scores.get("NEUTRAL", scores.get("LABEL_1", 0.0))
    con = scores.get("CONTRADICTION", scores.get("LABEL_2", 0.0))
    return ent, neu, con


class DeBERTaNLIModel(NLIModel):
    """NLI stance classifier wrapping the configured HuggingFace NLI pipeline."""

    def __init__(self, model_name: str | None = None, device: str | None = None) -> None:
        settings = get_settings()
        self.model_name = model_name or settings.nli_model_name
        self.device = device or settings.device
        self._key = build_model_key("nli", self.model_name, self.device)

    def _get_pipeline(self) -> Any:
        """Thread-safe single-flight loader keyed by (model_name, device) with retry backoff."""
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
                    role="nli",
                    adapter_name="TransformerNLIAdapter",
                    model_id=self.model_name,
                    device=self.device,
                    max_length=512,
                    activation="softmax",
                    status=ModelStatus.LOADING,
                )
            )
            try:
                from transformers import pipeline

                device_idx = 0 if self.device == "cuda" else -1
                logger.info(
                    "Loading NLI pipeline", model=self.model_name, device=self.device
                )
                try:
                    pipe = pipeline(
                        "text-classification",
                        model=self.model_name,
                        device=device_idx,
                        top_k=None,
                        model_kwargs={"local_files_only": True},
                    )
                except Exception:
                    pipe = pipeline(
                        "text-classification",
                        model=self.model_name,
                        device=device_idx,
                        top_k=None,
                    )
                label_map = _extract_label_map(pipe)
                set_cached_instance(
                    self._key,
                    pipe,
                    ModelRuntimeEntry(
                        key=self._key,
                        role="nli",
                        adapter_name="TransformerNLIAdapter",
                        model_id=self.model_name,
                        device=self.device,
                        max_length=512,
                        activation="softmax",
                        label_map=label_map,
                        status=ModelStatus.READY,
                    ),
                )
                return pipe
            except Exception as e:
                logger.warning(
                    "NLI pipeline unavailable, entering retry backoff",
                    model=self.model_name,
                    error=str(e),
                )
                record_model_entry(
                    ModelRuntimeEntry(
                        key=self._key,
                        role="nli",
                        adapter_name="TransformerNLIAdapter",
                        model_id=self.model_name,
                        device=self.device,
                        max_length=512,
                        activation="softmax",
                        status=ModelStatus.DEGRADED,
                        last_error=str(e),
                        retry_after_ts=time.time() + DEFAULT_RETRY_BACKOFF_SECONDS,
                    )
                )
                return None

    async def predict_stance(
        self,
        premise: str,
        hypothesis: str,
    ) -> StanceScoreResult:
        """Evaluate logical stance between premise (evidence) and hypothesis (claim)."""
        pipe = await asyncio.to_thread(self._get_pipeline)
        if pipe is not None:
            try:
                pair_input = {"text": premise, "text_pair": hypothesis}
                async with get_cpu_inference_semaphore():
                    outputs = await asyncio.to_thread(
                        pipe, pair_input, truncation=True, max_length=512
                    )
                raw_outputs = (
                    outputs[0]
                    if isinstance(outputs, list) and len(outputs) > 0 and isinstance(outputs[0], list)
                    else outputs
                )
                label_map = _extract_label_map(pipe)
                entailment_p, neutral_p, contradiction_p = _resolve_nli_probs(
                    raw_outputs, label_map
                )
                return self._map_probabilities_to_relationship(
                    entailment_p, contradiction_p, neutral_p
                )
            except Exception as e:
                logger.warning("Inference error in NLI model, falling back", error=str(e))

        return self._deterministic_fallback_stance(premise, hypothesis)

    async def predict_batch(
        self,
        pairs: list[tuple[str, str]],
    ) -> list[StanceScoreResult]:
        """Batch evaluate stances using GPU/CPU vectorized pipeline."""
        if not pairs:
            return []

        pipe = await asyncio.to_thread(self._get_pipeline)
        if pipe is not None:
            try:
                inputs = [{"text": p, "text_pair": h} for p, h in pairs]
                async with get_cpu_inference_semaphore():
                    outputs = await asyncio.to_thread(
                        pipe, inputs, truncation=True, max_length=512, batch_size=16
                    )
                label_map = _extract_label_map(pipe)
                results = []
                for out in outputs:
                    raw_out = (
                        out[0]
                        if isinstance(out, list) and len(out) > 0 and isinstance(out[0], list)
                        else out
                    )
                    ent, neu, con = _resolve_nli_probs(raw_out, label_map)
                    results.append(self._map_probabilities_to_relationship(ent, con, neu))
                return results
            except Exception as e:
                logger.warning("Batch NLI inference failed, using fallback", error=str(e))

        return [self._deterministic_fallback_stance(p, h) for p, h in pairs]

    def _map_probabilities_to_relationship(
        self,
        entailment_prob: float,
        contradiction_prob: float,
        neutral_prob: float,
    ) -> StanceScoreResult:
        """Map 3-way probabilities to canonical EvidenceRelationship enum."""
        if contradiction_prob >= 0.65 and contradiction_prob > neutral_prob:
            rel = EvidenceRelationship.CONTRADICTS
        elif contradiction_prob >= 0.50 and contradiction_prob > entailment_prob and contradiction_prob > neutral_prob:
            rel = EvidenceRelationship.PARTIALLY_CONTRADICTS
        elif entailment_prob >= 0.55:
            rel = EvidenceRelationship.SUPPORTS
        elif entailment_prob >= 0.35:
            rel = EvidenceRelationship.PARTIALLY_SUPPORTS
        else:
            rel = EvidenceRelationship.NEUTRAL

        return StanceScoreResult(
            relationship=rel,
            entailment_prob=entailment_prob,
            contradiction_prob=contradiction_prob,
            neutral_prob=neutral_prob,
        )

    def _deterministic_fallback_stance(
        self,
        premise: str,
        hypothesis: str,
    ) -> StanceScoreResult:
        """Rule-based lexical polarity fallback when DeBERTa is unavailable."""
        p_lower = premise.lower()
        h_lower = hypothesis.lower()

        negation_terms = [" not ", " never ", " no ", " refuted ", " debunked ", " false "]
        contradiction_signals = ["however", "contrary to", "despite", "refuted by", "in contrast"]

        has_negation_premise = any(term in p_lower for term in negation_terms)
        has_negation_hyp = any(term in h_lower for term in negation_terms)
        has_contradiction_signal = any(sig in p_lower for sig in contradiction_signals)

        shared_tokens = set(p_lower.split()) & set(h_lower.split())
        overlap_ratio = len(shared_tokens) / max(len(h_lower.split()), 1)

        if has_contradiction_signal or (has_negation_premise != has_negation_hyp):
            return StanceScoreResult(
                relationship=EvidenceRelationship.CONTRADICTS,
                entailment_prob=0.10,
                contradiction_prob=0.75,
                neutral_prob=0.15,
            )
        elif overlap_ratio > 0.35:
            return StanceScoreResult(
                relationship=EvidenceRelationship.SUPPORTS,
                entailment_prob=0.80,
                contradiction_prob=0.08,
                neutral_prob=0.12,
            )
        else:
            return StanceScoreResult(
                relationship=EvidenceRelationship.NEUTRAL,
                entailment_prob=0.20,
                contradiction_prob=0.15,
                neutral_prob=0.65,
            )


TransformerNLIAdapter = DeBERTaNLIModel


def probe_nli_model(
    model_name: str | None = None,
    device: str | None = None,
) -> dict[str, Any]:
    """Probe NLI model load status accurately without masking fallback degradation."""
    model = DeBERTaNLIModel(model_name=model_name, device=device)
    pipe = model._get_pipeline()
    if pipe is not None:
        return {
            "nli_model": model.model_name,
            "status": ModelStatus.READY.value,
            "mode": "transformer_neural",
            "fallback": False,
        }
    return {
        "nli_model": "unavailable",
        "configured_model": model.model_name,
        "status": ModelStatus.DEGRADED.value,
        "mode": "unavailable",
        "fallback": True,
    }
