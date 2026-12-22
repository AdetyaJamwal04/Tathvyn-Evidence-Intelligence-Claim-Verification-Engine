"""Transformer Natural Language Inference (NLI) Stance Classifier.

Evaluates directional empirical/logical stance (premise -> hypothesis) between an
evidence passage and an atomic claim using a lightweight CPU HuggingFace cross-encoder
(default `cross-encoder/nli-distilroberta-base`), returning fail-closed neutral scores
with explicit probability dominance margins and token truncation metadata.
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


_DOMINANCE_MARGIN = 0.15
_MAX_NLI_TOKENS = 512


def _measure_pair_tokens(pipe: Any, premise: str, hypothesis: str) -> tuple[bool, int | None]:
    """Measure exact tokenizer token count and detect 512-token truncation."""
    tok = getattr(pipe, "tokenizer", None)
    if tok is None:
        return False, None
    try:
        encoded = tok(premise, hypothesis, truncation=False, add_special_tokens=True)
        input_ids = encoded.get("input_ids") if isinstance(encoded, dict) else getattr(encoded, "input_ids", None)
        if isinstance(input_ids, list):
            count = len(input_ids)
            return count > _MAX_NLI_TOKENS, count
    except Exception:
        return False, None
    return False, None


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
                truncated, token_count = _measure_pair_tokens(pipe, premise, hypothesis)
                return self._map_probabilities_to_relationship(
                    entailment_p,
                    contradiction_p,
                    neutral_p,
                    truncated=truncated,
                    input_token_count=token_count,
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
                for (p, h), out in zip(pairs, outputs, strict=False):
                    raw_out = (
                        out[0]
                        if isinstance(out, list) and len(out) > 0 and isinstance(out[0], list)
                        else out
                    )
                    ent, neu, con = _resolve_nli_probs(raw_out, label_map)
                    truncated, token_count = _measure_pair_tokens(pipe, p, h)
                    results.append(
                        self._map_probabilities_to_relationship(
                            ent,
                            con,
                            neu,
                            truncated=truncated,
                            input_token_count=token_count,
                        )
                    )
                return results
            except Exception as e:
                logger.warning("Batch NLI inference failed, using fallback", error=str(e))

        return [self._deterministic_fallback_stance(p, h) for p, h in pairs]

    def _map_probabilities_to_relationship(
        self,
        entailment_prob: float,
        contradiction_prob: float,
        neutral_prob: float,
        truncated: bool = False,
        input_token_count: int | None = None,
    ) -> StanceScoreResult:
        """Map 3-way probabilities with explicit dominance margins over both competing classes."""
        ent_dom = min(entailment_prob - neutral_prob, entailment_prob - contradiction_prob)
        con_dom = min(contradiction_prob - neutral_prob, contradiction_prob - entailment_prob)

        if contradiction_prob >= 0.65 and con_dom >= _DOMINANCE_MARGIN:
            rel = EvidenceRelationship.CONTRADICTS
        elif contradiction_prob >= 0.50 and con_dom >= _DOMINANCE_MARGIN:
            rel = EvidenceRelationship.PARTIALLY_CONTRADICTS
        elif entailment_prob >= 0.65 and ent_dom >= _DOMINANCE_MARGIN:
            rel = EvidenceRelationship.SUPPORTS
        elif entailment_prob >= 0.45 and ent_dom >= _DOMINANCE_MARGIN:
            rel = EvidenceRelationship.PARTIALLY_SUPPORTS
        else:
            rel = EvidenceRelationship.NEUTRAL

        return StanceScoreResult(
            relationship=rel,
            entailment_prob=entailment_prob,
            contradiction_prob=contradiction_prob,
            neutral_prob=neutral_prob,
            inference_mode="LOCAL_NEURAL",
            direction="PREMISE_TO_HYPOTHESIS",
            truncated=truncated,
            input_token_count=input_token_count,
        )

    def _deterministic_fallback_stance(
        self,
        premise: str,
        hypothesis: str,
    ) -> StanceScoreResult:
        """Fail-closed neutral stance when neural NLI weights or runtime fail."""
        logger.warning(
            "NLI model unavailable; returning fail-closed NEUTRAL stance without lexical promotion",
            premise_len=len(premise),
            hypothesis_len=len(hypothesis),
        )
        return StanceScoreResult(
            relationship=EvidenceRelationship.NEUTRAL,
            entailment_prob=0.0,
            contradiction_prob=0.0,
            neutral_prob=1.0,
            inference_mode="UNAVAILABLE",
            direction="PREMISE_TO_HYPOTHESIS",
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
